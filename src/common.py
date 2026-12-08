"""Shared configuration, accounting, budget and evaluation helpers."""

from __future__ import annotations

import csv
import json
import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

PROJECT_ROOT = Path(__file__).resolve().parents[1]


def load_config(path: Path | str | None = None) -> dict:
    config_path = Path(path) if path else PROJECT_ROOT / "config.json"
    with config_path.open("r", encoding="utf-8") as fh:
        return json.load(fh)


def project_path(value: str | Path) -> Path:
    path = Path(value)
    return path if path.is_absolute() else PROJECT_ROOT / path


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def iso_utc(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def parse_utc(value: str) -> datetime:
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    return datetime.fromisoformat(text).astimezone(timezone.utc)


def find_opencode_cli(config: dict) -> Path | None:
    configured = os.environ.get("OPENCODE_CLI") or config.get("provider", {}).get(
        "opencode_cli_path", ""
    )
    if configured:
        path = Path(configured).expanduser()
        if path.exists():
            return path
    on_path = shutil.which("opencode")
    if on_path:
        return Path(on_path)
    appdata = os.environ.get("APPDATA", "")
    if appdata:
        cli_root = Path(appdata) / "ai.opencode.desktop" / "cli"
        if cli_root.exists():
            candidates = sorted(cli_root.glob("*/opencode-cli.exe"), reverse=True)
            if candidates:
                return candidates[0]
    local = os.environ.get("LOCALAPPDATA", "")
    if local:
        candidate = Path(local) / "Programs" / "ai.opencode.desktop" / "opencode-cli.exe"
        if candidate.exists():
            return candidate
    return None


def resolve_api_key(config: dict) -> tuple[str, str]:
    """Return (key, source) without ever printing or persisting the key.

    Precedence: explicit environment variable, then the official
    ``opencode auth export`` command.  The latter is read into memory only.
    """
    env_name = config.get("provider", {}).get("auth_env_var", "OPENCODE_API_KEY")
    key = os.environ.get(env_name)
    if key:
        return key, f"environment:{env_name}"

    cli = find_opencode_cli(config)
    if cli is None:
        raise RuntimeError(
            f"No {env_name} environment variable and no opencode CLI found. "
            f"Set {env_name} or install/find the OpenCode CLI."
        )
    try:
        completed = subprocess.run(
            [str(cli), "auth", "export"],
            capture_output=True,
            text=True,
            check=False,
            timeout=30,
        )
    except Exception as exc:
        raise RuntimeError(f"Could not run opencode auth export: {exc}") from exc
    if completed.returncode != 0:
        raise RuntimeError(
            "opencode auth export failed. Run 'opencode auth list' and sign in; "
            f"stderr was: {completed.stderr.strip()[:300]}"
        )
    try:
        entries = json.loads(completed.stdout)
    except json.JSONDecodeError as exc:
        raise RuntimeError("opencode auth export did not return JSON.") from exc
    for entry in entries:
        if entry.get("integrationID") != "opencode":
            continue
        if not entry.get("active"):
            continue
        value = entry.get("value") or {}
        access = value.get("access")
        if access:
            return access, "opencode-auth-export"
    raise RuntimeError(
        "No active OpenCode credential found in 'opencode auth export'. "
        f"Set {env_name} explicitly."
    )


def fetch_usage(config: dict, key: str, timeout: int = 30) -> dict:
    import requests

    url = config["provider"]["usage_endpoint"]
    response = requests.get(
        url,
        headers={
            "Authorization": f"Bearer {key}",
            "User-Agent": config["provider"].get("user_agent", "prompt-caching-research/1.0"),
        },
        timeout=timeout,
    )
    response.raise_for_status()
    return response.json()


def peak_multiplier(when: datetime, pricing: dict) -> float:
    when = when.astimezone(timezone.utc)
    multiplier = 1.0
    if when.strftime("%a").lower()[:3] in [d.lower() for d in pricing.get("peak_days_utc", [])]:
        minutes = when.hour * 60 + when.minute
        for start, end in pricing.get("peak_windows_utc", []):
            sh, sm = [int(x) for x in start.split(":")]
            eh, em = [int(x) for x in end.split(":")]
            if sh * 60 + sm <= minutes < eh * 60 + em:
                multiplier *= float(pricing.get("peak_multiplier", 1.0))
    return multiplier


def estimate_cost(
    total_input_tokens: int,
    cached_input_tokens: int,
    cache_write_tokens: int,
    output_tokens: int,
    pricing: dict,
    when: datetime,
    cache_write_rate: float | None = None,
) -> dict:
    """Estimate cost for OpenAI/DeepSeek subset semantics.

    total_input_tokens includes cached and cache-write tokens.  The three
    input categories are mutually exclusive for pricing purposes.
    """
    total_input_tokens = int(total_input_tokens)
    cached = int(cached_input_tokens or 0)
    write = int(cache_write_tokens or 0)
    ordinary = max(0, total_input_tokens - cached - write)
    multiplier = peak_multiplier(when, pricing)
    input_rate = float(pricing["input_per_million"])
    cached_rate = float(pricing["cached_input_per_million"])
    write_rate = float(
        pricing.get("cache_write_per_million", 0.0)
        if cache_write_rate is None
        else cache_write_rate
    )
    output_rate = float(pricing["output_per_million"])

    input_cost = ordinary * input_rate * multiplier / 1_000_000
    cached_cost = cached * cached_rate * multiplier / 1_000_000
    write_cost = write * write_rate * multiplier / 1_000_000
    output_cost = int(output_tokens or 0) * output_rate * multiplier / 1_000_000
    return {
        "peak_multiplier": multiplier,
        "ordinary_input_tokens": ordinary,
        "cached_input_tokens": cached,
        "cache_write_tokens": write,
        "estimated_input_cost": input_cost + cached_cost + write_cost,
        "estimated_cached_cost": cached_cost,
        "estimated_cache_write_cost": write_cost,
        "estimated_output_cost": output_cost,
        "estimated_total_cost": input_cost + cached_cost + write_cost + output_cost,
    }


def worst_case_cost(
    input_tokens: int, max_output_tokens: int, pricing: dict, when: datetime
) -> float:
    multiplier = peak_multiplier(when, pricing)
    return (
        int(input_tokens) * float(pricing["input_per_million"]) * multiplier
        + int(max_output_tokens) * float(pricing["output_per_million"]) * multiplier
    ) / 1_000_000


@dataclass
class BudgetGuard:
    config: dict
    usage: dict | None = None
    spent_estimated_usd: float = 0.0
    spent_allowance_usd: float = 0.0
    events: list[dict] = field(default_factory=list)

    @property
    def max_estimated(self) -> float:
        return float(self.config["budget"]["max_estimated_usd"])

    @property
    def monthly_allowance(self) -> float:
        return float(self.config["pricing"]["monthly_allowance_usd"])

    @property
    def allowance_cap(self) -> float:
        return self.monthly_allowance * float(
            self.config["budget"]["max_fraction_of_monthly_allowance"]
        )

    def _usage_blockers(self) -> list[str]:
        blockers: list[str] = []
        if not self.usage:
            return blockers
        meters = self.usage.get("usage", {})
        for name, threshold_key in [
            ("rolling", "max_rolling_percent"),
            ("weekly", "max_weekly_percent"),
            ("monthly", "max_monthly_percent"),
        ]:
            meter = meters.get(name) or {}
            if meter.get("status") == "rate-limited":
                blockers.append(f"{name} meter is rate-limited")
            percent = meter.get("percent")
            if percent is not None and float(percent) > float(
                self.config["budget"][threshold_key]
            ):
                blockers.append(
                    f"{name} usage {percent}% exceeds guard "
                    f"{self.config['budget'][threshold_key]}%"
                )
        return blockers

    def check(self, worst_case_usd: float, allowance_usd: float | None = None) -> None:
        allowance = worst_case_usd if allowance_usd is None else allowance_usd
        blockers = self._usage_blockers()
        if self.spent_estimated_usd + worst_case_usd > self.max_estimated + 1e-12:
            blockers.append(
                f"estimated spend {self.spent_estimated_usd:.6f} + worst case "
                f"{worst_case_usd:.6f} exceeds ${self.max_estimated:.2f}"
            )
        if self.spent_allowance_usd + allowance > self.allowance_cap + 1e-12:
            blockers.append(
                f"allowance {self.spent_allowance_usd:.6f} + worst case "
                f"{allowance:.6f} exceeds 5% cap ${self.allowance_cap:.2f}"
            )
        if blockers:
            self.events.append(
                {
                    "at": iso_utc(utc_now()),
                    "event": "blocked",
                    "worst_case_usd": worst_case_usd,
                    "spent_estimated_usd": self.spent_estimated_usd,
                    "spent_allowance_usd": self.spent_allowance_usd,
                    "reasons": blockers,
                }
            )
            raise BudgetExceeded("; ".join(blockers))

    def record(self, actual_cost: float | None, actual_allowance: float | None) -> None:
        if actual_cost is not None:
            self.spent_estimated_usd += float(actual_cost)
        if actual_allowance is not None:
            self.spent_allowance_usd += float(actual_allowance)


class BudgetExceeded(RuntimeError):
    pass


def parse_usage(usage: dict | None, accounting_mode: str = "openai_subset") -> dict:
    """Normalise provider usage without turning missing fields into zero."""
    if not usage:
        return {
            "total_input_tokens": None,
            "uncached_input_tokens": None,
            "cached_input_tokens": None,
            "cache_write_tokens": None,
            "output_tokens": None,
            "reasoning_tokens": None,
            "cache_hit_percent": None,
            "usage_available": False,
        }

    details = usage.get("prompt_tokens_details") or usage.get("input_tokens_details") or {}
    completion_details = (
        usage.get("completion_tokens_details")
        or usage.get("output_tokens_details")
        or {}
    )
    cached = details.get("cached_tokens")
    cache_write = details.get("cache_write_tokens")

    if accounting_mode == "anthropic_additive":
        ordinary = usage.get("input_tokens")
        if ordinary is None:
            ordinary = usage.get("prompt_tokens")
        total = None
        if ordinary is not None and cached is not None and cache_write is not None:
            total = ordinary + cached + cache_write
        elif ordinary is not None:
            total = ordinary + (cached or 0) + (cache_write or 0)
    else:
        total = usage.get("prompt_tokens")
        if total is None:
            total = usage.get("input_tokens")
        ordinary = None
        if total is not None:
            ordinary = total - (cached or 0) - (cache_write or 0)

    output = usage.get("completion_tokens")
    if output is None:
        output = usage.get("output_tokens")
    reasoning = completion_details.get("reasoning_tokens")

    hit_percent = None
    if total not in (None, 0) and cached is not None:
        hit_percent = cached / total * 100.0

    return {
        "total_input_tokens": total,
        "uncached_input_tokens": ordinary,
        "cached_input_tokens": cached,
        "cache_write_tokens": cache_write,
        "output_tokens": output,
        "reasoning_tokens": reasoning,
        "cache_hit_percent": hit_percent,
        "usage_available": True,
    }


def provider_opencode_usage(usage: dict | None) -> dict:
    if not usage:
        return {}
    block = usage.get("opencode") or {}
    tokens = block.get("tokens") or {}
    return {
        "provider_list_cost": block.get("list_cost"),
        "provider_allowance": block.get("allowance"),
        "billing_source": block.get("billing_source"),
        "provider_input_tokens": tokens.get("input"),
        "provider_cache_read_tokens": tokens.get("cache_read"),
        "provider_cache_write_5m_tokens": tokens.get("cache_write_5m"),
        "provider_cache_write_1h_tokens": tokens.get("cache_write_1h"),
        "provider_output_tokens": tokens.get("output"),
        "provider_reasoning_tokens": tokens.get("reasoning"),
        "provider_cost": usage.get("cost"),
        "provider_estimated": block.get("estimated"),
    }


def normalize_answer(text: str | None) -> str:
    if text is None:
        return ""
    value = str(text).strip().lower()
    value = value.replace("\u2013", "-").replace("\u2014", "-").replace("\u2212", "-")
    value = value.replace("\u00a0", " ")
    value = re.sub(r"[\"'`\u2018\u2019\u201c\u201d]", "", value)
    value = re.sub(r"\s+", " ", value)
    value = value.strip(" .,:;!?()[]{}")
    return value


def _compact(value: str) -> str:
    value = normalize_answer(value)
    value = value.replace(",", "")
    value = value.replace("$", "")
    value = re.sub(r"\b(usd|dollars?|per cent|percent)\b", "", value)
    value = re.sub(r"\b(the|a|an|approximately|about|around|roughly)\b", " ", value)
    value = re.sub(r"\s+", " ", value).strip()
    return value


def evaluate_answer(
    actual: str | None, expected: str, accepted: Iterable[str]
) -> dict:
    """Evaluate a short answer.

    Exact matches are accepted.  Substring matches are reported separately as
    'contains' and flagged for manual review; they are not silently counted as
    correct.  This keeps ambiguous cases visible.
    """
    candidates = [expected, *list(accepted)]
    actual_norm = normalize_answer(actual)
    actual_compact = _compact(actual_norm)
    for candidate in candidates:
        cand_norm = normalize_answer(candidate)
        cand_compact = _compact(cand_norm)
        if actual_norm == cand_norm or actual_compact == cand_compact:
            return {
                "correct": True,
                "match_type": "exact",
                "normalized_actual": actual_norm,
                "manual_review_required": False,
            }
    for candidate in candidates:
        cand_compact = _compact(candidate)
        if not cand_compact:
            continue
        pattern = r"(?<![a-z0-9])" + re.escape(cand_compact) + r"(?![a-z0-9])"
        if re.search(pattern, actual_compact):
            return {
                "correct": False,
                "match_type": "contains",
                "normalized_actual": actual_norm,
                "manual_review_required": True,
            }
    return {
        "correct": False,
        "match_type": "no_match",
        "normalized_actual": actual_norm,
        "manual_review_required": True,
    }


def load_questions(path: Path) -> list[dict]:
    with path.open("r", encoding="utf-8") as fh:
        return json.load(fh)


RESULT_FIELDS = [
    "phase",
    "run_id",
    "trial_id",
    "attempt",
    "condition",
    "logical_order",
    "question_id",
    "question",
    "expected_answer",
    "source_section",
    "model_requested",
    "model_returned",
    "provider",
    "request_start_utc",
    "dynamic_timestamp",
    "prompt_hash",
    "reference_document_hash",
    "isolation_id",
    "session_id",
    "warmup",
    "warmup_index",
    "cache_state",
    "success",
    "error_type",
    "error_message",
    "total_input_tokens",
    "uncached_input_tokens",
    "cached_input_tokens",
    "cache_write_tokens",
    "cache_write_lifetime",
    "output_tokens",
    "reasoning_tokens",
    "cache_hit_percent",
    "ttft_ms",
    "total_latency_ms",
    "estimated_input_cost",
    "estimated_output_cost",
    "estimated_total_cost",
    "peak_multiplier",
    "provider_list_cost",
    "provider_allowance",
    "billing_source",
    "actual_answer",
    "correctness",
    "match_type",
    "manual_review_required",
    "response_id",
    "finish_reason",
    "raw_file",
    "retry_of",
    "modification_fraction",
    "modification_token_index",
    "modification_original",
    "modification_modified",
    "modification_verified_one_token",
    "theoretical_matching_prefix_tokens",
    "cache_established",
]


def write_csv(path: Path, rows: list[dict], fields: list[str] | None = None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fields = fields or RESULT_FIELDS
    with path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow({k: row.get(k) for k in fields})


def read_csv(path: Path) -> list[dict]:
    if not path.exists():
        return []
    with path.open("r", encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


def append_csv(path: Path, row: dict, fields: list[str] | None = None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fields = fields or RESULT_FIELDS
    exists = path.exists() and path.stat().st_size > 0
    with path.open("a", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=fields, extrasaction="ignore")
        if not exists:
            writer.writeheader()
        writer.writerow({k: row.get(k) for k in fields})


def as_number(value: Any) -> float | None:
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def log(message: str) -> None:
    print(message, file=sys.stderr, flush=True)
