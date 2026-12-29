"""Safety tests for teeny_hands.moltbook.material: days bounds, malformed health.json fields, and corrupt SQLite degradation."""

from __future__ import annotations

import json

from .support import HOUR, T0, Scratch
from teeny_hands import hand
from teeny_hands.moltbook import material


class MaterialSafety759Test(Scratch):
    def setUp(self) -> None:
        super().setUp()
        self.configure(GITHUB_TOKEN=None)

    def test_material_rejects_boolean_nonpositive_or_overflowing_days(self) -> None:
        for bad in (True, False, 0, -3, 10**12, "7"):
            with self.assertRaises(hand.HandError, msg=repr(bad)):
                material.material(bad)  # type: ignore[arg-type]

    def test_health_ignores_boolean_nonfinite_timestamps_and_malformed_failure_counts(self) -> None:
        health_path = self.root / "state" / "health.json"
        health_path.parent.mkdir(parents=True, exist_ok=True)
        health_path.write_text(
            '{"alarm": {"opened_at": true}, "cron_alarm": {"opened_at": 1e300}, "last_failed_at": '
            + str(T0 - HOUR)
            + ', "failures": "not-a-number"}'
        )
        self.assertEqual(material.material()["health"], [])

        health_path.write_text(
            json.dumps({"alarm": {"opened_at": T0 - HOUR}, "last_failed_at": T0 - HOUR, "failures": True})
        )
        lines = material.material()["health"]
        self.assertEqual(len(lines), 1)
        self.assertIn("model alarm open", lines[0])

        # 401-digit unquoted integer timestamps and 5000-digit quoted failure strings must degrade cleanly
        huge_int = "9" * 401
        huge_str = "9" * 5000
        health_path.write_text(
            '{"alarm": {"opened_at": ' + huge_int + '}, "last_failed_at": ' + huge_int + ', "failures": "' + huge_str + '"}'
        )
        self.assertEqual(material.material()["health"], [])

        health_path.write_text(
            '{"last_failed_at": ' + str(T0 - HOUR) + ', "failures": "' + huge_str + '"}'
        )
        self.assertEqual(material.material()["health"], [])

    def test_corrupt_hands_db_degrades_to_empty_sections_without_raising(self) -> None:
        db_path = self.root / "state" / "hands.db"
        db_path.parent.mkdir(parents=True, exist_ok=True)
        db_path.write_bytes(b"corrupt sqlite header" * 20)
        out = material.material()
        self.assertEqual(out["guard_holds"]["count"], 0)
        self.assertEqual(out["moltbook"], [])
        self.assertEqual(out["exchanges"], [])
