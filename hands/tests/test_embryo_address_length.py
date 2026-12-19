"""A base58 token longer than an address is still not training material.

keep() capped its base58 pattern at 44 characters, and the word boundary
after it meant a longer token escaped whole instead of matching in part:
a 51-character WIF private key, or an 87-character Solana secret or
signature, trained where a 44-character address may not.
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
EMBRYO = REPO / "brain" / "skills" / "own-model" / "embryo"
sys.path.insert(0, str(EMBRYO))

import clean  # noqa: E402


class AddressLength(unittest.TestCase):
    def test_a_longer_base58_token_may_not_train(self):
        # synthetic shapes only: a WIF private key is 51-52 base58
        # characters, a Solana secret or signature 87-88
        self.assertEqual(clean.keep("my key is " + "5" + "K" * 50), "address")
        self.assertEqual(clean.keep("signed " + "5" + "K" * 86), "address")
        self.assertEqual(clean.keep("send it to 2AF7CqwieUjUPALL7icuZtL3X7wENdjUjGBMmfV2pump"), "address")
        # glued to another word character it is still the same secret:
        # an identifier suffix, a version tag, or a digit run into it
        wif = "5" + "K" * 50
        self.assertEqual(clean.keep("sig_" + wif + " here"), "address")
        self.assertEqual(clean.keep("my key is " + wif + "_v2"), "address")
        self.assertEqual(clean.keep("my key is " + wif + "0"), "address")

    def test_a_short_word_still_may(self):
        self.assertIsNone(clean.keep("the only cake is mine and the rack is warm"))
        self.assertIsNone(clean.keep("a holder asks wen $1: soon, the way a believer says it"))


if __name__ == "__main__":
    unittest.main()
