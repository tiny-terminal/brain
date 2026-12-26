"""Safety regression tests for teeny_hands.wallet.reads (Run #759)."""

from __future__ import annotations

from wallet.support import DAY, T0, USDC_DEVNET, VENDOR, Scratch
from teeny_hands import hand
from teeny_hands.wallet import reads, store


def _iso(at: float) -> str:
    import datetime as dt

    return dt.datetime.fromtimestamp(at, dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class WalletReadsSafety759Test(Scratch):
    def test_receipts_due_handles_null_or_empty_signature_without_keyerror_or_false_match(self):
        conn = store.db()
        conn.execute(
            "CREATE TABLE IF NOT EXISTS x_posts (id TEXT PRIMARY KEY, kind TEXT, text TEXT, created_at REAL)"
        )
        conn.execute("INSERT INTO x_posts (id, kind, text, created_at) VALUES ('1', 'post', 'unrelated post', ?)", (T0,))
        pid1 = store.insert_pending(
            conn, cluster="devnet", asset="USDC", amount_raw=1_000_000, usd_micro=1_000_000,
            to_address=VENDOR, purpose="vendor", ref="null-sig",
        )
        store.update(conn, pid1, status="paid", signature=None)
        pid2 = store.insert_pending(
            conn, cluster="devnet", asset="USDC", amount_raw=2_000_000, usd_micro=2_000_000,
            to_address=VENDOR, purpose="vendor", ref="empty-sig",
        )
        store.update(conn, pid2, status="paid", signature="")
        conn.close()
        due = reads.receipts_due()
        self.assertEqual(due["count"], 2)
        self.assertEqual([d["id"] for d in due["due"]], [pid1, pid2])

    def test_receipt_and_receipt_for_handle_64bit_overflow_bool_and_unicode_bounty_refs(self):
        for ref in (str(1 << 80), f"buy-{1 << 80}"):
            with self.subTest(ref=ref), self.assertRaises(hand.Refused) as ctx:
                reads.receipt_for(ref)
            self.assertEqual(ctx.exception.detail["rule"], "unknown")
        with self.assertRaises(hand.HandError):
            reads.receipt(True)  # type: ignore[arg-type]
        with self.assertRaises(hand.HandError):
            reads.buy_receipt(False)  # type: ignore[arg-type]

        conn = store.db()
        for idx, bad_ref in enumerate(("\u00b2", str(1 << 80)), start=1):
            pid = store.insert_pending(
                conn, cluster="devnet", asset="USDC", amount_raw=1_000_000, usd_micro=1_000_000,
                to_address=VENDOR, purpose="bounty", ref=bad_ref,
            )
            store.update(conn, pid, status="paid", signature=f"sig-{idx}")
            got = reads.receipt(pid)["receipt"]
            self.assertEqual(got["id"], pid)
        conn.close()

    def test_costs_degrade_cleanly_on_malformed_x402_or_non_finite_cost_report(self):
        self.core.answers["openhuman.cost_report"] = {"totals": {"calls": 1, "cost_usd": float("nan")}}
        self.core.answers["openhuman.x402_list_payments"] = {
            "payments": [
                {"id": "p1", "status": "settled", "asset": USDC_DEVNET, "amountAtomic": "not-an-int", "timestamp": _iso(T0 - DAY)}
            ]
        }
        out = reads.costs(30)
        self.assertFalse(out["complete"])
        self.assertIn("error", out["models"])
        self.assertIn("error", out["x402"])

    def test_ledger_and_receipts_due_reject_invalid_limits(self):
        for bad in (True, False, 0, -5):
            with self.subTest(bad=bad):
                with self.assertRaises(hand.HandError):
                    reads.ledger(bad)  # type: ignore[arg-type]
                with self.assertRaises(hand.HandError):
                    reads.receipts_due(bad)  # type: ignore[arg-type]
