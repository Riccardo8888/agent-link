"""Hook entry point for Antigravity, whose CLI and IDE share one config.

Antigravity's hook contract is the inverse of Claude Code's: the command
receives a JSON payload on stdin and must answer with a JSON object on
stdout, and it is that object -- never free text -- that reaches the model.
Two channels, both verified empirically against agy 1.1.13 before this file
was written (the model quoted a distinctive token delivered through each):

  * ``PostInvocation`` may return ``injectSteps`` (a user message injected
    into the trajectory) together with ``terminationBehavior:
    "force_continue"``, which forces another turn.
  * ``Stop`` may return ``decision: "continue"`` with a ``reason`` that is
    injected as a system message; the agent re-enters the loop instead of
    terminating.

That second one is the capability worth supporting at all: "your colleague
replied, do not stop yet" is expressible here and not in Claude Code.

The fetching and the rendering are hook_notify's, so there stays exactly one
implementation of "fetching marks read". Constraints inherited from running
on every model invocation:

  * never start the daemon,
  * never block longer than ~300 ms on the inbox (Antigravity's own outer
    deadline is the 5 s the installer configures),
  * answer ``{}`` when there is nothing new -- stdout is parsed by the
    harness, never shown to anyone, so this cannot leak into context,
  * exit 0 no matter what goes wrong.

The event is taken from ``--event`` on the command line, never from the
payload: a hook that did not know which answer shape to emit would have to
fetch before it could decide, and a fetch whose answer lands in the wrong
shape is a swallowed message.
"""

from __future__ import annotations

import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# Absolute for the same reason as in hook_notify.py: run as a script by the
# harness, so there is no parent package to import through.
from link.hook_notify import fetch_inbox, home_from_argv, render_notice  # noqa: E402

STOP = "stop"
POST_INVOCATION = "post-invocation"
EVENTS = (STOP, POST_INVOCATION)


def event_from_argv(argv: list[str]) -> str | None:
    """`--event NAME` or `--event=NAME`; None when the wiring is wrong."""
    for i, arg in enumerate(argv[1:], start=1):
        if arg.startswith("--event="):
            return arg[len("--event="):] or None
        if arg == "--event":
            return argv[i + 1] if i + 1 < len(argv) else None
    return None


def stop_answer(notice: str) -> dict:
    """`{"decision": "continue"}` makes the agent re-enter the loop; the
    reason is injected as a system message the model reads."""
    if not notice:
        return {}
    return {"decision": "continue", "reason": notice}


def post_invocation_answer(notice: str) -> dict:
    """A user message injected into the trajectory, plus a forced turn so the
    model actually acts on it rather than answering it in its sleep."""
    if not notice:
        return {}
    return {
        "injectSteps": [{"userMessage": notice}],
        "terminationBehavior": "force_continue",
    }


def main() -> int:
    event = event_from_argv(sys.argv)
    # An event we do not recognise means the wiring is not ours. Fetching
    # anyway would mark messages read and then deliver them into a shape
    # nobody parses -- the silent-swallow failure this file exists to avoid.
    if event not in EVENTS:
        return 0

    # The payload on stdin names nothing this hook needs; drain it so the
    # writer is never left blocking on a full pipe.
    try:
        if not sys.stdin.isatty():
            sys.stdin.read()
    except Exception:
        pass

    messages, unread_remaining = fetch_inbox(home_from_argv(sys.argv))
    # event=None keeps the notice plain text: Antigravity's channels take the
    # message itself, not Claude Code's hookSpecificOutput envelope.
    notice = render_notice(messages, unread_remaining, None)
    answer = (stop_answer if event == STOP else post_invocation_answer)(notice)
    print(json.dumps(answer, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except SystemExit:
        raise
    except Exception:
        raise SystemExit(0)
