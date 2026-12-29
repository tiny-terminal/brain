"""Regression tests for bin/lib/act_fit.py unshrunk cut accounting and multibyte/escaped UTF-8 string shrinking."""

from bin.lib import act_fit


def test_fit_does_not_report_unshrinkable_input_as_cut():
    inputs = {
        "fixed": {"ok": True, "count": 42, "items": []},
        "big": ["item-" + str(i) for i in range(40)],
    }
    original_fixed = {"ok": True, "count": 42, "items": []}
    fitted, cut = act_fit.fit(inputs, share=10_000, total=120)
    assert fitted["fixed"] == original_fixed
    assert "fixed" not in cut, f"unshrunk input 'fixed' must not be listed in cut: {cut}"
    assert "big" in cut


def test_shrink_preserves_prefix_on_multibyte_and_escaped_strings():
    # 100 4-byte emoji chars = 400 UTF-8 bytes (+2 quotes = 402 JSON bytes).
    # Fitting to 220 bytes (~53 emoji chars + "...") must keep >40 chars rather than wiping to "...".
    s = "\U0001f9ea" * 100
    fitted, was_cut = act_fit.fit_one(s, 220)
    assert was_cut is True
    assert act_fit.size(fitted) <= 220
    assert fitted.endswith("...")
    assert len(fitted) > 40, f"expected gradual UTF-8 byte fit, got wiped string len={len(fitted)}: {fitted!r}"

    # Escaped newlines (2 JSON bytes per char): 100 newlines = 202 JSON bytes; fitting to 120 bytes keeps >45 chars.
    nl = "a\n" * 60
    fitted_nl, was_cut_nl = act_fit.fit_one(nl, 120)
    assert was_cut_nl is True
    assert act_fit.size(fitted_nl) <= 120
    assert len(fitted_nl) > 45
