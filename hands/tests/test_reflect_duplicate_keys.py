import sys, unittest
from pathlib import Path
REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "bin" / "lib"))
sys.path.insert(0, str(REPO / "hands" / "lib"))
import reflect  # noqa: E402

class ReflectDuplicateKeyTest(unittest.TestCase):
    def test_an_answer_that_names_ops_twice_is_no_answer(self):
        # A plain json load keeps the last duplicate: the first list of
        # operations vanished and only the second reached the page. It is
        # Unusable, not NoJSON, so the markdown-page fallback in _settle
        # cannot reinterpret the rejected answer as a page.
        for salvage in (False, True):
            with self.assertRaises(reflect.Unusable) as caught:
                reflect._json('{"ops": [], "ops": [{"op": "retire", "id": "m1"}]}', salvage=salvage)
            self.assertNotIsInstance(caught.exception, reflect.NoJSON)

    def test_a_trailing_comma_does_not_hide_a_repeated_ops(self):
        # The trailing comma breaks the object before the decoder's
        # duplicate-key hook runs; salvage must not apply the first list.
        answer = '{"ops":[{"op":"add","section":"people","text":"New"}],"ops":[],}'
        self.assertIsNone(reflect._salvage(answer))
        with self.assertRaises(reflect.Unusable):
            reflect._json(answer, salvage=True)
        # An unambiguous broken answer still salvages.
        got = reflect._salvage('{"ops":[{"op":"add","section":"people","text":"New"}],}')
        self.assertEqual([op["text"] for op in got["ops"]], ["New"])


if __name__ == "__main__":
    unittest.main()
