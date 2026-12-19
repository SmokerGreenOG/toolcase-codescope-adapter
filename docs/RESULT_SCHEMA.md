# Result schema — `toolcase.codescope.result/v1`

Every adapter operation (CLI `--json`, `engine.execute()`, and the ToolCase
plugin runner before translation) returns the same envelope. This document is
the field reference. It describes adapter version `0.1.0` (alpha).

The JSON contract is additive-friendly but versioned: consumers should branch
on `schema`, `status`, `error.code` and `meta.*` rather than on message text.

## 1. Envelope fields

```json
{
  "schema": "toolcase.codescope.result/v1",
  "adapter": {"name": "toolcase-codescope-adapter", "version": "0.1.0"},
  "operation": "analyze",
  "status": "ok | findings | error",
  "target": "D:\\Projects\\demo",
  "findings": [],
  "data": {},
  "error": null,
  "meta": {}
}
```

| Field | Type | Presence | Description |
|-------|------|----------|-------------|
| `schema` | string | always | `"toolcase.codescope.result/v1"` |
| `adapter` | object | always | `{"name": "toolcase-codescope-adapter", "version": "0.1.0"}` |
| `operation` | string | always | canonical operation name with underscores, e.g. `dead_code`, `baseline_save` |
| `status` | string | always | `ok`, `findings` or `error` (see §2) |
| `target` | string | when a target was supplied | resolved absolute project path; if validation failed before resolution, the raw target string is echoed (only after basic sanity checks: non-empty, no NUL, length <= 1024) |
| `findings` | array | always | normalised findings (see §4); `[]` when `detail=summary`, when nothing was found, or on error |
| `data` | object | always | operation-specific payload (see §6); `{}` on errors raised before a handler produced data |
| `error` | object \| null | always | `null` on success, otherwise `{"code", "message", "details"}` (see §7) |
| `meta` | object | always | run metadata and token estimate (see §3) |

`operation` is the canonical name with underscores even when the CLI subcommand
used hyphens or underscores: `dead-code` and `dead_code` both yield
`"operation": "dead_code"`.

## 2. Status values and exit codes

| `status` | Meaning | CLI exit code |
|----------|---------|---------------|
| `ok` | operation succeeded, filtered result contains no findings | `0` |
| `findings` | operation succeeded, filtered result contains ≥ 1 finding (`meta.findings_total > 0`) | `0` |
| `error` | failure, including an incomplete analysis | `2`, or `3` for `ANALYSIS_INCOMPLETE` |

Notes:

- `status` reflects **filtered** findings. If `detail=summary`, findings are
  counted (`meta.findings_total`) but not returned: `status` is `findings`,
  `findings` is `[]`, and `meta.truncated` is `true`.
- An error envelope can still carry partial `data` and `meta.findings_total > 0`
  when a scan ran but reported itself as incomplete or failed
  (`ANALYSIS_INCOMPLETE`, `ANALYSIS_FAILED`). `error` is then non-null and the
  exit code is `2` or `3`.
- `meta.error_code` duplicates `error.code` when present.
- Interrupting the CLI (Ctrl+C) exits `130` without an envelope.

## 3. `meta` fields

Common to every envelope:

| Key | Type | Description |
|-----|------|-------------|
| `adapter_version` | string | adapter version, e.g. `"0.1.0"` |
| `codescope_version` | string \| null | detected CodeScope version (module API preferred), `null` if not detected |
| `duration_ms` | integer | wall time of the operation in milliseconds |
| `findings_total` | integer | number of findings after filtering, before `limit` truncation |
| `findings_returned` | integer | length of the `findings` array |
| `truncated` | boolean | `true` when `findings_total > findings_returned` (or the handler capped a list) |
| `tokens_estimate` | integer | heuristic size of `{"data": data, "findings": findings}`: `max(1, chars // 4)`; `1` on early errors |
| `token_method` | string | always `"chars/4"` |
| `error_code` | string | only present when `status == "error"`; equals `error.code` |

Operation-specific keys (present depending on the operation and outcome):

| Key | Operations | Description |
|-----|-----------|-------------|
| `detail` | all except `status` errors | effective detail level (`summary`, `findings`, `full`); `status`, `health`, `suppressions`, `report` fix their own value |
| `scan_status` | `analyze`, `complexity`, `deps`, `baseline`, `report` (when a scan result exists) | CodeScope's engine status string, e.g. `"complete"` |
| `filters` | `analyze`, `security`, `dead_code`, `inventory`, `baseline`, `suppressions` | `{"file": ..., "min_severity": ..., "category": ...}` (keys present vary per operation; unused ones are `null`) |
| `git_requested` | `analyze` | whether git churn was requested (`skip_git` false) |
| `git_ran` | `analyze` | whether git churn actually ran (requested and a `.git` directory exists) |
| `git_note` | `analyze` | present when git was requested but skipped, e.g. `"not a git repository; git churn skipped"` |
| `days` | `git_churn` | analysed history window in days |
| `report_format` | `report` | `markdown`, `sarif`, `terminal` or `json` |
| `saved` | `baseline_save`, `suppress_add`, `suppress_remove` | `true` when the write was verified (for `suppress_remove`: `true` only when a suppression was actually removed) |

## 4. Normalised finding shape

```json
{
  "category": "dead_code",
  "type": "function",
  "rule": "unused_function",
  "file": "app.py",
  "line": 21,
  "severity": "low",
  "confidence": 0.5,
  "fingerprint": "bb823a7d66dacd23",
  "message": "unused function 'unused_fn' (possibly_unused)"
}
```

| Field | Type | Description |
|-------|------|-------------|
| `category` | string | one of `security`, `dead_code`, `complexity`, `dependencies`, `delta`, `git`, `health` |
| `type` | string | adapter-level finding kind: `secret`, `unsafe_pattern`, `function`, `class`, `import`, `complex_callable`, `circular_dependency`, or the delta entry's `type` (for `delta` findings) |
| `rule` | string | rule/rule-id: `unused_function`, `unused_class`, `unused_import`, `complexity`, `circular_dependency`, CodeScope's `rule_id` for security items, or the delta entry type |
| `file` | string | project-relative path with forward slashes (`""` when the finding has no file, e.g. a dependency cycle) |
| `line` | integer \| null | 1-based line number when available |
| `severity` | string | `info`, `low`, `medium` or `high` (see §5) |
| `confidence` | number \| null | engine confidence 0..1 when provided |
| `fingerprint` | string \| null | stable fingerprint when the engine provides one; used by `suppress_add` / `suppress_remove` |
| `message` | string | compact, whitespace-collapsed adapter message capped at 200 characters (security messages are generic and contain no snippet or secret hint) |
| `raw` | object | only at `detail=full`: the engine's original record for this finding (or a minimal reconstruction when the raw record is not available, e.g. `{"cycle": "..."}` for circular dependencies). For security and delta findings `raw` is restricted to whitelisted structural fields; engine free-text fields (`context`, `message`, `redacted_hint`) are never included. |

Finding sources by operation:

| Category | Produced by | Source in CodeScope result |
|----------|-------------|----------------------------|
| `security` (`secret`) | `analyze`, `security` | `security.secrets[]`; generic message, value hash kept in `raw` at `detail=full` |
| `security` (`unsafe_pattern`) | `analyze`, `security` | `security.unsafe_patterns[]` |
| `dead_code` (`function`, `class`, `import`) | `analyze`, `dead_code` | `dead_code.functions[]`, `.classes[]`, `.imports[]` |
| `complexity` (`complex_callable`) | `analyze`, `complexity` | `complexity.complex_callables[]` and `complexity.largest_files[].callables[]` (deduplicated by file, line, name) |
| `dependencies` (`circular_dependency`) | `analyze`, `deps` | `dependencies_graph.circular[]`; fingerprint (when available) from `fingerprint.circular_dep_fingerprint(cycle)` |
| `delta` | `baseline` | `delta.new[]` (returned in `findings`); `delta.resolved[]` (returned in `data.resolved_findings`) |

## 5. Severity mapping

Adapter severities are ordered `info < low < medium < high`. CodeScope grade
strings are mapped as follows (`summarize.py`):

| CodeScope value | Adapter severity |
|-----------------|------------------|
| `informational`, `info` | `info` |
| `low` | `low` |
| `moderate`, `medium`, `warning` | `medium` |
| `high`, `very_high`, `extreme`, `critical`, `error` | `high` |
| anything else | operation default (see below) |

Values already equal to `info` / `low` / `medium` / `high` are kept as-is.
Operation defaults and fixed severities:

| Finding kind | Severity rule |
|--------------|---------------|
| security secret | always `high` (CodeScope secret findings carry no severity field) |
| security unsafe pattern | engine severity mapped; default `medium` when absent/unknown |
| dead-code function, class | `low` |
| dead-code import | `info` |
| complexity callable | mapped from the engine's grade; default `low` |
| circular dependency | `medium` |
| delta (new / resolved) | `medium` |

## 6. Filtering, ordering and truncation

- **`file`**: case-insensitive match against the project-relative finding path.
  If the value contains `*`, `?` or `[` it is applied as a glob
  (`fnmatchcase`); otherwise as a substring match. Must be relative, no NUL, no
  `..` segments, max 256 characters, otherwise `INVALID_ARGUMENT`.
- **`min_severity`**: keeps findings with rank ≥ the given severity.
- **`category`** (`analyze` only, repeatable): restricts both `data` sections
  and findings to the listed categories.
- **Ordering**: severity high→low, then category order
  `security, dead_code, complexity, dependencies, delta, git, health`, then
  `file`, `line` (null as 0), `rule`, `fingerprint`, `message`. Deterministic
  for identical inputs.
- **`limit`**: 1..200, default 20. Caps `findings` and the list fields inside
  `data` (e.g. `top_callables`/`largest_files` in complexity summaries,
  `orphans`/`most_depended`, `hot_files`, inventory `largest_files` and
  `skipped_detail`, suppression list, `resolved_findings`).
  `meta.findings_total` and `meta.truncated` always describe the findings list
  before/after the cap.

## 7. Error object and error codes

```json
"error": {"code": "TARGET_NOT_FOUND", "message": "target does not exist: does-not-exist", "details": {}}
```

`message` is short English text and never contains secrets. `details` is an
object that may carry `issues` (detection diagnostics), `allowed_roots`,
`target`, `missing_capabilities`, `codescope_version`, `minimum_version`,
`engine_status`, `lock_file`, etc., depending on the error.

| Error code | Exit code | Raised when |
|------------|-----------|-------------|
| `ADAPTER_ERROR` | 2 | base class / generic adapter failure |
| `INVALID_ARGUMENT` | 2 | unknown operation or parameter, wrong type, value outside `enum`/`minimum`/`maximum`, missing required parameter, invalid fingerprint or file filter, CodeScope rejected scan policy options |
| `INVALID_TARGET` | 2 | target could not be resolved for another OS-level reason |
| `TARGET_NOT_FOUND` | 2 | target path does not exist |
| `TARGET_NOT_DIRECTORY` | 2 | target is not a directory |
| `UNSAFE_TARGET` | 2 | filesystem/drive root, the user home directory itself, or a write target that resolves outside the project (layout or symlink) |
| `OUTSIDE_ALLOWED_ROOTS` | 2 | target is outside `TOOLCASE_CODESCOPE_ALLOWED_ROOTS` / `--allow-root`; `details` lists `target` and `allowed_roots` |
| `WRITE_NOT_PERMITTED` | 2 | a write operation was requested without `--allow-write`, a matching `--allow-write-operation`, or ToolCase write mode |
| `WRITE_FAILED` | 2 | CodeScope write raised, saved outside the project, file missing after save, or read-back verification failed |
| `LOCK_TIMEOUT` | 2 | per-project write lock not acquired within 15 s; `details.lock_file` names the lock file |
| `CODESCOPE_NOT_INSTALLED` | 2 | `sabine_codescope` is not importable; `details.issues` carries detection issues |
| `CODESCOPE_INCOMPATIBLE` | 2 | CodeScope installed but unimportable, version below `2.3.0`, missing required API symbols, or missing a capability the operation declares |
| `ANALYSIS_FAILED` | 2 | CodeScope raised an exception or returned an unexpected/failed result (including unexpected adapter errors) |
| `ANALYSIS_INCOMPLETE` | **3** | CodeScope finished with `status` `partial`/`timed_out`/`cancelled`, or `success` true with `timed_out`/`cancelled`/`analysis_complete=false` signals; `details.incomplete_signals` or `details.engine_status` / `timed_out` / `cancelled` / `analysis_complete` |

### Detection issue codes

These appear as objects `{"code", "severity", "component", "message"}` in
`data.issues` of the `status` operation (and inside `error.details.issues` for
CodeScope import/compatibility errors). Severities: `error`, `warning`, `info`.

| Issue code | Severity | Meaning |
|------------|----------|---------|
| `CODESCOPE_NOT_INSTALLED` | error | CodeScope not importable in this interpreter |
| `CODESCOPE_IMPORT_FAILED` | error | present but import failed |
| `CODESCOPE_VERSION_UNKNOWN` | error | neither `version()` nor metadata reported a version |
| `CODESCOPE_VERSION_UNRECOGNIZED` | error | version string not a plain `X.Y.Z[.postN]` release |
| `CODESCOPE_TOO_OLD` | error | version below `MIN_CODESCOPE_VERSION` (`2.3.0`) |
| `CODESCOPE_MISSING_API` | error | one of `analyze`, `version`, `wrapper.ScanPolicy` is missing |
| `CODESCOPE_DETECTION_NOTE` | info | informational probe notes, e.g. module version differs from distribution metadata (module version is used) |
| `TOOLCASE_NOT_INSTALLED` | info | ToolCase not importable; standalone CLI still available |
| `TOOLCASE_PLUGIN_API_UNAVAILABLE` | warning | ToolCase importable but without `toolcase_core.plugins` (`PLUGIN_API_VERSION` >= 1) |

## 8. Per-operation `data` payloads

The `data` object is shaped by the adapter from CodeScope's result. Keys can
vary with engine availability and options (e.g. a section is `{"status":
"not_run"}` when skipped, a field is `null` when the engine did not report it).
All list fields are capped by `limit` where noted.

### `status`
No `findings`. `data` is the full detection snapshot:

| Key | Description |
|-----|-------------|
| `adapter` | `{name, version, plugin_api_version: 1, entry_point_group: "toolcase.tools", entry_point_module: "toolcase_codescope_adapter.toolcase_entry"}` |
| `python` | `{version, implementation, platform}` |
| `toolcase`, `codescope` | component status objects: `{name, distribution, installed, importable, version, version_source, distribution_version, location, api: {symbol: bool}, plugin_api_version, issues: [str]}` |
| `capabilities` | `{analysis, health, security, dead_code, complexity, dependencies, git_churn, inventory, baseline, regression, fingerprints, suppressions, reports, incremental_cache}` → bool |
| `compatible` | bool — `true` when the `analysis` capability is available |
| `integration` | `{mode, toolcase_plugin_ready, plugin_api_version_seen, standalone_cli_ready}`; `mode` is `standalone-cli`, `toolcase-plugin` or `toolcase-plugin-degraded` |
| `issues` | list of detection issue objects (see §7) |

### `analyze`
`findings` (when `detail` is `findings`/`full`): security, dead-code,
complexity and circular-dependency findings (per `category` filter).
`data`:

| Key | Shape |
|-----|-------|
| `project` | `{name, files: {total, code_files, documentation, config_files, other}, languages: {language: count}}` |
| `health` | present unless filtered out: `{score, grade, release_ready, analysis_complete, score_coverage, heuristic_score, heuristic_grade, verified_gates: {gate: bool\|null}, breakdown: {scalar: number}}` (`verified_gates`/`breakdown` only when reported) |
| `security` | present unless filtered out: `{total, risk, secrets, unsafe_patterns, placeholders_skipped?, warnings_count?, cache?}` — `secrets` and `unsafe_patterns` are counts; `cache` is a flat dict of scalar cache stats when present; `{"status": "not_run"}` when `skip_security` |
| `dead_code` | present unless filtered out: `{total, functions, classes, imports}` (counts) |
| `complexity` | present unless filtered out: `{files_analyzed, avg_complexity, complex_files, complex_callables, complex_callables_suppressed, top_callables: [{file, name, line, complexity, grade, kind, fingerprint}], largest_files: [{file, loc, complexity, callables}]}`; both lists capped at `min(limit, 10)` |
| `dependencies` | present unless filtered out: `{nodes, edges, circular: [str], circular_suppressed: [str], orphans: [str], most_depended: [{file, imported_by}], import_categories: {name: int}}`; `orphans` and `most_depended` capped at `limit` |
| `git` | present unless filtered out: git summary (see `git_churn`), `{"status": "not_run"}` when `skip_git` or no `.git`, or `null` when the engine returned no git section |
| `delta` | present unless filtered out: `{has_baseline, new, resolved, unchanged}` |
| `scan` | always: `{analysis_complete, timed_out, cancelled, failed_modules: [str], skipped_modules: [str], errors: [str] (max 5), files_changed_during_scan, duration_ms}` |

### `health`
No `findings`. `data`: `project: {name}`, `health`: quick-health summary
`{score, grade, release_ready, analysis_complete, score_coverage,
heuristic_score, heuristic_grade, verified_gates?, breakdown?, files?,
languages?}` (`files`/`languages` are flat dicts of scalar values as reported
by `quick_health`; `analysis_complete` and `score_coverage` are `null` for the
metadata-only quick score).

### `security`
`findings`: security findings. `data`: `project: {name}`, `security`: same
summary shape as in `analyze`.

### `dead_code`
`findings`: dead-code findings (functions, classes, imports). `data`:
`project: {name}`, `dead_code: {total, functions, classes, imports}`.

### `complexity`
Runs a full `analyze` with git/security disabled. `findings`: complexity
findings. `data`: `project: {name}`, `complexity`: same summary shape as in
`analyze` (lists capped at `min(limit, 10)`), `scan`: scan summary.

### `deps`
Runs a full `analyze` with git/security disabled. `findings`: circular
dependency findings. `data`: `project: {name}`, `dependencies`: same summary
shape as in `analyze` (`orphans`/`most_depended` capped at `limit`), `scan`.

### `git_churn`
No `findings`. `data`: `project: {name}`, `git`:

- not a git repository: `{"status": "skipped", "available": false, "reason": "not_a_git_repository"}`;
- success: `{"status": "ok", total_commits, bug_commits, bug_rate, churn_rate, risk_score, risk_level, authors, insertions, deletions, period_days, warnings_count, hot_files: [{file, changes}]}` (`hot_files` capped at `limit`);
- engine reported an error: `{"status": "error", "error": "..."}` or `{"status": "skipped", "error": "not_run"}`.

### `inventory`
No `findings`. `data`: `project: {name}`, `inventory`: `{included, skipped,
total_discovered, total_bytes, languages: {name: count}, truncated, errors,
largest_files: [{file, language, size_bytes}], skipped_detail: [{file, reason}]}`
(lists capped at `limit`). When `detail` is `findings` or `full`, an extra key
`files: [{file, language, ext, size_bytes}]` lists the included files, largest
first, capped at `limit`. With a `file` filter, counts and lists describe only
the matching subset.

### `baseline`
Compares against the saved baseline. `findings`: **new** findings since the
baseline (`delta.new`). `data`: `project: {name}`, `delta: {has_baseline, new,
resolved, unchanged}`, `scan`. When no baseline exists, `note` explains how to
create one. When a baseline exists and `detail` is `findings`/`full`, `data`
also has `resolved_findings: [...]` (normalised, filtered, sorted, capped at
`limit`) and `resolved_total`.

### `suppressions`
No `findings`. `data`: `project: {name}`, `total`, `returned`, `truncated`,
`file: ".codescope-suppressions.yaml"`, `suppressions: [{fingerprint, reason?,
author?, date?, category?, file?, symbol?}]` (sorted by fingerprint, filtered
by `file` against the suppression's `file` field, capped at `limit`).

### `report`
No `findings`. `data`: `project: {name}`, `format`, `report_chars`, `report`
(the full rendered text), `scan`. This is intentionally the largest output; the
adapter does not truncate the report text. When the scan was incomplete or
failed, `data` is `{format, scan}` (plus `report` if the engine still produced
it) and `error` explains why.

### `baseline_save` (write)
No `findings`. On success: `data: {saved: true, file: ".codescope-baseline.json",
findings_recorded: <int>}`. If the scan failed or was incomplete, nothing is
written: `data: {saved: false, file: ".codescope-baseline.json"}` with `error`
set. Requires `--allow-write`.

### `suppress_add` (write)
No `findings`. `data: {added: true, already_existed: <bool>, fingerprint:
<str>, active: <int>, file: ".codescope-suppressions.yaml"}` — `active` is the
number of suppressions in the file after the write, verified by reloading it.
Requires `--allow-write`; `fingerprint` (6–128 chars of hex/`-`/`_`) and
`reason` (max 500 chars) are required; `author`, `category`, `file_path`,
`symbol` are optional metadata.

### `suppress_remove` (write)
No `findings`. `data: {removed: <bool>, existed: <bool>, fingerprint: <str>,
active: <int>, file: ".codescope-suppressions.yaml"}`. Removing a fingerprint
that is not present is not an error: `removed: false, existed: false`.
Requires `--allow-write`.

## 9. Example envelopes

All examples below are real output captured on 2026-12-19 with adapter
`0.1.0`, CodeScope `2.3.0.post21`, Python 3.11 on Windows against a small
fixture project (two Python files, a `pyproject.toml` and a `README.md`). Paths
and line numbers are from that fixture.

### 9.1 Findings (`dead_code`, `detail=findings`, `limit=2`)

```json
{
  "schema": "toolcase.codescope.result/v1",
  "adapter": {"name": "toolcase-codescope-adapter", "version": "0.1.0"},
  "operation": "dead_code",
  "status": "findings",
  "target": "D:\\Hermes\\cache\\scratch\\probe_cs\\demo",
  "findings": [
    {
      "category": "dead_code",
      "type": "function",
      "rule": "unused_function",
      "file": "app.py",
      "line": 21,
      "severity": "low",
      "confidence": 0.5,
      "fingerprint": "bb823a7d66dacd23",
      "message": "unused function 'unused_fn' (possibly_unused)"
    },
    {
      "category": "dead_code",
      "type": "function",
      "rule": "unused_function",
      "file": "helper.py",
      "line": 7,
      "severity": "low",
      "confidence": 0.5,
      "fingerprint": "c21214e6ba674d69",
      "message": "unused function 'never_called' (possibly_unused)"
    }
  ],
  "data": {
    "project": {"name": "demo"},
    "dead_code": {"total": 3, "functions": 2, "classes": 0, "imports": 1}
  },
  "error": null,
  "meta": {
    "adapter_version": "0.1.0",
    "codescope_version": "2.3.0.post21",
    "duration_ms": 43,
    "findings_total": 3,
    "findings_returned": 2,
    "truncated": true,
    "tokens_estimate": 150,
    "token_method": "chars/4",
    "detail": "findings",
    "filters": {"file": null, "min_severity": null, "category": null}
  }
}
```

### 9.2 Summary (`analyze`, default `detail=summary`, elided)

`findings` is `[]`; `status` is still `findings` because `findings_total` is 9
(here: complexity, circular dependency, dead code); `truncated` is `true`.

```json
{
  "schema": "toolcase.codescope.result/v1",
  "adapter": {"name": "toolcase-codescope-adapter", "version": "0.1.0"},
  "operation": "analyze",
  "status": "findings",
  "target": "D:\\Hermes\\cache\\scratch\\probe_cs\\fixture",
  "findings": [],
  "data": {
    "project": {
      "name": "fixture",
      "files": {"total": 4, "code_files": 2, "documentation": 1, "config_files": 1, "other": 0},
      "languages": {"Python": 2, "Markdown": 1, "TOML": 1}
    },
    "health": {"score": 71, "grade": "B", "release_ready": false, "analysis_complete": true, "score_coverage": 0.8, "heuristic_score": 71, "heuristic_grade": "B"},
    "security": {"total": 0, "risk": "LOW", "secrets": 0, "unsafe_patterns": 0, "placeholders_skipped": 2, "cache": {"enabled": false}},
    "dead_code": {"total": 3, "functions": 2, "classes": 0, "imports": 1},
    "git": {"status": "not_run"},
    "delta": {"has_baseline": false, "new": 0, "resolved": 0, "unchanged": 0},
    "scan": {"analysis_complete": true, "timed_out": false, "cancelled": false, "failed_modules": [], "skipped_modules": ["git"], "errors": [], "files_changed_during_scan": 0, "duration_ms": 0}
  },
  "error": null,
  "meta": {
    "adapter_version": "0.1.0",
    "codescope_version": "2.3.0.post21",
    "duration_ms": 39,
    "findings_total": 9,
    "findings_returned": 0,
    "truncated": true,
    "tokens_estimate": 631,
    "token_method": "chars/4",
    "detail": "summary",
    "scan_status": "complete",
    "filters": {"file": null, "min_severity": null, "category": null},
    "git_requested": true,
    "git_ran": false,
    "git_note": "not a git repository; git churn skipped"
  }
}
```

(The real output also contains `complexity`, `dependencies`, `verified_gates`
and `breakdown`; those sections are elided here for brevity.)

### 9.3 Error (`baseline-save` without `--allow-write`)

```json
{
  "schema": "toolcase.codescope.result/v1",
  "adapter": {"name": "toolcase-codescope-adapter", "version": "0.1.0"},
  "operation": "baseline_save",
  "status": "error",
  "target": "D:/Hermes/cache/scratch/probe_cs/demo",
  "findings": [],
  "data": {},
  "error": {
    "code": "WRITE_NOT_PERMITTED",
    "message": "operation 'baseline_save' modifies files in the project and requires explicit write permission (--allow-write or --allow-write-operation on the CLI, or ToolCase write mode)",
    "details": {}
  },
  "meta": {
    "adapter_version": "0.1.0",
    "codescope_version": "2.3.0.post21",
    "duration_ms": 36,
    "findings_total": 0,
    "findings_returned": 0,
    "truncated": false,
    "tokens_estimate": 1,
    "token_method": "chars/4",
    "error_code": "WRITE_NOT_PERMITTED"
  }
}
```

Note that `target` is the raw argument here because the write-permission check
happens before target resolution. Process exit code: `2`.

### 9.4 Write success (`baseline_save` with `--allow-write`)

```json
{
  "schema": "toolcase.codescope.result/v1",
  "adapter": {"name": "toolcase-codescope-adapter", "version": "0.1.0"},
  "operation": "baseline_save",
  "status": "ok",
  "target": "D:\\Hermes\\cache\\scratch\\probe_cs\\demo_w",
  "findings": [],
  "data": {"saved": true, "file": ".codescope-baseline.json", "findings_recorded": 4},
  "error": null,
  "meta": {
    "adapter_version": "0.1.0",
    "codescope_version": "2.3.0.post21",
    "duration_ms": 52,
    "findings_total": 0,
    "findings_returned": 0,
    "truncated": false,
    "tokens_estimate": 25,
    "token_method": "chars/4",
    "saved": true
  }
}
```

## 10. ToolCase runner envelope

When ToolCase executes the plugin runner (`toolcase_entry.py --tool
codescope_<operation> --json-args '<json>' [--allow-write]`), the runner
translates the adapter envelope into ToolCase's `toolcase.result/v1` shape and
prints it as one compact JSON line on stdout. Verified example (status tool,
from source checkout without ToolCase importable):

```json
{"schema":"toolcase.result/v1","tool":"codescope_status","status":"ok","exit_code":0,"summary":"codescope_status: CodeScope 2.3.0.post21, ToolCase not detected, mode standalone-cli","findings":[],"data":{...adapter status data...},"meta":{"adapter_version":"0.1.0","codescope_version":"2.3.0.post21","duration_ms":34,"findings_total":0,"findings_returned":0,"truncated":false,"tokens_estimate":519,"token_method":"chars/4","detail":"summary","findings_source":"adapter","adapter":{"name":"toolcase-codescope-adapter","version":"0.1.0"},"adapter_schema":"toolcase.codescope.result/v1"}}
```

| Field | Description |
|-------|-------------|
| `schema` | `"toolcase.result/v1"` (taken from `toolcase_core.output.SCHEMA` when ToolCase is importable) |
| `tool` | tool name, e.g. `codescope_dead_code` |
| `status` | same as adapter `status`: `ok`, `findings`, `error` |
| `exit_code` | adapter exit code (0, 2 or 3) |
| `summary` | one-line human summary |
| `findings` | normalised findings (same shape) |
| `data` | adapter `data`, or `null` when empty |
| `error` | on error: string `"<CODE>: <message>"` (the adapter's structured `error` object is not nested; the code is also in `meta.error_code`, details in `meta.error_details`) |
| `target` | adapter `target` when present |
| `hint` | present when `truncated` is true: tells the agent to raise `detail`, raise `limit`, or retry after an incomplete scan |
| `meta` | adapter `meta` plus `findings_source: "adapter"`, `adapter` (`{name, version}`), `adapter_schema`, `adapter_version`; on errors also `error_code` / `error_details` |

Invalid runner invocations (bad JSON, unknown tool) print a minimal error
envelope with `status: "error"`, `exit_code: 2`, `meta.error_code:
"INVALID_ARGUMENT"` and exit `2`.
