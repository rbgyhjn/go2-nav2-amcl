#!/usr/bin/env python3
# 第 2 段决策：在设置调度策略前记录 PID/TID、cgroup、允许 CPU 与调度状态，避免猜测回调线程。
"""Emit a read-only Linux process/thread map for cgroup and scheduler evidence."""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import io
import json
import os
import pathlib
import sys
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence


SCHEMA_VERSION = 1
CSV_FIELDS = (
    "captured_at_utc",
    "process_pid",
    "tid",
    "comm",
    "state",
    "cgroup",
    "processor",
    "cpus_allowed_list",
    "scheduler_policy",
    "rt_priority",
    "nice",
    "voluntary_ctxt_switches",
    "nonvoluntary_ctxt_switches",
    "wchan",
)
POLICY_NAMES = {
    0: "SCHED_OTHER",
    1: "SCHED_FIFO",
    2: "SCHED_RR",
    3: "SCHED_BATCH",
    5: "SCHED_IDLE",
    6: "SCHED_DEADLINE",
}


def utc_now() -> str:
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat()


def parse_status(text: str) -> Dict[str, Any]:
    fields: Dict[str, str] = {}
    for line in text.splitlines():
        if ":" in line:
            key, value = line.split(":", 1)
            fields[key.strip()] = value.strip()
    integer_fields = (
        "voluntary_ctxt_switches",
        "nonvoluntary_ctxt_switches",
    )
    for key in integer_fields:
        raw = fields.get(key, "")
        fields[key] = int(raw) if raw.isdigit() else None
    return {
        "comm": fields.get("Name", ""),
        "state": fields.get("State", ""),
        "cpus_allowed_list": fields.get("Cpus_allowed_list", ""),
        "voluntary_ctxt_switches": fields["voluntary_ctxt_switches"],
        "nonvoluntary_ctxt_switches": fields["nonvoluntary_ctxt_switches"],
    }


def parse_proc_stat(text: str) -> Dict[str, Any]:
    """Parse fields used for evidence from /proc/PID/task/TID/stat."""
    closing = text.rfind(")")
    if closing < 0:
        raise ValueError("invalid proc stat: missing closing parenthesis")
    opening = text.find("(")
    if opening < 0:
        raise ValueError("invalid proc stat: missing opening parenthesis")
    comm = text[opening + 1 : closing]
    rest = text[closing + 2 :].split()
    if len(rest) < 37:
        raise ValueError("invalid proc stat: fewer fields than expected")
    # Fields after comm: 3 state ... 39 processor. rest[0] is field 3.
    try:
        processor = int(rest[36])
    except (IndexError, ValueError) as exc:
        raise ValueError("invalid proc stat processor field") from exc
    return {
        "comm": comm,
        "state": rest[0],
        "processor": processor,
    }


def parse_cgroup(text: str) -> str:
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    for line in lines:
        parts = line.split(":", 2)
        if len(parts) == 3 and parts[1] == "":
            return parts[2]
    return lines[-1] if lines else ""


def parse_sched(text: str) -> Dict[str, Any]:
    values: Dict[str, Any] = {}
    for line in text.splitlines():
        if ":" not in line:
            continue
        key, raw = line.split(":", 1)
        raw = raw.strip()
        key = key.strip()
        if key in {"prio", "rt_priority", "policy"}:
            try:
                values[key] = int(raw)
            except ValueError:
                pass
    policy_number = values.get("policy")
    return {
        "scheduler_policy": POLICY_NAMES.get(
            policy_number, f"UNKNOWN({policy_number})"
        )
        if policy_number is not None
        else "",
        "rt_priority": values.get("rt_priority"),
        "priority": values.get("prio"),
    }


def read_text(path: pathlib.Path) -> str:
    return path.read_text(encoding="utf-8", errors="replace")


def read_nice(proc_root: pathlib.Path, process_pid: int, tid: int) -> Optional[int]:
    try:
        stat = read_text(proc_root / str(process_pid) / "task" / str(tid) / "stat")
    except OSError:
        try:
            stat = read_text(proc_root / str(tid) / "stat")
        except OSError:
            return None
    closing = stat.rfind(")")
    if closing < 0:
        return None
    rest = stat[closing + 2 :].split()
    # Field 19 nice; rest[0] is field 3, therefore index 16.
    try:
        return int(rest[16])
    except (IndexError, ValueError):
        return None


def read_thread(
    *,
    proc_root: pathlib.Path,
    process_pid: int,
    tid: int,
    captured_at: str,
) -> Dict[str, Any]:
    task_dir = proc_root / str(process_pid) / "task" / str(tid)
    process_dir = proc_root / str(process_pid)
    status = parse_status(read_text(task_dir / "status"))
    stat = parse_proc_stat(read_text(task_dir / "stat"))
    sched = parse_sched(read_text(task_dir / "sched"))
    try:
        cgroup = parse_cgroup(read_text(task_dir / "cgroup"))
    except OSError:
        cgroup = parse_cgroup(read_text(process_dir / "cgroup"))
    try:
        wchan = read_text(task_dir / "wchan").strip()
    except OSError:
        wchan = ""
    return {
        "captured_at_utc": captured_at,
        "process_pid": process_pid,
        "tid": tid,
        "comm": status["comm"] or stat["comm"],
        "state": status["state"],
        "cgroup": cgroup,
        "processor": stat["processor"],
        "cpus_allowed_list": status["cpus_allowed_list"],
        "scheduler_policy": sched["scheduler_policy"],
        "rt_priority": sched["rt_priority"],
        "nice": read_nice(proc_root, process_pid, tid),
        "voluntary_ctxt_switches": status["voluntary_ctxt_switches"],
        "nonvoluntary_ctxt_switches": status["nonvoluntary_ctxt_switches"],
        "wchan": wchan,
    }


def discover_processes(
    proc_root: pathlib.Path,
    process_names: Iterable[str],
) -> List[int]:
    wanted = [name.strip() for name in process_names if name.strip()]
    if not wanted:
        return []
    found: List[int] = []
    for entry in proc_root.iterdir():
        if not entry.name.isdigit():
            continue
        try:
            comm = read_text(entry / "comm").strip()
        except OSError:
            continue
        if comm in wanted:
            found.append(int(entry.name))
    return sorted(set(found))


def collect_rows(
    proc_root: pathlib.Path,
    pids: Iterable[int],
    *,
    captured_at: Optional[str] = None,
) -> List[Dict[str, Any]]:
    timestamp = captured_at or utc_now()
    rows: List[Dict[str, Any]] = []
    for raw_pid in sorted(set(int(value) for value in pids)):
        process_pid = int(raw_pid)
        if process_pid <= 0 or not (proc_root / str(process_pid)).is_dir():
            raise FileNotFoundError(f"process does not exist under {proc_root}: {process_pid}")
        task_root = proc_root / str(process_pid) / "task"
        tids = sorted(
            int(entry.name)
            for entry in task_root.iterdir()
            if entry.name.isdigit()
        )
        for tid in tids:
            rows.append(
                read_thread(
                    proc_root=proc_root,
                    process_pid=process_pid,
                    tid=tid,
                    captured_at=timestamp,
                )
            )
    return rows


def rows_to_csv(rows: Sequence[Mapping[str, Any]]) -> str:
    stream = io.StringIO(newline="")
    writer = csv.DictWriter(stream, fieldnames=CSV_FIELDS, lineterminator="\n")
    writer.writeheader()
    for row in rows:
        writer.writerow({field: row.get(field, "") for field in CSV_FIELDS})
    return stream.getvalue()


def format_output(rows: Sequence[Mapping[str, Any]], output_format: str) -> str:
    if output_format == "csv":
        return rows_to_csv(rows)
    payload = {
        "schema_version": SCHEMA_VERSION,
        "captured_at_utc": (
            rows[0].get("captured_at_utc") if rows else utc_now()
        ),
        "thread_count": len(rows),
        "threads": list(rows),
    }
    return json.dumps(payload, ensure_ascii=False, indent=2) + "\n"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pid", action="append", type=int, default=[])
    parser.add_argument(
        "--process-name",
        action="append",
        default=[],
        help="exact /proc/PID/comm value; repeatable",
    )
    parser.add_argument(
        "--proc-root",
        type=pathlib.Path,
        default=pathlib.Path("/proc"),
    )
    parser.add_argument("--format", choices=("csv", "json"), default="csv")
    parser.add_argument(
        "--output",
        type=pathlib.Path,
        help="output file; omit to write stdout",
    )
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.pid and any(value <= 0 for value in args.pid):
        parser.error("--pid values must be positive")
    if not args.pid and not args.process_name:
        parser.error("provide at least one --pid or --process-name")
    if not args.proc_root.is_dir():
        parser.error(f"proc root is unavailable: {args.proc_root}")
    try:
        discovered = discover_processes(args.proc_root, args.process_name)
        target_pids = sorted(set(args.pid + discovered))
        if not target_pids:
            parser.error("no matching process was found")
        rows = collect_rows(args.proc_root, target_pids)
        rendered = format_output(rows, args.format)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
        return 2
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(rendered, encoding="utf-8")
        print(f"Wrote {len(rows)} thread rows to {args.output}")
    else:
        sys.stdout.write(rendered)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
