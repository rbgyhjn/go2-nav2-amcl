#!/usr/bin/env python3
# 第 2 段决策：在修改 cgroup 或调度策略前，只读核验目标 Linux 平台与控制器能力。
"""Collect a deployment snapshot and emit blocking preflight findings."""

from __future__ import annotations

import argparse
import datetime as dt
import importlib.util
import json
import os
import pathlib
import platform
import shutil
import subprocess
import sys
from typing import Any, Dict, List, Mapping, Optional, Sequence


SCHEMA_VERSION = 1
GROUPS = ("core", "essential", "opportunistic")
REQUIRED_SOURCE_FILES = (
    "src/go2_navigation2/config/nav2_params.yaml",
    "src/go2_navigation2/launch/go2_nav2.launch.py",
    "src/go2_navigation2/maps/my_room.yaml",
    "src/go2_navigation2/maps/my_room.pgm",
)
ROS_PACKAGES = ("nav2_amcl", "nav2_controller", "nav2_planner")


def utc_now() -> str:
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat()


def read_text(path: pathlib.Path) -> Optional[str]:
    try:
        return path.read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return None


def parse_os_release(text: Optional[str]) -> str:
    if not text:
        return ""
    values: Dict[str, str] = {}
    for line in text.splitlines():
        if "=" not in line or line.lstrip().startswith("#"):
            continue
        key, value = line.split("=", 1)
        values[key.strip()] = value.strip().strip('"')
    return values.get("PRETTY_NAME") or values.get("NAME") or ""


def run_command(command: Sequence[str], timeout: float = 15.0) -> Dict[str, Any]:
    try:
        completed = subprocess.run(
            list(command),
            check=False,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return {"returncode": None, "stdout": "", "stderr": str(exc)}
    return {
        "returncode": completed.returncode,
        "stdout": completed.stdout.strip(),
        "stderr": completed.stderr.strip(),
    }


def inspect_group(parent: pathlib.Path, group: str) -> Dict[str, Any]:
    path = parent / group
    cpu_list = read_text(path / "cpuset.cpus")
    weight = read_text(path / "cpu.weight")
    procs_text = read_text(path / "cgroup.procs")
    procs = [
        int(line)
        for line in (procs_text or "").splitlines()
        if line.strip().isdigit()
    ]
    return {
        "exists": path.is_dir(),
        "cpuset_cpus": cpu_list or "",
        "cpu_weight": int(weight) if weight and weight.isdigit() else None,
        "process_count": len(procs),
        "processes": procs,
    }


def build_snapshot(
    *,
    cgroup_root: pathlib.Path,
    repo_root: pathlib.Path,
    skip_ros: bool = False,
) -> Dict[str, Any]:
    cgroup_root = cgroup_root.resolve()
    controllers = read_text(cgroup_root / "cgroup.controllers") or ""
    subtree = read_text(cgroup_root / "cgroup.subtree_control") or ""
    parent = cgroup_root / "go2_aios"
    os_release = read_text(pathlib.Path("/etc/os-release"))
    lscpu_path = shutil.which("lscpu")
    lscpu = run_command([lscpu_path, "-e=CPU,CORE,SOCKET,NODE,ONLINE,MAXMHZ"]) if lscpu_path else None

    executables = {
        name: shutil.which(name)
        for name in ("ros2", "colcon", "taskset", "lscpu")
    }
    ros_packages: Dict[str, Dict[str, Any]] = {}
    if not skip_ros and executables.get("ros2"):
        for package in ROS_PACKAGES:
            ros_packages[package] = run_command(
                [executables["ros2"], "pkg", "prefix", package],
                timeout=15.0,
            )

    affinity_count: Optional[int] = None
    try:
        affinity_count = len(os.sched_getaffinity(0))
    except (AttributeError, OSError):
        pass

    return {
        "schema_version": SCHEMA_VERSION,
        "captured_at_utc": utc_now(),
        "platform": {
            "system": platform.system(),
            "release": platform.release(),
            "machine": platform.machine(),
            "python": platform.python_version(),
            "os_release": parse_os_release(os_release),
            "uid": os.getuid() if hasattr(os, "getuid") else None,
        },
        "cpu": {
            "logical_count": os.cpu_count(),
            "affinity_count": affinity_count,
            "lscpu": lscpu,
        },
        "proc_available": pathlib.Path("/proc").is_dir(),
        "cgroup": {
            "root": str(cgroup_root),
            "mounted_v2": (cgroup_root / "cgroup.controllers").is_file(),
            "controllers": [item for item in controllers.split() if item],
            "subtree_control": [item for item in subtree.split() if item],
            "root_writable": os.access(cgroup_root, os.W_OK),
            "subtree_writable": os.access(
                cgroup_root / "cgroup.subtree_control", os.W_OK
            ),
            "parent_exists": parent.is_dir(),
            "groups": {group: inspect_group(parent, group) for group in GROUPS},
        },
        "executables": executables,
        "python_modules": {
            "rclpy": importlib.util.find_spec("rclpy") is not None,
        },
        "ros_packages": ros_packages,
        "source_files": {
            relative: (repo_root / relative).is_file()
            for relative in REQUIRED_SOURCE_FILES
        },
    }


def _check(
    checks: List[Dict[str, Any]],
    check_id: str,
    status: str,
    blocking: bool,
    detail: str,
    evidence: Any = None,
) -> None:
    checks.append(
        {
            "id": check_id,
            "status": status,
            "blocking": blocking,
            "detail": detail,
            "evidence": evidence,
        }
    )


def evaluate_snapshot(
    snapshot: Mapping[str, Any],
    *,
    expected_cpus: int = 8,
    allow_non8: bool = False,
    skip_ros: bool = False,
) -> Dict[str, Any]:
    """Evaluate a collected snapshot. Never infer a successful check from absence."""
    checks: List[Dict[str, Any]] = []
    platform_info = snapshot.get("platform", {})
    system_name = platform_info.get("system")
    _check(
        checks,
        "linux",
        "pass" if system_name == "Linux" else "fail",
        system_name != "Linux",
        f"platform.system()={system_name!r}",
    )

    cpu_info = snapshot.get("cpu", {})
    online = cpu_info.get("logical_count")
    affinity = cpu_info.get("affinity_count")
    cpu_matches = online == expected_cpus
    if affinity is not None and affinity != expected_cpus:
        cpu_matches = False
    cpu_status = "pass" if cpu_matches else ("warn" if allow_non8 else "fail")
    _check(
        checks,
        "cpu_topology",
        cpu_status,
        not cpu_matches and not allow_non8,
        f"expected {expected_cpus} logical CPUs; os.cpu_count()={online}, affinity_count={affinity}; run `lscpu -e` and override cpusets after review",
        {"lscpu": cpu_info.get("lscpu")},
    )

    proc_available = bool(snapshot.get("proc_available"))
    _check(
        checks,
        "procfs",
        "pass" if proc_available else "fail",
        not proc_available,
        "/proc is available" if proc_available else "/proc is unavailable; pid/tid checks cannot run",
    )

    cgroup = snapshot.get("cgroup", {})
    mounted = bool(cgroup.get("mounted_v2"))
    controllers = set(cgroup.get("controllers") or [])
    needed = {"cpu", "cpuset"}
    missing = sorted(needed - controllers)
    _check(
        checks,
        "cgroup_v2",
        "pass" if mounted else "fail",
        not mounted,
        "cgroup v2 controllers file is readable"
        if mounted
        else "cgroup v2 is not mounted at the configured root",
        {"root": cgroup.get("root")},
    )
    _check(
        checks,
        "cgroup_controllers",
        "pass" if not missing else "fail",
        bool(missing),
        "cpu and cpuset controllers are available"
        if not missing
        else f"missing cgroup controllers: {', '.join(missing)}",
        {"available": sorted(controllers)},
    )
    writable = bool(
        cgroup.get("root_writable") and cgroup.get("subtree_writable")
    )
    _check(
        checks,
        "cgroup_write_access",
        "pass" if writable else "fail",
        not writable,
        "cgroup root appears writable" if writable else "cgroup root is not writable; run target checks with the intended privilege",
    )

    groups = cgroup.get("groups") or {}
    if cgroup.get("parent_exists"):
        bad_groups = [
            group
            for group in GROUPS
            if not groups.get(group, {}).get("exists")
            or not groups.get(group, {}).get("cpuset_cpus")
            or groups.get(group, {}).get("cpu_weight") is None
        ]
        _check(
            checks,
            "go2_aios_hierarchy",
            "pass" if not bad_groups else "warn",
            False,
            "existing go2_aios hierarchy has cpuset and weight values"
            if not bad_groups
            else f"existing hierarchy is incomplete for: {', '.join(bad_groups)}; setup_groups.sh --apply can repair it",
            groups,
        )
    else:
        _check(
            checks,
            "go2_aios_hierarchy",
            "warn",
            False,
            "go2_aios hierarchy does not exist yet; this is expected before setup_groups.sh --apply",
        )

    source_files = snapshot.get("source_files", {})
    missing_sources = [
        relative
        for relative in REQUIRED_SOURCE_FILES
        if not source_files.get(relative, False)
    ]
    _check(
        checks,
        "source_files",
        "pass" if not missing_sources else "fail",
        bool(missing_sources),
        "Go2 navigation configuration and map files are present"
        if not missing_sources
        else f"missing source files: {', '.join(missing_sources)}",
    )

    if skip_ros:
        _check(
            checks,
            "ros2_runtime",
            "skipped",
            False,
            "ROS 2 runtime checks skipped by explicit --skip-ros",
        )
    else:
        executables = snapshot.get("executables", {})
        modules = snapshot.get("python_modules", {})
        ros_packages = snapshot.get("ros_packages", {})
        failed_packages = [
            package
            for package in ROS_PACKAGES
            if ros_packages.get(package, {}).get("returncode") != 0
        ]
        ros_ok = bool(executables.get("ros2")) and bool(modules.get("rclpy"))
        _check(
            checks,
            "ros2_runtime",
            "pass" if ros_ok else "fail",
            not ros_ok,
            "ros2 and rclpy are available"
            if ros_ok
            else "ros2 and/or rclpy is unavailable; source the ROS 2 Humble workspace first",
            {
                "ros2": executables.get("ros2"),
                "rclpy": modules.get("rclpy"),
            },
        )
        _check(
            checks,
            "nav2_packages",
            "pass" if not failed_packages else "fail",
            bool(failed_packages),
            "Nav2 AMCL/controller/planner packages resolve"
            if not failed_packages
            else f"Nav2 packages not found: {', '.join(failed_packages)}",
            ros_packages,
        )

    failed = [check for check in checks if check["status"] == "fail"]
    warnings = [check for check in checks if check["status"] == "warn"]
    status = "fail" if failed else ("warn" if warnings else "pass")
    return {
        "schema_version": SCHEMA_VERSION,
        "evaluated_at_utc": utc_now(),
        "status": status,
        "blocking_failures": [check["id"] for check in failed],
        "warning_ids": [check["id"] for check in warnings],
        "checks": checks,
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--cgroup-root",
        type=pathlib.Path,
        default=pathlib.Path("/sys/fs/cgroup"),
    )
    parser.add_argument(
        "--repo-root",
        type=pathlib.Path,
        default=pathlib.Path(__file__).resolve().parents[2],
    )
    parser.add_argument("--expected-cpus", type=int, default=8)
    parser.add_argument(
        "--allow-non8",
        action="store_true",
        help="downgrade the 8-CPU mismatch to a warning after explicit topology review",
    )
    parser.add_argument(
        "--skip-ros",
        action="store_true",
        help="skip ROS 2/rclpy/Nav2 checks for a host-only inspection",
    )
    parser.add_argument("--output", type=pathlib.Path)
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    if args.expected_cpus <= 0:
        raise SystemExit("--expected-cpus must be positive")
    snapshot = build_snapshot(
        cgroup_root=args.cgroup_root,
        repo_root=args.repo_root,
        skip_ros=args.skip_ros,
    )
    report = {
        "schema_version": SCHEMA_VERSION,
        "snapshot": snapshot,
        "evaluation": evaluate_snapshot(
            snapshot,
            expected_cpus=args.expected_cpus,
            allow_non8=args.allow_non8,
            skip_ros=args.skip_ros,
        ),
    }
    rendered = json.dumps(report, ensure_ascii=False, indent=2) + "\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(rendered, encoding="utf-8")
        print(f"Wrote preflight report to {args.output}")
    else:
        sys.stdout.write(rendered)
    return 0 if report["evaluation"]["status"] != "fail" else 1


if __name__ == "__main__":
    raise SystemExit(main())
