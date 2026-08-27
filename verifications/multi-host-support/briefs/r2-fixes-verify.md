# CONCERN 5 (round 2): the fixes — is every confirmed finding actually closed?

You are an INDEPENDENT, ADVERSARIAL verifier. Repo:
`/Volumes/X10 Pro/DEV Projects/Agent Link/agent-link`, branch
feat/antigravity-support, current HEAD. An earlier round confirmed findings
that have since been fixed. Your ONLY job: re-derive each repro against the
CURRENT code and report closed/not-closed. Do not hunt for new bugs (other
briefs do that); do not trust the fix commits' messages.

Reproduce each with real probes (fixture HOMEs under /tmp,
`.venv/bin/python`, the StubDaemon pattern from tests/test_hook_antigravity.py):

1. DOCTOR CRASHES (was: AttributeError/RecursionError/UnicodeDecodeError on
   mcpServers-as-list, top-level array, 200k-deep nesting, invalid UTF-8 in
   ~/.omp/agent/mcp.json and ~/.gemini/config/mcp_config.json):
   `link.install.registration_problems()` and `switched_off_problems()` must
   return lists without raising for every shape.
2. INSTALLER REFUSALS (was: ValueError/UnicodeDecodeError escaping
   install_omp/install_antigravity; half-install writing the extension after
   a refused MCP merge): for each broken shape, install must report, not
   raise, leave the file byte-identical, and write NO extension under
   `<agentdir>/extensions/`.
3. BACKUP RACE (was: exists-then-copy letting a second run back up a
   post-write config): inspect `backup_once` — the create must be O_EXCL;
   pre-create the backup target and confirm a second call keeps it.
4. SYMLINK (was: atomic replace destroying a symlinked mcp.json): symlink to
   a real file, install, confirm the symlink still IS a symlink and the real
   file gained the merge.
5. HOME GUARD (was: Antigravity hook fetching with no/dangling --home):
   run link/hook_antigravity.py with `--event stop` and NO --home against a
   stub daemon — zero connections, empty stdout, exit 0. Same for
   `--home --event stop`.
6. POST-FETCH OUTPUT (was: lone surrogate raising UnicodeEncodeError after
   the fetch; broken pipe silent): `safe_print` in link/hook_notify.py —
   write a surrogate-carrying notice through it and confirm output lands.
   Confirm hook_antigravity uses it for non-empty answers.
7. TIMEOUT SIGNAL (was: timed-out fetch indistinguishable from empty): stub
   daemon answering in ~1.2 s; the hook must still exit 0 with `{}` but say
   on stderr where the messages are.
8. SHADOW ISOLATION (was: workspace `link/` dir shadowing the module or
   executing planted code): create /tmp/shadow/link/__init__.py that raises,
   run the antigravity hook command form (`python -I -X utf8 -m
   link.hook_antigravity ...`) from /tmp/shadow — must not execute the
   planted file. Also confirm the OMP template spawns with `-I` and
   `cwd: EXT_DIR`.
9. LATE STEER (was: steer after stream-end marooned): inspect `deliver()` in
   the generated template — the `late` switch to triggerTurn on isIdle.

Output template:

```
VERDICT: GO | NO-GO   (NO-GO if any item is not closed)
METHOD: <one sentence>
CLOSED: <n>/<9>
FINDINGS:
- [#n] closed | NOT CLOSED — evidence
CAVEATS:
- ...
```
