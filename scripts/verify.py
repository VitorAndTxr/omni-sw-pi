#!/usr/bin/env python3
"""Repository smoke checks for pi-omni-sw. Standard library only.

Run with: python scripts/verify.py   (or: npm test)
"""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CLI = ROOT / "skills" / "omni-sw-shared" / "scripts" / "agency_cli.py"

EXPECTED_PHASES = [
    "plan", "design", "validate", "specify",
    "implement", "review", "test", "document",
]

failures: list[str] = []


def ok(message: str) -> None:
    print(f"[ok] {message}")


def fail(message: str) -> None:
    failures.append(message)
    print(f"[FAIL] {message}")


def run_cli(*args: str) -> dict | None:
    try:
        proc = subprocess.run(
            [sys.executable, str(CLI), *args],
            capture_output=True, text=True, timeout=60,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        fail(f"agency_cli {' '.join(args)} could not run: {exc}")
        return None
    try:
        return json.loads(proc.stdout)
    except ValueError:
        fail(f"agency_cli {' '.join(args)} did not return JSON: {proc.stdout[:200]!r}")
        return None


def check_manifest() -> None:
    try:
        pkg = json.loads((ROOT / "package.json").read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        fail(f"cannot read package.json: {exc}")
        return
    pi = pkg.get("pi", {})
    missing = [key for key in ("extensions", "skills", "subagents") if not pi.get(key)]
    if missing:
        fail(f"pi manifest missing entries: {missing}")
    elif pkg.get("name") != "pi-omni-sw":
        fail("unexpected package name")
    elif "pi-package" not in pkg.get("keywords", []):
        fail('keywords missing "pi-package"')
    else:
        ok("package.json manifest valid")


def check_phase_sequence() -> None:
    data = run_cli("phase", "sequence")
    if data is None:
        return
    if data.get("phases") == EXPECTED_PHASES:
        ok(f"phase sequence OK ({len(EXPECTED_PHASES)} phases)")
    else:
        fail(f"unexpected phases: {data.get('phases')}")


def check_specify_wiring() -> None:
    agents = run_cli("agent", "list", "--phase", "specify")
    expected = run_cli("backlog", "expected-status", "--phase", "specify")
    if agents is None or expected is None:
        return
    has_qa_lead = any(a.get("agent") == "omni-sw-qa" for a in agents)
    if has_qa_lead and expected.get("to") == "Specified":
        ok("specify phase wired (QA lead -> Specified)")
    else:
        fail(f"specify wiring wrong: agents={agents}, expected={expected}")


def check_skills_and_agents() -> None:
    try:
        skill_files = sorted((ROOT / "skills").glob("*/SKILL.md"))
        agent_files = sorted((ROOT / "agents").glob("*.md"))
    except OSError as exc:
        fail(f"cannot scan skills/agents: {exc}")
        return

    bad: list[str] = []
    for skill_md in skill_files:
        try:
            head = skill_md.read_text(encoding="utf-8")[:200]
        except OSError:
            bad.append(str(skill_md))
            continue
        if not head.startswith("---"):
            bad.append(str(skill_md))

    expected_agents = 5 + (1 if (ROOT / "agents" / "omni-sw-diag.md").is_file() else 0)
    if bad:
        fail(f"skills missing frontmatter: {bad}")
    elif len(agent_files) != expected_agents:
        fail(f"expected {expected_agents} agent files, found {len(agent_files)}")
    else:
        ok(f"skills ({len(skill_files)}) and agents ({len(agent_files)}) OK")


def check_quality_gate() -> None:
    py = sys.executable
    pass_cmd = f'"{py}" -c "import sys; sys.exit(0)"'
    fail_cmd = f'"{py}" -c "import sys; sys.exit(3)"'
    required_keys = {
        "ok", "exit_code", "timed_out", "duration_ms",
        "error_count", "warning_count", "errors", "warnings", "summary",
    }
    with tempfile.TemporaryDirectory(prefix="omni-quality-") as tmp:
        tmp = str(Path(tmp))

        data = run_cli("quality", "check", "--project-root", tmp, "--command", pass_cmd)
        if data is not None:
            missing = required_keys - data.keys()
            if missing:
                fail(f"quality pass case missing keys: {sorted(missing)}")
            elif data.get("ok") is True and data.get("exit_code") == 0:
                ok("quality gate pass case OK (exit 0)")
            else:
                fail(f"quality pass case wrong: ok={data.get('ok')}, exit={data.get('exit_code')}")

        data = run_cli("quality", "check", "--project-root", tmp, "--command", fail_cmd)
        if data is not None:
            summary = str(data.get("summary", ""))
            if (
                data.get("ok") is False
                and data.get("exit_code") == 3
                and summary.startswith("Build failed")
            ):
                ok("quality gate fail case OK (exit 3, 'Build failed')")
            else:
                fail(
                    f"quality fail case wrong: ok={data.get('ok')}, "
                    f"exit={data.get('exit_code')}, summary={summary!r}"
                )

        claude = Path(tmp) / "CLAUDE.md"
        claude.write_text(f"## Commands\n- Build: `{pass_cmd}`\n", encoding="utf-8")
        data = run_cli("quality", "check", "--project-root", tmp)
        if data is not None:
            if data.get("ok") is True and data.get("command") == pass_cmd:
                ok("quality gate CLAUDE.md resolution OK")
            else:
                fail(
                    f"quality CLAUDE.md case wrong: ok={data.get('ok')}, "
                    f"command={data.get('command')!r}"
                )


def run_cli_exit(*args: str) -> tuple[dict | list | None, int | None]:
    """Like run_cli, but also returns the process exit code (for rejection cases)."""
    try:
        proc = subprocess.run(
            [sys.executable, str(CLI), *args],
            capture_output=True, text=True, timeout=60,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        fail(f"agency_cli {' '.join(args)} could not run: {exc}")
        return None, None
    try:
        return json.loads(proc.stdout), proc.returncode
    except ValueError:
        fail(f"agency_cli {' '.join(args)} did not return JSON: {proc.stdout[:200]!r}")
        return None, proc.returncode


def check_diagnose_wiring() -> None:
    """Static checks: diag agent, diag skill templates, models key, extension wiring."""
    agent_md = ROOT / "agents" / "omni-sw-diag.md"
    if not agent_md.is_file():
        fail("missing agents/omni-sw-diag.md")
    else:
        text = agent_md.read_text(encoding="utf-8")
        frontmatter = text.split("---")[1] if text.startswith("---") else ""
        tools_line = ""
        for line in frontmatter.splitlines():
            if line.startswith("tools:"):
                tools_line = line[len("tools:"):].strip()
                break
        tools = {t.strip() for t in tools_line.split(",") if t.strip()}
        if not tools_line:
            fail("agents/omni-sw-diag.md frontmatter has no tools: line")
        elif "edit" in tools or "bash" in tools:
            fail(f"agents/omni-sw-diag.md must not have edit/bash tools: {sorted(tools)}")
        else:
            ok(f"agents/omni-sw-diag.md tools exclude edit/bash ({sorted(tools)})")

    for rel in (
        "skills/omni-sw-diag/SKILL.md",
        "skills/omni-sw-diag/references/diagnosis-template.md",
        "skills/omni-sw-diag/references/report-template.md",
    ):
        if (ROOT / rel).is_file():
            ok(f"{rel} exists")
        else:
            fail(f"missing {rel}")

    try:
        models = json.loads(
            (ROOT / "skills" / "omni-sw-shared" / "models.json").read_text(encoding="utf-8")
        )
    except (OSError, ValueError) as exc:
        fail(f"cannot read models.json: {exc}")
        models = {}
    diag_model = models.get("diagnose:diag")
    if isinstance(diag_model, str) and diag_model.strip():
        ok(f"models.json diagnose:diag = {diag_model}")
    else:
        fail("models.json missing non-empty key diagnose:diag")

    try:
        ext = (ROOT / "extensions" / "omni-sw.ts").read_text(encoding="utf-8")
    except OSError as exc:
        fail(f"cannot read extensions/omni-sw.ts: {exc}")
        return
    start = ext.find("ALLOWED_SUBCOMMANDS")
    allow_block = ext[start:ext.find("];", start)] if start != -1 else ""
    if allow_block and '"diag"' in allow_block:
        ok("extension ALLOWED_SUBCOMMANDS includes diag")
    else:
        fail("extension ALLOWED_SUBCOMMANDS missing diag")
    if "/omni-sw diagnose <symptom>" in ext and "DIAGNOSE: " in ext:
        ok("extension /omni-sw command handles diagnose")
    else:
        fail("extension missing /omni-sw diagnose handling")


def check_diag_cli() -> None:
    """Deterministic CLI smoke for diag init/prepare/verdict/list in a temp project."""
    try:
        diag_model = json.loads(
            (ROOT / "skills" / "omni-sw-shared" / "models.json").read_text(encoding="utf-8")
        ).get("diagnose:diag")
    except (OSError, ValueError):
        diag_model = None

    with tempfile.TemporaryDirectory(prefix="omni-diag-") as tmp:
        tmp = str(Path(tmp))
        symptom = "API returns inconsistent totals"

        data = run_cli("diag", "init", "--project-root", tmp, "--symptom", symptom, "--scope", "api,billing")
        diag_id = data.get("diag_id") if isinstance(data, dict) else None
        diag_path = data.get("diag_path") if isinstance(data, dict) else None
        diag_file = Path(tmp) / "agent_docs" / "diagnostics" / str(diag_id) / "diag.json"
        if diag_id and diag_path and diag_file.is_file() and data.get("created") is True:
            ok("diag init creates diag.json and returns diag_path")
        else:
            fail(f"diag init wrong: {data}")
        if not diag_path:
            return

        data = run_cli("diag", "prepare", "--diag-path", diag_path, "--project-root", tmp)
        if isinstance(data, dict):
            prompt = str(data.get("prompt", ""))
            if (
                data.get("agent") == "omni-sw-diag"
                and data.get("model") == diag_model
                and symptom in prompt
                and diag_path in prompt
            ):
                ok("diag prepare returns prompt with symptom, diag path, agent and model")
            else:
                fail(
                    f"diag prepare wrong: agent={data.get('agent')}, model={data.get('model')}, "
                    f"symptom_in_prompt={symptom in prompt}, path_in_prompt={diag_path in prompt}"
                )

        data, code = run_cli_exit("diag", "verdict", "--diag-path", diag_path, "--marker", "HANDOFF")
        if isinstance(data, dict):
            if data.get("ok") is False and code not in (0, None) and data.get("errors"):
                ok("diag verdict HANDOFF without REPORT.md rejected (ok:false, exit!=0)")
            else:
                fail(f"diag verdict HANDOFF w/o REPORT.md wrong: {data}, exit={code}")

        (Path(diag_path) / "REPORT.md").write_text("# Dummy report\n", encoding="utf-8")
        (Path(diag_path) / "DIAGNOSIS.md").write_text(
            "---\ndiag_id: x\ndate: 2026-12-14\nsymptom: s\nverdict: HANDOFF"
            "\nconfidence: medium\nscope: [api]\n---\n\n# Diagnóstico\n",
            encoding="utf-8",
        )
        ledger = Path(tmp) / "agent_docs" / "agency" / "DIAGNOSTICS.md"
        data, code = run_cli_exit("diag", "verdict", "--diag-path", diag_path, "--marker", "HANDOFF")
        if isinstance(data, dict):
            ledger_ok = ledger.is_file() and diag_id in ledger.read_text(encoding="utf-8")
            if data.get("ok") is True and code == 0 and ledger_ok:
                ok("diag verdict HANDOFF with REPORT.md accepted and ledger row written")
            else:
                fail(
                    f"diag verdict HANDOFF w/ REPORT.md wrong: {data}, exit={code}, "
                    f"ledger={ledger.is_file()}"
                )

        data2 = run_cli("diag", "init", "--project-root", tmp, "--symptom", "Second symptom fix local")
        if isinstance(data2, dict) and data2.get("diag_path"):
            p2 = str(data2["diag_path"])
            (Path(p2) / "DIAGNOSIS.md").write_text(
                "---\ndiag_id: x\ndate: 2026-12-14\nsymptom: s\nverdict: FIX_LOCAL"
                "\nconfidence: low\nscope: [api]\n---\n\n# Diagnóstico\n",
                encoding="utf-8",
            )
            vdata, vcode = run_cli_exit("diag", "verdict", "--diag-path", p2, "--marker", "FIX_LOCAL")
            if isinstance(vdata, dict):
                if vdata.get("ok") is False and vcode not in (0, None):
                    ok("diag verdict FIX_LOCAL with confidence low rejected")
                else:
                    fail(f"diag verdict FIX_LOCAL low-confidence wrong: {vdata}, exit={vcode}")
        else:
            fail(f"diag init (second) wrong: {data2}")

        listed = run_cli("diag", "list", "--project-root", tmp)
        if isinstance(listed, list):
            ids = {d.get("diag_id") for d in listed if isinstance(d, dict)}
            second_id = data2.get("diag_id") if isinstance(data2, dict) else None
            if diag_id in ids and (second_id is None or second_id in ids):
                ok(f"diag list returns the created diagnostics ({len(listed)})")
            else:
                fail(f"diag list wrong: {listed}")


def main() -> int:
    print(f"pi-omni-sw verify — {ROOT}\n")
    if not CLI.is_file():
        fail(f"agency_cli.py not found at {CLI}")
    check_manifest()
    check_phase_sequence()
    check_specify_wiring()
    check_skills_and_agents()
    check_quality_gate()
    check_diagnose_wiring()
    check_diag_cli()
    print()
    if failures:
        print(f"{len(failures)} check(s) failed.")
        return 1
    print("All checks passed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
