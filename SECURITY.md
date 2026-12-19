# Security policy

`toolcase-codescope-adapter` is a local developer tool. It is currently at
version **0.1.0 (alpha)** and has not been independently audited. This document
states what the adapter does and does not protect against, so you can judge
whether it fits your environment.

## Supported versions

| Version | Security support |
|---------|------------------|
| 0.1.0 (alpha) | current development line; fixes land on the default branch |
| anything else | not supported (nothing else has been released) |

The package is not published on PyPI. Install it only from a source you trust
(a checkout you cloned, the repository's tagged GitHub release, or this
repository's GitHub URL).

## Threat model and boundaries

The adapter assumes a single-user local workstation where the user trusts the
Python environment they installed it into. Its security-relevant behaviour:

### What the adapter never does

- **No network.** It opens no sockets, makes no HTTP requests and sends no
  telemetry or analytics. It contains no code that does so.
- **No credentials.** It reads no tokens, keys, cookies or environment-based
  secrets.
- **No installation or downloads.** It never installs, upgrades or fetches
  CodeScope, ToolCase or anything else. Missing dependencies are reported as
  errors (`CODESCOPE_NOT_INSTALLED`), not resolved automatically.
- **No shell execution.** The adapter does not start subprocesses. ToolCase
  starts the plugin runner as an argv list with the current Python interpreter
  and no shell. (CodeScope's `git_churn` module may run `git` itself; that is
  CodeScope's behaviour, not the adapter's.)
- **No logging.** The adapter writes no log files and prints nothing except the
  operation result (or a single JSON envelope on stdout in `--json` mode).
- **No writes during analysis.** The 12 analysis operations only read the
  project, and even the optional CodeScope security cache (`--cache`) is
  managed by CodeScope in CodeScope's own user cache directory, outside the
  project.

### Target validation and allowed roots

Before an operation touches a project directory, `paths.resolve_target()`
requires that the target:

1. is a non-empty string (≤ 4096 chars, no NUL byte);
2. exists and can be resolved with the OS real-path resolution;
3. is a directory;
4. is not a filesystem root or drive root (`refusing to analyse a filesystem
   root or drive root`);
5. is not the user's home directory itself;
6. when allowed roots are configured, resolves inside one of them — otherwise
   `OUTSIDE_ALLOWED_ROOTS`.

Allowed roots come from the `TOOLCASE_CODESCOPE_ALLOWED_ROOTS` environment
variable (`os.pathsep`-separated) or the repeatable CLI flag `--allow-root
PATH`, which overrides the variable for that invocation. **By default no
restriction is active**; setting allowed roots is opt-in hardening that is
recommended when the adapter is driven by an AI agent.

The `file` filter parameter is validated separately: it must be relative to the
project root, must not be absolute, must not contain `..` parent segments, NUL
bytes or more than 256 characters.

### Write scope

Only three operations can modify anything, and only when explicit write
permission is active (`--allow-write` on the CLI, or ToolCase write mode):

| Operation | File it may write (project root only) |
|-----------|----------------------------------------|
| `baseline_save` | `.codescope-baseline.json` |
| `suppress_add` | `.codescope-suppressions.yaml` |
| `suppress_remove` | `.codescope-suppressions.yaml` |

Additional controls on the write path:

- **Project containment.** Before writing, the resolved directory of the
  target file must resolve inside the project root, and if the candidate file
  itself exists as a symlink its link target must also resolve inside the
  project. A symlink or directory link (including Windows junctions, which
  `Path.resolve()` follows) that points outside the project is refused with
  `UNSAFE_TARGET` and nothing is written.
- **Per-project lock.** Writes are serialised by an advisory OS file lock
  (`msvcrt.locking` on Windows, `fcntl.flock` elsewhere) on a lock file named
  after the SHA-256 of the normalised project path. Lock files live in the
  adapter's per-user cache directory (`TOOLCASE_CODESCOPE_CACHE_DIR`, or
  `%LOCALAPPDATA%\toolcase-codescope-adapter\locks` / `$XDG_CACHE_HOME` /
  `~/.cache`), **never inside the project**. Waiting times out after 15 seconds
  with `LOCK_TIMEOUT` instead of risking a silent lost update.
- **Read-back verification.** After asking CodeScope to save, the adapter
  re-reads the baseline or suppression file through CodeScope and checks that
  the change is present (e.g. the fingerprint is active or removed, the
  baseline holds a recorded finding count). A mismatch is `WRITE_FAILED`.
- **Refusal by default.** A write operation without `--allow-write` fails with
  `WRITE_NOT_PERMITTED` before target resolution. The adapter's write flag is
  separate from ToolCase's: ToolCase only appends `--allow-write` to the plugin
  runner when ToolCase itself runs in write mode or when that specific write
  tool was enabled with `--allow-write-tool`.

### Error messages and data exposure

- Error messages are short English strings and are not built from unvalidated
  input: a target path is echoed in `target` and error messages only after
  basic sanity checks.
- The adapter adds no detection logic of its own. Security findings get
  adapter-written generic messages, and `raw` for security and delta findings
  is restricted to whitelisted structural fields (rule id, file, line,
  severity, confidence, fingerprint, value hash). CodeScope's free-text
  `context`, `message` and `redacted_hint` fields are deliberately not
  forwarded, because CodeScope's snippet redaction was observed to leak parts
  of a matched secret value for some unsafe-pattern rules.
- `--json` output contains whatever CodeScope reports about your code, such as
  file paths and project metadata. Treat the envelope as project-confidential
  when sharing logs or reports.

### ToolCase plugin trust

- Installing this package adds the `toolcase.tools` entry point
  `codescope = toolcase_codescope_adapter.toolcase_entry`. When ToolCase
  discovers plugins it imports that module with the user's privileges; when it
  runs a tool it executes the module's script with the current Python
  interpreter. Installing the adapter therefore means trusting it as code in
  the ToolCase environment, like any other package you install.
- ToolCase is responsible for its own approval flow for write tools
  (`needs_approval: true` is declared in the tool entries). The adapter does
  not rely on that alone: every write also requires the adapter-level
  `--allow-write` flag.
- A broken or missing CodeScope never gives the adapter extra privileges; it
  results in capability errors and a `toolcase-plugin-degraded` integration
  status.

## Reporting a vulnerability

Please report security issues privately:

1. Open a draft [GitHub security
   advisory](https://github.com/SmokerGreenOG/toolcase-codescope-adapter/security/advisories/new)
   for this repository (preferred), or contact the maintainer through GitHub
   if advisories are unavailable.
2. Do **not** include real secrets, credentials, full proprietary source files
   or personal data in the report. Redact paths and snippets; a minimal
   reproduction with dummy values is enough.
3. Include: adapter version (`0.1.0`), Python version, operating system,
   CodeScope/ToolCase versions if relevant, the operation and arguments used,
   and the observed vs expected behaviour.

This is a spare-time alpha project; there is no guaranteed response time and
no bug bounty.

## Known limitations

- **TOCTOU on the local filesystem.** Target and write-path validation resolve
  paths, and the engine opens files afterwards. A local process able to modify
  the directory tree between validation and use could change what is read or
  written. The adapter does not hold directory handles or use OS sandboxing to
  prevent this.
- **Advisory locking only.** The per-project lock serialises the adapter's own
  writers (and any other process that honours the same lock file). External
  tools that ignore the lock can still modify the baseline or suppression file
  concurrently.
- **User-level privileges.** There is no privilege separation or sandbox: the
  CLI and plugin runner run with the invoking user's rights and can read any
  project directory the user can read (subject to target validation and
  optional allowed roots).
- **Default is unrestricted.** Allowed roots are not set unless you configure
  them; without them the only target restrictions are existence, directory,
  non-root and non-home checks.
- **Heuristic token estimate.** `meta.tokens_estimate` is `chars/4`, not a
  real tokenizer measurement; do not use it for billing or hard limits.
- **Pattern-based security scan.** CodeScope's security scan (and therefore the
  adapter's `security` findings) is a lightweight pattern scanner, not a
  replacement for a dedicated SAST/secret-scanning pipeline. CodeScope's own
  reports may still include imperfectly redacted snippets; the adapter's
  envelope does not forward security free-text fields, but a `report`
  operation returns CodeScope's rendered text unchanged.
- **Windows specifics.** Path comparison is case-insensitive via
  `os.path.normcase` on Windows; link handling relies on `Path.resolve()` and
  `os.readlink`, which cover symlinks and junctions for the default file
  targets. Alternate data streams and other NTFS-specific path forms are not
  specifically handled.
- **No sandbox for CodeScope.** Whatever CodeScope itself does when analysing
  a project is outside the adapter's control.
