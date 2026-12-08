# What moving one line did to a 10,800-token prompt

The short version: with the timestamp at the front, the cache never hit. With
the timestamp at the back, it hit on every measured request, 98.7% of the input
came from cache, the list-price cost fell by about 29×, and the first visible
token arrived roughly a second sooner. The answers were the same in both
conditions, though the questions were easy enough that I would not read much
into that last part.

## What I ran

One fixed policy handbook of 9,402 words, about 10,806 tokens by the DeepSeek
tokenizer, SHA-256 `1a48c6e4…10b98f`. Twenty factual questions, each with a
short answer and a list of accepted forms. The same twenty questions were used
in both conditions, one per pair, with the same timestamp inside each pair.

- Model: `deepseek-v4.1-flash`, through the OpenCode Go gateway at
  `https://opencode.ai/inference/go/openai/v1`.
- Generation: `temperature: 0`, `max_tokens: 32`, `thinking: disabled`,
  streaming with usage included.
- Date: 2026-12-07, after 10:00 UTC, outside the weekday peak windows.
- Run id: `pce-20261207T1000Z`.
- Paid requests: 115 in total, including pilot, warm-ups and the secondary
  test. None failed and none were retried.
- List-price total for all 115 requests: **$0.103709**. The subscription
  consumed an allowance rather than charging that amount; the usage meter moved
  from 10% to 11% on the rolling window and stayed at 6% for the month.

The only difference between the two prompts is where the timestamp sits.

```
A: system instructions → timestamp → document → question
B: system instructions → document → timestamp → question
```

The system message is byte-identical in both conditions. Each pair uses one
real-clock UTC timestamp, truncated to whole seconds, so neither half sees a
different clock value.

## The main result

| | A: timestamp first | B: timestamp last |
| --- | ---: | ---: |
| Measured requests | 20 | 20 |
| Input tokens, summed | 217,849 | 217,849 |
| Cached input tokens | 0 | 215,040 |
| Cache hit rate | **0.0%** | **98.7%** |
| Output tokens | 91 | 89 |
| List-price cost | $0.032732 | $0.001120 |
| TTFT median | 2,296 ms | 1,318 ms |
| TTFT p90 | 3,103 ms | 1,609 ms |
| Exact-match accuracy | 18/20 | 18/20 |
| Accuracy after manual review | 20/20 | 20/20 |

The paired comparison is just as clean. Every one of the twenty B requests hit
10,752 tokens; every A request hit zero. The median paired difference was
+98.71 percentage points of cache hit and −893 ms to first visible token.

The cost ratio is 29.2×. B cost 96.6% less than A. The absolute numbers are
small because 20 requests of 10.8k tokens is a small amount of text at these
prices: three cents versus a tenth of a cent. At a thousand times the volume,
the same ratio is the difference between $32.73 and $1.12.

### Why B hits 98.7% and not 100%

Every B request reported exactly 10,752 cached tokens. That is 84 × 128. The
document ends around prompt token 10,846, so the last whole 128-token unit
before the changing timestamp and question is 10,752. The remaining ~138 tokens
are paid at the full input rate on every request.

That tail explains why the cost ratio is 29× rather than 50×. Cached reads cost
$0.003 per million tokens against $0.15 for fresh input, but the output tokens
and the uncached tail are still billed normally.

The unmodified secondary prompt, which was identical including the timestamp,
hit 10,880 tokens. Same document, same model, 128 more cached tokens. The
difference is the changing tail: a block that contains a token which changes
cannot match, so the boundary moves back one unit.

## The secondary test

I changed one token inside the document, three times: once near 5%, once near
50%, once near 95%. Each edit was verified with the DeepSeek tokenizer: same
total token count, exactly one differing position.

| Edit position | Edit index | Cached tokens, median (mean) | Aggregate hit rate | TTFT median |
| --- | ---: | ---: | ---: | ---: |
| none, identical prompt | — | 10,880 (10,880) | 99.7% | 1,339 ms |
| 5% | 562 | **0** (0) | 0.0% | 2,833 ms |
| 50% | 5,486 | **5,504** (5,504) | 50.4% | 1,532 ms |
| 95% | 10,179 | **10,240** (8,192) | 75.1% | 1,355 ms |

The numbers track the edit position, not the meaning of the edit. The 5% edit
removed the cache entirely: the prefix before it was too short to reach a unit
the provider would serve. The 50% edit left 5,504 tokens, the 95% edit left
10,240. Both are multiples of 128 and both sit at the last boundary before the
changed token.

At 95%, four of five trials reported 10,240 and one reported zero. The median
is in the table; the mean is 8,192, which is why the chart shows both the
individual trials and the median. The zero was a cache miss on the measured
request, after the warm-up had already produced a hit. Nothing about the prompt
changed between those requests. That is the same best-effort behaviour that
showed up in the pilot.

## Three things I did not expect

**The cache is not a switch.** In the pilot, four identical requests produced:
miss, hit, miss, hit. The first miss is expected: the first request writes the
cache. The third miss is not. Same bytes, same session header, same timestamp,
zero cached tokens. The main run then hit 20 out of 20. The documentation says
the cache is best-effort and lives on individual machines; this is what that
looks like from the client. A single request is not evidence of anything.

**The boundary is visible in the numbers.** I expected B to cache the document
and leave the timestamp and question uncached. I did not expect the count to be
the same 10,752 every time, or to see 10,880 for an identical prompt. Once the
numbers landed on multiples of 128, the behaviour made sense: the provider
matches whole units, and the mutable tail costs the last unit. The 128 figure
is an observation from reported counts, not a published block size for this
provider.

**Latency improves by about a second, not by 10×.** The prompt is roughly 10.8k
tokens and the cache removes almost all of the prefill, but the median time to
first token only fell from 2.30 s to 1.32 s. The rest is network, queueing, the
first-token step and the generated answer. Caching is a real saving, but it is
not the whole request.

## What this supports

The advice is right, and the effect is large in relative terms. If a prompt
contains a value that changes on every request, putting that value after the
stable material turns almost the whole input into a cache read. In this run it
cut the input bill by about 97%, cut the time to first token by about 42%, and
changed nothing about the answers.

It also shows the limits. The cache matched in 128-token units, missed
occasionally for reasons outside the prompt, and still charged for the tail.
The gain is real, but it is a best-effort optimisation, not a guarantee.

## What I would tell someone building this

- Put every byte that stays the same at the front. System instructions, the
  reference document, tool definitions, examples, all of it.
- Put timestamps, request IDs, user names and per-request instructions after
  that block. A single changed character near the front costs the whole prefix.
- Keep the system message stable. Adding a request ID or a per-request
  isolation string to the system prompt breaks the prefix before the document
  even starts. In the secondary test the isolation string was stable for the
  whole trial, which is why the document could still match.
- Measure `cached_tokens` and time to first visible token on your own traffic.
  The published prices and the gateway's behaviour are not the same thing.
- Do not use caching for correctness. Treat a hit as a discount, not an
  assumption. In the pilot, one of four identical requests missed after an
  earlier request had already hit.
- If the provider offers explicit cache breakpoints, use them. Reordering the
  prompt is the workaround for providers that decide the breakpoints for you.

## Limitations

- One provider, one gateway, one model, one machine, one run. The routing
  behaviour is part of the measurement, but it is not under my control.
- Twenty pairs is enough to see a 98-point difference in hit rate, not enough
  for a precise latency estimate. The TTFT numbers include local streaming
  overhead.
- The cache is best-effort and machine-local. A miss can come from routing,
  eviction, or a unit boundary; the logs cannot always tell them apart.
- The reported cached counts are rounded to provider units. The 128-token
  pattern is consistent across every hit, but the internal block size is not
  published and is not proven here.
- The handbook is synthetic and the questions are easy. Accuracy was at the
  ceiling in both conditions, so this run cannot detect a small quality effect.
- Costs are list-price equivalents computed from provider-reported tokens. The
  subscription is billed from an allowance; the response field `cost` is zero.
- Go is documented as a service for coding agents. This is not a coding
  workload. Volume was kept tiny and labelled honestly. If that framing is a
  problem, the same code runs against a normal provider key; see `README.md`.

## Reproduce

```powershell
cd D:\Blog\prompt-caching-experiment
uv venv .venv --python 3.14
uv pip install --python .venv\Scripts\python.exe -r requirements.txt

# The tokenizer is not committed; download it once.
Invoke-WebRequest `
  -Uri "https://huggingface.co/deepseek-ai/DeepSeek-V4-Flash/resolve/main/tokenizer.json" `
  -OutFile "data\deepseek_tokenizer.json" -UseBasicParsing

.venv\Scripts\python.exe src\generate_document.py
.venv\Scripts\python.exe -m pytest tests -q

.\scripts\run.ps1 pilot
.\scripts\run.ps1 all --run-id pce-20261207T1000Z
.venv\Scripts\python.exe src\analyze.py
.venv\Scripts\python.exe src\make_charts.py
```

The recorded run used the phases separately (`pilot`, `warmup`, `main
--resume`, `secondary`) so the pilot could be checked before the rest was
spent. The final CSV and raw logs are in `results/`; the figures are in
`figures/`.

## Figures

1. `fig1_design.png` — the two prompt layouts. Conceptual, not to scale.
2. `fig2_token_breakdown.png` — where the tokens are. Conceptual; local
   tokenizer counts.
3. `fig3_cache_reuse.png` — hit rate per measured request and the aggregate.
4. `fig4_cost.png` — measured list-price cost against the uncached
   counterfactual.
5. `fig5_ttft.png` — time to first visible token, all 20 samples per condition.
6. `fig6_modification_position.png` — cached tokens after one edited token at
   5%, 50% and 95%, with every trial shown.
7. `fig7_table.png` — the summary table as an image.

## Bottom line

Moving the timestamp to the end did what the documentation says it would do.
The cache read 98.7% of the input, the bill fell by about 97%, and the first
token arrived about a second sooner. The mechanism is chunked and best-effort:
it matches whole units, it can miss for reasons that have nothing to do with
the prompt, and it always leaves a small tail uncached. The one-line change is
worth making, and worth measuring rather than assuming.
