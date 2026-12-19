"""bin/lib/gateway_check.py: the memory plugin's url holds no secret and names a real port."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(REPO / "bin" / "lib"))

import gateway_check  # noqa: E402


class SafeEndpointTest(unittest.TestCase):
    def test_a_url_carrying_credentials_is_not_a_safe_endpoint(self):
        # The key stays sealed in state/memory-engine.json; a password in
        # the config's own url is a secret value in the file, https or not.
        self.assertFalse(gateway_check._safe_endpoint("https://user:pass@cortex.example.com:3141"))
        self.assertFalse(gateway_check._safe_endpoint("https://user@cortex.example.com:3141"))
        self.assertFalse(gateway_check._safe_endpoint("http://user:pass@localhost:3141"))

    def test_a_port_that_is_not_a_port_is_not_a_safe_endpoint(self):
        self.assertFalse(gateway_check._safe_endpoint("https://cortex.example.com:99999"))
        self.assertFalse(gateway_check._safe_endpoint("http://localhost:notaport"))

    def test_the_urls_the_core_writes_still_pass(self):
        self.assertTrue(gateway_check._safe_endpoint("https://cortex.example.com:3141"))
        self.assertTrue(gateway_check._safe_endpoint("http://localhost:3141"))
        self.assertTrue(gateway_check._safe_endpoint("http://127.0.0.2:3141"))
        self.assertTrue(gateway_check._safe_endpoint("http://[::1]:3141"))
        self.assertFalse(gateway_check._safe_endpoint("http://cortex.example.com:3141"))


if __name__ == "__main__":
    unittest.main()
