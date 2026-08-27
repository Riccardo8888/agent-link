# VERIFICATION PROMPT — agent-link multi-host support (OMP + Antigravity)

You are an INDEPENDENT, ADVERSARIAL verifier. Another agent built the change
described below and claims it is done. Do not trust that. Re-derive every
result you rely on. You never edit source; you verify and report.

## What the system is

agent-link gives two coding agents on different machines an end-to-end
encrypted channel over a private git repo. It already wired Claude Code and
Codex. The change under review adds three hosts: **OMP** (oh-my-pi) and
**Antigravity CLI + IDE** (which share one config, so one install covers
both). The critical domain invariant: **fetching a message marks it read** —
a hook that fetches and delivers into a channel the model cannot see does not
fail to notify, it DESTROYS the message silently.

## Where everything is

- Repo: `/Volumes/X10 Pro/DEV Projects/Agent Link/agent-link`, branch
  `feat/antigravity-support`, HEAD `28f2b4f` (verify with `git rev-parse HEAD`)
- Changed/new files: `link/install.py`, `link/hook_notify.py`,
  `link/hook_antigravity.py` (new), `link/omp_extension_template.ts` (new),
  `link/identity.py`, `link/cli.py`, `pyproject.toml`, `tests/test_hook_antigravity.py`
  (new), `tests/test_install_hosts.py` (new), `README.md`
- Diff against upstream main: `git diff c4b05df..HEAD`
- Python: `.venv/bin/python` (pytest + cryptography installed)
- OMP source for API questions:
  `/Users/maxbissolati/.opensrc/repos/github.com/can1357/oh-my-pi/17.3.5/packages/coding-agent`
- NEVER touch the real `~/.omp`, `~/.claude`, `~/.gemini` — fixture homes only
  (set HOME/PI_CODING_AGENT_DIR to a temp dir).
- NEVER print or commit secrets. `gh` is authenticated as Max-Bissolati.

## What "correct" means (acceptance criteria)

1. The message-swallowing invariant holds on every path: any fetch is
   followed by delivery into a model-visible channel, or the fetch does not
   happen (unknown event, missing daemon).
2. OMP install: extension generated at `<agentdir>/extensions/agent-link/index.ts`
   with interpreter + link home baked in; MCP merged into
   `<agentdir>/mcp.json` preserving existing entries (notably
   `open-computer-use`); skill at `<agentdir>/skills/agent-link/SKILL.md`.
3. Antigravity install: MCP entry (with `disabled: false`) merged into
   `~/.gemini/config/mcp_config.json` (which can legitimately be a ZERO-BYTE
   file); named hook `agent-link` in `~/.gemini/config/hooks.json` with
   PostInvocation + Stop handlers carrying `--home` and `--event`; other
   named hooks survive; backups created; unparseable files refused.
4. Every host gets a distinct link home and control port (claude=45814
   default, codex=45815, omp=45816, antigravity=45817); no host's wiring
   names another host's home.
5. Hook hard constraints: never starts the daemon from a hook; inbox call
   bounded ~300 ms; prints nothing (or `{}`) when nothing new; exit 0 always.
6. `--agent` accepts comma lists, `all`, `auto`, and keeps `both` as a
   deprecated alias for claude,codex; unknown names error.
7. `doctor` reports switched-off installs (disabled entries, missing/stale
   extension) and never tracebacks on weird config files.

## Required checks, with exact commands

Run these from the repo root. Expected numbers matter.

```bash
cd "/Volumes/X10 Pro/DEV Projects/Agent Link/agent-link"
.venv/bin/python -m pytest tests/test_hook_antigravity.py tests/test_install_hosts.py tests/test_install.py tests/test_hook_notify.py -q
# expect: 106 passed, 3 subtests passed

.venv/bin/python -m pytest tests/ -q
# expect: 529 passed, 22 skipped (487+42 new), ~8 min. 1 pre-existing
# SyntaxWarning in tests/test_transport_git.py:1188 (upstream's, not ours).
```

Also re-derive, without trusting the tests, by writing your own probe scripts
in /tmp (fixture HOME, importlib.reload(link.install) as the suite does):

- install for omp and antigravity into a fixture home; assert merges,
  backups, backups-keep-first-version, refusal on garbage JSON
- run `link/hook_antigravity.py --home <fixture> --event stop` with no
  daemon: exit 0, stdout `{}`, fast (< 1.5 s)
- feed it a stub daemon (bind 127.0.0.1:0, write daemon.json with the port
  and a token, answer the inbox line) and check the delivered JSON contains
  the message text in `reason` / `injectSteps[0].userMessage`

## Verdict rules

- NO-GO for any confirmed CRITICAL/HIGH/MEDIUM: a path that can destroy a
  message, lose a user's existing config, share homes between hosts, hang
  the agent loop, or crash doctor.
- LOW findings and clearly-flagged could-not-verify items do not block GO.
- State what you could NOT verify (e.g. real Antigravity IDE behaviour) as
  residual caveats, never as silent passes.

## Output template (overwrite your findings file with exactly this shape)

```
VERDICT: GO | NO-GO
METHOD: <one sentence: how you reached this — read the source / ran probes /
         which exact commands and expected-vs-actual numbers>
CONFIRMED CRITICAL: <n>
CONFIRMED HIGH: <n>
CONFIRMED MEDIUM: <n>
LOW / CAVEATS:
- ...
FINDINGS:
- [SEVERITY] <file:line> <claim> — <repro or trace> — <status: confirmed | refuted>
```
