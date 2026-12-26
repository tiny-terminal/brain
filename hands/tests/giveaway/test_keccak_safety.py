"""Safety and edge-case regression tests for teeny_hands.giveaway.keccak."""

from __future__ import annotations

import array
import unittest

from teeny_hands.giveaway.keccak import _MASK, _permute, _rotl, keccak256


class KeccakSafetyTest(unittest.TestCase):
    def test_keccak256_rejects_int_bool_and_non_buffer_inputs(self) -> None:
        # bytearray(32) and bytearray(True) would otherwise allocate zero-filled buffers.
        for bad in (0, 32, -1, True, False, "abc", [1, 2, 3], (1, 2), {"a": 1}, None):
            with self.subTest(bad=bad):
                with self.assertRaises(TypeError):
                    keccak256(bad)  # type: ignore[arg-type]

    def test_keccak256_accepts_bytes_bytearray_and_strided_or_typed_memoryview(self) -> None:
        expected_abc = bytes.fromhex("4e03657aea45a94fc7d47ba826c8d667c0d1e6e33a64a036ec44f58fa12d6c45")
        self.assertEqual(keccak256(b"abc"), expected_abc)
        self.assertEqual(keccak256(bytearray(b"abc")), expected_abc)
        self.assertEqual(keccak256(memoryview(b"a_b_c")[::2]), expected_abc)

        typed = array.array("H", [0x6261, 0x6463])
        self.assertEqual(keccak256(memoryview(typed)), keccak256(typed.tobytes()))

    def test_rotl_masks_zero_shift_and_normalizes_out_of_range_shifts(self) -> None:
        oversized = (1 << 80) | 0x123456789ABCDEF0
        self.assertEqual(_rotl(oversized, 0), 0x123456789ABCDEF0)
        self.assertEqual(_rotl(oversized, 64), 0x123456789ABCDEF0)
        self.assertEqual(_rotl(1, 65), 2)
        self.assertEqual(_rotl(1, -1), 1 << 63)
        self.assertEqual(_rotl(-1, 0), _MASK)

    def test_permute_validates_lane_count_and_masks_lanes_to_u64(self) -> None:
        for bad_len in (0, 24, 26):
            with self.subTest(bad_len=bad_len):
                with self.assertRaises(ValueError):
                    _permute([0] * bad_len)

        base = [i + 1 for i in range(25)]
        unmasked = [lane | (1 << 70) if idx % 2 == 0 else lane - (1 << 64) for idx, lane in enumerate(base)]
        _permute(base)
        _permute(unmasked)
        self.assertEqual(unmasked, base)
        self.assertTrue(all(0 <= lane <= _MASK for lane in unmasked))


if __name__ == "__main__":
    unittest.main()
