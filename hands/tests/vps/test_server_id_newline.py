"""A server or plan id ending in a newline is no id: the `$` anchor let
"abc123\\n" through as a server id, newline and all, to the provider
lookup, the ledger match and the secrets file name."""

from __future__ import annotations

import unittest

from teeny_hands import hand
from teeny_hands.vps import actions


class ServerIdNewlineTest(unittest.TestCase):
    def test_plain_server_id_is_kept(self):
        self.assertEqual(actions._server_id("abc123"), "abc123")

    def test_server_id_ending_in_a_newline_is_refused(self):
        with self.assertRaises(hand.HandError):
            actions._server_id("abc123\n")

    def test_plan_id_ending_in_a_newline_is_refused(self):
        with self.assertRaisesRegex(hand.HandError, "--plan is a plan id"):
            actions.order("vultr", "vc2-2c-4gb\n", "move off the box")


if __name__ == "__main__":
    unittest.main()
