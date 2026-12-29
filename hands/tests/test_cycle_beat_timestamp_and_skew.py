"""Regression tests for bin/lib/cycle_beat.py authoritative timestamp, non-object JSON, and future clock skew."""

import json
from bin.lib import cycle_beat


def test_write_preserves_authoritative_heartbeat_timestamp_over_record_at_key(monkeypatch, tmp_path):
    monkeypatch.setenv("TEENY_STATE", str(tmp_path))
    monkeypatch.setenv("EVOLVE_NOW", "1798576000")
    # A caller record carrying its own "at" field (e.g. None or a step label) must not clobber the heartbeat time.
    cycle_beat.write(True, {"at": None, "step": "gather"})
    assert cycle_beat.read_at(True) == 1798576000.0


def test_read_at_and_alarm_handle_future_corrupt_timestamp_and_iso_evolve_now(monkeypatch, tmp_path):
    monkeypatch.setenv("TEENY_STATE", str(tmp_path))
    monkeypatch.setenv("EVOLVE_NOW", "2026-12-29T20:00:00Z")
    t_now = cycle_beat.now()
    assert t_now == 1798574400.0

    # A corrupt future timestamp far ahead of clock (e.g. 2099) must alarm instead of silencing stale checks forever.
    p_daily = cycle_beat.path(True)
    p_hourly = cycle_beat.path(False)
    p_daily.parent.mkdir(parents=True, exist_ok=True)
    p_daily.write_text(json.dumps({"at": "2099-01-01T00:00:00Z"}))
    p_hourly.write_text(json.dumps({"at": cycle_beat.iso(t_now)}))
    status, detail = cycle_beat.alarm(t_now, live=True)
    assert status == "fail", f"expected corrupt future heartbeat to fail live check, got {status}: {detail}"
