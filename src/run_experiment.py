"""Run the pilot, primary and secondary prompt-caching experiments."""

from __future__ import annotations

import argparse
import json
import random
import sys
import time
from pathlib import Path
from typing import Any

from openai import OpenAI

from build_prompts import (
    build_messages,
    canonical_prompt,
    find_modification,
    prompt_hash,
)
from common import (
    BudgetExceeded,
    BudgetGuard,
    RESULT_FIELDS,
    append_csv,
    as_number,
    estimate_cost,
    evaluate_answer,
    fetch_usage,
    iso_utc,
    load_config,
    load_questions,
    log,
    parse_usage,
    parse_utc,
    project_path,
    provider_opencode_usage,
    resolve_api_key,
    utc_now,
    worst_case_cost,
    write_csv,
)
from tokenization import TokenCounter, sha256_text

PHASE_PILOT = "pilot"
PHASE_WARMUP = "warmup"
PHASE_MAIN = "main"
PHASE_SEC_WARMUP = "secondary_warmup"
PHASE_SECONDARY = "secondary"


def make_run_id(config: dict) -> str:
    stamp = utc_now().strftime("%Y%m%dT%H%M%SZ")
    return f"{config['experiment']['run_id_prefix']}-{stamp}-{random.Random().randint(0x1000, 0xFFFF):04x}"


def make_client(config: dict, key: str) -> OpenAI:
    provider = config["provider"]
    generation = config["generation"]
    return OpenAI(
        api_key=key,
        base_url=provider["base_url"],
        max_retries=int(generation.get("max_retries", 0)),
        timeout=float(generation.get("request_timeout_seconds", 120)),
        default_headers={
            "User-Agent": provider.get("user_agent", "prompt-caching-research/1.0"),
            "x-opencode-session": f"{provider.get('session_prefix', 'pce')}-bootstrap",
        },
    )


def request_body(config: dict, messages: list[dict]) -> dict:
    """Body sent on the wire.

    ``extra_body`` holds provider-specific options that the OpenAI SDK does not
    know about; the experiment records the full body so the payload structure
    can be documented in the write-up.
    """
    generation = config["generation"]
    body: dict[str, Any] = {
        "model": config["provider"]["model_requested"],
        "messages": messages,
        "max_tokens": int(generation["max_tokens"]),
        "temperature": float(generation.get("temperature", 0.0)),
        "stream": True,
        "stream_options": {"include_usage": True},
    }
    if generation.get("thinking") == "disabled":
        body["extra_body"] = {"thinking": {"type": "disabled"}}
    return body


def call_streaming(
    client: OpenAI,
    config: dict,
    messages: list[dict],
    session_id: str,
) -> dict:
    """Run one streaming request and return timing, text and raw chunks."""
    body = request_body(config, messages)
    started_wall = utc_now()
    started = time.perf_counter_ns()
    first_visible_ns: int | None = None
    first_any_ns: int | None = None
    content_parts: list[str] = []
    reasoning_parts: list[str] = []
    chunks: list[dict] = []
    usage = None
    response_id = None
    model_returned = None
    finish_reason = None
    error: Exception | None = None

    try:
        with client.chat.completions.create(
            **body,
            extra_headers={"x-opencode-session": session_id},
        ) as stream:
            for chunk in stream:
                now = time.perf_counter_ns()
                if first_any_ns is None:
                    first_any_ns = now
                chunk_dump = chunk.model_dump(mode="json")
                chunks.append(chunk_dump)
                if response_id is None:
                    response_id = chunk_dump.get("id")
                if model_returned is None:
                    model_returned = chunk_dump.get("model")
                if chunk.usage is not None:
                    usage = chunk.usage.model_dump(mode="json")
                if chunk.choices:
                    choice = chunk.choices[0]
                    delta = choice.delta
                    if delta is not None:
                        text = getattr(delta, "content", None)
                        reasoning = getattr(delta, "reasoning_content", None)
                        if reasoning:
                            reasoning_parts.append(reasoning)
                        if text:
                            if first_visible_ns is None:
                                first_visible_ns = now
                            content_parts.append(text)
                    if choice.finish_reason:
                        finish_reason = choice.finish_reason
    except Exception as exc:  # noqa: BLE001 - recorded for the experiment
        error = exc

    ended = time.perf_counter_ns()
    total_ms = (ended - started) / 1_000_000
    ttft_ms = (
        (first_visible_ns - started) / 1_000_000
        if first_visible_ns is not None
        else None
    )
    first_any_ms = (
        (first_any_ns - started) / 1_000_000 if first_any_ns is not None else None
    )
    return {
        "request_body": body,
        "request_start_utc": iso_utc(started_wall),
        "session_id": session_id,
        "content": "".join(content_parts),
        "reasoning_content": "".join(reasoning_parts),
        "usage": usage,
        "response_id": response_id,
        "model_returned": model_returned,
        "finish_reason": finish_reason,
        "ttft_ms": ttft_ms,
        "first_any_event_ms": first_any_ms,
        "total_latency_ms": total_ms,
        "chunks": chunks,
        "error": error,
    }


def row_base(config: dict, run_id: str) -> dict:
    return {
        "run_id": run_id,
        "provider": config["provider"]["name"],
        "model_requested": config["provider"]["model_requested"],
        "reference_document_hash": config.get("_document_hash"),
        "cache_write_lifetime": "not_applicable",
        "retry_of": "",
    }


def make_row(
    config: dict,
    run_id: str,
    *,
    phase: str,
    trial_id: str,
    attempt: int,
    condition: str,
    logical_order: str,
    question: dict,
    timestamp: str,
    messages: list[dict],
    document_hash: str,
    isolation_id: str | None,
    session_id: str,
    warmup: bool,
    warmup_index: int | None,
    cache_state: str,
    result: dict,
    modification: dict | None = None,
    cache_established: bool | None = None,
) -> dict:
    row = row_base(config, run_id)
    row.update(
        {
            "phase": phase,
            "trial_id": trial_id,
            "attempt": attempt,
            "condition": condition,
            "logical_order": logical_order,
            "question_id": question["id"],
            "question": question["question"],
            "expected_answer": question["expected_answer"],
            "source_section": question["source_section"],
            "dynamic_timestamp": timestamp,
            "prompt_hash": prompt_hash(messages),
            "reference_document_hash": document_hash,
            "isolation_id": isolation_id or "",
            "session_id": session_id,
            "warmup": str(bool(warmup)).lower(),
            "warmup_index": "" if warmup_index is None else warmup_index,
            "cache_state": cache_state,
        }
    )
    error = result.get("error")
    row["success"] = str(error is None).lower()
    if error is not None:
        row.update(
            {
                "error_type": type(error).__name__,
                "error_message": str(error)[:1000],
                "actual_answer": result.get("content") or "",
                "correctness": "",
                "match_type": "error",
                "manual_review_required": "false",
            }
        )
        return row

    usage_raw = result.get("usage")
    parsed = parse_usage(usage_raw, config["provider"]["accounting_mode"])
    op = provider_opencode_usage(usage_raw)
    when = parse_utc(result["request_start_utc"])
    our_cost = estimate_cost(
        parsed["total_input_tokens"] or 0,
        parsed["cached_input_tokens"] or 0,
        parsed["cache_write_tokens"] or 0,
        parsed["output_tokens"] or 0,
        config["pricing"],
        when,
    )
    provider_cost = as_number(op.get("provider_list_cost"))
    total_cost = provider_cost if provider_cost is not None else our_cost["estimated_total_cost"]
    evaluation = evaluate_answer(
        result.get("content"),
        question["expected_answer"],
        question.get("accepted_answers", []),
    )
    row.update(
        {
            "model_returned": result.get("model_returned") or "",
            "request_start_utc": result.get("request_start_utc"),
            "total_input_tokens": parsed["total_input_tokens"],
            "uncached_input_tokens": parsed["uncached_input_tokens"],
            "cached_input_tokens": parsed["cached_input_tokens"],
            "cache_write_tokens": parsed["cache_write_tokens"],
            "output_tokens": parsed["output_tokens"],
            "reasoning_tokens": parsed["reasoning_tokens"],
            "cache_hit_percent": parsed["cache_hit_percent"],
            "ttft_ms": result.get("ttft_ms"),
            "total_latency_ms": result.get("total_latency_ms"),
            "estimated_input_cost": our_cost["estimated_input_cost"],
            "estimated_output_cost": our_cost["estimated_output_cost"],
            "estimated_total_cost": total_cost,
            "peak_multiplier": our_cost["peak_multiplier"],
            "provider_list_cost": op.get("provider_list_cost"),
            "provider_allowance": op.get("provider_allowance"),
            "billing_source": op.get("billing_source"),
            "actual_answer": result.get("content") or "",
            "correctness": (
                "correct" if evaluation["correct"] else "review"
                if evaluation["manual_review_required"] else "incorrect"
            ),
            "match_type": evaluation["match_type"],
            "manual_review_required": str(
                bool(evaluation["manual_review_required"])
            ).lower(),
            "response_id": result.get("response_id") or "",
            "finish_reason": result.get("finish_reason") or "",
        }
    )
    if modification:
        row.update(
            {
                "modification_fraction": modification.get("target_fraction"),
                "modification_token_index": modification.get("chosen_token_index"),
                "modification_original": modification.get("original_word"),
                "modification_modified": modification.get("modified_word"),
                "modification_verified_one_token": str(
                    bool(modification.get("verified_one_token"))
                ).lower(),
                "theoretical_matching_prefix_tokens": modification.get(
                    "chosen_token_index"
                ),
            }
        )
    if cache_established is not None:
        row["cache_established"] = str(bool(cache_established)).lower()
    row["_budget_cost"] = total_cost
    row["_budget_allowance"] = as_number(op.get("provider_allowance")) or total_cost
    return row


def record_row(raw_path: Path, csv_path: Path, row: dict, result: dict) -> None:
    record = dict(row)
    record["timings"] = {
        "ttft_ms": result.get("ttft_ms"),
        "first_any_event_ms": result.get("first_any_event_ms"),
        "total_latency_ms": result.get("total_latency_ms"),
    }
    record["raw_response"] = {
        "id": result.get("response_id"),
        "model": result.get("model_returned"),
        "content": result.get("content"),
        "reasoning_content": result.get("reasoning_content"),
        "usage": result.get("usage"),
        "finish_reason": result.get("finish_reason"),
        "chunks": result.get("chunks"),
    }
    record["request_payload"] = result.get("request_body")
    raw_path.parent.mkdir(parents=True, exist_ok=True)
    with raw_path.open("a", encoding="utf-8", newline="\n") as fh:
        fh.write(json.dumps(record, ensure_ascii=False) + "\n")
    append_csv(csv_path, row)


def load_successful_trials(raw_path: Path) -> set[str]:
    done: set[str] = set()
    if not raw_path.exists():
        return done
    with raw_path.open("r", encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                item = json.loads(line)
            except json.JSONDecodeError:
                continue
            if str(item.get("success")).lower() == "true":
                done.add(item["trial_id"])
    return done


def prepare(config: dict) -> dict:
    doc_path = project_path(config["paths"]["document"])
    doc = doc_path.read_text(encoding="utf-8")
    meta_path = project_path(config["paths"]["document_metadata"])
    metadata = json.loads(meta_path.read_text(encoding="utf-8"))
    questions = load_questions(project_path(config["paths"]["questions"]))
    by_id = {q["id"]: q for q in questions}
    ordered = [by_id[qid] for qid in config["experiment"]["question_order"]]
    counter = TokenCounter(project_path(config["paths"]["tokenizer"]))
    return {
        "document": doc,
        "document_hash": sha256_text(doc),
        "metadata": metadata,
        "questions": ordered,
        "counter": counter,
        "doc_path": doc_path,
    }


def budget_call(config: dict, guard: BudgetGuard, counter: TokenCounter, messages: list[dict]) -> float:
    estimate = counter.estimate(canonical_prompt(messages))
    input_tokens = int(estimate.count * float(config["budget"]["input_token_margin"])) + 200
    worst = worst_case_cost(
        input_tokens,
        int(config["generation"]["max_tokens"]),
        config["pricing"],
        utc_now(),
    )
    guard.check(worst)
    return worst


def execute(
    client: OpenAI,
    config: dict,
    guard: BudgetGuard,
    counter: TokenCounter,
    raw_path: Path,
    csv_path: Path,
    *,
    phase: str,
    run_id: str,
    trial_id: str,
    attempt: int,
    condition: str,
    logical_order: str,
    question: dict,
    timestamp: str,
    messages: list[dict],
    document_hash: str,
    isolation_id: str | None,
    session_id: str,
    warmup: bool,
    warmup_index: int | None,
    cache_state: str,
    modification: dict | None = None,
    cache_established: bool | None = None,
    skip_budget: bool = False,
) -> dict:
    if not skip_budget:
        budget_call(config, guard, counter, messages)
    result = call_streaming(client, config, messages, session_id)
    row = make_row(
        config,
        run_id,
        phase=phase,
        trial_id=trial_id,
        attempt=attempt,
        condition=condition,
        logical_order=logical_order,
        question=question,
        timestamp=timestamp,
        messages=messages,
        document_hash=document_hash,
        isolation_id=isolation_id,
        session_id=session_id,
        warmup=warmup,
        warmup_index=warmup_index,
        cache_state=cache_state,
        result=result,
        modification=modification,
        cache_established=cache_established,
    )
    record_row(raw_path, csv_path, row, result)
    if row["success"] == "true":
        guard.record(as_number(row.get("_budget_cost")), as_number(row.get("_budget_allowance")))
        log(
            f"{trial_id}: cached={row.get('cached_input_tokens')} "
            f"input={row.get('total_input_tokens')} ttft={row.get('ttft_ms'):.1f}ms "
            f"cost=${float(row.get('estimated_total_cost') or 0):.6f}"
            if row.get("ttft_ms") is not None
            else f"{trial_id}: usage={row.get('total_input_tokens')} (no visible text)"
        )
    else:
        log(f"{trial_id}: FAILED {row.get('error_type')}: {row.get('error_message')}")
    return row


def run_pilot(
    client: OpenAI,
    config: dict,
    guard: BudgetGuard,
    prepared: dict,
    run_id: str,
    raw_path: Path,
    csv_path: Path,
    resume: bool,
) -> dict:
    done = load_successful_trials(raw_path) if resume else set()
    counter = prepared["counter"]
    doc = prepared["document"]
    questions = prepared["questions"]
    question = questions[1]  # equipment reimbursement, easy to verify
    timestamp = utc_now().replace(microsecond=0).isoformat().replace("+00:00", "Z")
    isolation = f"{run_id}-pilot-positive"
    messages = build_messages(
        doc,
        question["question"],
        timestamp,
        "B_dynamic_last",
        run_id,
        isolation_id=isolation,
    )
    cache_hits = 0
    for index in range(4):
        trial_id = f"PILOT-PC-{index + 1:02d}"
        if trial_id in done:
            continue
        row = execute(
            client,
            config,
            guard,
            counter,
            raw_path,
            csv_path,
            phase=PHASE_PILOT,
            run_id=run_id,
            trial_id=trial_id,
            attempt=1,
            condition="pilot_positive_control",
            logical_order="B_dynamic_last",
            question=question,
            timestamp=timestamp,
            messages=messages,
            document_hash=prepared["document_hash"],
            isolation_id=isolation,
            session_id=f"{config['provider']['session_prefix']}-{run_id}-pilot-pc",
            warmup=index > 0,
            warmup_index=index,
            cache_state="cold_first_request" if index == 0 else "warm_attempt",
            skip_budget=False,
        )
        if as_number(row.get("cached_input_tokens")) and float(row["cached_input_tokens"]) > 0:
            cache_hits += 1

    # One request in each primary arrangement, with the same question and time.
    for condition, order in [
        ("A_dynamic_first", "A_dynamic_first"),
        ("B_dynamic_last", "B_dynamic_last"),
    ]:
        trial_id = f"PILOT-{'A' if condition.startswith('A') else 'B'}-01"
        if trial_id in done:
            continue
        isolation = f"{run_id}-pilot-ab"
        pair_messages = build_messages(
            doc,
            questions[2]["question"],
            timestamp,
            condition,
            run_id,
            isolation_id=isolation,
        )
        execute(
            client,
            config,
            guard,
            counter,
            raw_path,
            csv_path,
            phase=PHASE_PILOT,
            run_id=run_id,
            trial_id=trial_id,
            attempt=1,
            condition=condition,
            logical_order=order,
            question=questions[2],
            timestamp=timestamp,
            messages=pair_messages,
            document_hash=prepared["document_hash"],
            isolation_id=isolation,
            session_id=f"{config['provider']['session_prefix']}-{run_id}-pilot-{condition}",
            warmup=False,
            warmup_index=None,
            cache_state="cold_first_request",
        )
    return {"positive_control_cache_hits": cache_hits}


def warmup_phase(
    client: OpenAI,
    config: dict,
    guard: BudgetGuard,
    prepared: dict,
    run_id: str,
    raw_path: Path,
    csv_path: Path,
    resume: bool,
) -> dict:
    done = load_successful_trials(raw_path) if resume else set()
    counter = prepared["counter"]
    doc = prepared["document"]
    questions = prepared["questions"]
    warmup_count = int(config["experiment"]["warmup_requests_per_condition"])
    cache_hits_by_condition: dict[str, int] = {"A_dynamic_first": 0, "B_dynamic_last": 0}

    for condition in ["A_dynamic_first", "B_dynamic_last"]:
        extra = 0
        index = 0
        while index < warmup_count + extra:
            question = questions[index % len(questions)]
            # Real clock, truncated to whole seconds: an unmeasured warm-up
            # request should not claim a timestamp from earlier in the day.
            timestamp = (
                utc_now().replace(microsecond=0).isoformat().replace("+00:00", "Z")
            )
            trial_id = f"WARM-{'A' if condition.startswith('A') else 'B'}-{index + 1:02d}"
            if trial_id not in done:
                messages = build_messages(
                    doc, question["question"], timestamp, condition, run_id
                )
                row = execute(
                    client,
                    config,
                    guard,
                    counter,
                    raw_path,
                    csv_path,
                    phase=PHASE_WARMUP,
                    run_id=run_id,
                    trial_id=trial_id,
                    attempt=1,
                    condition=condition,
                    logical_order=condition,
                    question=question,
                    timestamp=timestamp,
                    messages=messages,
                    document_hash=prepared["document_hash"],
                    isolation_id=None,
                    session_id=f"{config['provider']['session_prefix']}-{run_id}-{condition}",
                    warmup=True,
                    warmup_index=index,
                    cache_state="cold_first_request" if index == 0 else "warm_attempt",
                )
                cached = as_number(row.get("cached_input_tokens")) or 0
                if cached > 0:
                    cache_hits_by_condition[condition] += 1
            index += 1
            # If a long stable prefix has not produced a hit after the configured
            # warm-up count, allow two extra attempts for the dynamic-last case.
            if (
                condition == "B_dynamic_last"
                and index >= warmup_count
                and cache_hits_by_condition[condition] == 0
                and extra == 0
            ):
                extra = 2
    return {"warmup_cache_hits_by_condition": cache_hits_by_condition}


def main_phase(
    client: OpenAI,
    config: dict,
    guard: BudgetGuard,
    prepared: dict,
    run_id: str,
    raw_path: Path,
    csv_path: Path,
    resume: bool,
) -> dict:
    done = load_successful_trials(raw_path) if resume else set()
    counter = prepared["counter"]
    doc = prepared["document"]
    questions = prepared["questions"]
    trials = int(config["experiment"]["primary_trials"])
    order_rng = random.Random(int(config["experiment"]["condition_order_seed"]))
    pair_orders = []
    results = []

    for pair_index in range(trials):
        question = questions[pair_index % len(questions)]
        # Both halves of a pair must share one timestamp so the only
        # difference between them is where that timestamp sits.  Using the
        # real clock keeps "Current timestamp" honest; truncating to whole
        # seconds makes it stable and reproducible within the pair.
        timestamp = utc_now().replace(microsecond=0).isoformat().replace("+00:00", "Z")
        if order_rng.random() < 0.5:
            condition_order = ["A_dynamic_first", "B_dynamic_last"]
        else:
            condition_order = ["B_dynamic_last", "A_dynamic_first"]
        pair_orders.append({"pair": pair_index + 1, "order": condition_order})
        for condition in condition_order:
            trial_id = (
                f"MAIN-{'A' if condition.startswith('A') else 'B'}-{pair_index + 1:02d}"
            )
            if trial_id in done:
                continue
            messages = build_messages(
                doc, question["question"], timestamp, condition, run_id
            )
            row = execute(
                client,
                config,
                guard,
                counter,
                raw_path,
                csv_path,
                phase=PHASE_MAIN,
                run_id=run_id,
                trial_id=trial_id,
                attempt=1,
                condition=condition,
                logical_order=condition,
                question=question,
                timestamp=timestamp,
                messages=messages,
                document_hash=prepared["document_hash"],
                isolation_id=None,
                session_id=f"{config['provider']['session_prefix']}-{run_id}-{condition}",
                warmup=False,
                warmup_index=None,
                cache_state="warm_after_warmup",
            )
            results.append(row)
    return {"pair_orders": pair_orders, "rows": len(results)}


def secondary_phase(
    client: OpenAI,
    config: dict,
    guard: BudgetGuard,
    prepared: dict,
    run_id: str,
    raw_path: Path,
    csv_path: Path,
    resume: bool,
) -> dict:
    done = load_successful_trials(raw_path) if resume else set()
    counter = prepared["counter"]
    doc = prepared["document"]
    metadata = prepared["metadata"]
    questions = prepared["questions"]
    n_trials = int(config["experiment"]["secondary_trials_per_condition"])
    conditions = list(config["experiment"]["secondary_conditions"])
    fractions = {"unmodified": None, "mod_05": 0.05, "mod_50": 0.50, "mod_95": 0.95}
    summary: dict[str, Any] = {"trials": [], "not_established": 0}
    trial_counter = 0

    for condition in conditions:
        fraction = fractions[condition]
        modification = None
        modified_doc = doc
        if fraction is not None:
            found = find_modification(doc, metadata, counter, fraction)
            modification = found.as_dict()
            modified_doc = found.modified_document
        for trial_index in range(1, n_trials + 1):
            trial_counter += 1
            question = questions[(trial_counter - 1) % len(questions)]
            timestamp = (
                utc_now().replace(microsecond=0).isoformat().replace("+00:00", "Z")
            )
            isolation = f"{run_id}-sec-{condition}-{trial_index}"
            trial_id = f"SEC-{condition}-{trial_index:02d}"
            if trial_id in done:
                continue

            messages_original = build_messages(
                doc,
                question["question"],
                timestamp,
                "B_dynamic_last",
                run_id,
                isolation_id=isolation,
            )

            # Establish and verify the original document's cache.  The prompt
            # is identical across these attempts, so a hit is unambiguous.
            established = False
            warm_rows = []
            for warm_index in range(4):
                warm_id = f"SEC-WARM-{condition}-{trial_index:02d}-{warm_index + 1}"
                warm_row = execute(
                    client,
                    config,
                    guard,
                    counter,
                    raw_path,
                    csv_path,
                    phase=PHASE_SEC_WARMUP,
                    run_id=run_id,
                    trial_id=warm_id,
                    attempt=1,
                    condition=condition,
                    logical_order="B_dynamic_last",
                    question=question,
                    timestamp=timestamp,
                    messages=messages_original,
                    document_hash=sha256_text(doc),
                    isolation_id=isolation,
                    session_id=f"{config['provider']['session_prefix']}-{run_id}-sec-{condition}-{trial_index}",
                    warmup=True,
                    warmup_index=warm_index,
                    cache_state="cold_first_request" if warm_index == 0 else "warm_attempt",
                    modification=modification,
                    cache_established=None,
                )
                warm_rows.append(warm_row)
                cached = as_number(warm_row.get("cached_input_tokens"))
                if cached is not None and cached > 0:
                    established = True
                    break

            if not established:
                summary["not_established"] += 1
                log(
                    f"{trial_id}: original cache not established after {len(warm_rows)} warm-up requests; "
                    "modified request not sent."
                )
                row = {
                    **row_base(config, run_id),
                    "phase": PHASE_SECONDARY,
                    "trial_id": trial_id,
                    "attempt": 1,
                    "condition": condition,
                    "logical_order": "B_dynamic_last",
                    "question_id": question["id"],
                    "question": question["question"],
                    "expected_answer": question["expected_answer"],
                    "source_section": question["source_section"],
                    "dynamic_timestamp": timestamp,
                    "reference_document_hash": sha256_text(modified_doc),
                    "isolation_id": isolation,
                    "session_id": f"{config['provider']['session_prefix']}-{run_id}-sec-{condition}-{trial_index}",
                    "warmup": "false",
                    "cache_state": "not_established",
                    "success": "false",
                    "error_type": "CacheNotEstablished",
                    "error_message": "No cached tokens after four identical warm-up requests.",
                    "cache_established": "false",
                }
                if modification:
                    row.update(
                        {
                            "modification_fraction": modification["target_fraction"],
                            "modification_token_index": modification["chosen_token_index"],
                            "modification_original": modification["original_word"],
                            "modification_modified": modification["modified_word"],
                            "modification_verified_one_token": str(
                                modification["verified_one_token"]
                            ).lower(),
                            "theoretical_matching_prefix_tokens": modification[
                                "chosen_token_index"
                            ],
                        }
                    )
                record_row(raw_path, csv_path, row, {"request_body": None})
                summary["trials"].append({"trial_id": trial_id, "established": False})
                continue

            messages_modified = build_messages(
                modified_doc,
                question["question"],
                timestamp,
                "B_dynamic_last",
                run_id,
                isolation_id=isolation,
            )
            modified_row = execute(
                client,
                config,
                guard,
                counter,
                raw_path,
                csv_path,
                phase=PHASE_SECONDARY,
                run_id=run_id,
                trial_id=trial_id,
                attempt=1,
                condition=condition,
                logical_order="B_dynamic_last",
                question=question,
                timestamp=timestamp,
                messages=messages_modified,
                document_hash=sha256_text(modified_doc),
                isolation_id=isolation,
                session_id=f"{config['provider']['session_prefix']}-{run_id}-sec-{condition}-{trial_index}",
                warmup=False,
                warmup_index=None,
                cache_state="warm_after_original_cache",
                modification=modification,
                cache_established=True,
            )
            summary["trials"].append(
                {
                    "trial_id": trial_id,
                    "established": True,
                    "cached_input_tokens": as_number(modified_row.get("cached_input_tokens")),
                    "total_input_tokens": as_number(modified_row.get("total_input_tokens")),
                }
            )
    return summary


def usage_command(config: dict, key: str, run_id: str) -> dict:
    usage = fetch_usage(config, key)
    out = {
        "run_id": run_id,
        "checked_utc": iso_utc(utc_now()),
        "source": config["provider"]["usage_endpoint"],
        "usage": usage.get("usage", usage),
    }
    path = project_path(config["paths"]["results"]) / f"usage_{run_id}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(out, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(out, indent=2))
    return out


def rebuild_csv(config: dict) -> None:
    raw_dir = project_path(config["paths"]["raw"])
    rows: list[dict] = []
    if raw_dir.exists():
        for path in sorted(raw_dir.glob("*.jsonl")):
            with path.open("r", encoding="utf-8") as fh:
                for line in fh:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        item = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    rows.append(item)
    out = project_path(config["paths"]["results"]) / "experiment_results.csv"
    write_csv(out, rows, RESULT_FIELDS)
    log(f"Wrote {len(rows)} rows to {out}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "phase",
        choices=["usage", "pilot", "warmup", "main", "secondary", "all", "rebuild"],
    )
    parser.add_argument("--config", type=Path, default=None)
    parser.add_argument("--run-id", default=None)
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--skip-pilot-check", action="store_true")
    args = parser.parse_args()

    config = load_config(args.config)
    run_id = args.run_id or make_run_id(config)
    prepared = prepare(config)
    config["_document_hash"] = prepared["document_hash"]
    results_dir = project_path(config["paths"]["results"])
    raw_dir = project_path(config["paths"]["raw"])
    results_dir.mkdir(parents=True, exist_ok=True)
    raw_dir.mkdir(parents=True, exist_ok=True)
    run_config_path = results_dir / f"run_config_{run_id}.json"
    if not run_config_path.exists():
        run_config_path.write_text(
            json.dumps(
                {
                    "run_id": run_id,
                    "created_utc": iso_utc(utc_now()),
                    "config": config,
                    "document": {
                        "path": config["paths"]["document"],
                        "sha256": prepared["document_hash"],
                        "words": len(prepared["document"].split()),
                        "characters": len(prepared["document"]),
                        "estimated_tokens": prepared["counter"].estimate(
                            prepared["document"]
                        ).count,
                        "tokenizer": prepared["counter"].name,
                    },
                },
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )

    if args.phase == "rebuild":
        rebuild_csv(config)
        return

    key, auth_source = resolve_api_key(config)
    usage = None
    try:
        usage = fetch_usage(config, key)
        (results_dir / f"usage_start_{run_id}.json").write_text(
            json.dumps(
                {
                    "run_id": run_id,
                    "checked_utc": iso_utc(utc_now()),
                    "source": config["provider"]["usage_endpoint"],
                    "usage": usage.get("usage", usage),
                },
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )
        log(
            "Usage before run: "
            + json.dumps(usage.get("usage", usage), separators=(",", ":"))
        )
    except Exception as exc:  # noqa: BLE001
        log(f"WARNING: could not read usage endpoint: {exc}")

    if args.phase == "usage":
        usage_command(config, key, run_id)
        return

    guard = BudgetGuard(config=config, usage=usage)
    client = make_client(config, key)
    log(
        f"Run {run_id}; model={config['provider']['model_requested']}; "
        f"auth={auth_source}; budget=${guard.max_estimated:.2f}; "
        f"allowance cap=${guard.allowance_cap:.2f}"
    )

    if args.dry_run:
        log("Dry run requested; no paid requests will be sent.")
        return

    pilot_raw = raw_dir / f"pilot_{run_id}.jsonl"
    main_raw = raw_dir / f"main_{run_id}.jsonl"
    secondary_raw = raw_dir / f"secondary_{run_id}.jsonl"
    csv_path = results_dir / "experiment_results.csv"

    if args.phase in ("pilot", "all"):
        if args.resume and pilot_raw.exists():
            pass
        elif pilot_raw.exists() and not args.resume:
            raise SystemExit(
                f"Pilot file already exists for this run: {pilot_raw}. Use --resume or a new --run-id."
            )
        log("Pilot: positive control (4 identical eligible prompts) + one A/B request.")
        pilot = run_pilot(
            client, config, guard, prepared, run_id, pilot_raw, csv_path, args.resume
        )
        log(f"Pilot result: {json.dumps(pilot)}")
        if (
            args.phase == "all"
            and pilot["positive_control_cache_hits"] == 0
            and not args.skip_pilot_check
        ):
            raise SystemExit(
                "Pilot failed: no cache hit in the positive control. "
                "Not spending money on the main experiment. Investigate routing, "
                "session headers and cache reporting first."
            )

    if args.phase in ("warmup", "all"):
        if args.phase == "warmup" and main_raw.exists() and not args.resume:
            raise SystemExit(
                f"Main file already exists for this run: {main_raw}. Use --resume or a new --run-id."
            )
        log("Warm-up: 3 requests per condition, with extra attempts for the stable-prefix condition if needed.")
        warm = warmup_phase(
            client, config, guard, prepared, run_id, main_raw, csv_path, args.resume
        )
        log(f"Warm-up result: {json.dumps(warm)}")

    if args.phase in ("main", "all"):
        if main_raw.exists() and not args.resume and args.phase == "main":
            raise SystemExit(
                f"Main file already exists for this run: {main_raw}. Use --resume or a new --run-id."
            )
        log("Main: 20 paired measured requests per condition.")
        summary = main_phase(
            client, config, guard, prepared, run_id, main_raw, csv_path, args.resume
        )
        log(f"Main phase finished: {len(summary['pair_orders'])} pairs.")

    if args.phase in ("secondary", "all"):
        if secondary_raw.exists() and not args.resume and args.phase == "secondary":
            raise SystemExit(
                f"Secondary file already exists: {secondary_raw}. Use --resume or a new --run-id."
            )
        log("Secondary: modification at 5%, 50% and 95%, plus an unmodified control.")
        sec = secondary_phase(
            client,
            config,
            guard,
            prepared,
            run_id,
            secondary_raw,
            csv_path,
            args.resume,
        )
        log(f"Secondary result: {json.dumps(sec)[:2000]}")

    rebuild_csv(config)
    try:
        end_usage = fetch_usage(config, key)
        (results_dir / f"usage_end_{run_id}.json").write_text(
            json.dumps(
                {
                    "run_id": run_id,
                    "checked_utc": iso_utc(utc_now()),
                    "source": config["provider"]["usage_endpoint"],
                    "usage": end_usage.get("usage", end_usage),
                },
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )
        log(
            "Usage after run: "
            + json.dumps(end_usage.get("usage", end_usage), separators=(",", ":"))
        )
    except Exception as exc:  # noqa: BLE001
        log(f"WARNING: could not read end usage endpoint: {exc}")

    log(
        f"Budget guard: estimated list spend ${guard.spent_estimated_usd:.6f}; "
        f"allowance consumed ${guard.spent_allowance_usd:.6f} "
        f"of ${guard.allowance_cap:.2f} cap."
    )
    if guard.events:
        (results_dir / f"budget_events_{run_id}.json").write_text(
            json.dumps(guard.events, indent=2) + "\n", encoding="utf-8"
        )


if __name__ == "__main__":
    try:
        main()
    except BudgetExceeded as exc:
        log(f"BUDGET STOP: {exc}")
        raise SystemExit(2)
