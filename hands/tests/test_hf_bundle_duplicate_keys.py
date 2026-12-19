import sys, unittest
from pathlib import Path
REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "bin" / "lib"))
sys.path.insert(0, str(REPO / "hands" / "lib"))
import struct, tempfile
from teeny_hands import hand  # noqa: E402
from teeny_hands.hf import bundle  # noqa: E402

class BundleDuplicateKeyTest(unittest.TestCase):
    def test_a_header_that_names_a_tensor_twice_is_refused(self):
        # A plain json load keeps the last duplicate: the first tensor
        # vanished and its bytes were never accounted for.
        header = b'{"w": {"dtype": "F32", "shape": [1], "data_offsets": [0, 4]}, "w": {"dtype": "F32", "shape": [1], "data_offsets": [0, 4]}}'
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp, "model.safetensors")
            path.write_bytes(struct.pack("<Q", len(header)) + header + b"\0" * 4)
            with self.assertRaises(hand.Refused):
                bundle.safetensors_params(path)


if __name__ == "__main__":
    unittest.main()
