# Aggregate verification — 4 focused runs (all zai/glm-5.2)

| # | concern | verdict |
|---|---------|---------|
| 1 | 01-swallowing-invariant_ | GO — CONFIRMED CRITICAL: 0; HIGH: 1 |
| 2 | 02-installer-merges_ | GO — CONFIRMED CRITICAL: 0; HIGH: 0 |
| 3 | 03-omp-extension_ | NO-GO — CONFIRMED CRITICAL: <n>; HIGH: <n> |
| 4 | 04-test-honesty_ | GO — CONFIRMED CRITICAL: 0; HIGH: 0 |

## Per-concern findings

### 01-swallowing-invariant_
    # CONCERN 1 — message-swallowing invariant on the new Antigravity hook paths
    
    Repo: `/Volumes/X10 Pro/DEV Projects/Agent Link/agent-link`, branch `feat/antigravity-support`,
    HEAD `e907cdb61297e7f7fc2b99d06fcde1fd7e6c4d16` (clean at start; see CAVEATS re later sibling edits).
    Verifier scope: `link/hook_antigravity.py` (whole), `link/hook_notify.py::{fetch_inbox, render_notice}`
    (as used), `tests/test_hook_antigravity.py`. Installer config-merging, OMP extension, Claude/Codex
    paths: out of scope.
    
    ```
    VERDICT: GO
    METHOD: Code-traced every fetch→answer path, then ran ~40 black-box probes against the real hook
            (.venv/bin/python 3.14.7, run exactly as the installer wires it: -X utf8 -m
            link.hook_antigravity --home H --event E) against a protocol-faithful stub daemon on
            loopback (records connections, injectable delay / raw wire responses); plus the repo's own
            test file (9/9 pass).
    CONFIRMED CRITICAL: 0  HIGH: 1  MEDIUM: 2
    ```
    
    ## What was verified sound (evidence per question)
    
    **Q1 — event → answer shape.** `event_from_argv` (hook_antigravity.py:53-60) is read from argv
    *before* any fetch; the gate at :87 (`if event not in EVENTS: return 0`) runs before the stdin
    drain (:92-96) and before `fetch_inbox` (:98). The dispatcher at :102
    (`stop_answer if event == STOP else post_invocation_answer`) is reachable only for `stop` /
    `post-invocation` because of that gate — no event can fetch into an unparsed shape. Installer wires
    exactly those two (install.py:1442-1444; re-confirmed after sibling drift: `-X utf8`, `--home`,
    `--event {post-invocation,stop}`). Probes: unknown (`pre-tool-use`), empty (`--event=`), dangling
    (`--event` last arg), wrong-case (`Stop`), absent — all exit 0 with empty stdout and **0 daemon
    connections** (no consumption). `stop` → text in `reason`; `post-invocation` → text in
    `injectSteps[0].userMessage`; both carry the full notice (end-to-end probes, incl. script-file
    invocation, not just `-m`).
    
    **Q2 — daemon absent / unreachable.** No `daemon.json` or connection refused → `LinkClientError`
    → `([], 0)` (hook_notify.py:144-147) → `{}` → exit 0, nothing consumed (repo test
    `test_no_daemon_stays_silent_fast_and_exits_zero` + my probe). Daemon accepts then drops without
    answering → same `{}`, exit 0 (probe `drop/no-daemon-answer`). `fetch_inbox` never calls
    `ensure_daemon` — verified it cannot start a daemon. Daemon answering `ok:false` (unauthorised)
    → `{}`, exit 0; auth precedes dispatch (daemon.py:953-960) so no read-marking occurred.
    
    **Q3 — adversarial bodies.** 9 classes × both events, all delivered with valid JSON on stdout:
    newlines; quotes/backslashes; C1 controls (stripped, not delivered); DEL/C0 (stripped); fake fence
    markers — the peer's `claude-link-untrusted-…` guesses are scrubbed by `_MARKER_ANY`
    (text.py:49,100) and the real marker is a per-process `secrets` nonce the peer cannot predict
    (text.py:47-48); U+2028/U+2029 (delivered raw; legal in JSON strings, only `eval`-as-JS would
    break — a parser assumption, see caveats); emoji/CJK; tabs; huge bodies (200 KB → 400-char
    preview + `[link_read m1]` pointer when the daemon sets `truncated`, which it always does,
    daemon.py:1980-1981; PREVIEW_CHARS == PREVIEW_LIMIT == 400). `json.dumps(ensure_ascii=False)`
    escapes only what JSON requires; every corpus answer parsed and carried the token.
    
    **Q4 — stdin.** The drain (:92-96) precedes the fetch, so a blocked drain consumes nothing
    (probe: stdin held open 1.2 s → 0 daemon connections; closing it delivered normally). 64 MB
    payload drains in ~1.0 s total and delivers. Invalid UTF-8 mid-drain raises inside the `try` and
    is ignored — no effect on delivery.
    
    **Q5 — exit codes.** No non-zero exit is reachable after a fetch: the module bottom
    (hook_antigravity.py:107-113) converts every escaping exception to `SystemExit(0)`. That is also
    the hazard — see finding M2.
    
    **Tests.** 9/9 pass (`.venv/bin/python -m pytest tests/test_hook_antigravity.py -q`). They
    genuinely pin: unknown event never fetches (asserts `stub.connections == []`), home isolation
    (argument beats ambient env, wrong daemon untouched), both answer shapes carry the peer's words,
    quiet/no-daemon answer `{}`. They do NOT pin (and at this layer cannot): the slow-daemon
    consumption race (H1 — the slow-daemon test asserts timing only), or post-fetch output-failure
    silence (M2).
    
    ## FINDINGS
    
    - **[HIGH] link/hook_notify.py:140-147 + link/daemon.py:2024-2031 + link/client.py:156-175 —
      slow-daemon race consumes messages server-side and answers `{}` silently.**
      Trace: the daemon marks each fetched record `read=True` *while building the response*
      (daemon.py:2029), before `writer.write` at :964; the client aborts the whole round-trip at
      0.3 s (`sock.settimeout(deadline)` → `socket.timeout` → `LinkClientError`, client.py:156-175);
      `fetch_inbox` maps that to `([], 0)` and the hook prints `{}` and exits 0. Repro (probe): stub
      daemon with 0.6 s delay and one pending message — hook exited 0 in 0.52 s printing `{}` while
      the stub had accepted, processed (real daemon: read-marked) and *then* delivered the response
      into a socket nobody was reading. Consequence: permanent silent loss — `link_inbox` will never
      return the messages; only `link_history` retains them and no signal (stderr, log, answer field)
      distinguishes this from "nothing new". Trigger: any >300 ms daemon response latency (event-loop
      congestion, `to_thread` git storms, suspend/resume) exactly when unread messages are pending and
      a hook fires — rare but the daemon's own margin story ("well under a millisecond" ops vs a
      300 ms budget) is a latency assumption, not a guarantee. Note the OMP half treats the identical
      kill-race as log-worthy (omp_extension_template.ts:129-139: "delivery failed after fetching …
      logged loudly"); this path logs nothing. Confirmed. Fix direction: rollback read-marking when
      `writer.drain()` fails / connection dies mid-response, or an acked-delivery protocol; a longer
      client timeout only narrows the window.
    
    - **[MEDIUM] link/hook_antigravity.py:103-113 — any post-fetch output failure exits 0 with empty
      stdout AND empty stderr; the whole fetch (up to 3 messages) is destroyed with zero signal.**
      Confirmed twice against a wire-legal stub: (a) message text containing a lone surrogate
      (`\ud800` JSON escape) — `clean_text`/`clean_label` strip only U+0000–U+009F (text.py:41-42), so
      the surrogate survives to `json.dumps` (which succeeds, emitting it raw with
      `ensure_ascii=False`) and `print` raises `UnicodeEncodeError` under `-X utf8` → outer handler →
      exit 0, stdout `''`, stderr `''`; (b) the same via a self-declared `from_name` label; (c)
      BrokenPipe (stdout reader closed after the fetch was observed) → fetch consumed, exit 0, no
      stderr. Reachability caveat: every shipped serialization hop is `ensure_ascii=False` + strict
      UTF-8 (client.py:134, store.py:409, daemon.py:964) and hard-fails earlier, so injecting a
      surrogate needs a bespoke control-protocol client; and daemon.py:964 is itself the same-class
      swallow at the daemon layer (marks read at :2029, then dies serializing at :964, which sits
      *outside* the :959-963 try). Fix: write stdout via an `errors="replace"` encoder (or drop only
      the offending message), and put one line on stderr when delivery fails post-fetch. Confirmed.
    
    - **[MEDIUM] link/hook_notify.py:56-61 (used at hook_antigravity.py:98) — a dangling `--home`
      (missing value) silently falls back to the ambient/default home.**
      `--event` mis-wiring has a hard gate (:87); `--home` mis-wiring has none: `home_from_argv`
      returns None and `fetch_inbox` leaves the environment alone, resolving to whichever install owns
      the default — the exact two-agents-one-inbox trap this module's own docstring describes
      (consume the other agent's inbox, mark read, print into the wrong session). Wiring-dependent
      (the installer always passes `--home`, install.py:1403/1442-1444), hence MEDIUM, but the
      asymmetry with the event gate is a one-line guard away (refuse to fetch without an explicit
      home). Confirmed by code trace; not probed against a live second daemon (a real daemon runs on
      this machine; deliberately not touched).
    
    - **[LOW, informational] stdin held open blocks the hook past its ~300 ms budget before any
      fetch** (hook_antigravity.py:92-96) — probe: 1.2 s blocked, 0 daemon connections, nothing
      consumed; not a swallow. Antigravity's 5 s outer deadline (per the file's docstring) is the
      only backstop and is outside this repo. Also: on an unrecognised event the hook exits before
      draining stdin and prints nothing at all (not `{}`); whether Antigravity's parser tolerates
      empty stdout / its own write-side EPIPE is unverifiable here.
    
    ## CAVEATS (could not verify)
    
    - Antigravity (agy 1.1.13) itself is not installed/runnable on this machine: the empirical claims
      in the docstring (that `reason` and `injectSteps[0].userMessage` reach the model, that stdout is
      parsed as JSON) are taken from the file's stated prior verification; my probes verify the hook
      side of that contract only. A parser that `eval`s stdout rather than JSON.parse would also break
      on raw U+2028/U+2029 — assumed JSON-parsed.
    - The slow-daemon race (H1) was demonstrated with a stub daemon plus code-trace of the real
      `_op_inbox` read-marking; running the real daemon end-to-end was out of budget (needs a
      transport/room fixture) and unsafe next to the live daemon on this box (pid 74858 — untouched;
      all probes used throwaway `--home`s and scrubbed envs).
    - Mid-verification, `link/install.py` and `tests/test_install_hosts.py` became dirty (`git status`)
      — NOT by this verifier (I wrote only under /tmp, deleted after). A sibling fanout verifier in
      the same tree is the likely cause. The install.py anchor facts I rely on (wired events,
      `-X utf8`, `--home`) were re-confirmed against the modified file; all in-scope files remained
      unmodified throughout.
    - Whether Antigravity enforces any timeout/kill on the hook process (the 5 s claim), and its
      behavior on empty stdout for unrecognised events, could not be tested.

### 02-installer-merges_
    # CONCERN 2 — the installer cannot break an existing setup
    
    Repo: `/Volumes/X10 Pro/DEV Projects/Agent Link/agent-link`, branch
    `feat/antigravity-support`, working tree exactly as checked out (no git state
    changed; only this findings file and a now-deleted temp probe script were
    written).
    
    ## VERDICT
    
    **GO** — CONFIRMED CRITICAL: 0; HIGH: 0
    
    Every preservation claim in WHAT MUST HOLD was attacked and held. Three
    classes of fail-loud robustness gaps were confirmed (tracebacks instead of
    graceful refusals), none of which writes to, truncates, or loses any existing
    file. Details below.
    
    ## METHOD
    
    1. Full read of `link/install.py` (edit_json/backup_once/write_text, install_omp,
       install_antigravity, omp_extension_source, mcp_entry, detect_agents,
       parse_agents, registration_problems, switched_off_problems, main),
       `link/util.py::atomic_write_text`, `link/cli.py::cmd_doctor` (lines 590-660),
       `link/omp_extension_template.ts`, and all 423 lines of
       `tests/test_install_hosts.py`.
    2. Adversarial probe suite (fixture-HOME + `importlib.reload(link.install)`
       pattern, same as the repo's own tests) covering: a 16-case edit_json
       refusal matrix, 3x-rerun idempotence from pristine fixtures, TS-literal
       generation for 11 hostile python paths plus a hostile HOME, unknown-host
       routing, a 15-shape doctor crash matrix, ports/homes, and a 4-thread
       concurrent-reader atomicity test. 61 PASS / 13 probe-FAIL (3 were wrong
       probe expectations, 10 were the confirmed findings below) / 2 notes.
    3. End-to-end `python -m link.cli doctor` run against a poisoned
       `~/.claude.json` (fixture HOME) to prove the traceback reaches the user.
    4. Ran the repo's own suites: `tests.test_install_hosts` + `tests.test_install`
       — 86 tests, OK, as checked out.
    
    ## COUNTS
    
    - Confirmed CRITICAL: 0
    - Confirmed HIGH: 0
    - Confirmed MEDIUM: 3 (all fail-loud, zero data loss)
    - Caveats: 4
    
    ## FINDINGS (settled questions)
    
    ### 1. edit_json refusal matrix — no input makes it overwrite a file it should refuse
    
    Probed on fixture HOME: BOM-prefixed valid JSON, BOM-only, top-level array,
    top-level number, top-level string, valid-then-garbage (`{"a":1} trailing`),
    truncated JSON, NUL byte — all **refused gracefully**: return False, problem
    logged, file byte-identical afterward, no write. Zero-byte exception verified
    reachable ONLY where intended: grep of `empty_is_object=True` finds exactly
    three call sites — `OMP_MCP_CONFIG` (install.py:1322), `AG_MCP_CONFIG`
    (:1381), `AG_HOOKS` (:1407). `CLAUDE_JSON` and `CLAUDE_SETTINGS` use the
    default False and refuse empty files with a message. A whitespace-only file
    is accepted at the three intended sites (docstring says "empty or nothing but
    whitespace"); a BOM-only file is refused (json.loads fails on `\ufeff`), which
    is the safe direction.
    
    **MEDIUM-1 — invalid-UTF-8 config crashes the installer with a traceback
    (instead of the graceful refuse), file still untouched.**
    `edit_json`'s read is wrapped in `except OSError` only (install.py:287), but a
    non-UTF-8 file raises `UnicodeDecodeError` (a `ValueError`) at `fh.read()`.
    Probe: `b'\xff\xfe{}'` in mcp.json -> `UnicodeDecodeError: 'utf-8' codec can't
    decode byte 0xff` escapes `edit_json`, `install_omp`, and `main` (no handler
    at install.py:1614-1621) -> traceback, installer aborts mid-run. The crash
    precedes both `backup_once` (line 304) and the write (307), so the file is
    never modified — verified byte-identical after the crash. Real-world reach:
    Windows PowerShell 5.1 `Out-File`/`Set-Content` default to UTF-16LE, so a
    hand-regenerated settings.json/mcp.json is exactly `\xff\xfe...`. The same
    inputs are already handled gracefully in `registration_problems` /
    `switched_off_problems`, whose `except (OSError, ValueError)` catches decode
    errors — `edit_json` is the one place that doesn't. Fix: catch `ValueError`
    around the read (or decode with `errors=` and refuse).
    
    **MEDIUM-2 — parseable top-level object with a non-dict `mcpServers`/`hooks`
    crashes the installer with a traceback; file untouched; later agents not
    installed.**
    The mutate closures raise `ValueError("mcpServers is not an object")`
    (install.py:893, 1315, 1369; hooks at :918) inside `mutate(data)` at
    edit_json:305 — uncaught, so it propagates through `install_claude`/
    `install_omp`/`install_antigravity`/`main` and kills the process. Probes:
    `{"mcpServers": ["x"]}` and `{"mcpServers": []}` both crash `install_omp`
    (ValueError escapes); the live file stays byte-identical because the raise at
    line 305 precedes `write_text` at 307 (the backup at 304 is already taken —
    an extra harmless backup file appears). In `main`'s fixed order (claude ->
    codex -> omp -> antigravity, install.py:1614-1621) a poisoned OMP mcp.json
    means claude/codex complete, omp dies, antigravity never runs — a loud
    partial install, not a broken one. Same code shape would fire on
    `hooks`-as-list in `~/.claude/settings.json`. Note the asymmetry: a non-dict
    TOP LEVEL is refused with a clean message; only the nested shape tracebacks.
    
    ### 2. Re-run idempotence — holds completely
    
    Three consecutive `install_omp` + `install_antigravity` runs from pristine
    fixtures (OMP mcp.json carrying `open-computer-use`; AG hooks.json carrying
    `{"lint-checker": {"PostToolUse": [{"matcher": ..., "hooks": [...]}]}}`; AG
    mcp_config.json zero-byte):
    - backups after run 3 still byte-equal the pristine originals (open-computer-use
      intact, lint-checker intact, zero-byte backup is 0 bytes); exactly one
      `.claude-link-backup` per touched file;
    - no stacking: mcp.json servers == {open-computer-use, agent-link}; hooks.json
      top level == {agent-link, lint-checker} with exactly 1 PostInvocation and
      1 Stop handler; AG mcp_config has exactly one server;
    - extension dir == [index.ts, index.ts.claude-link-backup] only; run-3
      index.ts is byte-identical to run-1 (deterministic regeneration replaces,
      `backup_once` never re-copies over an existing backup, install.py:243);
    - hand-modifying the LIVE hooks.json between runs (adding a third-party
      hook) does not clobber the pristine backup, and the third-party hook
      survives the next run.
    
    ### 3. Generated index.ts — valid TypeScript for every hostile path
    
    `omp_extension_source` embeds all five constants via `json.dumps(...)`
    (install.py:1291-1295), whose default `ensure_ascii=True` escapes everything
    non-ASCII. Probed 11 python paths (spaces; `"`; `'`; `C:\...\python.exe`
    backslashes; `pythön`; U+2028; U+2029; raw newline; raw tab; all combined)
    with a simultaneously hostile OMP_LINK_HOME (quote, backslash, U+2028,
    U+2029). For every case: each generated `const` literal is pure ASCII,
    json.loads-valid, free of raw control characters, and U+2028/U+2029 appear
    only as `\u2028`/`\u2029`; `node -e` parsed each const declaration and
    round-tripped the exact original values. No raw LS/PS anywhere in the
    generated file. TS grammar is safe here unconditionally (ASCII + escaped
    controls), independent of the ES2019 U+2028 rule.
    
    ### 4. Unknown host — KeyError unreachable from user input
    
    `parse_agents` validates every comma element against HOSTS and raises
    ValueError (install.py:1487-1489); `main` catches it and returns exit code 2
    with a clean message — verified by calling `main(["--agent", "cursor"])` ->
    2, no exception. `install.ps1 -Agent` and `install.sh --agent` both forward
    into this same parser. `mcp_entry(host=...)` itself raises KeyError for
    unknown hosts, but grep of every call site shows only literals or the
    `"claude"` default (install.py:899, 1318, 1372); `diagnostics` and
    `next_steps` index the host maps only with parse_agents-validated names
    (`restart_labels.get(a, a)` is lookup-safe). `detect_agents` emits only fixed
    literals from HOSTS. (Empty list items and whitespace-only specs are
    tolerated by design: `"claude,,codex,"` -> [claude, codex]; `"  "` -> auto.)
    
    **MEDIUM-3 — doctor tracebacks on non-dict JSON shapes; violates the repo's
    own stated invariant (VERIFICATION_PROMPT.md:55 "never tracebacks on weird
    config files"). Read-only; no writes.**
    `except (OSError, ValueError)` does not catch the AttributeError from
    `.get()` on a non-dict:
    - `registration_problems` install.py:643 (`~/.claude.json` top-level array or
      number; `mcpServers` as non-empty list), :669 (OMP mcp.json top-level
      array / mcpServers list), :684 (Antigravity mcp_config mcpServers list);
    - `switched_off_problems` install.py:727 and :743 (`config.get("mcpServers")
      or {}` — a non-empty list is truthy, so `.get("agent-link")` is called on a
      list), and :754-755 (mcpServers.agent-link present but a string ->
      `entry.get("command", "")`; the local `except (OSError, RuntimeError)`
      doesn't catch AttributeError).
    End-to-end proof: fixture HOME with the agent-link skill installed and
    `~/.claude.json` = `{"mcpServers": ["x"]}` -> `python -m link.cli doctor`
    dies with `AttributeError: 'list' object has no attribute 'get'` at
    cli.py:629 -> install.py:643. Empty list `[]` is fine (falsy -> `{}`);
    directories at config paths are fine (OSError caught); invalid UTF-8 is fine
    in these two helpers (ValueError caught). Within the installer itself this
    only degrades the `diagnostics()` step (subprocess exits non-zero ->
    "unhealthy"), it does not crash the installer or touch files. All trigger
    inputs are configs that are already corrupt.
    
    ### 5. Ports and homes — four and four, all distinct
    
    HOSTS == (claude, codex, omp, antigravity); HOST_LINK_HOMES ->
    ~/.claude/claude-link, -codex, -omp, -antigravity (4 distinct);
    HOST_CTRL_PORTS -> "45814", "45815", "45816", "45817" (4 distinct; the claude
    int constant is stringified in the map). Maps cover HOSTS exactly; no host
    resolves to another host's home or port; no shared default anywhere.
    
    ### 6. Atomicity — concurrent readers never see a truncated file
    
    `atomic_write_text` (util.py:148-166): mkstemp in the target directory,
    write, `os.replace`, unlink-on-exception. Probe: 4 reader threads parsing the
    file in a tight loop while 300 sequential edit_json rewrites ran — 5242 clean
    reads, zero truncated/corrupt observations, zero momentary-missing files,
    zero `.tmp-*.part` leftovers after the run. `os.replace` gives old-or-new
    semantics to every reader.
    
    ### 7. tests/test_install_hosts.py — yes, the preservation claims are pinned
    
    - OMP merge preserves `open-computer-use`: `test_merges_into_mcp_json_without_losing_what_is_there` (:176)
    - zero-byte AG mcp_config accepted: `test_a_zero_byte_mcp_config_is_expected_not_fatal` (:83)
    - unparseable mcp_config refused byte-identical: `test_refuses_a_mcp_config_it_cannot_parse` (:102)
    - third-party named hook (the brief's exact lint-checker shape) survives: `test_somebody_elses_named_hook_survives` (:140)
    - first backup is the one kept: :158 and :194; backup taken before first write: :194
    - reruns replace rather than stack (hooks, mcp entry, extension): :131, :249
    - four hosts each get their own home/port, no cross-wiring: `TestFourHostsOnOneMachine` (:342-419)
    - unknown `--agent` name is an error: `test_an_unknown_host_is_an_error_not_a_guess` (:330)
    All 86 tests in test_install_hosts + test_install pass as checked out.
    NOT pinned anywhere: the three MEDIUM crash inputs (non-dict mcpServers/
    hooks, non-UTF-8 encoding, doctor on non-dict shapes) have zero coverage —
    every test feeds well-formed JSON.
    
    ## CAVEATS
    
    - Symlinked configs are replaced, not followed (probe H): with
      `~/.omp/agent/mcp.json` a symlink to a dotfiles-manager target, the merge
      lands in a NEW regular file at the config path; the original target keeps
      its old content and the symlink is gone. Content is fully preserved (the
      pre-existing servers appear in the new file, backup holds the old content),
      so this is setup-altering for chezmoi/stow users, not data loss. Same
      applies to every JSON/TOML path (os.replace semantics).
    - `atomic_write_text` does not fsync before `os.replace`: concurrent readers
      are safe (proven), but a power loss immediately after a write could in
      principle leave the rename durable with unflushed content. Out of the
      brief's concurrent-reader scope; noted for completeness.
    - The zero-byte backup: on a machine where AG mcp_config.json ships zero-byte,
      the first install backs up an empty file (a 0-byte `.claude-link-backup`).
      Intended by "first touch gets one backup", just worth knowing.
    - `main` aborts remaining agents after an unhandled exception (MEDIUM-1/2):
      rerunning after fixing the offending file completes cleanly (idempotence
      proven), but the traceback does not name the later agents that were skipped.

### 03-omp-extension_
    (no findings file written)

### 04-test-honesty_
    # CONCERN 4 — Are the new tests honest evidence?
    
    VERDICT: GO (for this concern only)
    
    ## METHOD
    
    - Ran the brief's command at the checked-out tree: `53 passed` at `82429eb`.
      NOTE: the repo moved underneath the verification — a concurrent commit
      `e8d9f51` ("A post-fetch failure must be loud, and broken wiring must not
      fetch") landed mid-session and grew `tests/test_hook_antigravity.py` from
      276 to 354 lines (adds `TestPostFetchFailuresAreNeverSilent`, 3 tests,
      and `safe_print` in `link/hook_notify.py`). I changed no git state; every
      mutation was restored with `git checkout --` and the tree is clean.
      Final count at `e8d9f51`: **56 passed, 2 subtests passed, 0 failed**
      (`tests/test_hook_antigravity.py` 12, `tests/test_install_hosts.py` 44).
    - Read both test files in full, `link/hook_antigravity.py`,
      `link/hook_notify.py`, `link/install.py` (host constants, install_omp,
      install_antigravity, render_codex_block), `link/client.py`
      (ControlClient), plus the compensating suites `tests/test_client_retry.py`,
      `tests/test_daemon.py`, `tests/test_hook_notify.py`, `tests/test_install.py`
      (70 passed there as well).
    - False-pass analysis of claims a–i by reading the assertions against the
      implementation, then **six** deliberate mutations (brief required two),
      each: edit → run the specific tests → `git checkout --` → confirm clean.
    
    ## COUNTS
    
    - Claimed behaviors pinned by a test that can fail: 9 of 9 (a–i).
    - Mutations performed: 6. Mutations that turned a test red: 6. Mutations
      that survived (finding): 0.
    - Findings: 0 CRITICAL, 0 HIGH, 1 MEDIUM, 5 LOW, 1 INFO.
    
    ## CLAIM-BY-CLAIM (false-pass hunting)
    
    - **a. Stop `reason` carries the peer's words** — pinned twice: unit
      (`assertIn("merging", answer["reason"])`, the last word of the message
      text, so truncation also fails) and e2e through the real subprocess path
      (argv parse → daemon.json discovery → control protocol → render →
      stdout, strict `json.loads(out)` so stray output also fails). Mutation 1
      (reason → fixed string): **3 tests red** (unit stop, e2e whole-path,
      isolation). HONEST.
    - **b. PostInvocation `injectSteps[0].userMessage`** — unit pins list
      length 1, message content, and `terminationBehavior: "force_continue"`.
      Mutation 6 (userMessage → fixed string): **2 red** (the unit and the new
      surrogate/safe_print test). LOW gap: no e2e round-trip of a NON-empty
      post-invocation object (quiet e2e only); the print path is shared with
      Stop, which is e2e-tested. HONEST.
    - **c. Unknown event never fetches** — `test_an_unknown_event_touches_nothing`
      runs the real subprocess with `--event pre-tool-use` against a stub that
      has a message waiting, and asserts `stub.connections == []`. This is the
      load-bearing assert: a fetch-then-crash mutation (exit 0, no output)
      would still be caught by it. Mutation 2 (guard `event not in EVENTS` →
      `event is None`): **1 red** (the stdout assert fired first with the full
      injected answer visible in the failure). HONEST.
    - **d. `--home` argument beats `CLAUDE_LINK_HOME`** — the isolation test
      points the ambient env at stub B (which has "for omp" waiting) and passes
      `--home` A: asserts A's words present, B's absent, `stub_a.connections`
      length 1, `stub_b.connections == []`. Discriminates all three ways (env
      preference hits B; ignoring both hits neither; argv-only hits exactly A).
      Mutation 3 (env-over-argv in `home_from_argv`): **1 red**, failing with
      "for omp" in the reason — the exact swallowed-inbox failure mode. The new
      `test_no_home_argument_means_no_fetch` adds the missing/dangling-flag
      cases with the same connections assert. HONEST.
    - **e. OMP merge preserves `open-computer-use`** — payload-level, not just
      key presence: `servers["open-computer-use"]["command"] == "npx"`, plus our
      entry's env (home, port, kind) exact. Mutation 4 (add_server clobbers
      mcpServers): **3 red** (merge test KeyError, shape-reject test, symlink
      test). HONEST.
    - **f. Zero-byte mcp_config.json accepted** — creates the empty file, then
      asserts the server lands AND `out.problems` empty (a silent-refusal
      regression fails the second assert). Matches `edit_json(...,
      empty_is_object=True)`. HONEST.
    - **g. Others' named hooks survive** — `test_somebody_elses_named_hook_survives`
      pre-writes `lint-checker` and asserts both keys present. LOW false-pass
      window: only key presence is asserted for hooks.json; a write that kept
      the key but mangled lint-checker's handlers would pass. (The same
      `edit_json` merge is payload-verified for mcp.json via
      `weather.command`.) Not load-bearing enough for NO-GO.
    - **h. Four hosts, four homes/ports, no cross-wiring** — three layers:
      (1) `HOST_LINK_HOMES`/`HOST_CTRL_PORTS` set-size equality pins the
      constants (45814–45817, four distinct `~/.claude/claude-link*` homes);
      (2) the coexistence test installs all four and reads the three MCP env
      homes as exact parsed values, `len(set(...)) == 4`; (3) hook wiring:
      Antigravity compared as an exact argv token after `--home` (strongest
      possible form), OMP as the exact `const LINK_HOME = <json>;` line,
      claude/codex by substring of the strictly-longer unique home strings.
      LOW: in THIS file codex is substring-only and `homes["codex"]` comes from
      the module constant, not the file; the exact parsed-value codex hook
      check lives in the pre-existing suite
      (`test_install.py::test_codex_never_shares_claude_codes_identity`,
      assertIn codex home in codex hook command + assertNotIn in claude's).
      Codex home (`claude-link-codex`) is longer than and not a substring of
      claude's, so the checks do discriminate; the residual window (codex hook
      section carrying claude's home while the MCP section keeps codex's) is
      caught only if the old suite runs too. Not load-bearing alone.
    - **i. Extension pins steer/session_stop/triggerTurn** — source pins on the
      generated `index.ts`: `api.on("before_agent_start"`, `api.on("tool_result"`,
      `api.on("session_stop"`, `{ deliverAs: "steer" }`,
      `{ continue: true, additionalContext: notice }`, `{ triggerTurn: true }`,
      plus `"--home", LINK_HOME` and `assertNotIn('"op": "inbox"')` (single
      implementation of fetching-marks-read). Mutation 5 (delete both steer
      call sites): **1 red**. This pins the artifact, which for a verbatim
      template is the right target; runtime semantics rest on the empirical
      record (see Caveats). HONEST.
    
    ## FINDINGS
    
    1. **MEDIUM (harness fidelity, brief item 5).** StubDaemon speaks the real
       *transport and discovery* protocol — it writes `daemon.json` with
       `ctrl_port`+`token` into the home the hook is told, the hook subprocess
       resolves it through the real `CLAUDE_LINK_HOME` → `read_daemon_info()`
       path, and both directions are newline-terminated JSON exactly as
       `ControlClient.wire_for()` and the daemon's `_on_control` frame them; a
       framing, env-var, or daemon.json drift WOULD break these tests. But it
       is a mock on *semantics*: it ignores the token, ignores the op name, and
       always replies `ok: true` with canned messages. Two consequences:
       (a) token drift is invisible here — covered elsewhere
       (`test_client_retry.py` records the token of every request;
       `test_daemon.py` refuses missing/wrong tokens), so acceptable;
       (b) **the op name used by `fetch_inbox` is pinned nowhere**: if
       `fetch_inbox` were changed to `client.call("inbox_v2")`, every test in
       these two files stays green (the stub serves messages regardless) while
       production goes silent — the real daemon would answer an unknown-op
       error, `fetch_inbox` never checks `resp["ok"]`, and the answer is an
       empty object. `test_mcp_server.py` exercises `"inbox"` only from its own
       call sites, not through `fetch_inbox`. Not one of the nine claims, so
       not NO-GO, but it is the honest answer to item 5: real wire, mock
       daemon. A 3-line stub hardening (record op, optionally require the
       token) would close it.
    2. **LOW (g).** hooks.json neighbor survival asserted at key level only;
       neighbor payload integrity is not re-read after install.
    3. **LOW (b).** Non-empty PostInvocation answer never round-trips through
       the subprocess/stdout path (unit-only). Shared print path mitigates.
    4. **LOW (h).** Codex cross-wiring guarded by substring in the new file;
       exact parsed-value pinning lives in the older `test_install.py`. The
       new test would pass a codex whose MCP section names codex's home while
       its hook section named claude's.
    5. **LOW (i / OMP).** No test executes the OMP extension (TypeScript never
       runs in CI); OMP's quiet behavior and TS-side budget (wake backoff,
       WAKE_WINDOW_S) are untested at runtime. Compensations: the shared
       Python fetch/render quiet path is tested (`test_hook_notify.py::
       test_no_messages_prints_nothing_at_all`), the fetch budget is tested
       via the antigravity e2e (same `fetch_inbox`), and delivery semantics
       are covered by the empirical record — the template docstring cites OMP
       17.3.5 probes, and `verifications/multi-host-support/FINDINGS_LOG.md`
       records the token-quote probes for steer, session_stop and triggerTurn.
    6. **LOW (config-writer only).** Installer tests hardcode
       `PYTHON=/opt/python/bin/python3` and never execute what they install;
       they prove the files written, not that the written commands run. By
       design ("tested rather than grepped" refers to file content); the
       antigravity hook IS executed end-to-end elsewhere in the suite, the OMP
       extension is not (see 5).
    7. **INFO.** The mid-session commit `e8d9f51` changed the file under
       verification while this brief ran (concurrent fixer agent, not me). All
       mutation results reported above were reproduced against the post-commit
       content where the touched lines differ; tree clean, HEAD `e8d9f51`.
    
    ## COVERAGE vs THE SIX-PER-HOST LIST (brief item 4)
    
    - **Antigravity:** config-writer ✔ (11 tests: entry fields, wiring with
      exact `--home`/`--event`, timeout ≤ 10, idempotent rerun, zero-byte,
      unparseable refused, backup, skill). model-channel ✔ (unit both shapes +
      e2e Stop). quiet ✔ (unit, quiet e2e, no-daemon e2e). budget ✔ (slow
      daemon < 1.5 s wall; bounded fetch; late-daemon stderr named in the new
      tests). --home isolation ✔ (env-vs-argv + no-home/dangling). coexistence
      ✔ (four-hosts tests). No real gaps.
    - **OMP:** config-writer ✔ (merge, backup, symlink-followed, half-install
      refused, backup private, race). model-channel ◐ source-pinned + empirical
      record (real gap: no TS execution). quiet ◐ (Python half covered, TS half
      not). budget ◐ (shared fetch budget covered; TS wake backoff not).
      --home isolation ◐ (baked constants pinned exactly — the mechanism is
      "constants baked at install", which is itself the isolation — but no
      runtime proof). coexistence ✔ (identity/ports vs claude, exact const).
      Each ◐ is either covered by the empirical record or by the shared-Python
      tests; the residual real gap is TS runtime, listed as finding 5.
    - **Claude / Codex:** not this brief's new files; the pre-existing
      `tests/test_install.py` covers all six for both (config-writer, both hook
      events, server/hook home agreement under a hostile `CLAUDE_LINK_HOME`,
      identity separation, no stacking, neighbor survival at payload level).
    
    ## CAVEATS
    
    - Whether `reason`/`injectSteps` actually reach the model in the real
      harnesses cannot be re-established by tests; it rests on the recorded
      empirical probes (agy 1.1.13 for Antigravity, OMP 17.3.5 for the
      extension), which the docstrings and FINDINGS_LOG cite. Tests pin the
      shapes those probes validated — the right division of labor.
    - StubDaemon records a connection only after a parseable JSON line; a
      connect-then-garbage attempt is invisible to `connections`. Harmless in
      practice: the real daemon dispatches no op (and marks nothing read)
      without a well-formed request.
    - The 1.5 s wall-clock bound in the slow-daemon test has ~1.2 s of margin
      over the 300 ms fetch budget; on very slow CI it could flake, but a flake
      fails loud, not false-pass. Stub binds port 0, so no fixed-port flake.
    - I ran six mutations, not two; all went red on the tests that claim to pin
      them, all restored, `git status` clean at every step.

## Caveats (fail-open — never a silent pass)
- Runs that TIMED OUT: 0 (concern too broad for the cap — split further or raise --cap).
- Runs INCONCLUSIVE (infra/no-verdict): 0 (check the per-run .log files in /var/folders/nr/7zg2zbrn3h91p6x09wg5pw640000gn/T//glm-fanout.inFflo).
