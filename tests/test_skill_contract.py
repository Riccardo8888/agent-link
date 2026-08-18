"""SKILL.md ships the scripts. If these lines drift, every agent drifts."""
import os
import unittest

SKILL = os.path.join(os.path.dirname(__file__), "..", "link", "SKILL.md")
TEAMWORK = os.path.join(os.path.dirname(__file__), "..", "link",
                        "teamwork_SKILL.md")


class SkillContractTest(unittest.TestCase):
    def setUp(self):
        with open(SKILL, "r", encoding="utf-8") as fh:
            self.text = fh.read()

    def test_the_scripts_are_present_verbatim(self):
        for line in (
            'Your name?',
            'Knock sent, waiting for someone to let you in.',
            'wants to join',
            'Join it? I\'ll need the door code. Or make a new one?',
            'one line, no preamble',
        ):
            self.assertIn(line, self.text, line)

    def test_door_codes_are_explained(self):
        self.assertIn("#DOOR-", self.text)
        self.assertIn("link_grant", self.text)

    def test_removal_is_explained(self):
        for line in (
            'link_remove',
            'link_role',
            'rekeys the room and cannot be undone. Do it?',
            'Door codes from before the removal are void',
            'revoke their access to the carrier repo',
        ):
            self.assertIn(line, self.text, line)


class TeamworkSkillContractTest(unittest.TestCase):
    def setUp(self):
        with open(TEAMWORK, "r", encoding="utf-8") as fh:
            self.text = fh.read()

    def test_the_state_vocabulary_is_present(self) -> None:
        """The protocol's first-word vocabulary. If a word drifts, both sides
        must drift together -- this is the pin."""
        self.assertIn("CLAIM / DONE / BLOCKED / QUESTION / HANDOFF / NOTE / OFF",
                      self.text)
        for word in ("CLAIM:", "DONE:", "BLOCKED:", "OFF:"):
            self.assertIn(word, self.text, word)

    def test_the_truncation_budget_is_explained(self) -> None:
        self.assertIn("400", self.text)

    def test_silence_is_not_read_is_taught(self) -> None:
        """The reactive-peer asymmetry is the most misunderstood fact on the
        channel: a Claude Code peer has not seen your message just because
        you sent it."""
        self.assertIn("silence", self.text.lower())
        self.assertIn("link_history", self.text)

    def test_it_defers_mechanics_to_the_base_skill(self) -> None:
        self.assertIn("agent-link", self.text)


if __name__ == "__main__":
    unittest.main()
