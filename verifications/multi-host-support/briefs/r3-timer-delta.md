# CONCERN 3 (round 3): delta only — is the wake timer storm fixed?

You are an INDEPENDENT, ADVERSARIAL verifier. Repo:
`/Volumes/X10 Pro/DEV Projects/Agent Link/agent-link`, branch
feat/antigravity-support, current HEAD. This is a narrow DELTA brief: the
previous round confirmed a HIGH in `link/omp_extension_template.ts` — a
failed spawn emits both `error` and `close`, and independent per-handler
timer scheduling doubled the live timer count every 30 s backoff round
(exponential storm, reproduced by the verifier with attempts 3→7→15→63).
It was fixed by routing every respawn through one `scheduleWake()`
(clear-before-set) plus an `if (wakeChild) return` re-entrancy guard.

YOUR ONLY JOB: re-derive the storm repro against the CURRENT template and
report closed or not. Steps:
1. Extract `spawnWake`, `scheduleWake`, `stopWake`, the `error`/`close`
   handlers and the constants verbatim from the current
   `link/omp_extension_template.ts` into a /tmp harness (compress
   WAKE_BACKOFF_MS for observability exactly as the previous round did).
2. Simulate the failing interpreter (`spawn("/no/such/python")`-class) and
   count distinct scheduled timers and spawn attempts across several
   backoff rounds. The previous storm showed 6→14→30→126 scheduled timers;
   the fixed shape must be flat (one live timer, one child attempt per
   round) no matter how many events a dying child emits.
3. Also cover: a child that emits `close` only (normal window expiry), a
   child that emits `error` only, and shutdown mid-backoff (no stray
   spawns after `shuttingDown`).
4. Check the `deliver()`-on-exit-0 path still fires exactly once per
   exit-0.

OUT OF SCOPE: everything else (delivery semantics, installer, hook
internals — all verified in other rounds).

Output template:

```
VERDICT: GO | NO-GO
METHOD: <one sentence>
CLOSED: yes|no
FINDINGS:
- [SEVERITY] <claim> — <evidence> — confirmed|refuted
CAVEATS:
- ...
```
