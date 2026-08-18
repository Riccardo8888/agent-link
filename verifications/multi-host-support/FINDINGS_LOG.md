# FINDINGS LOG — multi-host support verification

Cumulative record across rounds. Findings + repro + root cause + fix commit.
Tally by component per round, not just totals.

## Pre-loop evidence (2026-08-18)

- Baseline upstream suite reproduced before any change: 487 passed, 22
  skipped, 1 warning (pre-existing SyntaxWarning, upstream's), 3 subtests,
  7:54 on this machine.
- Delivery channels verified EMPIRICALLY against the real harnesses before
  writing hook code (per BUILD_BRIEF §2): Antigravity injectSteps +
  force_continue; Antigravity Stop reason on a continued loop; OMP
  sendMessage steer; OMP session_stop {continue, additionalContext}. All
  four: model quoted the token.
- Antigravity hooks.json is NAMED hooks (docs' flat shape loads zero hooks);
  MCP servers spawn eagerly and the `env` field is honored; mcp_config.json
  ships zero-byte. OMP's `--no-extensions` is CLI-only, not persisted.
- End-to-end (isolated fixture): CLI peer → bare-git transport → daemon →
  natively-discovered extension → python hook → sendMessage steer → model
  quoted E2E-MARKER and treated the fence as data.
- Tests proven able to fail: 7 mutations across the rounds, each red.

## Round 0 — in-house red team (same-model, parallel)

**install.py: 3 CRITICAL / 3 HIGH / 3 MEDIUM / 5 LOW (all reproduced)**
- C1/C2 doctor AttributeError on mcpServers-as-list / top-level array →
  FIXED 82429eb (read_json_object + isinstance guards)
- C3 RecursionError escapes except-ValueError → FIXED 82429eb
- H1 ValueError from mutate escapes installer (crash, aborts later hosts) →
  FIXED 82429eb (refuse-and-return)
- H2 UnicodeDecodeError on read → FIXED 82429eb
- H3 backup_once TOCTOU under concurrent runs → FIXED 82429eb (O_EXCL)
- M1 symlinked config replaced by regular file → FIXED 82429eb (realpath)
- M2 half-install after refused MCP merge → FIXED 82429eb (skip extension)
- M3 PermissionError/NotADirectoryError crash → FIXED 82429eb (per-host
  OSError catch in main)
- L1 BOM refused (safe refusal, documented); L2 PATH-fooling detection
  (documented); L3 relative PI_CODING_AGENT_DIR honored verbatim
  (documented); L4 managed hooks key replaced wholesale (by design); L5
  duplicate JSON keys collapsed (pre-existing ambiguity). Accepted as-is.
- Held under attack: edit_json never overwrote an unparseable file;
  atomicity (3307 concurrent reads, 0 partial); omp_extension_source
  injection-proof (11 hostile interpreter paths, deno-checked);
  mcp_entry KeyError unreachable; named-hook merge preserves third parties;
  agent-kind consumers all generic; sequential re-runs keep first backup.

**hook paths (swallowing): 2 CRITICAL / 4 HIGH / 2 MEDIUM (all reproduced)**
- F1 slow-daemon race (mark-read during dispatch, 0.3 s client budget, both
  hosts): hook-side stderr signal FIXED e8d9f51; protocol-level rollback is
  upstream's (posted to issue #1 as a comment)
- F2 lone-surrogate poison (daemon reply encode raises after mark-read;
  crash-loops wake child): hook-side safe_print FIXED e8d9f51; wake
  fast-fail backoff FIXED 306eb60; daemon-side encode hardening upstream's
  (stock clients cannot send it; posted to issue #1)
- F3 SPAWN_TIMEOUT_MS=2000 < hook worst case (~1.9 s) → FIXED 306eb60
  (4000 ms) + kill-after-fetch logging FIXED 64dfed1
- F4 OMP sendMessage failures are async, bypass the catch → documented in
  template comment FIXED 64dfed1 (cannot be caught; OMP reports to
  stderr/RPC itself; recovery via link_history)
- F5 OMP discards session_stop results (abort, generation change,
  continuation cap 8, subagent sessions) → ACCEPTED residual (OMP platform
  behavior; rare paths; recovery via link_history) — recorded as caveat
- F6 steer delivered after stream-end is marooned (no queue, no turn) →
  FIXED 64dfed1 (isIdle switch to triggerTurn)
- F7 workspace link/ dir shadows the module (silent dead hook; planted-code
  execution — verified: planted link/__init__.py EXECUTES without -I) →
  FIXED 64dfed1 (-I + cwd=EXT_DIR on OMP spawns; -I in the AG hook command;
  verified the shadow no longer executes)
- F8 stdout chunk-split corruption unreachable (<PIPE_BUF); U+2028 in
  Antigravity stdout unverifiable without the binary → caveats

## Round 1 — independent verifier (GLM-5.2 via omp, 4-brief fanout)

| concern | verdict | notes |
|---|---|---|
| 1 swallowing invariant | GO (0C/1H/2M) | H1+M2+M3 = the F1/F2-class findings; all fixed in e8d9f51 / 64dfed1 |
| 2 installer merges | GO (0C/0H) | ran pre-fix HEAD; the red team's crashes were fixed after |
| 3 OMP extension | TIMEOUT ×2 | brief too broad (live-omp probes) — re-split for round 2 |
| 4 test honesty | GO (0C/0H) | mutations independently reproduced red |

## Round 2 — delta verification (GLM-5.2, 2 narrowed briefs)

- r2-omp-extension-lifecycle: in flight
- r2-fixes-verify (all 9 confirmed findings closed?): in flight
