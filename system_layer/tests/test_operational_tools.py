from __future__ import annotations

import csv
import json
import pathlib
import subprocess
import sys
import tempfile
import types
import unittest


SYSTEM_LAYER = pathlib.Path(__file__).resolve().parents[1]
if str(SYSTEM_LAYER) not in sys.path:
    sys.path.insert(0, str(SYSTEM_LAYER))

from preflight import preflight  # noqa: E402
from preflight import thread_map  # noqa: E402
from runtime.degrade_loop import DegradeLoop, LoopConfig  # noqa: E402


def passing_snapshot() -> dict:
    return {
        "platform": {"system": "Linux"},
        "cpu": {"logical_count": 8, "affinity_count": 8, "lscpu": {}},
        "proc_available": True,
        "cgroup": {
            "root": "/sys/fs/cgroup",
            "mounted_v2": True,
            "controllers": ["cpu", "cpuset", "memory"],
            "subtree_control": ["cpu", "cpuset"],
            "root_writable": True,
            "subtree_writable": True,
            "parent_exists": True,
            "groups": {
                group: {
                    "exists": True,
                    "cpuset_cpus": "0-3,6-7",
                    "cpu_weight": 100,
                    "process_count": 0,
                    "processes": [],
                }
                for group in ("core", "essential", "opportunistic")
            },
        },
        "executables": {"ros2": "/opt/ros/humble/bin/ros2"},
        "python_modules": {"rclpy": True},
        "ros_packages": {
            package: {"returncode": 0, "stdout": f"/opt/ros/humble/{package}"}
            for package in ("nav2_amcl", "nav2_controller", "nav2_planner")
        },
        "source_files": {
            relative: True for relative in preflight.REQUIRED_SOURCE_FILES
        },
    }


class PreflightTests(unittest.TestCase):
    def test_passing_snapshot(self) -> None:
        report = preflight.evaluate_snapshot(passing_snapshot())
        self.assertEqual(report["status"], "pass")
        self.assertEqual(report["blocking_failures"], [])

    def test_missing_cpuset_controller_blocks(self) -> None:
        snapshot = passing_snapshot()
        snapshot["cgroup"]["controllers"] = ["cpu"]
        report = preflight.evaluate_snapshot(snapshot)
        self.assertEqual(report["status"], "fail")
        self.assertIn("cgroup_controllers", report["blocking_failures"])

    def test_non8_can_be_downgraded_after_review(self) -> None:
        snapshot = passing_snapshot()
        snapshot["cpu"]["logical_count"] = 6
        snapshot["cpu"]["affinity_count"] = 6
        strict = preflight.evaluate_snapshot(snapshot)
        relaxed = preflight.evaluate_snapshot(snapshot, allow_non8=True)
        self.assertIn("cpu_topology", strict["blocking_failures"])
        self.assertEqual(relaxed["status"], "warn")
        self.assertIn("cpu_topology", relaxed["warning_ids"])

    def test_skip_ros_records_skipped_not_pass(self) -> None:
        snapshot = passing_snapshot()
        snapshot["executables"]["ros2"] = None
        snapshot["python_modules"]["rclpy"] = False
        report = preflight.evaluate_snapshot(snapshot, skip_ros=True)
        ros_check = next(item for item in report["checks"] if item["id"] == "ros2_runtime")
        self.assertEqual(ros_check["status"], "skipped")

    def test_absent_source_file_map_cannot_pass(self) -> None:
        snapshot = passing_snapshot()
        snapshot.pop("source_files")
        report = preflight.evaluate_snapshot(snapshot)
        self.assertIn("source_files", report["blocking_failures"])


class ThreadMapTests(unittest.TestCase):
    def test_parsers(self) -> None:
        status = thread_map.parse_status(
            "Name:\tamcl\n"
            "State:\tS (sleeping)\n"
            "Cpus_allowed_list:\t4-5\n"
            "voluntary_ctxt_switches:\t12\n"
            "nonvoluntary_ctxt_switches:\t3\n"
        )
        self.assertEqual(status["comm"], "amcl")
        self.assertEqual(status["cpus_allowed_list"], "4-5")
        self.assertEqual(status["voluntary_ctxt_switches"], 12)

        # Fields after comm: state is field 3, nice is 19, processor is 39.
        rest = ["S"] + ["0"] * 50
        rest[16] = "0"
        rest[36] = "5"
        stat_text = "123 (amcl) " + " ".join(rest)
        stat = thread_map.parse_proc_stat(stat_text)
        self.assertEqual(stat["processor"], 5)
        self.assertEqual(
            thread_map.parse_cgroup("0::/go2_aios/core\n"),
            "/go2_aios/core",
        )
        sched = thread_map.parse_sched(
            "amcl (123, #threads: 1)\nprio : -21\nrt_priority : 20\npolicy : 1\n"
        )
        self.assertEqual(sched["scheduler_policy"], "SCHED_FIFO")
        self.assertEqual(sched["rt_priority"], 20)

    def test_collect_rows_and_discover_from_fake_proc(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            proc_root = pathlib.Path(directory)
            process = proc_root / "123"
            task = process / "task" / "123"
            task.mkdir(parents=True)
            (process / "comm").write_text("amcl\n", encoding="ascii")
            (process / "cgroup").write_text("0::/go2_aios/core\n", encoding="ascii")
            (task / "status").write_text(
                "Name:\tamcl\nState:\tS (sleeping)\nCpus_allowed_list:\t4-5\n"
                "voluntary_ctxt_switches:\t12\nnonvoluntary_ctxt_switches:\t3\n",
                encoding="ascii",
            )
            rest = ["S"] + ["0"] * 50
            rest[16] = "0"
            rest[36] = "5"
            (task / "stat").write_text("123 (amcl) " + " ".join(rest) + "\n", encoding="ascii")
            (task / "sched").write_text(
                "prio : -21\nrt_priority : 20\npolicy : 1\n", encoding="ascii"
            )
            (task / "wchan").write_text("futex_wait_queue\n", encoding="ascii")

            self.assertEqual(thread_map.discover_processes(proc_root, ["amcl"]), [123])
            rows = thread_map.collect_rows(proc_root, [123], captured_at="fixed")
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["cgroup"], "/go2_aios/core")
            self.assertEqual(rows[0]["scheduler_policy"], "SCHED_FIFO")
            rendered = thread_map.rows_to_csv(rows)
            self.assertTrue(rendered.startswith("captured_at_utc,process_pid,tid,comm"))


class DegradeLoopTests(unittest.TestCase):
    def _fake_probe_runner(self, p95_values: list[float]):
        calls = {"probe": 0}

        def runner(command, **kwargs):
            if any(str(part).endswith("latency_probe.py") for part in command):
                summary_path = pathlib.Path(command[command.index("--summary-json") + 1])
                output_path = pathlib.Path(command[command.index("--output") + 1])
                index = calls["probe"]
                calls["probe"] += 1
                value = p95_values[min(index, len(p95_values) - 1)]
                output_path.parent.mkdir(parents=True, exist_ok=True)
                output_path.write_text("summary\n", encoding="utf-8")
                summary_path.write_text(
                    json.dumps(
                        {
                            "metrics": [
                                {
                                    "topic": "/amcl_pose",
                                    "metric": "message_interval_ms",
                                    "p95_ms": value,
                                    "sample_count": 50,
                                }
                            ]
                        }
                    ),
                    encoding="utf-8",
                )
                return types.SimpleNamespace(returncode=0, stdout="probe ok", stderr="")
            return subprocess.run(command, **kwargs)

        return runner

    def _config(self, root: pathlib.Path, *, windows: int, dry_run: bool = False) -> LoopConfig:
        group = root / "go2_aios" / "opportunistic"
        group.mkdir(parents=True, exist_ok=True)
        (group / "cpu.weight").write_text("100\n", encoding="ascii")
        return LoopConfig(
            windows=windows,
            window_seconds=1.0,
            report_dir=root / "reports",
            events_csv=root / "events.csv",
            cgroup_root=root,
            state_file=root / "state.json",
            dry_run=dry_run,
            on_error="stop",
            subprocess_grace_s=10.0,
        )

    def test_loop_degrades_and_restores_through_real_controller(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = pathlib.Path(directory)
            config = self._config(root, windows=4)
            summary = DegradeLoop(
                config, runner=self._fake_probe_runner([300.0, 100.0, 100.0, 100.0])
            ).run()
            self.assertEqual(summary["status"], "passed")
            self.assertEqual(summary["executed_windows"], 4)
            actions = [event["action"] for event in summary["events"]]
            self.assertEqual(actions, ["degrade", "none", "none", "restore"])
            weight = (root / "go2_aios" / "opportunistic" / "cpu.weight").read_text(
                encoding="ascii"
            )
            self.assertEqual(weight.strip(), "100")
            with config.events_csv.open(encoding="utf-8", newline="") as stream:
                self.assertEqual(len(list(csv.DictReader(stream))), 4)

    def test_dry_run_never_writes_cgroup_or_state(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = pathlib.Path(directory)
            config = self._config(root, windows=1, dry_run=True)
            summary = DegradeLoop(
                config, runner=self._fake_probe_runner([300.0])
            ).run()
            self.assertEqual(summary["status"], "passed")
            event = summary["events"][0]
            self.assertEqual(event["action"], "degrade")
            self.assertTrue(event["dry_run"])
            self.assertFalse(event["active"])
            weight = (root / "go2_aios" / "opportunistic" / "cpu.weight").read_text(
                encoding="ascii"
            )
            self.assertEqual(weight.strip(), "100")
            self.assertFalse(config.state_file.exists())

    def test_probe_failure_is_recorded_and_stops_when_configured(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = pathlib.Path(directory)
            config = self._config(root, windows=3)

            def failing_runner(_command, **_kwargs):
                return types.SimpleNamespace(
                    returncode=2, stdout="", stderr="no topic received"
                )

            summary = DegradeLoop(config, runner=failing_runner).run()
            self.assertEqual(summary["status"], "failed")
            self.assertEqual(summary["executed_windows"], 1)
            self.assertEqual(summary["events"][0]["outcome"], "error")
            self.assertIn("no topic received", summary["events"][0]["error"])


if __name__ == "__main__":
    unittest.main()
