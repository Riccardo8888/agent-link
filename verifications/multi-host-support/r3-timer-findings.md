# Round 3, Concern 3 (delta): wake timer storm — closed or not?

- Date: 2026-08-18
- Repo: `/Volumes/X10 Pro/DEV Projects/Agent Link/agent-link`, branch `feat/antigravity-support`
- HEAD: `3cc96a4e7a2392e7e3a91bd7ce05d76bd3c419d5` (working tree clean for the audited file)
- Target: `link/omp_extension_template.ts` — wake loop (`spawnWake`, `scheduleWake`, `stopWake`, `error`/`close` handlers, `session_shutdown`)
- Scope: delta only. Delivery semantics, installer, hook internals verified in other rounds.

```
VERDICT: GO
METHOD: Byte-identical extraction of the wake loop into a /tmp Node harness with
instrumented setTimeout/clearTimeout, driven through real failing/succeeding
children and synthetic event shapes, plus a pre-fix control to prove the
instrument still detects the storm.
CLOSED: yes
FINDINGS:
- [HIGH] (previous round) Failed spawn emits BOTH `error` and `close`, and
  independent per-handler timer scheduling doubled live timers every backoff
  round (exponential storm) — CURRENT template is flat: real ENOENT interpreter
  ran 12 spawn attempts in 700 ms, 24 scheduleWake calls (exactly 2 per attempt,
  proving both handlers fired for every dying child), peak simultaneously-live
  wake timers = 1, steady-state live = 1, all delays 60 ms (backoff). One live
  timer, one child attempt per round — refuted against current code
- [HIGH] Storm control (same harness minus ONLY the
  `if (wakeTimer) clearTimeout(wakeTimer);` line, i.e. the pre-fix shape):
  same 700 ms window produced 1075 spawn attempts, 2150 scheduleWake calls,
  peak 1076 live timers — exponential storm re-derived. Confirms the harness
  would have caught the bug, and that clear-before-set is precisely what kills
  it — confirmed (control only; not present in shipped code)
- [INFO] Multi-event absorption: a child emitting `error` + `close` + `close`
  in one burst (more events than any real child produces) schedules 3 timers
  per burst; live count never exceeds 1, attempts grow exactly +1 per round —
  confirmed
- [INFO] `close`-only paths select the right delay: code 1 with lived < 2000 ms
  (fast failure) schedules the 60 ms backoff; code 1 with lived >= 2000 ms
  (normal window expiry) schedules the 250 ms fast respawn; code 0 delivers and
  schedules 250 ms. Exactly one timer in every case — confirmed
- [INFO] Shutdown mid-backoff leaves no stray spawns: with a respawn timer
  pending, `session_shutdown` clears it (attempts frozen, live 0 after 300 ms);
  with the wake child still alive, `stopWake` kills it and a late `close`
  after shutdown schedules nothing (schedule count stays 0 — the
  `shuttingDown` guard in the close handler and the `if (wakeChild) return` /
  `if (shuttingDown) return` guards in spawnWake hold) — confirmed
- [INFO] `deliver()`-on-exit-0 fires exactly once per exit-0: real rounds with
  a child exiting 0 every time gave attempts = 2, hook fetches = 2,
  sendMessage calls = 2 (1:1); synthetic exit-0 delivered
  `agent-link notice: synthetic inbox` once with `{ triggerTurn: true }` —
  confirmed
- [INFO] Wake args verified passing through WAKE_WINDOW_S: first spawn args
  `["-I","-X","utf8","-m","link.cli","wake","--timeout","20"]` — confirmed
CAVEATS:
- WAKE_BACKOFF_MS compressed 30000 -> 60 ms for observability (the previous
  round's method). The 250 ms and 2000 ms literals inside spawnWake are
  untouched. Compression only accelerates round cadence; it does not change
  the scheduling topology the round audits.
- Installer placeholders (`__AGENT_LINK_PYTHON__` etc.) are not valid JS and
  were replaced with harness values; the wake-loop statements extracted are
  byte-identical to the template (verified by diff: lines 40, 57-105,
  107-140, 142-166, 168-314).
- Synthetic scenarios (error-only, duplicate close) substitute the `spawn`
  binding with event-controllable fakes to reach event shapes real processes
  cannot; the scheduleWake/stopWake/spawnWake/handler code under test is
  verbatim.
- The storm control models the pre-fix bug by deleting only the clear-before-set
  line (re-entrancy guard retained). With the compressed backoff it packs many
  doubling rounds into 700 ms, so absolute numbers (1075 attempts) exceed the
  previous round's 3->7->15->63 cadence observed at 30 s rounds; the shape
  (attempts ~ schedules/2, live doubling per round) matches.
- Harness ran on Node v22.23 (--experimental-strip-types); OMP itself executes
  extensions under Bun. The property the fix depends on (a failed spawn emits
  both `error` and `close`) was observed directly on this runtime, and the
  storm control proves the instrument detects the doubling here regardless.
- Absolute attempt counts vary with machine load; the asserted invariants
  (peak live = 1, +1 attempt per round, sent:exit0 = 1:1, no post-shutdown
  spawns) are load-independent.
```

## Evidence detail

Harness: `/tmp/al_r3/harness_fixed.ts` (deleted after this run) assembled as
`prelude (instrumentation) + sed-extracted template body + driver`; extraction
byte-fidelity proven with `diff` against the template ranges. The old-shape
control `harness_old_noclear.ts` differs from the fixed harness by exactly one
deleted line (verified by `diff`).

| Scenario | Shape | Result |
|---|---|---|
| R_enoent (real `/no/such/agent-link-python-xyz`) | fixed | 12 attempts, 24 schedules (2/attempt: error+close both fire), peak live 1, delays all 60; post-shutdown frozen |
| R_enoent | old (no clear) | 1075 attempts, 2150 schedules, peak live 1076 — storm |
| E_error_only (synthetic) | fixed | 3 rounds: 1 schedule/round, live <= 1, attempts +1/round; shutdown stops |
| E_close_fast (code 1, lived < 2 s) | fixed | one timer, delay 60 (backoff), one respawn |
| E_close_window (code 1, lived >= 2 s) | fixed | one timer, delay 250 (fast respawn, no backoff) |
| E_close0 (synthetic exit 0) | fixed | 1 hook fetch, 1 sendMessage (`triggerTurn: true`), one 250 ms timer |
| E_multi (error+close+close per burst) | fixed | 3 schedules/burst, live never > 1, attempts +1/round |
| E_shutdown_pending | fixed | timer cleared at shutdown; no spawn after 300 ms |
| E_shutdown_alive | fixed | child killed (kill=1); late close schedules nothing |
| R_exit0 (real, exits 0 each round) | fixed | attempts 2 : deliveries 2 (1:1), peak 1, delays [250, 250] |
| R_expire (real, 2.15 s window, exit 1) | fixed | 3 attempts, delays [250, 250] (window expiry respawns fast), peak 1 |

Conclusion: the round-2 HIGH is closed at HEAD `3cc96a4`. Routing every respawn
through the single clear-before-set `scheduleWake()` plus the re-entrancy and
shutdown guards bounds the loop to one live timer and one child attempt per
round under every event shape tested, including the exact failing-interpreter
repro that produced the original storm.
