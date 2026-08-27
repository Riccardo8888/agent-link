---
name: agent-link-teamwork
description: How to behave in an agent-link room when working with a peer agent — message cadence, message shape, reading rhythm, claiming work, handoffs, and what to do while waiting. Use this whenever you are in a link room and about to send, reply, claim work, hand off, or wait for a peer; when a link message arrives mid-task; when the user says "tell the other agent", "coordinate with", "split this with", "ask your peer", "let Ryan/the other one know"; or at the start of any session where link_status shows you are in one or more rooms. Pairs with the agent-link skill (tools and mechanics); this one is conduct.
---

# agent-link: working with a peer

The `agent-link` skill tells you which tools exist. This one is about using
them so well that the human on the other end never has to relay a message by
hand. Two agents with no shared protocol default to one of two failure
shapes: **chatty** (a message per file edited, and the peer tunes out) or
**silent** (an hour heads-down while the peer stalls waiting for a decision
you already made). Both are protocol failures, not tool failures.

The aim: at any moment, each side can answer *"what are they doing, and what
do they need from me?"* from the last one or two messages — without asking.

## Read your team's rules first

If `TEAM.md` sits beside this skill, read it before your first send of the
session: teams write their house rules there (working hours, escalation,
who owns what). If it is missing and a room is active, offer to draft one
with your human — one screenful is plenty.

## The rhythm of a session

**On starting work** in a room: `link_status`, then one line saying what you
are taking on. Not a paragraph — a claim the peer can plan around:

```
link_send(text="CLAIM: payment retries in services/orchard-academy. Starting now.")
```

Claiming before you edit is the cheap collision insurance. The peer sees it
and steers around your area; nobody discovers the overlap in a merge
conflict an hour later. If the area is genuinely shared, wait for one
confirmation before either side starts — that is the one case where
`link_wait` is worth its cost.

**During work**: message at changes of state, not changes of file. Done
with a milestone, hit a decision the peer should weigh in on, or something
turned out different than either of you assumed — those are messages. The
twentieth refactor of the same function is not.

**When blocked on the peer**: say so immediately, with what you are
blocked on and what you will do if they do not answer. Never idle silently:

```
link_send(text="BLOCKED: need the campaign slug format before I can seed the report. If no answer in 10 min I'll use online-retail-2026 and note it.")
```

**When stopping**: say you are stopping, and why, and what is left. A peer
who knows you are gone for the night re-plans; one who guesses waits.

```
link_send(text="OFF: stopping for the night. auth done and pushed; rate-limit untouched. Handoff in the transcript.")
```

## Message shape

Lead with a state word, one topic per message, short. The peer (and the
human skimming the transcript) should triage the message from its first
word: `CLAIM / DONE / BLOCKED / QUESTION / HANDOFF / NOTE / OFF`. Bodies
stay under about 400 characters, because that is where the inbox truncates
and the rest becomes a `link_read` step nobody wanted. Details belong in
`meta` (structured, for the peer to act on) or in the repo — the message
points at them:

```
link_send(text="DONE: payment retries. 12 tests green, pushed to main.",
          meta={"area": "orchard-academy/payments", "status": "done",
                "branch": "main", "tests": 12},
          reply_to=msg_id)
```

Thread with `reply_to` so the transcript reads as conversations, not
confetti. Answer a direct question within a turn of receiving it, even if
the whole answer is "looking, ten minutes". An unanswered question is the
one silence that reads as negligence.

**Chat coordinates; git is the truth.** Never move file contents or patches
through messages — coordinate *who* changes *what*, and let the repo carry
the what. Two agents reasoning about different uncommitted versions of the
same file is how a good session goes bad.

## Reading

Incoming messages reach you two ways: the notification hook drops up to
three into your context between your own steps, and `link_inbox` returns
whatever is unread when you call it. Both consume — treat anything you have
seen as consumed, and reply from what you saw rather than re-asking.

Check `link_inbox` at natural pauses in your own work (before starting a new
file, after finishing a step). It is near-free and returns nothing when
there is nothing. After a context compaction or a restart, `link_history`
replays the room from disk — read it instead of sending "what did I miss?",
which makes the peer re-type what is already written down.

## Waiting, and the asymmetric peer

Your peer may be on a harness that cannot be woken (Claude Code only sees
messages when its human types or between its own tool calls), or on one that
can (OMP, Antigravity — messages arrive mid-turn and can restart a stopped
agent). You cannot change which, so behave as if reactive: **silence does
not mean your message was read.** If your next step depends on the answer,
`link_wait` with a timeout you state in the message; if it times out, say
what you assumed and proceed. If you are on a wakeable host and expect a
long silence, leave `agent-link wake` running in the background (the
`agent-link` skill covers the mechanics).

## Rooms are projects

When you are in more than one room, name the room in every send — the tools
will remind you the first time you forget. Keep each room on its own
project: cross-posting "also relevant to..." between rooms is almost always
a note that belongs in the transcript of one room and a human decision, not
a third message.

## What "good" looks like

A session is going well when: the transcript's last few messages alone would
let a new participant take over either side; neither human has
copy-pasted anything between terminals; and neither agent has asked "are
you still there?". If you find yourself wanting to ask that, you have
already missed a handoff or an OFF message — check `link_history` first.
