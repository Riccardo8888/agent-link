# FINDINGS LOG — multi-host support verification

Cumulative record across rounds. Findings + repro + root cause + fix commit.
Tally by component per round, not just totals.

## Pre-loop evidence (2026-08-18)

- Baseline upstream suite reproduced before any change: 487 passed, 22
  skipped, 1 warning (pre-existing SyntaxWarning, upstream's), 3 subtests,
  7:54 on this machine.
- Delivery channels verified EMPIRICALLY against the real harnesses before
  writing hook code (per BUILD_BRIEF §2):
  - Antigravity agy 1.1.13: PostInvocation `injectSteps:[{userMessage}]` +
    `terminationBehavior: force_continue` → model quoted token.
  - Antigravity agy 1.1.13: Stop `{decision:"continue", reason}` → model
    quoted token from reason; loop continued.
  - Antigravity hooks.json schema is NAMED hooks (top-level keys are hook
    names) — the flat event-name shape from the docs does NOT load
    (`loaded 0 named hooks from 1 hooks.json file(s)`). Docs corrected in
    code comments.
  - Antigravity spawns MCP servers eagerly and HONORS the `env` field in
    mcp_config.json (probe: injected AL_PROBE_VAR reached the child).
  - OMP 17.3.5: `api.sendMessage({customType, content}, {deliverAs:"steer"})`
    at before_agent_start → model quoted token.
  - OMP 17.3.5: session_stop `{continue:true, additionalContext}` → model
    quoted token; session continued.
  - OMP `--no-extensions` is a CLI flag, NOT a persisted setting (contrary
    to BUILD_BRIEF's assumption) — no config for doctor to read; documented
    in switched_off_problems instead.
- End-to-end (isolated fixture, real binaries): ryan-peer CLI → local bare
  git transport → omp daemon → generated extension (native discovery, no
  config edit) → python hook fetch → sendMessage steer → GLM model quoted
  `E2E-MARKER-7f3a` and correctly treated the fenced peer content as data.
- Tests proven able to fail: 5 deliberate mutations (stop-answer delivery,
  --home isolation, mcp.json merge, triggerTurn wake channel, unknown-event
  fetch guard) each turned the covering test red; reverted green.

## Round 0 — in-house red team (same-model, parallel)

Dimensions dispatched:
1. Message-swallowing / delivery-channel correctness (agent A)
2. Installer safety / config preservation (agent B)
3. Process lifecycle / resources / latency (agent C)

Status: in flight.

Full suite after all changes: **529 passed, 22 skipped, 3 subtests, 6:19** —
baseline 487 + 42 new, zero regressions.

## Round 1 — independent verifier (GLM-5.2 via omp)

Status: pending red-team triage.
