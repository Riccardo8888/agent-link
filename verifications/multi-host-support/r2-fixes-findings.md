# Round 2 — the fixes: is every confirmed finding closed?

Independent adversarial re-derivation of all nine round-1 findings against
branch `feat/antigravity-support`, HEAD `b68e00d`. Every item was re-probed
with fresh fixture HOMEs under `/tmp` (removed afterwards), the repo venv
(`.venv/bin/python`, agent-link 2.3.0 editable → the checked-out tree), and
the StubDaemon pattern from `tests/test_hook_antigravity.py`. No application
source file was modified; no git state changed.

## Summary

```
VERDICT: GO
METHOD: re-derived each round-1 repro with live probes (fixture HOMEs, stub
        daemons, shadowed cwd, byte-level file comparison) against HEAD
CLOSED: 9/9
```

## Item-by-item

### [1] Doctor crashes — CLOSED

Fixture HOMEs carrying every broken shape at the paths doctor reads
(`~/.omp/agent/mcp.json`, `~/.gemini/config/mcp_config.json`, plus skills so
`registration_problems` actually parses them):

| shape (in both OMP + AG configs) | `registration_problems()` | `switched_off_problems()` |
|---|---|---|
| `{"mcpServers": ["nope"]}` (list) | list, no raise | list, no raise |
| `[1, 2, 3]` (top-level array) | list, no raise | list, no raise |
| `[` ×200000 + `]` ×200000 | list, no raise | list, no raise |
| invalid UTF-8 (`\xff\xfe{\x9c`) | list, no raise | list, no raise |

Each run printed `RESULT: OK rp=list sp=list n=2` — the broken config reads
as "no entry", which is reported as a problem (the intended behaviour), and
nothing escapes. Root: `read_json_object` (link/install.py:282-303) catches
`(OSError, ValueError, RecursionError)`; UnicodeDecodeError is a ValueError.
The 200k-deep shape is genuinely the parser's depth limit (error text:
"Stack overflow … while decoding a JSON array").

### [2] Installer refusals — CLOSED

Ran `install_omp` / `install_antigravity` directly (skip_hook=False) in eight
fixture HOMEs (4 shapes × 2 targets). Every cell:

- `STATUS: RETURNED` — no exception, no SystemExit;
- config **byte-identical** after (sha256 before/after);
- failure **reported** on the Out channel (`X   … is not a JSON object;
  leaving it alone.` followed by `X   … the MCP server was not registered;
  skipping the extension too`);
- **no half-install**: `<agentdir>/extensions/` absent for OMP;
  `hooks.json` absent for Antigravity. The extension/hook write sits after
  the `edit_json` gate in both installers (install.py:1354-1376,
  1425-1454).

Root: `edit_json` (install.py:306-358) refuses on unreadable/not-JSON/not-
object before any write, and converts a ValueError from `mutate`
("mcpServers is not an object") into the same reported refusal.
See caveat 2 for the one benign leftover in the list shape.

### [3] Backup race — CLOSED

- Source: `backup_once` (install.py:255-258) creates the target with
  `os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)` and treats
  `FileExistsError` as "already backed up" — the create is exclusive, so two
  overlapping runs cannot both copy.
- Probe: config containing `POST-WRITE`, pre-existing
  `config.json.claude-link-backup` containing `PRISTINE` → second
  `backup_once` returns the target and the backup still reads `PRISTINE`
  (not clobbered with the post-write config). Fresh-target case: backup
  created once, unchanged by a third call.

### [4] Symlinked config — CLOSED

Fixture: `~/.omp/agent/mcp.json` → `~/dotfiles/mcp.json` (real file with a
neighbour server `keep`). Full `install_omp` run:

- `STILL-SYMLINK: True`; `os.readlink` unchanged
  (`…/dotfiles/mcp.json`); `os.path.samefile(link, real)` True. (An early
  probe line printed a false mismatch by comparing an unresolved `/tmp`
  path against `realpath`'s `/private/tmp` — macOS aliasing, not code.)
- The real file gained `mcpServers["agent-link"]` and kept `keep`;
  reading through the link shows the merged content.

Root: `edit_json` does `path = os.path.realpath(path)` before reading and
writing (install.py:326), so the atomic replace lands on the target file,
not over the link.

### [5] Antigravity HOME guard — CLOSED

Stub daemon parked at the *default* home (`$HOME/.claude/claude-link`) of a
fixture HOME, holding a message — the exact inbox a guardless hook would
have read and marked. Hook run as a script with a clean env (`PATH`, `HOME`
only):

| command | rc | stdout | stub connections |
|---|---|---|---|
| `hook_antigravity.py --event stop` | 0 | empty | 0 |
| `hook_antigravity.py --home --event stop` | 0 | empty | 0 |

Root: `main()` (hook_antigravity.py:99-101) returns before any fetch when
`home` is absent or itself a flag (`--home --event …`).

### [6] Post-fetch output — CLOSED

- Surrogate through `safe_print` directly (`-X utf8`): prints
  `alpha?omega`, rc 0, "SURVIVED" on stderr. Negative control — plain
  `print` of the same string raises `UnicodeEncodeError`, rc 1 — so the
  probe can detect the bug it is testing for.
- End-to-end: stub daemon returns a message whose body carries a lone
  surrogate (`sur\udcffrogate inside`). Hook (`--event stop`) exits 0,
  stdout is valid JSON, reason contains `sur?rogate inside`, no raw
  surrogate reaches stdout, stub saw exactly one fetch. So the fetched
  message lands despite the surrogate.
- Broken pipe: fake stdout buffer raising `BrokenPipeError` on write →
  nothing escapes, rc 0, stderr gets the recovery pointer
  (`could not write the notification after fetching … agent-link history
  has them`).
- Usage: hook_antigravity.py:121 wraps the non-empty answer in
  `safe_print(json.dumps(answer, ensure_ascii=False))` (plain `print("{}")`
  only on the nothing-fetched path, where nothing can be lost).

### [7] Timeout signal — CLOSED

Stub daemon holding a message and answering after 1.2 s (hook budget
0.3 s): hook exits 0, stdout exactly `{}`, and stderr says where the
messages are: `agent-link: daemon did not answer within 0.3s; if messages
were pending they are marked read -- `agent-link history` has them.`
Root: `fetch_inbox` (hook_notify.py:154-160) matches "did not answer" in
the client error and reports on stderr, which no host feeds the model.

### [8] Shadow isolation — CLOSED

- `/tmp/shadow/link/__init__.py` planted to print `PLANTED-CODE-RAN` and
  exit 66. **Negative control** (proving the probe detects shadowing):
  `python -X utf8 -m link.hook_antigravity …` from `/tmp/shadow` without
  `-I` → rc 66, `PLANTED-CODE-RAN` — the planted package wins.
- Real probe: `python -I -X utf8 -m link.hook_antigravity --home …
  --event stop` with cwd `/tmp/shadow` → rc 0, no planted output, and the
  genuine hook answered (`{"decision": "continue", …}`) from the installed
  package. Isolated mode drops cwd from `sys.path`.
- Template: `omp_extension_source()` output contains `"-I"` at all three
  spawn sites (inboxNotice, runCli, wake) and `cwd: EXT_DIR` at exactly 3
  (EXT_DIR = `import.meta.dir`, the extension's own directory).
- Antigravity's registered command also carries `-I -X utf8`
  (`antigravity_hook_command`, install.py:1398): verified by rendering it.

### [9] Late steer — CLOSED (by inspection, per the brief)

`deliver()` in link/omp_extension_template.ts:157-159: a steer delivery
(`deliverAs === "steer"`) that was not already turn-triggering, checked
after the fetch resolves via `isIdle()`, is re-issued with
`triggerTurn: true` — "a late steer is a lost message, a late turn is just
a late one". Both steer call sites (`before_agent_start`,
`tool_result`, template lines 180/183) pass
`() => ctx?.isIdle?.()`; the idle-wake path delivers with `triggerTurn:
true` unconditionally. Asserted present in the *generated* extension
source, not just the template.

## Caveats

1. Python's `errors="replace"` on **encode** substitutes `?` (0x3F), not
   U+FFFD (that is the decode side). A lone surrogate therefore lands as
   `sur?rogate inside`. This matches the code's own docstring ("costs a
   mangled character in an already-mangled message") and the invariant that
   matters: the message is delivered, exit 0.
2. In the `mcpServers`-as-list refusal, `edit_json` parses the file
   successfully and takes a backup *before* `mutate` raises the shape
   refusal — so a `.claude-link-backup` copy of the untouched file is left
   beside it. The config itself stays byte-identical and no extension is
   written; the leftover is a copy of the pristine file, i.e. the exact
   content a restore would want. Benign, but a reviewer may prefer the
   shape check before the backup.
3. Item 3's concurrent window was verified by source (O_EXCL) plus the
   pre-create probe, not by racing two live installer processes — the flag
   makes the interleaving moot (only one opener can win the exclusive
   create).
4. Item 9 was closed by inspection of the generated template as the brief
   instructs; no live OMP host was driven. `ctx?.isIdle?.()` degrades to a
   no-op on a host context without `isIdle`, in which case the steer keeps
   its original options — the pre-fix behaviour, not a regression.
5. `verifications/multi-host-support/r2-fixes-findings.events.jsonl` was
   already modified before this round started (harness event log) and an
   untracked `briefs/r3-timer-delta.md` appeared during the run (another
   brief's work); neither was touched by these probes. No tracked file was
   modified; all fixtures lived under `/tmp/r2fixes` and were deleted.
