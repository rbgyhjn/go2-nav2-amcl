#!/usr/bin/env python3
"""Build the required four-column summary and an extended percentile table."""

from __future__ import annotations

import argparse
import csv
import math
import statistics
from collections import defaultdict
from pathlib import Path
from typing import Iterable


def percentile_linear(values: list[float], probability: float) -> float:
    if not values:
        raise ValueError("percentile requires at least one value")
    ordered = sorted(values)
    if len(ordered) == 1:
        return ordered[0]
    position = (len(ordered) - 1) * probability
    lower = math.floor(position)
    upper = math.ceil(position)
    if lower == upper:
        return ordered[lower]
    fraction = position - lower
    return ordered[lower] + fraction * (ordered[upper] - ordered[lower])


def grouped_rows(input_path: Path) -> dict[tuple[str, str], list[dict[str, str]]]:
    grouped: dict[tuple[str, str], list[dict[str, str]]] = defaultdict(list)
    with input_path.open(newline="", encoding="utf-8-sig") as stream:
        reader = csv.DictReader(stream)
        required = {"run_id", "group", "metric", "value"}
        if reader.fieldnames is None or not required.issubset(reader.fieldnames):
            raise ValueError(
                f"input must contain {sorted(required)}; got {reader.fieldnames}"
            )
        for row in reader:
            key = (row["group"].strip(), row["metric"].strip())
            grouped[key].append(row)
    return grouped


def numeric_values(rows: Iterable[dict[str, str]]) -> tuple[list[float], int]:
    values: list[float] = []
    skipped = 0
    for row in rows:
        try:
            value = float(row["value"])
        except (TypeError, ValueError):
            skipped += 1
            continue
        if not math.isfinite(value):
            skipped += 1
            continue
        values.append(value)
    return values, skipped


def unique_notes(rows: Iterable[dict[str, str]]) -> str:
    notes = {row.get("notes", "").strip() for row in rows}
    notes.discard("")
    return "; ".join(sorted(notes))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path, help="Long-form raw CSV")
    parser.add_argument(
        "--summary-zh",
        type=Path,
        default=Path("experiment_summary_zh.csv"),
        help="Required template schema output",
    )
    parser.add_argument(
        "--summary-extended",
        type=Path,
        default=Path("experiment_summary_extended.csv"),
        help="Extended P50/P99 output",
    )
    args = parser.parse_args()

    grouped = grouped_rows(args.input)
    zh_path = args.summary_zh
    ext_path = args.summary_extended
    zh_path.parent.mkdir(parents=True, exist_ok=True)
    ext_path.parent.mkdir(parents=True, exist_ok=True)

    with zh_path.open("w", newline="", encoding="utf-8-sig") as zh_stream, ext_path.open(
        "w", newline="", encoding="utf-8-sig"
    ) as ext_stream:
        zh_writer = csv.writer(zh_stream)
        ext_writer = csv.writer(ext_stream)
        zh_writer.writerow(["组别", "指标", "均值", "P95", "样本数", "备注"])
        ext_writer.writerow(
            [
                "group",
                "metric",
                "unit",
                "mean",
                "stddev",
                "p50",
                "p95",
                "p99",
                "n",
                "skipped_non_numeric",
                "notes",
            ]
        )

        for (group, metric), rows in sorted(grouped.items()):
            values, skipped = numeric_values(rows)
            notes = unique_notes(rows)
            if skipped:
                notes = "; ".join(filter(None, [notes, f"skipped_non_numeric={skipped}"]))
            if not values:
                zh_writer.writerow([group, metric, "", "", 0, notes])
                ext_writer.writerow([group, metric, "", "", "", "", "", "", 0, skipped, notes])
                continue
            units = {row.get("unit", "").strip() for row in rows}
            units.discard("")
            unit = "; ".join(sorted(units))
            mean = statistics.fmean(values)
            stddev = statistics.stdev(values) if len(values) > 1 else 0.0
            p50 = percentile_linear(values, 0.50)
            p95 = percentile_linear(values, 0.95)
            p99 = percentile_linear(values, 0.99)
            zh_metric = f"{metric} [{unit}]" if unit else metric
            zh_writer.writerow(
                [group, zh_metric, f"{mean:.4f}", f"{p95:.4f}", len(values), notes]
            )
            ext_writer.writerow(
                [
                    group,
                    metric,
                    unit,
                    f"{mean:.6f}",
                    f"{stddev:.6f}",
                    f"{p50:.6f}",
                    f"{p95:.6f}",
                    f"{p99:.6f}",
                    len(values),
                    skipped,
                    notes,
                ]
            )

    print(f"Wrote {zh_path} and {ext_path}")
    print("Percentiles use linear interpolation on sorted samples.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
