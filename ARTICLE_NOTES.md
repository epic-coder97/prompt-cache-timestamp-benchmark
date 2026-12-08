# Article notes

Working title: **One line, 29× cheaper**

The whole piece hangs on a single move: the timestamp goes from the top of the
prompt to the bottom, and almost nothing else changes.

## The opening I keep coming back to

The advice is buried in a vendor doc and written like an afterthought: if your
prompt contains a timestamp, put it at the end. That's it. One line.

I wanted to know what that line is worth. So I built a prompt with a 10,800-token
policy handbook in it, put a clock timestamp in front of the handbook, and ran it
twenty times. Then I moved the timestamp behind the handbook and ran it twenty
more times. Same model, same questions, same temperature, same everything else.

The first version never touched the cache. The second version read 98.7% of its
input from cache, cost about 29× less at list prices, and put the first visible
token on screen about a second sooner. Same answers.

That's the article. The rest is why, and where it stops being true.

## Numbers worth putting in the piece

Main run, 20 pairs:

- A, timestamp first: 0 cached tokens out of 217,849. 0.0% hit rate.
- B, timestamp last: 215,040 cached out of 217,849. 98.7%.
- List-price cost for the 20 requests: $0.032732 vs $0.001120.
- 29.2× cheaper. 96.6% less.
- TTFT median: 2,296 ms vs 1,318 ms. About 978 ms, or 42.6%, faster.
- TTFT p90: 3,103 ms vs 1,609 ms.
- Accuracy: identical. 18/20 exact each, 20/20 after reading the four flagged
  answers by hand.
- Paired median: +98.71 points of hit rate, −893 ms to first token.

Every B request reported exactly 10,752 cached tokens. Every A request reported
zero. No noise in the main comparison at all.

The pilot was noisier: four identical requests gave miss, hit, miss, hit. That
third request is the most interesting miss in the run.

Secondary, one token changed in the document:

- No edit: 10,880 cached.
- Edit at 5% (token 562): 0 cached.
- Edit at 50% (token 5,486): 5,504 cached.
- Edit at 95% (token 10,179): 10,240 cached (median; four of five trials).
- TTFT followed: 2,833 ms, 1,532 ms, 1,355 ms.

## The technical turn: 128

This is the part I'd build the middle of the article around.

The cached counts were not arbitrary. 10,752 = 84 × 128. 10,880 = 85 × 128.
5,504 = 43 × 128. 10,240 = 80 × 128. Every hit landed on a multiple of 128.

The unmodified prompt, timestamp and all, cached 10,880 tokens. The main B
prompt, where the timestamp changed every request, cached 10,752. Same document.
The difference is one unit: the block containing the changing timestamp could not
match, so the boundary moved back 128 tokens.

That gives a clean explanation of the 5% result. The edit was at token 562. The
remaining prefix, plus the system message, was still too short to reach a unit
the provider would serve. Not "the edit confused the model". Not "the document
changed meaning". The edit simply landed before the first matchable block, so
the answer was zero.

And it explains the tail. The last ~138 tokens of every B request were paid at
the full input rate, because they contained the timestamp and the question. That
is why the cost ratio is 29× and not 50×: cached reads are cheap, but the tail
and the output are not.

Caveat to state plainly: 128 is what the reported counts show. The provider does
not publish its block size, and this run cannot prove the internal number. Say
"the counts land on 128-token boundaries" rather than "the cache uses 128-token
blocks".

## The best line in the piece

"Cache is not a switch."

The pilot is the evidence. Four requests, identical bytes, same session header:
miss, hit, miss, hit. The first miss is the cold start. The third miss is the
provider sending the request somewhere the cache entry wasn't. The docs say
best-effort and machine-local; this is what that looks like in a log.

Then the main run hit 20/20. That's the other half of the lesson: the effect is
real and large, but a single request tells you nothing. If I had stopped after
the third pilot request, I would have written the opposite article.

The 95% secondary condition has the same wrinkle: four trials at 10,240, one at
zero, after a warm-up had already hit. The median is honest; the mean is dragged
down by a miss that has nothing to do with the edit. Show both.

## The cost bit needs care

The list prices make the ratio look dramatic, and it is: 29×. But 20 requests of
10.8k tokens is pennies. The honest framing is relative, not absolute.

- At list prices, the 20 timestamp-first requests cost 3.3 cents.
- The 20 timestamp-last requests cost 0.11 cents.
- Scale that 1,000× and it's $32.73 vs $1.12.

The subscription is billed from an allowance, so the response says `cost: 0`
and the real cash charge is not those numbers. Call them list-price equivalents.
The run's total list-price equivalent across all 115 requests was $0.103709.

## The latency bit also needs care

A 98.7% reduction in fresh input did not produce a 10× reduction in time to
first token. It produced about one second: 2.30 s to 1.32 s.

The prompt is 10.8k tokens, so prefill is real, but it isn't ten seconds on this
setup. Network, queueing, the first-token step and the generated answer stay.
Caching removes the part it can remove. That's still a 42% improvement in this
run, and it's the number a user would feel.

## The "one character" demonstration

The 5% result is the most quotable: changing one token in the first 5% of the
document took the cache from 10,880 to zero. Same length, same meaning, one
token different.

The edit was verified with the real tokenizer: same total token count, exactly
one differing position. That matters, because otherwise someone will say the
change altered the tokenization and the comparison is unfair.

Worth saying: the edit was inside filler text, not a fact the questions use.
The answers stayed correct in every secondary trial.

## What the docs actually say

- OpenAI, prompt caching guide: if shared material contains a timestamp or other
  dynamic content, "place those at the end rather than the beginning". This is
  the advice under test.
  <https://platform.openai.com/docs/guides/prompt-caching>
- DeepSeek, context caching: automatic, disk-based, prefix-only, best-effort.
  A hit requires fully matching a persisted cache-prefix unit. Units are
  persisted at request boundaries, by common-prefix detection, and at fixed
  token intervals. The interval size is not published.
  <https://api-docs.deepseek.com/guides/kv_cache>
- Anthropic, prompt caching: describes the timestamp case as a common mistake.
  Their fix is to move the `cache_control` breakpoint to the last stable block.
  The prompt doesn't have to change. This is the useful contrast: with explicit
  breakpoints you move the marker; with automatic caching you move the content.
  <https://platform.claude.com/docs/en/build-with-claude/prompt-caching>

## What I'd avoid claiming

- "The cache always hits." It didn't, twice, for no prompt-related reason.
- "The cache uses 128-token blocks." The reported counts do; the internal size
  is not published.
- "Caching made the model 29× faster." It made the input 29× cheaper. The
  request got about a second faster.
- "Accuracy improved." It didn't change. The questions were too easy to detect
  a difference; 20/20 in both conditions after review.
- "This is what happens on every provider." One gateway, one model, one day.
  The mechanism is documented for DeepSeek and OpenAI, but the numbers are
  local to this setup.
- "The timestamp mattered to the answer." It didn't. It was there to be the
  changing value, not to inform the model.

## A possible closing

The fix is almost embarrassing: move the timestamp to the end. It costs nothing,
it doesn't change the question, and on this run it turned 10,800 tokens of
reprocessing into 10,752 tokens of cache read.

What makes it worth writing about is the shape of the thing. The cache appears
to match in blocks. It lives on machines you don't control. It misses when it
feels like it. And it still leaves a tail on the bill.

So: move the dynamic part to the end. Then measure it, because the advice is
right and the cache is not a switch.

## Structure I'd use

1. The one-line advice, and the skepticism. (Short.)
2. The setup: one document, one timestamp, two positions, twenty pairs.
3. The headline numbers. One table, maybe figure 3 and figure 4.
4. The surprise: the pilot's miss. Cache is not a switch.
5. The 128-token clue. Why 5% goes to zero and 95% doesn't.
6. The cost and latency caveats. Relative vs absolute, one second vs 10×.
7. What to do in a real app. Five bullets, no more.
8. The closing above.

## Reusable lines

- "The cache remembers in chunks, and a chunk with a changing token in it is
  not a chunk anymore."
- "One character near the front cost the whole prefix."
- "The first version paid full price for the same document twenty times."
- "The cache is a discount, not a promise."
- "I moved one line and the input bill fell by 97%. The answers didn't move at
  all."

## Figures to use

- Figure 1 for the setup. It's a diagram, label it as one.
- Figure 3 for the headline: 0% vs 98.7%.
- Figure 4 for the money. It shows the uncached ghost bar next to the measured
  one, which makes the 29× visible without a log scale.
- Figure 5 for latency. The overlapping distributions are more honest than two
  medians.
- Figure 6 for the 128-token story. The individual dots show the one 95% miss;
  don't hide it.
- Figure 7 if the piece needs a summary table image. Otherwise the Markdown
  table is enough.
