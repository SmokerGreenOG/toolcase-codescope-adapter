# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added

- Test suite under `tests/` (`tests/test_versions.py`, `tests/test_operations.py`,
  `tests/test_paths_locking.py`, `tests/test_summarize.py`,
  `tests/test_envelopes_detect.py`, `tests/test_cli.py`,
  `tests/test_toolcase_contract.py`, `tests/test_integration_codescope.py`,
  `tests/test_integration_toolcase.py`): unit tests runnable without CodeScope,
  integration tests against a real CodeScope installation, and real ToolCase
  plugin/MCP integration tests that skip automatically when CodeScope or the
  installed adapter distribution is unavailable.
- GitHub Actions workflow `.github/workflows/ci.yml` for unit tests on Linux
  and Windows across Python 3.11-3.13, integration tests against pinned
  CodeScope 2.3.0.post21 and ToolCase 5.7.0, and wheel/sdist build with
  twine check and clean-venv smoke install. The workflow passed on 2026-12-19
  (run `50498253970`).
- Reproducible benchmark `benchmarks/bench.py` with documentation and a
  captured run (`benchmarks/RESULTS.md`).
- Adapter CLI and engine per-write-operation permission:
  `--allow-write-operation NAME` (repeatable, hyphen or underscore, accepted
  before or after the operation) and
  `engine.execute(..., allowed_write_operations=[...])` permit only the named
  write operation(s) while `--allow-write` remains the all-write permission.
  Read-only or unknown names fail with `INVALID_ARGUMENT`; tests cover a
  permitted write, a denied different write, and rejected names.
- Documentation for ToolCase's per-write-operation permission
  (`--allow-write-tool codescope_<write_operation>`), trusted plugin allowlist
  (`TOOLCASE_TRUSTED_PLUGINS`) and central MCP output limits for plugin JSON
  envelopes. Adapter MIT license metadata and the `LICENSE` file are present
  in the repository and in the built sdist/wheel.

### Changed

- Packaging metadata uses the PEP 639 SPDX form (`license = "MIT"`,
  `license-files = ["LICENSE"]`, `setuptools>=77`) and drops the deprecated
  license classifier; `LICENSE` is included in both the wheel
  (`dist-info/licenses/LICENSE`) and the sdist. All three projects remain MIT
  licensed.
- Documentation updated with actual local test results (unit: 69 passed,
  1 symlink-permission skip; full suite with CodeScope 2.3.0.post21 and
  ToolCase 5.7.0: 80 passed, 1 skipped) and the benchmark methodology. The
  GitHub Actions CI workflow passed (run `50498253970`).

## [0.1.0] - 2026-12-19

First documented alpha release. Not published on PyPI.

### Added

- Python package `toolcase-codescope-adapter` (src layout, `setuptools`,
  Python >= 3.11) with **zero runtime dependencies**; ToolCase and Sabine
  CodeScope are optional, separately installed and detected at runtime.
- Result envelope schema `toolcase.codescope.result/v1`
  (`envelopes.py`): `schema`, `adapter`, `operation`, `status`
  (`ok` | `findings` | `error`), `target`, `findings`, `data`, `error`, `meta`.
- 15 operations in a single catalogue (`operations.py`) that drives the CLI
  parser, tool metadata and parameter validation: `status`, `analyze`,
  `health`, `security`, `dead_code`, `complexity`, `deps`, `git_churn`,
  `inventory`, `baseline`, `suppressions`, `report` (read-only) and
  `baseline_save`, `suppress_add`, `suppress_remove` (write).
- Normalised finding shape and deterministic filtering/sorting
  (`summarize.py`): severity mapping to `info`/`low`/`medium`/`high`, `file`
  substring/glob filter, `min_severity`, `category`, `limit` (1..200, default
  20), detail levels `summary`/`findings`/`full`, and a `chars/4` token
  estimate in `meta.tokens_estimate`.
- CLI `toolcase-codescope-adapter` (`python -m toolcase_codescope_adapter`):
  `--json`, `--allow-write`, repeatable `--allow-root PATH`, `--version`,
  hyphenated subcommand names (`dead-code`, `baseline-save`, `suppress-add`,
  `suppress-remove`, `git-churn`), human summary output or JSON envelope on
  stdout.
- Stable error codes and exit codes (`errors.py`): exit `0` (ok/findings), `2`
  (error), `3` (incomplete analysis); codes `ADAPTER_ERROR`, `INVALID_ARGUMENT`,
  `INVALID_TARGET`, `TARGET_NOT_FOUND`, `TARGET_NOT_DIRECTORY`,
  `UNSAFE_TARGET`, `OUTSIDE_ALLOWED_ROOTS`, `WRITE_NOT_PERMITTED`,
  `WRITE_FAILED`, `LOCK_TIMEOUT`, `CODESCOPE_NOT_INSTALLED`,
  `CODESCOPE_INCOMPATIBLE`, `ANALYSIS_FAILED`, `ANALYSIS_INCOMPLETE`.
- Read-only runtime detection (`detect.py`) of CodeScope and ToolCase:
  importability, module API version preferred over distribution metadata,
  public-symbol probing, 14 capabilities, minimum versions CodeScope `2.3.0`,
  ToolCase `5.6.0`, plugin API version `1`, cached per process with
  `detect(refresh=True)`; `status` reports component state, capabilities,
  integration mode (`standalone-cli`, `toolcase-plugin`,
  `toolcase-plugin-degraded`) and diagnostic issues.
- Target validation (`paths.py`): existing directory, not a filesystem/drive
  root, not the user's home directory itself; optional allowed roots via
  `TOOLCASE_CODESCOPE_ALLOWED_ROOTS` or `--allow-root`; project-relative file
  filter validation.
- Write path safeguards: `--allow-write` gate, project-containment check
  (`ensure_write_within`) including symlink resolution, per-project advisory
  lock in the per-user cache directory (`TOOLCASE_CODESCOPE_CACHE_DIR`;
  `msvcrt.locking` / `fcntl.flock`; 15 s timeout → `LOCK_TIMEOUT`), and
  read-back verification through CodeScope for baseline and suppression writes.
- ToolCase integration entry point group `toolcase.tools`
  (`codescope = toolcase_codescope_adapter.toolcase_entry`): exposes
  `PLUGIN_API_VERSION = 1`, `tool_entries()` (15 tools named
  `codescope_<operation>`, 12 read-only by default, 3 write tools gated by
  ToolCase `--allow-write`) and `build_command()`; the subprocess runner
  translates the adapter envelope into `toolcase.result/v1` and prints one JSON
  line.
- Documentation set: `README.md`, `SECURITY.md`, `CONTRIBUTING.md`,
  `CHANGELOG.md`, `docs/RESULT_SCHEMA.md`, `docs/ARCHITECTURE.md`.

### Security

- Analysis operations are read-only and lock-free; writes are limited to
  `.codescope-baseline.json` and `.codescope-suppressions.yaml` at the project
  root and require explicit write permission at both the ToolCase and adapter
  levels.
- Writes through a symlink or directory link (including Windows junctions) that
  resolves outside the project are refused with `UNSAFE_TARGET`.
- Lock files live in the per-user adapter cache directory, never inside the
  analysed project.
- No network access, no telemetry, no credentials, no shell execution, no
  automatic installation or downloads; error messages carry no secrets and
  CodeScope's own redaction is preserved.

### Notes

- **Alpha status.** This is version `0.1.0`; the package is not
  production-ready, has not been independently audited and is not published on
  PyPI. It is published as a GitHub release (`v0.1.0`, wheel + sdist).
- Installation is from a checkout (`python -m pip install .`), the tagged
  GitHub release wheel, or `git+https://github.com/SmokerGreenOG/toolcase-codescope-adapter.git@v0.1.0`
  (`uv pip install` works the same way). Sabine CodeScope (>= 2.3.0) and
  ToolCase (>= 5.6.0, optional) must be installed separately by the user; the
  adapter installs nothing itself.
- The test suite lives under `tests/` in this repository (unit tests runnable
  without CodeScope, optional CodeScope integration tests and real ToolCase
  plugin/MCP integration tests); see the `[Unreleased]` section above and
  `CONTRIBUTING.md` for commands and recorded local results. CI passed on
  GitHub Actions (run `50498253970`).
- `meta.tokens_estimate` is a heuristic (`chars/4`), not a tokenizer count.
- CodeScope's security scan is a lightweight pattern scanner; the adapter adds
  no detection logic of its own.
