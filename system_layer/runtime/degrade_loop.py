#!/usr/bin/env python3
# 第 2/4 段决策：按固定观测窗口串联探针与降级控制器，并逐窗留下可回追审计事件。
"""Run a finite window loop over latency_probe.py and degrade_controller.py."""

from __future__ import annotations

import argparse
import csv
import dataclasses
import datetime as dt
import json
import pathlib
import subprocess
import sys
import time
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence


SCHEMA_VERSION = 1
REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
PROBE_SCRIPT = REPO_ROOT / "system_layer" / "monitor" / "latency_probe.py"
CONTROLLER_SCRIPT = REPO_ROOT / "system_layer" / "scheduler" / "degrade_controller.py"
EVENT_FIELDS = (
    "schema_version",
    "loop_id",
    "window_index",
    "window_started_local",
    "window_finished_local",
    "elapsed_s",
    "probe_returncode",
    "report_path",
    "p95_ms",
    "sample_count",
    "controller_returncode",
    "action",
    "active",
    "dry_run",
    "cpu_weight_before",
    "cpu_weight_after",
    "outcome",
    "message",
    "error",
)


Runner = Callable[..., Any]


def local_now() -> str:
    return dt.datetime.now().astimezone().isoformat(timespec="seconds")


def default_runner(command: Sequence[str], **kwargs: Any) -> Any:
    return subprocess.run(command, **kwargs)


@dataclasses.dataclass(frozen=True)
class LoopConfig:
    windows: int
    window_seconds: float
    report_dir: pathlib.Path
    events_csv: pathlib.Path
    cgroup_root: pathlib.Path
    state_file: pathlib.Path
    pose_topic: str = "/amcl_pose"
    control_topic: str = "/cmd_vel"
    control_type: str = "twist"
    max_samples: int = 5000
    dry_run: bool = False
    on_error: str = "stop"
    subprocess_grace_s: float = 30.0


def probe_command(config: LoopConfig, window_index: int) -> List[str]:
    stem = f"window-{window_index:04d}"
    command = [
        sys.executable,
        str(PROBE_SCRIPT),
        "--duration",
        str(config.window_seconds),
        "--max-samples",
        str(config.max_samples),
        "--pose-topic",
        config.pose_topic,
        "--control-topic",
        config.control_topic,
        "--control-type",
        config.control_type,
        "--output",
        str(config.report_dir / f"{stem}.csv"),
        "--summary-json",
        str(config.report_dir / f"{stem}.json"),
    ]
    return command


def controller_command(
    config: LoopConfig,
    report_path: pathlib.Path,
) -> List[str]:
    command = [
        sys.executable,
        str(CONTROLLER_SCRIPT),
        "--report",
        str(report_path),
        "--cgroup-root",
        str(config.cgroup_root),
        "--state-file",
        str(config.state_file),
        "--max-age-seconds",
        str(max(300.0, config.window_seconds * 2.0)),
        "--json",
    ]
    if config.dry_run:
        command.append("--dry-run")
    return command


def extract_amcl_observation(report_path: pathlib.Path) -> Dict[str, Any]:
    payload = json.loads(report_path.read_text(encoding="utf-8"))
    metrics = payload.get("metrics")
    if not isinstance(metrics, list):
        raise ValueError("probe report has no metrics list")
    for row in metrics:
        if (
            isinstance(row, Mapping)
            and row.get("topic") == "/amcl_pose"
            and row.get("metric") in {"message_interval_ms", "inter_arrival_ms"}
        ):
            return {
                "p95_ms": float(row["p95_ms"]),
                "sample_count": int(row["sample_count"]),
                "metric": str(row["metric"]),
            }
    raise ValueError("probe report has no /amcl_pose message-interval metric")


def result_value(result: Any, name: str) -> Any:
    if isinstance(result, Mapping):
        return result.get(name)
    return getattr(result, name, None)


def truncate_error(value: Any, limit: int = 800) -> str:
    text = str(value or "").strip().replace("\r", " ").replace("\n", " ")
    return text[:limit]


def write_process_logs(
    stem: pathlib.Path,
    label: str,
    result: Any,
) -> None:
    stdout = result_value(result, "stdout")
    stderr = result_value(result, "stderr")
    if stdout:
        stem.with_suffix(f".{label}.stdout.log").write_text(
            str(stdout), encoding="utf-8", errors="replace"
        )
    if stderr:
        stem.with_suffix(f".{label}.stderr.log").write_text(
            str(stderr), encoding="utf-8", errors="replace"
        )


def append_event(path: pathlib.Path, row: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    needs_header = not path.exists() or path.stat().st_size == 0
    with path.open("a", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=EVENT_FIELDS, lineterminator="\n")
        if needs_header:
            writer.writeheader()
        writer.writerow({field: row.get(field, "") for field in EVENT_FIELDS})
        stream.flush()


class DegradeLoop:
    def __init__(
        self,
        config: LoopConfig,
        *,
        runner: Runner = default_runner,
    ) -> None:
        self.config = config
        self.runner = runner

    def _run_command(
        self,
        command: Sequence[str],
        *,
        timeout: float,
    ) -> Any:
        return self.runner(
            command,
            check=False,
            capture_output=True,
            text=True,
            timeout=timeout,
        )

    def run(self) -> Dict[str, Any]:
        if self.config.windows < 1:
            raise ValueError("windows must be at least 1")
        if self.config.window_seconds <= 0:
            raise ValueError("window_seconds must be positive")

        self.config.report_dir.mkdir(parents=True, exist_ok=True)
        self.config.events_csv.parent.mkdir(parents=True, exist_ok=True)
        loop_id = dt.datetime.now().strftime("%Y%m%dT%H%M%S")
        events: List[Dict[str, Any]] = []
        error_count = 0
        stopped_early = False

        for index in range(1, self.config.windows + 1):
            started_wall = local_now()
            started_monotonic = time.monotonic()
            stem = self.config.report_dir / f"window-{index:04d}"
            report_path = stem.with_suffix(".json")
            event: Dict[str, Any] = {
                "schema_version": SCHEMA_VERSION,
                "loop_id": loop_id,
                "window_index": index,
                "window_started_local": started_wall,
                "dry_run": self.config.dry_run,
                "report_path": str(report_path),
            }

            try:
                probe = self._run_command(
                    probe_command(self.config, index),
                    timeout=self.config.window_seconds
                    + self.config.subprocess_grace_s,
                )
                write_process_logs(stem, "probe", probe)
                event["probe_returncode"] = result_value(probe, "returncode")
                if result_value(probe, "returncode") != 0:
                    raise RuntimeError(
                        "latency probe failed: "
                        + truncate_error(result_value(probe, "stderr"))
                    )
                if not report_path.is_file():
                    raise FileNotFoundError(f"probe report missing: {report_path}")
                observation = extract_amcl_observation(report_path)
                event["p95_ms"] = observation["p95_ms"]
                event["sample_count"] = observation["sample_count"]

                controller = self._run_command(
                    controller_command(self.config, report_path),
                    timeout=self.config.subprocess_grace_s,
                )
                write_process_logs(stem, "controller", controller)
                event["controller_returncode"] = result_value(
                    controller, "returncode"
                )
                if result_value(controller, "returncode") != 0:
                    raise RuntimeError(
                        "degrade controller failed: "
                        + truncate_error(result_value(controller, "stderr"))
                    )
                payload = json.loads(str(result_value(controller, "stdout")))
                event.update(
                    {
                        "action": payload.get("action", ""),
                        "active": payload.get("active", ""),
                        "dry_run": bool(payload.get("dry_run", self.config.dry_run)),
                        "cpu_weight_before": payload.get("cpu_weight_before", ""),
                        "cpu_weight_after": payload.get("cpu_weight_after", ""),
                        "message": payload.get("message", ""),
                        "outcome": "completed",
                    }
                )
            except Exception as exc:  # Preserve one auditable row per failed window.
                error_count += 1
                event["outcome"] = "error"
                event["error"] = truncate_error(f"{type(exc).__name__}: {exc}")

            event["window_finished_local"] = local_now()
            event["elapsed_s"] = f"{time.monotonic() - started_monotonic:.6f}"
            append_event(self.config.events_csv, event)
            events.append(event)
            if event["outcome"] == "error" and self.config.on_error == "stop":
                stopped_early = True
                break

        status = (
            "passed"
            if error_count == 0 and not stopped_early
            else ("partial" if error_count == 0 else "failed")
        )
        return {
            "schema_version": SCHEMA_VERSION,
            "loop_id": loop_id,
            "status": status,
            "requested_windows": self.config.windows,
            "executed_windows": len(events),
            "error_count": error_count,
            "dry_run": self.config.dry_run,
            "events_csv": str(self.config.events_csv),
            "events": events,
        }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--windows", type=int, required=True)
    parser.add_argument("--window-seconds", type=float, default=60.0)
    parser.add_argument(
        "--report-dir",
        type=pathlib.Path,
        default=pathlib.Path("data/degrade_loop"),
    )
    parser.add_argument(
        "--events-csv",
        type=pathlib.Path,
        default=pathlib.Path("data/degrade_loop/degrade_events.csv"),
    )
    parser.add_argument(
        "--cgroup-root",
        type=pathlib.Path,
        default=pathlib.Path("/sys/fs/cgroup"),
    )
    parser.add_argument(
        "--state-file",
        type=pathlib.Path,
        default=pathlib.Path("/run/go2_aios/degrade_state.json"),
    )
    parser.add_argument("--pose-topic", default="/amcl_pose")
    parser.add_argument("--control-topic", default="/cmd_vel")
    parser.add_argument(
        "--control-type",
        choices=("twist", "twist_stamped"),
        default="twist",
    )
    parser.add_argument("--max-samples", type=int, default=5000)
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="collect real probe windows but call the controller in simulation mode",
    )
    parser.add_argument(
        "--on-error",
        choices=("stop", "continue"),
        default="stop",
    )
    parser.add_argument("--subprocess-grace-s", type=float, default=30.0)
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.windows < 1:
        parser.error("--windows must be at least 1")
    if args.window_seconds <= 0 or args.subprocess_grace_s <= 0:
        parser.error("window and grace durations must be positive")
    if args.max_samples < 1:
        parser.error("--max-samples must be positive")
    config = LoopConfig(
        windows=args.windows,
        window_seconds=args.window_seconds,
        report_dir=args.report_dir,
        events_csv=args.events_csv,
        cgroup_root=args.cgroup_root,
        state_file=args.state_file,
        pose_topic=args.pose_topic,
        control_topic=args.control_topic,
        control_type=args.control_type,
        max_samples=args.max_samples,
        dry_run=args.dry_run,
        on_error=args.on_error,
        subprocess_grace_s=args.subprocess_grace_s,
    )
    summary = DegradeLoop(config).run()
    sys.stdout.write(json.dumps(summary, ensure_ascii=False, indent=2) + "\n")
    return 0 if summary["error_count"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
