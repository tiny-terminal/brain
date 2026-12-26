"""The verbs of hands/hf (docs/hands.md, "hf").

  A  publish     stdin {repo, dir, message}: stage and check a model bundle from
                 the mind's work/models/<dir>/ and queue its release (bin/tick, for
                 publish_model)
  A  release     the oldest queued release: data scan, leak probe, upload to
                 Hugging Face with HF_TOKEN (bin/hf-release, a pinned cron job)
  R  status [--max N]   today's releases against HF_UPLOADS_PER_DAY, and the latest

`publish` and `release` keep DRY_RUN: every check runs, nothing is uploaded.
"""

from __future__ import annotations

import argparse
from typing import Any

from .. import hand
from . import release


def _has_control_or_surrogate(value: str) -> bool:
    return any(
        ord(ch) < 0x20 or 0x7F <= ord(ch) <= 0x9F or 0xD800 <= ord(ch) <= 0xDFFF
        for ch in value
    )


def _bounded(low: int, high: int, what: str):
    def parse(value: str) -> int:
        neg = low < 0 and value.startswith("-")
        digits = value[1:] if neg else value
        if not digits or not digits.isascii() or not digits.isdigit():
            raise argparse.ArgumentTypeError(f"{what} is {low}..{high}")
        if neg and all(ch == "0" for ch in digits):
            raise argparse.ArgumentTypeError(f"{what} is {low}..{high}")
        try:
            number = int(value)
        except ValueError as exc:
            raise argparse.ArgumentTypeError(f"{what} is {low}..{high}") from exc
        if not low <= number <= high:
            raise argparse.ArgumentTypeError(f"{what} is {low}..{high}")
        return number

    return parse


def _publish(body: Any) -> dict[str, Any]:
    if isinstance(body, dict):
        for field, rule in (("repo", "repo"), ("dir", "path"), ("message", "message")):
            val = body.get(field)
            if isinstance(val, str) and _has_control_or_surrogate(val):
                raise hand.Refused(f"{field} contains control or surrogate characters", rule=rule)
        for k, v in body.items():
            if (isinstance(k, str) and _has_control_or_surrogate(k)) or (
                isinstance(v, str) and _has_control_or_surrogate(v)
            ):
                raise hand.Refused("body contains control or surrogate characters", rule="shape")
    return release.publish(body)


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(prog="hands/hf", description="Teeny's own models, published to Hugging Face.")
    verbs = root.add_subparsers(dest="verb")
    pub = verbs.add_parser("publish", help="stage, check and queue a model bundle (JSON on stdin)")
    pub.set_defaults(handler=lambda a, body: _publish(body), takes_body=True)
    rel = verbs.add_parser("release", help="scan, probe and upload the oldest queued release")
    rel.set_defaults(handler=lambda a, _: release.release(), takes_body=False)
    st = verbs.add_parser("status", help="today's releases and the latest")
    st.add_argument("--max", type=_bounded(1, 100, "--max"), default=10)
    st.set_defaults(handler=lambda a, _: release.status(a.max), takes_body=False)
    return root


def main(argv: list[str]) -> int:
    return hand.run("hf", parser(), argv)
