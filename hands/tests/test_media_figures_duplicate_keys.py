import sys, unittest
from pathlib import Path
REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "bin" / "lib"))
sys.path.insert(0, str(REPO / "hands" / "lib"))
from unittest import mock
from teeny_hands.media import figures  # noqa: E402

class FiguresDuplicateKeyTest(unittest.TestCase):
    def test_a_summary_that_names_type_twice_is_a_failed_lookup(self):
        # A plain json load keeps the last duplicate: disambiguation,
        # then standard read as one person's article.
        answer = b'{"type": "disambiguation", "type": "standard", "wikibase_item": "Q1"}'
        with mock.patch.object(figures, "_get", lambda *a, **k: answer):
            got = figures._look_up("Someone")
        self.assertIn("lookup failed", got["why"])

    def test_an_entity_that_names_a_key_twice_is_a_failed_lookup(self):
        # The Wikidata answer is read inside the same ValueError handling
        # as the summary: a duplicated key there is a failed lookup to
        # retry, not the last entity trusted and not a crash.
        summary = b'{"type": "standard", "wikibase_item": "Q1"}'
        entity = (b'{"entities": {}, "entities": {"Q1": {"claims": '
                  b'{"P31": [{"mainsnak": {"datavalue": {"value": {"id": "Q5"}}}}]}}}}')
        def get(url, *a, **k):
            return entity if "Special:EntityData" in url else summary
        with mock.patch.object(figures, "_get", get):
            got = figures._look_up("Someone")
        self.assertIn("lookup failed", got["why"])
        self.assertTrue(got["retry"])


if __name__ == "__main__":
    unittest.main()
