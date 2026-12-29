"""Runway as a sense (docs/roadmap.md, S2): how many days the wallet's USDC
lasts at the current burn, and the tier that cuts optional spend when it is
low. Frozen (evals/frozen.txt), and the tiers are frozen config
(evals/runway.toml, read from this checkout, never from the brain).

  measure   USDC held (Solana, and every EVM network on mainnet) over the
            last 7 days' cost a day (`hands/wallet costs --days 7`)
  daily     measures, writes state/runway.json, and files one
            `health · runway` stimulus a UTC day: the days, the tier, and
            what the tier cuts. `bin/health runway`, the pinned `runway` job
  limits    what the tier in force allows: `media` (pictures and clips) and
            `evolve_candidates`. Read by hands/image and hands/video
            (media/assets.py), bin/evolve and the mind's beat header

Off unless RUNWAY=1 in secrets/teeny.env: `daily` is skipped (exit 0) and
`limits` cuts nothing. On, a runway not measured for STALE_DAYS (a balance
or a cost that could not be read) counts as the `low` tier: an unread
balance is not money, and spending less is the safe side to err on.

Only ever less: a tier lowers what Teeny may spend on optional things. It
never lifts a cap, and nothing here spends or signs.
"""

from __future__ import annotations

import datetime as _dt
import json
import math
import tomllib
from pathlib import Path
from typing import Any, Mapping

from . import hand, stimuli

Json = dict[str, Any]

TIERS_FILE = Path(__file__).resolve().parents[3] / "evals" / "runway.toml"
STALE_DAYS = 3
BURN_DAYS = 7
#: What a tier may set, and what "no tier" means for each.
UNCUT: Json = {"media": True, "evolve_candidates": None}
DAY = 86400.0


def _finite_num(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        f = float(value)
    except OverflowError:
        return None
    return f if math.isfinite(f) else None


def _raw_micro(value: Any, what: str) -> int:
    if isinstance(value, bool):
        raise hand.HandError(f"invalid {what}")
    if isinstance(value, str):
        stripped = value.strip()
        if not stripped or not stripped.isascii() or not stripped.isdecimal() or len(stripped) > 30:
            raise hand.HandError(f"invalid {what}")
        num = int(stripped)
    elif isinstance(value, int):
        num = value
    else:
        raise hand.HandError(f"invalid {what}")
    if num < 0:
        raise hand.HandError(f"negative {what}")
    return num


def _cost_micro(value: Any, what: str) -> float:
    f = _finite_num(value)
    if f is None or f < 0:
        raise hand.HandError(f"invalid {what}")
    return f


def tiers(path: Path | None = None) -> list[Json]:
    """The tiers, lowest `below_days` first. A file that does not parse is an
    error, not an empty list: frozen config never fails open."""
    target = path or TIERS_FILE
    try:
        data = tomllib.loads(target.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
        raise hand.HandError(f"evals/runway.toml: {exc}") from None
    raw_tiers = data.get("tiers") if isinstance(data, Mapping) else None
    if not isinstance(raw_tiers, Mapping) or not raw_tiers:
        raise hand.HandError("evals/runway.toml: [tiers] must be a non-empty table")
    out = []
    for name, tier in raw_tiers.items():
        if not isinstance(tier, Mapping):
            raise hand.HandError(f"evals/runway.toml: tier {name} must be a table")
        below = _finite_num(tier.get("below_days"))
        if below is None or below <= 0:
            raise hand.HandError(f"evals/runway.toml: tier {name} needs below_days above zero")
        media = tier.get("media", True)
        cands = tier.get("evolve_candidates")
        if not isinstance(media, bool) or (cands is not None and (isinstance(cands, bool) or not isinstance(cands, int) or cands < 1)):
            raise hand.HandError(f"evals/runway.toml: tier {name} has a bad media or evolve_candidates")
        out.append({"name": name, "below_days": below, "media": media, "evolve_candidates": cands})
    return sorted(out, key=lambda t: t["below_days"])


def tier_for(days: float | None, table: list[Json]) -> Json | None:
    """The lowest tier the runway is under; None above them all."""
    if days is None:
        return None
    for tier in table:
        if days < tier["below_days"]:
            return tier
    return None


def _path() -> Path:
    return hand.state_dir() / "runway.json"


def measure() -> Json:
    """USDC held and the burn a day. Raises HandError when either cannot be
    read (an incomplete cost report counts as unread)."""
    from .wallet import reads

    balance = reads.balance()
    if not isinstance(balance, Mapping) or not isinstance(balance.get("usdc"), Mapping):
        raise hand.HandError("wallet USDC balance is unreadable")
    micro = _raw_micro(balance["usdc"].get("raw"), "USDC balance")
    evm = balance.get("evm")
    if evm is not None:
        if not isinstance(evm, Mapping):
            raise hand.HandError("wallet EVM balance is unreadable")
        networks = evm.get("networks")
        if networks is not None:
            if not isinstance(networks, Mapping):
                raise hand.HandError("wallet EVM networks are unreadable")
            for net_name, network in networks.items():
                if not isinstance(network, Mapping):
                    raise hand.HandError(f"wallet EVM network {net_name} is unreadable")
                if isinstance(network.get("usdc"), Mapping):
                    micro += _raw_micro(network["usdc"].get("raw"), f"{net_name} USDC balance")
    try:
        parts = reads.cost_parts(BURN_DAYS)
    except (TypeError, ValueError, OverflowError) as exc:
        raise hand.HandError(f"cost parts unreadable: {exc}") from None
    if not isinstance(parts, Mapping) or not parts.get("complete"):
        raise hand.HandError("a cost source could not be read in full")
    try:
        bills = parts["bills"]
        if not isinstance(bills, list) or not all(isinstance(b, Mapping) for b in bills):
            raise TypeError("bills must be a list of objects")
        spent = (
            _cost_micro(parts["models"]["micro"], "models cost")
            + _cost_micro(parts["x402"]["micro"], "x402 cost")
            + sum(_cost_micro(b["share_micro"], "bill cost") for b in bills)
        )
    except (KeyError, TypeError) as exc:
        raise hand.HandError(f"cost parts unreadable: {exc}") from None
    burn = spent / BURN_DAYS
    days = None if burn <= 0 else micro / burn
    return {"usdc_micro": micro, "burn_micro_per_day": round(burn), "days": None if days is None else round(days, 1)}


def _cuts(tier: Json | None) -> str:
    if tier is None:
        return "nothing is cut"
    cut = []
    if not tier["media"]:
        cut.append("no pictures or clips")
    if tier["evolve_candidates"]:
        cut.append(f"at most {tier['evolve_candidates']} evolve candidate(s) a generation")
    return ", ".join(cut) or "nothing is cut"


def daily() -> Json:
    """Measures, saves, and files one `health · runway` stimulus a UTC day."""
    if not hand.flag("RUNWAY", False):
        return {"skipped": "the runway sense is off (RUNWAY=1 in secrets/teeny.env turns it on)"}
    table = tiers()
    now = hand.now()
    day = _dt.datetime.fromtimestamp(now, _dt.timezone.utc).strftime("%Y-%m-%d")
    try:
        got = measure()
    except hand.HandError as exc:
        state = load()
        out = {"date": day, "measured": False, "error": str(exc)[:200]}
        lim = limits()
        text = (f"Your runway could not be measured today ({out['error']}). "
                f"Until it is, you spend as the {lim['tier']} tier: {_cuts(lim)}." if lim["tier"] else
                f"Your runway could not be measured today ({out['error']}).")
        out["filed"] = stimuli.add("health", "runway", day, text, payload={"measured": False, "tier": lim["tier"]})
        out["last"] = state
        return out
    tier = tier_for(got["days"], table)
    state = {**got, "tier": tier["name"] if tier else None, "at": now}
    path = _path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, sort_keys=True))
    tmp.replace(path)
    usdc = got["usdc_micro"] / 1e6
    burn = got["burn_micro_per_day"] / 1e6
    if got["days"] is None:
        text = f"Runway: you hold {usdc:.2f} USDC and nothing cost money this week, so it does not run down."
    else:
        text = (f"Runway: you hold {usdc:.2f} USDC and running you cost {burn:.2f} a day this week: "
                f"{got['days']:g} days at this rate.")
    text += f" Tier: {state['tier'] or 'none'}; {_cuts(tier)}."
    out = {"date": day, "measured": True, **state}
    out["filed"] = stimuli.add("health", "runway", day, text, payload={k: v for k, v in state.items() if k != "at"})
    return out


def load() -> Json | None:
    try:
        state = json.loads(_path().read_text())
    except (OSError, ValueError):
        return None
    return state if isinstance(state, dict) else None


def limits() -> Json:
    """What the tier in force allows. Off: nothing is cut. On and stale or
    never measured: the `low` tier (else the highest tier there is)."""
    if not hand.flag("RUNWAY", False):
        return {**UNCUT, "tier": None, "days": None, "why": None}
    table = tiers()
    fallback = next((t for t in table if t["name"] == "low"), table[-1] if table else None)
    state = load()
    now = hand.now()
    at = _finite_num(state.get("at")) if isinstance(state, Mapping) else None
    raw_days = state.get("days") if isinstance(state, Mapping) else None
    d_val = _finite_num(raw_days) if raw_days is not None else None
    days_ok = raw_days is None or (d_val is not None and d_val >= 0)
    days = None if raw_days is None or not days_ok else d_val
    fresh = at is not None and days_ok and at >= now - STALE_DAYS * DAY
    tier: Json | None = fallback
    valid_state = False
    if fresh and isinstance(state, Mapping):
        saved_tier = state.get("tier")
        expected = tier_for(days, table)
        if saved_tier is None and expected is None:
            tier = None
            valid_state = True
        elif isinstance(saved_tier, str):
            matched = next((t for t in table if t["name"] == saved_tier), None)
            if matched is not None:
                tier = matched if expected is None or matched["below_days"] <= expected["below_days"] else expected
                valid_state = True
    if not valid_state:
        tier = fallback
        days = None
    if tier is None:
        return {**UNCUT, "tier": None, "days": days, "why": None}
    why = (f"runway {days:g} days, under {tier['below_days']:g}" if valid_state and days is not None
           else "runway not measured in the last {} days".format(STALE_DAYS))
    return {"media": tier["media"], "evolve_candidates": tier["evolve_candidates"], "tier": tier["name"], "days": days, "why": why}


def cap_candidates(n: int) -> tuple[int, str | None]:
    """`n` candidates, cut to the tier's most; and why, when cut."""
    if isinstance(n, bool) or not isinstance(n, int) or n < 0:
        raise hand.HandError("n must be a non-negative whole number")
    lim = limits()
    most = lim["evolve_candidates"]
    if most is not None and n > most:
        return most, f"{lim['tier']} tier ({lim['why']}): {most} candidate(s), not {n}"
    return n, None


def header_line() -> str | None:
    """The line in the mind's beat header, or None when the sense is off."""
    if not hand.flag("RUNWAY", False):
        return None
    try:
        lim = limits()
    except (hand.HandError, OSError, ValueError):
        return None
    if lim["tier"] is None:
        days = lim["days"]
        return None if days is None else f"Runway: {days:g} days at the current burn."
    return f"Runway: {lim['why']}. You are on the {lim['tier']} tier: {_cuts(lim)}."
