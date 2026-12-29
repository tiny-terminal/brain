"""Regression tests for make_release.py bad_words_ids normalization without tokenizer.json, null/invalid generation_defaults recovery, template hygiene, and cli argv guards."""
from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
MOD_PATH = REPO / "brain" / "skills" / "own-model" / "embryo" / "make_release.py"


def load_mod():
    spec = importlib.util.spec_from_file_location("embryo_make_release_814", MOD_PATH)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def write_minimal_run(run_dir: Path) -> None:
    rel = run_dir / "release"
    rel.mkdir(parents=True, exist_ok=True)
    (run_dir / "run.json").write_text(json.dumps({"fingerprint": "fp-814"}), encoding="utf-8")
    (run_dir / "loss.csv").write_text("stage,step,train_loss,eval_loss\nbooks,50,2.2,2.0\n", encoding="utf-8")
    (run_dir / "evals.json").write_text(
        json.dumps({
            "base_books": 3.0,
            "final_books": 2.0,
            "base_chat": {"voice": 4.0},
            "final_chat": {"voice": 3.0},
        }),
        encoding="utf-8",
    )
    (run_dir / "gen.json").write_text(
        json.dumps({"gm": {"embryo": ["gm"], "base": ["hello"]}}),
        encoding="utf-8",
    )
    (rel / "model.safetensors").write_bytes(b"weights-814")


class MakeReleaseBadWordsAndTemplateTest(unittest.TestCase):
    def setUp(self) -> None:
        self.mr = load_mod()

    def test_block_at_normalizes_or_drops_malformed_bad_words_even_without_tokenizer_json(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            missing_tok = str(Path(tmp) / "missing_tokenizer.json")
            sanitized = self.mr.block_at(
                {"temperature": 0.8, "bad_words_ids": [True, -3, [], [7], [7], 11, ["bad"]]},
                missing_tok,
            )
            self.assertEqual(sanitized["bad_words_ids"], [[7], [11]])

            dropped = self.mr.block_at(
                {"temperature": 0.8, "bad_words_ids": [False, -1, [], ["x"]]},
                missing_tok,
            )
            self.assertNotIn("bad_words_ids", dropped)

    def test_generation_defaults_replaces_null_nonfinite_overflow_or_nonpositive_fields(self) -> None:
        fixed = self.mr.generation_defaults({
            "do_sample": None,
            "temperature": -(10**309),
            "top_p": 10**309,
            "repetition_penalty": float("nan"),
            "no_repeat_ngram_size": 0,
            "max_new_tokens": True,
            "eos_token_id": 2,
        })
        self.assertIs(fixed["do_sample"], True)
        self.assertEqual(fixed["temperature"], 0.8)
        self.assertEqual(fixed["top_p"], 0.9)
        self.assertEqual(fixed["repetition_penalty"], 1.1)
        self.assertEqual(fixed["no_repeat_ngram_size"], 4)
        self.assertEqual(fixed["max_new_tokens"], 90)
        self.assertEqual(fixed["eos_token_id"], 2)

    def test_blank_or_nul_chat_template_and_stale_bundle_jinja_are_guarded_and_cli_rejects_string_argv(self) -> None:
        with self.assertRaises(SystemExit):
            self.mr.cli("ab")  # type: ignore[arg-type]

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            run_dir = root / "run"
            write_minimal_run(run_dir)
            rel = run_dir / "release"
            (rel / "generation_config.json").write_text(
                json.dumps({"temperature": -(10**309), "top_p": -0.5, "repetition_penalty": None}),
                encoding="utf-8",
            )
            (rel / "tokenizer_config.json").write_text(
                json.dumps({"chat_template": "{{ existing }}", "is_local": True}),
                encoding="utf-8",
            )
            (rel / "chat_template.jinja").write_text("   \n", encoding="utf-8")

            bundle = root / "bundle"
            bundle.mkdir()
            stale_jinja = bundle / "chat_template.jinja"
            stale_jinja.write_text("stale-jinja", encoding="utf-8")

            with contextlib.redirect_stdout(io.StringIO()):
                self.mr.main(str(run_dir), str(bundle))

            self.assertFalse(stale_jinja.exists())
            tok_cfg = json.loads((bundle / "tokenizer_config.json").read_text(encoding="utf-8"))
            self.assertEqual(tok_cfg["chat_template"], "{{ existing }}")
            self.assertNotIn("is_local", tok_cfg)
            gen_cfg = json.loads((bundle / "generation_config.json").read_text(encoding="utf-8"))
            self.assertEqual(gen_cfg["temperature"], 0.8)
            self.assertEqual(gen_cfg["top_p"], 0.9)
            self.assertEqual(gen_cfg["repetition_penalty"], 1.1)

            snapshot_before = {p.name: p.read_bytes() for p in sorted(bundle.iterdir()) if p.is_file()}
            self.assertIn("loss.png", snapshot_before)
            self.assertIn("samples.txt", snapshot_before)
            self.assertTrue(snapshot_before["loss.png"].startswith(b"\x89PNG\r\n\x1a\n"))
            self.assertGreater(len(snapshot_before["samples.txt"]), 0)

            (rel / "chat_template.jinja").write_text("bad\x00template", encoding="utf-8")
            with self.assertRaises(SystemExit):
                self.mr.main(str(run_dir), str(bundle))
            snapshot_after = {p.name: p.read_bytes() for p in sorted(bundle.iterdir()) if p.is_file()}
            self.assertEqual(snapshot_after, snapshot_before)


if __name__ == "__main__":
    unittest.main()
