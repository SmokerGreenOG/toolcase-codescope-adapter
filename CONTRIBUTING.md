# Contributing

Thanks for taking a look. This is an alpha project (0.1.0) maintained by
SmokerGreenOG — Sabine Codeworks; contributions should stay small, focused and
honest about what was verified.

## Development setup

- Python >= 3.11. The package has **no runtime dependencies**; `pytest` and
  `pytest-cov` are the only development extras (`[dev]`).
- Work in an isolated virtual environment inside the checkout (`.venv/` is
  already git-ignored):

```bash
# with the standard library venv
python -m venv .venv
source .venv/bin/activate          # POSIX
.venv/Scripts/activate             # Windows (Git Bash: source .venv/Scripts/activate)

# or with uv
uv venv
source .venv/bin/activate

# install the adapter in editable mode with test tooling
python -m pip install -e ".[dev]"
# or: uv pip install -e ".[dev]"
```

## Running the tests

Tests live under `tests/` (`pyproject.toml` sets `testpaths = ["tests"]` and
`addopts = "-ra --strict-markers"`). The suite has two parts: unit tests that
need no CodeScope installation, and `tests/test_integration_codescope.py`,
which runs only when `sabine_codescope` is importable and otherwise skips.

```bash
# inside the dev environment (CodeScope not installed):
python -m pytest tests --ignore=tests/test_integration_codescope.py

# full suite when CodeScope is importable:
python -m pytest
python -m pytest --cov            # coverage config lives in pyproject.toml
```

Report only what you actually see; do not assume a test result.

To run the full suite or the CLI against an environment where
`sabine_codescope` works, use that environment's interpreter and point
`PYTHONPATH` at the adapter's `src/` and at the CodeScope checkout (remember
`;` is the path separator on Windows, `:` elsewhere):

```bash
# Git Bash on Windows (example paths)
PYTHONPATH="D:/Projects/toolcase-codescope-adapter/src;D:/Projects/sabine-codescope" \
  /d/Projects/sabine-codescope/.venv/Scripts/python.exe -m pytest

# POSIX
PYTHONPATH="/path/to/toolcase-codescope-adapter/src:/path/to/sabine-codescope" \
  /path/to/codescope-venv/bin/python -m pytest

# run the CLI from source the same way
PYTHONPATH="D:/Projects/toolcase-codescope-adapter/src;D:/Projects/sabine-codescope" \
  /d/Projects/sabine-codescope/.venv/Scripts/python.exe -m toolcase_codescope_adapter --json status
```

Testing without CodeScope installed is also useful: `status` must report it
cleanly and every analysis operation must return `CODESCOPE_NOT_INSTALLED`.

Reproducible benchmarks live in `benchmarks/`; run
`python benchmarks/bench.py --runs 3 --files 12` with CodeScope importable and
see `benchmarks/README.md` for methodology. The CI workflow is
`.github/workflows/ci.yml` (unit matrix, pinned integration job, wheel build
and clean-venv smoke install); it passed on GitHub Actions on 2026-12-19 (run
`50498253970`). Local results on Windows at 0.1.0: unit 69 passed, 1 skipped
(symlink permission); full suite with CodeScope and ToolCase installed: 80
passed, 1 skipped.

## Code style and invariants

- **Standard library only** at runtime. Do not add runtime dependencies; if you
  think you need one, explain why in the issue first.
- **Python 3.11+**, `from __future__ import annotations`, type hints on public
  functions, small modules.
- **Keep the public JSON contract stable.** `schema`
  (`toolcase.codescope.result/v1`), envelope field names, `status` values, the
  finding shape, error codes, exit codes, operation names, parameter names and
  their defaults are all part of the contract. Change them only deliberately
  and document the change in `CHANGELOG.md` and `docs/RESULT_SCHEMA.md`.
- **`operations.py` is the single source of truth.** The operation catalogue
  (name, description, parameters, capability requirement, read-only flag, risk,
  approval flag, timeout, tags) drives the CLI parser, the ToolCase tool entries
  and runtime validation. Never hand-write a parallel list of operations or
  parameters anywhere else.
- **No analysis logic in the adapter.** Call CodeScope's public API; do not
  reimplement detection, scoring and reporting, and do not copy CodeScope
  source.
- **Failures are values, not exceptions.** `engine.execute()` returns
  `(envelope, exit_code)`; expected failures raise `AdapterError` subclasses
  from `errors.py`, which map to stable error codes and exit codes. Never let a
  raw engine or OS exception escape as a traceback.
- **Messages**: short English, no secrets, paths echoed only after validation,
  CodeScope's redaction preserved.
- **Targets and filters** go through `paths.resolve_target()` and the
  `file`-filter validation; never build file paths from raw parameters by hand.
- **Writes** happen only in write operations, only with `allow_write=True`,
  after `paths.ensure_write_within()`, inside `locking.project_write_lock()`,
  and must be verified by reading back through CodeScope.
- **Detection** in `detect.py` stays read-only and best-effort: import inside
  try/except, probe symbols, cache, offer `refresh=True`. New CodeScope symbols
  an operation needs must be added to `CAPABILITY_REQUIREMENTS` (and to
  `CODESCOPE_SYMBOLS` when a query helper needs them).
- **No network, no telemetry, no logging, no automatic installation** — ever.
- Keep comments and docstrings short and factual; no formatting churn in
  untouched code.

## How to add an operation

1. **Catalogue** (`src/toolcase_codescope_adapter/operations.py`): add an
   `Operation(...)` entry to `OPERATIONS` with `name` (snake_case), `title`,
   `description`, `params` (use the existing helpers such as `_target()`,
   `_detail()`, `_limit()`), `requires` (capability names), `read_only`,
   `risk`, `needs_approval`, `timeout`, `kind`, `tags`. The CLI subcommand, the
   ToolCase tool `codescope_<name>` and parameter validation follow
   automatically.
2. **Detection** (`detect.py`): if the operation needs a capability that does
   not exist yet, add it to `CAPABILITY_REQUIREMENTS` and, if needed, a symbol
   lookup in `CODESCOPE_SYMBOLS`.
3. **Handler** (`engine.py`): implement `_handle_<name>(operation, args,
   allowed_roots) -> Outcome` and register it in `_HANDLERS`. Resolve the
   target with `paths.resolve_target(...)`; call CodeScope's public API with a
   `ScanPolicy` from `_build_policy()`; map failures to `AdapterError`
   subclasses (use `_call_analyze` / `_outcome_from_analysis` for full
   analyses).
4. **Summaries / findings** (`summarize.py`): add a compact summary function
   and, if the operation produces findings, a normaliser returning the standard
   finding shape. Map any new grade strings in `_GRADE_TO_SEVERITY` and choose
   an explicit default severity.
5. **Docs**: update `docs/RESULT_SCHEMA.md` (data keys, meta keys, examples),
   the tool table in `README.md`, and `CHANGELOG.md` under `[Unreleased]`.
6. **Tests**: add tests for the happy path, parameter validation, a missing
   capability, and — for write operations — the no-permission path, lock
   contention and read-back verification.
7. **Wrap-up**: if the operation writes, double-check it is `read_only=False`,
   `needs_approval=True`, goes through `ensure_write_within` and
   `project_write_lock`, and sets `saved` in meta.

## Commits and pull requests

- **Do not push without explicit permission from the project owner.** Commit
  locally only when asked; pushing, publishing and version tags are the
  owner's decision.
- **Do not refactor unrelated code.** Keep the diff to the change described in
  the issue/request; no repository-wide formatting, no renames of public
  functions without need.
- **Tests are required for behaviour changes**: new or changed operations,
  error codes, exit codes, detection logic, filtering/sorting/severity
  mapping, write paths and locking. A change without tests should say why.
- **Report what you actually ran**: mention the validation commands and
  results, and mark anything not verified. Never claim a test pass that was not
  observed.
- Do not commit `.venv/`, caches, build output, `*.egg-info/` or generated
  artifacts (see `.gitignore`).
- PR description: what changed and why, contract impact (schema, operations,
  error codes), validation performed, and open questions.
