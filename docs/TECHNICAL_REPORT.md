# Technical report — ToolCase / Sabine CodeScope adapter (0.1.0)

Date: 2026-12-19. Status: **local implementation complete, NOT RELEASE-READY**
(nothing committed to GitHub, pushed, merged, published or installed into the
user's normal environments).

## 1. Result

A standalone, optional, local-only MIT Python package
`toolcase-codescope-adapter` (0.1.0, Python >= 3.11, zero runtime
dependencies) now connects ToolCase 5.6.0 and Sabine CodeScope 2.3.0.post21
through:

- a CLI (`toolcase-codescope-adapter` / `python -m toolcase_codescope_adapter`);
- a ToolCase tool-provider entry point (`toolcase.tools` → `codescope`) that
  exposes 15 `codescope_*` tools (12 read-only, 3 write operations behind the
  write-permission boundary: global write mode or one named write operation);
- a documented JSON envelope (`toolcase.codescope.result/v1`);
- an additive, optional plugin-discovery layer inside ToolCase.

The projects remain separate and independently installable. Neither project
requires the other: ToolCase works unchanged without CodeScope or the adapter;
the adapter's `status` works without CodeScope, and analysis operations return
structured `CODESCOPE_NOT_INSTALLED` errors instead of crashing.

## 2. Changes in ToolCase (`C:\Users\Smoker\toolcase`)

Additive, backwards-compatible changes on `master` (base commit `174a8c2`):

- **New `toolcase_core/plugins.py`** — discovers `toolcase.tools` entry points
  (`PLUGIN_API_VERSION = 1`), validates plugin metadata with `tool_entries()`
  and `build_command(tool_name, arguments)`, records broken plugins as issues
  without raising, never shadows built-in names, never installs plugins.
- **`toolcase_core/registry.py`** — `tool_entries(path)` appends plugin entries
  only when `path is None` (preserving file-based behaviour).
- **`toolcase_core/mcp_specs.py`** — converts plugin entries to ToolCase
  `ToolSpec`s with parameter validation; script ids `plugin:<plugin>:<tool>`.
- **`toolcase_core/plugins.py`** — optional trusted-plugin allowlist
  (`TOOLCASE_TRUSTED_PLUGINS` or `trusted_plugins=[...]`): untrusted entry
  points are skipped with `PLUGIN_NOT_TRUSTED` before `entry_point.load()`, so
  their code is not imported; unset/empty keeps the load-all default.
- **`toolcase_core/mcp_server.py`** — forwards `--allow-write` to plugin scripts
  only when the server is in write mode or the plugin write spec was enabled
  via `--allow-write-tool`; valid plugin `toolcase.result/v1` envelopes are
  passed through `toolcase_core.output.limit_result` so `--max-items` /
  `--max-chars` apply; `call_tool` wraps `build_command()` in `try/except` and
  returns a `toolcase.result/v1` error envelope instead of leaking an uncaught
  exception as JSON-RPC `-32603`. Per-write-operation permission is available
  through `--allow-write-tool TOOL` / `TOOLCASE_MCP_ALLOW_WRITE_TOOLS` (or
  `allow_write_tools=[...]` programmatically); read-only or unknown names are
  rejected. The adapter CLI/engine also has `--allow-write-operation NAME` /
  `engine.execute(..., allowed_write_operations=[...])` for the 3 write
  operations; `--allow-write` remains the all-write flag.
- **`toolcase_core/output.py`** — new public `limit_result(envelope, *,
  max_items, max_chars)` applying the shared envelope limits to plugin JSON
  without changing envelopes that already fit.
- **New `tests/test_plugins.py`** (43 tests), **`tests/test_mcp.py`** extended,
  **new `docs/PLUGINS.md`**, **`docs/MCP.md`**, **`CHANGELOG.md`**
  `## [Unreleased]` entries.

No existing ToolCase tool, API, config key or data format was removed or
changed in behaviour. Existing tests were not weakened; new tests were added
to `tests/test_plugins.py` and `tests/test_mcp.py`.

## 3. Adapter (`D:\Projects\toolcase-codescope-adapter`)

- Single declarative operation catalogue (`operations.py`, 15 operations) drives
  CLI options, ToolCase tool metadata and parameter validation.
- `detect.py` read-only dependency/capability detection with version and
  API/plugin-API checks; `paths.py` target validation, allowed roots and
  write-containment (symlink/junction escape refusal); `locking.py` per-user
  cross-process advisory lock for write operations; `engine.py` operation
  handlers, normalisation and envelope construction; `summarize.py` finding
  normalisation (severity `info`/`low`/`medium`/`high`, filtering, deterministic
  sorting, `limit` 1..200, `chars/4` token estimate); `cli.py`; `toolcase_entry.py`
  plugin provider/runner.
- Docs: `README.md`, `CHANGELOG.md`, `SECURITY.md`, `CONTRIBUTING.md`,
  `docs/RESULT_SCHEMA.md`, `docs/ARCHITECTURE.md`, `LICENSE` (MIT,
  Copyright 2026 SmokerGreenOG — Sabine Codeworks), `benchmarks/`.
- Packaging: PEP 639 MIT metadata (`license = "MIT"`,
  `license-files = ["LICENSE"]`, `setuptools>=77`); `LICENSE` is included in
  the wheel and sdist. CI: `.github/workflows/ci.yml` (unit matrix
  Linux/Windows Python 3.11–3.13, pinned CodeScope 2.3.0.post21 and ToolCase
  5.7.0 integration job, wheel/sdist build plus clean venv smoke install).
  **Executed successfully on GitHub Actions** (adapter run `50498253970`,
  2026-12-19). Follow-up documentation and runtime changes add ToolCase's
  trusted-plugin allowlist, per-write-operation permission and central plugin
  output limits, plus adapter CLI/engine `--allow-write-operation` /
  `allowed_write_operations` for standalone use.

## 4. Security findings

### CONFIRMED

1. **CodeScope security output leaked part of a scanned secret literal**
   (observed with dummy values on `fixture2/cfg.py` and `fixture3`). CodeScope's
   `message` / `context` fields contained text up to `[REDACTED:...]` including
   part of the dummy secret; the adapter initially forwarded those fields.
   **Containment implemented in the adapter:** security findings use
   adapter-written generic messages; `context`, `message` and `redacted_hint`
   are never forwarded; `raw` at `detail=full` is restricted to whitelists
   (`_SECURITY_RAW_KEYS`, `_DELTA_RAW_KEYS`). Re-checks on analyze, security,
   report and full-detail JSON found no fixture secret markers. The underlying
   CodeScope redaction defect was **not** fixed (out of scope; CodeScope source
   untouched). Direct CodeScope consumers remain exposed to it.
2. **ToolCase `call_tool` raised out of `build_command()`** despite the
   "never raises" docstring (reported by the ToolCase tests subagent, confirmed
   in source). Fixed in core with an error-envelope return and covered by
   `test_call_tool_returns_error_envelope_when_build_command_raises`.

### RISK

- Contains free-text suppression `reason`/`author` in `.codescope-suppressions.yaml`
  and adapter JSON output; `--json` output should be treated as
  project-confidential (documented in `SECURITY.md`).
- Advisory file locking mitigates but does not eliminate concurrent external
  edits; TOCTOU on the local filesystem between validation and CodeScope reads
  is acknowledged in `SECURITY.md`.

### IMPROVEMENT

- Fix CodeScope's own redaction so direct CodeScope output stops leaking
  partial secret values (separate repository change).
- Run the prepared CI workflow once the adapter repository is pushed.
  **Completed 2026-12-19:** adapter CI run `50498253970` passed all jobs.

### UNVERIFIED

- The symlink-escape test (`tests/test_paths_locking.py::test_ensure_write_within_blocks_symlink_escape`)
  was skipped locally because this Windows user lacks symlink permission; it
  should run on Linux CI. Linux CI jobs passed, so the POSIX path is exercised
  there; the exact per-test count was not read back from the CI log.
- CI on GitHub Actions (`ubuntu-latest`, `windows-latest`), twine check and
  POSIX path/CLI behaviour were not executed locally; they ran successfully in
  adapter CI run `50498253970`. The local 80-test count is Windows-only.
- No real third-party agent (Hermes, Codex, Claude Code, DeepSeek) was driven
  through ToolCase MCP with the adapter plugin; the roundtrip was validated
  against the real installed ToolCase server in
  `tests/test_integration_toolcase.py` and earlier with a fake dist-info.
- Large repository performance and token counts beyond the synthetic benchmark
  were not measured.

## 5. Validation evidence (actually run)

Environment: Windows 11, Git Bash; adapter venv Python 3.11.15; CodeScope
checkout `D:\Projects\sabine-codescope` at `356adda` (`2.3.0.post21`); ToolCase
checkout `C:\Users\Smoker\toolcase` at `174a8c2` with local commit `f3ca21e`
plus the follow-up changes validated here. Adapter base local commit `9d3a64e`
plus follow-up documentation/metadata changes.

| Check | Command (abridged) | Result |
| --- | --- | --- |
| Adapter unit tests, no CodeScope | `.venv/Scripts/python.exe -m pytest -q --basetemp=... tests --ignore=tests/test_integration_codescope.py --ignore=tests/test_integration_toolcase.py` (with `PYTHONPATH=src`) | 69 passed, 1 skipped (symlink) |
| Adapter full suite, CodeScope importable | CodeScope venv `python -m pytest -q tests` with `PYTHONPATH=src;D:/Projects/sabine-codescope` | 77 passed, 1 skipped (symlink) |
| Adapter full suite, CodeScope + installed ToolCase | clean Python 3.11 venv with editable CodeScope, ToolCase 5.7.0 and adapter; `python -m pytest -q tests` | 80 passed, 1 skipped (symlink); includes 3 real ToolCase plugin/MCP integration tests |
| Adapter unit/full suite after per-write-operation follow-up | both commands above | unit 69 passed, 1 skipped; full 77 passed, 1 skipped; new tests cover permitted write, denied different write, rejected read-only/unknown names |
| Adapter CI on GitHub Actions | adapter run `50498253970` (`master`) | all 8 jobs passed: unit matrix Linux/Windows Python 3.11-3.13, integration with CodeScope 2.3.0.post21 + ToolCase 5.7.0, build/twine/clean-wheel smoke |
| ToolCase plugin tests, Python 3.11 | `pytest -q tests/test_plugins.py` | 43 passed |
| ToolCase full suite, Python 3.11 adapter venv | `.venv/Scripts/python.exe -m pytest -q --basetemp=...` | 281 passed |
| ToolCase full suite, Python 3.14 | `/c/Python314/python.exe -m pytest -q` | collection error: `No module named 'defusedxml'` in pre-existing `tests/test_apk_reverse_suite.py` (environment dependency missing, not introduced by this work) |
| Wheel build + clean venv install | `uv build --out-dir .../adapter_dist2`; `uv venv`; `uv pip install ...whl`; `uv pip check`; CLI/manual checks | built `toolcase_codescope_adapter-0.1.0-py3-none-any.whl` and `.tar.gz`; clean venv installs, `pip check` OK; `ToolCase`-entry count 15, `PLUGIN_API_VERSION` 1; no runtime `Requires-Dist`; `status` exit 0 with `CODESCOPE_NOT_INSTALLED`/`TOOLCASE_NOT_INSTALLED` issues; installed `analyze` exits 2 with structured `CODESCOPE_NOT_INSTALLED` |
| sdist install | `uv venv`; `uv pip install toolcase_codescope_adapter-0.1.0.tar.gz` | installed, CLI `--version` OK; sdist includes docs, benchmarks, tests, CHANGELOG, CONTRIBUTING, SECURITY via `MANIFEST.in` |
| Wheel/sdist build after follow-up | `uv build --out-dir .../adapter_dist_final2`; clean Python 3.11 venv installs of wheel (`clean_venv_final3`) and sdist (`clean_venv_sdist_final3`) | exit 0; `METADATA` contains `License-Expression: MIT` and `License-File: LICENSE`; LICENSE present in wheel (`dist-info/licenses/LICENSE`) and sdist; both installed CLIs print `toolcase-codescope-adapter 0.1.0`; `uv pip check` on wheel environment OK; installed CLI with `--allow-write-operation suppress_add` on `baseline-save` exits 2 with `WRITE_NOT_PERMITTED`; `--allow-write-operation analyze` on `status` exits 2 with `INVALID_ARGUMENT` and a read-only explanation |
| Adapter plugin probe with ToolCase | fake dist-info `probe_cs/ep` + `PYTHONPATH=toolcase;adapter/src` | 12 read-only / 3 write specs; `allow_write_tools=["codescope_baseline_save"]` exposes 55 tools total (42 built-in read-only + 12 plugin read-only + 1 named write), appends `--allow-write` only to that write spec; `TOOLCASE_TRUSTED_PLUGINS=someone_else` yields 0 plugins, 0 entries and `PLUGIN_NOT_TRUSTED` for `codescope` |
| Workflow YAML parse | PyYAML `safe_load(.github/workflows/ci.yml)` | parsed |
| Benchmark run | CodeScope venv `python benchmarks/bench.py --runs 3 --files 12 --workdir ...` | exit 0; report captured in `benchmarks/RESULTS.md` |

CodeScope's own test suite was run earlier in the session (`pytest -q -x`,
exit 0) before adapter changes; CodeScope was not modified.

## 6. Benchmark (synthetic, deterministic)

12 Python modules (15 files, 16,825 bytes); median of 3 runs; Python 3.11.15 /
Windows; CodeScope 2.3.0.post21; tokens = `chars/4` estimate, not a tokenizer.

| Path | Median ms | Est. tokens | Returned / total findings |
| --- | ---: | ---: | ---: |
| CodeScope `analyze` raw JSON | 40.7 | 15,432 | – / – |
| Adapter `analyze` summary | 43.3 | 1,160 | 0 / 137 |
| Adapter `analyze` findings limit 20 | 41.2 | 2,538 | 20 / 137 |
| Adapter `health` | 1.5 | 282 | – / – |
| Adapter `status` | 1.9 | 639 | – / – |

Summary mode reduced payload size by 92.5% versus raw CodeScope JSON with
about 2.6 ms median overhead.

## 7. Release gate

**NOT RELEASE-READY** as a production/stable release at the time of writing:
the package is explicitly alpha, has had no external audit or PyPI publish, no
real third-party AI agent has driven it through ToolCase MCP, and CodeScope's
own redaction leak remains unfixed outside the adapter containment. Since the
initial report, the repositories were pushed, adapter CI run `50498253970`
passed all jobs (including real CodeScope and ToolCase integration tests), the
ToolCase CI run on the release commit passed, and the adapter was published as
an alpha GitHub release `v0.1.0` (wheel + sdist). Those steps remove the
"never pushed / CI never ran" blockers but do not make it production-ready.
The four follow-up productisation points (trusted-plugin allowlist, central
plugin JSON limits, per-write-operation permission, adapter changelog
correction) and explicit PEP 639 MIT license metadata remain implemented and
validated locally and in CI.

## 8. Pending actions

Completed on 2026-12-19: pushed `SmokerGreenOG/ToolCase` and created/pushed
`SmokerGreenOG/toolcase-codescope-adapter`; GitHub Actions passed for both
projects; alpha GitHub releases were published. Still pending: PyPI publication
(requires explicit approval and trusted-publishing setup; workflows contain no
publish step), external security review, fixing CodeScope's own redaction leak
outside the adapter containment, and testing with a real third-party MCP agent.
