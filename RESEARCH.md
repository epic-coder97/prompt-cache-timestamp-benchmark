# Research notes

Collected on 2026-12-07 (UTC) before the experiment was run. Numbers here are
quoted from vendor documentation and are not measurements. Measurements live in
`FINDINGS.md`.

## The question

Prompt caching only works on a prefix. If a prompt contains a changing value
near the start — a timestamp, a request ID, a user name — every request looks
different from the first changed token onward. The folk advice is "put the
dynamic part at the end". This experiment tests that advice on a real API with a
long document, and measures how much cache is actually reused, what it costs,
and what happens to latency and answer quality.

## DeepSeek context caching

Source: <https://api-docs.deepseek.com/guides/kv_cache> (accessed 2026-12-07).

- Disk-based context caching, enabled by default. No code change and no cache
  control parameter.
- A hit requires the request to **fully match a cache prefix unit**. Matching is
  prefix-only; there is no way to mark a breakpoint explicitly.
- Cache prefix units are persisted in three ways:
  1. **At request boundaries** — the end of the user input and the end of the
     model output each produce a unit.
  2. **By common-prefix detection** — when several requests share a prefix, the
     system persists that shared prefix as its own unit.
  3. **At fixed token intervals** — for long inputs and outputs, units are cut
     at intervals so that a long prompt is not entirely uncacheable when no
     request boundary lands where you want it.
- The documented failure mode is exactly the one under test: two requests
  `A + B` and `A + C` do not hit on `A`, because neither fully matches the
  other's unit. Only after the system notices the shared `A` does a third
  request `A + D` hit on it. The practical reading: a shared prefix is not
  necessarily cached on the first repeat; it may take a second or third request
  before the common prefix is persisted.
- Usage exposes `prompt_cache_hit_tokens` and `prompt_cache_miss_tokens`.
- The cache is best-effort, not guaranteed, and expires after "a few hours to a
  few days" of disuse. Cache construction takes seconds.
- Output is still generated normally; caching only affects input processing.

The interval size used for "fixed token intervals" is not published on that
page. This matters for the secondary experiment: a partial prefix should hit at
the last interval boundary before the first changed token, so reported cached
tokens may sit slightly below the exact matching-prefix length.

## OpenCode Go

Sources: <https://opencode.ai/docs/go> and the live model catalogue at
`https://opencode.ai/inference/go/v1/models` (accessed 2026-12-07).

- Go is a subscription inference service. Requests are OpenAI-compatible chat
  completions at `https://opencode.ai/inference/go/openai/v1`.
- The subscription is consumed as an allowance in dollars (the usage endpoint
  reports rolling, weekly and monthly meters) rather than per-request billing.
  Responses report `cost: 0` and an `opencode.allowance` value, which is the
  allowance consumed, not a charge to a card.
- The documentation describes Go as designed primarily for coding agents, and
  says traffic is monitored for abuse. This experiment is not a coding workload.
  It is kept deliberately tiny (well under one dollar of list-price input) and
  is labelled honestly with a `prompt-caching-research/1.0` user agent and a
  descriptive `x-opencode-session` header. If that framing is unacceptable to
  the service, the correct fix is to use a normal API key, not to disguise the
  traffic.
- Prices used in this repo, from the model catalogue for
  `deepseek-v4.1-flash`:

  | Item | Price per million tokens |
  | --- | --- |
  | Input (uncached) | $0.15 |
  | Cached input (read) | $0.003 |
  | Cache write | no separate charge published |
  | Output | $0.60 |

  A peak multiplier of 2× applies during listed UTC windows on weekdays. The
  run was scheduled outside those windows so that the reported cost is
  comparable across requests.

- The model is served through OpenCode's gateway. The observable behaviour
  (prefix hits, `cached_tokens`, `opencode.tokens.cache_read`) is consistent
  with DeepSeek's documented disk cache, but the backend cannot be inspected
  from the client, so the DeepSeek documentation is treated as the best
  available explanation rather than proof of the serving path.

## OpenAI prompt caching

Source: <https://platform.openai.com/docs/guides/prompt-caching> (accessed
2026-12-07).

- Enabled by default for supported models. The cache stores KV tensors for a
  prefix, not tokens.
- "Cache reuse requires the entire rendered prefix to match. If content or a
  relevant setting changes before a breakpoint, the prefix after that change
  cannot match the existing cache entry."
- Minimum cacheable prefix: 1,024 visible input tokens on current models;
  earlier models vary with request settings.
- On earlier models, implicit breakpoints sit at model-dependent intervals, and
  reported `cached_tokens` is rounded down to a multiple of 128 after removing
  hidden system tokens. That rounding is a reporting detail, not a discount.
- The caching guide states the optimisation directly: if shared material
  contains timestamps or other dynamic content, "place those at the end rather
  than the beginning".
- Cache entries live on individual machines. Routing matters, and more than
  about 15 requests per minute can push traffic to a machine without the entry.
- The guide defines the cache-hit metric as total cached tokens divided by total
  input tokens. This repo uses the same definition.
- Cache writes are billed separately on the newest models (1.25× for a 30-minute
  lifetime, 2.5× for 12 hours); reads are 0.1× (0.05× on some models). Older
  models have no write charge.

## Anthropic prompt caching

Source: <https://platform.claude.com/docs/en/build-with-claude/prompt-caching>
(accessed 2026-12-07).

- Opt-in via `cache_control`, either automatic (top-level field) or explicit
  block-level breakpoints. Up to four breakpoints.
- Default lifetime is 5 minutes, refreshed free on each read; a 1-hour lifetime
  costs more to write.
- Pricing multipliers: 1.25× base input for 5-minute writes, 2× for 1-hour
  writes, 0.1× for reads (with per-model exceptions).
- Matching is exact and hierarchical: `tools` → `system` → `messages`. A change
  at one level invalidates that level and everything after it.
- The cache lookup walks back at most 20 blocks from a breakpoint, and only
  finds entries that earlier requests actually wrote.
- The docs describe the timestamp case as a "common mistake": a large static
  context followed by a per-request block containing a timestamp, with the
  breakpoint on the changing block, produces a write on every request and no
  reads. Their fix is to move `cache_control` to the last block that stays
  identical.
- Minimum cacheable length is 1,024 tokens on several current models, 2,048 or
  4,096 on others.
- Usage fields are additive: `input_tokens` counts only tokens after the last
  breakpoint, so total input is `cache_read_input_tokens +
  cache_creation_input_tokens + input_tokens`.

### Why this matters for the experiment

Anthropic can fix the timestamp problem by moving a breakpoint; the prompt
itself does not need to change. DeepSeek and OpenAI decide breakpoints
automatically, so the only lever an application has is where the dynamic
content sits. That is the practical case this experiment models: an application
that cannot place breakpoints explicitly and has to reorder its prompt instead.

## Supporting background

- Hugging Face, "KV cache" explainer:
  <https://huggingface.co/docs/transformers/main/en/kv_cache>. The cache stores
  attention keys and values for processed tokens so they do not need to be
  recomputed; a changed prefix invalidates everything after it.
- vLLM automatic prefix caching:
  <https://docs.vllm.ai/en/latest/features/automatic_prefix_caching.html>.
  Prefix reuse is implemented at block granularity, which is why partial
  matches tend to land on block or interval boundaries rather than exactly at
  the first changed token.
- NVIDIA, "Mastering LLM Techniques: Inference Optimization":
  <https://developer.nvidia.com/blog/mastering-llm-techniques-inference-optimization/>.
  General treatment of KV caching and why prefill cost dominates long prompts.
- DeepSeek thinking mode:
  <https://api-docs.deepseek.com/guides/thinking_mode>. Reasoning deltas can
  arrive before any visible content, which is why this experiment measures time
  to first *visible* token separately from time to first stream event.

## What the documentation does not settle

- Whether the Go gateway reports cache reads identically to the DeepSeek API
  (it reports `prompt_tokens_details.cached_tokens` and
  `opencode.tokens.cache_read` instead of the native DeepSeek field names).
- The interval size used for DeepSeek's fixed-interval cache units.
- Whether latency improvements scale with cached tokens on this particular
  deployment, and by how much.

Those are the questions the measurements are for.

## Sources checked but not used as evidence

- OpenAI conversation state guide: relevant background for multi-turn caching,
  not used here because the experiment sends independent single-turn requests.
- OpenCode model documentation: confirms model selection mechanics, not caching
  behaviour.
