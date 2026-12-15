#!/usr/bin/env python3
"""Sample cgroup v2 cpu.stat and report host-normalized CPU usage."""

from __future__ import annotations

import argparse
import csv
import os
import re
import time
from datetime import datetime, timezone
from pathlib import Path


USAGE_RE = re.compile(r"^usage_usec\s+(\d+)$", re.MULTILINE)


def read_usage_usec(path: Path) -> int:
    text = path.read_text(encoding="ascii")
    match = USAGE_RE.search(text)
    if not match:
        raise ValueError(f"usage_usec missing from {path}")
    return int(match.group(1))


def read_weight(path: Path) -> str:
    try:
        return path.read_text(encoding="ascii").strip()
    except OSError:
        return ""


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--parent",
        type=Path,
        default=Path("/sys/fs/cgroup/go2_aios"),
        help="Parent cgroup containing leaf groups",
    )
    parser.add_argument(
        "--groups",
        nargs="+",
        default=["core", "essential", "opportunistic"],
        help="Leaf cgroup names to sample",
    )
    parser.add_argument("--interval", type=float, default=0.5)
    parser.add_argument("--duration", type=float, default=0.0, help="0 means until Ctrl-C")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()

    if args.interval <= 0:
        parser.error("--interval must be positive")

    groups = args.groups
    stat_paths = {group: args.parent / group / "cpu.stat" for group in groups}
    missing = [str(path) for path in stat_paths.values() if not path.is_file()]
    if missing:
        parser.error("cgroup cpu.stat not found: " + ", ".join(missing))

    args.output.parent.mkdir(parents=True, exist_ok=True)
    previous_time = time.monotonic()
    previous_usage = {group: read_usage_usec(path) for group, path in stat_paths.items()}
    online_cpus = os.cpu_count() or 1
    started = previous_time

    columns = [
        "timestamp_utc",
        "elapsed_s",
        "group",
        "usage_usec",
        "delta_usage_usec",
        "cpu_cores_used",
        "host_cpu_percent",
        "cpu_weight",
    ]

    with args.output.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=columns)
        writer.writeheader()
        stream.flush()
        try:
            while True:
                time.sleep(args.interval)
                now = time.monotonic()
                elapsed = now - previous_time
                timestamp = datetime.now(timezone.utc).isoformat(timespec="milliseconds")
                for group, path in stat_paths.items():
                    usage = read_usage_usec(path)
                    delta = max(0, usage - previous_usage[group])
                    cores = delta / (elapsed * 1_000_000)
                    host_percent = cores / online_cpus * 100.0
                    writer.writerow(
                        {
                            "timestamp_utc": timestamp,
                            "elapsed_s": f"{now - started:.3f}",
                            "group": group,
                            "usage_usec": usage,
                            "delta_usage_usec": delta,
                            "cpu_cores_used": f"{cores:.6f}",
                            "host_cpu_percent": f"{host_percent:.6f}",
                            "cpu_weight": read_weight(path.parent / "cpu.weight"),
                        }
                    )
                    previous_usage[group] = usage
                stream.flush()
                previous_time = now
                if args.duration > 0 and now - started >= args.duration:
                    break
        except KeyboardInterrupt:
            pass

    print(f"Wrote {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
