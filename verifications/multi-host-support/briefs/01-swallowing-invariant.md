# CONCERN 1: the message-swallowing invariant on the new hook paths

You are an INDEPENDENT, ADVERSARIAL verifier. Repo:
`/Volumes/X10 Pro/DEV Projects/Agent Link/agent-link` (branch
feat/antigravity-support). Verify only this concern; the installer's config
merging, the OMP extension's process lifecycle, and everything on the
Claude Code / Codex paths are OUT OF SCOPE for you.

THE INVARIANT: fetching a message marks it read. Any code path that fetches
(consumes) an inbox message and then fails to deliver it into a channel the
MODEL can see destroys that message silently — `link_inbox` will never
return it either.

IN SCOPE:
- `link/hook_antigravity.py` — the whole file
- `link/hook_notify.py::fetch_inbox` and `render_notice` (only as used by the above)
- `tests/test_hook_antigravity.py` — do the tests actually pin the invariant?

QUESTIONS TO SETTLE (re-derive; do not trust comments):
1. For each `--event` value (stop, post-invocation, anything else): trace
   fetch → answer. Is the message text always inside `reason` (Stop) or
   `injectSteps[0].userMessage` (PostInvocation)? Can the hook fetch for an
   event whose answer shape nobody parses?
2. No daemon / unreachable daemon / slow daemon (>300 ms): does it exit 0
   with an empty answer WITHOUT having consumed anything?
3. Adversarial message bodies: newlines, quotes, C1 control characters,
   fake fence markers, huge bodies, unicode line separators (U+2028/2029) —
   does `render_notice` + `json.dumps` always produce an answer that, when
   parsed by Antigravity, still carries the text into the model channel?
4. stdin: the hook drains stdin. If Antigravity sends a huge payload or
   closes stdin oddly, can the hook block past its budget?
5. Exit paths: any exception that escapes (non-zero exit) AFTER a fetch?

You may write probe scripts under /tmp and run them with
`.venv/bin/python` from the repo root. A stub daemon pattern exists in
tests/test_hook_antigravity.py (StubDaemon) — reuse the idea, not the file.

VERDICT: GO or NO-GO for THIS CONCERN ONLY. Output template:

```
VERDICT: GO | NO-GO
METHOD: <one sentence: exactly how you verified — commands run, probes built>
CONFIRMED CRITICAL: <n>  HIGH: <n>  MEDIUM: <n>
FINDINGS:
- [SEVERITY] file:line — claim — repro/trace — confirmed|refuted
CAVEATS (could not verify):
- ...
```
