# Deterministic quality gate (`agency_cli quality check`)

The Implement phase needs a build/lint verdict that is **deterministic, free of token
cost and independent of the model's judgement**. This spec defines that gate: one CLI
command that runs the project's build command as a subprocess and returns a JSON
verdict the Dev agent and the orchestrator can branch on.

Design rules:

- No LSP, no agent tool, no language server, no new third-party dependency — stdlib only.
- The verdict is the process exit code of the user's own build command; nothing else.
- Missing configuration is an explicit failure (`no_build_command`), never a silent pass.

## Command surface

```
python skills/omni-sw-shared/scripts/agency_cli.py quality check \
    [--project-root <path>] [--command "<cmd>"] [--timeout <seconds>] \
    [--warnaserror] [--no-restore] [--tail <lines>]
```

Subcommands: `check` only.

| Flag | Default | Meaning |
| --- | --- | --- |
| `--project-root` | current directory | Directory the build command runs in. Must exist. |
| `--command` | resolved (below) | Build/lint command string, run with `shell=True`. |
| `--timeout` | `600` (or `timeoutSeconds` from `quality.json`) | Seconds before the process tree is killed and the gate fails. |
| `--warnaserror` | off | Appends `-warnaserror` when the resolved command starts with `dotnet build`; ignored for other commands. |
| `--no-restore` | off | Appends `--no-restore` when the resolved command starts with `dotnet build`; ignored otherwise. |
| `--tail` | `40` (max `200`) | Lines of captured output included in `output_tail`. |

### Build command resolution (first match wins)

1. `--command` exactly as given.
2. `<project-root>/CLAUDE.md`: first line matching `^\s*-\s*Build:\s*`(.+?)`\s*$`
   (the backticked value written by `agency_cli setup`'s `## Commands` section).
3. `<project-root>/agent_docs/agency/quality.json`, if present and valid:
   `{"buildCommand": "...", "timeoutSeconds": 600}` — `buildCommand` wins only when no
   `--command` and no CLAUDE.md `Build:` line exists; `timeoutSeconds` is used whenever
   `--timeout` is not passed explicitly.
4. Otherwise: `{"ok": false, "error": "no_build_command", ...}` (see below). The CLI
   still exits `0` and prints the JSON verdict; it never guesses a command.

### Execution

- `subprocess.run(command, shell=True, cwd=project_root, capture_output=True, text=True,
  encoding="utf-8", errors="replace", timeout=timeout)`.
- Environment: a copy of the current environment plus `DOTNET_CLI_UI_LANGUAGE=en` and
  `DOTNET_NOLOGO=1`, so diagnostics are parseable English regardless of OS locale.
- Timeout: kill the process tree, set `timed_out: true`, `ok: false`.
- Do not stream output to stdout — the JSON verdict is the only stdout content.

### Diagnostic parsing (any command)

Two regexes are applied to every output line before truncation:

- With location:
  `^\s*(?P<file>.+?)\((?P<line>\d+)(?:,(?P<column>\d+))?\):\s+(?P<severity>error|warning)\s+(?P<code>[A-Za-z]+\d+):\s+(?P<message>.*?)(?:\s+\[(?P<project>[^\]]+)\])?\s*$`
- Without location (e.g. `error NU1101: ...`):
  `^\s*(?P<severity>error|warning)\s+(?P<code>[A-Za-z]+\d+):\s+(?P<message>.+?)\s*$`

`severity` is lowercased. Findings are deduplicated (same file/line/column/code/message)
preserving first-seen order. `file` is normalized to forward slashes and made relative to
`project_root` when it lives inside it. A line that matches neither regex is ignored.

### Output JSON

Printed to stdout as a single JSON object:

```json
{
  "ok": true,
  "command": "dotnet build",
  "project_root": "D:/Repos/App",
  "exit_code": 0,
  "timed_out": false,
  "duration_ms": 8123,
  "error_count": 0,
  "warning_count": 2,
  "errors": [],
  "warnings": [
    { "file": "src/App/Foo.cs", "line": 12, "column": 5, "code": "CS8618",
      "message": "Non-nullable property 'X' must contain a non-null value",
      "project": "src/App/App.csproj" }
  ],
  "output_tail": "<<last N lines of combined stdout+stderr>>",
  "summary": "Build succeeded: 0 errors, 2 warnings"
}
```

Rules:

- `ok = (exit_code == 0) and not timed_out`. Warnings alone do not fail the gate unless the
  build command itself does (e.g. through `--warnaserror`).
- `summary`: `"Timed out after <N>s"` when `timed_out`; otherwise
  `"Build failed: <E> errors, <W> warnings"` when not `ok`;
  `"Build succeeded: <E> errors, <W> warnings"` when `ok`.
- When configuration is missing:
  `{"ok": false, "error": "no_build_command", "project_root": "…", "searched": ["--command", "CLAUDE.md", "agent_docs/agency/quality.json"]}`
  (plus `"exit_code": null`, `"errors": []`, `"warnings": []`, `"summary": "No build command configured"` so the shape stays stable).
- Unknown `--project-root` (does not exist): CLI exits `1` with an error on stderr.

## Wiring into the workflow

1. **Dev — Implement** (`skills/omni-sw-dev/SKILL.md`): before reporting the phase done,
   run `python "{CLI_PATH}" quality check --project-root "{PROJECT_ROOT}"`. If `ok` is
   false, fix the reported errors and re-run — at most 3 local attempts — then report.
   On success the closing message carries `[QUALITY:PASS] <summary>`; on exhausted attempts
   `[QUALITY:FAIL] <summary>` plus the error list.
2. **Orchestrator** (`skills/omni-sw-orchestrator/SKILL.md`): before accepting the
   Implement wave and moving on to Review, run the same command. `ok: false` loops back to
   the Implement agents (same sessions) with the error list; it does not count as a formal
   gate iteration. The Verify phase runs it too and reports the verdict alongside
   `TEST_REPORT.md`.
3. **QA — Verify** (`skills/omni-sw-qa/SKILL.md`): include one line with the
   `quality check` verdict (`ok`, `error_count`, `warning_count`) in `TEST_REPORT.md`.
4. `docs/cli-reference.md`, `CHANGELOG.md` (Unreleased), and a smoke check in
   `scripts/verify.py` (`check_quality_gate`: pass case, fail case, CLAUDE.md resolution).

## Non-goals

- No language-specific linting of its own: whatever the build command runs (Roslyn
  analyzers, `dotnet format --verify-no-changes`, `csharpier --check`, `ruff`, `eslint`)
  is what the gate reports.
- No caching, no incremental state, no report file on disk.
