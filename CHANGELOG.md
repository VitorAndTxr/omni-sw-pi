# Changelog

All notable changes to this project are documented here.
The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [0.4.0] - 2026-12-14

### Added

- **Diagnose mode** — symptom-driven, read-only troubleshooting invoked via `/omni-sw diagnose <symptom>` (orchestrator trigger: message starting with `DIAGNOSE:`). Diagnose is not an SDLC phase: it never modifies application code, never executes anything, and keeps its own state (`diag.json` + append-only ledger `agent_docs/agency/DIAGNOSTICS.md`) instead of the pipeline `STATE.json`.
- New subagent `omni-sw-diag` — no `edit` and no `bash` tools (structurally unable to modify code or execute anything): traces the data flow (production → transformation → persistence/transport → consumption), forms `arquivo:linha`-evidenced hypotheses, derives external-system schemas from the code (migrations/DDL, ORM entities, raw SQL, DTOs/OpenAPI, config — with origin marks) and writes ready-to-run, strictly read-only verification steps for the tools the person uses (pgAdmin/DBeaver/SSMS, Postman, portal).
- New skill `omni-sw-diag` with literal templates: `DIAGNOSIS.md` (symptom, data-flow table, hypothesis table, verification plan incl. external-systems and schema-discovery queries, blast radius, unknowns, route recommendation) and `REPORT.md` (self-contained, jargon-free handoff note for a third party, with numbered asks and a required "what we are NOT asking for" section).
- Verdict routing by the orchestrator: `FIX_LOCAL` → TL surgical hotfix (quality check + CHANGELOG afterwards), `NEW_STORY` → bug story in the backlog feeding the normal lite/full flow, `HANDOFF` → `REPORT.md` handoff artifact (manual return cycle), `NEEDS_INFO` → questions back to the user (max 2 rounds, same diag session resumed). A pre-gate enforces the `agent_docs/diagnostics/<diag-id>/` write whitelist; anti-loop limits cap re-dispatch, `NEEDS_INFO` rounds and hotfix escalation.
- `agency_cli diag` (`init`/`prepare`/`verdict`/`list`): creates `agent_docs/diagnostics/<slug>-<timestamp>/diag.json`, builds the diag entry prompt, validates verdict coherence (`FIX_LOCAL` requires `confidence != low`; `HANDOFF` requires `REPORT.md`) and appends the ledger line; model routing key `diagnose:diag` in `models.json`.

## [0.3.0] - 2026-12-14

### Added

- **Deterministic quality gate** (`agency_cli quality check`): runs the project's build command as a subprocess and returns a JSON verdict (`ok`, `exit_code`, parsed `errors`/`warnings`, `summary`) — the verdict is the build command's exit code, nothing else. Command resolution: `--command` → `CLAUDE.md` `- Build:` line → `agent_docs/agency/quality.json`; missing config is an explicit `no_build_command` failure. Wired into Dev Implement (max 3 local fix loops, `[QUALITY:PASS]`/`[QUALITY:FAIL]` closing markers), the orchestrator Implement/Verify waves and the QA `TEST_REPORT.md`.

### Changed

- `models.json` fleet switched from `deepseek/deepseek-flash` to `zai/glm-5.3-flash`. GLM Flash only supports thinking levels `low`/`high`/`max` (provider `thinkingLevelMap`), so the 7-level scale collapses (`off`/`low` → `:low`, `medium`/`high` → `:high`, `xhigh`/`max` → `:max`) — any other suffix is rejected by pi.
- Skill catalog compacted for context budget: all 13 `skills/*/SKILL.md` frontmatter `description` blocks reduced to one sentence plus trigger keywords (the catalog block in Pi's system prompt went from 10.8 KB to 4.0 KB, ~2.6k → ~1.0k tokens per session). Phase/mode lists and `/skill:<name> <phase>` invocations stay in the skill body; the model indexes skills by `description` only.
- Docs: new `docs/quality-gate.md` (spec of the quality gate), `quality` group added to `docs/cli-reference.md`.

## [0.2.0] - 2026-11-03

### Added

- **Git worktree isolation** (two levels):
  - Instance isolation — one `agency/<slug>-<timestamp>` branch + linked git worktree per orchestrator run; agency artifacts live inside the instance so concurrent runs never collide; ends with a PR (`worktree init/status/pr/remove`).
  - Parallel lane worktrees — `pipeline group` now reports `worktree_mode` (auto for ≥ 2 independent features); each feature lane spawns in a pi-subagents managed worktree (`pi-subagents/*` branch) with `GIT_GRANT: COMMIT_LANE`; TL review and QA verify run inside the lane worktree; sequential approved `worktree merge` with clean conflict abort; `worktree.cleanup` fallback.
- Per-project **hygiene policy** (`agent_docs/agency/hygiene.json`): restrictive defaults injected into agent prompts (no narrative comments, no XML summaries, no agent-doc references in tests, forbidden tokens).
- **Gate loop-backs** continue the same child session: activation journal in `STATE.json` (`state agent-session/agent-sessions`), `phase prepare` emits `activation: resume` with continuation prompts and `--fresh` escape hatch.
- Lite mode (4-phase flow) for small objectives; `pipeline agents` per-lane artifact paths (`pipelines/<feature>/REVIEW.md`, `TEST_REPORT.md`) and `--cli-path/--state-path/--docs-path` flags.

### Changed

- Model routing migrated from abstract tiers (`opus`/`sonnet`/`haiku`) to per-agent `<phase>:<role>` keys in `models.json` (provider-agnostic ids + `:thinking` suffixes).
- Git Policy hardened: grants (`COMMIT_LANE`/`COMMIT_INSTANCE`) scoped per isolation protocol, one isolation block per spawn prompt, reviewers get no grant; clean-tree checks tolerate agency scratch (`agent_docs/`, `.pi/`); branch deletion runs against the main checkout root; PRs require an explicit `--base`.
- Claude Code hooks opt-in removed (always installed for compatibility); `agency_cli worktree` command added.

## [0.1.0] - 2026-09-14

### Added

- pi package manifest bundling skills, subagents and a TypeScript extension.
- `extensions/omni-sw.ts`:
  - `/omni-sw <objective>` command to start the TDD SDLC.
  - `omni_sw_cli` tool for deterministic agency CLI operations.
  - path manifest at `~/.pi/agent/omni-sw.json` and Python detection.
- Five role subagents: `omni-sw-pm`, `omni-sw-po`, `omni-sw-tl`, `omni-sw-dev`, `omni-sw-qa`.
- TDD workflow across eight phases: Plan, Design & Contracts, Validate, Specify (RED), Implement (GREEN), Review, Verify, Document.
- Contracts-first design: `CONTRACTS.md` anchors the test suite.
- Strict RED gate (`RED_PASS` / `RED_FAIL_TESTS` / `RED_FAIL_CONTRACT`).
- Test ownership protocol with the `[TEST-REVIEW]` Dev ⇄ QA handshake.
- Configurable model routing via `skills/omni-sw-shared/models.json` (tier → pi model id).
- `Specified` backlog status and updated phase/status mappings.
- Documentation: README, CONTRIBUTING, `docs/tdd-flow.md`, `docs/architecture.md`, `docs/cli-reference.md`.
