# CONCERN 4: are the new tests honest evidence?

You are an INDEPENDENT, ADVERSARIAL verifier. Repo:
`/Volumes/X10 Pro/DEV Projects/Agent Link/agent-link` (branch
feat/antigravity-support). Verify only this concern. Implementation defects
are other briefs' business; yours is whether the TESTS can be trusted.

IN SCOPE:
- `tests/test_hook_antigravity.py`, `tests/test_install_hosts.py` (new)
- their interaction with `link/hook_antigravity.py`, `link/hook_notify.py`,
  `link/install.py`

SETTLE:
1. Run: `.venv/bin/python -m pytest tests/test_hook_antigravity.py
   tests/test_install_hosts.py -q` — record the exact numbers.
2. For each of these claims, find the test that pins it and judge whether
   the assertion could pass while the claim is FALSE (false-pass hunting):
   a. Stop answer carries the peer's words in `reason`
   b. PostInvocation answer carries them in injectSteps[0].userMessage
   c. an unknown event never fetches (the stub records connections)
   d. the hook reads only the home passed by argument even when
      CLAUDE_LINK_HOME points elsewhere
   e. OMP mcp.json merge preserves `open-computer-use`
   f. a zero-byte mcp_config.json is accepted
   g. other people's named hooks survive our hooks.json write
   h. four hosts have four distinct homes/ports, and no host's hook is
      wired to another host's home
   i. the generated extension pins steer/session_stop/triggerTurn delivery
3. Mutation-check at least TWO of the above yourself: temporarily break the
   implementation the way a regression would (edit, run the specific test,
   `git checkout -- <file>` to restore). Report which tests went red. If a
   mutation does NOT turn a test red, that is a finding.
4. Coverage gaps a reviewer would flag: what ISN'T tested that the brief's
   six-per-host list demanded (config-writer / model-channel / quiet /
   budget / --home isolation / multi-host coexistence)? For each gap, say
   whether another test or the empirical record covers it, or it is a real
   gap.
5. The StubDaemon harness: does it actually speak the daemon control
   protocol the real client uses (token from daemon.json, line-delimited
   JSON), or a mock that would pass even if the client changed protocol?

VERDICT: GO or NO-GO for THIS CONCERN ONLY (NO-GO if a load-bearing claim
has no test that can fail). Same output template (VERDICT / METHOD /
counts / FINDINGS / CAVEATS).
