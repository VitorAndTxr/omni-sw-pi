"""
agency_cli quality -- Deterministic build/lint quality gate.

Runs the project's build command as a subprocess and returns a JSON verdict
(ok, exit_code, parsed errors/warnings, summary) derived purely from the
process exit code and diagnostic parsing -- no LLM judgement involved.

Usage:
    agency_cli quality check [--project-root <path>] [--command "<cmd>"]
                             [--timeout <seconds>] [--warnaserror]
                             [--no-restore] [--tail <lines>]

Build command resolution (first match wins):
    1. --command exactly as given.
    2. <project-root>/CLAUDE.md: first line matching `- Build: `<cmd>``.
    3. <project-root>/agent_docs/agency/quality.json (buildCommand/timeoutSeconds).
    4. Missing configuration is an explicit failure:
       {"ok": false, "error": "no_build_command", ...} -- never a silent pass.

The verdict is the process exit code of the build command; nothing else.
The CLI always exits 0 and prints the JSON verdict as the only stdout content
(except an unknown --project-root, which exits 1 with an error on stderr).
"""

import argparse
import json
import os
import re
import subprocess
import sys
import time

DEFAULT_TIMEOUT_SECONDS = 600
DEFAULT_TAIL_LINES = 40
MAX_TAIL_LINES = 200

# Force parseable English diagnostics regardless of OS locale (dotnet et al.).
DOTNET_ENV = {
    "DOTNET_CLI_UI_LANGUAGE": "en",
    "DOTNET_NOLOGO": "1",
}

# CLAUDE.md line written by `agency_cli setup` (## Commands section).
CLAUDE_BUILD_LINE_RE = re.compile(r"^\s*-\s*Build:\s*`(.+?)`\s*$")

# Diagnostic with location: file(12,5): error CS8618: message [project]
LOCATION_DIAGNOSTIC_RE = re.compile(
    r"^\s*(?P<file>.+?)\((?P<line>\d+)(?:,(?P<column>\d+))?\):\s+"
    r"(?P<severity>error|warning)\s+(?P<code>[A-Za-z]+\d+):\s+"
    r"(?P<message>.*?)(?:\s+\[(?P<project>[^\]]+)\])?\s*$"
)

# Diagnostic without location: error NU1101: message
LOCATIONLESS_DIAGNOSTIC_RE = re.compile(
    r"^\s*(?P<severity>error|warning)\s+(?P<code>[A-Za-z]+\d+):\s+(?P<message>.+?)\s*$"
)


def _normalize_path(path: str) -> str:
    """Absolute path with forward slashes (stable across OSes)."""
    return os.path.abspath(path).replace("\\", "/")


def _normalize_reported_file(file_path: str, project_root: str) -> str:
    """Forward slashes; relative to project_root when the file lives inside it."""
    normalized = file_path.replace("\\", "/").strip()
    if not normalized or not os.path.isabs(normalized):
        return normalized  # already relative to project_root (subprocess cwd)
    root = project_root.rstrip("/")
    file_cmp = normalized.lower() if os.name == "nt" else normalized
    root_cmp = root.lower() if os.name == "nt" else root
    prefix = root_cmp + "/"
    if file_cmp.startswith(prefix):
        return normalized[len(root) + 1:]
    return normalized


def _read_quality_json(project_root: str) -> dict:
    """Read agent_docs/agency/quality.json; {} when absent or invalid."""
    path = os.path.join(project_root, "agent_docs", "agency", "quality.json")
    if not os.path.isfile(path):
        return {}
    try:
        with open(path, encoding="utf-8") as f:
            config = json.load(f)
    except (OSError, ValueError):
        return {}
    if not isinstance(config, dict):
        return {}
    resolved = {}
    build_command = config.get("buildCommand")
    if isinstance(build_command, str) and build_command.strip():
        resolved["buildCommand"] = build_command.strip()
    timeout_seconds = config.get("timeoutSeconds")
    if isinstance(timeout_seconds, (int, float)) and timeout_seconds > 0:
        resolved["timeoutSeconds"] = int(timeout_seconds)
    return resolved


def _resolve_from_claude_md(project_root: str):
    """First `- Build: `<cmd>`` line in CLAUDE.md, or None."""
    path = os.path.join(project_root, "CLAUDE.md")
    if not os.path.isfile(path):
        return None
    try:
        with open(path, encoding="utf-8") as f:
            for line in f:
                match = CLAUDE_BUILD_LINE_RE.match(line)
                if match:
                    return match.group(1)
    except OSError:
        return None
    return None


def _resolve_build_command(project_root: str, explicit_command, explicit_timeout):
    """Resolve (command, timeout). First match wins; never guesses."""
    command = explicit_command if explicit_command else None
    if command is None:
        command = _resolve_from_claude_md(project_root)
    quality_config = _read_quality_json(project_root)
    if command is None:
        command = quality_config.get("buildCommand")
    timeout = explicit_timeout
    if timeout is None:
        timeout = quality_config.get("timeoutSeconds", DEFAULT_TIMEOUT_SECONDS)
    return command, timeout


def _apply_dotnet_flags(command: str, warn_as_error: bool, no_restore: bool) -> str:
    """Append dotnet-specific flags; ignored for any other command."""
    flags = ""
    if warn_as_error:
        flags += " -warnaserror"
    if no_restore:
        flags += " --no-restore"
    if not flags or not command.lstrip().startswith("dotnet build"):
        return command
    return command + flags


def _kill_process_tree(proc: subprocess.Popen) -> None:
    """Best-effort kill of the whole process tree (shell children included)."""
    if proc.poll() is not None:
        return
    if os.name == "nt":
        try:
            subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                capture_output=True, timeout=10,
            )
        except (OSError, subprocess.SubprocessError):
            pass
    else:
        try:
            os.killpg(os.getpgid(proc.pid), 9)  # 9 == SIGKILL
        except OSError:
            pass
    if proc.poll() is None:
        proc.kill()
    try:
        proc.wait(timeout=10)
    except subprocess.TimeoutExpired:
        pass


def _parse_diagnostics(stdout_text: str, stderr_text: str, project_root: str):
    """Parse error/warning diagnostics; dedupe on (file,line,column,code,message)."""
    errors, warnings = [], []
    seen = set()
    lines = list(stdout_text.splitlines()) + list(stderr_text.splitlines())
    for line in lines:
        match = LOCATION_DIAGNOSTIC_RE.match(line)
        if match:
            groups = match.groupdict()
        else:
            match = LOCATIONLESS_DIAGNOSTIC_RE.match(line)
            if not match:
                continue
            groups = match.groupdict()
        finding = {
            "file": _normalize_reported_file(groups.get("file") or "", project_root) or None,
            "line": int(groups["line"]) if groups.get("line") else None,
            "column": int(groups["column"]) if groups.get("column") else None,
            "code": groups.get("code"),
            "message": groups.get("message"),
            "project": groups.get("project"),
        }
        key = (
            finding["file"], finding["line"], finding["column"],
            finding["code"], finding["message"],
        )
        if key in seen:
            continue
        seen.add(key)
        if groups["severity"].lower() == "error":
            errors.append(finding)
        else:
            warnings.append(finding)
    return errors, warnings


def _run_build(command: str, project_root: str, timeout: int, tail_lines: int) -> dict:
    """Run the build command and produce the JSON verdict dict."""
    env = os.environ.copy()
    env.update(DOTNET_ENV)
    popen_kwargs = {} if os.name == "nt" else {"start_new_session": True}
    started = time.monotonic()
    timed_out = False
    proc = subprocess.Popen(
        command,
        shell=True,
        cwd=project_root,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
        **popen_kwargs,
    )
    try:
        stdout_text, stderr_text = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        timed_out = True
        _kill_process_tree(proc)
        try:
            stdout_text, stderr_text = proc.communicate(timeout=5)
        except (subprocess.TimeoutExpired, ValueError):
            stdout_text, stderr_text = "", ""
    duration_ms = int((time.monotonic() - started) * 1000)
    exit_code = proc.returncode

    errors, warnings = _parse_diagnostics(stdout_text or "", stderr_text or "", project_root)
    lines = list((stdout_text or "").splitlines()) + list((stderr_text or "").splitlines())
    output_tail = "\n".join(lines[-tail_lines:]) if tail_lines > 0 else ""

    ok = (exit_code == 0) and not timed_out
    if timed_out:
        summary = f"Timed out after {timeout}s"
    elif not ok:
        summary = f"Build failed: {len(errors)} errors, {len(warnings)} warnings"
    else:
        summary = f"Build succeeded: {len(errors)} errors, {len(warnings)} warnings"

    return {
        "ok": ok,
        "command": command,
        "project_root": project_root,
        "exit_code": exit_code,
        "timed_out": timed_out,
        "duration_ms": duration_ms,
        "error_count": len(errors),
        "warning_count": len(warnings),
        "errors": errors,
        "warnings": warnings,
        "output_tail": output_tail,
        "summary": summary,
    }


def check_quality(opts) -> dict:
    """Run the quality gate and return the verdict dict (single JSON object)."""
    project_root = _normalize_path(opts.project_root)
    command, timeout = _resolve_build_command(project_root, opts.command, opts.timeout)

    if not command:
        # Missing configuration is an explicit failure; the CLI still exits 0.
        return {
            "ok": False,
            "error": "no_build_command",
            "command": None,
            "project_root": project_root,
            "searched": ["--command", "CLAUDE.md", "agent_docs/agency/quality.json"],
            "exit_code": None,
            "timed_out": False,
            "duration_ms": 0,
            "error_count": 0,
            "warning_count": 0,
            "errors": [],
            "warnings": [],
            "output_tail": "",
            "summary": "No build command configured",
        }

    command = _apply_dotnet_flags(command, opts.warnaserror, opts.no_restore)
    tail_lines = max(0, min(opts.tail, MAX_TAIL_LINES))
    return _run_build(command, project_root, timeout, tail_lines)


def handle_quality(args: list[str]) -> dict:
    if not args:
        raise ValueError("Subcommand required: check")

    subcmd = args[0]
    if subcmd != "check":
        raise ValueError(f"Unknown subcommand: {subcmd}. Valid: check")

    parser = argparse.ArgumentParser(prog="agency_cli quality check")
    parser.add_argument(
        "--project-root", default=".",
        help="Directory the build command runs in (must exist)",
    )
    parser.add_argument(
        "--command",
        help="Build/lint command string, run with shell=True",
    )
    parser.add_argument(
        "--timeout", type=int, default=None,
        help=(
            f"Seconds before the process tree is killed "
            f"(default {DEFAULT_TIMEOUT_SECONDS}, or timeoutSeconds from quality.json)"
        ),
    )
    parser.add_argument(
        "--warnaserror", action="store_true",
        help="Append -warnaserror when the resolved command starts with 'dotnet build'",
    )
    parser.add_argument(
        "--no-restore", action="store_true",
        help="Append --no-restore when the resolved command starts with 'dotnet build'",
    )
    parser.add_argument(
        "--tail", type=int, default=DEFAULT_TAIL_LINES,
        help=f"Lines of captured output included in output_tail (max {MAX_TAIL_LINES})",
    )
    opts = parser.parse_args(args[1:])

    if not os.path.isdir(opts.project_root):
        raise ValueError(f"Project root does not exist: {opts.project_root}")

    return check_quality(opts)
