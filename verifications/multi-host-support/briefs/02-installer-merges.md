# CONCERN 2: the installer cannot break an existing setup

You are an INDEPENDENT, ADVERSARIAL verifier. Repo:
`/Volumes/X10 Pro/DEV Projects/Agent Link/agent-link` (branch
feat/antigravity-support). Verify only this concern; hook delivery channels
and the OMP extension's runtime behaviour are OUT OF SCOPE.

WHAT MUST HOLD: the installer edits live config files. On real machines:
`~/.omp/agent/mcp.json` already contains an `open-computer-use` entry that
must survive; `~/.gemini/config/mcp_config.json` ships as a ZERO-BYTE file;
`~/.gemini/config/hooks.json` may hold other people's named hooks
`{"lint-checker": {"PostToolUse": [{"matcher": "...", "hooks": [...]}]}}`;
every touched file gets one `.claude-link-backup` (first touch only);
unparseable non-empty files must be refused, never overwritten; writes must
be atomic.

IN SCOPE (link/install.py unless said):
- `edit_json` (empty_is_object path), `backup_once`, `write_text` (and
  `link/util.py::atomic_write_text`)
- `install_omp`, `install_antigravity`, `omp_extension_source`
- `mcp_entry`, `detect_agents`, `parse_agents`, `HOSTS/HOST_LINK_HOMES/HOST_CTRL_PORTS`
- `registration_problems`, `switched_off_problems` (doctor must never traceback)
- `tests/test_install_hosts.py` — do the tests pin the preservation claims?

SETTLE (re-derive, run probes with fixture HOMEs; pattern:
`os.environ["HOME"]=tmp; importlib.reload(link.install)`):
1. Can any input (BOM, array top-level, trailing bytes, valid-then-garbage)
   make edit_json write over a file it should refuse? Is the zero-byte
   exception reachable ONLY where intended (OMP mcp.json, both Antigravity
   files)?
2. Re-run idempotence: does a second run ever clobber the pristine backup
   or stack a second hook/extension/entry?
3. Generated `index.ts`: for python paths containing spaces, quotes,
   backslashes, unicode — is the embedded literal still valid TypeScript?
   (json.dumps escaping vs TS string grammar; check U+2028/U+2029.)
4. Unknown host via any path into mcp_entry/diagnostics — KeyError reachable
   from user input (`--agent` string, weird detection)?
5. `switched_off_problems` / `registration_problems` on: missing files,
   directories where files belong, JSON arrays, numbers at top level,
   mcpServers as a list — any unhandled exception?
6. Ports: exactly four distinct ports and homes; is any default shared?
7. Atomicity: can a concurrent reader observe a truncated JSON?

VERDICT: GO or NO-GO for THIS CONCERN ONLY, same output template as the
other briefs (VERDICT / METHOD / counts / FINDINGS / CAVEATS).
