"""bin/lib/gateway_check.py: a config or audit naming a key twice."""
import sys, tempfile, unittest
from pathlib import Path
REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "bin" / "lib"))
import gateway_check  # noqa: E402

class DuplicateKeyTest(unittest.TestCase):
    def test_a_config_that_names_a_flag_twice_is_unreadable_not_locked_down(self):
        # A plain json load keeps the last duplicate: hooks naming
        # enabled twice (true, then false) passed as locked down.
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "openclaw.json"
            path.write_text('{"hooks": {"enabled": true, "enabled": false}}')
            self.assertEqual(gateway_check.main(["gateway_check.py", "lockdown", str(path)]), 1)

    def test_an_audit_that_names_findings_twice_fails_not_ok(self):
        audit = '{"findings": [{"severity": "critical", "checkId": "x"}], "findings": []}'
        status, _ = gateway_check.audit(audit)
        self.assertEqual(status, "fail")

if __name__ == "__main__":
    unittest.main()
