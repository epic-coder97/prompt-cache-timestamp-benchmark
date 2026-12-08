# Prompt caching: does moving the timestamp actually help?

A small, reproducible experiment. One long, fixed policy document sits at the
start of every request. A timestamp changes on every request. In condition A the
timestamp comes *before* the document. In condition B it comes *after*.
Everything else — model, question, document, temperature, max tokens — is
identical.

The measures are cache-hit rate, cost, time to first visible token, and answer
accuracy.

**Companion article:** [Why Does AI Have to Read the Same Conversation Again?](https://aiadvances.org/why-does-ai-have-to-read-the-same-conversation-again-ebfcc8f71054)
(AI Advances, December 2026). This repository is the code, data and raw logs
behind it.

This folder is self-contained and does not touch the rest of the blog
repository.

---

## What is here

```
config.json                  model, pricing, budget, paths
data/                        generated handbook, questions, tokenizer
src/generate_document.py     deterministic document generator
src/tokenization.py          token counting and JSON/JSONL helpers
src/build_prompts.py         prompt construction and the one-token edit
src/common.py                accounting, budget guard, CSV, scoring
src/run_experiment.py        pilot, warm-up, main and secondary runners
src/analyze.py               summaries from the results CSV
src/make_charts.py           figures 1-7
tests/test_experiment.py     44 offline tests
scripts/run.ps1              runs the experiment with the stored credential
results/                     CSV, summary, raw JSONL, usage snapshots
results/manual_review.md     hand review of the answers the scorer flagged
FINDINGS.md                  results, explanation and limitations
ARTICLE_NOTES.md             material for the write-up
RESEARCH.md                  vendor documentation and sources
figures/                     generated PNG and SVG
```

## Requirements

- Windows with PowerShell (the commands below are PowerShell).
- Python 3.14 and [uv](https://docs.astral.sh/uv/).
- An active OpenCode subscription with the Go inference service available.
- Roughly 150 requests of about 11k prompt tokens each. At list prices that is
  a few cents; the subscription is consumed from a monthly allowance instead.

## Setup

```powershell
cd D:\Blog\prompt-caching-experiment
uv venv .venv --python 3.14
uv pip install --python .venv\Scripts\python.exe -r requirements.txt

# The DeepSeek tokenizer is used for local token estimates and for finding
# a one-token edit. It is 6.4 MB and is not committed.
Invoke-WebRequest `
  -Uri "https://huggingface.co/deepseek-ai/DeepSeek-V4-Flash/resolve/main/tokenizer.json" `
  -OutFile "data\deepseek_tokenizer.json" -UseBasicParsing
(Get-FileHash data\deepseek_tokenizer.json -Algorithm SHA256).Hash
# 8F9F37CA37FDC4F5FD36D5CF4D3B0E8392EDB4E894FD10CC0D70B4957C8633CF
```

If the tokenizer is missing, the code falls back to `tiktoken`/`cl100k_base` and
labels every estimate as approximate. Provider-reported usage is always
authoritative.

## Credentials

The runner needs a bearer token for the Go endpoint. It reads one in this order:

1. `OPENCODE_API_KEY`, if set.
2. `opencode auth export`, parsed for the active `opencode` credential. The key
   is held in memory only and never printed or written to disk.

`scripts/run.ps1` does step 2 for you and passes the arguments through:

```powershell
.\scripts\run.ps1 <phase> [options]
```

If you would rather set the variable yourself:

```powershell
$cli = "$env:APPDATA\ai.opencode.desktop\cli\2.4.5-x64\opencode-cli.exe"
$entry = (& $cli auth export | ConvertFrom-Json) |
  Where-Object { $_.integrationID -eq 'opencode' -and $_.active } | Select-Object -First 1
$env:OPENCODE_API_KEY = $entry.value.access
```

## Generate the data

```powershell
.venv\Scripts\python.exe src\generate_document.py
```

Output: `data/reference_document.txt` (~9,400 words, ~10,800 tokens), plus
`data/document_metadata.json` with the SHA-256, word count, section offsets and
filler-paragraph spans. The generator is seeded (`20261207`) and deterministic:
running it twice produces the same bytes, and a test checks that the committed
document matches the generator.

## Run

```powershell
# 1. Confirm endpoint, model and usage meters without spending anything.
.\scripts\run.ps1 usage

# 2. Everything in one process, with the pilot gate in front:
#    pilot -> warm-up -> 20 pairs -> secondary.
.\scripts\run.ps1 all --run-id pce-20261207T1000Z

# Or run the phases separately so the pilot can be checked first.
# Warm-up writes to the main raw log, so the next phase uses --resume.
.\scripts\run.ps1 pilot --run-id pce-20261207T1000Z
.\scripts\run.ps1 warmup --run-id pce-20261207T1000Z
.\scripts\run.ps1 main --run-id pce-20261207T1000Z --resume
.\scripts\run.ps1 secondary --run-id pce-20261207T1000Z

# Resume an interrupted run with the same run id.
.\scripts\run.ps1 main --run-id pce-20261207T101500Z --resume

# Rebuild the CSV from the raw JSONL logs.
.\scripts\run.ps1 rebuild
```

Use `--dry-run` to check configuration, credentials and the usage endpoint
without sending a paid request. `all` stops before the main phase if the
positive control records no cache hit.

The recorded run used the phased route because I wanted to see the pilot before
spending on the rest. It used run id `pce-20261207T1000Z`: 115 paid requests,
1,253,946 input tokens, 598,656 cached, $0.103709 at list prices. The results
are in `FINDINGS.md`; the per-request data is in `results/`.

### Prompt structure

Both conditions send exactly two messages.

```
system: You answer factual questions about a company policy document.
        Use only the supplied document. Reply with the requested value only,
        with no explanation and no extra sentences. Experiment run: <run_id>.

user A: Current timestamp: <UTC timestamp>

        REFERENCE DOCUMENT:
        <10.8k-token handbook>

        QUESTION:
        <one question>

user B: REFERENCE DOCUMENT:
        <10.8k-token handbook>

        Current timestamp: <UTC timestamp>

        QUESTION:
        <one question>
```

The system message is byte-identical across conditions, so the application
instructions keep their authority. Each pair of A and B requests uses the same
timestamp and the same question; the order of the pair is randomised with a
fixed seed.

Request parameters: `stream: true`, `stream_options.include_usage: true`,
`temperature: 0`, `max_tokens: 32`, `thinking: {"type": "disabled"}`, and a
stable `x-opencode-session` header per condition. The full body of every request
is stored under `raw_response`/`request_payload` in the raw logs.

### Budget guard

`config.json` sets the limits. Before every paid request the runner:

- estimates prompt tokens locally and adds 15% plus 200 tokens of headroom;
- computes the worst-case cost at the *uncached* input rate plus
  `max_tokens` of output, including the peak multiplier if one applies;
- refuses the request if cumulative estimated list spend would pass
  `budget.max_estimated_usd` (default $2.00), or if cumulative allowance
  consumption would pass `budget.max_fraction_of_monthly_allowance` of the
  monthly allowance (default 5% of $100);
- refuses the request if any usage meter is above its guard threshold
  (`max_rolling_percent`, `max_weekly_percent`, `max_monthly_percent`) or
  reports `rate-limited`.

Blocked attempts are written to `results/budget_events_<run-id>.json`. There are
no automatic retries: `max_retries` is 0, so every request in the logs
corresponds to one real call.

## Analyse

```powershell
.venv\Scripts\python.exe src\analyze.py
.venv\Scripts\python.exe src\make_charts.py
```

`analyze.py` writes `results/summary.json` and `results/summary.md`.
`make_charts.py` writes figures 1–7 to `figures/` as PNG at 210 dpi (at least
1,890 px wide) and as SVG. Figure 6 is only produced when the secondary
experiment has run.

## Tests

```powershell
.venv\Scripts\python.exe -m pytest tests -q
```

The suite is offline. It covers document determinism, question validation,
prompt construction, answer scoring, token accounting (including the
cached/written/fresh split), cost and peak pricing, the budget guard, CSV
round-trips with missing values, aggregation, the one-token edit, streaming
capture against a fake client, and chart rendering from synthetic data.

## How the numbers are defined

- **Cache hit rate**: `sum(cached_tokens) / sum(prompt_tokens)`, where
  `prompt_tokens` already includes cached tokens. Summing raw counts avoids the
  double-counting that comes from averaging per-request percentages.
- **Fresh input**: `prompt_tokens - cached_tokens - cache_write_tokens`. For this
  provider writes are reported as null or zero and are never charged.
- **Cost**: provider-reported `opencode.list_cost` when present, otherwise
  computed from token counts and the published rates. This is a list-price
  equivalent; the subscription itself is billed from an allowance, and the
  response field `cost` is `0`.
- **TTFT**: monotonic clock from just before the request is sent to the first
  chunk carrying non-empty visible `delta.content`. Reasoning deltas are
  ignored. If no visible text arrives, TTFT is `null`, not zero.
- **Accuracy**: exact match after normalisation against the expected answer or
  one of its accepted forms. A response that merely contains the answer is
  flagged `review`, not counted correct; no-match and ambiguous cases are
  listed for manual review.

## Limitations

- One machine, one network path, one run. TTFT is noisy and includes local
  streaming overhead.
- The sample is 20 pairs for the main comparison. That is enough to see a large
  effect, not enough for a precise latency estimate.
- Cache behaviour is best-effort and machine-local on the provider side. A
  routing change between requests can produce a miss that has nothing to do
  with the prompt.
- The handbook is synthetic. Its content does not affect the caching result, but
  it does affect how easy the questions are.
- The model is reached through the OpenCode Go gateway, so the cache
  implementation is inferred from observed usage fields, not inspected.
- Go is documented as a service for coding agents. This is not a coding
  workload; volume is kept tiny and labelled honestly.

## Terms

Read `RESEARCH.md` for the sources and the wording of the relevant terms. If the
Service's intended use is a problem for you, the same experiment runs unchanged
against a normal DeepSeek, OpenAI or Anthropic API key — set the base URL, model
and prices in `config.json`, and set `provider.accounting_mode` to
`anthropic_additive` if the provider reports additive cache fields.

## License

The code, documentation, generated data and figures in this repository are
released under the [MIT License](LICENSE).

`data/deepseek_tokenizer.json` is redistributed from
[deepseek-ai/DeepSeek-V4-Flash](https://huggingface.co/deepseek-ai/DeepSeek-V4-Flash),
which is MIT-licensed. Copyright DeepSeek-AI; the upstream license applies to
that file.

The published article is separate work and is not covered by this license.
