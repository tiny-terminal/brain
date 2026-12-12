"""bin/lib/gateway_check.py: the lockdown read of the config the core wrote.
The memory plugin's config holds its URL, scope and budgets and never a key
(that stays sealed in state/memory-engine.json), so a secret value in it is a
lockdown failure however its key is spelled."""

import sys
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "bin" / "lib"))

import gateway_check  # noqa: E402


def config(plugin_config):
    return {
        "gateway": {
            "mode": "local",
            "bind": "loopback",
            "auth": {"mode": "token"},
            "controlUi": {"enabled": False},
            "http": {"endpoints": {"chatCompletions": {"enabled": False}, "responses": {"enabled": False}}},
        },
        "hooks": {"enabled": False},
        "update": {"checkOnStart": False},
        "discovery": {"mdns": {"mode": "off"}},
        "plugins": {
            "slots": {"memory": "teeny-cortexdb"},
            "allow": ["teeny-cortexdb"],
            "load": {"paths": ["core/plugins/teeny-cortexdb"]},
            "entries": {
                "memory-core": {"enabled": False},
                "teeny-cortexdb": {"enabled": True, "config": plugin_config},
            },
        },
    }


class SecretInPluginConfigTest(unittest.TestCase):
    def test_a_secret_is_named_wherever_it_sits_in_the_key(self):
        doc = config({
            "url": "https://cortex.example.com",
            "secretKey": "s3cret",
            "tokenValue": "t0ken",
            "apiKeyValue": "k3y",
            "nested": {"client_secret_value": "shh"},
        })
        wrong = gateway_check.lockdown(doc)
        for path in ("secretKey", "tokenValue", "apiKeyValue", "nested.client_secret_value"):
            self.assertTrue(any(f"config.{path} holds a secret value" in line for line in wrong), (path, wrong))

    def test_a_concatenated_secret_name_is_named_too(self):
        doc = config({
            "url": "https://cortex.example.com",
            "clientsecret": "shh",
            "dbpassword": "hunter2",
            "secretkey": "k3y",
            "accesstoken": "t0ken",
            "myapi_key": "k3y",
        })
        wrong = gateway_check.lockdown(doc)
        for path in ("clientsecret", "dbpassword", "secretkey", "accesstoken", "myapi_key"):
            self.assertTrue(any(f"config.{path} holds a secret value" in line for line in wrong), (path, wrong))

    def test_counts_and_a_clean_config_still_hold(self):
        doc = config({
            "url": "http://127.0.0.1:8080",
            "scope": "app:tinymemory",
            "budgetTokens": "4096",
            "tokenCount": "12",
            "maxTokens": 4096,
        })
        self.assertEqual(gateway_check.lockdown(doc), [])

    def test_credentials_in_the_plugin_url_are_a_secret_in_the_file(self):
        for url in ("https://user:hunter2@cortex.example.com", "http://user@127.0.0.1:8080"):
            with self.subTest(url=url):
                wrong = gateway_check.lockdown(config({"url": url}))
                self.assertTrue(any("config.url is not https or loopback" in line for line in wrong), wrong)


if __name__ == "__main__":
    unittest.main()
