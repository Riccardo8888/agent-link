"""One installer, for every host application and every platform.

    python3 -m link.install                       # install for whatever is on this machine
    python3 -m link.install --agent codex         # just Codex
    python3 -m link.install --agent omp,antigravity   # a comma list
    python3 -m link.install --skip-hook           # no notification hook

`install.sh` and `install.ps1` are three-line wrappers around this: they find a
Python 3.10+ interpreter and hand over. Everything that decides *what gets
written where* lives here, in one implementation, with tests behind it.

There used to be three scripts -- bash for Claude Code, bash for Codex,
PowerShell for Windows -- and the same logic in each. They drifted, which is a
thing duplicated installers reliably do: `install.ps1` was still wiring one hook
event out of two and omitting `--home`, so a Windows machine running both agents
had Codex's hook draining Claude Code's inbox. That class of bug is the reason
this file exists.

What it does, in order:

  1. check this interpreter is 3.10+
  2. install the package so `agent-link` works from any directory, and with it
     the one real dependency, cryptography. Not editable: the MCP server and the
     hook are registered as `-m link.mcp_server` and `-m link.hook_notify`, so
     no directory has to survive the install. `--dev` is the editable path, for
     working on this rather than using it.
  3. prove the crypto path actually runs on this machine
  4. copy SKILL.md where the host application looks for skills
  5. register the MCP server
  6. wire the notification hook
  7. run the diagnostics and print what to do next

Every file it edits is backed up before it is touched, and re-running is safe.

Two agents on one machine must never share a link home: they would load the
same identity, become one room member, and see a healthy room and total silence
from each other. Codex is therefore given its own home and control port here,
and the hook is told which home it belongs to by argument -- hooks are spawned
with a cleaned environment, so a variable would not survive the trip.
"""

from __future__ import annotations

import argparse
import copy
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from typing import Any, Callable

# `util` has no third-party imports and no side effects, which is what makes it
# safe here: this module runs before the rest of the package has been proven to
# work, and `shell_quote` is needed by both halves of that -- the hook command
# the installer writes, and the advice `doctor` prints afterwards.
from link.util import cli_invocation, shell_quote

# The channel branch, named here so the advice this prints can never drift
# from the branch the transport actually uses.
DEFAULT_BRANCH = "claude-link"

LINK_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PACKAGE_ROOT = os.path.dirname(os.path.abspath(__file__))
HOME = os.path.expanduser("~")

MIN_PYTHON = (3, 10)

CLAUDE_HOME = os.path.join(HOME, ".claude")
CLAUDE_JSON = os.path.join(HOME, ".claude.json")
CLAUDE_SETTINGS = os.path.join(CLAUDE_HOME, "settings.json")
CLAUDE_LINK_HOME = os.path.join(CLAUDE_HOME, "claude-link")
CLAUDE_CTRL_PORT = 45814

# Codex honours CODEX_HOME when it is set; assuming the default silently
# installs past a relocated one.
CODEX_HOME = os.environ.get("CODEX_HOME") or os.path.join(HOME, ".codex")
CODEX_CONFIG = os.path.join(CODEX_HOME, "config.toml")
# Deliberately under ~/.claude/: it is this project's home, not Claude Code's,
# and moving it now would orphan the identity of every existing Codex install.
CODEX_LINK_HOME = os.path.join(CLAUDE_HOME, "claude-link-codex")
CODEX_CTRL_PORT = "45815"

# OMP (oh-my-pi). Its agent directory is where its own discovery looks for
# extensions/, skills/ and mcp.json; PI_CODING_AGENT_DIR is the override OMP
# itself honours, so it is honoured here rather than installed past.
OMP_AGENT_DIR = os.environ.get("PI_CODING_AGENT_DIR") or os.path.join(HOME, ".omp", "agent")
OMP_MCP_CONFIG = os.path.join(OMP_AGENT_DIR, "mcp.json")
OMP_EXTENSIONS = os.path.join(OMP_AGENT_DIR, "extensions")
OMP_SKILLS = os.path.join(OMP_AGENT_DIR, "skills")
OMP_LINK_HOME = os.path.join(CLAUDE_HOME, "claude-link-omp")
OMP_CTRL_PORT = "45816"

# Antigravity. The CLI and the IDE share one configuration directory, so one
# install covers both; there is no environment override to honour.
GEMINI_CONFIG = os.path.join(HOME, ".gemini", "config")
AG_MCP_CONFIG = os.path.join(GEMINI_CONFIG, "mcp_config.json")
AG_HOOKS = os.path.join(GEMINI_CONFIG, "hooks.json")
AG_SKILLS = os.path.join(GEMINI_CONFIG, "skills")
AG_LINK_HOME = os.path.join(CLAUDE_HOME, "claude-link-antigravity")
AG_CTRL_PORT = "45817"

# The link homes of every host this installer knows, in --agent order. Every
# host gets its own: two agents sharing one home become one device and one
# room member, and hear nothing but silence from each other.
HOSTS = ("claude", "codex", "omp", "antigravity")
HOST_LINK_HOMES = {
    "claude": CLAUDE_LINK_HOME,
    "codex": CODEX_LINK_HOME,
    "omp": OMP_LINK_HOME,
    "antigravity": AG_LINK_HOME,
}
HOST_CTRL_PORTS = {
    "claude": str(CLAUDE_CTRL_PORT),
    "codex": CODEX_CTRL_PORT,
    "omp": OMP_CTRL_PORT,
    "antigravity": AG_CTRL_PORT,
}

HOOK_EVENTS = ("UserPromptSubmit", "PostToolUse")
BACKUP_SUFFIX = ".claude-link-backup"

# What identifies an existing hook entry as one of ours, so that re-running
# replaces it instead of adding a second. It has to match both registration
# forms: `-m link.hook_notify` and the fallback `.../link/hook_notify.py`.
# Matching the filename alone is not enough, and the failure is silent -- every
# re-install appends another hook, and the agent gets each message twice, then
# three times.
HOOK_MARKER = "hook_notify"

# Fallback registration only, for the case where the package install failed and
# the one thing still able to start a server is an absolute path into this tree.
# Normally both are registered as `-m` modules; see `mcp_entry`.
MCP_SERVER = os.path.join(PACKAGE_ROOT, "mcp_server.py")
HOOK_SCRIPT = os.path.join(PACKAGE_ROOT, "hook_notify.py")
HOOK_ANTIGRAVITY = os.path.join(PACKAGE_ROOT, "hook_antigravity.py")
# The OMP extension is generated from this template at install time, with the
# validated interpreter and this install's link home baked in.
OMP_EXTENSION_TEMPLATE = os.path.join(PACKAGE_ROOT, "omp_extension_template.ts")
# Inside the package, so that an install from a URL carries it and there is no
# clone for it to be missing from.
SKILL_SRC = os.path.join(PACKAGE_ROOT, "SKILL.md")
# The conduct companion to the skill: cadence, message shape, waiting
# behaviour. Installed beside it under its own name, so it loads on demand
# and never competes with the mechanics skill.
TEAMWORK_SKILL_SRC = os.path.join(PACKAGE_ROOT, "teamwork_SKILL.md")
# Written once, never refreshed and never staleness-checked: this one is the
# team's own file, and protecting it would stop people using it.
TEAMWORK_TEAM_SRC = os.path.join(PACKAGE_ROOT, "TEAMWORK_TEAM.md")
TEAMWORK_SKILL_DIR_NAME = "agent-link-teamwork"
TEAMWORK_TEAM_NAME = "TEAM.md"


# --------------------------------------------------------------------------- #
# output
# --------------------------------------------------------------------------- #


class Out:
    """Progress reporting. Colour only when a terminal is going to read it."""

    def __init__(self, quiet: bool = False) -> None:
        self.quiet = quiet
        self.problems: list[str] = []
        colour = sys.stdout.isatty() and not os.environ.get("NO_COLOR")
        self.c = (
            {"step": "\033[36m", "ok": "\033[32m", "warn": "\033[33m",
             "fail": "\033[31m", "off": "\033[0m"}
            if colour else dict.fromkeys(("step", "ok", "warn", "fail", "off"), "")
        )

    def _say(self, text: str) -> None:
        if not self.quiet:
            print(text, flush=True)

    def step(self, msg: str) -> None:
        self._say(f"{self.c['step']}==> {msg}{self.c['off']}")

    def ok(self, msg: str) -> None:
        self._say(f"    {self.c['ok']}OK  {msg}{self.c['off']}")

    def warn(self, msg: str) -> None:
        self._say(f"    {self.c['warn']}!   {msg}{self.c['off']}")

    def fail(self, msg: str) -> None:
        self.problems.append(msg)
        # Failures go out even under --quiet: an installer that says nothing and
        # leaves a half-configured machine is worse than a noisy one.
        print(f"    {self.c['fail']}X   {msg}{self.c['off']}", flush=True)

    def plain(self, msg: str = "") -> None:
        self._say(msg)


# --------------------------------------------------------------------------- #
# quoting
# --------------------------------------------------------------------------- #


def cli_command(python: str) -> str:
    """The invocation to print, which has to be one that exists on this machine.

    The installer's own case for `util.cli_invocation`, which is where the
    reasoning lives. It is passed the interpreter it is installing *for*, which
    is not always the one running this: the wrappers find a Python and hand
    over, and `--user` installs put the console script somewhere PATH may not
    reach. Found on two real Windows installs before it was noticed.
    """
    return cli_invocation(python)


def hook_command(python: str, home: str, as_module: bool = True) -> str:
    """The command string a host application runs when a message may be waiting.

    `--home`, not an environment variable. Hooks are spawned with a cleaned
    environment, so a hook without it resolves to whichever install owns the
    default home -- and on a machine running two agents that is the other
    agent's inbox. It does not fail loudly: it drains someone else's mail, marks
    it read, and prints it into the wrong context.

    `-m link.hook_notify` rather than a path into this directory. A path makes
    the checkout load-bearing forever: move it, rename it, or delete it after
    installing and the configuration still looks perfect while nothing runs.
    The module form resolves through the installed package instead, so there is
    nothing left on disk that has to stay where it was.
    """
    target = ("-m", "link.hook_notify") if as_module else (HOOK_SCRIPT,)
    return " ".join(shell_quote(part) for part in (
        python, "-X", "utf8", *target, "--home", home,
    ))


# --------------------------------------------------------------------------- #
# files
# --------------------------------------------------------------------------- #


def backup_once(path: str, out: Out) -> str | None:
    """Copy `path` aside, but never over an existing backup.

    The backup is "this file as it was before agent-link first touched it", and
    that is the only version worth keeping: a second run would otherwise back up
    the config the first run wrote, and the original -- the one someone would
    actually want to restore -- would be gone. Delete the backup to take a fresh
    baseline.
    """
    if not os.path.exists(path):
        return None
    target = path + BACKUP_SUFFIX
    if os.path.exists(target):
        return target
    # O_EXCL, not exists-then-copy: two installer runs overlapping (a
    # terminal and an agent both mid-install) could pass the exists-check
    # together, and whichever copied last would back up the config the other
    # had just written -- the pristine baseline would be gone from the only
    # place it was kept. With an exclusive create, one run makes the file
    # while the source is still pristine and the other sees it exist.
    #
    # Opened 0600 from the start: `~/.claude.json` holds an oauth account,
    # project history, and whatever keys somebody put in an mcpServers env
    # block, and the copy must not be looser than the original.
    try:
        fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        return target
    except OSError:
        return None
    try:
        with open(path, "rb") as src, os.fdopen(fd, "wb") as dst:
            shutil.copyfileobj(src, dst)
    except OSError:
        return None
    return target


def write_text(path: str, text: str) -> None:
    """Atomic write: temp file beside the target, then replace.

    ~/.claude.json is Claude Code's live configuration and may be several
    hundred kilobytes. A plain open(w) truncates it first, so an installer
    interrupted at the wrong moment leaves an empty file where the user's
    projects, history and MCP servers used to be.
    """
    from .util import atomic_write_text

    atomic_write_text(path, text)


def read_json_object(path: str) -> dict | None:
    """A JSON object read from disk, or None for anything else.

    For the diagnostic side (doctor, the preflight checks): these files
    belong to the user and may be missing, unreadable, not UTF-8, not JSON,
    not an object, or nested past the parser's depth, and the tool whose job
    is to explain a broken configuration cannot itself be the thing that
    breaks on one. An empty file reads as {} -- the same "created, never
    written" reading the installer gives Antigravity's zero-byte config --
    and everything unreadable reads as None.
    """
    try:
        with open(path, encoding="utf-8") as fh:
            raw = fh.read()
        if not raw.strip():
            return {}
        loaded = json.loads(raw)
    except (OSError, ValueError, RecursionError):
        # UnicodeDecodeError is a ValueError; the parser's depth limit
        # raises RecursionError, which is neither.
        return None
    return loaded if isinstance(loaded, dict) else None


def edit_json(path: str, mutate: Callable[[dict], None], out: Out,
              empty_is_object: bool = False) -> bool:
    """Read a JSON config, apply `mutate`, write it back atomically.

    Refuses to touch a file it cannot parse: overwriting a config we do not
    understand is how an installer eats somebody's settings. The one
    exception is a file that is empty or nothing but whitespace, which can
    only mean "created, never written" -- Antigravity ships a zero-byte
    mcp_config.json on first run -- and carries nothing to preserve or to
    misunderstand.

    A `mutate` that raises ValueError is the caller saying "this file's shape
    is one I must not touch" (mcpServers as a list, hooks as a string), which
    is the same refusal with a different reason -- so it is reported and
    returned, never propagated: an installer that dies mid-run leaves the
    hosts after the failing one uninstalled and says nothing.
    """
    # Through a symlink, not over it: an atomic replace would swap the link
    # out for a regular file, silently detaching a dotfiles-managed config
    # from the file it points at while the two quietly diverge.
    path = os.path.realpath(path)
    data: dict[str, Any] = {}
    if os.path.exists(path):
        try:
            with open(path, encoding="utf-8") as fh:
                raw = fh.read()
        except (OSError, ValueError) as exc:
            out.fail(f"{path} cannot be read; leaving it alone. ({exc})")
            return False
        if raw.strip():
            try:
                loaded = json.loads(raw)
            except (ValueError, RecursionError) as exc:
                out.fail(f"{path} is not valid JSON; leaving it alone. ({exc})")
                return False
            if not isinstance(loaded, dict):
                out.fail(f"{path} is not a JSON object; leaving it alone.")
                return False
            data = loaded
        elif not empty_is_object:
            out.fail(f"{path} is empty; leaving it alone.")
            return False

    backup = backup_once(path, out)
    try:
        mutate(data)
    except ValueError as exc:
        out.fail(f"{path}: {exc}; leaving it alone.")
        return False
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    write_text(path, json.dumps(data, indent=2, ensure_ascii=False) + "\n")
    out.ok(f"{path}{' (backup: ' + BACKUP_SUFFIX + ')' if backup else ''}")
    return True


def seed_home_ctrl_port(home: str, port: int, out: Out) -> None:
    """Write a link home's own control port into its config.json.

    Each harness gets its own CLAUDE_LINK_HOME and its own control port, and the
    MCP registration carries that port as an env var. The CLI does not read that
    env: it goes through `load_config`, which reads the home's config.json, and
    every home starts on the same shipped default. So without this,
    `CLAUDE_LINK_HOME=<the codex home> agent-link ...` tries to bind the daemon
    port that Claude Code's home already owns, and dies with "daemon failed to
    start within 12.0s: no response".

    The decision is made before anything is written, so an install that would
    change nothing touches nothing -- no rewrite, no backup churn. A port the
    user set to something of their own is left alone; only a missing value or
    the shipped default is filled in.
    """
    cfg_path = os.path.join(home, "config.json")
    if os.path.exists(cfg_path):
        try:
            with open(cfg_path, encoding="utf-8") as fh:
                current = json.load(fh)
        except (OSError, ValueError, RecursionError):
            # Unreadable or unparseable: edit_json refuses it and says so, which
            # is what the user needs to hear -- that home cannot start either way.
            current = None
        if isinstance(current, dict):
            have = current.get("ctrl_port")
            if have == port:
                return
            if have not in (None, CLAUDE_CTRL_PORT):
                return

    def _set(cfg: dict) -> None:
        cfg["ctrl_port"] = port

    edit_json(cfg_path, _set, out)


# --------------------------------------------------------------------------- #
# 1. interpreter
# --------------------------------------------------------------------------- #


def check_layout(out: Out) -> bool:
    """The files this is about to install must exist.

    A partial checkout, or a copy of `install.sh` saved on its own, produces a
    config that looks perfect and a server that never starts -- and the symptom
    is "no link_* tools", with nothing anywhere pointing at the cause.

    Registration no longer bakes these paths into anybody's config, so a
    directory renamed *after* a successful install is no longer a way to reach
    that symptom. It still is under `--dev`, and under the fallback taken when
    the package itself would not install.
    """
    missing = [p for p in (MCP_SERVER, HOOK_SCRIPT, HOOK_ANTIGRAVITY,
                           OMP_EXTENSION_TEMPLATE, SKILL_SRC,
                           TEAMWORK_SKILL_SRC, TEAMWORK_TEAM_SRC)
               if not os.path.isfile(p)]
    if not missing:
        return True
    out.fail(f"this does not look like a complete agent-link checkout ({LINK_ROOT}).")
    for path in missing:
        out.plain(f"      missing: {path}")
    return False


def check_python(out: Out) -> str:
    """This interpreter, if it is new enough. The wrappers do the searching."""
    out.step("Checking Python")
    version = sys.version_info[:2]
    if version < MIN_PYTHON:
        out.fail(f"Python {version[0]}.{version[1]} is too old; 3.10+ is required.")
        return ""
    python = sys.executable
    if not python:
        out.fail("cannot determine this interpreter's path (sys.executable is empty).")
        return ""
    out.ok(f"{python} (Python {version[0]}.{version[1]})")
    return python


# --------------------------------------------------------------------------- #
# 2. dependency
# --------------------------------------------------------------------------- #


def _pip(python: str, args: list[str], out: Out) -> bool:
    proc = subprocess.run([python, "-m", "pip", *args],
                          capture_output=True, text=True)
    if proc.returncode == 0:
        return True
    tail = (proc.stderr or proc.stdout or "").strip().splitlines()
    for line in tail[-4:]:
        out.warn(line)
    return False


def _importable(python: str) -> bool:
    """Ask a *fresh* interpreter, not this one.

    This process may have imported cryptography from a directory that is about
    to stop being on the path, and the question that matters is whether the
    interpreter registered in the MCP config can import it.
    """
    return subprocess.run(
        [python, "-c", "from cryptography.hazmat.primitives.ciphers.aead import AESGCM"],
        capture_output=True,
    ).returncode == 0


def is_source_checkout() -> bool:
    """Whether this module is running out of a clone rather than an install.

    `python -m link.install` is a legitimate entry point from both. From a
    clone there is a package to build; from site-packages the package is
    already there and pip must not be pointed at its own directory.
    """
    return os.path.isfile(os.path.join(LINK_ROOT, "pyproject.toml"))


def module_importable(python: str) -> bool:
    """Whether `python -m link.mcp_server` will resolve for this interpreter.

    Asked from a directory that is deliberately not the checkout. Run from the
    checkout, `import link` succeeds through the current directory whether or
    not anything is installed, and a false yes here registers an MCP server
    that works until the first time somebody starts it from somewhere else.
    """
    where = tempfile.mkdtemp(prefix="claude-link-probe-")
    try:
        return subprocess.run(
            [python, "-c", "import link.mcp_server, link.hook_notify"],
            capture_output=True, cwd=where,
        ).returncode == 0
    finally:
        shutil.rmtree(where, ignore_errors=True)


def install_package(python: str, out: Out, dev: bool = False) -> bool:
    """Install this repository, with its dependencies.

    A normal install by default, not an editable one. Editable used to be
    required because the MCP server and the hook were registered by absolute
    path into this working tree; they are registered as `-m` modules now, so the
    copy under site-packages is the install and the clone is free to be deleted.
    That is the difference between a skill and a checkout somebody has to keep.

    `--dev` restores the editable install, which is what you want when you are
    changing this code and not what you want when you are using it.

    The console script is the part worth the trouble either way. Without it
    every instruction has to read `python3 -m link.cli ...`, which only works
    from a clone of this repository -- and nobody is standing in this repository
    when they need `agent-link doctor`.
    """
    if not is_source_checkout():
        # Already installed: `python -m link.install` from site-packages. There
        # is nothing to build, and pointing pip at this directory would be
        # asking it to install its own output.
        out.step("Checking the dependency")
        if not _importable(python):
            for args in (["install", "cryptography>=42"],
                         ["install", "--break-system-packages", "cryptography>=42"]):
                if _pip(python, args, out):
                    break
        if not _importable(python):
            out.fail("cryptography is not importable; agent-link cannot encrypt without it.")
            out.plain(f"      {shell_quote(python)} -m pip install 'cryptography>=42'")
            return False
        out.ok("cryptography is importable, and agent-link is already installed")
        return True

    out.step("Installing agent-link and its dependency"
             + (" (editable: --dev)" if dev else ""))

    # A virtualenv has no user site directory, so --user is an error there
    # rather than a safety net; the active environment is the right target.
    in_venv = sys.prefix != sys.base_prefix
    scope: list[str] = [] if in_venv else ["--user"]
    what = ["-e", LINK_ROOT] if dev else [LINK_ROOT]

    attempts = [
        ["install", *scope, *what],
        # PEP 668: a distro-managed interpreter refuses writes without an
        # explicit override. Take it rather than leave the link unable to
        # encrypt, but say so, because it does touch an environment the distro
        # owns.
        ["install", *scope, "--break-system-packages", *what],
    ]
    installed = False
    for i, args in enumerate(attempts):
        if i:
            out.warn("pip refused the install (externally-managed environment?).")
            out.warn("Retrying with --break-system-packages.")
        if _pip(python, args, out):
            installed = True
            break

    if not installed:
        # The editable install is the convenience; the dependency is the
        # requirement. Fall back to just the dependency so the link works even
        # when packaging does not.
        out.warn("Editable install failed; installing the dependency on its own.")
        for args in (["install", *scope, "cryptography>=42"],
                     ["install", *scope, "--break-system-packages", "cryptography>=42"]):
            if _pip(python, args, out):
                break

    if not _importable(python):
        out.fail("cryptography is not importable; agent-link cannot encrypt without it.")
        out.plain("    Install it by hand, then re-run:")
        out.plain(f"      {shell_quote(python)} -m pip install 'cryptography>=42'")
        out.plain("    If your distro refuses to be written to, use a virtual environment:")
        out.plain("      python3 -m venv ~/.venvs/agent-link")
        out.plain("      . ~/.venvs/claude-link/bin/activate   # Windows: Scripts\\Activate.ps1")
        out.plain(f"      pip install -e {LINK_ROOT}")
        return False

    version = subprocess.run(
        [python, "-c", "import cryptography; print(cryptography.__version__)"],
        capture_output=True, text=True,
    ).stdout.strip()
    out.ok(f"cryptography {version}")

    if installed:
        script = shutil.which("agent-link")
        if script:
            out.ok(f"agent-link -> {script}")
        else:
            out.warn("`agent-link` is installed but not on PATH. Either add the")
            out.warn("scripts directory below to PATH, or use the long form:")
            out.warn(f"  {shell_quote(python)} -m link.cli doctor")
            out.warn(f"  scripts directory: {_scripts_dir(python)}")
    return True


def _scripts_dir(python: str) -> str:
    """Where pip just put the console script, so the message can name it."""
    code = (
        "import sysconfig, site, sys;"
        "print(sysconfig.get_path('scripts', 'nt_user' if sys.platform=='win32'"
        " else 'posix_user') if site.ENABLE_USER_SITE else"
        " sysconfig.get_path('scripts'))"
    )
    proc = subprocess.run([python, "-c", code], capture_output=True, text=True)
    return proc.stdout.strip() or "(unknown)"


# --------------------------------------------------------------------------- #
# 3. self-test
# --------------------------------------------------------------------------- #


def self_test(python: str, level: str, out: Out) -> None:
    """Prove the sealing path runs *here*, before anything is registered.

    The default is a smoke test rather than the suite. The suite takes a minute
    and a half and mostly revalidates code that CI already ran on six platforms;
    what it cannot tell you is whether *this machine* can do the one thing the
    link needs, which is derive a room key and seal a frame. scrypt at 128 MiB
    is the part that fails on small or locked-down boxes, so it is exercised on
    purpose rather than skipped for speed.
    """
    if level == "none":
        out.step("Skipping the self-test (--self-test none)")
        return

    if level == "smoke":
        out.step("Checking the crypto path (about 1 s)")
        code = (
            "import sys; sys.path.insert(0, %r)\n" % LINK_ROOT +
            "from link import crypto, identity\n"
            "from link.envelope import make_envelope, make_origin, open_and_verify, seal_frame\n"
            "keys = crypto.derive_room_from_invite(crypto.new_invite('install-check'))\n"
            "k = crypto.generate_device_key(); pub = crypto.public_bytes(k)\n"
            "me = identity.Identity(crypto.device_id_for(pub), pub, 'installer', 'cli', k)\n"
            "env = make_envelope('msg', keys.room_id, me.device_id, 1,\n"
            "                    make_origin(me), body={'text': 'ok'})\n"
            "assert open_and_verify(keys, seal_frame(keys, me, env))['body']['text'] == 'ok'\n"
            "print('sealed, signed, verified')\n"
        )
        proc = subprocess.run([python, "-X", "utf8", "-c", code],
                              capture_output=True, text=True, cwd=LINK_ROOT)
        if proc.returncode == 0:
            out.ok("a frame sealed, signed and verified on this machine")
        else:
            out.fail("the crypto path does not run here; the link will not send.")
            for line in (proc.stderr or "").strip().splitlines()[-6:]:
                out.plain(f"      {line}")
        return

    out.step("Running the test suite (about 90 s)")
    env = dict(os.environ, PYTHONUTF8="1", PYTHONIOENCODING="utf-8")
    if level == "suite":
        # The git-channel cases spawn several hundred git processes. Left out
        # unless asked for, and said out loud rather than silently.
        env["CLAUDE_LINK_SKIP_GIT_TESTS"] = "1"
    proc = subprocess.run(
        [python, "-X", "utf8", "-W", "ignore::ResourceWarning",
         "-m", "unittest", "discover", "-s", "tests"],
        cwd=LINK_ROOT, env=env,
    )
    if proc.returncode == 0:
        out.ok("all tests passed")
    else:
        out.warn("tests failed (see above); installing anyway.")
    if level == "suite":
        out.warn("The git-channel tests were skipped. To run them:")
        # Two lines, not `&&`: Windows PowerShell 5.1 answers "The token '&&'
        # is not a valid statement separator in this version." Same family as
        # the bash line continuation `doctor` used to print.
        out.warn(f"  cd {shell_quote(LINK_ROOT)}")
        out.warn(f"  {shell_quote(python)} -m unittest tests.test_transport_git")


# --------------------------------------------------------------------------- #
# 4. skill
# --------------------------------------------------------------------------- #


# What the agent sees the skill called, and the directory it lives in.
# Renamed with the product; `install_skill` removes the old one so a
# machine that had the previous name does not end up offering both.
SKILL_DIR_NAME = "agent-link"
FORMER_SKILL_DIR_NAME = "claude-link"


def install_skill(skills_root: str, out: Out) -> None:
    # The directory the previous name used, if this machine has one. Left
    # behind it would sit in the agent's skill list beside the new one, saying
    # the same things under a name that no longer exists.
    former = os.path.join(skills_root, FORMER_SKILL_DIR_NAME)
    if os.path.isdir(former) and FORMER_SKILL_DIR_NAME != SKILL_DIR_NAME:
        shutil.rmtree(former, ignore_errors=True)
        out.ok(f"removed the old {FORMER_SKILL_DIR_NAME} skill")

    target = os.path.join(skills_root, SKILL_DIR_NAME)
    os.makedirs(target, exist_ok=True)
    landing = os.path.join(target, "SKILL.md")
    # Backed up like everything else this touches. The README says every file it
    # edits is backed up first, and `stale_skills` exists partly to notice a
    # hand-edited copy -- so the project expects people to edit these and was
    # overwriting the edit without keeping one.
    backup_once(landing, out)
    shutil.copyfile(SKILL_SRC, landing)
    out.ok(target)

    # The conduct skill: same treatment, its own directory, so a team can
    # have the mechanics skill without the protocol or vice versa.
    teamwork = os.path.join(skills_root, TEAMWORK_SKILL_DIR_NAME)
    os.makedirs(teamwork, exist_ok=True)
    teamwork_landing = os.path.join(teamwork, "SKILL.md")
    backup_once(teamwork_landing, out)
    shutil.copyfile(TEAMWORK_SKILL_SRC, teamwork_landing)
    out.ok(teamwork)

    # The team's own file: created once, never refreshed, never flagged
    # stale. Overwriting it would erase the one thing in here that belongs
    # to the users rather than to this package.
    team_md = os.path.join(teamwork, TEAMWORK_TEAM_NAME)
    if not os.path.exists(team_md):
        shutil.copyfile(TEAMWORK_TEAM_SRC, team_md)
        out.ok(f"{team_md} (edit freely; never refreshed)")


def registration_problems() -> list[str]:
    """Agents that have agent-link's skill installed but no MCP server wired.

    Nothing ever checked this, and it is the next silent failure: the daemon is
    healthy, the git channel is green, the rooms are joined, `doctor` exits 0,
    and the agent has no `link_*` tools at all. Reachable without anybody doing
    anything wrong -- Claude Code rewriting `~/.claude.json` from its in-memory
    copy while the installer was running, a `claude mcp remove`, `--agent auto`
    guessing the wrong agent, or a hand-edited config.

    Keyed on the skill copy, because that is the durable evidence that somebody
    installed for this agent on purpose. An agent that was never set up is not
    broken.
    """
    problems: list[str] = []

    def mcp_entry(path: str) -> Any:
        """The agent-link server entry, or None for any unreadable shape.

        A hand-mangled config -- mcpServers as a list, a top-level array,
        nesting past the parser's depth -- must read as "no entry" (which is
        a reportable problem) rather than crash the doctor that exists to
        explain it.
        """
        config = read_json_object(path)
        if config is None:
            return None
        servers = config.get("mcpServers")
        return servers.get("agent-link") if isinstance(servers, dict) else None

    claude_skill = os.path.join(CLAUDE_HOME, "skills", SKILL_DIR_NAME, "SKILL.md")
    if os.path.isfile(claude_skill):
        if not mcp_entry(CLAUDE_JSON):
            problems.append(
                "Claude Code has the agent-link skill installed but no MCP "
                f"server registered in {CLAUDE_JSON}, so it has no link_* tools")

    codex_skill = os.path.join(CODEX_HOME, "skills", SKILL_DIR_NAME, "SKILL.md")
    if os.path.isfile(codex_skill):
        try:
            with open(CODEX_CONFIG, encoding="utf-8") as fh:
                body = fh.read()
        except (OSError, ValueError, RecursionError):
            body = ""
        if "mcp_servers.agent-link" not in body:
            problems.append(
                "Codex has the agent-link skill installed but no MCP server "
                f"registered in {CODEX_CONFIG}, so it has no link_* tools")

    omp_skill = os.path.join(OMP_SKILLS, SKILL_DIR_NAME, "SKILL.md")
    if os.path.isfile(omp_skill):
        if not mcp_entry(OMP_MCP_CONFIG):
            problems.append(
                "OMP has the agent-link skill installed but no MCP server "
                f"registered in {OMP_MCP_CONFIG}, so it has no link_* tools")

    ag_skill = os.path.join(AG_SKILLS, SKILL_DIR_NAME, "SKILL.md")
    if os.path.isfile(ag_skill):
        if not mcp_entry(AG_MCP_CONFIG):
            problems.append(
                "Antigravity has the agent-link skill installed but no MCP "
                f"server registered in {AG_MCP_CONFIG}, so it has no link_* "
                "tools")

    return problems


def switched_off_problems() -> list[str]:
    """Installs that are configured and healthy-looking, but inert.

    The failure this catches has every symptom of working: the daemon is up,
    the room is joined, doctor is green -- and nothing is delivered, because
    a switch nobody looks at is off. Each check keys on evidence that the
    full install (hook included) was wanted, so `--skip-hook` never trips it.

    OMP's `--no-extensions` is not here because it cannot be: it is a CLI
    flag, not a setting, so there is no config for doctor to read. An alias
    that passes it keeps the extension switched off invisibly, which is
    worth knowing but not detectable from here.
    """
    problems: list[str] = []

    # Antigravity: the MCP entry we write says disabled: false; somebody (or
    # some tool) flipping it to true leaves every tool gone with no error.
    config = read_json_object(AG_MCP_CONFIG)
    if config is not None:
        servers = config.get("mcpServers")
        entry = servers.get("agent-link") if isinstance(servers, dict) else None
        if isinstance(entry, dict) and entry.get("disabled") is True:
            problems.append(
                f"Antigravity's agent-link MCP server is disabled in "
                f"{AG_MCP_CONFIG}, so it has no link_* tools")
    hooks = read_json_object(AG_HOOKS)
    if hooks is not None:
        named = hooks.get(AG_HOOK_NAME)
        if isinstance(named, dict) and named.get("enabled") is False:
            problems.append(
                f"Antigravity's agent-link hook is disabled in {AG_HOOKS}, so "
                "messages arrive only when the agent calls link_inbox itself")

    # OMP: the extension is the whole notification half. Keyed on the MCP
    # entry, which --skip-hook never writes alongside a missing extension.
    omp = read_json_object(OMP_MCP_CONFIG)
    servers = omp.get("mcpServers") if omp is not None else None
    entry = servers.get("agent-link") if isinstance(servers, dict) else None
    if isinstance(entry, dict):
        landing = os.path.join(OMP_EXTENSIONS, OMP_EXTENSION_NAME, "index.ts")
        if not os.path.isfile(landing):
            problems.append(
                "OMP has the agent-link MCP server but no extension at "
                f"{landing}, so messages arrive only when the agent calls "
                "link_inbox itself")
        else:
            try:
                with open(landing, encoding="utf-8") as fh:
                    written = fh.read()
                fresh = omp_extension_source(entry.get("command", ""),
                                             as_module=True)
                fresh_path = omp_extension_source(entry.get("command", ""),
                                                  as_module=False)
                if written not in (fresh, fresh_path):
                    problems.append(
                        f"{landing} no longer matches what this installer "
                        "would write; re-run the installer to refresh it")
            except (OSError, RuntimeError):
                pass

    return problems


def skill_copies() -> list[str]:
    """Every installed `SKILL.md` this installer would have written.

    Only the ones that exist. An agent that never had a copy has not gone out
    of date, and saying otherwise would put a permanent warning in front of
    everybody running one agent, which is most people.
    """
    found: list[str] = []
    roots = (os.path.join(CLAUDE_HOME, "skills"),
             os.path.join(CODEX_HOME, "skills"),
             OMP_SKILLS, AG_SKILLS)
    for root in roots:
        for name in (SKILL_DIR_NAME, TEAMWORK_SKILL_DIR_NAME):
            path = os.path.join(root, name, "SKILL.md")
            if path not in found and os.path.isfile(path):
                found.append(path)
    return found


def _same_text(a: bytes, b: bytes) -> bool:
    """Content comparison with line endings kept out of it.

    Found on a real machine: of the two copies installed there, one was
    byte-wise different and word-for-word identical, because something on the
    way had written it CRLF. That is not out of date, it is Windows, and a
    warning that cannot be acted on is one people learn to scroll past.
    """
    return a.replace(b"\r\n", b"\n") == b.replace(b"\r\n", b"\n")


def _packaged_skill(path: str) -> bytes | None:
    try:
        with open(path, "rb") as fh:
            return fh.read()
    except OSError:
        return None


def _managed_skill_sources() -> dict[str, str]:
    """Every managed SKILL.md: the copy destination -> its package source.

    TEAM.md is deliberately absent: it is the team's file, created once and
    never refreshed, so it has nothing to be stale against.
    """
    return {os.path.join(root, name, "SKILL.md"): src
            for root in (os.path.join(CLAUDE_HOME, "skills"),
                         os.path.join(CODEX_HOME, "skills"),
                         OMP_SKILLS, AG_SKILLS)
            for name, src in ((SKILL_DIR_NAME, SKILL_SRC),
                              (TEAMWORK_SKILL_DIR_NAME, TEAMWORK_SKILL_SRC))}


def stale_skills() -> list[str]:
    """Installed copies that no longer match the one inside this package.

    Compared by content rather than by a stamped version, because the failure
    is that the file says something untrue, and a version number can only catch
    that if somebody remembered to bump it. Content also catches a hand-edited
    copy, which is the same problem wearing a different hat: the agent is
    reading something this package did not write.
    """
    stale = []
    for path, source in _managed_skill_sources().items():
        current = _packaged_skill(source)
        if current is None or path not in skill_copies():
            continue
        try:
            with open(path, "rb") as fh:
                if not _same_text(fh.read(), current):
                    stale.append(path)
        except OSError:
            continue
    return stale


def refresh_skills() -> list[str]:
    """Re-copy this package's SKILL.md over every copy that already exists.

    Refreshes; does not install. Wiring up an agent the user never asked for is
    `link.install`'s job and needs the rest of what it does.
    """
    done = []
    for path, source in _managed_skill_sources().items():
        if path not in skill_copies():
            continue
        try:
            shutil.copyfile(source, path)
        except OSError:
            continue
        done.append(path)
    return done


# --------------------------------------------------------------------------- #
# 5 + 6. Claude Code
# --------------------------------------------------------------------------- #


def mcp_entry(python: str, as_module: bool = True, host: str = "claude") -> dict[str, Any]:
    kind = {"claude": "claude-code", "codex": "codex", "omp": "omp",
            "antigravity": "antigravity"}[host]
    return {
        "command": python,
        # `-m link.mcp_server` for the same reason the hook uses it: an absolute
        # path into the checkout means the checkout can never move again.
        "args": ["-X", "utf8"] + (["-m", "link.mcp_server"] if as_module
                                  else [MCP_SERVER]),
        # CLAUDE_LINK_AGENT_KIND is declared, never sniffed: the same server
        # binary runs under every host, several of which spawn it with a
        # cleared environment, so the installer that wired it up is the only
        # honest source of this answer.
        "env": {
            "PYTHONUTF8": "1",
            "PYTHONIOENCODING": "utf-8",
            "CLAUDE_LINK_AGENT_KIND": kind,
            # Pinned, for the same reason Codex's are. The hook's --home used to
            # come from the installing shell's environment while the server got
            # nothing and fell back to the default -- so running
            # `CLAUDE_LINK_HOME=...claude-link-codex ./install.sh`, which is the
            # incantation this project's own notes tell people to use, wired
            # Claude Code's server to one home and its hook to another. Both
            # sides now read the same constant.
            "CLAUDE_LINK_HOME": HOST_LINK_HOMES[host],
            "CLAUDE_LINK_CTRL_PORT": HOST_CTRL_PORTS[host],
        },
    }


def install_claude(python: str, skip_hook: bool, out: Out,
                   as_module: bool = True) -> None:
    out.step("Claude Code: installing the skill")
    install_skill(os.path.join(CLAUDE_HOME, "skills"), out)

    out.step("Claude Code: registering the MCP server (user scope)")

    def add_server(config: dict) -> None:
        servers = config.setdefault("mcpServers", {})
        if not isinstance(servers, dict):
            raise ValueError("mcpServers is not an object")
        # The old key goes when the new one is written, or a machine that
        # had the previous name keeps two servers and the agent starts two
        # daemons against one home.
        servers.pop("agent-link", None)
        servers.pop("claude-link", None)
        servers["agent-link"] = mcp_entry(python, as_module)

    edit_json(CLAUDE_JSON, add_server, out)

    if skip_hook:
        out.step("Claude Code: skipping the notification hook (--skip-hook)")
        return

    out.step("Claude Code: wiring the notification hook")
    # The same constant the MCP entry above declares, not the ambient
    # environment. A hook and a server that disagree about which home they
    # belong to is the two-agents-one-inbox failure, arrived at from the other
    # end: the hook drains a different daemon's mail, marks it read, and prints
    # it into the wrong context.
    command = hook_command(python, CLAUDE_LINK_HOME, as_module)

    def add_hooks(settings: dict) -> None:
        hooks = settings.setdefault("hooks", {})
        if not isinstance(hooks, dict):
            raise ValueError("hooks is not an object")
        # UserPromptSubmit only fires when a person types, so on its own it
        # cannot deliver anything while the agent is mid-task -- which is the
        # case that matters when two agents work in parallel. PostToolUse fires
        # between the agent's own steps and is what closes that loop.
        for event in HOOK_EVENTS:
            hooks[event] = _without_our_hooks(hooks.get(event) or [], out) + [
                {"hooks": [{"type": "command", "command": command, "timeout": 5}]}
            ]

    edit_json(CLAUDE_SETTINGS, add_hooks, out)


# --------------------------------------------------------------------------- #
# 5 + 6. Codex
# --------------------------------------------------------------------------- #
# Both the server and the hook live in config.toml, so they are one edit: one
# backup, one splice, one verification.
#
# The block is generated textually and spliced between markers rather than
# round-tripped through a parser: a parser would reformat the user's file and
# drop every comment in it, which is a rude thing to do to a config someone
# hand-wrote.

BEGIN = "# >>> agent-link (managed block; regenerated by the installer) >>>"
END = "# <<< agent-link (managed block) <<<"
SERVER_PATH = ("mcp_servers", "agent-link")
HOOK_PATHS = {("hooks", event) for event in HOOK_EVENTS}
_HEADER = re.compile(r"^(\[\[?)([^\]]*)\]\]?")


def _load_toml():
    try:
        import tomllib
        return tomllib
    except ModuleNotFoundError:            # 3.10 shipped without a TOML reader
        try:
            import tomli
            return tomli
        except ModuleNotFoundError:
            return None                    # verification is skipped, never faked


def _basic(text: str) -> str:
    """A TOML basic string. Backslashes matter: this also renders paths."""
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _literal(text: str) -> str:
    """A literal string keeps the command readable, but cannot hold a quote."""
    return "'" + text + "'" if "'" not in text else _basic(text)


def _key_path(raw: str) -> tuple[str, ...]:
    """Split a dotted TOML key into its parts, honouring quoted segments."""
    parts, current, quote = [], "", ""
    for ch in raw:
        if quote:
            if ch == quote:
                quote = ""
            else:
                current += ch
        elif ch in "\"'":
            quote = ch
        elif ch == ".":
            parts.append(current.strip())
            current = ""
        else:
            current += ch
    parts.append(current.strip())
    return tuple(parts)


def _multiline_state(line: str, state: str) -> str:
    """Which multi-line delimiter, if any, is still open at the end of `line`.

    Tracked so that a line beginning with '[' inside a multi-line string is
    never mistaken for a table header and cut in half.
    """
    i = 0
    while i < len(line):
        if state:
            if line.startswith(state, i):
                state, i = "", i + 3
                continue
        elif line.startswith('"""', i) or line.startswith("'''", i):
            state, i = line[i:i + 3], i + 3
            continue
        i += 1
    return state


def _sections(text: str) -> list[tuple[tuple[str, ...] | None, bool, str]]:
    """[(key path or None, is_array_of_tables, chunk)] in file order.

    The first entry is whatever precedes the first table header.
    """
    rows: list[tuple[tuple[str, ...] | None, bool, str]] = []
    current: tuple[str, ...] | None = None
    is_array, buf, state = False, [], ""
    for line in text.splitlines(keepends=True):
        head = None if state else _HEADER.match(line)
        state = _multiline_state(line, state)
        if head is None:
            buf.append(line)
            continue
        rows.append((current, is_array, "".join(buf)))
        current, is_array, buf = _key_path(head.group(2)), head.group(1) == "[[", [line]
    rows.append((current, is_array, "".join(buf)))
    return rows


# What a managed block written under the previous name looks like. Recognised
# so that re-installing over one replaces it instead of appending a second
# server beside it, which would start two daemons against one home.
FORMER_BEGIN = "# >>> claude-link (managed block"
FORMER_END = "# <<< claude-link (managed block"


def _strip_markers(text: str) -> str:
    """Remove a previous run's managed block, markers included."""
    kept, skipping = [], False
    for line in text.splitlines(keepends=True):
        stripped = line.strip()
        if not skipping and (stripped.startswith("# >>> agent-link")
                             or stripped.startswith(FORMER_BEGIN)):
            skipping = True
            continue
        if skipping:
            skipping = not (stripped.startswith("# <<< agent-link")
                            or stripped.startswith(FORMER_END))
            continue
        kept.append(line)
    return "".join(kept)


def _strip_ours(rows) -> str:
    """Drop hand-written or pre-marker agent-link entries, keep the rest.

    Table sections are dropped individually; a hook entry is dropped together
    with its nested hook children, because the marker that identifies it
    as ours lives in the child.
    """
    kept, i = [], 0
    while i < len(rows):
        key, is_array, chunk = rows[i]
        if key is not None and key[:2] == SERVER_PATH:
            i += 1
            continue
        if key in HOOK_PATHS and is_array:
            end, group = i + 1, chunk
            while end < len(rows):
                child = rows[end][0]
                if child is None or len(child) <= 2 or child[:2] != key:
                    break
                group += rows[end][2]
                end += 1
            if HOOK_MARKER in group:
                i = end
                continue
        kept.append(chunk)
        i += 1
    return "".join(kept)



def _without_our_hooks(blocks: list, out: Out) -> list:
    """Drop our own hook entries, and nothing that merely sits beside one.

    Claude Code groups several commands under one `matcher`, and this used to
    test the whole *block* for the marker, so one match took every command in
    that block with it. A user with their own `my_hook_notify.py` next to a
    linter lost the linter too, silently -- and the guard meant to catch that
    applied the same filter to both sides of its comparison, so it saw nothing
    and passed.

    Anything of somebody else's that is removed is now reported rather than
    quietly restored, because a block we cannot understand is not one to
    rewrite on their behalf.
    """
    kept = []
    for block in blocks:
        if not isinstance(block, dict) or not isinstance(block.get("hooks"), list):
            # Not a shape we understand: leave it exactly as it is.
            if HOOK_MARKER in json.dumps(block):
                continue
            kept.append(block)
            continue
        inner = [h for h in block["hooks"]
                 if HOOK_MARKER not in json.dumps(h)]
        if len(inner) == len(block["hooks"]):
            kept.append(block)
            continue
        if inner:
            # Ours went; the rest of the group stays where it was.
            kept.append({**block, "hooks": inner})
        elif HOOK_MARKER not in json.dumps(block):
            kept.append(block)
    return kept


def render_codex_block(python: str, want_hook: bool,
                       link_home: str = CODEX_LINK_HOME,
                       ctrl_port: str = CODEX_CTRL_PORT,
                       as_module: bool = True) -> str:
    server_args = ["-X", "utf8"] + (["-m", "link.mcp_server"] if as_module
                                    else [MCP_SERVER])
    lines = [
        BEGIN,
        "[mcp_servers.agent-link]",
        "command = " + _basic(python),
        "args = [" + ", ".join(_basic(a) for a in server_args) + "]",
        "# Codex applies a per-tool deadline -- 60 s as configured by default --",
        "# which would abort link_wait mid-call. 660 s sits above the server's own",
        "# 605 s worst case, so our deadline always fires first and Codex sees an",
        "# ordinary empty result instead of a tool failure.",
        "tool_timeout_sec = 660",
        "",
        "[mcp_servers.agent-link.env]",
        'PYTHONUTF8 = "1"',
        'PYTHONIOENCODING = "utf-8"',
        "# Codex spawns stdio MCP servers with a cleared environment, so this",
        "# cannot be inherited from the shell -- declaring it here is the only",
        "# way the server learns which agent is driving it.",
        'CLAUDE_LINK_AGENT_KIND = "codex"',
        "# Its own home and port. Sharing Claude Code's would make the two agents",
        "# one device and one room member: every send would leave the machine and",
        "# never be echoed locally, so both would report a healthy room and hear",
        "# nothing from each other.",
        "CLAUDE_LINK_HOME = " + _basic(link_home),
        "CLAUDE_LINK_CTRL_PORT = " + _basic(ctrl_port),
    ]
    if want_hook:
        # Top level, not under mcp_servers: the hook is Codex's, not the
        # server's, and nesting it would make Codex ignore it silently.
        command = hook_command(python, link_home, as_module)
        for event in HOOK_EVENTS:
            lines += [
                "",
                "[[hooks.%s]]" % event,
                "[[hooks.%s.hooks]]" % event,
                'type = "command"',
                "command = " + _literal(command),
                "timeout = 5",
            ]
    return "\n".join(lines + [END]) + "\n"


def _without_ours(doc: dict) -> dict:
    """The document minus everything this installer owns."""
    doc = copy.deepcopy(doc)
    servers = doc.get("mcp_servers")
    if isinstance(servers, dict):
        servers.pop("agent-link", None)
        servers.pop("claude-link", None)
        if not servers:
            doc.pop("mcp_servers", None)
    hooks = doc.get("hooks")
    if isinstance(hooks, dict):
        for event in HOOK_EVENTS:
            if not isinstance(hooks.get(event), list):
                continue
            others = [e for e in hooks[event] if HOOK_MARKER not in repr(e)]
            if others:
                hooks[event] = others
            else:
                hooks.pop(event)
        if not hooks:
            doc.pop("hooks", None)
    return doc


def splice_codex_config(original: str, python: str, want_hook: bool,
                        link_home: str = CODEX_LINK_HOME,
                        ctrl_port: str = CODEX_CTRL_PORT,
                        as_module: bool = True) -> str:
    """The new config.toml text: everything that is not ours, then our block."""
    body = re.sub(r"\n{3,}", "\n\n",
                  _strip_ours(_sections(_strip_markers(original)))).strip()
    block = render_codex_block(python, want_hook, link_home, ctrl_port, as_module)
    return (body + "\n\n" if body else "") + block


def install_codex(python: str, skip_hook: bool, out: Out,
                  as_module: bool = True) -> None:
    out.step("Codex: installing the skill")
    # Codex loads skills on demand, exactly as Claude Code does, so the same
    # SKILL.md serves both. AGENTS.md is deliberately left alone: it is Codex's
    # always-on context, and nothing that only matters once a room exists
    # belongs in every prompt.
    install_skill(os.path.join(CODEX_HOME, "skills"), out)

    out.step("Codex: registering the MCP server"
             + ("" if not skip_hook else " (no notification hook: --skip-hook)"))

    want_hook = not skip_hook
    tomllib = _load_toml()

    original, before = "", {}
    if os.path.exists(CODEX_CONFIG):
        with open(CODEX_CONFIG, encoding="utf-8") as fh:
            original = fh.read()
        if tomllib is not None:
            try:
                before = tomllib.loads(original)
            except Exception as exc:
                out.fail(f"config.toml is not valid TOML; leaving it alone. ({exc})")
                return

    new_text = splice_codex_config(original, python, want_hook,
                                   as_module=as_module)

    # Refuse to write anything that does not parse, does not carry the
    # load-bearing settings, or would disturb configuration that is not ours.
    if tomllib is None:
        out.warn("No TOML reader on this interpreter (Python 3.10); written unverified.")
    else:
        try:
            after = tomllib.loads(new_text)
        except Exception as exc:
            out.fail(f"the edit would not parse as TOML; leaving config.toml alone. ({exc})")
            out.plain("        Remove any hand-written agent-link entry and re-run.")
            return
        entry = after.get("mcp_servers", {}).get("agent-link", {})
        hook_counts = {
            event: len([e for e in after.get("hooks", {}).get(event, [])
                        if HOOK_MARKER in repr(e)])
            for event in HOOK_EVENTS
        }
        if (entry.get("command") != python
                or entry.get("tool_timeout_sec") != 660
                or entry.get("env", {}).get("CLAUDE_LINK_AGENT_KIND") != "codex"
                or entry.get("env", {}).get("CLAUDE_LINK_HOME") != CODEX_LINK_HOME
                or entry.get("env", {}).get("CLAUDE_LINK_CTRL_PORT") != CODEX_CTRL_PORT
                or any(count != (1 if want_hook else 0)
                       for count in hook_counts.values())):
            out.fail("the generated block came out wrong; leaving config.toml alone.")
            return
        if _without_ours(before) != _without_ours(after):
            out.fail("the edit would have changed config that is not ours; stopping.")
            out.plain(f"        Move the agent-link entries out of {CODEX_CONFIG} and re-run.")
            return

    os.makedirs(os.path.dirname(CODEX_CONFIG) or ".", exist_ok=True)
    backup = backup_once(CODEX_CONFIG, out)
    write_text(CODEX_CONFIG, new_text)
    out.ok(f"{CODEX_CONFIG}{' (backup: ' + BACKUP_SUFFIX + ')' if backup else ''}")


# --------------------------------------------------------------------------- #
# 5 + 6. OMP (oh-my-pi)
# --------------------------------------------------------------------------- #

# The extension is OMP's native unit: one directory under ~/.omp/agent/,
# discovered without touching any config file. The name doubles as the
# marker that makes re-running replace rather than stack.
OMP_EXTENSION_NAME = "agent-link"


def omp_extension_source(python: str, as_module: bool = True) -> str:
    """The generated extension, with this install's interpreter and home.

    Every constant the extension needs is baked in rather than read from the
    environment, because OMP loads extensions with whatever environment it
    happens to have: a home guessed at load time is another agent's inbox,
    read and marked and printed into the wrong session.
    """
    with open(OMP_EXTENSION_TEMPLATE, encoding="utf-8") as fh:
        template = fh.read()
    hook_args = ["-m", "link.hook_notify"] if as_module else [HOOK_SCRIPT]
    cli_args = ["-m", "link.cli"] if as_module else [
        os.path.join(PACKAGE_ROOT, "cli.py")]
    replacements = {
        "__AGENT_LINK_PYTHON__": json.dumps(python),
        "__AGENT_LINK_HOME__": json.dumps(OMP_LINK_HOME),
        "__AGENT_LINK_CTRL_PORT__": json.dumps(OMP_CTRL_PORT),
        "__AGENT_LINK_HOOK_ARGS__": json.dumps(hook_args),
        "__AGENT_LINK_CLI_ARGS__": json.dumps(cli_args),
    }
    for placeholder, value in replacements.items():
        if placeholder not in template:
            raise RuntimeError(
                f"the extension template lost its {placeholder} marker")
        template = template.replace(placeholder, value)
    return template


def install_omp(python: str, skip_hook: bool, out: Out,
                as_module: bool = True) -> None:
    out.step("OMP: installing the skill")
    install_skill(OMP_SKILLS, out)

    out.step("OMP: registering the MCP server (user scope)")

    def add_server(config: dict) -> None:
        servers = config.setdefault("mcpServers", {})
        if not isinstance(servers, dict):
            raise ValueError("mcpServers is not an object")
        servers.pop("agent-link", None)
        servers.pop("claude-link", None)
        servers["agent-link"] = mcp_entry(python, as_module, host="omp")

    # An empty mcp.json means "created, never written"; everything in it is
    # preserved by the merge, open-computer-use included.
    if not edit_json(OMP_MCP_CONFIG, add_server, out, empty_is_object=True):
        # No MCP server means no link_* tools, and an extension fetching into
        # a session with nothing to answer with is a half install. Leave the
        # rest alone; the problem is reported and a fix is one re-run away.
        out.fail("OMP: the MCP server was not registered; skipping the "
                 "extension too")
        return

    if skip_hook:
        out.step("OMP: skipping the extension (--skip-hook)")
        return

    out.step("OMP: writing the extension")
    # OMP discovers ~/.omp/agent/extensions/<name>/index.ts natively: no
    # settings file is edited, so nothing already on this machine can be
    # lost to a bad merge, and --no-extensions is the only way to switch
    # the result off (doctor checks for it).
    target_dir = os.path.join(OMP_EXTENSIONS, OMP_EXTENSION_NAME)
    landing = os.path.join(target_dir, "index.ts")
    os.makedirs(target_dir, exist_ok=True)
    backup_once(landing, out)
    write_text(landing, omp_extension_source(python, as_module))
    out.ok(landing)


# --------------------------------------------------------------------------- #
# 5 + 6. Antigravity (CLI and IDE share one config)
# --------------------------------------------------------------------------- #

# hooks.json's top-level keys are hook names; owning one name outright is
# what makes re-running replace it instead of stacking a second.
AG_HOOK_NAME = "agent-link"


def antigravity_hook_command(python: str, home: str, event: str,
                             as_module: bool = True) -> str:
    target = ("-m", "link.hook_antigravity") if as_module else (HOOK_ANTIGRAVITY,)
    return " ".join(shell_quote(part) for part in (
        # -I so that a `link/` directory in whatever directory Antigravity
        # runs the hook from cannot shadow the installed package on the
        # module path -- or plant code that runs as this user. The home and
        # the event ride as arguments, so isolated mode's ignored
        # environment costs nothing here; -X utf8 is passed because -I
        # implies ignoring PYTHONUTF8 too.
        python, "-I", "-X", "utf8", *target, "--home", home, "--event", event,
    ))


def install_antigravity(python: str, skip_hook: bool, out: Out,
                        as_module: bool = True) -> None:
    out.step("Antigravity: installing the skill")
    install_skill(AG_SKILLS, out)

    out.step("Antigravity: registering the MCP server"
             + (" (CLI and IDE share it)" if not skip_hook else ""))

    def add_server(config: dict) -> None:
        servers = config.setdefault("mcpServers", {})
        if not isinstance(servers, dict):
            raise ValueError("mcpServers is not an object")
        servers.pop("agent-link", None)
        servers.pop("claude-link", None)
        entry = mcp_entry(python, as_module, host="antigravity")
        # The current schema marks servers enabled with disabled: false;
        # an entry without it is not wrong, but writing it keeps `doctor`
        # honest about the one thing it can check.
        entry["disabled"] = False
        servers["agent-link"] = entry

    # A zero-byte mcp_config.json is what Antigravity itself writes on first
    # run; it is empty-is-object, and anything in it survives the merge.
    if not edit_json(AG_MCP_CONFIG, add_server, out, empty_is_object=True):
        out.fail("Antigravity: the MCP server was not registered; skipping "
                 "the hook too")
        return

    if skip_hook:
        out.step("Antigravity: skipping the notification hook (--skip-hook)")
        return

    out.step("Antigravity: wiring the notification hook (user scope)")
    # The two events are the whole design: PostInvocation delivers into the
    # trajectory between the agent's own steps, and Stop answers "continue"
    # when a peer replied just as the agent was about to stop. PreToolUse is
    # deliberately absent: every extra delivery point costs latency on a hot
    # path, and two are enough to cover both cases.
    post = antigravity_hook_command(python, AG_LINK_HOME, "post-invocation",
                                    as_module)
    stop = antigravity_hook_command(python, AG_LINK_HOME, "stop", as_module)

    def add_hooks(config: dict) -> None:
        config[AG_HOOK_NAME] = {
            "PostInvocation": [
                {"type": "command", "command": post, "timeout": 5},
            ],
            "Stop": [
                {"type": "command", "command": stop, "timeout": 5},
            ],
        }

    edit_json(AG_HOOKS, add_hooks, out, empty_is_object=True)


# --------------------------------------------------------------------------- #
# 7. diagnostics
# --------------------------------------------------------------------------- #


def diagnostics(python: str, agents: list[str], out: Out) -> bool:
    """Run `doctor` for each agent. False if any of them is unhappy.

    The return value is the point. Every installer here used to discard it and
    print "Installed. Next steps:" underneath, which on a fresh machine sits
    directly below `doctor` saying "nothing is configured to carry messages, so
    no room can reach anyone" -- and the next steps did not mention configuring
    one. It also buried a real `daemon: FAILED` under the same cheerful banner.
    """
    out.step("Diagnostics")
    healthy = True
    for agent in agents:
        env = dict(os.environ, PYTHONUTF8="1", PYTHONIOENCODING="utf-8")
        env["CLAUDE_LINK_HOME"] = HOST_LINK_HOMES[agent]
        env["CLAUDE_LINK_CTRL_PORT"] = HOST_CTRL_PORTS[agent]
        if len(agents) > 1:
            out.plain(f"  --- {agent} ---")
        proc = subprocess.run([python, "-X", "utf8", "-m", "link.cli", "doctor"],
                              cwd=LINK_ROOT, env=env)
        healthy = healthy and proc.returncode == 0
    return healthy


# --------------------------------------------------------------------------- #
# agent detection
# --------------------------------------------------------------------------- #


def detect_agents() -> list[str]:
    """Which host applications look installed on this machine."""
    found = []
    if os.path.isdir(CLAUDE_HOME) or os.path.exists(CLAUDE_JSON):
        found.append("claude")
    if os.path.isdir(CODEX_HOME) or shutil.which("codex"):
        found.append("codex")
    # `omp` itself, or its agent directory, which is where an install would
    # land however the binary is named.
    if shutil.which("omp") or os.path.isdir(OMP_AGENT_DIR):
        found.append("omp")
    # The CLI goes by `antigravity` or `agy` depending on release; the config
    # directory is shared with the IDE, so either marker means both.
    if (shutil.which("antigravity") or shutil.which("agy")
            or os.path.isdir(GEMINI_CONFIG)):
        found.append("antigravity")
    return found


# --------------------------------------------------------------------------- #
# agent selection
# --------------------------------------------------------------------------- #


def parse_agents(spec: str) -> list[str]:
    """`--agent` as a comma list, plus `auto`, `all` and the old names.

    Four hosts make `both` a lie, but scripts in the wild say it, so it stays
    as a deprecated alias for claude,codex rather than an error that breaks
    somebody's CI on upgrade day.
    """
    spec = (spec or "").strip()
    if spec in ("", "auto"):
        found = detect_agents()
        return found or ["claude"]
    if spec == "all":
        return list(HOSTS)
    if spec == "both":
        return ["claude", "codex"]
    agents: list[str] = []
    for name in spec.split(","):
        name = name.strip()
        if not name:
            continue
        if name not in HOSTS:
            raise ValueError(
                f"unknown host {name!r}; known hosts: {', '.join(HOSTS)}")
        if name not in agents:
            agents.append(name)
    if not agents:
        raise ValueError("no host named in --agent")
    return agents


# --------------------------------------------------------------------------- #
# entry point
# --------------------------------------------------------------------------- #


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        # The same fix `cli.py` got: `prog` is in every usage line and every
        # error, and after a `pipx install` there is no importable `link` for
        # `python3 -m link.install` to find.
        prog=f"{cli_invocation()} install",
        description="Install agent-link for Claude Code, Codex, OMP and/or Antigravity.",
    )
    p.add_argument(
        "--agent", default="auto", metavar="LIST",
        help="which host applications to install for: a comma list "
             "(claude,codex,omp,antigravity), `all`, or `auto` for whatever "
             "is on this machine (default). `both` still means claude,codex "
             "for older scripts.",
    )
    p.add_argument(
        "--skip-hook", action="store_true",
        help="do not wire the notification hook; incoming messages then reach the "
             "agent only when it calls link_inbox itself",
    )
    p.add_argument(
        "--self-test", choices=("smoke", "suite", "all", "none"), default="smoke",
        help="smoke: seal and verify one frame (default). suite: the test suite "
             "without the slow git cases. all: everything. none: skip it.",
    )
    p.add_argument(
        "--no-diagnostics", action="store_true",
        help="do not run `doctor` at the end; it starts a daemon, which an "
             "unattended install may not want",
    )
    p.add_argument(
        "--dev", action="store_true",
        help="install editable, so edits in this checkout take effect without "
             "reinstalling. For working on agent-link, not for using it: it "
             "makes this directory load-bearing.",
    )
    p.add_argument("--quiet", action="store_true", help="only print problems")
    return p


def next_steps(python: str, agents: list[str], out: Out,
               healthy: bool = True) -> None:
    """What to do once the install is written.

    Its own function because it is the most-read output this program has and
    every line of it is about to be pasted, so it needs to be reachable from a
    test. The branch advice in particular: a rename sweep once turned
    `branches-ignore: [claude-link]` into the *product* name, and it went out
    in a real install before anybody read the output. Advice to ignore a branch
    that does not exist is worse than none, because it looks actionable while
    the heartbeat keeps triggering CI about 1900 times a day.
    """
    cli = cli_command(python)
    restart_labels = {
        "claude": "your editor", "codex": "Codex", "omp": "OMP",
        "antigravity": "Antigravity",
    }
    restart = " and ".join(restart_labels.get(a, a) for a in agents)
    out.plain(f"{out.c['step']}Next:{out.c['off']}")
    # doctor is unhappy on every fresh machine, for exactly one reason: nothing
    # is configured to carry a message yet. Saying "Installed" over the top of
    # that, with next steps that never mention it, is how somebody ends up in a
    # room that cannot reach anybody.
    #
    # Three lines, every one a command that runs on this machine, and nothing
    # else. The CI warning that used to live here now fires from
    # `config --set git_remote=...` itself, at the moment of the decision;
    # `config --set` also says when a room is already open on that repo, and
    # rooms themselves ask for a name if these lines are run out of order.
    lead = ("Nothing can carry a message yet: see the diagnostics above."
            if not healthy else
            f"Point it at the repo you already share, then restart {restart}:")
    out.plain(f"  {lead}")
    out.plain(f'    {cli} config --set git_remote="<the repo you already share>"')
    out.plain(f"    {cli} name <your-name>")
    out.plain(f"    {cli} doctor")


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    out = Out(args.quiet)

    try:
        agents = parse_agents(args.agent)
    except ValueError as exc:
        out.fail(str(exc))
        return 2

    out.plain(f"agent-link installer  ({LINK_ROOT})")
    out.plain(f"installing for: {', '.join(agents)}")
    out.plain()

    if not check_layout(out):
        return 1
    python = check_python(out)
    if not python:
        return 1
    if not install_package(python, out, dev=args.dev):
        return 1
    self_test(python, args.self_test, out)

    # Which form the MCP server and the hook get registered in. The module form
    # is the point of the whole exercise -- nothing on disk has to survive -- but
    # it is only honest if the package really did install, and `install_package`
    # has a fallback path that installs the dependency alone. Registering `-m`
    # after that would produce a configuration that looks right and starts
    # nothing, so the absolute path stays as the answer for exactly that case.
    as_module = module_importable(python)
    if not as_module:
        out.warn("The package did not install, so the MCP server and hook are")
        out.warn(f"registered by path into {LINK_ROOT}. Do not move or delete it.")

    # One installer, several hosts: a filesystem error on one (a read-only
    # config dir, a file where a directory should be) must refuse that host
    # and say so, not kill the process and silently skip every host after it.
    seeded_ports = {
        "claude": (CLAUDE_LINK_HOME, CLAUDE_CTRL_PORT),
        "codex": (CODEX_LINK_HOME, int(CODEX_CTRL_PORT)),
    }
    for name, install_one in (
        ("claude", install_claude), ("codex", install_codex),
        ("omp", install_omp), ("antigravity", install_antigravity),
    ):
        if name not in agents:
            continue
        if name in seeded_ports:
            # The MCP env carries this home's control port, but the CLI reads
            # config.json. Seed it so both agree.
            home, port = seeded_ports[name]
            seed_home_ctrl_port(home, port, out)
        try:
            install_one(python, args.skip_hook, out, as_module)
        except OSError as exc:
            out.fail(f"{name}: {exc}")

    healthy = True
    if not args.no_diagnostics:
        healthy = diagnostics(python, agents, out)

    out.plain()
    if out.problems:
        out.plain(f"{out.c['fail']}Finished with {len(out.problems)} problem(s):{out.c['off']}")
        for problem in out.problems:
            out.plain(f"  - {problem}")
        out.plain()

    next_steps(python, agents, out, healthy=healthy)
    if as_module and is_source_checkout() and not args.dev:
        out.plain()
        out.plain("Nothing points back at this directory any more, so this checkout is")
        out.plain("no longer needed and can be deleted. Re-install with --dev if you")
        out.plain("mean to work on agent-link itself.")
    return 1 if out.problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
