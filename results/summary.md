| Condition | Requests | Cache hit | Cached tokens | Total input | TTFT p50 (ms) | Cost (USD) | Accuracy |
| --- | --- | --- | --- | --- | --- | --- | --- |
| A_dynamic_first | 20 | 0.0% | 0 | 217,849 | 2,296 | 0.032732 | 90.0% |
| B_dynamic_last | 20 | 98.7% | 215,040 | 217,849 | 1,318 | 0.001120 | 90.0% |

| Secondary | Fraction | Cached tokens (mean) | Cache hit | TTFT p50 (ms) |
| --- | --- | --- | --- | --- |
| unmodified | n/a | 10,880 | 99.7% | 1,339 |
| mod_05 | 0.05 | 0 | 0.0% | 2,833 |
| mod_50 | 0.50 | 5,504 | 50.4% | 1,532 |
| mod_95 | 0.95 | 8,192 | 75.1% | 1,355 |
