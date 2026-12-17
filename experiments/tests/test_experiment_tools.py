from __future__ import annotations

import csv
import importlib.util
import math
import tempfile
import unittest
from pathlib import Path


EXPERIMENTS_DIR = Path(__file__).resolve().parents[1]


def load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class SummarizeMetricsTests(unittest.TestCase):
    def test_linear_percentile(self) -> None:
        module = load_module("summarize_metrics", EXPERIMENTS_DIR / "summarize_metrics.py")
        values = [1.0, 2.0, 4.0, 8.0, 16.0]
        self.assertEqual(module.percentile_linear(values, 0.5), 4.0)
        self.assertAlmostEqual(module.percentile_linear(values, 0.95), 14.4)

    def test_cli_skips_non_numeric_rows(self) -> None:
        module = load_module("summarize_metrics", EXPERIMENTS_DIR / "summarize_metrics.py")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "raw.csv"
            with source.open("w", newline="", encoding="utf-8") as stream:
                writer = csv.DictWriter(
                    stream,
                    fieldnames=["run_id", "group", "metric", "value", "unit", "notes"],
                )
                writer.writeheader()
                writer.writerow(
                    {
                        "run_id": "1",
                        "group": "Baseline",
                        "metric": "amcl_ms",
                        "value": "10",
                        "unit": "ms",
                        "notes": "synthetic_test",
                    }
                )
                writer.writerow(
                    {
                        "run_id": "2",
                        "group": "Baseline",
                        "metric": "amcl_ms",
                        "value": "20",
                        "unit": "ms",
                        "notes": "synthetic_test",
                    }
                )
                writer.writerow(
                    {
                        "run_id": "3",
                        "group": "Baseline",
                        "metric": "amcl_ms",
                        "value": "待实测",
                        "unit": "ms",
                        "notes": "",
                    }
                )

            grouped = module.grouped_rows(source)
            values, skipped = module.numeric_values(next(iter(grouped.values())))
            self.assertEqual(values, [10.0, 20.0])
            self.assertEqual(skipped, 1)


class CgroupCollectorTests(unittest.TestCase):
    def test_reads_usage_from_cpu_stat(self) -> None:
        module = load_module("collect_cgroup_cpu", EXPERIMENTS_DIR / "collect_cgroup_cpu.py")
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "cpu.stat"
            path.write_text("usage_usec 123456\nnr_periods 7\n", encoding="ascii")
            self.assertEqual(module.read_usage_usec(path), 123456)


class GoalRunnerTests(unittest.TestCase):
    def test_yaw_to_quaternion(self) -> None:
        module = load_module("nav2_goal_runner", EXPERIMENTS_DIR / "nav2_goal_runner.py")
        qz, qw = module.yaw_to_quaternion(math.radians(90.0))
        self.assertAlmostEqual(qz, math.sqrt(0.5))
        self.assertAlmostEqual(qw, math.sqrt(0.5))

    def test_dry_run_creates_single_csv_header(self) -> None:
        module = load_module("nav2_goal_runner", EXPERIMENTS_DIR / "nav2_goal_runner.py")
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "goal.csv"
            code = module.main(
                [
                    "--x",
                    "1.0",
                    "--y",
                    "2.0",
                    "--yaw-deg",
                    "90",
                    "--dry-run",
                    "--run-label",
                    "synthetic",
                    "--output",
                    str(output),
                ]
            )
            self.assertEqual(code, 0)
            with output.open(newline="", encoding="utf-8") as stream:
                rows = list(csv.DictReader(stream))
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["outcome"], "DRY_RUN")
            self.assertEqual(rows[0]["frame_id"], "map")


if __name__ == "__main__":
    unittest.main()
