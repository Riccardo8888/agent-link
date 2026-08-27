# CONCERN 3: the generated OMP extension — delivery, isolation, lifecycle

You are an INDEPENDENT, ADVERSARIAL verifier. Repo:
`/Volumes/X10 Pro/DEV Projects/Agent Link/agent-link` (branch
feat/antigravity-support). Verify only this concern; the Python installer's
merge behaviour and the Antigravity hook are OUT OF SCOPE.

THE ARTIFACT: `link/omp_extension_template.ts` becomes
`~/.omp/agent/extensions/agent-link/index.ts` (see `omp_extension_source` in
link/install.py). It runs inside the real omp (Bun) process. OMP's own
source is at
`/Users/maxbissolati/.opensrc/repos/github.com/can1357/oh-my-pi/17.3.5/packages/coding-agent`
— check any API claim you doubt against it (src/extensibility/extensions/{loader,runner,types}.ts,
src/extensibility/shared-events.ts, src/config/settings-schema.ts).

SETTLE:
1. DELIVERY: the extension's only fetch is the spawned Python hook
   (`--home LINK_HOME`); its stdout becomes the notice. Each delivery path —
   before_agent_start/tool_result steer, session_stop
   `{continue, additionalContext}`, wake-exit-0 `{triggerTurn:true}` —
   must land the notice in front of the MODEL. Is `sendMessage` content
   model-visible per OMP source? Is `session_stop`'s `additionalContext`?
   (Check how the session consumes SessionStopEventResult.)
2. ISOLATION: LINK_HOME/CTRL_PORT are baked constants; childEnv() overrides
   the ambient environment. Can any spawn resolve to a different home?
3. LIFECYCLE: wake child respawn rules (250 ms after exit 1, 30 s after
   spawn error, immediate after exit 0) — worst-case spawn rate if the CLI
   exits 0 instantly in a loop (e.g. corrupt daemon.json)? Is there a cap?
   session_shutdown cleanup — any leaked child/timer path? Does
   `link.cli wake --timeout 20` self-terminate if the parent dies (so no
   permanent orphan)?
4. BUDGET: handlers spawn python (~100-300 ms). Does OMP AWAIT these
   handlers in a way that adds that latency to every turn/tool call
   (check runner.ts emit + its callers)? Is that acceptable vs the claim
   "never block longer than ~300 ms"? The spawn timeout is 2000 ms —
   reconcile.
5. KILL RACE: SPAWN_TIMEOUT_MS kills the hook child mid-run. The hook's
   fetch (marks read) happens before it writes stdout — a kill between
   those destroys messages. When can total hook runtime exceed 2 s (python
   cold start ~100 ms, inbox 300 ms cap)? Daemon START? (fetch_inbox never
   starts the daemon — verify.) Judge the real risk.
6. LOADABILITY: generate the extension into a fixture
  (`PI_CODING_AGENT_DIR=/tmp/<fixture> HOME=/tmp/<home> .venv/bin/python -m
   link.install --agent omp --dev --self-test none --no-diagnostics --quiet`)
   and run the REAL omp against it: `PI_CODING_AGENT_DIR=/tmp/<fixture>
   HOME=/tmp/<home> /opt/homebrew/bin/omp -p "Reply OK"` — must load without
   errors and not crash. NEVER point these at the real home dirs.

VERDICT: GO or NO-GO for THIS CONCERN ONLY, same output template
(VERDICT / METHOD / counts / FINDINGS / CAVEATS).
