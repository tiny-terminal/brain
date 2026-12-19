"""sample.py must not sample a prompt that ends in a space.

clean.setup strips a trailing space because it makes the next token
one that starts without a space, mostly digits: "gm. " came back as
citation numbers. But ask() puts the text after a template that ends
in a space ("rewrite this in your voice: {}"), so empty or blank
text put that trailing space back, and main() defaulted a missing
text to [""] and loaded the model to sample it. story.py already
refuses to run with no beats; sample.py refuses a text mode with no
text the same way, before the model loads.
"""

import importlib.util
import sys
import unittest
from pathlib import Path

EMBRYO = Path(__file__).resolve().parents[2] / "brain" / "skills" / "own-model" / "embryo"
sys.path.insert(0, str(EMBRYO))
spec = importlib.util.spec_from_file_location("embryo_sample_empty_text", EMBRYO / "sample.py")
sample = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sample)


class EmbryoSampleEmptyTextTest(unittest.TestCase):
    def test_a_prompt_never_ends_in_a_space(self):
        for mode in ("rewrite", "summarize", "theory", "ask"):
            for text in ("", "   ", "\n"):
                self.assertEqual(sample.ask(mode, text), sample.ask(mode, text).rstrip(), (mode, text))
        self.assertEqual(sample.ask("rewrite", "the meeting moved. "),
                         "rewrite this in your voice: the meeting moved.")
        self.assertEqual(sample.ask("doom", ""), "post something doomer")

    def test_a_text_mode_with_no_text_is_refused_before_the_model_loads(self):
        for argv in (["rewrite"], ["summarize"], ["theory"], ["ask"], ["rewrite", "  "], ["ask", "gm", ""]):
            with self.assertRaises(SystemExit, msg=argv) as caught:
                sample.main(argv)
            self.assertEqual(caught.exception.code, 2, argv)


if __name__ == "__main__":
    unittest.main()
