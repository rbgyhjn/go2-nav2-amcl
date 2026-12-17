# 对应第 2/3 段决策：AMCL 延迟越界时降低可机会组 cpu.weight，并在恢复后写回原权重。
"""Reversible cgroup-v2 pressure control for the Go2 opportunistic group.

The shared config assigns RViz, map saving, and optional logging to this group.

Only the proportional CPU weight is changed. The controller never writes
``cpu.max``: a hard quota on a multi-threaded process can create a thread-count
feedback loop and is deliberately avoided by this initial design.
"""

from __future__ import annotations

import argparse
import csv
import dataclasses
import datetime as dt
import json
import logging
import math
import pathlib
import sys
from enum import Enum
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple, Union


LOGGER = logging.getLogger("go2_aios.degrade_controller")
SCHEMA_VERSION = 1
DEFAULT_CONFIG_FILE = (
    pathlib.Path(__file__).resolve().parents[1] / "config" / "task_policy.json"
)


class Action(str, Enum):
    NONE = "none"
    DEGRADE = "degrade"
    RESTORE = "restore"


@dataclasses.dataclass(frozen=True)
class LatencyObservation:
    topic: str
    metric: str
    p95_ms: float
    sample_count: int


@dataclasses.dataclass(frozen=True)
class ControlResult:
    action: Action
    active: bool
    p95_ms: Optional[float]
    cpu_weight_before: Optional[int]
    cpu_weight_after: Optional[int]
    message: str
    dry_run: bool = False

    def as_dict(self) -> Dict[str, Any]:
        return {
            "action": self.action.value,
            "active": self.active,
            "p95_ms": self.p95_ms,
            "cpu_weight_before": self.cpu_weight_before,
            "cpu_weight_after": self.cpu_weight_after,
            "message": self.message,
            "dry_run": self.dry_run,
        }


def _utc_now() -> str:
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat()


class CgroupV2Weight:
    """Small file interface for ``<group>/cpu.weight`` with root confinement."""

    def __init__(self, cgroup_root: pathlib.Path, target_group: str) -> None:
        self.root = pathlib.Path(cgroup_root).resolve()
        self.target_group = pathlib.PurePosixPath(target_group)
        if self.target_group.is_absolute() or ".." in self.target_group.parts:
            raise ValueError("target_group must be relative and must not contain '..'")
        self.group_path = (self.root / pathlib.Path(*self.target_group.parts)).resolve()
        resolved_root = self.root.resolve()
        try:
            self.group_path.relative_to(resolved_root)
        except ValueError as exc:
            raise ValueError("resolved target group escapes cgroup_root") from exc
        self.weight_path = self.group_path / "cpu.weight"

    def read_weight(self) -> int:
        return _validate_weight(self.weight_path.read_text(encoding="ascii").strip())

    def write_weight(self, value: int) -> None:
        validated = _validate_weight(value)
        self.weight_path.write_text(f"{validated}\n", encoding="ascii")


def _validate_weight(value: Union[int, str]) -> int:
    try:
        parsed = int(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"invalid cgroup v2 cpu.weight value: {value!r}") from exc
    if not 1 <= parsed <= 10000:
        raise ValueError("cgroup v2 cpu.weight must be in [1, 10000]")
    return parsed


def _atomic_write_json(path: pathlib.Path, payload: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.tmp")
    temporary.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    temporary.replace(path)


def observation_from_csv(path: pathlib.Path) -> LatencyObservation:
    """Read the last matching AMCL message-interval row from probe output."""
    with pathlib.Path(path).open("r", encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    matching = [
        row
        for row in rows
        if row.get("topic") == "/amcl_pose"
        and row.get("metric") in {"message_interval_ms", "inter_arrival_ms"}
    ]
    if not matching:
        raise ValueError("CSV contains no /amcl_pose message-interval observation")
    row = matching[-1]
    return LatencyObservation(
        topic=row["topic"],
        metric=row["metric"],
        p95_ms=float(row["p95_ms"]),
        sample_count=int(row["sample_count"]),
    )


def observation_from_json(payload: Mapping[str, Any]) -> LatencyObservation:
    """Read the first matching AMCL observation from probe summary JSON."""
    metrics = payload.get("metrics")
    if not isinstance(metrics, list):
        raise ValueError("JSON report must contain a metrics list")
    for row in metrics:
        if (
            isinstance(row, Mapping)
            and row.get("topic") == "/amcl_pose"
            and row.get("metric") in {"message_interval_ms", "inter_arrival_ms"}
        ):
            return LatencyObservation(
                topic=str(row["topic"]),
                metric=str(row["metric"]),
                p95_ms=float(row["p95_ms"]),
                sample_count=int(row["sample_count"]),
            )
    raise ValueError("JSON report contains no /amcl_pose message-interval observation")


class DegradeController:
    """Apply a hysteretic, reversible weight reduction to the RViz group."""

    def __init__(
        self,
        cgroup: CgroupV2Weight,
        state_file: pathlib.Path,
        *,
        threshold_ms: float,
        recovery_threshold_ms: Optional[float] = None,
        recovery_samples: int = 2,
        min_samples: int = 10,
        reduction_factor: float = 0.5,
        logger: Optional[logging.Logger] = None,
    ) -> None:
        if threshold_ms <= 0:
            raise ValueError("threshold_ms must be positive")
        recovery = threshold_ms * 0.8 if recovery_threshold_ms is None else recovery_threshold_ms
        if not 0 < recovery < threshold_ms:
            raise ValueError("recovery_threshold_ms must be positive and below threshold_ms")
        if recovery_samples < 1:
            raise ValueError("recovery_samples must be at least 1")
        if min_samples < 1:
            raise ValueError("min_samples must be at least 1")
        if not 0 < reduction_factor < 1:
            raise ValueError("reduction_factor must be greater than 0 and below 1")

        self.cgroup = cgroup
        self.state_file = pathlib.Path(state_file)
        self.threshold_ms = float(threshold_ms)
        self.recovery_threshold_ms = float(recovery)
        self.recovery_samples = recovery_samples
        self.min_samples = min_samples
        self.reduction_factor = float(reduction_factor)
        self.logger = logger or LOGGER
        self.state = self._load_state()
        if self.state.get("active"):
            try:
                _validate_weight(self.state["original_cpu_weight"])
            except (KeyError, ValueError) as exc:
                raise ValueError("active degrade state has no valid original_cpu_weight") from exc
            recorded_root = self.state.get("cgroup_root")
            recorded_group = self.state.get("target_group")
            if (
                recorded_root != str(self.cgroup.root)
                or recorded_group != str(self.cgroup.target_group)
            ):
                raise ValueError(
                    "active degrade state belongs to a different cgroup "
                    f"({recorded_root!r}/{recorded_group!r} != "
                    f"{str(self.cgroup.root)!r}/{str(self.cgroup.target_group)!r}); "
                    "restore the original group or resolve it before continuing"
                )

    def _load_state(self) -> Dict[str, Any]:
        if not self.state_file.exists():
            return self._empty_state()
        try:
            state = json.loads(self.state_file.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            self.logger.warning("cannot read degrade state %s: %s; treating as inactive", self.state_file, exc)
            return self._empty_state()
        if state.get("schema_version") != SCHEMA_VERSION:
            self.logger.warning("unsupported degrade state schema; treating as inactive")
            return self._empty_state()
        state.setdefault("active", False)
        state.setdefault("recovery_streak", 0)
        if state.get("active") and not state.get("phase"):
            # Backward-compatible default for state written by the first scaffold.
            state["phase"] = "degraded"
        return state

    @staticmethod
    def _empty_state() -> Dict[str, Any]:
        return {
            "schema_version": SCHEMA_VERSION,
            "active": False,
            "phase": "idle",
            "recovery_streak": 0,
            "updated_at_utc": None,
        }

    def _save_state(self) -> None:
        self.state["updated_at_utc"] = _utc_now()
        _atomic_write_json(self.state_file, self.state)

    def process(self, observation: LatencyObservation, *, dry_run: bool = False) -> ControlResult:
        """Consume one observation; invalid/noisy samples are ignored safely."""
        p95 = observation.p95_ms
        samples = observation.sample_count
        if not math.isfinite(p95) or p95 < 0 or samples < 0:
            self.logger.warning(
                "ignoring invalid AMCL observation p95_ms=%r sample_count=%r",
                p95,
                samples,
            )
            return ControlResult(
                Action.NONE,
                bool(self.state.get("active", False)),
                p95 if math.isfinite(p95) else None,
                None,
                None,
                "invalid observation ignored",
                dry_run=dry_run,
            )

        active = bool(self.state.get("active", False))
        current_weight = self.cgroup.read_weight()
        pending = self._complete_pending_transition(current_weight, p95, dry_run=dry_run)
        if pending is not None:
            return pending
        if samples < self.min_samples:
            return ControlResult(
                Action.NONE,
                active,
                p95,
                current_weight,
                current_weight,
                f"insufficient samples: {samples} < {self.min_samples}",
                dry_run=dry_run,
            )

        if p95 > self.threshold_ms:
            if active:
                self.state["recovery_streak"] = 0
                self.state["last_observation"] = self._observation_payload(observation)
                if not dry_run:
                    self._save_state()
                return ControlResult(
                    Action.NONE,
                    True,
                    p95,
                    current_weight,
                    current_weight,
                    "already degraded; weight is not reduced twice",
                    dry_run=dry_run,
                )

            original = current_weight
            reduced = max(1, int(original * self.reduction_factor))
            if reduced == original:
                return ControlResult(
                    Action.NONE,
                    False,
                    p95,
                    original,
                    reduced,
                    "weight already at minimum; no reversible reduction possible",
                    dry_run=dry_run,
                )
            if reduced > original:
                return ControlResult(
                    Action.NONE,
                    False,
                    p95,
                    original,
                    reduced,
                    "configured reduction_factor does not lower current weight; refusing to change",
                    dry_run=dry_run,
                )
            if dry_run:
                return ControlResult(
                    Action.DEGRADE,
                    False,
                    p95,
                    original,
                    reduced,
                    "dry-run: would reduce opportunistic cpu.weight; no cgroup write made",
                    dry_run=True,
                )
            if not dry_run:
                previous_state = dict(self.state)
                self.state.update(
                    {
                        "active": True,
                        "phase": "degrade_pending",
                        "cgroup_root": str(self.cgroup.root),
                        "target_group": str(self.cgroup.target_group),
                        "original_cpu_weight": original,
                        "applied_cpu_weight": reduced,
                        "mechanism": "cpu.weight",
                        "cpu_max_changed": False,
                        "recovery_streak": 0,
                        "trigger": self._observation_payload(observation),
                    }
                )
                try:
                    # Persist intent before the kernel write. If the process
                    # stops between these operations, the next invocation can
                    # finish the transition deterministically.
                    self._save_state()
                except OSError:
                    self.state = previous_state
                    raise
                self.cgroup.write_weight(reduced)
                self.state["phase"] = "degraded"
                self._save_state()
            return ControlResult(
                Action.DEGRADE,
                True,
                p95,
                original,
                reduced,
                "opportunistic cpu.weight reduced",
            )

        if active and p95 <= self.recovery_threshold_ms:
            streak = int(self.state.get("recovery_streak", 0)) + 1
            self.state["recovery_streak"] = streak
            self.state["last_observation"] = self._observation_payload(observation)
            if streak < self.recovery_samples:
                if not dry_run:
                    self._save_state()
                return ControlResult(
                    Action.NONE,
                    True,
                    p95,
                    current_weight,
                    current_weight,
                    f"recovery hysteresis: {streak}/{self.recovery_samples}",
                    dry_run=dry_run,
                )

            original = int(self.state["original_cpu_weight"])
            original = _validate_weight(original)
            if dry_run:
                return ControlResult(
                    Action.RESTORE,
                    True,
                    p95,
                    current_weight,
                    original,
                    "dry-run: would restore opportunistic cpu.weight; no state or cgroup write made",
                    dry_run=True,
                )
            if not dry_run:
                previous_phase = str(self.state.get("phase", "degraded"))
                self.state.update(
                    {
                        "phase": "restore_pending",
                        "recovery_streak": 0,
                        "last_recovery": self._observation_payload(observation),
                    }
                )
                try:
                    self._save_state()
                except OSError:
                    self.state["phase"] = previous_phase
                    raise
                self.cgroup.write_weight(original)
                self.state.update(
                    {
                        "active": False,
                        "phase": "idle",
                        "restored_cpu_weight": original,
                    }
                )
                self.state.pop("applied_cpu_weight", None)
                self._save_state()
            return ControlResult(
                Action.RESTORE,
                False,
                p95,
                current_weight,
                original,
                "opportunistic cpu.weight restored after recovery hysteresis",
            )

        if active:
            # Between recovery and trigger thresholds: keep the reduced profile.
            if not dry_run:
                self.state["recovery_streak"] = 0
                self.state["last_observation"] = self._observation_payload(observation)
                self._save_state()
            return ControlResult(
                Action.NONE,
                True,
                p95,
                current_weight,
                current_weight,
                "within hysteresis band; keep current state",
                dry_run=dry_run,
            )

        return ControlResult(
            Action.NONE,
            False,
            p95,
            current_weight,
            current_weight,
            "below trigger threshold",
            dry_run=dry_run,
        )

    def _complete_pending_transition(
        self,
        current_weight: int,
        p95_ms: float,
        *,
        dry_run: bool,
    ) -> Optional[ControlResult]:
        """Finish a kernel/state transition interrupted by a crash or signal."""
        if not self.state.get("active"):
            return None

        phase = str(self.state.get("phase", "degraded"))
        if phase == "degrade_pending":
            reduced = _validate_weight(self.state["applied_cpu_weight"])
            if not dry_run:
                self.cgroup.write_weight(reduced)
                self.state["phase"] = "degraded"
                self._save_state()
            return ControlResult(
                Action.DEGRADE,
                True,
                p95_ms,
                current_weight,
                reduced,
                "completed interrupted degrade transition",
                dry_run=dry_run,
            )

        if phase == "restore_pending":
            original = _validate_weight(self.state["original_cpu_weight"])
            if not dry_run:
                self.cgroup.write_weight(original)
                self.state.update(
                    {
                        "active": False,
                        "phase": "idle",
                        "restored_cpu_weight": original,
                    }
                )
                self.state.pop("applied_cpu_weight", None)
                self._save_state()
            return ControlResult(
                Action.RESTORE,
                False,
                p95_ms,
                current_weight,
                original,
                "completed interrupted restore transition",
                dry_run=dry_run,
            )

        if phase != "degraded":
            raise ValueError(f"unsupported degrade state phase: {phase!r}")
        return None

    @staticmethod
    def _observation_payload(observation: LatencyObservation) -> Dict[str, Any]:
        return dataclasses.asdict(observation)


def load_observation(path: pathlib.Path) -> LatencyObservation:
    suffix = pathlib.Path(path).suffix.lower()
    if suffix == ".json":
        payload = json.loads(pathlib.Path(path).read_text(encoding="utf-8"))
        return observation_from_json(payload)
    if suffix == ".csv":
        return observation_from_csv(path)
    raise ValueError("report must end in .json or .csv")


def load_degrade_config(path: pathlib.Path) -> Dict[str, Any]:
    raw = json.loads(pathlib.Path(path).read_text(encoding="utf-8"))
    if raw.get("schema_version") != 1:
        raise ValueError("task policy schema_version must be 1")
    section = raw.get("degrade", {})
    if not isinstance(section, Mapping):
        raise ValueError("config degrade section must be an object")
    return dict(section)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Reversible opportunistic-group cpu.weight control from latency_probe output."
    )
    parser.add_argument(
        "--config",
        type=pathlib.Path,
        default=DEFAULT_CONFIG_FILE,
        help="shared task policy config (default: %(default)s)",
    )
    parser.add_argument("--report", type=pathlib.Path, required=True, help="probe CSV or JSON")
    parser.add_argument(
        "--cgroup-root",
        type=pathlib.Path,
        required=True,
        help="cgroup v2 root containing the Go2 hierarchy (commonly /sys/fs/cgroup)",
    )
    parser.add_argument(
        "--target-group",
        default=None,
        help="relative cgroup path (default: go2_aios/<config degrade.target_group>)",
    )
    parser.add_argument(
        "--state-file",
        type=pathlib.Path,
        default=pathlib.Path("degrade_state.json"),
        help="persistent reversible-action state",
    )
    parser.add_argument(
        "--threshold-ms",
        type=float,
        default=None,
        help="AMCL P95 trigger (default from config)",
    )
    parser.add_argument(
        "--recovery-threshold-ms",
        type=float,
        default=None,
        help="AMCL P95 recovery threshold (default: 80%% of trigger)",
    )
    parser.add_argument("--recovery-samples", type=int, default=None)
    parser.add_argument("--min-samples", type=int, default=10)
    parser.add_argument("--max-age-seconds", type=float, default=300.0)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--verbose", action="store_true")
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.WARNING,
        format="%(levelname)s %(name)s: %(message)s",
    )
    try:
        if args.max_age_seconds > 0:
            report_age = dt.datetime.now().timestamp() - args.report.stat().st_mtime
            if report_age > args.max_age_seconds:
                raise ValueError(
                    f"latency report is stale ({report_age:.1f}s > {args.max_age_seconds:.1f}s)"
                )
        observation = load_observation(args.report)
        degrade_config = load_degrade_config(args.config)
        target_group = args.target_group
        if target_group is None:
            configured_group = str(degrade_config.get("target_group", "opportunistic"))
            target_group = f"go2_aios/{configured_group}"
        threshold_ms = (
            args.threshold_ms
            if args.threshold_ms is not None
            else float(degrade_config.get("threshold_ms", 200.0))
        )
        recovery_threshold_ms = (
            args.recovery_threshold_ms
            if args.recovery_threshold_ms is not None
            else (
                float(degrade_config["recover_ms"])
                if "recover_ms" in degrade_config
                else None
            )
        )
        recovery_samples = (
            args.recovery_samples
            if args.recovery_samples is not None
            else int(degrade_config.get("recover_windows", 2))
        )
        reduction_factor = float(degrade_config.get("reduction_factor", 0.5))
        cgroup = CgroupV2Weight(args.cgroup_root, target_group)
        controller = DegradeController(
            cgroup,
            args.state_file,
            threshold_ms=threshold_ms,
            recovery_threshold_ms=recovery_threshold_ms,
            recovery_samples=recovery_samples,
            min_samples=args.min_samples,
            reduction_factor=reduction_factor,
        )
        result = controller.process(observation, dry_run=args.dry_run)
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        parser.error(str(exc))
        return 2

    if args.json:
        print(json.dumps(result.as_dict(), ensure_ascii=False, indent=2))
    else:
        print(
            f"{result.action.value}: p95_ms={result.p95_ms} "
            f"cpu.weight={result.cpu_weight_before}->{result.cpu_weight_after} "
            f"active={result.active} ({result.message})"
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
