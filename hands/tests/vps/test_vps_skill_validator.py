"""Tests for teeny_hands.vps.skillcheck validator."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

LIB = Path(__file__).resolve().parents[2] / "lib"
if str(LIB) not in sys.path:
    sys.path.insert(0, str(LIB))

from teeny_hands.vps.skillcheck import (  # noqa: E402
    VPS_CHAINS,
    VPS_PROVIDERS,
    classify_vps_verb,
    interpret_vps_exit,
    validate_vps_command,
    validate_vps_invoice_record,
)


class VpsSkillValidatorTests(unittest.TestCase):
    def test_verb_classification_and_providers(self) -> None:
        self.assertEqual(VPS_PROVIDERS, frozenset({"vultr", "eqvps"}))
        for r_verb in ("plans", "account", "servers", "server", "invoices"):
            self.assertEqual(classify_vps_verb(r_verb), "R")
        for a_verb in ("order", "topup"):
            self.assertEqual(classify_vps_verb(a_verb), "A")
        self.assertEqual(classify_vps_verb("pay-due"), "J")
        for o_verb in ("destroy", "release", "register", "invoice"):
            self.assertEqual(classify_vps_verb(o_verb), "O")
        with self.assertRaises(ValueError):
            classify_vps_verb("reboot")

    def test_validate_vps_command_enforces_mind_exec_fence_and_role_guards(self) -> None:
        self.assertEqual(validate_vps_command("hands/vps plans")["reason"], "exec_denied_hand")
        self.assertEqual(
            validate_vps_command("hands/vps destroy srv-1 --note gone", caller="job")["reason"],
            "operator_only_verb",
        )
        self.assertTrue(
            validate_vps_command("hands/vps plans --provider vultr --max-usd 24 --region ewr", caller="job")["ok"]
        )
        self.assertTrue(validate_vps_command("hands/vps pay-due", caller="job")["ok"])
        self.assertTrue(validate_vps_command("hands/vps topup --usd 25 --reason runway", caller="operator")["ok"])
        self.assertTrue(validate_vps_command("hands/vps topup --usd 025 --reason runway", caller="operator")["ok"])
        self.assertTrue(validate_vps_command("hands/vps topup --usd +25 --reason runway", caller="operator")["ok"])
        self.assertTrue(validate_vps_command("hands/vps server --provider vultr srv-42", caller="job")["ok"])
        self.assertTrue(
            validate_vps_command("hands/vps order --plan vc2-1c-1gb --reason worker", caller="operator")["ok"]
        )
        self.assertTrue(validate_vps_command("hands/vps destroy srv-42 --note retired", caller="operator")["ok"])
        self.assertTrue(validate_vps_command("hands/vps release 12 --note done", caller="operator")["ok"])
        self.assertTrue(validate_vps_command("hands/vps release +012 --note=done", caller="operator")["ok"])
        self.assertTrue(
            validate_vps_command(
                "hands/vps register --first Teeny --last Bot --email teeny@example.com", caller="operator"
            )["ok"]
        )
        self.assertTrue(
            validate_vps_command(
                "hands/vps invoice add --provider eqvps --invoice INV_12 --usd 1e1 --chain base --pay-to 0xabc --due 2026-12-31 --note=monthly",
                caller="operator",
            )["ok"]
        )

        self.assertEqual(validate_vps_command("hands/vps server", caller="job")["reason"], "missing_server_id")
        self.assertEqual(validate_vps_command("hands/vps order --plan p1", caller="operator")["reason"], "missing_reason")
        self.assertEqual(
            validate_vps_command("hands/vps plans --region --bogus", caller="job")["reason"],
            "invalid_region",
        )
        self.assertEqual(
            validate_vps_command("hands/vps topup --usd 25 --reason --bogus", caller="operator")["reason"],
            "missing_reason",
        )
        self.assertEqual(
            validate_vps_command(
                "hands/vps invoice add --provider eqvps --invoice INV_12 --usd 24.00 --pay-to 0xabc --due 2026-12-31 --note",
                caller="operator",
            )["reason"],
            "invalid_option_value",
        )
        self.assertEqual(
            validate_vps_command("hands/vps release not-int --note done", caller="operator")["reason"],
            "invalid_release_id",
        )
        self.assertEqual(
            validate_vps_command("hands/vps register --first A --last B", caller="operator")["reason"],
            "missing_email",
        )
        self.assertEqual(
            validate_vps_command("hands/vps invoice", caller="operator")["reason"],
            "missing_invoice_subcommand",
        )

        self.assertEqual(
            validate_vps_command("hands/vps plans --provider aws", caller="job")["reason"],
            "invalid_provider",
        )
        self.assertEqual(
            validate_vps_command("hands/vps plans --max-usd nan", caller="job")["reason"],
            "invalid_max_usd",
        )
        self.assertEqual(
            validate_vps_command("hands/vps topup --usd 12.5 --reason fractional", caller="operator")["reason"],
            "invalid_topup_usd",
        )
        self.assertEqual(
            validate_vps_command("DRY_RUN=0 hands/vps plans", caller="operator")["reason"],
            "env_override_forbidden",
        )

    def test_invoice_validator_and_exit_interpreter(self) -> None:
        valid = validate_vps_invoice_record(
            {
                "provider": "eqvps",
                "invoice": "INV-2026-12",
                "usd": "1e1",
                "pay_to": "VendorSolAddress11111111111111111111111111",
                "due": "2026-12-31",
            }
        )
        self.assertTrue(valid["ok"], valid)

        self.assertEqual(VPS_CHAINS, frozenset({"solana", "base", "arbitrum", "ethereum", "optimism"}))
        bad = validate_vps_invoice_record(
            {
                "provider": [],
                "invoice": "bad/invoice id",
                "usd": "-5",
                "chain": None,
                "pay_to": "",
                "due": "2026-02-30",
            }
        )
        self.assertFalse(bad["ok"])
        self.assertIn("invalid_provider", bad["errors"])
        self.assertIn("invalid_invoice_id", bad["errors"])
        self.assertIn("invalid_chain", bad["errors"])
        self.assertIn("invalid_usd", bad["errors"])
        self.assertIn("invalid_due_date", bad["errors"])

        too_many_decimals = validate_vps_invoice_record(
            {
                "provider": "vultr",
                "invoice": "INV-1",
                "usd": "1e-7",
                "pay_to": "0xabc",
                "due": "2026-12-31",
            }
        )
        self.assertFalse(too_many_decimals["ok"])
        self.assertIn("invalid_usd", too_many_decimals["errors"])

        refused = interpret_vps_exit(2, {"rule": "orders_off", "reason": "VPS_ORDERS is off"})
        self.assertEqual(refused["outcome"], "refused")
        self.assertEqual(refused["rule"], "orders_off")


if __name__ == "__main__":
    unittest.main()
