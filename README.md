# toolcase-codescope-adapter

> **Status: 0.1.0 alpha.** Not published on PyPI, not production-ready, not fully
> validated. Interfaces may change before 1.0.

Call Sabine CodeScope from a ToolCase host through an optional Python plugin.

**First run** · Python 3.11+, optional ToolCase 5.6+. From the source checkout in an activated environment run `python -m pip install .`. Then use the commands below in the [sample shop](https://github.com/SmokerGreenOG/SmokerGreenOG/blob/main/docs/WALKTHROUGH.md) or a fresh copy of a project you trust. PowerShell and POSIX shells use the same commands.

```sh
python -m toolcase_codescope_adapter --json status
```

Look for `"status": "ok"` and check `compatible` separately. The status command runs even without CodeScope. For analysis install CodeScope 2.3+ in the same environment. The linked demo uses ToolCase 5.7.0 and CodeScope 2.5.0.

Keep local reports and caches private. To report a problem, include your OS, tool version and a sanitized reproducer. Run the linked example after changing the integration. See [LICENSE](LICENSE) for terms.

[Choose a tool](https://github.com/SmokerGreenOG/SmokerGreenOG/blob/main/docs/ECOSYSTEM.md) · [Run the four-file example](https://github.com/SmokerGreenOG/SmokerGreenOG/blob/main/docs/WALKTHROUGH.md)

An optional, local, model-agnostic adapter that lets **ToolCase** (an AI-agent
toolkit) and its agents use **Sabine CodeScope** (a codebase analysis engine).
CodeScope already knows how to analyse a project; ToolCase already knows how to
expose tools to agents. This package is the small, dependency-free bridge
between them: it translates an operation request into CodeScope's public Python
API, normalises the answer into one stable JSON envelope, and translates that
envelope again into ToolCase's tool-result shape. It re-implements no analysis,
merges no projects and copies no CodeScope source code.

## How it fits together

Three independent components. None of them imports the other two at install
time; the adapter detects both at runtime.

```
+-------------------+        entry point 'toolcase.tools'        +-------------------------+
|     ToolCase      | ------------------------------------------> |  toolcase-codescope-    |
|  (optional host)  | <------------------------------------------ |        adapter          |
|   >= 5.6.0        |     toolcase.result/v1 envelopes            |  (this package, 0.1.0)  |
+-------------------+                                             +-------------------------+
                                                                       |  ^
                                              public Python API        |  |  normalised results
                                              (analyze, quick_health,  v  |
                                               scan_security, ...)    +-------------------------+
                                                                      |    Sabine CodeScope     |
                                                                      |  >= 2.3.0 (separately   |
                                                                      |      installed)         |
                                                                      +-------------------------+
```

- **Sabine CodeScope** does all the analysis. The adapter only calls its public
  functions and reads the dictionaries they return.
- **The adapter** validates inputs, calls CodeScope, normalises/filters/trims
  the output, and wraps it in the `toolcase.codescope.result/v1` envelope. It
  works as a standalone CLI without ToolCase.
- **ToolCase** is optional. When present with its plugin layer, it discovers 15
  `codescope_*` tools through the `toolcase.tools` entry point. ToolCase itself
  does not need CodeScope; CodeScope does not need ToolCase.

## Requirements

| Component | Version | Required? | Notes |
|-----------|---------|-----------|-------|
| Python | >= 3.11 | yes | adapter uses the standard library only (no runtime dependencies) |
| Sabine CodeScope | >= 2.3.0 | yes, for analysis operations | must be installed separately in the same Python environment where the adapter runs |
| ToolCase | >= 5.6.0 | no, optional | only needed for plugin/integration mode; the standalone CLI works without it |

**None of these tools are on PyPI.** Install CodeScope and ToolCase separately
from their own repositories; the adapter never installs, downloads or updates
anything by itself. Without CodeScope the adapter still runs, `status` reports
what is missing, and analysis operations return a clear `CODESCOPE_NOT_INSTALLED`
error instead of guessing.

## Installing the adapter

From an adapter checkout, in the Python environment you want to use (ideally
the same environment where Sabine CodeScope is already importable):

```bash
# regular install from the checkout
python -m pip install .

# editable install for development
python -m pip install -e .

# with the optional test tooling (pytest, pytest-cov)
python -m pip install -e ".[dev]"
```

Or install without cloning, from the published GitHub release:

```bash
# wheel attached to the v0.1.0 GitHub release
python -m pip install https://github.com/SmokerGreenOG/toolcase-codescope-adapter/releases/download/v0.1.0/toolcase_codescope_adapter-0.1.0-py3-none-any.whl

# or directly from the tagged source
python -m pip install "git+https://github.com/SmokerGreenOG/toolcase-codescope-adapter.git@v0.1.0"
```

`uv pip install .` and `uv pip install -e .` work the same way. After
installation the console script `toolcase-codescope-adapter` is available;
`python -m toolcase_codescope_adapter` is the equivalent module entry point and
also works straight from a source checkout when `src/` is on `PYTHONPATH`.

## Quick start (CLI)

Global flags (`--json`, `--allow-write`, `--allow-write-operation NAME`,
`--allow-root PATH`) are accepted before or after the operation name. Multi-word operation names are written with
hyphens on the CLI (`dead-code`, `baseline-save`, `suppress-add`,
`suppress-remove`, `git-churn`); their underscore forms (`dead_code`, ...) are
accepted as aliases and always produce the canonical underscore name in the
envelope. Replace `D:/Projects/demo` with your project
directory.

```bash
# 1. Check what is installed and compatible (refreshes detection; needs no target)
python -m toolcase_codescope_adapter --json status

# 2. Full analysis, compact summary by default (counts only, no findings list)
python -m toolcase_codescope_adapter --json analyze --target D:/Projects/demo

# 3. Same, but with normalised findings (capped by --limit, 1..200, default 20)
python -m toolcase_codescope_adapter --json analyze --target D:/Projects/demo --detail findings --limit 10 --min-severity medium

# 4. Focused scans
python -m toolcase_codescope_adapter --json security --target D:/Projects/demo --detail findings
python -m toolcase_codescope_adapter --json dead-code --target D:/Projects/demo --detail findings

# 5. Structured report as human-readable text (markdown is the default format)
python -m toolcase_codescope_adapter report --target D:/Projects/demo --format markdown

# 6. Write operations need explicit permission: save the baseline
python -m toolcase_codescope_adapter --allow-write baseline-save --target D:/Projects/demo

# 6b. Or grant just one write operation (repeatable, hyphen or underscore name)
python -m toolcase_codescope_adapter --allow-write-operation baseline_save baseline-save --target D:/Projects/demo

# 7. Regression check against the saved baseline
python -m toolcase_codescope_adapter --json baseline --target D:/Projects/demo
```

Without `--json` the CLI prints a short human summary (for `report` it prints
the rendered report text). With `--json` it prints the result envelope on
stdout. Exit codes: `0` success (`status` is `ok` or `findings`), `2` error,
`3` incomplete analysis (scan ended partial/timed-out/cancelled). Errors
detected by the adapter engine — missing CodeScope, invalid target, write not
permitted, out-of-range parameter values — are returned as an error envelope
with a stable `error.code`, never as a traceback. CLI syntax errors caught by
argparse (unknown operation, missing required `--target`, unknown flag) print
usage text on stderr and exit `2` without an envelope. Hyphen and underscore
operation names are both accepted; the envelope always reports the canonical
underscore name.

## ToolCase integration

The adapter advertises the optional entry point group `toolcase.tools`:

```toml
[project.entry-points."toolcase.tools"]
codescope = "toolcase_codescope_adapter.toolcase_entry"
```

`toolcase_codescope_adapter.toolcase_entry` exposes the small plugin interface
ToolCase's plugin layer expects:

- `PLUGIN_API_VERSION = 1`
- `tool_entries()` — one JSON-serialisable registry entry per operation, with
  parameters derived from the same catalogue the CLI uses (`operations.py`), so
  the two surfaces cannot drift apart;
- `build_command(tool_name, arguments)` — returns the argv list ToolCase runs
  with the current interpreter (no shell) to execute one tool.

When ToolCase is installed with its plugin layer, the adapter reports
integration mode `toolcase-plugin`; without it, `standalone-cli`. When ToolCase
launches a tool, it executes `toolcase_entry.py` as a subprocess with `--tool`
and `--json-args`; the runner executes the same engine the CLI uses and prints
one `toolcase.result/v1` JSON line (see [docs/RESULT_SCHEMA.md](docs/RESULT_SCHEMA.md#10-toolcase-runner-envelope)).

**Read-only vs write mode.** The 12 analysis operations are read-only. The 3
write operations (`baseline_save`, `suppress_add`, `suppress_remove`) are only
exposed by ToolCase when ToolCase itself runs with `--allow-write` (or its
`TOOLCASE_MCP_ALLOW_WRITE` environment variable), or individually through
`--allow-write-tool codescope_baseline_save` (repeatable; also
`TOOLCASE_MCP_ALLOW_WRITE_TOOLS`); in those modes ToolCase appends
`--allow-write` to the plugin runner command only for an enabled write call. At
the adapter level a write operation requires `--allow-write` or a matching
`--allow-write-operation NAME` (repeatable, for example
`--allow-write-operation baseline_save`); otherwise it fails with
`WRITE_NOT_PERMITTED` regardless of who calls it. Read-only or unknown names
passed to `--allow-write-operation` are rejected as `INVALID_ARGUMENT`.
`engine.execute(..., allowed_write_operations=[...])` exposes the same check
programmatically. The ToolCase server's per-write permission is
`--allow-write-tool TOOL` (see above).

### Tools exposed to ToolCase (15)

Generated from `src/toolcase_codescope_adapter/operations.py`:

| Tool | Operation | Mode | Risk | Requires CodeScope capability | Timeout (s) |
|------|-----------|------|------|-------------------------------|-------------|
| `codescope_status` | `status` | read-only | Low | — | 60 |
| `codescope_analyze` | `analyze` | read-only | Low | `analysis` | 300 |
| `codescope_health` | `health` | read-only | Low | `health` | 120 |
| `codescope_security` | `security` | read-only | Low | `security` | 300 |
| `codescope_dead_code` | `dead_code` | read-only | Low | `dead_code` | 300 |
| `codescope_complexity` | `complexity` | read-only | Low | `complexity` | 300 |
| `codescope_deps` | `deps` | read-only | Low | `dependencies` | 300 |
| `codescope_git_churn` | `git_churn` | read-only | Low | `git_churn` | 120 |
| `codescope_inventory` | `inventory` | read-only | Low | `inventory` | 120 |
| `codescope_baseline` | `baseline` | read-only | Low | `regression` | 300 |
| `codescope_suppressions` | `suppressions` | read-only | Low | `suppressions` | 60 |
| `codescope_report` | `report` | read-only | Low | `reports` | 300 |
| `codescope_baseline_save` | `baseline_save` | write | Medium | `baseline` | 300 |
| `codescope_suppress_add` | `suppress_add` | write | Medium | `suppressions` | 60 |
| `codescope_suppress_remove` | `suppress_remove` | write | Medium | `suppressions` | 60 |

The three write tools are marked `needs_approval` and carry the tags
`Filesystem`, `Writes Files`, `Needs Approval` in their tool entries. Each tool
entry's `timeout` is the operation timeout plus 30 seconds. Common parameters:
`target` (required for every operation except `status`), `detail`
(`summary` | `findings` | `full`, default `summary`), `limit` (1..200, default
20), `min_severity` (`info` | `low` | `medium` | `high`), `file` (substring or
glob on project-relative paths), `category` (repeatable, `analyze` only),
`timeout` (scan time limit in seconds, 5..3600). See
[docs/RESULT_SCHEMA.md](docs/RESULT_SCHEMA.md) for the full per-operation
payload reference.

## Result envelope

Every adapter operation returns one JSON object with schema
`toolcase.codescope.result/v1`:

| Field | Description |
|-------|-------------|
| `schema` | always `"toolcase.codescope.result/v1"` |
| `adapter` | `{"name": "toolcase-codescope-adapter", "version": "0.1.0"}` |
| `operation` | operation name, e.g. `analyze`, `baseline_save` |
| `status` | `ok` (success, no findings), `findings` (success, ≥ 1 filtered finding), `error` |
| `target` | resolved project path when a target was supplied (raw string if validation failed first) |
| `findings` | list of normalised findings (`[]` when `detail=summary`, none found, or on error) |
| `data` | operation-specific payload (compact summaries by default) |
| `error` | `null`, or `{"code", "message", "details"}` with a stable error code |
| `meta` | `adapter_version`, `codescope_version`, `duration_ms`, `findings_total`, `findings_returned`, `truncated`, `tokens_estimate`, `token_method`, plus operation-specific keys (`detail`, `scan_status`, `filters`, `error_code`, ...) |

A normalised finding has the shape
`{"category", "type", "rule", "file", "line", "severity", "confidence",
"fingerprint", "message"}` with `severity` one of `info < low < medium < high`
(plus `raw` at `detail=full`). Full field reference, severity mapping table,
per-operation `data` keys and example envelopes:
**[docs/RESULT_SCHEMA.md](docs/RESULT_SCHEMA.md)**.

## Configuration (environment variables)

| Variable | Purpose | Default |
|----------|---------|---------|
| `TOOLCASE_CODESCOPE_ALLOWED_ROOTS` | `os.pathsep`-separated list of allowed root directories (`;` on Windows, `:` elsewhere). When set, analysis targets must resolve inside one of these trees; otherwise the operation fails with `OUTSIDE_ALLOWED_ROOTS`. Empty/unset means no restriction. The CLI flag `--allow-root PATH` (repeatable) overrides the variable for that invocation. | unset (no restriction) |
| `TOOLCASE_CODESCOPE_CACHE_DIR` | Base directory for the adapter's own per-user cache, which currently holds only the per-project lock files (`<dir>/locks/<hash>.lock`). Never placed inside the analysed project. | Windows: `%LOCALAPPDATA%\toolcase-codescope-adapter`; otherwise `$XDG_CACHE_HOME/toolcase-codescope-adapter` or `~/.cache/toolcase-codescope-adapter` |

CodeScope's optional per-file security cache (`--cache` flag on `analyze`) is
managed by CodeScope itself in CodeScope's own user cache directory.

## Security model (summary)

- Local tool: no network access, no telemetry, no credentials, no automatic
  installation.
- Targets are validated before anything happens: must exist, be a directory,
  not be a filesystem/drive root, not be the user's home directory itself, and
  (when configured) stay inside the allowed roots. File filters must be
  relative and contain no `..` segments.
- Analysis operations are read-only. Write operations are limited to two
  CodeScope files at the project root — `.codescope-baseline.json` and
  `.codescope-suppressions.yaml` — require `--allow-write` or a matching
  `--allow-write-operation NAME`, run under a
  per-project advisory lock in the per-user cache directory, refuse to write
  through a link that escapes the project, and verify the effect by reading the
  file back through CodeScope.
- ToolCase runs the plugin runner as an argv list with the current interpreter,
  never through a shell.

Full threat model, reporting instructions and known limitations:
**[SECURITY.md](SECURITY.md)**.

## Error codes and exit codes

| Exit code | Meaning |
|-----------|---------|
| `0` | success — envelope `status` is `ok` or `findings` |
| `2` | error — envelope `status` is `error` (also invalid CLI usage) |
| `3` | incomplete analysis — `ANALYSIS_INCOMPLETE` (envelope `status` is `error`) |
| `130` | interrupted (Ctrl+C) |

| Error code | Meaning |
|------------|---------|
| `ADAPTER_ERROR` | generic base error (fallback) |
| `INVALID_ARGUMENT` | unknown operation/parameter, invalid value, bad fingerprint, bad file filter, missing required parameter |
| `INVALID_TARGET` | generic rejected or unresolvable target |
| `TARGET_NOT_FOUND` | target path does not exist |
| `TARGET_NOT_DIRECTORY` | target exists but is not a directory |
| `UNSAFE_TARGET` | filesystem/drive root, the user home directory itself, or a write that would leave the project directory |
| `OUTSIDE_ALLOWED_ROOTS` | target is outside the configured allowed roots |
| `WRITE_NOT_PERMITTED` | write operation without `--allow-write` or matching `--allow-write-operation` |
| `WRITE_FAILED` | CodeScope write failed, or read-back verification failed, or the file was written outside the project |
| `LOCK_TIMEOUT` | per-project write lock not acquired within 15 seconds |
| `CODESCOPE_NOT_INSTALLED` | `sabine_codescope` is not importable in this Python environment |
| `CODESCOPE_INCOMPATIBLE` | CodeScope is present but unimportable, older than 2.3.0, missing required API symbols, or lacks a capability an operation needs |
| `ANALYSIS_FAILED` | CodeScope raised an exception or returned an unexpected/failed result |
| `ANALYSIS_INCOMPLETE` | CodeScope ran but reported a partial, timed-out, cancelled or incomplete scan (exit code 3) |

Additional diagnostic issue codes appear in `data.issues` (for `status`) and in
`error.details.issues`: `CODESCOPE_IMPORT_FAILED`, `CODESCOPE_VERSION_UNKNOWN`,
`CODESCOPE_VERSION_UNRECOGNIZED`, `CODESCOPE_TOO_OLD`, `CODESCOPE_MISSING_API`,
`CODESCOPE_DETECTION_NOTE`, `TOOLCASE_NOT_INSTALLED`,
`TOOLCASE_PLUGIN_API_UNAVAILABLE`.

## Token optimisation

The adapter is designed for AI agents with limited context, so results are
compact by default and only grow when asked:

- **`detail=summary` (default)** — `findings` is always `[]`. `data` contains
  compact counts and short summaries (for `analyze`: health, per-section counts,
  top callables, largest files). `meta.findings_total` still tells you how many
  findings exist; `meta.truncated` is `true` when findings exist but were not
  listed.
- **`detail=findings`** — adds the normalised findings list, filtered
  (`min_severity`, `file`, `category`) and sorted deterministically (severity
  high→low, then category, file, line, rule, fingerprint, message), capped by
  `limit` (1..200, default 20).
- **`detail=full`** — same as `findings`, and each finding also carries its
  engine record under `raw`; `inventory` adds the full file list.
- **Only requested raw data** — `report` returns the full rendered report text
  (`data.report`) and is the one deliberately large output; raw CodeScope
  structures are never attached unless `detail=full`.
- **`meta.tokens_estimate`** — a heuristic token count: JSON characters of
  `{"data", "findings"}` divided by 4 (`meta.token_method = "chars/4"`). It is
  an estimate for budgeting, not a real tokenizer count.

## Compatibility and detection

- `detect()` probes both optional dependencies read-only and caches the result
  for the process lifetime; the CLI's `status` operation refreshes it
  (`detect(refresh=True)`).
- **CodeScope**: the module is imported only if it can already be found in this
  interpreter. The adapter checks the public symbols it needs, derives 14
  capabilities (`analysis`, `health`, `security`, `dead_code`, `complexity`,
  `dependencies`, `git_churn`, `inventory`, `baseline`, `regression`,
  `fingerprints`, `suppressions`, `reports`, `incremental_cache`), and requires
  at least the `analysis` capability (`analyze`, `version`, `policy`) for
  compatibility. Each operation declares the capability it needs; a missing one
  produces `CODESCOPE_INCOMPATIBLE` naming it.
- **Version probing**: the adapter prefers `sabine_codescope.version()` over
  distribution metadata. If the two differ — seen with editable installs where
  dist-info metadata lagged the source version (e.g. `2.3.0.post20` metadata vs
  `2.3.0.post21` source) — the module API version is used and a warning issue
  (`CODESCOPE_DETECTION_NOTE`) is recorded in the detection result.
- **Minimum versions**: CodeScope `2.3.0`, ToolCase `5.6.0`, plugin API
  version `1`. Versions are parsed strictly (plain `X.Y.Z` / `X.Y.Z.postN`);
  unparseable versions are reported as `CODESCOPE_VERSION_UNRECOGNIZED` rather
  than guessed at.
- **ToolCase**: detection checks whether `toolcase_core` is importable, whether
  `toolcase_core.plugins` exposes `PLUGIN_API_VERSION >= 1`, and reads the
  ToolCase version from distribution metadata or a `manifest.json` next to the
  package. Integration mode is `standalone-cli` (no ToolCase plugin layer),
  `toolcase-plugin` (plugin layer present and CodeScope compatible) or
  `toolcase-plugin-degraded` (plugin layer present, CodeScope missing or
  incompatible).
- **Git churn**: skipped with a note when the target has no `.git` directory;
  `git_churn` returns `data.git = {"status": "skipped", "available": false,
  "reason": "not_a_git_repository"}` instead of failing.

## Tests and benchmarks

The test suite lives under `tests/` and is split into unit tests (run without
CodeScope; `status` and error paths are covered with CodeScope absent) and
integration tests (skipped automatically when `sabine_codescope` is not
importable).

```bash
# unit tests only (no CodeScope or ToolCase needed)
python -m pytest tests --ignore=tests/test_integration_codescope.py --ignore=tests/test_integration_toolcase.py

# full suite with CodeScope and ToolCase available and the adapter installed
python -m pytest
```

Local verification at `0.1.0`: unit suite 69 passed, 1 skipped (symlink test
requires symlink permission unavailable to the local user); full suite with
CodeScope 2.3.0.post21 and ToolCase 5.7.0 installed: 80 passed, 1 skipped
(including the real ToolCase plugin/MCP integration test). The GitHub Actions
workflow in `.github/workflows/ci.yml` passed on 2026-12-19 (run
`50498253970`): unit tests on Linux/Windows across Python 3.11-3.13, integration
tests against pinned CodeScope 2.3.0.post21 and ToolCase, and a wheel/sdist
build, twine check and clean-venv install smoke test.

Reproducible benchmarks (synthetic fixture, median timing, payload size and
token reduction) are described in [benchmarks/README.md](benchmarks/README.md);
the committed capture is in [benchmarks/RESULTS.md](benchmarks/RESULTS.md).

## Limitations and status

- **Alpha (`0.1.0`)**: not published on PyPI, not production-ready, not
  battle-tested. The JSON envelope schema is versioned (`/v1`), but the package
  may change before 1.0.
- No AI provider is required or used; the adapter makes no network requests and
  collects no telemetry.
- The adapter does not install, upgrade or manage CodeScope or ToolCase.
- CodeScope's security scan is a lightweight pattern scanner that complements
  dedicated SAST tools; the adapter preserves its findings and adds no
  detection logic of its own. Because CodeScope's redaction of security
  context snippets is incomplete for some rules, the adapter never forwards
  those free-text fields: security messages are generic, and `raw` at
  `detail=full` contains only whitelisted structural fields.
- `tokens_estimate` is a character-based heuristic, not a tokenizer.
- The test suite covers unit, CLI, ToolCase contract, security/no-leak,
  CodeScope integration and real ToolCase plugin/MCP integration tests; local
  results are recorded in README.md. CI and packaging workflows passed on GitHub
  Actions (run `50498253970`); the package remains alpha and is not published on
  PyPI. A full list of security-relevant caveats (TOCTOU on the local
  filesystem, advisory locking, plugin trust): [SECURITY.md](SECURITY.md).

## License

MIT — Copyright (c) 2026 SmokerGreenOG — Sabine Codeworks. See [LICENSE](LICENSE).

## Contributing

Development setup, test commands, code style, how to add an operation and
commit/PR expectations: [CONTRIBUTING.md](CONTRIBUTING.md).

More documentation:

- [docs/RESULT_SCHEMA.md](docs/RESULT_SCHEMA.md) — envelope, findings, per-operation payloads
- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) — module map, data flow, non-goals
- [CHANGELOG.md](CHANGELOG.md)
