# Benchmarks

`bench.py` measures the adapter against Sabine CodeScope on a deterministic
synthetic Python project (12 modules by default, generated in a temporary
directory and deleted on exit). It records median wall-clock time over
repeated runs and payload size in characters and estimated tokens.

## Run

With Sabine CodeScope importable in the interpreter (for example its virtual
environment plus `PYTHONPATH` pointing at this repository's `src/` and the
CodeScope checkout):

```bash
python benchmarks/bench.py --runs 3 --files 12
python benchmarks/bench.py --runs 5 --files 12 --json --json-out report.json
```

The script exits `2` when `sabine_codescope` is not importable and `1` on an
unexpected failure. It never writes inside the repository unless `--json-out`
points there.

## What is measured

- **CodeScope analyze (raw JSON)**: direct call to
  `sabine_codescope.analyze(path, include_git=False, include_reports=False)`.
- **Adapter analyze (summary)**: `engine.execute("analyze", {"detail": "summary", "skip_git": True})`.
- **Adapter analyze (findings, limit 20)**: normalised findings capped at 20.
- **Adapter health** and **Adapter status**: small focused operations.

Token counts use the adapter's documented `chars/4` estimate, not a real
tokenizer. The synthetic fixture is intentionally small and simple; numbers
show the relative payload reduction and adapter overhead, not absolute
performance on large real codebases. Results also depend on the machine,
Python version and CodeScope version; `benchmarks/RESULTS.md` records the
environment of the committed run.
