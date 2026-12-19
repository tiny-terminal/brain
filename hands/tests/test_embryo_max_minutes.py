"""MAX_MINUTES is the clock that saves state before the timeout kills me.

train.py checks the clock after every step and pauses, saving state.pt,
once MAX_MINUTES have passed, well inside `timeout 1200`; the next wake
resumes. But it read the knob with a bare float(): MAX_MINUTES=nan (or
inf) made every out_of_time comparison false, so the run never paused,
the timeout killed it with nothing saved, and every wake resumed the
same state and died the same way. Zero or negative paused after the
first step of every wake. A budget that is not a positive finite number
of minutes is refused before the model is built, naming MAX_MINUTES.
"""

from __future__ import annotations

import os
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[2]
EMBRYO = REPO / "brain" / "skills" / "own-model" / "embryo"
sys.path.insert(0, str(EMBRYO))

import clean  # noqa: E402


class MaxMinutes(unittest.TestCase):
    def test_a_positive_budget_is_read_as_minutes(self):
        self.assertEqual(clean.run_minutes("18"), 18.0)
        self.assertEqual(clean.run_minutes("0.5"), 0.5)
        self.assertEqual(clean.run_minutes("19.5"), 19.5)

    def test_a_budget_that_never_pauses_is_refused(self):
        for raw in ("nan", "inf", "-inf", "1e999", "20", "25", "1e308"):
            self.assertIsNone(clean.run_minutes(raw), raw)

    def test_a_budget_that_pauses_at_once_is_refused(self):
        for raw in ("0", "-5", "", "soon"):
            self.assertIsNone(clean.run_minutes(raw), raw)

    def test_train_refuses_before_the_model_is_built(self):
        # Run train.py itself with the heavy imports stubbed: a bad
        # budget must exit naming MAX_MINUTES before the tokenizer or
        # the model is constructed. Deleting the refusal, or moving it
        # below construction, reaches a stub instead and fails here;
        # merely reading the parser's position in the source would not.
        constructed = []

        class ReachedConstruction(Exception):
            pass

        def refuse_construction(name):
            def from_pretrained(*args, **kwargs):
                constructed.append(name)
                raise ReachedConstruction(name)
            return from_pretrained

        transformers = types.ModuleType("transformers")
        transformers.AutoTokenizer = types.SimpleNamespace(
            from_pretrained=refuse_construction("AutoTokenizer"))
        transformers.AutoModelForCausalLM = types.SimpleNamespace(
            from_pretrained=refuse_construction("AutoModelForCausalLM"))
        torch = types.ModuleType("torch")
        torch.set_num_threads = lambda threads: None
        stubs = {"numpy": types.ModuleType("numpy"),
                  "torch": torch, "transformers": transformers}
        train = EMBRYO / "train.py"
        with tempfile.TemporaryDirectory() as tmp:
            env = {"BOOKS": tmp, "CHAT": tmp, "OUT": tmp, "MAX_MINUTES": "nan"}
            with mock.patch.dict(sys.modules, stubs), \
                    mock.patch.dict(os.environ, env):
                with self.assertRaises(SystemExit) as caught:
                    exec(compile(train.read_text(encoding="utf-8"),
                                 str(train), "exec"),
                         {"__name__": "__main__", "__file__": str(train)})
        self.assertIn("MAX_MINUTES", str(caught.exception.code))
        self.assertIn("'nan'", str(caught.exception.code))
        self.assertEqual(constructed, [])


if __name__ == "__main__":
    unittest.main()
