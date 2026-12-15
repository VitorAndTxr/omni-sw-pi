"""
agency_cli diag -- Diagnose mode state management (read-only troubleshooting).

Tracks diagnose runs (symptom -> investigation -> verdict) in
{project_root}/agent_docs/diagnostics/<slug>-<YYYY_MM_DD_HH_MM>/diag.json and
keeps an append-only ledger at {project_root}/agent_docs/agency/DIAGNOSTICS.md.
Pure bookkeeping: no LLM calls, no subprocesses, no writes outside the diag
folder and the ledger.

Usage:
    agency_cli diag init --project-root <path> --symptom <text> [--scope a,b]
    agency_cli diag prepare --diag-path <path> [--project-root <path>] [--evidence-file <file>]
    agency_cli diag verdict --diag-path <path> --marker FIX_LOCAL|NEW_STORY|HANDOFF|NEEDS_INFO|VIOLATION|FAILED [--project-root <path>]
    agency_cli diag list --project-root <path>

Verdict coherence (checked by `verdict`; on incoherence the CLI prints the JSON
{"ok": false, "errors": [...]} verdict and exits non-zero):
    - FIX_LOCAL / NEW_STORY / HANDOFF / NEEDS_INFO require DIAGNOSIS.md
    - FIX_LOCAL additionally requires frontmatter `confidence` present and != low
    - HANDOFF additionally requires REPORT.md
    - VIOLATION / FAILED require no artifacts
"""

import argparse
import json
import os
import re
import sys
from datetime import datetime, timezone

# Reuse the SDLC docs-path helpers (kebab-case slug + atomic JSON write).
from state import _derive_short_description, _atomic_write_json

AGENT_NAME = "omni-sw-diag"
MODEL_KEY = "diagnose:diag"

VALID_MARKERS = [
    "FIX_LOCAL", "NEW_STORY", "HANDOFF", "NEEDS_INFO", "VIOLATION", "FAILED",
]
# Routing verdicts are written up in DIAGNOSIS.md; terminal states are not.
ROUTE_MARKERS = ["FIX_LOCAL", "NEW_STORY", "HANDOFF", "NEEDS_INFO"]

# models.json, same resolution as commands/agent.py
_MODELS_PATH = os.path.normpath(
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "models.json")
)

# Entry contract (spec §6.5) for the omni-sw-diag subagent.
PROMPT_TEMPLATE = """Symptom: {symptom}
DIAG_PATH: {diag_path}
Project root: {project_root}
Repos in scope: {scope}
Evidence provided by the user: {evidence}
Constraints: read-only on application code; write only under DIAG_PATH; no bash; scripts never executed by you.
Deliverable: DIAG_PATH/DIAGNOSIS.md (+ DIAG_PATH/REPORT.md if verdict=HANDOFF; + DIAG_PATH/scripts/* optionally)
Final message: concise summary, artifact paths, and exactly one [DIAG:*] marker.
"""

LEDGER_HEADER = """# Diagnostics Ledger

Append-only record of diagnose verdicts (one row per diagnostic).

| diag_id | date | verdict | symptom | path |
|---|---|---|---|---|
"""


def _get_now_iso():
    """Get current UTC time in ISO-8601 format."""
    return datetime.now(timezone.utc).isoformat()


def _fwd(p: str) -> str:
    """Normalize path to forward slashes for bash on Windows."""
    return p.replace("\\", "/") if p else p


def _load_diag(diag_path: str) -> dict:
    """Load diag.json from the diag folder."""
    path = os.path.join(diag_path, "diag.json")
    if not os.path.isfile(path):
        raise ValueError(f"diag.json not found in diag folder: {_fwd(path)}")
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _resolve_project_root(diag_path: str, explicit: str | None) -> str:
    """--project-root if given, else infer from the diag path
    (<root>/agent_docs/diagnostics/<diag-id> => root is 3 levels up)."""
    if explicit:
        project_root = os.path.abspath(explicit)
    else:
        project_root = os.path.abspath(os.path.join(diag_path, "..", "..", ".."))
    if not os.path.isdir(project_root):
        raise ValueError(f"Project root does not exist: {_fwd(project_root)}")
    return project_root


def _resolve_diag_model() -> str:
    """Resolve models.json[diagnose:diag]; a missing/empty key is an explicit failure."""
    try:
        with open(_MODELS_PATH, encoding="utf-8") as f:
            mapping = json.load(f)
    except (OSError, ValueError) as exc:
        raise ValueError(f"Cannot read models.json at {_fwd(_MODELS_PATH)}: {exc}")
    value = mapping.get(MODEL_KEY)
    if isinstance(value, str) and value.strip():
        return value.strip()
    raise ValueError(
        f"Model key '{MODEL_KEY}' missing or empty in {_fwd(_MODELS_PATH)}. "
        f'Add it to models.json, e.g. "{MODEL_KEY}": "zai/glm-5.3-flash:high".'
    )


def _read_frontmatter_field(path: str, field: str) -> str | None:
    """Read a scalar `field: value` from a leading --- frontmatter block."""
    try:
        with open(path, encoding="utf-8") as f:
            lines = f.read().splitlines()
    except OSError:
        return None
    if not lines or lines[0].strip() != "---":
        return None
    for line in lines[1:]:
        stripped = line.strip()
        if stripped == "---":
            break
        match = re.match(rf"^{re.escape(field)}\s*:\s*(.+)$", stripped)
        if match:
            return match.group(1).strip().strip("'\"")
    return None


def _ledger_cell(text) -> str:
    """Make a value safe for a single-line markdown table cell."""
    return str(text or "").replace("|", "\\|").replace("\n", " ").strip()


def _append_ledger(project_root: str, diag: dict, verdict: str) -> None:
    """Append one row to agent_docs/agency/DIAGNOSTICS.md (create it if absent)."""
    agency_dir = os.path.join(project_root, "agent_docs", "agency")
    os.makedirs(agency_dir, exist_ok=True)
    ledger_path = os.path.join(agency_dir, "DIAGNOSTICS.md")
    if not os.path.isfile(ledger_path):
        with open(ledger_path, "w", encoding="utf-8") as f:
            f.write(LEDGER_HEADER)
    row = (
        f"| {_ledger_cell(diag.get('diag_id'))} "
        f"| {_ledger_cell(str(diag.get('created_at') or '')[:10])} "
        f"| {verdict} "
        f"| {_ledger_cell(diag.get('symptom'))} "
        f"| {_ledger_cell(diag.get('diag_path'))} |\n"
    )
    with open(ledger_path, "a", encoding="utf-8") as f:
        f.write(row)


def init_diag(args: list[str]) -> dict:
    parser = argparse.ArgumentParser(prog="agency_cli diag init")
    parser.add_argument("--project-root", required=True, help="Target project root")
    parser.add_argument("--symptom", required=True, help="User symptom, verbatim")
    parser.add_argument("--scope", default="", help="Comma-separated repos/folders in scope")
    opts = parser.parse_args(args)

    project_root = os.path.abspath(opts.project_root)
    if not os.path.isdir(project_root):
        raise ValueError(f"Project root does not exist: {opts.project_root}")
    if not opts.symptom.strip():
        raise ValueError("Symptom must not be empty")

    slug = _derive_short_description(opts.symptom)
    timestamp = datetime.now().strftime("%Y_%m_%d_%H_%M")
    diag_id = f"{slug}-{timestamp}"
    diag_path = os.path.join(project_root, "agent_docs", "diagnostics", diag_id)
    os.makedirs(diag_path, exist_ok=True)

    scope = [s.strip() for s in opts.scope.split(",") if s.strip()]
    diag = {
        "diag_id": diag_id,
        "symptom": opts.symptom,
        "scope": scope,
        "created_at": _get_now_iso(),
        "status": "running",
        "verdict": None,
        "diag_path": _fwd(diag_path),
    }
    _atomic_write_json(os.path.join(diag_path, "diag.json"), diag)
    return {"diag_id": diag_id, "diag_path": _fwd(diag_path), "created": True}


def prepare_diag(args: list[str]) -> dict:
    parser = argparse.ArgumentParser(prog="agency_cli diag prepare")
    parser.add_argument("--diag-path", required=True, help="Diag folder created by init")
    parser.add_argument("--project-root", default=None, help="Target project root (inferred if omitted)")
    parser.add_argument("--evidence-file", default=None, help="File with user-provided evidence")
    opts = parser.parse_args(args)

    diag_path = os.path.abspath(opts.diag_path)
    diag = _load_diag(diag_path)
    project_root = _resolve_project_root(diag_path, opts.project_root)

    evidence = "none"
    if opts.evidence_file:
        if not os.path.isfile(opts.evidence_file):
            raise ValueError(f"Evidence file not found: {opts.evidence_file}")
        with open(opts.evidence_file, encoding="utf-8") as f:
            evidence = f.read().strip() or "none"

    scope = ", ".join(diag.get("scope") or []) or "none"
    prompt = PROMPT_TEMPLATE.format(
        symptom=diag.get("symptom") or "",
        diag_path=_fwd(diag_path),
        project_root=_fwd(project_root),
        scope=scope,
        evidence=evidence,
    )
    return {
        "prompt": prompt,
        "agent": AGENT_NAME,
        "model": _resolve_diag_model(),
        "diag_path": _fwd(diag_path),
    }


def verdict_diag(args: list[str]) -> dict:
    parser = argparse.ArgumentParser(prog="agency_cli diag verdict")
    parser.add_argument("--diag-path", required=True, help="Diag folder created by init")
    parser.add_argument("--marker", required=True, help=f"Diag marker: {', '.join(VALID_MARKERS)}")
    parser.add_argument("--project-root", default=None, help="Target project root (inferred if omitted)")
    opts = parser.parse_args(args)

    marker = opts.marker.strip().upper()
    if marker not in VALID_MARKERS:
        raise ValueError(f"Invalid marker: {opts.marker}. Valid: {', '.join(VALID_MARKERS)}")

    diag_path = os.path.abspath(opts.diag_path)
    diag = _load_diag(diag_path)

    errors = []
    diagnosis_md = os.path.join(diag_path, "DIAGNOSIS.md")
    if marker in ROUTE_MARKERS and not os.path.isfile(diagnosis_md):
        errors.append(f"DIAGNOSIS.md not found in diag folder: {_fwd(diagnosis_md)}")
    if marker == "FIX_LOCAL" and os.path.isfile(diagnosis_md):
        confidence = _read_frontmatter_field(diagnosis_md, "confidence")
        if confidence is None:
            errors.append("DIAGNOSIS.md frontmatter is missing required field: confidence")
        elif confidence.lower() == "low":
            errors.append(f"FIX_LOCAL requires confidence != low (found: {confidence})")
    if marker == "HANDOFF":
        report_md = os.path.join(diag_path, "REPORT.md")
        if not os.path.isfile(report_md):
            errors.append(f"REPORT.md not found in diag folder: {_fwd(report_md)}")

    if errors:
        result = {"ok": False, "verdict": marker, "diag_path": _fwd(diag_path), "errors": errors}
        print(json.dumps(result, indent=2, ensure_ascii=False))
        sys.exit(1)

    diag["verdict"] = marker
    diag["status"] = "done"
    _atomic_write_json(os.path.join(diag_path, "diag.json"), diag)

    project_root = _resolve_project_root(diag_path, opts.project_root)
    _append_ledger(project_root, diag, marker)

    return {"ok": True, "verdict": marker, "diag_path": _fwd(diag_path)}


def list_diags(args: list[str]) -> list:
    parser = argparse.ArgumentParser(prog="agency_cli diag list")
    parser.add_argument("--project-root", required=True, help="Target project root")
    opts = parser.parse_args(args)

    project_root = os.path.abspath(opts.project_root)
    if not os.path.isdir(project_root):
        raise ValueError(f"Project root does not exist: {opts.project_root}")

    diagnostics_dir = os.path.join(project_root, "agent_docs", "diagnostics")
    results = []
    if os.path.isdir(diagnostics_dir):
        for name in sorted(os.listdir(diagnostics_dir)):
            diag_file = os.path.join(diagnostics_dir, name, "diag.json")
            if not os.path.isfile(diag_file):
                continue
            try:
                with open(diag_file, encoding="utf-8") as f:
                    diag = json.load(f)
            except (OSError, ValueError):
                continue  # tolerate corrupt entries
            results.append({
                "diag_id": diag.get("diag_id"),
                "symptom": diag.get("symptom"),
                "status": diag.get("status"),
                "verdict": diag.get("verdict"),
                "date": str(diag.get("created_at") or "")[:10],
            })
    return results


def handle_diag(args: list[str]) -> dict | list:
    """Main handler for diag subcommands."""
    if not args:
        raise ValueError("Subcommand required: init, prepare, verdict, list")

    subcmd = args[0]

    if subcmd == "init":
        return init_diag(args[1:])
    elif subcmd == "prepare":
        return prepare_diag(args[1:])
    elif subcmd == "verdict":
        return verdict_diag(args[1:])
    elif subcmd == "list":
        return list_diags(args[1:])
    else:
        raise ValueError(f"Unknown subcommand: {subcmd}. Valid: init, prepare, verdict, list")
