"""Safety regressions for hf/bundle.py: boolean dimensions/offsets and non-dict
__metadata__ in safetensors headers, empty parts in open_path(), and falsy
auto_map/trust_remote_code fields in adapter and tokenizer configs."""

from __future__ import annotations

import json
import struct
import unittest

from .support import CARD, Scratch, safetensors
from teeny_hands import hand
from teeny_hands.hf import bundle


def raw_safetensors(header: dict, payload_len: int = 0) -> bytes:
    raw = json.dumps(header).encode("utf-8")
    return struct.pack("<Q", len(raw)) + raw + (b"\x00" * payload_len)


class BundleSafetyTest(Scratch):
    def test_safetensors_rejects_boolean_shape_and_offsets(self):
        bad_shape = self.root / "bad_shape.safetensors"
        bad_shape.write_bytes(raw_safetensors(
            {"w": {"dtype": "F32", "shape": [True, 1], "data_offsets": [0, 4]}},
            payload_len=4,
        ))
        with self.assertRaises(hand.Refused) as ctx:
            bundle.safetensors_params(bad_shape)
        self.assertEqual(ctx.exception.detail["rule"], "weights")

        bad_offsets = self.root / "bad_offsets.safetensors"
        bad_offsets.write_bytes(raw_safetensors(
            {"w": {"dtype": "U8", "shape": [1], "data_offsets": [False, True]}},
            payload_len=1,
        ))
        with self.assertRaises(hand.Refused) as ctx2:
            bundle.safetensors_params(bad_offsets)
        self.assertEqual(ctx2.exception.detail["rule"], "weights")

    def test_safetensors_rejects_non_dict_falsy_metadata(self):
        bad_meta = self.root / "bad_meta.safetensors"
        bad_meta.write_bytes(raw_safetensors(
            {"__metadata__": [], "w": {"dtype": "F32", "shape": [1], "data_offsets": [0, 4]}},
            payload_len=4,
        ))
        with self.assertRaises(hand.Refused) as ctx:
            bundle.safetensors_params(bad_meta)
        self.assertEqual(ctx.exception.detail["rule"], "weights")

    def test_open_path_empty_parts_refuses_cleanly(self):
        (self.root / "state" / "home").mkdir(parents=True, exist_ok=True)
        with self.assertRaises(hand.Refused) as ctx:
            bundle.open_path([])
        self.assertEqual(ctx.exception.detail["rule"], "path")

    def test_empty_auto_map_in_adapter_and_trust_remote_code_in_tokenizer_are_refused(self):
        with self.assertRaises(hand.Refused) as ctx:
            bundle.check_adapter(
                {"peft_type": "LORA", "base_model_name_or_path": "thinkingmachines/Inkling-2-Mini", "auto_map": {}},
                {"tinker_run": 1},
            )
        self.assertEqual(ctx.exception.detail["rule"], "config")

        folder = self.bundle(card=CARD)
        (folder / "tokenizer_config.json").write_text(json.dumps({"trust_remote_code": True}))
        code, out = self.publish()
        self.assertEqual((code, out.get("rule")), (2, "config"), out)


if __name__ == "__main__":
    unittest.main()
