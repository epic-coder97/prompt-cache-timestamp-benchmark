"""Token counting helpers.

The experiment uses the DeepSeek tokenizer published for the DeepSeek V4 Flash
family.  It is only used for local estimates; the provider-reported usage is
authoritative.  If the tokenizer file is unavailable we fall back to tiktoken
and mark the estimate as approximate.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable


@dataclass
class TokenEstimate:
    count: int
    tokenizer: str
    exact: bool
    note: str | None = None


class TokenCounter:
    def __init__(self, tokenizer_path: Path | None = None) -> None:
        self.tokenizer_path = tokenizer_path
        self._tokenizer = None
        self._tiktoken = None
        self.name = "unavailable"
        self.exact = False
        self.note: str | None = None
        self._load()

    def _load(self) -> None:
        if self.tokenizer_path and self.tokenizer_path.exists():
            try:
                from tokenizers import Tokenizer  # type: ignore

                self._tokenizer = Tokenizer.from_file(str(self.tokenizer_path))
                self.name = f"deepseek-tokenizer:{self.tokenizer_path.name}"
                self.exact = True
                return
            except Exception as exc:  # pragma: no cover - depends on environment
                self.note = f"Could not load DeepSeek tokenizer: {exc}"
        try:
            import tiktoken  # type: ignore

            self._tiktoken = tiktoken.get_encoding("cl100k_base")
            self.name = "tiktoken:cl100k_base (approximation, not DeepSeek)"
            self.exact = False
            if self.note is None:
                self.note = (
                    "DeepSeek tokenizer file not found; using OpenAI cl100k_base "
                    "as a rough local estimate. Provider usage is authoritative."
                )
        except Exception as exc:  # pragma: no cover - depends on environment
            self.name = "character-heuristic"
            self.exact = False
            self.note = f"No tokenizer available ({exc}); using chars/4 heuristic."

    def encode(self, text: str) -> list[int]:
        if self._tokenizer is not None:
            return self._tokenizer.encode(text, add_special_tokens=False).ids
        if self._tiktoken is not None:
            return self._tiktoken.encode(text, disallowed_special=())
        return []

    def offsets(self, text: str) -> list[tuple[int, int]]:
        if self._tokenizer is not None:
            return list(self._tokenizer.encode(text, add_special_tokens=False).offsets)
        return []

    def tokens(self, text: str) -> list[str]:
        if self._tokenizer is not None:
            return list(self._tokenizer.encode(text, add_special_tokens=False).tokens)
        return [str(t) for t in self.encode(text)]

    def estimate(self, text: str) -> TokenEstimate:
        if self._tokenizer is not None or self._tiktoken is not None:
            return TokenEstimate(len(self.encode(text)), self.name, self.exact, self.note)
        # Conservative heuristic: about four characters per token.
        return TokenEstimate(max(1, len(text) // 4), self.name, False, self.note)


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def write_json(path: Path, payload: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def append_jsonl(path: Path, payload: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8", newline="\n") as fh:
        fh.write(json.dumps(payload, ensure_ascii=False) + "\n")


def read_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    rows: list[dict] = []
    with path.open("r", encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    return rows


def token_spans_for_text(text: str, counter: TokenCounter) -> list[tuple[int, int]]:
    return counter.offsets(text)


def iter_words(text: str) -> Iterable[tuple[str, int, int]]:
    import re

    for match in re.finditer(r"[A-Za-z][A-Za-z'-]{2,}", text):
        yield match.group(0), match.start(), match.end()
