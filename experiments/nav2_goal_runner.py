#!/usr/bin/env python3
# 第 4 段决策：用一致的 NavigateToPose 目标记录导航完成时间，避免手工点击引入组间偏差。
"""Send one Nav2 NavigateToPose goal and record its wall-clock completion result."""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import math
import pathlib
import sys
import time
from typing import Any, Mapping, Optional


CSV_FIELDS = (
    "run_id",
    "started_at_local",
    "goal_sent_monotonic_s",
    "goal_accepted_monotonic_s",
    "finished_at_local",
    "duration_s",
    "outcome",
    "goal_status",
    "result_code",
    "action",
    "frame_id",
    "x",
    "y",
    "yaw_deg",
    "notes",
)


def yaw_to_quaternion(yaw_rad: float) -> tuple[float, float]:
    return math.sin(yaw_rad / 2.0), math.cos(yaw_rad / 2.0)


def write_record(path: pathlib.Path, row: Mapping[str, Any]) -> None:
    path = pathlib.Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    exists = path.exists() and path.stat().st_size > 0
    with path.open("a", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=CSV_FIELDS)
        if not exists:
            writer.writeheader()
        writer.writerow({field: row.get(field, "") for field in CSV_FIELDS})


def base_record(args: argparse.Namespace, started: dt.datetime, run_id: str) -> dict[str, Any]:
    return {
        "run_id": run_id,
        "started_at_local": started.isoformat(timespec="seconds"),
        "goal_sent_monotonic_s": "",
        "goal_accepted_monotonic_s": "",
        "finished_at_local": "",
        "duration_s": "",
        "outcome": "",
        "goal_status": "",
        "result_code": "",
        "action": args.action,
        "frame_id": args.frame,
        "x": args.x,
        "y": args.y,
        "yaw_deg": args.yaw_deg,
        "notes": args.notes,
    }


def run_goal(args: argparse.Namespace) -> dict[str, Any]:
    """Execute one goal; rclpy is imported only on the real-hardware path."""
    started = dt.datetime.now().astimezone()
    run_id = f"{started.strftime('%Y%m%dT%H%M%S')}-{args.run_label}"
    record = base_record(args, started, run_id)
    if args.dry_run:
        record["outcome"] = "DRY_RUN"
        record["finished_at_local"] = dt.datetime.now().astimezone().isoformat(
            timespec="seconds"
        )
        record["notes"] = "; ".join(filter(None, [args.notes, "dry_run_no_ros_call"]))
        return record

    import rclpy  # type: ignore[import-not-found]
    from action_msgs.msg import GoalStatus  # type: ignore[import-not-found]
    from geometry_msgs.msg import PoseStamped  # type: ignore[import-not-found]
    from nav2_msgs.action import NavigateToPose  # type: ignore[import-not-found]
    from rclpy.action import ActionClient  # type: ignore[import-not-found]

    rclpy.init()
    node = rclpy.create_node("go2_aios_goal_runner")
    client = ActionClient(node, NavigateToPose, args.action)
    status_names: dict[int, str] = {
        getattr(GoalStatus, "STATUS_UNKNOWN", 0): "UNKNOWN",
        getattr(GoalStatus, "STATUS_ACCEPTED", 1): "ACCEPTED",
        getattr(GoalStatus, "STATUS_EXECUTING", 2): "EXECUTING",
        getattr(GoalStatus, "STATUS_CANCELING", 3): "CANCELING",
        getattr(GoalStatus, "STATUS_SUCCEEDED", 4): "SUCCEEDED",
        getattr(GoalStatus, "STATUS_CANCELED", 5): "CANCELED",
        getattr(GoalStatus, "STATUS_ABORTED", 6): "ABORTED",
    }

    try:
        if not client.wait_for_server(timeout_sec=args.server_timeout):
            record["outcome"] = "SERVER_UNAVAILABLE"
            record["goal_status"] = "NOT_SENT"
            return record

        goal = NavigateToPose.Goal()
        goal.pose = PoseStamped()
        goal.pose.header.frame_id = args.frame
        goal.pose.header.stamp = node.get_clock().now().to_msg()
        goal.pose.pose.position.x = args.x
        goal.pose.pose.position.y = args.y
        goal.pose.pose.position.z = 0.0
        qz, qw = yaw_to_quaternion(math.radians(args.yaw_deg))
        goal.pose.pose.orientation.z = qz
        goal.pose.pose.orientation.w = qw

        sent_monotonic = time.monotonic()
        record["goal_sent_monotonic_s"] = f"{sent_monotonic:.6f}"
        send_future = client.send_goal_async(goal)
        rclpy.spin_until_future_complete(node, send_future, timeout_sec=args.server_timeout)
        if not send_future.done() or send_future.result() is None:
            record["outcome"] = "ACCEPTANCE_TIMEOUT"
            record["goal_status"] = "UNKNOWN"
            return record

        goal_handle = send_future.result()
        if not goal_handle.accepted:
            record["outcome"] = "REJECTED"
            record["goal_status"] = "REJECTED"
            return record

        record["goal_accepted_monotonic_s"] = f"{time.monotonic():.6f}"
        result_future = goal_handle.get_result_async()
        deadline = sent_monotonic + args.timeout
        while rclpy.ok() and not result_future.done() and time.monotonic() < deadline:
            rclpy.spin_once(node, timeout_sec=min(0.1, max(0.0, deadline - time.monotonic())))

        if result_future.done() and result_future.result() is not None:
            wrapped = result_future.result()
            status_code = int(wrapped.status)
            status_name = status_names.get(status_code, f"UNKNOWN({status_code})")
            record["goal_status"] = status_name
            record["result_code"] = int(getattr(wrapped.result, "error_code", 0))
            record["outcome"] = {
                "SUCCEEDED": "SUCCEEDED",
                "CANCELED": "CANCELED",
                "ABORTED": "ABORTED",
            }.get(status_name, status_name)
        else:
            record["outcome"] = "TIMEOUT"
            record["goal_status"] = "CANCEL_REQUESTED_AFTER_TIMEOUT"
            cancel_future = goal_handle.cancel_goal_async()
            rclpy.spin_until_future_complete(node, cancel_future, timeout_sec=2.0)
        return record
    finally:
        finished_monotonic = time.monotonic()
        finished_wall = dt.datetime.now().astimezone()
        record["finished_at_local"] = finished_wall.isoformat(timespec="seconds")
        sent = record.get("goal_sent_monotonic_s")
        if sent not in {"", None}:
            record["duration_s"] = f"{finished_monotonic - float(sent):.6f}"
        client.destroy()
        node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--x", type=float, required=True)
    parser.add_argument("--y", type=float, required=True)
    parser.add_argument("--yaw-deg", type=float, required=True)
    parser.add_argument("--frame", default="map")
    parser.add_argument("--action", default="navigate_to_pose")
    parser.add_argument("--server-timeout", type=float, default=30.0)
    parser.add_argument("--timeout", type=float, default=300.0)
    parser.add_argument("--run-label", default="run")
    parser.add_argument("--notes", default="")
    parser.add_argument("--output", type=pathlib.Path, required=True)
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="write a DRY_RUN CSV row without importing ROS 2",
    )
    return parser


def main(argv: Optional[list[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.server_timeout <= 0 or args.timeout <= 0:
        parser.error("--server-timeout and --timeout must be positive")
    try:
        record = run_goal(args)
        write_record(args.output, record)
    except (ImportError, OSError, RuntimeError) as exc:
        parser.error(str(exc))
        return 2
    print(
        f"{record['run_id']}: outcome={record['outcome']} "
        f"duration_s={record['duration_s'] or 'n/a'} output={args.output}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
