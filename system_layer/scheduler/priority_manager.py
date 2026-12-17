# 对应第 2 段决策：核心链路尝试 SCHED_FIFO，非核心链路使用 SCHED_OTHER，并保留失败降级策略。
"""Apply bounded Linux scheduler policies to explicitly identified Go2 ROS 2 tasks.

The manager intentionally targets one schedulable entity at a time. Linux
scheduling attributes are per-thread, so callers must pass an explicit TID or
opt in to ``--include-threads`` when a whole process is intended. This avoids
silently making every worker thread of a ROS 2 executor real-time.
"""

from __future__ import annotations

import argparse
import dataclasses
import json
import logging
import os
import pathlib
import sys
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple


LOGGER = logging.getLogger("go2_aios.priority_manager")
DEFAULT_POLICY_FILE = (
    pathlib.Path(__file__).resolve().parents[1] / "config" / "task_policy.json"
)


@dataclasses.dataclass(frozen=True)
class SchedulerPolicy:
    task: str
    description: str
    match_any: Tuple[str, ...]
    expected_policy: str
    priority: int
    fallback_policy: str
    fallback_priority: int
    nice: int
    thread_scope: str = "main_or_explicit"
    requires_explicit_thread: bool = False


@dataclasses.dataclass(frozen=True)
class SchedulerTarget:
    task: str
    pid: int
    source: str


@dataclasses.dataclass(frozen=True)
class ApplyResult:
    task: str
    pid: int
    source: str
    requested_policy: str
    requested_priority: int
    applied_policy: str
    applied_priority: int
    degraded: bool
    detail: str


def _linux_policy_name(name: str) -> int:
    normalized = name.upper()
    # Linux uapi/sched.h defines these stable numeric values.
    constants = {"SCHED_OTHER": 0, "SCHED_FIFO": 1, "SCHED_RR": 2}
    if normalized not in constants:
        raise ValueError(f"unsupported scheduler policy: {name}")
    return constants[normalized]


def _policy_name(value: int) -> str:
    constants = {0: "SCHED_OTHER", 1: "SCHED_FIFO", 2: "SCHED_RR"}
    return constants.get(value, f"UNKNOWN({value})")


def _default_set_scheduler(pid: int, policy: int, priority: int) -> None:
    setter = getattr(os, "sched_setscheduler", None)
    parameter_factory = getattr(os, "sched_param", None)
    if setter is None or parameter_factory is None:
        raise OSError("Linux scheduler APIs are unavailable on this platform")
    setter(pid, policy, parameter_factory(priority))


def load_policies(path: pathlib.Path = DEFAULT_POLICY_FILE) -> Dict[str, SchedulerPolicy]:
    """Load and validate the declarative policy table."""
    raw = json.loads(path.read_text(encoding="utf-8"))
    if raw.get("schema_version") != 1:
        raise ValueError("task policy schema_version must be 1")

    policies: Dict[str, SchedulerPolicy] = {}
    items: List[Mapping[str, Any]] = []
    if isinstance(raw.get("policies"), list):
        items.extend(raw["policies"])
    elif isinstance(raw.get("scheduler_policy"), Mapping):
        for group_name, group_items in raw["scheduler_policy"].items():
            if not isinstance(group_items, list):
                raise ValueError(f"scheduler_policy.{group_name} must be a list")
            for entry in group_items:
                if not isinstance(entry, Mapping):
                    raise ValueError(f"scheduler_policy.{group_name} entries must be objects")
                selector = entry.get("selector", {})
                if not isinstance(selector, Mapping):
                    raise ValueError("scheduler policy selector must be an object")
                normalized = dict(entry)
                process_name = str(selector.get("process_name", entry["task"]))
                normalized["task"] = process_name
                normalized["match_any"] = [process_name]
                normalized["expected_policy"] = entry["preferred_policy"]
                normalized["fallback_policy"] = entry.get("failure_policy", "SCHED_OTHER")
                normalized["fallback_priority"] = 0
                normalized["nice"] = int(entry.get("failure_nice", 0))
                selector_status = str(entry.get("status", "defined"))
                thread_name = str(selector.get("thread_name", "unresolved"))
                normalized["description"] = (
                    f"{entry['task']} [{group_name}; selector={process_name}; "
                    f"thread={thread_name}; status={selector_status}]"
                )
                normalized["thread_scope"] = (
                    "explicit_thread"
                    if selector.get("thread_name")
                    else "main_or_explicit"
                )
                items.append(normalized)
    else:
        raise ValueError("task policy file must contain policies or scheduler_policy")

    for item in items:
        requires_explicit_thread = bool(
            item.get("requires_explicit_thread")
            or item.get("thread_scope") == "explicit_thread"
        )
        policy = SchedulerPolicy(
            task=str(item["task"]),
            description=str(item.get("description", "")),
            match_any=tuple(str(pattern) for pattern in item.get("match_any", [])),
            expected_policy=str(item["expected_policy"]).upper(),
            priority=int(item["priority"]),
            fallback_policy=str(item.get("fallback_policy", "SCHED_OTHER")).upper(),
            fallback_priority=int(item.get("fallback_priority", 0)),
            nice=int(item.get("nice", 0)),
            thread_scope=str(item.get("thread_scope", "main_or_explicit")),
            requires_explicit_thread=requires_explicit_thread,
        )
        _validate_policy(policy)
        if policy.task in policies:
            raise ValueError(f"duplicate task policy: {policy.task}")
        policies[policy.task] = policy
    return policies


def _validate_policy(policy: SchedulerPolicy) -> None:
    supported = {"SCHED_OTHER", "SCHED_FIFO", "SCHED_RR"}
    realtime_names = {"SCHED_FIFO", "SCHED_RR"}
    for name, priority in (
        (policy.expected_policy, policy.priority),
        (policy.fallback_policy, policy.fallback_priority),
    ):
        if name not in supported:
            raise ValueError(f"unsupported scheduler policy: {name}")
        if name in realtime_names and priority <= 0:
            raise ValueError(f"{policy.task}: {name} priority must be positive")
        if name == "SCHED_OTHER" and priority != 0:
            raise ValueError(f"{policy.task}: SCHED_OTHER priority must be 0")
        if name in realtime_names and priority > 99:
            raise ValueError(f"{policy.task}: real-time priority must not exceed 99")
    if not -20 <= policy.nice <= 19:
        raise ValueError(f"{policy.task}: nice value must be in [-20, 19]")


class PriorityManager:
    """Apply scheduler policies while preserving a non-fatal fallback path."""

    def __init__(
        self,
        policies: Mapping[str, SchedulerPolicy],
        *,
        set_scheduler: Optional[Callable[[int, int, int], None]] = None,
        get_scheduler: Optional[Callable[[int], int]] = None,
        set_nice: Optional[Callable[[int, int], None]] = None,
        logger: Optional[logging.Logger] = None,
    ) -> None:
        self.policies = dict(policies)
        self._set_scheduler = set_scheduler or _default_set_scheduler
        self._get_scheduler = get_scheduler or getattr(os, "sched_getscheduler", None)
        self._set_nice = set_nice or getattr(os, "setpriority", None)
        self.logger = logger or LOGGER

    def policy_for(self, task: str) -> SchedulerPolicy:
        try:
            return self.policies[task]
        except KeyError as exc:
            available = ", ".join(sorted(self.policies))
            raise ValueError(f"unknown task {task!r}; available tasks: {available}") from exc

    def apply(self, target: SchedulerTarget) -> ApplyResult:
        """Apply the preferred policy, or its declared fallback, without raising."""
        policy = self.policy_for(target.task)

        try:
            self._apply_one(target.pid, policy.expected_policy, policy.priority, policy.nice)
            return ApplyResult(
                task=target.task,
                pid=target.pid,
                source=target.source,
                requested_policy=policy.expected_policy,
                requested_priority=policy.priority,
                applied_policy=policy.expected_policy,
                applied_priority=policy.priority,
                degraded=False,
                detail="preferred policy applied",
            )
        except OSError as preferred_error:
            self.logger.warning(
                "task=%s pid=%d preferred %s/%d failed: %s; falling back to %s/%d",
                target.task,
                target.pid,
                policy.expected_policy,
                policy.priority,
                preferred_error,
                policy.fallback_policy,
                policy.fallback_priority,
            )

        try:
            self._apply_one(
                target.pid,
                policy.fallback_policy,
                policy.fallback_priority,
                policy.nice if policy.fallback_policy == "SCHED_OTHER" else 0,
            )
            return ApplyResult(
                task=target.task,
                pid=target.pid,
                source=target.source,
                requested_policy=policy.expected_policy,
                requested_priority=policy.priority,
                applied_policy=policy.fallback_policy,
                applied_priority=policy.fallback_priority,
                degraded=True,
                detail="preferred policy unavailable; declared fallback applied",
            )
        except OSError as fallback_error:
            self.logger.warning(
                "task=%s pid=%d fallback %s/%d failed: %s; leaving task unchanged",
                target.task,
                target.pid,
                policy.fallback_policy,
                policy.fallback_priority,
                fallback_error,
            )
            return ApplyResult(
                task=target.task,
                pid=target.pid,
                source=target.source,
                requested_policy=policy.expected_policy,
                requested_priority=policy.priority,
                applied_policy="UNCHANGED",
                applied_priority=0,
                degraded=True,
                detail="preferred and fallback policies failed; task left unchanged",
            )

    def _apply_one(self, pid: int, policy_name: str, priority: int, nice: int) -> None:
        if pid <= 0:
            raise ValueError("PID/TID must be positive")
        if self._set_scheduler is None or self._get_scheduler is None:
            raise OSError("Linux scheduler APIs are unavailable on this platform")
        policy_number = _linux_policy_name(policy_name)
        self._set_scheduler(pid, policy_number, priority)
        observed = self._get_scheduler(pid)
        if observed != policy_number:
            raise OSError(
                f"scheduler verification failed for pid {pid}: "
                f"expected {_policy_name(policy_number)}, got {_policy_name(observed)}"
            )
        if policy_name == "SCHED_OTHER" and nice != 0:
            if self._set_nice is None:
                self.logger.warning("pid=%d nice=%d skipped: setpriority is unavailable", pid, nice)
                return
            try:
                self._set_nice(0, pid, nice)
            except OSError as nice_error:
                self.logger.warning(
                    "pid=%d SCHED_OTHER applied but nice=%d failed: %s",
                    pid,
                    nice,
                    nice_error,
                )


def _read_proc_cmdline(pid: int) -> str:
    raw = pathlib.Path(f"/proc/{pid}/cmdline").read_bytes()
    return " ".join(part.decode("utf-8", "replace") for part in raw.split(b"\0") if part)


def _matches_command_line(command_line: str, patterns: Iterable[str]) -> bool:
    arguments = [part for part in command_line.split(" ") if part]
    for pattern in patterns:
        if " " in pattern and pattern in command_line:
            return True
        if " " in pattern:
            continue
        for argument in arguments:
            path = pathlib.PurePosixPath(argument)
            if (
                path.name == pattern
                or pattern in path.parts
                or (pattern.startswith("/") and pattern in argument)
            ):
                return True
    return False


def discover_targets(
    policies: Mapping[str, SchedulerPolicy],
    *,
    include_threads: bool = False,
) -> List[SchedulerTarget]:
    """Find matching Linux tasks from /proc without invoking shell commands."""
    proc = pathlib.Path("/proc")
    if not proc.is_dir():
        raise RuntimeError("/proc is unavailable; target discovery requires Linux")

    ignored_pids = {os.getpid()}
    targets: List[SchedulerTarget] = []
    for pid_dir in proc.iterdir():
        if not pid_dir.name.isdigit() or int(pid_dir.name) in ignored_pids:
            continue
        pid = int(pid_dir.name)
        try:
            command_line = _read_proc_cmdline(pid)
        except (OSError, PermissionError):
            continue
        for policy in policies.values():
            if policy.requires_explicit_thread:
                # Selecting the process's main thread is not evidence that it is
                # the ROS 2 callback thread; require an operator-supplied TID.
                continue
            if not _matches_command_line(command_line, policy.match_any):
                continue
            targets.append(SchedulerTarget(policy.task, pid, f"/proc/{pid}/cmdline"))
            if include_threads:
                try:
                    thread_ids = sorted(
                        int(path.name)
                        for path in (pid_dir / "task").iterdir()
                        if path.name.isdigit()
                    )
                except OSError:
                    thread_ids = [pid]
                for tid in thread_ids:
                    if tid != pid:
                        targets.append(SchedulerTarget(policy.task, tid, f"/proc/{pid}/task/{tid}"))
            break
    return sorted(targets, key=lambda target: (target.task, target.pid))


def parse_targets(values: Iterable[str]) -> List[SchedulerTarget]:
    targets: List[SchedulerTarget] = []
    for value in values:
        try:
            task, raw_pid = value.rsplit("=", 1)
            pid = int(raw_pid)
        except ValueError as exc:
            raise argparse.ArgumentTypeError(
                f"target must have TASK=PID/TID form, got {value!r}"
            ) from exc
        if not task or pid <= 0:
            raise argparse.ArgumentTypeError(f"invalid target: {value!r}")
        targets.append(SchedulerTarget(task, pid, "cli"))
    return targets


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Apply Go2 edge-AIOS scheduler policies with safe fallback."
    )
    parser.add_argument(
        "--policy-file",
        type=pathlib.Path,
        default=DEFAULT_POLICY_FILE,
        help="JSON policy table (default: %(default)s)",
    )
    parser.add_argument(
        "--target",
        action="append",
        default=[],
        metavar="TASK=PID_OR_TID",
        help="explicit task target; may be repeated",
    )
    parser.add_argument(
        "--discover",
        action="store_true",
        help="match resolved process policies against /proc/<pid>/cmdline",
    )
    parser.add_argument(
        "--include-threads",
        action="store_true",
        help="with --discover, target every thread in each matched process",
    )
    parser.add_argument("--dry-run", action="store_true", help="validate and print without applying")
    parser.add_argument("--json", action="store_true", help="emit results as JSON")
    parser.add_argument("--verbose", action="store_true", help="enable informational logging")
    parser.epilog = (
        "Policies marked requires_explicit_thread are never auto-discovered; "
        "identify the callback TID and pass TASK=TID explicitly."
    )
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.WARNING,
        format="%(levelname)s %(name)s: %(message)s",
    )
    try:
        policies = load_policies(args.policy_file)
        targets = parse_targets(args.target)
        if args.discover:
            targets.extend(discover_targets(policies, include_threads=args.include_threads))
    except (OSError, ValueError, RuntimeError, argparse.ArgumentTypeError) as exc:
        parser.error(str(exc))
        return 2

    if not targets:
        parser.error("no targets supplied; use --target or --discover")
        return 2

    manager = PriorityManager(policies)
    results: List[ApplyResult] = []
    for target in targets:
        try:
            if args.dry_run:
                manager.policy_for(target.task)
                result = ApplyResult(
                    task=target.task,
                    pid=target.pid,
                    source=target.source,
                    requested_policy=manager.policy_for(target.task).expected_policy,
                    requested_priority=manager.policy_for(target.task).priority,
                    applied_policy="DRY_RUN",
                    applied_priority=0,
                    degraded=False,
                    detail="policy validated; no scheduler call made",
                )
            else:
                result = manager.apply(target)
        except ValueError as exc:
            LOGGER.warning("target=%s pid=%d rejected: %s", target.task, target.pid, exc)
            result = ApplyResult(
                task=target.task,
                pid=target.pid,
                source=target.source,
                requested_policy="INVALID",
                requested_priority=0,
                applied_policy="UNCHANGED",
                applied_priority=0,
                degraded=True,
                detail=str(exc),
            )
        results.append(result)

    payload = [dataclasses.asdict(result) for result in results]
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        for item in payload:
            print(
                "{task} pid={pid} {requested_policy}/{requested_priority} -> "
                "{applied_policy}/{applied_priority} degraded={degraded}".format(**item)
            )
    return 0


if __name__ == "__main__":
    sys.exit(main())
