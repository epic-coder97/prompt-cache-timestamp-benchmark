"""Summarise the experiment from the raw CSV.

All aggregation is done from the per-request rows, so a missing provider
metric stays ``null`` instead of silently becoming zero.  Percentages are
computed from summed token counts, which avoids double counting: the
provider's ``prompt_tokens`` already includes cached tokens, so a hit rate is
``sum(cached) / sum(prompt_tokens)`` and never
``mean(cached / (cached + uncached))`` on already-divided numbers.
"""

from __future__ import annotations

import argparse
import json
import statistics
from pathlib import Path
from typing import Any

from common import (
    as_number,
    load_config,
    project_path,
    read_csv,
)
from tokenization import write_json

MAIN_CONDITIONS = ["A_dynamic_first", "B_dynamic_last"]


def percentile(values: list[float], fraction: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    if len(ordered) == 1:
        return ordered[0]
    position = (len(ordered) - 1) * fraction
    low = int(position)
    high = min(low + 1, len(ordered) - 1)
    weight = position - low
    return ordered[low] * (1 - weight) + ordered[high] * weight


def numbers(rows: list[dict], field: str) -> list[float]:
    out: list[float] = []
    for row in rows:
        value = as_number(row.get(field))
        if value is not None:
            out.append(value)
    return out


def boolean(row: dict, field: str) -> bool | None:
    value = str(row.get(field, "")).strip().lower()
    if value in ("true", "1", "yes"):
        return True
    if value in ("false", "0", "no"):
        return False
    return None


def sum_or_none(values: list[float]) -> float | None:
    return sum(values) if values else None


def summarise(rows: list[dict]) -> dict[str, Any]:
    successful = [r for r in rows if boolean(r, "success") is True]
    total_input = numbers(successful, "total_input_tokens")
    cached = numbers(successful, "cached_input_tokens")
    ttfts = numbers(successful, "ttft_ms")
    latencies = numbers(successful, "total_latency_ms")
    costs = numbers(successful, "estimated_total_cost")

    correct = sum(1 for r in successful if r.get("correctness") == "correct")
    review = sum(1 for r in successful if r.get("correctness") == "review")
    incorrect = sum(1 for r in successful if r.get("correctness") == "incorrect")

    sum_input = sum_or_none(total_input)
    sum_cached = sum_or_none(cached)
    hit_rate = (
        sum_cached / sum_input * 100.0
        if sum_input and sum_cached is not None and sum_input > 0
        else None
    )

    # Counterfactual: what the same input would have cost with no cache hits,
    # at the same observed prices.  Derived from the provider's own reported
    # rate implied by the cost field is not available, so we reuse config
    # pricing at chart time; here we keep the raw token totals.
    return {
        "requests": len(rows),
        "successful": len(successful),
        "failed": len(rows) - len(successful),
        "sum_total_input_tokens": sum_input,
        "sum_cached_input_tokens": sum_cached,
        "sum_uncached_input_tokens": sum_or_none(
            numbers(successful, "uncached_input_tokens")
        ),
        "sum_output_tokens": sum_or_none(numbers(successful, "output_tokens")),
        "cache_hit_rate_percent": hit_rate,
        "mean_cache_hit_percent": (
            statistics.fmean(numbers(successful, "cache_hit_percent"))
            if numbers(successful, "cache_hit_percent")
            else None
        ),
        "ttft_ms_median": statistics.median(ttfts) if ttfts else None,
        "ttft_ms_mean": statistics.fmean(ttfts) if ttfts else None,
        "ttft_ms_p90": percentile(ttfts, 0.9),
        "ttft_ms_min": min(ttfts) if ttfts else None,
        "ttft_ms_max": max(ttfts) if ttfts else None,
        "ttft_samples": len(ttfts),
        "latency_ms_median": statistics.median(latencies) if latencies else None,
        "latency_ms_mean": statistics.fmean(latencies) if latencies else None,
        "estimated_cost_usd": sum(costs) if costs else None,
        "estimated_cost_usd_median": statistics.median(costs) if costs else None,
        "correct": correct,
        "review": review,
        "incorrect": incorrect,
        "accuracy_percent": (correct / len(successful) * 100.0) if successful else None,
    }


def group_by(rows: list[dict], field: str) -> dict[str, list[dict]]:
    groups: dict[str, list[dict]] = {}
    for row in rows:
        groups.setdefault(str(row.get(field)), []).append(row)
    return groups


def load_rows(config: dict) -> list[dict]:
    path = project_path(config["paths"]["results"]) / "experiment_results.csv"
    return read_csv(path)


def build_summary(config: dict, rows: list[dict]) -> dict[str, Any]:
    main_rows = [r for r in rows if r.get("phase") == "main"]
    warm_rows = [r for r in rows if r.get("phase") == "warmup"]
    pilot_rows = [r for r in rows if r.get("phase") == "pilot"]
    sec_warm = [r for r in rows if r.get("phase") == "secondary_warmup"]
    sec_rows = [r for r in rows if r.get("phase") == "secondary"]

    main_by_condition = {
        condition: summarise(group)
        for condition, group in group_by(main_rows, "condition").items()
    }

    # Paired view: only pairs where both halves report usage.
    pairs: dict[str, dict[str, dict]] = {}
    for row in main_rows:
        trial = str(row.get("trial_id", ""))
        parts = trial.split("-")
        if len(parts) < 3:
            continue
        pair_key = parts[-1]
        pairs.setdefault(pair_key, {})[row.get("condition", "")] = row
    paired = [
        p for p in pairs.values() if "A_dynamic_first" in p and "B_dynamic_last" in p
    ]
    paired_deltas = []
    for pair in paired:
        a = pair["A_dynamic_first"]
        b = pair["B_dynamic_last"]
        a_hit = as_number(a.get("cache_hit_percent"))
        b_hit = as_number(b.get("cache_hit_percent"))
        a_ttft = as_number(a.get("ttft_ms"))
        b_ttft = as_number(b.get("ttft_ms"))
        paired_deltas.append(
            {
                "pair": a.get("trial_id", "").split("-")[-1],
                "a_hit_percent": a_hit,
                "b_hit_percent": b_hit,
                "hit_delta_b_minus_a": (
                    b_hit - a_hit if a_hit is not None and b_hit is not None else None
                ),
                "a_ttft_ms": a_ttft,
                "b_ttft_ms": b_ttft,
                "ttft_delta_b_minus_a_ms": (
                    b_ttft - a_ttft
                    if a_ttft is not None and b_ttft is not None
                    else None
                ),
            }
        )
    hit_deltas = [
        d["hit_delta_b_minus_a"]
        for d in paired_deltas
        if d["hit_delta_b_minus_a"] is not None
    ]
    ttft_deltas = [
        d["ttft_delta_b_minus_a_ms"]
        for d in paired_deltas
        if d["ttft_delta_b_minus_a_ms"] is not None
    ]

    secondary = {}
    for condition, group in group_by(sec_rows, "condition").items():
        measured = [r for r in group if boolean(r, "success") is True]
        secondary[condition] = {
            **summarise(group),
            "modification_fraction": (
                as_number(group[0].get("modification_fraction")) if group else None
            ),
            "modification_token_index": (
                as_number(group[0].get("modification_token_index")) if group else None
            ),
            "modification_original": group[0].get("modification_original") if group else None,
            "modification_modified": group[0].get("modification_modified") if group else None,
            "verified_one_token": (
                boolean(group[0], "modification_verified_one_token") if group else None
            ),
            "mean_cached_input_tokens": (
                statistics.fmean(numbers(measured, "cached_input_tokens"))
                if numbers(measured, "cached_input_tokens")
                else None
            ),
            "theoretical_matching_prefix_tokens": (
                as_number(measured[0].get("theoretical_matching_prefix_tokens"))
                if measured
                else None
            ),
        }

    doc_meta_path = project_path(config["paths"]["document_metadata"])
    doc_meta = (
        json.loads(doc_meta_path.read_text(encoding="utf-8"))
        if doc_meta_path.exists()
        else {}
    )
    return {
        "generated_from": str(
            project_path(config["paths"]["results"]) / "experiment_results.csv"
        ),
        "rows": len(rows),
        "document": {
            "sha256": doc_meta.get("sha256"),
            "estimated_tokens": doc_meta.get("estimated_tokens"),
            "word_count": doc_meta.get("word_count"),
        },
        "pilot": summarise(pilot_rows) | {
            "positive_control_hits": sum(
                1
                for r in pilot_rows
                if r.get("condition") == "pilot_positive_control"
                and (as_number(r.get("cached_input_tokens")) or 0) > 0
            ),
            "rows": [
                {
                    "trial_id": r.get("trial_id"),
                    "cached_input_tokens": as_number(r.get("cached_input_tokens")),
                    "total_input_tokens": as_number(r.get("total_input_tokens")),
                    "ttft_ms": as_number(r.get("ttft_ms")),
                }
                for r in pilot_rows
            ],
        },
        "warmup": {
            "rows": len(warm_rows),
            "by_condition": {
                condition: summarise(group)
                for condition, group in group_by(warm_rows, "condition").items()
            },
        },
        "main": {
            "rows": len(main_rows),
            "by_condition": main_by_condition,
            "paired": paired_deltas,
            "paired_summary": {
                "pairs": len(paired_deltas),
                "median_hit_delta_percent": (
                    statistics.median(hit_deltas) if hit_deltas else None
                ),
                "median_ttft_delta_ms": (
                    statistics.median(ttft_deltas) if ttft_deltas else None
                ),
                "mean_hit_delta_percent": (
                    statistics.fmean(hit_deltas) if hit_deltas else None
                ),
            },
        },
        "secondary": {
            "rows": len(sec_rows),
            "warmup_rows": len(sec_warm),
            "by_condition": secondary,
        },
    }


def fmt(value: Any, digits: int = 1, suffix: str = "") -> str:
    if value is None:
        return "n/a"
    if isinstance(value, float):
        return f"{value:,.{digits}f}{suffix}"
    return f"{value:,}{suffix}"


def markdown_table(summary: dict) -> str:
    lines: list[str] = []
    lines.append("| Condition | Requests | Cache hit | Cached tokens | Total input | TTFT p50 (ms) | Cost (USD) | Accuracy |")
    lines.append("| --- | --- | --- | --- | --- | --- | --- | --- |")
    for condition in MAIN_CONDITIONS:
        block = summary["main"]["by_condition"].get(condition)
        if not block:
            continue
        lines.append(
            "| {cond} | {n} | {hit} | {cached} | {total} | {ttft} | {cost} | {acc} |".format(
                cond=condition,
                n=block["successful"],
                hit=fmt(block["cache_hit_rate_percent"], 1, "%"),
                cached=fmt(block["sum_cached_input_tokens"], 0),
                total=fmt(block["sum_total_input_tokens"], 0),
                ttft=fmt(block["ttft_ms_median"], 0),
                cost=fmt(block["estimated_cost_usd"], 6),
                acc=fmt(block["accuracy_percent"], 1, "%"),
            )
        )
    if summary["secondary"]["by_condition"]:
        lines.append("")
        lines.append("| Secondary | Fraction | Cached tokens (mean) | Cache hit | TTFT p50 (ms) |")
        lines.append("| --- | --- | --- | --- | --- |")
        for condition, block in summary["secondary"]["by_condition"].items():
            lines.append(
                "| {cond} | {frac} | {cached} | {hit} | {ttft} |".format(
                    cond=condition,
                    frac=fmt(block.get("modification_fraction"), 2),
                    cached=fmt(block.get("mean_cached_input_tokens"), 0),
                    hit=fmt(block.get("cache_hit_rate_percent"), 1, "%"),
                    ttft=fmt(block.get("ttft_ms_median"), 0),
                )
            )
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description="Summarise experiment results.")
    parser.add_argument("--config", type=Path, default=None)
    args = parser.parse_args()

    config = load_config(args.config)
    rows = load_rows(config)
    if not rows:
        raise SystemExit("No results CSV found. Run the experiment first.")
    summary = build_summary(config, rows)
    out_dir = project_path(config["paths"]["results"])
    write_json(out_dir / "summary.json", summary)
    table = markdown_table(summary)
    (out_dir / "summary.md").write_text(table + "\n", encoding="utf-8")
    print(json.dumps(summary["main"]["by_condition"], indent=2))
    print()
    print(table)


if __name__ == "__main__":
    main()
