# Architecture

Short map of how `toolcase-codescope-adapter` (0.1.0 alpha) is put together.
See [RESULT_SCHEMA.md](RESULT_SCHEMA.md) for the JSON contract and
[../README.md](../README.md) for usage.

## Position in the system

```
ToolCase (optional)  --entry point toolcase.tools-->  toolcase_entry.py
                                                             |
CLI user  --python -m toolcase_codescope_adapter-->        cli.py
                                                             |
                                                         engine.py  --calls-->  sabine_codescope (public API)
                                                             |  ^
                                                   summarize.py / envelopes.py
                                                             |
                                                       envelope + exit code
```

The adapter is a translation layer. It receives an operation name and
parameters, validates them against the catalogue, calls CodeScope's public
Python functions, normalises and trims what comes back, and wraps it in the
`toolcase.codescope.result/v1` envelope. Nothing in the adapter performs
analysis itself.

## Module map

All modules live in `src/toolcase_codescope_adapter/`. Standard library only.

| Module | Responsibility |
|--------|----------------|
| `__init__.py` | Package constants: `__version__` (`0.1.0`), `ADAPTER_NAME`, `AUTHOR`, `RESULT_SCHEMA` (`toolcase.codescope.result/v1`). |
| `__main__.py` | `python -m toolcase_codescope_adapter` entry point; calls `cli.main()` and exits with its code. |
| `errors.py` | Exception hierarchy (`AdapterError` and subclasses), stable error codes (`ADAPTER_ERROR`, `INVALID_ARGUMENT`, `WRITE_NOT_PERMITTED`, `ANALYSIS_INCOMPLETE`, ...) and exit codes (`EXIT_OK = 0`, `EXIT_ERROR = 2`, `EXIT_INCOMPLETE = 3`). `AdapterError` carries `message`, `code`, `details`, `exit_code`. |
| `versions.py` | Dependency-free version parsing/comparison for plain `X.Y.Z` and `X.Y.Z.postN` strings (`parse_version`, `compare_versions`, `version_at_least`); anything else returns `None` instead of being guessed at. |
| `detect.py` | Read-only runtime detection of Sabine CodeScope and ToolCase. Constants (`MIN_CODESCOPE_VERSION = 2.3.0`, `MIN_TOOLCASE_VERSION = 5.6.0`, `PLUGIN_API_VERSION = 1`, entry point group/module names), `CODESCOPE_SYMBOLS` (short keys → dotted public API paths), `CAPABILITY_REQUIREMENTS` (capability → short keys), cached `detect(refresh=False)` returning `Detection(toolcase, codescope, capabilities, compatible, issues, plugin_api_version_seen)`. |
| `paths.py` | Target and filter validation: `resolve_target` (exists, directory, not filesystem/drive root, not home directory, inside allowed roots), `resolve_allowed_roots` (env `TOOLCASE_CODESCOPE_ALLOWED_ROOTS`), `is_within` / `normalize_for_compare`, `normalize_relative`, `ensure_write_within` (refuses files outside the project and symlinks/junctions resolving outside it), file-filter validation rules. |
| `locking.py` | Per-user cache directory resolution (`TOOLCASE_CODESCOPE_CACHE_DIR` or platform default), `project_lock_key` (SHA-256 of the normalised project path), `project_write_lock(project_root, timeout=15.0)` context manager using `msvcrt.locking` on Windows and `fcntl.flock` elsewhere, plus an in-process thread lock. Raises `LockTimeout`. |
| `operations.py` | **Single source of truth** for the 15 operations: frozen `Operation` dataclass (`name`, `title`, `description`, `params`, `requires`, `read_only`, `risk`, `needs_approval`, `timeout`, `kind`, `category`, `tags`), parameter-schema helpers, `OPERATIONS`, `OPERATIONS_BY_NAME`, `get_operation`, `validate_params` (unknown keys, required params, type/enum/min/max checks, defaults). Also defines `SEVERITIES`, `DETAILS`, `CATEGORIES`, `REPORT_FORMATS`. |
| `summarize.py` | Normalisation and compaction: finding builders per source (security, dead code, complexity, circular dependencies, delta), `_GRADE_TO_SEVERITY` mapping and `severity_slug`, `clean_text`, `make_finding`, `_attach_raw` (`detail=full`), `_security_raw`/`_DELTA_RAW_KEYS` structural-field whitelists that keep engine security free-text out of output, `file_matches`/`filter_findings`/`sort_findings`, compact summaries (`summary_files`, `summary_health`, `summary_security`, `summary_dead_code`, `summary_complexity`, `summary_dependencies`, `summary_git`, `summary_delta`, `summary_inventory`, `inventory_full`), and `estimate_tokens` (`chars/4`). |
| `envelopes.py` | Envelope assembly only: `STATUS_OK`/`STATUS_FINDINGS`/`STATUS_ERROR`, `build_envelope(...)`, `error_object(code, message, details)`. |
| `engine.py` | Operation execution. `execute(operation_name, params, *, allow_write=False, allowed_write_operations=None, allowed_roots=None) -> (envelope, exit_code)` validates the operation and parameters, normalises and validates per-operation write grants, enforces the write gate, checks required capabilities, dispatches to `_HANDLERS[operation.name]`, and assembles the envelope with meta and token estimate. Handlers: `_handle_status`, `_handle_analyze`, `_handle_health`, `_handle_security`, `_handle_dead_code`, `_handle_complexity`, `_handle_deps`, `_handle_git_churn`, `_handle_inventory`, `_handle_baseline`, `_handle_suppressions`, `_handle_report`, `_handle_baseline_save`, `_handle_suppress_add`, `_handle_suppress_remove`. Internal helpers load CodeScope lazily (`load_codescope`), build scan policies (`_build_policy`), call `analyze` and classify the result (`_call_analyze`, `_analyze_error`, `_outcome_from_analysis`). Handlers return an internal `Outcome` dataclass; `execute` turns it into the envelope. Expected failures raise `AdapterError` subclasses and are converted into error envelopes; unexpected exceptions become `ANALYSIS_FAILED`. `execute` never raises for expected failures. |
| `cli.py` | `argparse` front end generated from `OPERATIONS`: global flags `--json`, `--allow-write`, repeatable `--allow-write-operation NAME`, repeatable `--allow-root PATH` accepted before or after the operation, `--version`, one subparser per operation named with hyphens plus the underscore name as alias (`operation.name.replace("_", "-")` and `operation.name`), parameters as `--kebab-case` flags with `p_` destinations. `main()` normalises the chosen name to underscores, builds params, calls `engine.execute`, renders either the JSON envelope (pretty-printed, `ensure_ascii=False`) or a short human summary (`render_human`), and returns the exit code (130 on Ctrl+C). Argparse usage errors exit 2 without an envelope. |
| `toolcase_entry.py` | ToolCase plugin surface and subprocess runner. `PLUGIN_API_VERSION = 1`; `tool_entries()` builds one registry entry per operation (`name` = `codescope_<operation>`, description, category `CodeScope`, risk, `read_only`, `needs_approval`, tags, `timeout = operation.timeout + 30`, `params`); `build_command(tool_name, arguments)` returns `[script_path, "--tool", tool_name, "--json-args", json]`; `to_toolcase_envelope(tool, adapter_envelope, exit_code)` translates to `toolcase.result/v1`; `main(argv)` is the `--tool ... --json-args ... [--allow-write]` runner that executes the engine and prints one compact JSON line. |

## Data flow (read path)

1. **Entry.** `cli.main()` parses argv into an operation name and a parameter
   dict, then calls `engine.execute(name, params, allow_write=..., allowed_roots=...)`.
   In plugin mode, `toolcase_entry.main()` does the same from `--tool` and
   `--json-args` and then translates the returned envelope with
   `to_toolcase_envelope()`.
2. **Validation.** `engine.execute` looks up the operation
   (`operations.get_operation`), validates the parameters
   (`operations.validate_params`), and checks the write gate
   (`read_only=False` requires `allow_write=True`).
3. **Capability check.** `detect.detect()` (cached; `status` refreshes it)
   reports which CodeScope capabilities exist. For every operation except
   `status`, missing capabilities for `operation.requires` raise
   `CODESCOPE_INCOMPATIBLE`; missing CodeScope is reported by the handler as
   `CODESCOPE_NOT_INSTALLED` via `load_codescope()`.
4. **Handler.** `_HANDLERS[name](operation, args, allowed_roots)` resolves and
   validates the target (`paths.resolve_target`), loads CodeScope lazily, builds
   a `ScanPolicy` (`_build_policy`), calls CodeScope's public API (for full
   scans: `analyze` via `_call_analyze`), and checks the engine result
   (`_analyze_error` classifies failed/partial/timed-out/cancelled scans into
   `ANALYSIS_FAILED` / `ANALYSIS_INCOMPLETE`). `_outcome_from_analysis` maps the
   engine sections to normalised findings and compact summaries.
5. **Normalisation.** `summarize.py` converts engine records into the fixed
   finding shape, maps severities, applies `file` / `min_severity` / `category`
   filters, sorts deterministically, attaches `raw` only for `detail=full`,
   and truncates to `limit`. Handlers return an `Outcome(data, findings,
   findings_total, truncated, extra_meta, error, target)`.
6. **Envelope.** `execute` derives `status` (`error`, or `findings` when
   `findings_total > 0`, else `ok`), builds `meta` (`adapter_version`,
   `codescope_version`, `duration_ms`, `findings_total`, `findings_returned`,
   `truncated`, `tokens_estimate`, `token_method`, `error_code` on errors, plus
   handler `extra_meta`), and calls `envelopes.build_envelope`. It returns
   `(envelope, exit_code)`.
7. **Output.** The CLI prints JSON or human text and exits with the code; the
   ToolCase runner prints the translated `toolcase.result/v1` line and exits
   with the same code.

## Write path (lock + verification)

Only `baseline_save`, `suppress_add` and `suppress_remove` write, and only
after `execute` accepted `allow_write=True`. In each handler:

1. `resolve_target` validates the project directory (same rules as analysis);
   capability check already ran in `execute`.
2. `paths.ensure_write_within(root, root / <file>)` verifies the target file
   path stays inside the project root and that an existing symlink does not
   point outside it (`UNSAFE_TARGET` otherwise).
3. `locking.project_write_lock(root)` takes the per-project advisory lock in
   the per-user cache directory (waits up to 15 s, then `LOCK_TIMEOUT`).
4. Inside the lock, CodeScope's public write API is called:
   - `baseline_save`: runs a full `analyze` (git off, security on, reports off)
     under the lock, refuses to write if the scan failed or was incomplete,
     calls `baseline.save_baseline(str(root), result)`, checks the returned
     path is inside the project and the file exists, then reads it back with
     `baseline.load_baseline` and reports `findings_recorded`;
   - `suppress_add`: loads current suppressions (`load_suppressions`), calls
     `suppression.add_suppression`, reloads and verifies the fingerprint is now
     present, reports `active` count;
   - `suppress_remove`: loads current suppressions, calls
     `remove_suppression` only if the fingerprint existed, reloads and verifies
     it is gone, reports `removed` / `existed` / `active`.
5. Any CodeScope exception on write becomes `WRITE_FAILED`; verification
   failures also become `WRITE_FAILED`. `meta.saved` records the outcome.

## Detection and compatibility logic

- `detect()` keeps component status objects for ToolCase and CodeScope:
  distribution name, installed/importable flags, module API version
  (`sabine_codescope.version()`) vs distribution metadata version
  (`importlib.metadata`) vs ToolCase `manifest.json`, `version_source`,
  location, per-symbol availability (`api`), plugin API version, and
  per-component issue strings.
- CodeScope version preference: module API first; when it differs from dist
  metadata a `CODESCOPE_DETECTION_NOTE` issue is recorded (editable installs
  can have lagging dist-info). Versions are compared with `versions.version_at_least`
  against `MIN_CODESCOPE_VERSION`; unparseable versions are an error, not a
  guess.
- Capabilities: `analysis` (analyze + version + policy), `health`, `security`,
  `dead_code`, `complexity`, `dependencies`, `git_churn`, `inventory`,
  `baseline`, `regression`, `fingerprints`, `suppressions`, `reports`,
  `incremental_cache`. `Detection.compatible` is true when `analysis` is
  available.
- Integration mode: `toolcase-plugin` when ToolCase exposes
  `toolcase_core.plugins.PLUGIN_API_VERSION >= 1` and CodeScope is compatible;
  `toolcase-plugin-degraded` when the plugin layer exists but CodeScope is
  missing/incompatible; `standalone-cli` when ToolCase's plugin layer is absent.
- Detection is cached per process (`lru_cache`); `status` calls
  `detect(refresh=True)`. All probes are read-only and wrapped in
  try/except — a broken install yields issues, never a crash.

## Non-goals

- **No engine reimplementation.** No detection, scoring, fingerprinting or
  reporting logic lives in the adapter; it calls CodeScope's public API and
  never copies CodeScope source.
- **No merging of projects.** ToolCase, CodeScope and the adapter are three
  independent packages; none depends on another at install time, and the
  adapter does not vendor, bundle or merge their code.
- **No AI provider, no network, no telemetry.** The adapter is model-agnostic
  and fully local; it sends nothing anywhere and installs nothing.
- **No automatic dependency management.** CodeScope and ToolCase are installed
  (or not) by the user; the adapter only detects them.
- **No general-purpose security scanner.** The security operation exposes
  CodeScope's pattern-based scan; the adapter adds no rules of its own.
- **Not a sandbox.** Write scope is limited to two CodeScope files at the
  project root and validated, but the adapter runs with the invoking user's
  privileges; see [../SECURITY.md](../SECURITY.md) for the boundaries and
  known limitations.
