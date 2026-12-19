# Benchmark results

Captured on 2026-12-19 with:

```bash
python benchmarks/bench.py --runs 3 --files 12
```

- CodeScope: 2.3.0.post21
- Adapter: toolcase-codescope-adapter 0.1.0
- Python: 3.11.15 on Windows-10-10.0.26300-SP0
- Fixture: synthetic deterministic, 15 files, 16825 bytes (12 Python modules)
- Runs per metric: 3 (median reported)

| Path | Median time (ms) | Payload tokens (est.) | Findings returned / total |
| --- | ---: | ---: | ---: |
| CodeScope analyze (raw JSON) | 40.7 | 15432 | - / - |
| Adapter analyze (summary) | 43.3 | 1160 | 0 / 137 |
| Adapter analyze (findings, limit 20) | 41.2 | 2538 | 20 / 137 |
| Adapter health | 1.5 | 282 | - / - |
| Adapter status | 1.9 | 639 | - / - |

Raw analyze payload: 15432 tokens (est.).
Adapter summary payload: 1160 tokens (est.), 92.5% reduction versus raw CodeScope JSON.
Adapter median overhead versus direct analyze: 2.6 ms.

Token counts use the adapter's documented `chars/4` heuristic, not a real
tokenizer. Re-run the command above to reproduce on your machine; small
variations in timings are expected. The synthetic fixture was removed after
the run (the script works in a temporary directory).
