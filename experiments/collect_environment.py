#!/usr/bin/env python3
"""Collect facts that must be identical or explicitly controlled across experiment runs."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import subprocess
from datetime import datetime
from pathlib import Path
from typing import Any


def run_command(command: list[str]) -> str:
    try:
        result = subprocess.run(
            command,
            check=False,
            capture_output=True,
            text=True,
            timeout=15,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return f"unavailable: {exc}"
    output = (result.stdout or result.stderr).strip()
    return output if output else f"empty (exit={result.returncode})"


def sha256_if_exists(paths: list[str]) -> dict[str, str]:
    hashes: dict[str, str] = {}
    for raw in paths:
        path = Path(raw)
        if not path.is_file():
            continue
        digest = hashlib.sha256()
        with path.open("rb") as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(chunk)
        hashes[str(path.resolve())] = digest.hexdigest()
    return hashes


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("environment_snapshot.json"),
        help="JSON output path",
    )
    parser.add_argument(
        "--hash-file",
        action="append",
        default=[],
        help="File to hash (for example the exact map YAML or nav2 params); repeatable",
    )
    args = parser.parse_args()

    snapshot: dict[str, Any] = {
        "captured_at_local": datetime.now().astimezone().isoformat(timespec="seconds"),
        "platform": platform.platform(),
        "python": platform.python_version(),
        "online_cpus": os.cpu_count(),
        "ros_distro": os.environ.get("ROS_DISTRO", "<unset>"),
        "kernel": run_command(["uname", "-a"]),
        "os_release": run_command(["sh", "-c", "cat /etc/os-release"]),
        "lscpu": run_command(["lscpu", "-e=CPU,CORE,SOCKET,NODE,ONLINE,MAXMHZ,MINMHZ"]),
        "cgroup_controllers": run_command(
            ["sh", "-c", "cat /sys/fs/cgroup/cgroup.controllers"]
        ),
        "cgroup_subtree_control": run_command(
            ["sh", "-c", "cat /sys/fs/cgroup/cgroup.subtree_control"]
        ),
        "git_commit": run_command(["git", "rev-parse", "HEAD"]),
        "git_status_short": run_command(["git", "status", "--short"]),
        "file_sha256": sha256_if_exists(args.hash_file),
    }

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(snapshot, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(f"Wrote environment snapshot to {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
