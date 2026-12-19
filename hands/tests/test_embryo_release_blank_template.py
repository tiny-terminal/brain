import importlib.util, json, sys, tempfile, unittest
from pathlib import Path

EMBRYO = Path(__file__).resolve().parents[2] / "brain" / "skills" / "own-model" / "embryo"
sys.path.insert(0, str(EMBRYO))
spec = importlib.util.spec_from_file_location("embryo_make_release_blank", EMBRYO / "make_release.py")
release = importlib.util.module_from_spec(spec)
spec.loader.exec_module(release)

class EmbryoReleaseBlankTemplateTest(unittest.TestCase):
    def test_a_blank_jinja_does_not_wipe_the_chat_template(self):
        with tempfile.TemporaryDirectory() as tmp:
            run, bundle = Path(tmp) / "release", Path(tmp) / "bundle"
            run.mkdir(); bundle.mkdir()
            (run / "chat_template.jinja").write_text("  \n")
            (bundle / "tokenizer_config.json").write_text(
                json.dumps({"chat_template": "{{ 'you are teeny.' }}", "is_local": True}))
            release.embed_template(str(run), str(bundle))
            config = json.loads((bundle / "tokenizer_config.json").read_text())
            self.assertEqual(config["chat_template"], "{{ 'you are teeny.' }}")
            self.assertNotIn("is_local", config)
            (run / "chat_template.jinja").write_text("{{ 'new template' }}")
            release.embed_template(str(run), str(bundle))
            config = json.loads((bundle / "tokenizer_config.json").read_text())
            self.assertEqual(config["chat_template"], "{{ 'new template' }}")

if __name__ == "__main__":
    unittest.main()
