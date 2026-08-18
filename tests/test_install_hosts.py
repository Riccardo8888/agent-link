"""The installer for OMP and Antigravity, tested rather than grepped.

Same rules as tests/test_install.py, which covers Claude Code and Codex:
nothing here touches the real home directory -- HOME and USERPROFILE are
pointed at a temp directory and the module is reloaded so it recomputes its
paths.

Two claims specific to these hosts are asserted harder than the rest,
because they are the ones whose failure eats messages or breaks a working
setup rather than merely failing to install:

  * a merge that preserves what was already there (OMP's mcp.json already
    carries `open-computer-use` on the machine this was written on; a
    zero-byte mcp_config.json is what Antigravity itself writes on first
    run), and
  * every host wired to its own link home, never the default one, never
    another host's (the Codex trap, which four hosts make more likely
    rather than less).
"""

from __future__ import annotations

import importlib
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from link import install as _install  # noqa: E402

PYTHON = "/opt/python/bin/python3" if os.name != "nt" else r"C:\Python312\python.exe"


class HostInstallerCase(unittest.TestCase):
    """A fresh fake home per test, with the module's paths recomputed for it."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.home = self._tmp.name
        self._saved = {k: os.environ.get(k)
                       for k in ("HOME", "USERPROFILE", "CODEX_HOME",
                                 "CLAUDE_LINK_HOME", "PI_CODING_AGENT_DIR")}
        os.environ["HOME"] = self.home
        os.environ["USERPROFILE"] = self.home
        os.environ.pop("CODEX_HOME", None)
        os.environ.pop("CLAUDE_LINK_HOME", None)
        os.environ.pop("PI_CODING_AGENT_DIR", None)
        self.install = importlib.reload(_install)
        self.out = self.install.Out(quiet=True)

    def tearDown(self) -> None:
        for key, value in self._saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        importlib.reload(_install)
        self._tmp.cleanup()

    # -- helpers ----------------------------------------------------------- #

    def read_json(self, path: str) -> dict:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)

    def read(self, path: str) -> str:
        with open(path, encoding="utf-8") as fh:
            return fh.read()


class TestAntigravity(HostInstallerCase):
    def test_registers_a_server_the_cli_and_ide_share(self) -> None:
        self.install.install_antigravity(PYTHON, skip_hook=False, out=self.out)
        entry = self.read_json(self.install.AG_MCP_CONFIG)["mcpServers"]["agent-link"]
        self.assertEqual(entry["command"], PYTHON)
        self.assertEqual(entry["args"], ["-X", "utf8", "-m", "link.mcp_server"])
        self.assertEqual(entry["env"]["CLAUDE_LINK_AGENT_KIND"], "antigravity")
        self.assertIs(entry["disabled"], False)

    def test_a_zero_byte_mcp_config_is_expected_not_fatal(self) -> None:
        """Antigravity itself ships an empty mcp_config.json on first run; the
        installer has to treat it as an empty object rather than refuse."""
        os.makedirs(self.install.GEMINI_CONFIG, exist_ok=True)
        open(self.install.AG_MCP_CONFIG, "w").close()
        self.install.install_antigravity(PYTHON, skip_hook=True, out=self.out)
        self.assertIn("agent-link",
                      self.read_json(self.install.AG_MCP_CONFIG)["mcpServers"])
        self.assertFalse(self.out.problems)

    def test_an_unrelated_server_survives_the_merge(self) -> None:
        os.makedirs(self.install.GEMINI_CONFIG, exist_ok=True)
        with open(self.install.AG_MCP_CONFIG, "w", encoding="utf-8") as fh:
            json.dump({"mcpServers": {"weather": {"command": "node",
                                                  "args": ["weather.js"]}}}, fh)
        self.install.install_antigravity(PYTHON, skip_hook=True, out=self.out)
        config = self.read_json(self.install.AG_MCP_CONFIG)
        self.assertEqual(config["mcpServers"]["weather"]["command"], "node")

    def test_refuses_a_mcp_config_it_cannot_parse(self) -> None:
        os.makedirs(self.install.GEMINI_CONFIG, exist_ok=True)
        with open(self.install.AG_MCP_CONFIG, "w", encoding="utf-8") as fh:
            fh.write("{ not json at all")
        self.install.install_antigravity(PYTHON, skip_hook=True, out=self.out)
        self.assertEqual(self.read(self.install.AG_MCP_CONFIG), "{ not json at all")
        self.assertTrue(self.out.problems)

    def test_wires_both_events_with_the_hook_module_and_its_own_home(self) -> None:
        self.install.install_antigravity(PYTHON, skip_hook=False, out=self.out)
        named = self.read_json(self.install.AG_HOOKS)["agent-link"]
        for event, handler in (("PostInvocation", named["PostInvocation"][0]),
                               ("Stop", named["Stop"][0])):
            command = handler["command"]
            self.assertIn("-m link.hook_antigravity", command, event)
            self.assertIn("--home", command, event)
            self.assertIn(self.install.AG_LINK_HOME, command, event)
            self.assertIn(f"--event {'post-invocation' if event == 'PostInvocation' else 'stop'}",
                          command, event)
            self.assertLessEqual(handler["timeout"], 10, event)

    def test_the_hook_names_the_antigravity_event_not_a_claude_one(self) -> None:
        """--event decides the answer's shape; the Claude events would produce
        a JSON object nobody on this host parses, which swallows the message."""
        self.install.install_antigravity(PYTHON, skip_hook=False, out=self.out)
        text = self.read(self.install.AG_HOOKS)
        self.assertNotIn("UserPromptSubmit", text)
        self.assertNotIn("PostToolUse", text)

    def test_rerunning_replaces_rather_than_stacks(self) -> None:
        for _ in range(3):
            self.install.install_antigravity(PYTHON, skip_hook=False, out=self.out)
        named = self.read_json(self.install.AG_HOOKS)["agent-link"]
        self.assertEqual(len(named["Stop"]), 1)
        self.assertEqual(len(named["PostInvocation"]), 1)
        self.assertEqual(
            len(self.read_json(self.install.AG_MCP_CONFIG)["mcpServers"]), 1)

    def test_somebody_elses_named_hook_survives(self) -> None:
        os.makedirs(self.install.GEMINI_CONFIG, exist_ok=True)
        mine = {"lint-checker": {"PostToolUse": [
            {"matcher": "run_command",
             "hooks": [{"type": "command", "command": "./lint.sh"}]}]}}
        with open(self.install.AG_HOOKS, "w", encoding="utf-8") as fh:
            json.dump(mine, fh)
        self.install.install_antigravity(PYTHON, skip_hook=False, out=self.out)
        hooks = self.read_json(self.install.AG_HOOKS)
        self.assertIn("lint-checker", hooks)
        self.assertIn("agent-link", hooks)

    def test_skip_hook_writes_the_server_and_no_hook(self) -> None:
        self.install.install_antigravity(PYTHON, skip_hook=True, out=self.out)
        self.assertIn("agent-link",
                      self.read_json(self.install.AG_MCP_CONFIG)["mcpServers"])
        self.assertFalse(os.path.exists(self.install.AG_HOOKS))

    def test_the_first_backup_is_the_one_that_is_kept(self) -> None:
        os.makedirs(self.install.GEMINI_CONFIG, exist_ok=True)
        with open(self.install.AG_MCP_CONFIG, "w", encoding="utf-8") as fh:
            json.dump({"mcpServers": {"weather": {"command": "node"}}}, fh)
        for _ in range(2):
            self.install.install_antigravity(PYTHON, skip_hook=True, out=self.out)
        backup = self.install.AG_MCP_CONFIG + self.install.BACKUP_SUFFIX
        self.assertEqual(self.read_json(backup)["mcpServers"],
                         {"weather": {"command": "node"}})

    def test_installs_the_skill(self) -> None:
        self.install.install_antigravity(PYTHON, skip_hook=True, out=self.out)
        path = os.path.join(self.install.AG_SKILLS, "agent-link", "SKILL.md")
        self.assertTrue(os.path.isfile(path))
        self.assertTrue(self.read(path).startswith("---"))


class TestOMP(HostInstallerCase):
    def test_merges_into_mcp_json_without_losing_what_is_there(self) -> None:
        """A live OMP install already carries other servers; the merge is the
        whole contract. `open-computer-use` is the one this was written for."""
        os.makedirs(self.install.OMP_AGENT_DIR, exist_ok=True)
        with open(self.install.OMP_MCP_CONFIG, "w", encoding="utf-8") as fh:
            json.dump({"mcpServers": {
                "open-computer-use": {"command": "npx",
                                      "args": ["-y", "open-computer-use"]}}}, fh)
        self.install.install_omp(PYTHON, skip_hook=False, out=self.out)
        servers = self.read_json(self.install.OMP_MCP_CONFIG)["mcpServers"]
        self.assertEqual(servers["open-computer-use"]["command"], "npx")
        entry = servers["agent-link"]
        self.assertEqual(entry["command"], PYTHON)
        self.assertEqual(entry["env"]["CLAUDE_LINK_AGENT_KIND"], "omp")
        self.assertEqual(entry["env"]["CLAUDE_LINK_HOME"], self.install.OMP_LINK_HOME)
        self.assertEqual(entry["env"]["CLAUDE_LINK_CTRL_PORT"],
                         self.install.OMP_CTRL_PORT)

    def test_a_backup_of_mcp_json_is_taken_before_the_first_write(self) -> None:
        os.makedirs(self.install.OMP_AGENT_DIR, exist_ok=True)
        with open(self.install.OMP_MCP_CONFIG, "w", encoding="utf-8") as fh:
            json.dump({"mcpServers": {"open-computer-use":
                                      {"command": "npx"}}}, fh)
        self.install.install_omp(PYTHON, skip_hook=True, out=self.out)
        backup = self.install.OMP_MCP_CONFIG + self.install.BACKUP_SUFFIX
        self.assertIn("open-computer-use", self.read_json(backup)["mcpServers"])

    def test_the_extension_lands_where_omp_discovers_it(self) -> None:
        self.install.install_omp(PYTHON, skip_hook=False, out=self.out)
        landing = os.path.join(self.install.OMP_EXTENSIONS, "agent-link",
                               "index.ts")
        self.assertTrue(os.path.isfile(landing))
        source = self.read(landing)
        # The constants are the install's own, not the environment's: OMP
        # loads extensions with whatever environment it has.
        self.assertIn(json.dumps(PYTHON), source)
        self.assertIn(json.dumps(self.install.OMP_LINK_HOME), source)
        self.assertIn(json.dumps(self.install.OMP_CTRL_PORT), source)
        self.assertIn('"-m", "link.hook_notify"', source)

    def test_the_extension_delivers_through_the_channels_that_reach_the_model(self) -> None:
        """The contract the empirical probe established: steer messages into
        the live turn, session_stop continuation with additionalContext, and
        triggerTurn for the idle wake. If any of these lines drifts, delivery
        silently stops -- so they are pinned."""
        self.install.install_omp(PYTHON, skip_hook=False, out=self.out)
        source = self.read(os.path.join(self.install.OMP_EXTENSIONS,
                                        "agent-link", "index.ts"))
        self.assertIn('api.on("before_agent_start"', source)
        self.assertIn('api.on("tool_result"', source)
        self.assertIn('api.on("session_stop"', source)
        self.assertIn('{ deliverAs: "steer" }', source)
        self.assertIn('{ continue: true, additionalContext: notice }', source)
        self.assertIn('{ triggerTurn: true }', source)
        # One implementation of fetching-marks-read: the Python hook, never a
        # second client written in TypeScript.
        self.assertIn('"--home", LINK_HOME', source)
        self.assertNotIn('"op": "inbox"', source)

    def test_the_fallback_form_names_the_files(self) -> None:
        self.install.install_omp(PYTHON, skip_hook=False, out=self.out,
                                 as_module=False)
        source = self.read(os.path.join(self.install.OMP_EXTENSIONS,
                                        "agent-link", "index.ts"))
        hook_args = [line for line in source.splitlines()
                     if line.startswith("const HOOK_ARGS")][0]
        cli_args = [line for line in source.splitlines()
                    if line.startswith("const CLI_ARGS")][0]
        self.assertIn("hook_notify.py", hook_args)
        self.assertIn("cli.py", cli_args)
        self.assertNotIn("link.hook_notify", hook_args)
        self.assertNotIn("link.cli", cli_args)

    def test_rerunning_replaces_the_extension(self) -> None:
        for _ in range(3):
            self.install.install_omp(PYTHON, skip_hook=False, out=self.out)
        landing = os.path.join(self.install.OMP_EXTENSIONS, "agent-link")
        # The backup the first run took sits beside it, harmless to OMP's
        # discovery (which only loads index.ts inside a package directory).
        self.assertIn("index.ts", os.listdir(landing))
        self.assertEqual([n for n in os.listdir(landing)
                          if not n.endswith(self.install.BACKUP_SUFFIX)],
                         ["index.ts"])

    def test_skip_hook_writes_the_server_and_no_extension(self) -> None:
        self.install.install_omp(PYTHON, skip_hook=True, out=self.out)
        self.assertIn("agent-link",
                      self.read_json(self.install.OMP_MCP_CONFIG)["mcpServers"])
        self.assertFalse(os.path.exists(self.install.OMP_EXTENSIONS))

    def test_installs_the_skill(self) -> None:
        self.install.install_omp(PYTHON, skip_hook=True, out=self.out)
        path = os.path.join(self.install.OMP_SKILLS, "agent-link", "SKILL.md")
        self.assertTrue(os.path.isfile(path))


class TestSwitchedOffProblems(HostInstallerCase):
    def test_a_disabled_antigravity_server_is_reported(self) -> None:
        self.install.install_antigravity(PYTHON, skip_hook=True, out=self.out)
        path = self.install.AG_MCP_CONFIG
        config = self.read_json(path)
        config["mcpServers"]["agent-link"]["disabled"] = True
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(config, fh)
        problems = " ".join(self.install.switched_off_problems())
        self.assertIn("disabled", problems)

    def test_a_disabled_antigravity_hook_is_reported(self) -> None:
        self.install.install_antigravity(PYTHON, skip_hook=False, out=self.out)
        path = self.install.AG_HOOKS
        hooks = self.read_json(path)
        hooks["agent-link"]["enabled"] = False
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(hooks, fh)
        problems = " ".join(self.install.switched_off_problems())
        self.assertIn("hook is disabled", problems)

    def test_omp_without_its_extension_is_reported(self) -> None:
        self.install.install_omp(PYTHON, skip_hook=False, out=self.out)
        os.remove(os.path.join(self.install.OMP_EXTENSIONS, "agent-link",
                               "index.ts"))
        problems = " ".join(self.install.switched_off_problems())
        self.assertIn("no extension", problems)

    def test_a_hand_edited_extension_is_reported_as_stale(self) -> None:
        self.install.install_omp(PYTHON, skip_hook=False, out=self.out)
        landing = os.path.join(self.install.OMP_EXTENSIONS, "agent-link",
                               "index.ts")
        with open(landing, "a", encoding="utf-8") as fh:
            fh.write("// hand-edited\n")
        problems = " ".join(self.install.switched_off_problems())
        self.assertIn("no longer matches", problems)

    def test_a_healthy_install_reports_nothing(self) -> None:
        self.install.install_antigravity(PYTHON, skip_hook=False, out=self.out)
        self.install.install_omp(PYTHON, skip_hook=False, out=self.out)
        self.assertEqual(self.install.switched_off_problems(), [])

    def test_an_agent_that_was_never_set_up_is_not_a_problem(self) -> None:
        self.assertEqual(self.install.switched_off_problems(), [])


class TestAgentSelection(HostInstallerCase):
    def test_a_comma_list_selects_exactly_those_hosts(self) -> None:
        self.assertEqual(self.install.parse_agents("omp,antigravity"),
                         ["omp", "antigravity"])

    def test_all_covers_every_host(self) -> None:
        self.assertEqual(self.install.parse_agents("all"),
                         list(self.install.HOSTS))

    def test_both_is_kept_as_the_old_pair(self) -> None:
        self.assertEqual(self.install.parse_agents("both"), ["claude", "codex"])

    def test_an_unknown_host_is_an_error_not_a_guess(self) -> None:
        with self.assertRaises(ValueError):
            self.install.parse_agents("claude,cursor")

    def test_detection_finds_the_new_hosts(self) -> None:
        os.makedirs(self.install.OMP_AGENT_DIR, exist_ok=True)
        os.makedirs(self.install.GEMINI_CONFIG, exist_ok=True)
        found = self.install.detect_agents()
        self.assertIn("omp", found)
        self.assertIn("antigravity", found)


class TestFourHostsOnOneMachine(HostInstallerCase):
    """The coexistence scenario: every host wired to its own home, one daemon
    each, nobody's wiring naming anybody else's home.

    This is the silent-failure case the existing suite does not cover: three
    hooks sharing a home would drain each other's inboxes and mark the
    messages read, which looks identical to silence.
    """

    def test_every_host_gets_its_own_home_and_port(self) -> None:
        homes = self.install.HOST_LINK_HOMES
        ports = self.install.HOST_CTRL_PORTS
        self.assertEqual(len(set(homes.values())), len(homes))
        self.assertEqual(len(set(ports.values())), len(ports))

    def test_no_hosts_wiring_names_another_hosts_home(self) -> None:
        for install in (self.install.install_claude,
                        self.install.install_codex,
                        self.install.install_omp,
                        self.install.install_antigravity):
            install(PYTHON, skip_hook=False, out=self.out)

        # Exact values, not substrings: ~/.claude/claude-link is a prefix of
        # the other homes on purpose, and what matters is which home each
        # host resolves to, not whether the string appears.
        def env_home(path: str) -> str:
            return self.read_json(path)["mcpServers"]["agent-link"]["env"]

        claude = env_home(self.install.CLAUDE_JSON)["CLAUDE_LINK_HOME"]
        omp = env_home(self.install.OMP_MCP_CONFIG)["CLAUDE_LINK_HOME"]
        antigravity = env_home(self.install.AG_MCP_CONFIG)["CLAUDE_LINK_HOME"]
        codex_text = self.read(self.install.CODEX_CONFIG)
        omp_text = self.read(os.path.join(self.install.OMP_EXTENSIONS,
                                          "agent-link", "index.ts"))
        ag_text = self.read(self.install.AG_HOOKS)

        homes = {"claude": claude, "omp": omp, "antigravity": antigravity}
        homes["codex"] = self.install.CODEX_LINK_HOME
        self.assertEqual(len(set(homes.values())), 4,
                         "every host must resolve to its own home")
        # The hooks: the home each host's hook passes is the same home its
        # MCP server declares, or the two halves drain different inboxes.
        # OMP's extension carries its home as the LINK_HOME constant; the
        # others carry it as a literal --home argument, compared as a whole
        # word because ~/.claude/claude-link is a prefix of the others.
        self.assertIn(f"const LINK_HOME = {json.dumps(omp)};", omp_text)
        self.assertIn(self.install.CODEX_LINK_HOME, codex_text)

        def home_argument(command: str) -> str:
            parts = command.split()
            return parts[parts.index("--home") + 1]

        named = self.read_json(self.install.AG_HOOKS)["agent-link"]
        for event in ("PostInvocation", "Stop"):
            for handler in named[event]:
                self.assertEqual(home_argument(handler["command"]), antigravity,
                                 f"{event} hook wired to the wrong home")

    def test_omp_never_shares_claude_codes_identity(self) -> None:
        self.install.install_claude(PYTHON, skip_hook=False, out=self.out)
        self.install.install_omp(PYTHON, skip_hook=False, out=self.out)
        self.install.install_antigravity(PYTHON, skip_hook=False, out=self.out)

        claude_env = self.read_json(
            self.install.CLAUDE_JSON)["mcpServers"]["agent-link"]["env"]
        omp_env = self.read_json(
            self.install.OMP_MCP_CONFIG)["mcpServers"]["agent-link"]["env"]
        ag_env = self.read_json(
            self.install.AG_MCP_CONFIG)["mcpServers"]["agent-link"]["env"]

        self.assertNotEqual(omp_env["CLAUDE_LINK_HOME"],
                            claude_env["CLAUDE_LINK_HOME"])
        self.assertNotEqual(ag_env["CLAUDE_LINK_HOME"],
                            claude_env["CLAUDE_LINK_HOME"])
        self.assertNotEqual(omp_env["CLAUDE_LINK_CTRL_PORT"],
                            claude_env["CLAUDE_LINK_CTRL_PORT"])
        self.assertNotEqual(ag_env["CLAUDE_LINK_CTRL_PORT"],
                            claude_env["CLAUDE_LINK_CTRL_PORT"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
