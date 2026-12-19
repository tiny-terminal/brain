import sys, unittest
from pathlib import Path
REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "bin" / "lib"))
sys.path.insert(0, str(REPO / "hands" / "lib"))
import tempfile
from unittest import mock
from teeny_hands import hand  # noqa: E402
from teeny_hands.upstream import cli  # noqa: E402

class _Answer:
    def __enter__(self):
        return self
    def __exit__(self, *args):
        return None
    def read(self, limit):
        return b'{"version": "2026.11.10", "version": "2026.11.12"}'

class UpstreamDuplicateKeyTest(unittest.TestCase):
    def test_a_registry_answer_that_names_version_twice_is_unreadable(self):
        # A plain json load keeps the last duplicate: the first version
        # vanished and only the second would be proposed.
        with mock.patch.object(cli.urllib.request, "urlopen", return_value=_Answer()):
            with self.assertRaises(hand.HandError):
                cli.registry_latest()

    def test_a_pin_that_names_openclaw_twice_is_unreadable(self):
        with tempfile.TemporaryDirectory() as tmp:
            core = Path(tmp, "core")
            core.mkdir()
            (core / "package.json").write_text(
                '{"dependencies": {"openclaw": "2026.11.10", "openclaw": "2026.11.12"}}')
            (core / "package-lock.json").write_text(
                '{"packages": {"node_modules/openclaw": {"version": "2026.11.12"}}}')
            with mock.patch.object(cli.hand, "root", lambda: Path(tmp)):
                with self.assertRaises(hand.HandError):
                    cli.pin()

    def test_a_lockfile_that_names_version_twice_is_unreadable(self):
        lock = ('{"packages": {"": {"dependencies": {"openclaw": "2026.11.12"}},'
                ' "node_modules/openclaw": {"version": "2026.11.10", "version": "2026.11.12",'
                ' "resolved": "https://registry.npmjs.org/openclaw/-/openclaw-2026.11.12.tgz"}}}')
        with self.assertRaises(hand.HandError):
            cli._check_lock(lock, "2026.11.12")


if __name__ == "__main__":
    unittest.main()
