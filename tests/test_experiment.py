"""Offline tests.  No network calls and no paid API requests are made."""

from __future__ import annotations

import csv
import json
import random
import string
from datetime import datetime, timezone
from pathlib import Path

import pytest

import analyze
import make_charts
from build_prompts import (
    build_messages,
    canonical_prompt,
    find_modification,
    prompt_hash,
)
from common import (
    BudgetExceeded,
    BudgetGuard,
    append_csv,
    estimate_cost,
    evaluate_answer,
    normalize_answer,
    parse_usage,
    peak_multiplier,
    read_csv,
    worst_case_cost,
)
from generate_document import build_document
from tokenization import TokenCounter, sha256_text

ROOT = Path(__file__).resolve().parents[1]
TOKENIZER = ROOT / "data" / "deepseek_tokenizer.json"
DOCUMENT = ROOT / "data" / "reference_document.txt"
METADATA = ROOT / "data" / "document_metadata.json"
QUESTIONS = ROOT / "data" / "questions.json"
CONFIG = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))


# --------------------------------------------------------------------------
# Document determinism
# --------------------------------------------------------------------------

def test_document_is_deterministic():
    first, meta_first = build_document()
    second, meta_second = build_document()
    assert first == second
    assert sha256_text(first) == sha256_text(second)
    assert meta_first["seed"] == meta_second["seed"]


def test_committed_document_matches_generator():
    generated, _ = build_document()
    assert DOCUMENT.exists(), "run src/generate_document.py first"
    assert DOCUMENT.read_text(encoding="utf-8") == generated


def test_document_is_long_enough_to_cache():
    counter = TokenCounter(TOKENIZER)
    text = DOCUMENT.read_text(encoding="utf-8")
    tokens = counter.estimate(text).count
    assert 9_500 <= tokens <= 12_500, f"document is {tokens} tokens"
    metadata = json.loads(METADATA.read_text(encoding="utf-8"))
    assert metadata["sha256"] == sha256_text(text)


# --------------------------------------------------------------------------
# Question set
# --------------------------------------------------------------------------

def test_questions_are_valid_and_unique():
    questions = json.loads(QUESTIONS.read_text(encoding="utf-8"))
    assert len(questions) >= 15
    ids = [q["id"] for q in questions]
    assert len(ids) == len(set(ids))
    document = DOCUMENT.read_text(encoding="utf-8")
    for question in questions:
        assert question["question"].strip()
        assert question["expected_answer"].strip()
        assert question["accepted_answers"], question["id"]
        assert question["source_section"] in document, question["id"]
        # The expected answer should appear in the document, otherwise the
        # question is not answerable from the supplied text.
        assert normalize_answer(question["expected_answer"]).split()[0] in normalize_answer(
            document
        ), question["id"]


def test_question_order_covers_every_question_once():
    questions = json.loads(QUESTIONS.read_text(encoding="utf-8"))
    ordered = CONFIG["experiment"]["question_order"]
    assert sorted(ordered) == sorted(q["id"] for q in questions)
    assert len(ordered) == len(set(ordered))


# --------------------------------------------------------------------------
# Prompt construction
# --------------------------------------------------------------------------

def test_prompt_construction_differs_only_in_timestamp_position():
    document = "DOC"
    question = "What is the limit?"
    timestamp = "2026-12-07T11:00:00Z"
    a = build_messages(document, question, timestamp, "A_dynamic_first", "run-1")
    b = build_messages(document, question, timestamp, "B_dynamic_last", "run-1")

    assert a[0]["content"] == b[0]["content"], "system message must be identical"
    user_a, user_b = a[1]["content"], b[1]["content"]
    assert user_a.replace(f"Current timestamp: {timestamp}\n\n", "", 1) == user_b.replace(
        f"Current timestamp: {timestamp}\n\n", "", 1
    )
    assert user_a.index(timestamp) < user_a.index(document)
    assert user_b.index(timestamp) > user_b.index(document)
    assert user_a.rstrip().endswith(question)
    assert user_b.rstrip().endswith(question)


def test_prompt_hash_is_stable_and_sensitive():
    messages = build_messages("DOC", "Q?", "T", "A_dynamic_first", "run")
    assert prompt_hash(messages) == prompt_hash(messages)
    changed = build_messages("DOC", "Q?", "T2", "A_dynamic_first", "run")
    assert prompt_hash(messages) != prompt_hash(changed)
    assert canonical_prompt(messages) == canonical_prompt(list(messages))


def test_canonical_prompt_is_order_insensitive_for_keys():
    assert canonical_prompt(
        [{"role": "user", "content": "x"}]
    ) == canonical_prompt([{"content": "x", "role": "user"}])


def test_unknown_condition_is_rejected():
    with pytest.raises(ValueError):
        build_messages("DOC", "Q?", "T", "C_unknown", "run")


# --------------------------------------------------------------------------
# Answer validation
# --------------------------------------------------------------------------

@pytest.mark.parametrize(
    "actual,expected,accepted,correct,match",
    [
        ("24 days", "24 days", ["24", "twenty four days"], True, "exact"),
        ("  24 Days. ", "24 days", ["24"], True, "exact"),
        ("500 USD", "500 USD", ["$500"], True, "exact"),
        ("About 24 days, I think.", "24 days", ["24"], False, "contains"),
        ("18 weeks", "24 days", ["24"], False, "no_match"),
        ("", "24 days", ["24"], False, "no_match"),
    ],
)
def test_evaluate_answer(actual, expected, accepted, correct, match):
    result = evaluate_answer(actual, expected, accepted)
    assert result["correct"] is correct
    assert result["match_type"] == match
    if not correct:
        assert result["manual_review_required"] is True


def test_normalize_answer_handles_dashes_and_case():
    assert normalize_answer(" 10:00–15:00 ") == "10:00-15:00"
    assert normalize_answer("“Quoted”") == "quoted"


# --------------------------------------------------------------------------
# Token accounting
# --------------------------------------------------------------------------

def test_parse_usage_openai_subset_semantics():
    usage = {
        "prompt_tokens": 10_000,
        "completion_tokens": 12,
        "prompt_tokens_details": {"cached_tokens": 9_600, "cache_write_tokens": 0},
        "completion_tokens_details": {"reasoning_tokens": 0},
    }
    parsed = parse_usage(usage)
    assert parsed["total_input_tokens"] == 10_000
    assert parsed["cached_input_tokens"] == 9_600
    assert parsed["uncached_input_tokens"] == 400
    assert parsed["cache_hit_percent"] == pytest.approx(96.0)
    assert parsed["output_tokens"] == 12


def test_parse_usage_treats_cache_writes_as_a_separate_bucket():
    usage = {
        "prompt_tokens": 5_000,
        "completion_tokens": 3,
        "prompt_tokens_details": {"cached_tokens": 1_000, "cache_write_tokens": 2_000},
    }
    parsed = parse_usage(usage)
    assert parsed["uncached_input_tokens"] == 2_000
    assert parsed["cached_input_tokens"] + parsed["cache_write_tokens"] + parsed["uncached_input_tokens"] == 5_000


def test_missing_usage_stays_null():
    parsed = parse_usage(None)
    assert parsed["usage_available"] is False
    for field in (
        "total_input_tokens",
        "cached_input_tokens",
        "uncached_input_tokens",
        "cache_hit_percent",
    ):
        assert parsed[field] is None


def test_missing_optional_fields_stay_null():
    parsed = parse_usage({"prompt_tokens": 100})
    assert parsed["cached_input_tokens"] is None
    assert parsed["cache_hit_percent"] is None
    assert parsed["uncached_input_tokens"] == 100


def test_cache_hit_rate_does_not_double_count():
    """A hit rate must be cached/total, not cached/(cached+uncached)."""
    parsed = parse_usage(
        {
            "prompt_tokens": 1000,
            "prompt_tokens_details": {"cached_tokens": 800},
        }
    )
    assert parsed["cache_hit_percent"] == pytest.approx(80.0)
    assert parsed["uncached_input_tokens"] == 200


# --------------------------------------------------------------------------
# Cost and budget
# --------------------------------------------------------------------------

PRICING = CONFIG["pricing"]
OFF_PEAK = datetime(2026, 12, 7, 23, 0, tzinfo=timezone.utc)
PEAK = datetime(2026, 12, 7, 2, 0, tzinfo=timezone.utc)


def test_peak_multiplier():
    assert peak_multiplier(OFF_PEAK, PRICING) == 1.0
    assert peak_multiplier(PEAK, PRICING) == 2.0
    # Saturday inside the clock window is not a peak day.
    saturday = datetime(2026, 12, 12, 2, 0, tzinfo=timezone.utc)
    assert peak_multiplier(saturday, PRICING) == 1.0


def test_estimate_cost_splits_cached_and_fresh_input():
    cost = estimate_cost(1_000_000, 500_000, 0, 0, PRICING, OFF_PEAK)
    assert cost["ordinary_input_tokens"] == 500_000
    assert cost["cached_input_tokens"] == 500_000
    assert cost["estimated_input_cost"] == pytest.approx(
        500_000 * 0.15 / 1e6 + 500_000 * 0.003 / 1e6
    )
    assert cost["estimated_total_cost"] == pytest.approx(cost["estimated_input_cost"])


def test_estimate_cost_applies_peak_multiplier():
    off = estimate_cost(100_000, 0, 0, 100, PRICING, OFF_PEAK)
    peak = estimate_cost(100_000, 0, 0, 100, PRICING, PEAK)
    assert peak["estimated_total_cost"] == pytest.approx(off["estimated_total_cost"] * 2)


def test_estimate_cost_output_tokens():
    cost = estimate_cost(0, 0, 0, 1_000_000, PRICING, OFF_PEAK)
    assert cost["estimated_output_cost"] == pytest.approx(0.6)


def test_worst_case_cost_is_an_upper_bound():
    worst = worst_case_cost(11_000, 32, PRICING, PEAK)
    actual = estimate_cost(11_000, 11_000, 0, 32, PRICING, PEAK)
    assert worst >= actual["estimated_total_cost"]


def test_budget_guard_blocks_over_limit(monkeypatch):
    guard = BudgetGuard(config=CONFIG)
    guard.check(0.01)
    guard.record(1.995, 0.0)
    with pytest.raises(BudgetExceeded):
        guard.check(0.01)


def test_budget_guard_blocks_on_allowance_share(monkeypatch):
    config = json.loads(json.dumps(CONFIG))
    config["budget"]["max_estimated_usd"] = 1000.0
    guard = BudgetGuard(config=config)
    guard.record(0.0, 4.99)
    with pytest.raises(BudgetExceeded):
        guard.check(0.001, allowance_usd=0.02)


def test_budget_guard_blocks_when_usage_meter_is_high():
    config = json.loads(json.dumps(CONFIG))
    usage = {"usage": {"rolling": {"percent": 95, "status": "ok"}}}
    guard = BudgetGuard(config=config, usage=usage)
    with pytest.raises(BudgetExceeded):
        guard.check(0.001)


def test_budget_guard_allows_healthy_usage():
    usage = {
        "usage": {
            "rolling": {"percent": 10, "status": "ok"},
            "weekly": {"percent": 4, "status": "ok"},
            "monthly": {"percent": 6, "status": "ok"},
        }
    }
    guard = BudgetGuard(config=CONFIG, usage=usage)
    guard.check(0.01)


# --------------------------------------------------------------------------
# CSV round-trip and missing values
# --------------------------------------------------------------------------

def test_csv_round_trip_keeps_nulls_and_columns(tmp_path):
    path = tmp_path / "results.csv"
    row = {
        "phase": "main",
        "trial_id": "MAIN-A-01",
        "condition": "A_dynamic_first",
        "total_input_tokens": 10_000,
        "cached_input_tokens": None,
        "ttft_ms": None,
        "correctness": "correct",
    }
    append_csv(path, row)
    append_csv(path, {**row, "trial_id": "MAIN-A-02"})
    rows = read_csv(path)
    assert len(rows) == 2
    assert rows[0]["total_input_tokens"] == "10000"
    assert rows[0]["cached_input_tokens"] == ""
    assert rows[0]["ttft_ms"] == ""
    with path.open(encoding="utf-8", newline="") as fh:
        header = next(csv.reader(fh))
    assert header[0] == "phase"
    assert "session_id" in header
    assert "modification_verified_one_token" in header


def test_append_csv_writes_header_once(tmp_path):
    path = tmp_path / "results.csv"
    for index in range(3):
        append_csv(path, {"trial_id": f"T{index}"})
    text = path.read_text(encoding="utf-8")
    assert text.count("phase,run_id") == 1


# --------------------------------------------------------------------------
# Aggregation
# --------------------------------------------------------------------------

def make_row(condition, cached, total, cost, ttft, correctness="correct"):
    return {
        "phase": "main",
        "condition": condition,
        "success": "true",
        "total_input_tokens": total,
        "cached_input_tokens": cached,
        "uncached_input_tokens": total - cached,
        "output_tokens": 3,
        "cache_hit_percent": cached / total * 100,
        "ttft_ms": ttft,
        "estimated_total_cost": cost,
        "correctness": correctness,
        "total_latency_ms": (ttft + 200) if ttft is not None else None,
    }


def test_summarise_aggregates_without_double_counting():
    rows = [
        make_row("A_dynamic_first", 0, 1000, 0.10, 900),
        make_row("A_dynamic_first", 100, 1000, 0.09, 850),
        make_row("B_dynamic_last", 900, 1000, 0.02, 400, correctness="review"),
        make_row("B_dynamic_last", 950, 1000, 0.02, 380),
    ]
    summary = analyze.summarise(rows)
    assert summary["successful"] == 4
    assert summary["sum_total_input_tokens"] == 4000
    assert summary["sum_cached_input_tokens"] == 1950
    assert summary["cache_hit_rate_percent"] == pytest.approx(48.75)
    assert summary["correct"] == 3
    assert summary["review"] == 1
    assert summary["accuracy_percent"] == pytest.approx(75.0)


def test_summarise_ignores_failed_rows_and_keeps_nulls():
    rows = [
        make_row("A_dynamic_first", 0, 1000, 0.1, 900),
        {
            "phase": "main",
            "condition": "A_dynamic_first",
            "success": "false",
            "total_input_tokens": "",
            "cached_input_tokens": "",
            "ttft_ms": "",
            "estimated_total_cost": "",
        },
    ]
    summary = analyze.summarise(rows)
    assert summary["successful"] == 1
    assert summary["failed"] == 1
    assert summary["ttft_ms_median"] == pytest.approx(900)


def test_summarise_with_no_ttft_returns_null():
    rows = [make_row("B_dynamic_last", 900, 1000, 0.02, None)]
    summary = analyze.summarise(rows)
    assert summary["ttft_ms_median"] is None
    assert summary["ttft_samples"] == 0


def test_build_summary_pairs_conditions(tmp_path):
    rows = []
    for index in range(1, 4):
        rows.append({**make_row("A_dynamic_first", 0, 1000, 0.1, 900),
                     "trial_id": f"MAIN-A-{index:02d}"})
        rows.append({**make_row("B_dynamic_last", 900, 1000, 0.02, 400),
                     "trial_id": f"MAIN-B-{index:02d}"})
    summary = analyze.build_summary(CONFIG, rows)
    paired = summary["main"]["paired_summary"]
    assert paired["pairs"] == 3
    assert paired["median_hit_delta_percent"] == pytest.approx(90.0)
    assert paired["median_ttft_delta_ms"] == pytest.approx(-500.0)


# --------------------------------------------------------------------------
# Tokenizer-based modification
# --------------------------------------------------------------------------

def test_modification_is_one_token_and_near_target():
    counter = TokenCounter(TOKENIZER)
    document = DOCUMENT.read_text(encoding="utf-8")
    metadata = json.loads(METADATA.read_text(encoding="utf-8"))
    for fraction in (0.05, 0.5, 0.95):
        modification = find_modification(document, metadata, counter, fraction)
        assert modification.verified_one_token is True
        original_tokens = counter.encode(document)
        modified_tokens = counter.encode(modification.modified_document)
        assert len(original_tokens) == len(modified_tokens)
        diffs = [
            i for i, (a, b) in enumerate(zip(original_tokens, modified_tokens)) if a != b
        ]
        assert diffs == [modification.chosen_token_index]
        position = modification.chosen_token_index / len(original_tokens)
        assert abs(position - fraction) < 0.05
        assert modification.original_document != modification.modified_document


def test_modification_does_not_touch_question_answers():
    """The edited sentence must not contain any expected answer value."""
    counter = TokenCounter(TOKENIZER)
    document = DOCUMENT.read_text(encoding="utf-8")
    metadata = json.loads(METADATA.read_text(encoding="utf-8"))
    questions = json.loads(QUESTIONS.read_text(encoding="utf-8"))
    modification = find_modification(document, metadata, counter, 0.5)
    context = document[modification.char_start - 120:modification.char_end + 120].lower()
    for question in questions:
        assert normalize_answer(question["expected_answer"]) not in context


# --------------------------------------------------------------------------
# Chart generation with synthetic data
# --------------------------------------------------------------------------

def synthetic_dataset():
    rng = random.Random(7)
    rows = []
    for index in range(1, 6):
        rows.append(
            {
                **make_row("A_dynamic_first", 64, 10_900, 0.0016,
                           rng.uniform(700, 1100)),
                "trial_id": f"MAIN-A-{index:02d}",
            }
        )
        rows.append(
            {
                **make_row("B_dynamic_last", 10_600, 10_900, 0.0002,
                           rng.uniform(350, 600)),
                "trial_id": f"MAIN-B-{index:02d}",
            }
        )
    for name, fraction in [("unmodified", None), ("mod_05", 0.05),
                           ("mod_50", 0.5), ("mod_95", 0.95)]:
        rows.append(
            {
                "phase": "secondary",
                "condition": name,
                "success": "true",
                "total_input_tokens": 10_900,
                "cached_input_tokens": 500 if fraction == 0.05 else 10_600,
                "cache_hit_percent": 4.6 if fraction == 0.05 else 97.2,
                "ttft_ms": 700,
                "estimated_total_cost": 0.001,
                "modification_fraction": "" if fraction is None else fraction,
                "modification_token_index": 500,
                "modification_original": "The",
                "modification_modified": "A",
                "modification_verified_one_token": "true",
                "theoretical_matching_prefix_tokens": 500,
            }
        )
    return rows


def test_charts_render_with_synthetic_data(tmp_path):
    rows = synthetic_dataset()
    summary = analyze.build_summary(CONFIG, rows)
    out = tmp_path / "charts"
    out.mkdir()

    make_charts.figure_design(out / "fig1_design.png")
    make_charts.figure_tokens(
        out / "fig2_tokens.png",
        make_charts.prompt_composition(CONFIG),
    )
    make_charts.figure_cache_reuse(out / "fig3_cache.png", summary, rows)
    make_charts.figure_cost(out / "fig4_cost.png", summary, CONFIG)
    make_charts.figure_ttft(out / "fig5_ttft.png", summary, rows)
    assert make_charts.figure_modification(out / "fig6_mod.png", summary, rows) is True
    make_charts.figure_table(out / "fig7_table.png", summary, CONFIG)

    for name in (
        "fig1_design.png",
        "fig2_tokens.png",
        "fig3_cache.png",
        "fig4_cost.png",
        "fig5_ttft.png",
        "fig6_mod.png",
        "fig7_table.png",
    ):
        path = out / name
        assert path.exists() and path.stat().st_size > 5_000, name
        assert path.with_suffix(".svg").exists()


def test_chart_handles_missing_ttft(tmp_path):
    rows = synthetic_dataset()
    for row in rows:
        row["ttft_ms"] = None
    summary = analyze.build_summary(CONFIG, rows)
    path = tmp_path / "no_ttft.png"
    make_charts.figure_ttft(path, summary, rows)
    assert path.exists() and path.stat().st_size > 1_000


def test_modification_chart_is_skipped_when_absent(tmp_path):
    rows = synthetic_dataset()
    summary = analyze.build_summary(CONFIG, rows)
    summary["secondary"]["by_condition"] = {}
    path = tmp_path / "mod.png"
    assert make_charts.figure_modification(path, summary, rows) is False
    assert not path.exists()


# --------------------------------------------------------------------------
# Streaming capture, with a fake client (no network)
# --------------------------------------------------------------------------

class FakeUsage:
    def __init__(self, payload):
        self._payload = payload

    def model_dump(self, mode="python"):
        return self._payload


class FakeDelta:
    def __init__(self, content=None, reasoning=None):
        self.content = content
        self.reasoning_content = reasoning


class FakeChoice:
    def __init__(self, delta, finish_reason=None):
        self.delta = delta
        self.finish_reason = finish_reason


class FakeChunk:
    def __init__(self, payload, usage=None, choices=None):
        self._payload = payload
        self.usage = usage
        self.choices = choices or []

    def model_dump(self, mode="python"):
        return self._payload


class FakeStream:
    def __init__(self, chunks):
        self._chunks = chunks

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def __iter__(self):
        return iter(self._chunks)


class FakeCompletions:
    def __init__(self, chunks):
        self._chunks = chunks
        self.calls = []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        return FakeStream(self._chunks)


class FakeClient:
    def __init__(self, chunks):
        self.chat = type("Chat", (), {})()
        self.chat.completions = FakeCompletions(chunks)


def make_fake_chunks(*, include_visible=True, usage=True):
    chunks = [
        FakeChunk(
            {"id": "chat-1", "model": "deepseek-v4.1-flash"},
            choices=[FakeChoice(FakeDelta(reasoning="thinking about it"))],
        ),
        FakeChunk(
            {"id": "chat-1", "model": "deepseek-v4.1-flash"},
            choices=[FakeChoice(FakeDelta(content="21" if include_visible else None))],
        ),
        FakeChunk(
            {"id": "chat-1", "model": "deepseek-v4.1-flash"},
            choices=[FakeChoice(FakeDelta(), finish_reason="stop")],
        ),
    ]
    if usage:
        chunks.append(
            FakeChunk(
                {"id": "chat-1", "model": "deepseek-v4.1-flash"},
                usage=FakeUsage(
                    {
                        "prompt_tokens": 10_000,
                        "completion_tokens": 2,
                        "prompt_tokens_details": {"cached_tokens": 9_600},
                    }
                ),
            )
        )
    return chunks


def test_call_streaming_ignores_reasoning_for_ttft():
    from run_experiment import call_streaming

    client = FakeClient(make_fake_chunks())
    messages = build_messages("DOC", "Q?", "T", "B_dynamic_last", "run")
    result = call_streaming(client, CONFIG, messages, "session-1")
    assert result["error"] is None
    assert result["content"] == "21"
    assert result["ttft_ms"] is not None and result["ttft_ms"] >= 0
    assert result["first_any_event_ms"] is not None
    assert result["ttft_ms"] >= result["first_any_event_ms"]
    assert result["usage"]["prompt_tokens_details"]["cached_tokens"] == 9_600
    assert result["finish_reason"] == "stop"

    sent = client.chat.completions.calls[0]
    assert sent["stream"] is True
    assert sent["stream_options"] == {"include_usage": True}
    assert sent["extra_body"] == {"thinking": {"type": "disabled"}}
    assert sent["extra_headers"]["x-opencode-session"] == "session-1"
    assert sent["max_tokens"] == CONFIG["generation"]["max_tokens"]


def test_call_streaming_reports_null_ttft_without_visible_text():
    from run_experiment import call_streaming

    client = FakeClient(make_fake_chunks(include_visible=False))
    result = call_streaming(client, CONFIG, [], "session-2")
    assert result["content"] == ""
    assert result["ttft_ms"] is None
    assert result["first_any_event_ms"] is not None


def test_make_row_records_missing_usage_as_null(tmp_path):
    from run_experiment import make_row

    question = {
        "id": "Q001",
        "question": "q",
        "expected_answer": "24 days",
        "accepted_answers": ["24"],
        "source_section": "4. Leave",
    }
    messages = build_messages("DOC", "q", "T", "A_dynamic_first", "run")
    result = {
        "request_body": {},
        "request_start_utc": "2026-12-07T11:00:00.000Z",
        "session_id": "s",
        "content": "24 days",
        "usage": None,
        "response_id": "r",
        "model_returned": "m",
        "finish_reason": "stop",
        "ttft_ms": 500.0,
        "total_latency_ms": 700.0,
        "chunks": [],
        "error": None,
    }
    row = make_row(
        CONFIG,
        "run-1",
        phase="main",
        trial_id="MAIN-A-01",
        attempt=1,
        condition="A_dynamic_first",
        logical_order="A_dynamic_first",
        question=question,
        timestamp="T",
        messages=messages,
        document_hash="d",
        isolation_id=None,
        session_id="s",
        warmup=False,
        warmup_index=None,
        cache_state="warm",
        result=result,
    )
    assert row["success"] == "true"
    assert row["total_input_tokens"] is None
    assert row["cached_input_tokens"] is None
    assert row["cache_hit_percent"] is None
    assert row["correctness"] == "correct"

