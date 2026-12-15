# Diagnose Flow — Read-Only Symptom Investigation

Symptom-driven troubleshooting mode. **NOT an SDLC phase**: it does not run `phase prepare/next`,
records no gate, and never writes the pipeline `STATE.json`. Its own state is `diag.json` inside
the diagnostic folder, plus one append-only ledger line per diagnosis in
`agent_docs/agency/DIAGNOSTICS.md` (`| diag_id | date | verdict | symptom | path |`).
Do NOT use `decision.py` — `VALID_PHASES`/`VALID_AGENTS` are closed sets and diagnose is not in them.

## Trigger

The user message starts with `DIAGNOSE: <symptom>` (the extension subcommand
`/omni-sw diagnose <symptom>` forwards exactly that). Diagnose may run before, during or
independently of an SDLC run — but never mixed with one: while it runs, the SDLC state machine
is untouched.

## Procedure (7 steps)

### Step 1 — Init

```bash
python {CLI} diag init --project-root {PROJECT_ROOT} --symptom "<symptom>"
# Returns: {diag_id, diag_path, created}
```

Creates `{PROJECT_ROOT}/agent_docs/diagnostics/<slug>-<timestamp>/` with `diag.json`
(`diag_id`, `symptom`, `scope`, `created_at`, `status: "running"`, `verdict: null`). Store
`diag_path` as `{DIAG_PATH}`. Optional `--scope a,b` restricts the repos the diag investigates.

### Step 2 — Prepare the prompt

```bash
python {CLI} diag prepare --diag-path {DIAG_PATH} --project-root {PROJECT_ROOT}
# Returns: {prompt, agent: "omni-sw-diag", model, diag_path}
```

`prompt` is the full entry contract below; `model` is resolved from the `diagnose:diag` key in
`models.json` (null = inherit the session model).

### Step 3 — Spawn

```js
subagent({ agent: "omni-sw-diag", task: prompt, cwd: {PROJECT_ROOT}, ...(model ? { model } : {}) })
```

### Step 4 — Pre-gate + marker (always, before routing)

1. `git status --porcelain` in `{PROJECT_ROOT}`.
2. Any new/modified file OUTSIDE `agent_docs/diagnostics/<diag-id>/` → `git checkout --` the
   tracked ones, delete the untracked ones, discard the diagnosis, log `VIOLATION`, and
   re-dispatch the diag ONCE (or stop and tell the user).
3. No recognized `[DIAG:*]` marker → re-prompt once asking for the marker; persisting → `FAILED`.

### Step 5 — Record the verdict

```bash
python {CLI} diag verdict --diag-path {DIAG_PATH} --marker <X>
# Markers: FIX_LOCAL | NEW_STORY | HANDOFF | NEEDS_INFO | VIOLATION | FAILED
```

The CLI validates coherence and appends the ledger line.

### Step 6 — Route by verdict

| Verdict | Precondition (enforced by `diag verdict`) | Orchestrator action |
| ------- | ------------------------------------------ | --------------------- |
| `FIX_LOCAL` | `DIAGNOSIS.md` present with frontmatter `confidence != low` | TL hotfix: spawn/resume TL with `DIAGNOSIS.md` (§3 H1 + §7) as contract, the exact `arquivo:linha`, and the rule "surgical change: only what H1 requires". TL applies the fix, runs build + existing tests, and replies `[HOTFIX:APPLIED]` or `[HOTFIX:ESCALATE]` (escalate → treat as `NEW_STORY`). Afterwards: `quality check` + CHANGELOG entry (1 pass) + record. |
| `NEW_STORY` | `DIAGNOSIS.md` present | `python {CLI} backlog add`: bug story with the §7 title/ACs/component, context = DIAGNOSIS §1–§3 + artifact path. Then the normal lite vs full flow; Specify/Design prompts reference the `DIAGNOSIS.md`. |
| `HANDOFF` | `DIAGNOSIS.md` + `REPORT.md` present | Nothing is changed in code, no story is created. Report to the user: verdict summary, `REPORT.md` path, suggested recipient. The return cycle is manual — the user re-runs diagnose with the third party's answer. |
| `NEEDS_INFO` | `DIAGNOSIS.md` present | Surface the diag's `[QUESTIONS]` via `ask_user_question` (notify input-needed first) and resume the SAME diag session with the answers. Max 2 rounds. |
| `VIOLATION` / `FAILED` | — | Tell the user what happened (write-boundary breach / no marker). Nothing else is retried automatically beyond the anti-loop limits. |

### Step 7 — Report to the user

Verdict, artifact paths (`DIAG_PATH/DIAGNOSIS.md`, `REPORT.md` when HANDOFF), what was done,
and what the user must carry forward (run the verification steps, take `REPORT.md` to the third
party, answer pending questions).

## Entry prompt contract (what `diag prepare` builds — verify before spawning)

```
Symptom: <texto do usuário, verbatim>
DIAG_PATH: {PROJECT_ROOT}/agent_docs/diagnostics/<slug>-<timestamp>/
Project root: {PROJECT_ROOT}
Repos in scope: <lista>
Evidence provided by the user: <logs/trechos/valores — ou "none">
Constraints: read-only on application code; write only under DIAG_PATH; no bash; scripts never executed by you.
Deliverable: DIAG_PATH/DIAGNOSIS.md (+ DIAG_PATH/REPORT.md if verdict=HANDOFF; + DIAG_PATH/scripts/* optionally)
Final message: concise summary, artifact paths, and exactly one [DIAG:*] marker.
```

## Anti-loop limits

- Max **1** diag re-dispatch (write-boundary `VIOLATION` or missing marker → `FAILED`).
- Max **2** `NEEDS_INFO` rounds; after that, stop and hand the open questions to the user.
- Max **1** hotfix: after `[HOTFIX:ESCALATE]` → `NEW_STORY`, nothing else is attempted in this diagnose.
- The diag never re-executes by itself.

## What diagnose does NOT write

- The SDLC `STATE.json` — no `state init/update/checkpoint`, no `gate-record`, no `phase prepare/next`.
- `decision.py` records (the valid phases/agents sets are closed).
- Backlog entries — the orchestrator itself adds the `NEW_STORY`.
- Anything outside `agent_docs/diagnostics/<diag-id>/` (enforced by the pre-gate in Step 4).
