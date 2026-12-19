"""bin/lib/inbound_config.py: my inbound tables rewritten at every boot."""

from __future__ import annotations

import sys
import tempfile
import tomllib
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "bin" / "lib"))

import inbound_config  # noqa: E402


class InboundConfigHeaders(unittest.TestCase):
    def brain(self, root: Path) -> Path:
        brain = root / "brain"
        (brain / "playbooks").mkdir(parents=True, exist_ok=True)
        (brain / "playbooks" / "mentions.md").write_text("hello\n")
        return brain

    def rewrite(self, config_text: str) -> dict:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            config = root / "config.toml"
            config.write_text(config_text)
            inbound_config.write(config, self.brain(root))
            # A second boot over my own spelling changes nothing either.
            inbound_config.write(config, self.brain(root))
            return tomllib.loads(config.read_text())

    def test_a_respelled_header_is_replaced_not_duplicated(self):
        got = self.rewrite(
            "[memory]\n"
            "x = 1\n"
            "\n"
            "  [ inbound . sources . 'x:mentions' ] # the old one\n"
            'agent_id = "stale"\n'
            "\n"
            "[dashboard.event_stream] # on\n"
            "enabled = false\n")
        self.assertEqual(got["memory"], {"x": 1})
        self.assertEqual(got["inbound"]["sources"]["x:mentions"]["agent_id"], "teeny-mentions")
        self.assertEqual(got["dashboard"]["event_stream"], {"enabled": True})

    def test_a_header_at_the_end_of_the_file_is_replaced(self):
        got = self.rewrite("[dashboard.event_stream]")
        self.assertEqual(got["dashboard"]["event_stream"], {"enabled": True})
        self.assertIn("x:mentions", got["inbound"]["sources"])

    def test_the_next_table_survives_however_it_is_indented(self):
        got = self.rewrite(
            "[dashboard.event_stream]\n"
            "enabled = false\n"
            "  [memory]\n"
            "x = 1\n")
        self.assertEqual(got["dashboard"]["event_stream"], {"enabled": True})
        self.assertEqual(got["memory"], {"x": 1})


if __name__ == "__main__":
    unittest.main()
