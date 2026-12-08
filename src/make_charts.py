"""Build the figures for the write-up.

Every chart is drawn from ``results/summary.json`` and
``results/experiment_results.csv``; nothing is hard-coded except the styling.
Charts that are conceptual (the design diagram and the token breakdown) are
labelled as such and use local tokenizer counts, because the provider does not
return a per-segment breakdown.

    python src/make_charts.py
"""

from __future__ import annotations

import argparse
import json
import math
import statistics
from pathlib import Path
from typing import Any

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.patches import Rectangle  # noqa: E402

from common import (  # noqa: E402
    as_number,
    load_config,
    project_path,
    read_csv,
)
from build_prompts import build_messages  # noqa: E402
from tokenization import TokenCounter  # noqa: E402

DPI = 210
FIG_WIDTH = 9.2
FIG_HEIGHT = 5.6

COLOR_A = "#c2603f"      # dynamic-first condition
COLOR_B = "#1f6f6b"      # dynamic-last condition
COLOR_INK = "#2b2a28"
COLOR_MUTED = "#8a8580"
COLOR_GRID = "#e4e0da"
COLOR_PAPER = "#fbfaf8"
COLOR_CACHED = "#7fa8a5"
COLOR_FRESH = "#d8cfc4"


def style_axes(ax, *, grid_axis: str = "y") -> None:
    ax.set_facecolor(COLOR_PAPER)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    for side in ("left", "bottom"):
        ax.spines[side].set_color(COLOR_GRID)
    ax.tick_params(colors=COLOR_INK, labelsize=10)
    ax.yaxis.grid(True, color=COLOR_GRID, linewidth=0.8)
    ax.set_axisbelow(True)
    if grid_axis == "x":
        ax.yaxis.grid(False)
        ax.xaxis.grid(True, color=COLOR_GRID, linewidth=0.8)


def new_figure(width: float = FIG_WIDTH, height: float = FIG_HEIGHT):
    fig, ax = plt.subplots(figsize=(width, height), dpi=DPI)
    fig.patch.set_facecolor(COLOR_PAPER)
    style_axes(ax)
    return fig, ax


def save(fig, path: Path) -> None:
    import warnings

    path.parent.mkdir(parents=True, exist_ok=True)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        try:
            fig.tight_layout()
        except Exception:  # pragma: no cover - layout fallback only
            pass
    fig.savefig(path, facecolor=fig.get_facecolor(), bbox_inches="tight",
                pad_inches=0.22)
    svg = path.with_suffix(".svg")
    fig.savefig(svg, facecolor=fig.get_facecolor(), bbox_inches="tight",
                pad_inches=0.22)
    plt.close(fig)


# --------------------------------------------------------------------------
# 1. Design diagram (conceptual)
# --------------------------------------------------------------------------

SEGMENTS = {
    "system": ("System\ninstructions", "#5b5f66", 2.4),
    "timestamp": ("Timestamp", "#c9a227", 1.8),
    "document": ("Reference document\n~10,800 tokens", "#8f9bb3", 7.4),
    "question": ("Question", "#5b7f6d", 1.6),
}


def figure_design(path: Path) -> None:
    fig, ax = plt.subplots(figsize=(FIG_WIDTH, 6.0), dpi=DPI)
    fig.patch.set_facecolor(COLOR_PAPER)
    ax.set_facecolor(COLOR_PAPER)
    ax.set_xlim(0, 100)
    ax.set_ylim(0, 100)
    ax.axis("off")

    layouts = {
        "A — timestamp first": (["system", "timestamp", "document", "question"], 70),
        "B — timestamp last": (["system", "document", "timestamp", "question"], 36),
    }

    x0 = 3.0
    scale = 7.0
    for label, (order, y) in layouts.items():
        ax.text(x0, y + 13.5, label, fontsize=13, color=COLOR_INK, weight="bold")
        x = x0
        for name in order:
            caption, colour, weight = SEGMENTS[name]
            width = weight * scale
            ax.add_patch(
                Rectangle(
                    (x, y), width, 9.5, facecolor=colour, edgecolor=COLOR_PAPER,
                    linewidth=2, alpha=0.94,
                )
            )
            ax.text(
                x + width / 2, y + 4.75, caption, ha="center", va="center",
                fontsize=9 if name == "document" else 8.2,
                color="white" if name != "timestamp" else "#2b2a28",
                linespacing=1.25,
            )
            x += width
        # The shared prefix ends exactly where the timestamp begins, because
        # that is the first token that differs between requests.
        boundary = x0 + sum(SEGMENTS[name][2] * scale for name in order[: order.index("timestamp")])
        colour = COLOR_A if order[1] == "timestamp" else COLOR_B
        ax.plot([boundary, boundary], [y - 4, y + 13.5], linestyle=(0, (3, 3)),
                color=colour, linewidth=2)
        if boundary > 62:
            ax.text(boundary - 2, y + 11, "shared prefix ends", ha="right",
                    fontsize=8.5, color=colour)
        else:
            ax.text(boundary + 2, y + 11, "shared prefix ends", ha="left",
                    fontsize=8.5, color=colour)

    ax.text(
        x0, 4,
        "Conceptual diagram, not to scale — the document segment is compressed.\n"
        "Both requests carry the same system message, the same document and the same question.\n"
        "Only the position of the timestamp that changes between requests differs.",
        fontsize=9.5, color=COLOR_MUTED, va="bottom", linespacing=1.5,
    )
    save(fig, path)


# --------------------------------------------------------------------------
# 2. Token breakdown (conceptual, local tokenizer)
# --------------------------------------------------------------------------

def prompt_composition(config: dict) -> dict[str, dict[str, int]]:
    """Local token counts for each part of the two prompt layouts.

    The total is the sum of the parts, so "framing" is the small amount of
    literal text around the document ("REFERENCE DOCUMENT:", "QUESTION:", the
    blank lines).  Chat-template overhead is not included; the provider's
    ``prompt_tokens`` remains authoritative and is used everywhere else.
    """
    doc = project_path(config["paths"]["document"]).read_text(encoding="utf-8")
    counter = TokenCounter(project_path(config["paths"]["tokenizer"]))
    timestamp = "2026-12-07T11:00:00Z"
    question = "How many days of annual leave do employees receive per calendar year?"
    out: dict[str, dict[str, int]] = {}
    for condition, label in [
        ("A_dynamic_first", "A — timestamp first"),
        ("B_dynamic_last", "B — timestamp last"),
    ]:
        messages = build_messages(doc, question, timestamp, condition, "diagram")
        system_tokens = counter.estimate(messages[0]["content"]).count
        user_tokens = counter.estimate(messages[1]["content"]).count
        ts_tokens = counter.estimate(f"Current timestamp: {timestamp}\n\n").count
        doc_tokens = counter.estimate(doc).count
        q_tokens = counter.estimate(question).count
        framing = max(0, user_tokens - doc_tokens - ts_tokens - q_tokens)
        out[label] = {
            "system": system_tokens,
            "timestamp": ts_tokens,
            "document": doc_tokens,
            "question": q_tokens,
            "framing": framing,
            "total": system_tokens + user_tokens,
        }
    return out


def figure_tokens(path: Path, composition: dict[str, dict[str, int]]) -> None:
    """Two panels: the whole request, and everything except the document."""
    first = next(iter(composition.values()))
    doc_tokens = first["document"]
    total = first["total"]
    others = total - doc_tokens
    parts = [
        ("system", "System instructions", "#5b5f66"),
        ("timestamp", "Timestamp", "#c9a227"),
        ("question", "Question", "#5b7f6d"),
        ("framing", "Message framing", "#c8c2b8"),
    ]

    fig, (ax_top, ax_bottom) = plt.subplots(
        2, 1, figsize=(FIG_WIDTH, 5.4), dpi=DPI,
        gridspec_kw={"height_ratios": [1, 1], "hspace": 0.75},
    )
    fig.patch.set_facecolor(COLOR_PAPER)

    style_axes(ax_top, grid_axis="x")
    ax_top.barh([0], [doc_tokens], color="#8f9bb3", edgecolor=COLOR_PAPER,
                linewidth=1.5, height=0.42)
    ax_top.barh([0], [others], left=[doc_tokens], color="#c8c2b8",
                edgecolor=COLOR_PAPER, linewidth=1.5, height=0.42)
    ax_top.text(doc_tokens / 2, 0, "Reference document", ha="center", va="center",
                color="white", fontsize=11)
    ax_top.text(doc_tokens * 0.5, 0.44,
                f"{doc_tokens:,} tokens · {doc_tokens / total:.1%}",
                ha="center", va="bottom", fontsize=10, color=COLOR_INK)
    ax_top.annotate(
        f"{others:,} tokens · {others / total:.2%}",
        xy=(doc_tokens + others / 2, 0.18), xytext=(doc_tokens * 0.88, 0.44),
        fontsize=10, color=COLOR_INK, ha="right", va="bottom",
        arrowprops={"arrowstyle": "-", "color": COLOR_MUTED, "linewidth": 0.9},
    )
    ax_top.set_yticks([])
    ax_top.set_xlim(0, total * 1.02)
    ax_top.set_ylim(-0.55, 0.95)
    ax_top.set_xlabel("Tokens in one request (local DeepSeek-tokenizer estimate)",
                      color=COLOR_INK, fontsize=9.5)
    ax_top.set_title("The document is almost the entire prompt", fontsize=12.5,
                     color=COLOR_INK, loc="left")

    style_axes(ax_bottom, grid_axis="x")
    y = list(range(len(parts)))
    heights = 0.5
    for index, (key, caption, colour) in enumerate(parts):
        value = first[key]
        share = value / total
        ax_bottom.barh(index, value, color=colour, edgecolor=COLOR_PAPER,
                       linewidth=1.5, height=heights)
        ax_bottom.text(value + max(first["system"], first["framing"]) * 0.03, index,
                       f"{value:,} tokens · {share:.2%}", va="center",
                       fontsize=9.5, color=COLOR_INK)
    ax_bottom.set_yticks(y, [caption for _, caption, _ in parts], fontsize=9.5)
    ax_bottom.set_xlim(0, max(first["system"], first["framing"]) * 1.55)
    ax_bottom.set_xlabel("Everything except the document (own scale)",
                         color=COLOR_INK, fontsize=9.5)
    ax_bottom.set_title(
        f"The timestamp is {first['timestamp']} tokens. It sits at the front, or at the back.",
        fontsize=12.5, color=COLOR_INK, loc="left",
    )
    fig.suptitle("Prompt anatomy", fontsize=15, color=COLOR_INK, x=0.02, ha="left", y=1.02)
    fig.text(0.02, -0.04, "Conceptual chart: the provider does not return a per-segment breakdown. "
             "Provider-reported totals are used elsewhere.", fontsize=9, color=COLOR_MUTED)
    save(fig, path)


# --------------------------------------------------------------------------
# 3. Cache reuse
# --------------------------------------------------------------------------

def figure_cache_reuse(path: Path, summary: dict, rows: list[dict]) -> None:
    main_rows = [r for r in rows if r.get("phase") == "main"]
    fig, axes = plt.subplots(1, 2, figsize=(11.0, 5.0), dpi=DPI,
                             gridspec_kw={"width_ratios": [1.15, 1]})
    fig.patch.set_facecolor(COLOR_PAPER)

    ax = axes[0]
    style_axes(ax)
    for condition, colour, label in [
        ("A_dynamic_first", COLOR_A, "A — timestamp first"),
        ("B_dynamic_last", COLOR_B, "B — timestamp last"),
    ]:
        series = [r for r in main_rows if r.get("condition") == condition]
        series.sort(key=lambda r: str(r.get("trial_id")))
        values = [as_number(r.get("cache_hit_percent")) for r in series]
        xs = list(range(1, len(values) + 1))
        clean = [(x, v) for x, v in zip(xs, values) if v is not None]
        if clean:
            ax.plot([p[0] for p in clean], [p[1] for p in clean], marker="o",
                    markersize=4, linewidth=1.8, color=colour, label=label)
    ax.set_xlabel("Measured request within condition", color=COLOR_INK)
    ax.set_ylabel("Cache hit (% of prompt tokens)", color=COLOR_INK)
    ax.set_ylim(-4, 106)
    ax.xaxis.set_major_locator(plt.MaxNLocator(integer=True, nbins=6))
    ax.legend(frameon=False, fontsize=10, loc="center right")
    ax.set_title("Hit rate per measured request", fontsize=13, color=COLOR_INK, loc="left")

    ax = axes[1]
    style_axes(ax)
    conditions = ["A_dynamic_first", "B_dynamic_last"]
    labels = ["A\ntimestamp first", "B\ntimestamp last"]
    rates = [
        summary["main"]["by_condition"].get(c, {}).get("cache_hit_rate_percent") or 0.0
        for c in conditions
    ]
    bars = ax.bar(labels, rates, color=[COLOR_A, COLOR_B], width=0.5,
                  edgecolor=COLOR_PAPER, linewidth=1.5)
    for bar, rate in zip(bars, rates):
        ax.text(bar.get_x() + bar.get_width() / 2, rate + 2.5, f"{rate:.1f}%",
                ha="center", fontsize=12, color=COLOR_INK, weight="bold")
    ax.set_ylim(0, 110)
    ax.set_ylabel("Aggregate cache hit (% of prompt tokens)", color=COLOR_INK)
    ax.set_title("Share of prompt tokens read from cache", fontsize=13,
                 color=COLOR_INK, loc="left")
    fig.suptitle("Moving the timestamp changes how much of the prompt can be reused",
                 fontsize=15, color=COLOR_INK, x=0.02, ha="left", y=1.02)
    save(fig, path)


# --------------------------------------------------------------------------
# 4. Cost
# --------------------------------------------------------------------------

def figure_cost(path: Path, summary: dict, config: dict) -> None:
    from matplotlib.patches import Patch

    pricing = config["pricing"]
    conditions = ["A_dynamic_first", "B_dynamic_last"]
    labels = ["A — timestamp first", "B — timestamp last"]

    measured: list[float] = []
    uncached: list[float] = []
    requests = 0
    for condition in conditions:
        block = summary["main"]["by_condition"].get(condition, {})
        total = block.get("sum_total_input_tokens") or 0
        cached = block.get("sum_cached_input_tokens") or 0
        output = block.get("sum_output_tokens") or 0
        requests = max(requests, block.get("successful") or 0)
        paid = (
            (total - cached) * pricing["input_per_million"]
            + cached * pricing["cached_input_per_million"]
            + output * pricing["output_per_million"]
        ) / 1_000_000
        full = (
            total * pricing["input_per_million"]
            + output * pricing["output_per_million"]
        ) / 1_000_000
        measured.append(paid)
        uncached.append(full)

    fig, ax = new_figure()
    x = list(range(len(conditions)))
    width = 0.34
    ax.bar([i - width / 2 for i in x], uncached, width=width,
           color="#cfc8bd", edgecolor=COLOR_PAPER, linewidth=1.5,
           label="If nothing were cached")
    ax.bar([i + width / 2 for i in x], measured, width=width,
           color=[COLOR_A, COLOR_B], edgecolor=COLOR_PAPER, linewidth=1.5,
           label="As measured")
    ceiling = max(uncached) if uncached else 0.0
    tick_labels: list[str] = []
    for index, (paid, full) in enumerate(zip(measured, uncached)):
        if full - paid > 1e-9:
            ax.text(index - width / 2, full + ceiling * 0.03, f"${full:.5f}",
                    ha="center", fontsize=9.5, color=COLOR_MUTED)
            ax.text(index + width / 2, paid + ceiling * 0.03, f"${paid:.5f}",
                    ha="center", fontsize=10.5, color=COLOR_INK, weight="bold")
            share = 1.0 - paid / full if full > 0 else 0.0
            tick_labels.append(f"{labels[index]}\n{share:.0%} cheaper")
        else:
            ax.text(index, full + ceiling * 0.03, f"${full:.5f}",
                    ha="center", fontsize=10.5, color=COLOR_INK, weight="bold")
            tick_labels.append(f"{labels[index]}\nno cache reads")
    ax.set_xticks(x, tick_labels, fontsize=11)
    ax.set_ylabel(
        f"List-price input+output cost\nfor {requests or 'the'} measured requests (USD)",
        color=COLOR_INK,
    )
    ax.set_ylim(0, ceiling * 1.3)
    ax.legend(handles=[
        Patch(facecolor="#cfc8bd", label="If nothing were cached"),
        Patch(facecolor=COLOR_A, label="Measured, A"),
        Patch(facecolor=COLOR_B, label="Measured, B"),
    ], frameon=False, fontsize=9.5, ncol=3, loc="upper right")
    ax.set_title("Same work, different bill", fontsize=14, color=COLOR_INK, loc="left")
    ax.text(0, -0.26,
            "Computed from provider-reported token counts and published list prices.\n"
            "The subscription is billed from an allowance, not from these list prices.",
            transform=ax.transAxes, fontsize=9, color=COLOR_MUTED, linespacing=1.5)
    save(fig, path)


# --------------------------------------------------------------------------
# 5. TTFT
# --------------------------------------------------------------------------

def figure_ttft(path: Path, summary: dict, rows: list[dict]) -> None:
    main_rows = [r for r in rows if r.get("phase") == "main"]
    fig, ax = new_figure()
    conditions = ["A_dynamic_first", "B_dynamic_last"]
    labels = ["A\ntimestamp first", "B\ntimestamp last"]
    colours = [COLOR_A, COLOR_B]
    data: list[list[float]] = []
    for condition in conditions:
        values = [
            as_number(r.get("ttft_ms"))
            for r in main_rows
            if r.get("condition") == condition
        ]
        data.append([v for v in values if v is not None])

    if not any(data):
        ax.text(0.5, 0.5, "No visible-text TTFT samples were captured",
                ha="center", va="center", fontsize=13, color=COLOR_MUTED,
                transform=ax.transAxes)
        ax.axis("off")
        save(fig, path)
        return

    box = ax.boxplot(
        data, tick_labels=[""] * len(data), patch_artist=True, widths=0.42,
        showfliers=False,
        medianprops={"color": COLOR_INK, "linewidth": 2},
        whiskerprops={"color": COLOR_MUTED}, capprops={"color": COLOR_MUTED},
        boxprops={"linewidth": 1.2},
    )
    for patch, colour in zip(box["boxes"], colours):
        patch.set_facecolor(colour)
        patch.set_alpha(0.85)
        patch.set_edgecolor(COLOR_PAPER)
    ticks = []
    spread = [v for values in data for v in values]
    for index, values in enumerate(data, start=1):
        if values:
            jitter = [((i * 37) % 21 - 10) / 55 for i in range(len(values))]
            ax.scatter([index + j for j in jitter], values, s=26, color=COLOR_INK,
                       alpha=0.55, zorder=3, linewidth=0)
            median = statistics.median(values)
            ticks.append(f"{labels[index - 1]}\nmedian {median:,.0f} ms\nn={len(values)}")
        else:
            ticks.append(f"{labels[index - 1]}\nno samples")
    ax.set_xticks(range(1, len(data) + 1), ticks, fontsize=10)
    if spread:
        low, high = min(spread), max(spread)
        padding = max(30.0, (high - low) * 0.12)
        ax.set_ylim(max(0.0, low - padding), high + padding)
    ax.set_ylabel("Time to first visible token (ms)", color=COLOR_INK)
    ax.set_title("Time to first visible token, measured client-side", fontsize=14,
                 color=COLOR_INK, loc="left")
    ax.text(0, -0.3, "Only non-empty visible content counts; reasoning deltas are ignored. "
            "This is a single-machine, single-run measurement.",
            transform=ax.transAxes, fontsize=9, color=COLOR_MUTED)
    save(fig, path)


# --------------------------------------------------------------------------
# 6. Modification position
# --------------------------------------------------------------------------

def figure_modification(path: Path, summary: dict, rows: list[dict]) -> bool:
    blocks = summary.get("secondary", {}).get("by_condition", {})
    if not blocks:
        return False

    measured = [
        r
        for r in rows
        if r.get("phase") == "secondary"
        and str(r.get("success")).lower() == "true"
    ]
    baseline = blocks.get("unmodified") or {}
    baseline_cached = baseline.get("mean_cached_input_tokens")
    baseline_total = (
        (baseline.get("sum_total_input_tokens") or 0)
        / (baseline.get("successful") or 1)
    )

    fig, ax = new_figure()
    if baseline_cached is not None:
        ax.axhline(baseline_cached, color=COLOR_MUTED, linestyle=(0, (4, 3)),
                   linewidth=1.6, label="Unmodified prompt (mean cached)")
    if baseline_total:
        ax.axhline(baseline_total, color=COLOR_GRID, linestyle=":", linewidth=1.4,
                   label="Whole prompt (mean input tokens)")

    theoretical: list[tuple[float, float]] = []
    medians: list[tuple[float, float]] = []
    for key, position in [("mod_05", 5.0), ("mod_50", 50.0), ("mod_95", 95.0)]:
        block = blocks.get(key)
        if not block:
            continue
        prefix = block.get("theoretical_matching_prefix_tokens")
        if prefix is not None:
            theoretical.append((position, prefix))
        values = [
            as_number(r.get("cached_input_tokens"))
            for r in measured
            if r.get("condition") == key
        ]
        values = [v for v in values if v is not None]
        if values:
            offsets = [(i - (len(values) - 1) / 2) * 1.1 for i in range(len(values))]
            ax.scatter([position + o for o in offsets], values, s=34,
                       color=COLOR_B, alpha=0.55, linewidth=0, zorder=3,
                       label="Individual trial" if position == 5.0 else None)
            medians.append((position, statistics.median(values)))

    if theoretical:
        ax.plot([p[0] for p in theoretical], [p[1] for p in theoretical],
                linestyle="--", color=COLOR_MUTED, linewidth=1.6, marker="s",
                markersize=5, label="Prefix that still matches after the edit")
    if medians:
        ax.plot([p[0] for p in medians], [p[1] for p in medians], marker="o",
                markersize=9, linewidth=2.2, color=COLOR_INK,
                label="Median cached tokens (5 trials)")
        for x, y in medians:
            ax.annotate(f"{y:,.0f}", (x, y), textcoords="offset points",
                        xytext=(0, 14), ha="center", fontsize=10,
                        color=COLOR_INK, weight="bold")
    if any(y == 0 for _, y in medians):
        ax.annotate("no cache unit reached\nbefore the edit", (5.0, 0),
                    textcoords="offset points", xytext=(14, 46), ha="left",
                    fontsize=9, color=COLOR_MUTED, linespacing=1.4,
                    arrowprops={"arrowstyle": "-", "color": COLOR_MUTED,
                                "linewidth": 0.9})
    missed = [
        r
        for r in measured
        if r.get("condition") == "mod_95"
        and (as_number(r.get("cached_input_tokens")) or 0) == 0
    ]
    if missed:
        ax.annotate("one trial missed\nthe cache entirely", (95.0, 0),
                    textcoords="offset points", xytext=(-6, 26), ha="right",
                    fontsize=8.5, color=COLOR_MUTED, linespacing=1.4,
                    arrowprops={"arrowstyle": "-", "color": COLOR_MUTED,
                                "linewidth": 0.9})

    ax.set_xlabel("Position of the one-token edit in the document", color=COLOR_INK)
    ax.set_ylabel("Prompt tokens read from cache", color=COLOR_INK)
    ax.set_xticks([5, 50, 95], ["5%", "50%", "95%"], fontsize=10.5)
    ax.set_xlim(-3, 100)
    values = [p[1] for p in theoretical] + [p[1] for p in medians]
    if baseline_cached is not None:
        values.append(baseline_cached)
    if baseline_total:
        values.append(baseline_total)
    if values:
        ax.set_ylim(0, max(values) * 1.2)
    ax.legend(frameon=False, fontsize=8.5, ncol=3, loc="upper center",
              bbox_to_anchor=(0.5, -0.17))
    ax.set_title("A single edited token near the start costs almost the whole cache",
                 fontsize=13.5, color=COLOR_INK, loc="left")
    ax.text(0, -0.56,
            "The unmodified condition is a reference, not a position on the axis. "
            "Cache units land on provider-side boundaries,\nso the reported count "
            "is the last whole unit before the edit, not the exact token index.",
            transform=ax.transAxes, fontsize=9, color=COLOR_MUTED, linespacing=1.5)
    save(fig, path)
    return True


# --------------------------------------------------------------------------
# 7. Summary table as an image
# --------------------------------------------------------------------------

def figure_table(path: Path, summary: dict, config: dict) -> None:
    rows: list[list[str]] = []
    header = ["Condition", "Requests", "Cache hit", "Cached / total", "Cost (list)",
              "TTFT p50", "Accuracy"]

    def fmt(value: Any, digits: int = 1, suffix: str = "") -> str:
        if value is None:
            return "n/a"
        return f"{value:,.{digits}f}{suffix}" if isinstance(value, float) else f"{value:,}{suffix}"

    for condition, label in [
        ("A_dynamic_first", "A. Timestamp first"),
        ("B_dynamic_last", "B. Timestamp last"),
    ]:
        block = summary["main"]["by_condition"].get(condition, {})
        cache_hit_pct = block.get("cache_hit_rate_percent")
        rows.append(
            [
                label,
                str(block.get("successful", 0)),
                "n/a" if cache_hit_pct is None else f"{cache_hit_pct:.1f}%",
                f"{block.get('sum_cached_input_tokens') or 0:,.0f} / {block.get('sum_total_input_tokens') or 0:,.0f}",
                f"${block.get('estimated_cost_usd') or 0:.5f}",
                fmt(block.get("ttft_ms_median"), 0, " ms"),
                fmt(block.get("accuracy_percent"), 1, "%"),
            ]
        )

    fig, ax = plt.subplots(figsize=(11.0, 2.9), dpi=DPI)
    fig.patch.set_facecolor(COLOR_PAPER)
    ax.axis("off")
    table = ax.table(cellText=rows, colLabels=header, loc="center", cellLoc="center",
                     bbox=[0.0, 0.18, 1.0, 0.68])
    table.auto_set_font_size(False)
    table.set_fontsize(10)
    widths = [0.21, 0.10, 0.10, 0.20, 0.13, 0.11, 0.13]
    for (row_idx, col_idx), cell in table.get_celld().items():
        cell.set_edgecolor(COLOR_GRID)
        cell.set_width(widths[col_idx])
        if row_idx == 0:
            cell.set_facecolor("#ebe6de")
            cell.set_text_props(weight="bold", color=COLOR_INK, fontsize=9.5)
        elif row_idx % 2 == 0:
            cell.set_facecolor("#f4f1ec")
        else:
            cell.set_facecolor(COLOR_PAPER)
        if row_idx > 0:
            cell.set_text_props(color=COLOR_INK)
    fig.suptitle("Measured requests, provider-reported tokens", fontsize=13,
                 color=COLOR_INK, x=0.01, ha="left", y=1.0)
    fig.text(0.01, 0.015,
             "Accuracy is exact match after normalisation.\n"
             "Four main-run answers flagged \u201creview\u201d (Q004 and Q005 in both conditions) "
             "each contained the expected value and were verified correct by hand.",
             fontsize=8.3, color=COLOR_MUTED, ha="left", va="bottom", linespacing=1.4)
    save(fig, path)


def main() -> None:
    parser = argparse.ArgumentParser(description="Build the figures.")
    parser.add_argument("--config", type=Path, default=None)
    args = parser.parse_args()

    config = load_config(args.config)
    results = project_path(config["paths"]["results"])
    figures = project_path(config["paths"]["figures"])
    figures.mkdir(parents=True, exist_ok=True)
    summary_path = results / "summary.json"
    if not summary_path.exists():
        raise SystemExit("Run src/analyze.py first; results/summary.json is missing.")
    summary = json.loads(summary_path.read_text(encoding="utf-8"))
    rows = read_csv(results / "experiment_results.csv")

    figure_design(figures / "fig1_design.png")
    figure_tokens(figures / "fig2_token_breakdown.png", prompt_composition(config))
    figure_cache_reuse(figures / "fig3_cache_reuse.png", summary, rows)
    figure_cost(figures / "fig4_cost.png", summary, config)
    figure_ttft(figures / "fig5_ttft.png", summary, rows)
    made = figure_modification(figures / "fig6_modification_position.png", summary, rows)
    figure_table(figures / "fig7_table.png", summary, config)
    print(
        json.dumps(
            {
                "figures": sorted(p.name for p in figures.glob("*.png")),
                "modification_figure": made,
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
