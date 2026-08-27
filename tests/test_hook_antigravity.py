"""The Antigravity hook: the answer is a JSON object, and the object is the
channel.

Antigravity parses the hook's stdout as the result and hands pieces of it to
the model: PostInvocation's ``injectSteps`` become steps in the trajectory,
and Stop's ``reason`` becomes a system message on a continued loop. Both were
verified against the real harness (agy 1.1.13) before the hook was written,
by delivering a token through each and having the model quote it back.

Because fetching is destructive, these tests run the hook as a real
subprocess against a stub control daemon: that exercises the whole path --
argument parsing, daemon.json discovery, the control protocol, the rendering
-- rather than the last function of it. A hook that fetched a message and
then emitted a shape nobody parses would pass a unit test and swallow the
message in production.
"""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import threading
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from link.hook_antigravity import (           # noqa: E402
    post_invocation_answer, stop_answer,
)
from link.hook_notify import render_notice    # noqa: E402

PYTHON = sys.executable
HOOK = os.path.join(ROOT, "link", "hook_antigravity.py")

A_MESSAGE = {
    "room": "ccc",
    "from": "riccardo@laptop",
    "from_agent": "main",
    "text": "tests pass on my side, merging",
    "msg_id": "msg_abc",
}


class StubDaemon(threading.Thread):
    """The one op the hook uses, served on loopback from a throwaway home.

    Records every connection so a test can prove not just "delivered to the
    right daemon" but "never spoke to the wrong one" -- which on a machine
    running several agents is the difference between a notification and a
    swallowed message.
    """

    def __init__(self, home: str, messages: list[dict] | None = None,
                 unread_remaining: int = 0, delay: float = 0.0) -> None:
        super().__init__(daemon=True)
        self.home = home
        self.messages = messages or []
        self.unread_remaining = unread_remaining
        self.delay = delay
        self.connections: list[dict] = []
        self._sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._sock.bind(("127.0.0.1", 0))
        self._sock.listen(4)
        self.port = self._sock.getsockname()[1]
        os.makedirs(home, exist_ok=True)
        with open(os.path.join(home, "daemon.json"), "w", encoding="utf-8") as fh:
            json.dump({"ctrl_port": self.port, "token": "stub-token",
                       "pid": os.getpid()}, fh)
        self._stop = threading.Event()

    def run(self) -> None:
        self._sock.settimeout(0.2)
        while not self._stop.is_set():
            try:
                conn, _ = self._sock.accept()
            except socket.timeout:
                continue
            with conn:
                conn.settimeout(5.0)
                try:
                    data = b""
                    while not data.endswith(b"\n"):
                        chunk = conn.recv(4096)
                        if not chunk:
                            break
                        data += chunk
                    request = json.loads(data.decode("utf-8") or "{}")
                    self.connections.append(request)
                    if self.delay:
                        time.sleep(self.delay)
                    response = {
                        "ok": True,
                        "messages": self.messages,
                        "unread_remaining": self.unread_remaining,
                    }
                    conn.sendall((json.dumps(response) + "\n").encode("utf-8"))
                except Exception:
                    pass

    def stop(self) -> None:
        self._stop.set()
        try:
            self._sock.close()
        except OSError:
            pass


def hook_environment(home: str) -> dict:
    """A deliberately minimal env -- but not so minimal Windows breaks.

    The point of a short env is isolation: nothing may point the hook at
    another agent's home. On Windows, though, a Python without SystemRoot
    cannot initialise its socket and crypto layers, so the hook's control
    connection fails before any agent-link code runs, and every test that
    asserts on the fetch silently tests an unreachable daemon instead.
    SystemRoot carries nothing about agent-link, so keeping it costs the
    isolation nothing.
    """
    environment = {"PATH": os.environ.get("PATH", ""), "HOME": home}
    if os.name == "nt":
        for var in ("SystemRoot", "SYSTEMDRIVE", "COMSPEC"):
            if os.environ.get(var):
                environment[var] = os.environ[var]
    return environment


def run_hook(home: str, event: str, env: dict | None = None) -> tuple[int, str]:
    """The hook as Antigravity runs it: a command line, a clean-ish env."""
    environment = hook_environment(home)
    if env:
        environment.update(env)
    proc = subprocess.run(
        [PYTHON, "-X", "utf8", HOOK, "--home", home, "--event", event],
        input="{}\n",
        capture_output=True, text=True, env=environment, timeout=30,
    )
    return proc.returncode, (proc.stdout or "").strip()


class TestTheModelChannel(unittest.TestCase):
    """The answer object is the delivery channel, so its shape is the product."""

    def test_stop_continues_with_the_message_as_the_reason(self) -> None:
        notice = render_notice([A_MESSAGE], 0, None)
        answer = stop_answer(notice)
        self.assertEqual(answer["decision"], "continue")
        self.assertIn("merging", answer["reason"],
                      "the reason is injected as a system message; without the "
                      "peer's words in it the agent continues to nothing")

    def test_post_invocation_injects_a_user_message_and_forces_a_turn(self) -> None:
        notice = render_notice([A_MESSAGE], 0, None)
        answer = post_invocation_answer(notice)
        steps = answer["injectSteps"]
        self.assertEqual(len(steps), 1)
        self.assertIn("merging", steps[0]["userMessage"])
        self.assertEqual(answer["terminationBehavior"], "force_continue",
                         "without a forced turn the injected step sleeps until "
                         "the agent acts for some other reason")

    def test_nothing_new_answers_an_empty_object(self) -> None:
        self.assertEqual(stop_answer(""), {})
        self.assertEqual(post_invocation_answer(""), {})


class TestEndToEndAgainstTheDaemonProtocol(unittest.TestCase):
    def setUp(self) -> None:
        import tempfile
        self._tmp = tempfile.TemporaryDirectory()
        self.home = os.path.join(self._tmp.name, "claude-link-antigravity")

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_the_whole_path_delivers_the_message(self) -> None:
        stub = StubDaemon(self.home, messages=[A_MESSAGE])
        stub.start()
        try:
            code, out = run_hook(self.home, "stop")
        finally:
            stub.stop()
        self.assertEqual(code, 0)
        answer = json.loads(out)
        self.assertEqual(answer["decision"], "continue")
        self.assertIn("merging", answer["reason"])

    def test_quiet_inbox_prints_an_empty_object_not_prose(self) -> None:
        stub = StubDaemon(self.home)
        stub.start()
        try:
            code, out = run_hook(self.home, "post-invocation")
        finally:
            stub.stop()
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out), {})

    def test_no_daemon_stays_silent_fast_and_exits_zero(self) -> None:
        started = time.monotonic()
        code, out = run_hook(self.home, "stop")
        elapsed = time.monotonic() - started
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out), {},
                         "a daemon that is not there must look like an empty "
                         "answer, never an error")

    def test_a_slow_daemon_does_not_stall_the_agent_loop(self) -> None:
        # The inbox call inside the hook is bounded at ~300 ms; this daemon
        # would answer in 2 s. The hook must give up inside its budget rather
        # than hold the loop Antigravity runs synchronously.
        stub = StubDaemon(self.home, messages=[A_MESSAGE], delay=2.0)
        stub.start()
        try:
            started = time.monotonic()
            code, out = run_hook(self.home, "stop")
            elapsed = time.monotonic() - started
        finally:
            stub.stop()
        self.assertEqual(code, 0)
        self.assertLess(elapsed, 1.5,
                        f"the hook blocked for {elapsed:.2f}s; hooks run "
                        "synchronously inside the agent loop")

    def test_an_unknown_event_touches_nothing(self) -> None:
        # A fetch whose answer lands in a shape nobody parses is a swallowed
        # message, so an event the hook does not know must not fetch at all.
        stub = StubDaemon(self.home, messages=[A_MESSAGE])
        stub.start()
        try:
            environment = hook_environment(self.home)
            proc = subprocess.run(
                [PYTHON, "-X", "utf8", HOOK, "--home", self.home,
                 "--event", "pre-tool-use"],
                input="{}\n", capture_output=True, text=True, env=environment,
                timeout=30,
            )
        finally:
            stub.stop()
        self.assertEqual(proc.returncode, 0)
        self.assertEqual((proc.stdout or "").strip(), "")
        self.assertEqual(stub.connections, [],
                         "the hook fetched from an inbox it had no channel for")


class TestHomeIsolation(unittest.TestCase):
    """The Codex trap, regression-tested for the third and fourth hosts.

    A harness that spawns hooks with a clean environment leaves the hook
    resolving to the default home, which belongs to whichever agent installed
    there first. It does not fail loudly: it drains the other agent's inbox,
    marks those messages read, and prints them into the wrong session.
    """

    def setUp(self) -> None:
        import tempfile
        self._tmp = tempfile.TemporaryDirectory()
        base = self._tmp.name
        self.home_a = os.path.join(base, "claude-link-antigravity")
        self.home_b = os.path.join(base, "claude-link-omp")
        self.stub_a = StubDaemon(self.home_a, messages=[
            {**A_MESSAGE, "text": "for antigravity"}])
        self.stub_b = StubDaemon(self.home_b, messages=[
            {**A_MESSAGE, "text": "for omp"}])
        self.stub_a.start()
        self.stub_b.start()

    def tearDown(self) -> None:
        self.stub_a.stop()
        self.stub_b.stop()
        self._tmp.cleanup()

    def test_the_hook_reads_only_the_home_it_was_given(self) -> None:
        # The ambient environment points at the *other* agent's home; only
        # the argument survives a cleaned environment, so only the argument
        # may decide.
        code, out = run_hook(self.home_a, "stop",
                             env={"CLAUDE_LINK_HOME": self.home_b})
        self.assertEqual(code, 0)
        answer = json.loads(out)
        self.assertIn("for antigravity", answer["reason"])
        self.assertNotIn("for omp", answer["reason"])
        self.assertEqual(len(self.stub_a.connections), 1)
        self.assertEqual(self.stub_b.connections, [],
                         "the hook consumed another agent's inbox: those "
                         "messages are now read and nobody has seen them")


class TestPostFetchFailuresAreNeverSilent(unittest.TestCase):
    """Findings from the independent verification round: after the fetch,
    every write to stdout is load-bearing, and a lost write is a lost
    message. The two reachable classes are pinned here."""

    def setUp(self) -> None:
        import tempfile
        self._tmp = tempfile.TemporaryDirectory()
        self.home = os.path.join(self._tmp.name, "claude-link-antigravity")

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_a_lone_surrogate_cannot_kill_the_answer(self) -> None:
        # A surrogate that survives cleaning makes strict-UTF-8 print raise
        # after the fetch. The answer must still reach stdout, with the
        # mangled character replaced rather than the message destroyed.
        import io
        import json as json_mod
        import types
        import link.hook_notify as hn
        from link.hook_antigravity import post_invocation_answer
        notice = render_notice(
            [{"room": "r", "from": "x", "text": "keep \ud800 me", "msg_id": "m"}],
            0, None)
        answer = post_invocation_answer(notice)
        captured = io.BytesIO()
        saved = sys.stdout
        sys.stdout = types.SimpleNamespace(buffer=captured)  # type: ignore[assignment]
        try:
            hn.safe_print(json_mod.dumps(answer, ensure_ascii=False))
        finally:
            sys.stdout = saved
        out = captured.getvalue().decode("utf-8")
        self.assertIn("userMessage", out)
        self.assertIn("keep", out)

    def test_no_home_argument_means_no_fetch(self) -> None:
        # Broken wiring (a dangling --home, or none) must refuse rather than
        # resolve to whichever install owns the default home.
        stub = StubDaemon(self.home, messages=[A_MESSAGE])
        stub.start()
        try:
            environment = hook_environment(self.home)
            for argv in ([PYTHON, "-X", "utf8", HOOK, "--event", "stop"],
                         [PYTHON, "-X", "utf8", HOOK, "--home", "--event", "stop"]):
                with self.subTest(argv=argv[2:]):
                    proc = subprocess.run(argv, input="{}\n", capture_output=True,
                                           text=True, env=environment, timeout=30)
                    self.assertEqual(proc.returncode, 0)
                    self.assertEqual((proc.stdout or "").strip(), "")
            self.assertEqual(stub.connections, [],
                             "the hook fetched without being told which home "
                             "is its own")
        finally:
            stub.stop()

    def test_a_daemon_that_answers_too_late_says_so_on_stderr(self) -> None:
        # The daemon marks messages read while building its response; a
        # client that gives up first can never tell whether anything was
        # consumed. That residue must be said out loud, on the channel no
        # host feeds to the model.
        stub = StubDaemon(self.home, messages=[A_MESSAGE], delay=1.2)
        stub.start()
        try:
            environment = hook_environment(self.home)
            proc = subprocess.run(
                [PYTHON, "-X", "utf8", HOOK, "--home", self.home,
                 "--event", "stop"],
                input="{}\n", capture_output=True, text=True, env=environment,
                timeout=30)
        finally:
            stub.stop()
        self.assertEqual(proc.returncode, 0)
        self.assertIn("history", (proc.stderr or "").lower(),
                      "a timed-out fetch is indistinguishable from an empty "
                      "inbox and must point somewhere recoverable")


if __name__ == "__main__":
    unittest.main(verbosity=2)
