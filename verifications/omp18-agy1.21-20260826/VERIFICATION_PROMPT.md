# Independent adversarial verification — agent-link on OMP 18.0.6 / Antigravity 1.1.21

You are an INDEPENDENT, ADVERSARIAL verifier. Another model (GLM, via ZCode) did the
implementation and the live testing below and claims it is done and correct. Do not trust
it. Re-derive what you can, attack the reasoning, and return GO or NO-GO **per concern**.

Repo: `/Volumes/X10 Pro/DEV Projects/Agent Link/agent-link`, branch `antigravity-omp-support`
(HEAD `cfbdad7`), with TWO uncommitted working-tree changes under review:
- `link/omp_extension_template.ts` (the fix under review)
- `tests/test_install_hosts.py` (the regression test under review)

If you can read files, read them. If tool use is denied, verify against the excerpts below —
they are verbatim from the working tree at verification time.

## What the system is

agent-link is a daemon+CLI that lets AI agents on different machines exchange messages via
a git-backed channel. Harness integrations: an OMP extension (TypeScript, discovered from
`~/.omp/agent/extensions/`), an Antigravity hooks entry (`~/.gemini/config/hooks.json`), and
per-harness MCP servers. Prime directive: **fetching marks messages read, so any delivery
path that can silently drop a message after fetching it destroys that message.**

## Background facts (verified empirically 2026-08-26, omp 18.0.6, agy 1.1.21)

1. OMP 18.0.6 auto-loads `~/.omp/agent/extensions/*/index.ts` — a canary extension wrote a
   marker file at load; `require("child_process")` works inside it.
2. On OMP 18.0.6, `api.sendMessage(...)` is accepted and then **silently dropped** in every
   tested variant: steer `{deliverAs:"steer"}`; plain `{role,content}`; custom
   `{customType,content,display:true}`; with `{triggerTurn:true}`; alone; batched. The model
   never sees the content (5 separate live probes; model replied only "READY" each time).
3. On OMP 18.0.6, a `session_stop` handler returning `{continue:true, additionalContext:X}`
   DOES reach the model: the model quoted X verbatim in its continued turn (live probe).
4. Antigravity 1.1.21: PostInvocation/Stop hooks work end-to-end — a token
   (`HOOKTEST-K7QM42`) sent through the git channel appeared in the AG inbox unread and was
   quoted back by gemini-3.7-flash-high in a 3-turn `-p` run (injectSteps+force_continue
   fired). Same result as the original 1.1.13 verification.
5. The install merge preserves `open-computer-use` in `~/.omp/agent/mcp.json` byte-identically
   (verified pre/post install, twice).

## CONCERN 1 — the steer-channel fix (the main change)

Claim: removing every `api.sendMessage` path from the OMP extension and delivering only via
`session_stop` `{continue:true, additionalContext}` is the correct root fix, and no
fetch-then-drop path remains in the generated extension.

The new template (excerpt, `link/omp_extension_template.ts`):

```ts
	api.on("session_stop", async () => {
		const notice = await inboxNotice(log);
		if (!notice) return undefined;
		return { continue: true, additionalContext: notice };
	});
```

- `inboxNotice(log)` spawns the Python hook (`link.hook_notify`), which fetches (marks read)
  and prints the rendered notice; empty output when nothing new.
- The wake loop, on wake-child exit 0 (message arrived while idle), now only LOGS and does
  NOT fetch: "held for the next session_stop".
- `before_agent_start` / `tool_result` handlers were REMOVED entirely.
- `api.sendMessage` appears nowhere; `registerMessageRenderer` and `MESSAGE_TYPE` removed.

Attack surfaces you should consider:
- Is any remaining path still fetch-then-maybe-drop? (e.g. session_stop timeout: the handler
  spawns Python (~300ms budget, 4s kill timer). OMP 18 changelog strings mention stop-handler
  timeouts — if OMP times the handler out AFTER the fetch consumed messages but BEFORE the
  return value is honored, is the message destroyed? What does the design owe in that case,
  and does the current code or its documentation acknowledge it?)
- Unbounded loop risk: message arrives → stop → continue with notice → model stops again →
  fetch empty → stop. Is termination guaranteed? What if the notice render is non-empty for
  a message that keeps re-delivering?
- The extension still registers `/link` (human command) and the wake loop. Dead weight or
  harmful?

## CONCERN 2 — the regression test

`tests/test_install_hosts.py::test_the_extension_delivers_through_the_channels_that_reach_the_model`
now pins:
```python
self.assertIn('api.on("session_stop"', source)
self.assertIn('{ continue: true, additionalContext: notice }', source)
self.assertNotIn("api.sendMessage", source)
self.assertNotIn('deliverAs: "steer"', source)
```
Is this pinning the right contract? Does any drift it should catch slip through (e.g.
reintroducing a fetch inside a dropped-event handler)?

## CONCERN 3 — the rebase conflict resolution (committed, `fccbc7e`)

`link/install.py` now has (excerpt):

```python
    seeded_ports = {
        "claude": (CLAUDE_LINK_HOME, CLAUDE_CTRL_PORT),
        "codex": (CODEX_LINK_HOME, int(CODEX_CTRL_PORT)),
    }
    for name, install_one in (
        ("claude", install_claude), ("codex", install_codex),
        ("omp", install_omp), ("antigravity", install_antigravity),
    ):
        if name not in agents:
            continue
        if name in seeded_ports:
            home, port = seeded_ports[name]
            seed_home_ctrl_port(home, port, out)
        try:
            install_one(python, args.skip_hook, out, as_module)
        except OSError as exc:
            out.fail(f"{name}: {exc}")
```

Upstream (PR #2) seeds each home's ctrl port before install; the branch wrapped installs in
a per-host try/except. The combination keeps both. Check: seeding happens inside the loop
before each install; OMP/antigravity homes are NOT seeded here (is that correct? where do
their ports get written?); a failing host reports and later hosts still run.

## CONCERN 4 — installer merge safety (open-computer-use)

`install_omp` merges into `~/.omp/agent/mcp.json` via `edit_json(..., empty_is_object=True)`:
pop "agent-link"/"claude-link", set `servers["agent-link"] = mcp_entry(...)`. Claim: existing
servers (open-computer-use) survive byte-identically, verified live twice. Also
`install_antigravity` adds `entry["disabled"] = False`. Any way a user's config is lost?

## Required checks (run what you can; if shell is denied, reason from excerpts)

- `cd "/Volumes/X10 Pro/DEV Projects/Agent Link/agent-link" && .venv/bin/python -m pytest tests/test_install_hosts.py -q`
  → expect 48 passed (or 59 with test_hook_notify.py).
- `grep -c "api.sendMessage" link/omp_extension_template.ts` → 0
- `grep -n "session_stop" link/omp_extension_template.ts` → handler present once

## Verdict rules

- GO only if the concern's claim holds after your attacks; NO-GO with a concrete finding.
- A finding MUST have: file:line, a repro or a precise reasoning chain, and a fix direction.
- Do NOT invent missing features as findings; scope is the four concerns above.
- Output template (per concern):

```
CONCERN n: <name>
VERDICT: GO | NO-GO
METHOD: <one sentence: how you reached this — read source / ran tests / probed live>
FINDINGS: <numbered list or "none">
CAVEATS: <anything you could not verify and why>
```

End with `OVERALL: GO | NO-GO`.
