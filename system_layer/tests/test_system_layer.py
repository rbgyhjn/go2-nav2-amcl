"""Offline tests for scheduler fallback, reversible cgroup control, and probe math."""

from __future__ import annotations

import csv
import contextlib
import io
import json
import logging
import pathlib
import sys
import tempfile
from types import SimpleNamespace
import unittest


SYSTEM_LAYER = pathlib.Path(__file__).resolve().parents[1]
if str(SYSTEM_LAYER) not in sys.path:
    sys.path.insert(0, str(SYSTEM_LAYER))

from monitor.latency_probe import (  # noqa: E402
    Ros2TopicProbe,
    TopicSamples,
    load_offline_csv,
    nearest_rank_percentile,
    summarize_topic,
    write_summary_csv,
)
from scheduler.degrade_controller import (  # noqa: E402
    Action,
    CgroupV2Weight,
    DEFAULT_CONFIG_FILE,
    DegradeController,
    LatencyObservation,
    load_degrade_config,
    load_observation,
    main as degrade_main,
)
from scheduler.priority_manager import (  # noqa: E402
    PriorityManager,
    SchedulerTarget,
    _matches_command_line,
    load_policies,
)


class SchedulerManagerTests(unittest.TestCase):
    def test_default_policy_table_contains_proj4_task_classes(self) -> None:
        policies = load_policies()
        self.assertEqual(policies["amcl"].expected_policy, "SCHED_FIFO")
        self.assertEqual(policies["amcl"].priority, 20)
        self.assertTrue(policies["amcl"].requires_explicit_thread)
        self.assertEqual(policies["amcl"].fallback_policy, "SCHED_OTHER")
        self.assertEqual(policies["controller_server"].priority, 10)
        self.assertEqual(policies["planner_server"].expected_policy, "SCHED_OTHER")
        self.assertEqual(policies["rviz2"].expected_policy, "SCHED_OTHER")

    def test_preferred_realtime_policy_is_applied_and_verified(self) -> None:
        policies = load_policies()
        calls = []
        current = {4242: 1}  # Linux SCHED_FIFO

        def setter(pid: int, policy: int, priority: int) -> None:
            calls.append((pid, policy, priority))

        def getter(pid: int) -> int:
            return current[pid]

        manager = PriorityManager(
            policies,
            set_scheduler=setter,
            get_scheduler=getter,
            set_nice=lambda _which, _pid, _nice: None,
        )
        result = manager.apply(SchedulerTarget("amcl", 4242, "test"))
        self.assertFalse(result.degraded)
        self.assertEqual(result.applied_policy, "SCHED_FIFO")
        self.assertEqual(calls, [(4242, 1, 20)])

    def test_realtime_failure_uses_declared_fallback_without_crashing(self) -> None:
        policies = load_policies()
        calls = []
        state = {"policy": 0}  # Linux SCHED_OTHER

        def setter(pid: int, policy: int, priority: int) -> None:
            calls.append((pid, policy, priority))
            if policy == 1:
                raise PermissionError("operation not permitted")
            state["policy"] = policy

        manager = PriorityManager(
            policies,
            set_scheduler=setter,
            get_scheduler=lambda _pid: state["policy"],
            set_nice=lambda _which, _pid, _nice: None,
        )
        with self.assertLogs("go2_aios.priority_manager", level="WARNING") as captured:
            result = manager.apply(SchedulerTarget("controller_server", 77, "test"))
        self.assertTrue(result.degraded)
        self.assertEqual(result.applied_policy, "SCHED_OTHER")
        self.assertEqual(calls[0], (77, 1, 10))
        self.assertIn("falling back", "\n".join(captured.output))

    def test_fallback_failure_still_returns_a_record(self) -> None:
        policies = load_policies()

        def setter(_pid: int, _policy: int, _priority: int) -> None:
            raise PermissionError("denied")

        manager = PriorityManager(
            policies,
            set_scheduler=setter,
            get_scheduler=lambda _pid: 0,
            set_nice=lambda _which, _pid, _nice: None,
            logger=logging.getLogger("test.priority_manager"),
        )
        with self.assertLogs("test.priority_manager", level="WARNING"):
            result = manager.apply(SchedulerTarget("amcl", 9, "test"))
        self.assertEqual(result.applied_policy, "UNCHANGED")
        self.assertTrue(result.degraded)

    def test_process_matching_uses_path_components(self) -> None:
        self.assertTrue(
            _matches_command_line(
                "/opt/ros/humble/lib/nav2_controller/controller_server --ros-args",
                ("controller_server",),
            )
        )
        self.assertFalse(
            _matches_command_line(
                "/usr/bin/python3 -c print(controller_server)",
                ("controller_server",),
            )
        )


class ProbeTests(unittest.TestCase):
    def test_nearest_rank_percentiles(self) -> None:
        values = list(range(1, 101))
        self.assertEqual(nearest_rank_percentile(values, 0.50), 50)
        self.assertEqual(nearest_rank_percentile(values, 0.95), 95)
        self.assertEqual(nearest_rank_percentile(values, 0.99), 99)

    def test_interval_and_header_age_summaries(self) -> None:
        samples = TopicSamples("/amcl_pose")
        for timestamp, age in ((1.0, 10.0), (1.1, 20.0), (1.3, 30.0), (1.6, 40.0)):
            samples.add(timestamp, age)
        rows = summarize_topic(samples)
        by_metric = {row["metric"]: row for row in rows}
        self.assertEqual(by_metric["message_interval_ms"]["sample_count"], 3)
        self.assertEqual(by_metric["message_interval_ms"]["p50_ms"], 200.0)
        self.assertEqual(by_metric["message_interval_ms"]["p95_ms"], 300.0)
        self.assertEqual(by_metric["header_age_ms"]["p99_ms"], 40.0)

    def test_offline_csv_and_summary_round_trip(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = pathlib.Path(directory)
            source = root / "ticks.csv"
            source.write_text(
                "topic,timestamp_s,header_age_ms\n"
                "/amcl_pose,0.0,5\n"
                "/amcl_pose,0.2,12\n"
                "/amcl_pose,0.5,19\n",
                encoding="utf-8",
            )
            trails = load_offline_csv(source)
            rows = summarize_topic(trails["/amcl_pose"])
            destination = root / "summary.csv"
            write_summary_csv(destination, rows)
            with destination.open("r", encoding="utf-8", newline="") as handle:
                written = list(csv.DictReader(handle))
            self.assertEqual(len(written), 2)
            self.assertEqual(float(written[0]["p95_ms"]), 300.0)

    def test_header_age_rejects_future_stamp_clock_mismatch(self) -> None:
        message = SimpleNamespace(
            header=SimpleNamespace(stamp=SimpleNamespace(sec=10, nanosec=250_000_000))
        )
        self.assertAlmostEqual(
            Ros2TopicProbe._header_age_ms(message, SimpleNamespace(nanoseconds=10_300_000_000)),
            50.0,
        )
        self.assertIsNone(
            Ros2TopicProbe._header_age_ms(message, SimpleNamespace(nanoseconds=10_000_000_000))
        )


class DegradeControllerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tempdir = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self.tempdir.name)
        self.group = self.root / "go2_aios" / "opportunistic" / "rviz"
        self.group.mkdir(parents=True)
        (self.group / "cpu.weight").write_text("50\n", encoding="ascii")
        self.state = self.root / "state.json"
        self.controller = DegradeController(
            CgroupV2Weight(self.root, "go2_aios/opportunistic/rviz"),
            self.state,
            threshold_ms=200.0,
            recovery_threshold_ms=160.0,
            recovery_samples=2,
            min_samples=2,
        )

    def tearDown(self) -> None:
        self.tempdir.cleanup()

    def weight(self) -> str:
        return (self.group / "cpu.weight").read_text(encoding="ascii").strip()

    def test_trigger_halves_once_and_restores_reversibly(self) -> None:
        high = LatencyObservation("/amcl_pose", "message_interval_ms", 260.0, 10)
        first = self.controller.process(high)
        self.assertEqual(first.action, Action.DEGRADE)
        self.assertEqual(first.cpu_weight_before, 50)
        self.assertEqual(first.cpu_weight_after, 25)
        self.assertEqual(self.weight(), "25")

        second = self.controller.process(high)
        self.assertEqual(second.action, Action.NONE)
        self.assertEqual(self.weight(), "25")

        recovered = LatencyObservation("/amcl_pose", "message_interval_ms", 120.0, 10)
        self.assertEqual(self.controller.process(recovered).action, Action.NONE)
        restored = self.controller.process(recovered)
        self.assertEqual(restored.action, Action.RESTORE)
        self.assertFalse(restored.active)
        self.assertEqual(self.weight(), "50")
        persisted = json.loads(self.state.read_text(encoding="utf-8"))
        self.assertFalse(persisted["active"])

    def test_hysteresis_band_keeps_degraded_profile(self) -> None:
        high = LatencyObservation("/amcl_pose", "message_interval_ms", 260.0, 10)
        band = LatencyObservation("/amcl_pose", "message_interval_ms", 180.0, 10)
        self.controller.process(high)
        result = self.controller.process(band)
        self.assertEqual(result.action, Action.NONE)
        self.assertTrue(result.active)
        self.assertEqual(self.weight(), "25")

    def test_minimum_samples_do_not_trigger(self) -> None:
        noisy = LatencyObservation("/amcl_pose", "message_interval_ms", 999.0, 1)
        result = self.controller.process(noisy)
        self.assertEqual(result.action, Action.NONE)
        self.assertEqual(self.weight(), "50")

    def test_path_escape_is_rejected(self) -> None:
        with self.assertRaises(ValueError):
            CgroupV2Weight(self.root, "../outside")
        with self.assertRaises(ValueError):
            CgroupV2Weight(self.root, "/absolute")

    def test_active_state_for_another_group_is_rejected(self) -> None:
        high = LatencyObservation("/amcl_pose", "message_interval_ms", 260.0, 10)
        self.controller.process(high)
        with self.assertRaises(ValueError):
            DegradeController(
                CgroupV2Weight(self.root, "go2_aios/noncore/paused_rviz"),
                self.state,
                threshold_ms=200.0,
                min_samples=2,
            )

    def test_active_state_for_another_root_is_rejected(self) -> None:
        high = LatencyObservation("/amcl_pose", "message_interval_ms", 260.0, 10)
        self.controller.process(high)
        other_root = self.root / "other-cgroup-root"
        other_group = other_root / "go2_aios" / "opportunistic" / "rviz"
        other_group.mkdir(parents=True)
        (other_group / "cpu.weight").write_text("50\n", encoding="ascii")
        with self.assertRaises(ValueError):
            DegradeController(
                CgroupV2Weight(other_root, "go2_aios/opportunistic/rviz"),
                self.state,
                threshold_ms=200.0,
                min_samples=2,
            )

    def test_controller_reads_probe_json(self) -> None:
        report = self.root / "probe.json"
        report.write_text(
            json.dumps(
                {
                    "metrics": [
                        {
                            "topic": "/amcl_pose",
                            "metric": "message_interval_ms",
                            "p95_ms": 250.0,
                            "sample_count": 50,
                        }
                    ]
                }
            ),
            encoding="utf-8",
        )
        observation = load_observation(report)
        self.assertEqual(observation.p95_ms, 250.0)
        self.assertEqual(observation.sample_count, 50)

    def test_cli_uses_shared_config_and_opportunistic_group(self) -> None:
        shared = load_degrade_config(DEFAULT_CONFIG_FILE)
        self.assertEqual(shared["threshold_ms"], 250.0)
        self.assertEqual(shared["recover_ms"], 180.0)
        self.assertEqual(shared["recover_windows"], 3)
        self.assertEqual(shared["reduction_factor"], 0.5)

        root = self.root / "cli-cgroup"
        group = root / "go2_aios" / "opportunistic"
        group.mkdir(parents=True)
        (group / "cpu.weight").write_text("100\n", encoding="ascii")
        report = self.root / "cli-report.json"
        report.write_text(
            json.dumps(
                {
                    "metrics": [
                        {
                            "topic": "/amcl_pose",
                            "metric": "message_interval_ms",
                            "p95_ms": 300.0,
                            "sample_count": 50,
                        }
                    ]
                }
            ),
            encoding="utf-8",
        )
        state = self.root / "cli-state.json"
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            code = degrade_main(
                [
                    "--report",
                    str(report),
                    "--cgroup-root",
                    str(root),
                    "--state-file",
                    str(state),
                    "--max-age-seconds",
                    "0",
                    "--json",
                ]
            )
        self.assertEqual(code, 0)
        self.assertEqual((group / "cpu.weight").read_text(encoding="ascii").strip(), "50")
        payload = json.loads(state.read_text(encoding="utf-8"))
        self.assertEqual(payload["target_group"], "go2_aios/opportunistic")
        self.assertEqual(payload["applied_cpu_weight"], 50)

    def test_interrupted_degrade_transition_is_completed_on_restart(self) -> None:
        high = LatencyObservation("/amcl_pose", "message_interval_ms", 260.0, 10)
        self.controller.process(high)
        state = json.loads(self.state.read_text(encoding="utf-8"))
        state["phase"] = "degrade_pending"
        self.state.write_text(json.dumps(state), encoding="utf-8")
        (self.group / "cpu.weight").write_text("50\n", encoding="ascii")

        restarted = DegradeController(
            CgroupV2Weight(self.root, "go2_aios/opportunistic/rviz"),
            self.state,
            threshold_ms=200.0,
            recovery_threshold_ms=160.0,
            recovery_samples=2,
            min_samples=2,
        )
        result = restarted.process(high)
        self.assertEqual(result.action, Action.DEGRADE)
        self.assertEqual(self.weight(), "25")
        self.assertEqual(
            json.loads(self.state.read_text(encoding="utf-8"))["phase"], "degraded"
        )

    def test_interrupted_restore_transition_is_completed_on_restart(self) -> None:
        high = LatencyObservation("/amcl_pose", "message_interval_ms", 260.0, 10)
        self.controller.process(high)
        state = json.loads(self.state.read_text(encoding="utf-8"))
        state["phase"] = "restore_pending"
        self.state.write_text(json.dumps(state), encoding="utf-8")

        restarted = DegradeController(
            CgroupV2Weight(self.root, "go2_aios/opportunistic/rviz"),
            self.state,
            threshold_ms=200.0,
            recovery_threshold_ms=160.0,
            recovery_samples=2,
            min_samples=2,
        )
        result = restarted.process(high)
        self.assertEqual(result.action, Action.RESTORE)
        self.assertFalse(result.active)
        self.assertEqual(self.weight(), "50")
        final_state = json.loads(self.state.read_text(encoding="utf-8"))
        self.assertFalse(final_state["active"])
        self.assertEqual(final_state["phase"], "idle")

    def test_cgroup_write_failure_keeps_pending_intent_for_retry(self) -> None:
        class FailingWeight(CgroupV2Weight):
            def write_weight(self, value: int) -> None:
                raise PermissionError(f"denied write {value}")

        failed_controller = DegradeController(
            FailingWeight(self.root, "go2_aios/opportunistic/rviz"),
            self.state,
            threshold_ms=200.0,
            recovery_threshold_ms=160.0,
            recovery_samples=2,
            min_samples=2,
        )
        high = LatencyObservation("/amcl_pose", "message_interval_ms", 260.0, 10)
        with self.assertRaises(PermissionError):
            failed_controller.process(high)

        self.assertEqual(self.weight(), "50")
        pending = json.loads(self.state.read_text(encoding="utf-8"))
        self.assertTrue(pending["active"])
        self.assertEqual(pending["phase"], "degrade_pending")

        retry = DegradeController(
            CgroupV2Weight(self.root, "go2_aios/opportunistic/rviz"),
            self.state,
            threshold_ms=200.0,
            recovery_threshold_ms=160.0,
            recovery_samples=2,
            min_samples=2,
        )
        result = retry.process(high)
        self.assertEqual(result.action, Action.DEGRADE)
        self.assertEqual(self.weight(), "25")
        self.assertEqual(
            json.loads(self.state.read_text(encoding="utf-8"))["phase"], "degraded"
        )


if __name__ == "__main__":
    unittest.main()
