"""Prompt construction and the secondary one-token modification helper.

Logical order is deliberately simple so the only thing that moves between the
two primary conditions is the timestamp:

Experiment A (dynamic first)
    system: stable application instructions
    user:   Current timestamp ... / REFERENCE DOCUMENT / QUESTION

Experiment B (dynamic last)
    system: stable application instructions
    user:   REFERENCE DOCUMENT / Current timestamp ... / QUESTION

The system message is identical in both conditions.  This preserves the
authority of the application instructions while still moving the timestamp to
the front or the back of the user content.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from typing import Any

from tokenization import TokenCounter

SYSTEM_TEMPLATE = (
    "You answer factual questions about a company policy document. "
    "Use only the supplied document. Reply with the requested value only, "
    "with no explanation and no extra sentences. "
    "Experiment run: {run_id}."
)

SECONDARY_SYSTEM_TEMPLATE = (
    "You answer factual questions about a company policy document. "
    "Use only the supplied document. Reply with the requested value only, "
    "with no explanation and no extra sentences. "
    "Experiment run: {run_id}. Isolation: {isolation_id}."
)


def system_prompt(run_id: str, isolation_id: str | None = None) -> str:
    if isolation_id:
        return SECONDARY_SYSTEM_TEMPLATE.format(run_id=run_id, isolation_id=isolation_id)
    return SYSTEM_TEMPLATE.format(run_id=run_id)


def primary_user_content(
    document: str, question: str, timestamp: str, condition: str
) -> str:
    if condition == "A_dynamic_first":
        return (
            f"Current timestamp: {timestamp}\n\n"
            f"REFERENCE DOCUMENT:\n{document}\n\n"
            f"QUESTION:\n{question}"
        )
    if condition == "B_dynamic_last":
        return (
            f"REFERENCE DOCUMENT:\n{document}\n\n"
            f"Current timestamp: {timestamp}\n\n"
            f"QUESTION:\n{question}"
        )
    raise ValueError(f"Unknown condition: {condition}")


def build_messages(
    document: str,
    question: str,
    timestamp: str,
    condition: str,
    run_id: str,
    isolation_id: str | None = None,
) -> list[dict[str, str]]:
    return [
        {
            "role": "system",
            "content": system_prompt(run_id, isolation_id=isolation_id),
        },
        {
            "role": "user",
            "content": primary_user_content(document, question, timestamp, condition),
        },
    ]


def canonical_prompt(messages: list[dict[str, str]]) -> str:
    return json.dumps(messages, ensure_ascii=False, separators=(",", ":"), sort_keys=True)


def prompt_hash(messages: list[dict[str, str]]) -> str:
    return hashlib.sha256(canonical_prompt(messages).encode("utf-8")).hexdigest()


@dataclass
class Modification:
    target_fraction: float
    target_token_index: int
    chosen_token_index: int
    original_word: str
    modified_word: str
    char_start: int
    char_end: int
    original_document: str
    modified_document: str
    verified_one_token: bool
    changed_token_positions: list[int]
    token_length_delta: int
    notes: str

    def as_dict(self) -> dict[str, Any]:
        return {
            "target_fraction": self.target_fraction,
            "target_token_index": self.target_token_index,
            "chosen_token_index": self.chosen_token_index,
            "original_word": self.original_word,
            "modified_word": self.modified_word,
            "char_start": self.char_start,
            "char_end": self.char_end,
            "verified_one_token": self.verified_one_token,
            "changed_token_positions": self.changed_token_positions,
            "token_length_delta": self.token_length_delta,
            "notes": self.notes,
            "modified_document_sha256": hashlib.sha256(
                self.modified_document.encode("utf-8")
            ).hexdigest(),
            "original_document_sha256": hashlib.sha256(
                self.original_document.encode("utf-8")
            ).hexdigest(),
        }


# Replacements chosen to keep the sentence grammatical and the meaning close.
# They are only applied inside generated filler paragraphs, never in a clause
# that carries a fact used by the question set.
WORD_REPLACEMENTS = {
    "must": ["shall"],
    "shall": ["must"],
    "may": ["can"],
    "can": ["may"],
    "every": ["each"],
    "each": ["every"],
    "within": ["inside"],
    "using": ["via"],
    "will": ["must"],
    "should": ["must"],
    "the": ["a"],
    "a": ["the"],
}


def _changed_positions(a: list[int], b: list[int]) -> tuple[list[int], int]:
    n = min(len(a), len(b))
    changed = [i for i in range(n) if a[i] != b[i]]
    if len(a) != len(b):
        changed.extend(range(n, max(len(a), len(b))))
    return changed, len(b) - len(a)


def find_modification(
    document: str,
    metadata: dict,
    counter: TokenCounter,
    target_fraction: float,
) -> Modification:
    """Find a safe single-token edit near the requested fraction of the doc.

    A candidate is accepted only when the full token sequence has the same
    length and differs in exactly one position.  If no candidate meets that
    bar, the closest safe textual edit is returned with verified_one_token
    set to False and the measured token impact.
    """
    token_ids = counter.encode(document)
    offsets = counter.offsets(document)
    if not token_ids or not offsets:
        raise RuntimeError("No tokenizer offsets available; cannot build modification.")

    target_index = max(0, min(len(token_ids) - 1, int(len(token_ids) * target_fraction)))

    # Map each filler span to token indices using character offsets.
    candidates: list[tuple[int, int, int, str]] = []  # distance, token_index, char_start, word
    for span in metadata.get("filler_spans", []):
        s, e = span["start"], span["end"]
        for idx, (ts, te) in enumerate(offsets):
            if ts >= s and te <= e:
                word_match = re.fullmatch(r"[A-Za-z][A-Za-z'-]{2,}", document[ts:te])
                if word_match:
                    word = document[ts:te]
                    if word.lower() in WORD_REPLACEMENTS:
                        candidates.append((abs(idx - target_index), idx, ts, word))
    candidates.sort(key=lambda item: (item[0], item[1]))

    fallback: Modification | None = None
    for _, idx, start, word in candidates[:120]:
        end = start + len(word)
        for replacement in WORD_REPLACEMENTS.get(word.lower(), []):
            if word[0].isupper():
                replacement = replacement.capitalize()
            modified = document[:start] + replacement + document[end:]
            new_ids = counter.encode(modified)
            changed, delta = _changed_positions(token_ids, new_ids)
            if len(new_ids) == len(token_ids) and len(changed) == 1:
                # The changed position should be at (or immediately next to)
                # the word we replaced.  This rejects accidental edits that
                # alter tokenization elsewhere.
                if abs(changed[0] - idx) <= 1:
                    return Modification(
                        target_fraction=target_fraction,
                        target_token_index=target_index,
                        chosen_token_index=idx,
                        original_word=word,
                        modified_word=replacement,
                        char_start=start,
                        char_end=end,
                        original_document=document,
                        modified_document=modified,
                        verified_one_token=True,
                        changed_token_positions=changed,
                        token_length_delta=delta,
                        notes=(
                            "Verified with the DeepSeek tokenizer: the full token "
                            "sequence has the same length and differs at exactly one position."
                        ),
                    )
            if fallback is None:
                fallback = Modification(
                    target_fraction=target_fraction,
                    target_token_index=target_index,
                    chosen_token_index=idx,
                    original_word=word,
                    modified_word=replacement,
                    char_start=start,
                    char_end=end,
                    original_document=document,
                    modified_document=modified,
                    verified_one_token=False,
                    changed_token_positions=changed,
                    token_length_delta=delta,
                    notes=(
                        "No exact one-token replacement was verified. This is the "
                        "closest safe textual edit; token impact is measured, not assumed."
                    ),
                )

    if fallback is not None:
        return fallback
    raise RuntimeError("No safe modification candidate found in filler spans.")
