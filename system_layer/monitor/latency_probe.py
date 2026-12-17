# 对应第 2/3 段决策：用轻量话题探针采集 AMCL 到达间隔与控制话题周期，输出 P50/P95/P99。
"""Dependency-free statistics plus optional ROS 2 topic probing for Go2 Nav2.

The core measured quantity is monotonic receive-to-receive message interval.
When a message carries a Header stamp, the probe also reports header age as a
second, clearly named metric because clock-domain assumptions differ by setup.
"""

from __future__ import annotations

import argparse
import csv
import dataclasses
import datetime as dt
import json
import math
import pathlib
import statistics
import sys
import time
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple


SCHEMA_VERSION = 1
DEFAULT_TOPICS = ("/amcl_pose", "/cmd_vel")


@dataclasses.dataclass
class TopicSamples:
    topic: str
    receive_monotonic_s: List[float] = dataclasses.field(default_factory=list)
    header_age_ms: List[float] = dataclasses.field(default_factory=list)

    def add(self, monotonic_s: float, header_age_ms: Optional[float] = None) -> None:
        if not math.isfinite(monotonic_s):
            raise ValueError("monotonic timestamp must be finite")
        if self.receive_monotonic_s and monotonic_s < self.receive_monotonic_s[-1]:
            raise ValueError("monotonic timestamps must be non-decreasing")
        self.receive_monotonic_s.append(float(monotonic_s))
        if header_age_ms is not None and math.isfinite(header_age_ms):
            self.header_age_ms.append(float(header_age_ms))


def nearest_rank_percentile(values: Iterable[float], quantile: float) -> float:
    """Return a deterministic nearest-rank percentile (no SciPy dependency)."""
    ordered = sorted(float(value) for value in values)
    if not ordered:
        raise ValueError("percentile requires at least one sample")
    if not 0 < quantile <= 1:
        raise ValueError("quantile must be in (0, 1]")
    rank = max(1, math.ceil(quantile * len(ordered)))
    return ordered[rank - 1]


def summarize_topic(samples: TopicSamples) -> List[Dict[str, Any]]:
    """Build probe CSV/JSON rows for one topic."""
    rows: List[Dict[str, Any]] = []
    if len(samples.receive_monotonic_s) >= 2:
        intervals = [
            (current - previous) * 1000.0
            for previous, current in zip(
                samples.receive_monotonic_s, samples.receive_monotonic_s[1:]
            )
        ]
        median_interval = statistics.median(intervals)
        rows.append(
            _summary_row(
                samples.topic,
                "message_interval_ms",
                intervals,
                extra={
                    "median_ms": median_interval,
                    "max_abs_deviation_ms": max(
                        abs(value - median_interval) for value in intervals
                    ),
                    "stddev_ms": statistics.pstdev(intervals),
                },
            )
        )
    if samples.header_age_ms:
        rows.append(
            _summary_row(
                samples.topic,
                "header_age_ms",
                samples.header_age_ms,
                extra={},
            )
        )
    return rows


def _summary_row(
    topic: str,
    metric: str,
    values: Sequence[float],
    *,
    extra: Mapping[str, Any],
) -> Dict[str, Any]:
    row: Dict[str, Any] = {
        "timestamp_utc": _utc_now(),
        "topic": topic,
        "metric": metric,
        "sample_count": len(values),
        "p50_ms": round(nearest_rank_percentile(values, 0.50), 6),
        "p95_ms": round(nearest_rank_percentile(values, 0.95), 6),
        "p99_ms": round(nearest_rank_percentile(values, 0.99), 6),
    }
    row.update(
        {
            key: round(value, 6) if isinstance(value, float) else value
            for key, value in extra.items()
        }
    )
    return row


def _utc_now() -> str:
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat()


CSV_FIELDS = (
    "timestamp_utc",
    "topic",
    "metric",
    "sample_count",
    "p50_ms",
    "p95_ms",
    "p99_ms",
    "median_ms",
    "max_abs_deviation_ms",
    "stddev_ms",
)


def write_summary_csv(path: pathlib.Path, rows: Sequence[Mapping[str, Any]]) -> None:
    path = pathlib.Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=CSV_FIELDS)
        writer.writeheader()
        for row in rows:
            writer.writerow({key: row.get(key, "") for key in CSV_FIELDS})


def write_summary_json(
    path: pathlib.Path,
    rows: Sequence[Mapping[str, Any]],
    *,
    source: str,
) -> None:
    path = pathlib.Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "schema_version": SCHEMA_VERSION,
        "generated_at_utc": _utc_now(),
        "source": source,
        "metrics": list(rows),
    }
    path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def load_offline_csv(path: pathlib.Path) -> Dict[str, TopicSamples]:
    """Load rows shaped like ``topic,timestamp_s[,header_age_ms]``."""
    path = pathlib.Path(path)
    trails: Dict[str, TopicSamples] = {}
    with path.open("r", encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        required = {"topic", "timestamp_s"}
        if not reader.fieldnames or not required.issubset(reader.fieldnames):
            raise ValueError("offline input must contain topic,timestamp_s columns")
        for line_number, row in enumerate(reader, start=2):
            try:
                topic = str(row["topic"]).strip()
                timestamp = float(row["timestamp_s"])
                raw_age = str(row.get("header_age_ms", "")).strip()
                age = float(raw_age) if raw_age else None
            except (KeyError, TypeError, ValueError) as exc:
                raise ValueError(f"invalid offline row {line_number}: {exc}") from exc
            if not topic:
                raise ValueError(f"empty topic at offline row {line_number}")
            trails.setdefault(topic, TopicSamples(topic)).add(timestamp, age)
    if not trails:
        raise ValueError("offline input contains no data rows")
    return trails


class Ros2TopicProbe:
    """Lazy ROS 2 node wrapper; importing this module never requires rclpy."""

    def __init__(
        self,
        *,
        pose_topic: str,
        control_topic: str,
        control_type: str,
    ) -> None:
        self.pose_topic = pose_topic
        self.control_topic = control_topic
        self.control_type = control_type
        self.samples: Dict[str, TopicSamples] = {
            pose_topic: TopicSamples(pose_topic),
            control_topic: TopicSamples(control_topic),
        }
        self.node: Any = None
        self._ros_time_class: Any = None

    @staticmethod
    def _header_age_ms(message: Any, now: Any) -> Optional[float]:
        header = getattr(message, "header", None)
        stamp = getattr(header, "stamp", None)
        if stamp is None:
            return None
        seconds = float(getattr(stamp, "sec", 0)) + float(getattr(stamp, "nanosec", 0)) / 1e9
        if seconds <= 0:
            return None
        now_seconds = float(getattr(now, "nanoseconds", 0)) / 1e9
        age_ms = (now_seconds - seconds) * 1000.0
        if age_ms < 0:
            # A future header usually means the source and probe use different
            # clock domains; do not turn that into a misleading zero sample.
            return None
        return age_ms

    def run(self, *, duration_s: float, max_samples: int) -> Dict[str, TopicSamples]:
        import rclpy  # type: ignore[import-not-found]
        from geometry_msgs.msg import PoseWithCovarianceStamped, Twist, TwistStamped
        from rclpy.node import Node  # type: ignore[import-not-found]

        probe = self

        class ProbeNode(Node):  # type: ignore[misc, valid-type]
            def __init__(self) -> None:
                super().__init__("go2_aios_latency_probe")
                self._accepting = True
                self.create_subscription(
                    PoseWithCovarianceStamped,
                    probe.pose_topic,
                    self._on_pose,
                    20,
                )
                control_message = TwistStamped if probe.control_type == "twist_stamped" else Twist
                self.create_subscription(
                    control_message,
                    probe.control_topic,
                    self._on_control,
                    20,
                )

            def _record(self, topic: str, message: Any) -> None:
                if not self._accepting:
                    return
                trail = probe.samples[topic]
                if len(trail.receive_monotonic_s) >= max_samples:
                    return
                now = self.get_clock().now()
                age = probe._header_age_ms(message, now)
                trail.add(time.monotonic(), age)

            def _on_pose(self, message: Any) -> None:
                self._record(probe.pose_topic, message)

            def _on_control(self, message: Any) -> None:
                self._record(probe.control_topic, message)

            def stop(self) -> None:
                self._accepting = False

        rclpy.init()
        node = ProbeNode()
        self.node = node
        deadline = time.monotonic() + duration_s
        try:
            while time.monotonic() < deadline:
                rclpy.spin_once(node, timeout_sec=min(0.1, max(0.0, deadline - time.monotonic())))
                if all(
                    len(trail.receive_monotonic_s) >= max_samples
                    for trail in self.samples.values()
                ):
                    break
        finally:
            node.stop()
            node.destroy_node()
            if rclpy.ok():
                rclpy.shutdown()
        return self.samples


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Measure Go2 Nav2 topic arrival intervals and header age with P50/P95/P99."
    )
    parser.add_argument("--output", type=pathlib.Path, required=True, help="summary CSV output")
    parser.add_argument("--summary-json", type=pathlib.Path, help="optional summary JSON output")
    parser.add_argument("--offline-input", type=pathlib.Path, help="CSV: topic,timestamp_s[,header_age_ms]")
    parser.add_argument("--pose-topic", default="/amcl_pose")
    parser.add_argument("--control-topic", default="/cmd_vel")
    parser.add_argument(
        "--control-type",
        choices=("twist", "twist_stamped"),
        default="twist",
    )
    parser.add_argument("--duration", type=float, default=60.0, help="ROS capture seconds")
    parser.add_argument("--max-samples", type=int, default=5000, help="per-topic sample cap")
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        if args.offline_input:
            trails = load_offline_csv(args.offline_input)
            source = f"offline:{args.offline_input}"
        else:
            if args.duration <= 0 or args.max_samples <= 0:
                raise ValueError("--duration and --max-samples must be positive")
            trails = Ros2TopicProbe(
                pose_topic=args.pose_topic,
                control_topic=args.control_topic,
                control_type=args.control_type,
            ).run(duration_s=args.duration, max_samples=args.max_samples)
            source = "rclpy"
        rows: List[Dict[str, Any]] = []
        for topic in sorted(trails):
            if trails[topic].receive_monotonic_s:
                rows.extend(summarize_topic(trails[topic]))
        if not rows:
            raise ValueError(
                "no topic received at least two messages; increase --duration or check topics"
            )
        write_summary_csv(args.output, rows)
        if args.summary_json:
            write_summary_json(args.summary_json, rows, source=source)
    except (OSError, ValueError, ImportError, RuntimeError, json.JSONDecodeError) as exc:
        parser.error(str(exc))
        return 2

    for row in rows:
        print(
            f"{row['topic']} {row['metric']} n={row['sample_count']} "
            f"P50={row['p50_ms']:.3f}ms P95={row['p95_ms']:.3f}ms "
            f"P99={row['p99_ms']:.3f}ms"
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
