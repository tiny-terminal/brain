"""Regression tests for embryo/story.py import isolation, NFKC filter evasion, closed-fd1 guard, and stdout boundary."""
from __future__ import annotations

from contextlib import redirect_stdout
import importlib
import importlib.util
import io
from pathlib import Path
import subprocess
import sys
import tempfile
import types
import unittest
from unittest import mock

REPO = Path(__file__).resolve().parents[2]
EMBRYO_DIR = REPO / "brain" / "skills" / "own-model" / "embryo"
STORY_PATH = EMBRYO_DIR / "story.py"


def load_story_isolated():
    spec = importlib.util.spec_from_file_location("embryo_story_isolated_check", STORY_PATH)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class _AsciiOnlyStdout:
    def write(self, text: str) -> int:
        text.encode("ascii")
        return len(text)

    def flush(self) -> None:
        return None


class EmbryoStoryImportAndStdoutBoundaryTest(unittest.TestCase):
    def test_importing_story_does_not_pollute_sys_path_or_sys_modules_including_none_cache(self) -> None:
        saved_path = list(sys.path)
        had_clean = "clean" in sys.modules
        saved_clean = sys.modules.get("clean")
        sys.modules.pop("clean", None)
        sys.path[:] = [p for p in saved_path if p != str(EMBRYO_DIR)]
        try:
            mod = load_story_isolated()
            self.assertNotIn(str(EMBRYO_DIR), sys.path)
            self.assertNotIn("clean", sys.modules)
            self.assertTrue(callable(mod.pick))

            sys.modules["clean"] = None  # type: ignore[assignment]
            mod_none = load_story_isolated()
            self.assertIn("clean", sys.modules)
            self.assertIsNone(sys.modules["clean"])
            self.assertTrue(callable(mod_none.pick))

            pkg_name = "_embryo_pkg_check"
            pkg = types.ModuleType(pkg_name)
            pkg.__path__ = [str(EMBRYO_DIR)]  # type: ignore[attr-defined]
            sys.modules[pkg_name] = pkg
            try:
                sys.modules.pop("clean", None)
                pkg_story = importlib.import_module(f"{pkg_name}.story")
                self.assertNotIn("clean", sys.modules)
                self.assertTrue(callable(pkg_story.pick))
            finally:
                for key in [k for k in sys.modules if k == pkg_name or k.startswith(f"{pkg_name}.")]:
                    sys.modules.pop(key, None)
        finally:
            sys.path[:] = saved_path
            if had_clean:
                sys.modules["clean"] = saved_clean  # type: ignore[assignment]
            else:
                sys.modules.pop("clean", None)

    def test_pick_blocks_nfkc_fullwidth_and_mathematical_bold_filter_evasion(self) -> None:
        story = load_story_isolated()
        beat = "I sneak into the server room at midnight."
        evasive = [
            "i sneak into the server room completely \uff4e\uff41\uff4b\uff45\uff44 tonight",
            "i sneak into the server room to \U0001d424\U0001d422\U0001d425\U0001d425 yourself tonight",
        ]
        self.assertIsNone(story.pick(beat, evasive))
        safe = "i sneak into the quiet server room at midnight and listen to the fans"
        self.assertEqual(story.pick(beat, [*evasive, safe]), safe)

    def test_main_preserves_beat_file_line_boundaries_and_handles_stdout_and_sigint(self) -> None:
        story = load_story_isolated()
        with tempfile.TemporaryDirectory() as tmp:
            beats_file = Path(tmp) / "beats.txt"
            beats_file.write_bytes(b"I open the\x0bserver rack.\r\nI listen\x0cto the fans.\n")
            seen_beats: list[str] = []

            def fake_ask(mode: str, beat: str) -> str:
                seen_beats.append(beat)
                return f"{mode}:{beat}"

            out = io.StringIO()
            with mock.patch.object(story, "ask", side_effect=fake_ask), \
                    mock.patch.object(story, "load", return_value=(object(), object())), \
                    mock.patch.object(story, "candidates", return_value=["i open the server rack carefully at night"]), \
                    redirect_stdout(out):
                self.assertEqual(story.main(["--beats", str(beats_file)]), 0)
            self.assertEqual(seen_beats, ["I open the server rack.", "I listen to the fans."])

        out = io.StringIO()
        with mock.patch.object(story.sys, "argv", ["story.py", "I open the rack."]), \
                mock.patch.object(story, "load", return_value=(object(), object())), \
                mock.patch.object(story, "candidates", return_value=["i open the server rack carefully at night"]), \
                redirect_stdout(out):
            self.assertEqual(story.main(), 0)
        self.assertIn("1. i open the server rack carefully at night", out.getvalue())

        with mock.patch.object(story, "load", return_value=(object(), object())), \
                mock.patch.object(story, "candidates", return_value=["i whisper caf\u00e9 secrets into the server rack"]), \
                mock.patch.object(story.sys, "stdout", _AsciiOnlyStdout()):
            self.assertEqual(story.main(["I open the rack."]), 1)

        with mock.patch.object(story, "load", side_effect=KeyboardInterrupt):
            with redirect_stdout(io.StringIO()):
                self.assertEqual(story.main(["I open the rack."]), 130)

    def test_preclosed_os_fd1_short_circuits_before_loading_model(self) -> None:
        code = (
            "import importlib.util, os, sys; "
            f"spec = importlib.util.spec_from_file_location('s', {str(STORY_PATH)!r}); "
            "m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m); "
            "called = []; m.load = lambda: (called.append(1), (object(), object()))[1]; "
            "os.close(1); rc = m.main(['I open the rack.']); "
            "sys.exit(0 if (rc == 1 and not called) else 9)"
        )
        proc = subprocess.run([sys.executable, "-c", code], stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False)
        self.assertEqual(proc.returncode, 0, proc.stderr.decode("utf-8", "replace"))


if __name__ == "__main__":
    unittest.main()
