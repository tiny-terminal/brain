#!/usr/bin/env python3
"""wall-check: model-free wall-check that flags MEMORY.md lines calling X walled while X posts land.

Reads brain/MEMORY.md, checks $TEENY_CLI pulse for X posts in the last 48h,
and writes state/home/work/stale-walls.json.

    python3 run.py
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
DEFAULT_MEMORY = REPO / "brain" / "MEMORY.md"

OPEN_SECTIONS = (
    "what i have decided",
    "promises and open threads",
    "what i am in the middle of",
)

WALL_PHRASES = (
    "402 wall",
    "waits behind",
    "wait on",
    "current walls",
    "paused",
)

X_WORDS = (
    "originals",
    "x post",
)


def _is_x_word(text: str) -> bool:
    lower = text.lower()
    if any(wp in lower for wp in X_WORDS):
        return True
    import re
    if re.search(r'\bx\b', lower):
        return True
    return False
def parse_memory(memory_text: str) -> list[dict]:
    lines = memory_text.splitlines()
    items = []
    current_section = None
    current_item_lines = []

    def flush_item():
        nonlocal current_item_lines
        if current_item_lines:
            full_text = " ".join(current_item_lines)
            items.append({"line": current_item_lines[0], "text": full_text})
            current_item_lines = []

    for line in lines:
        stripped = line.strip()
        if stripped.startswith("#"):
            flush_item()
            current_section = stripped.lstrip("# ").strip().lower()
            continue

        if current_section is None or not any(sec in current_section for sec in OPEN_SECTIONS):
            continue

        if stripped.startswith("-") or stripped.startswith("*") or re.match(r'^\d+\.', stripped):
            flush_item()
            current_item_lines.append(stripped)
        elif current_item_lines and stripped:
            current_item_lines.append(stripped)
    flush_item()
    return items


def check_walls(items: list[dict], pulse_data: dict) -> list[dict]:
    posts = pulse_data.get("x_posts") or []
    if not isinstance(posts, list):
        posts = []
    x_credit_pause = pulse_data.get("x_credit_pause") or []
    
    landed_count = len(posts)
    pause_rows = len(x_credit_pause) if isinstance(x_credit_pause, list) else int(bool(x_credit_pause))
    
    stale = landed_count > 0 and pause_rows == 0
    
    stale_items = []
    for item in items:
        text_lower = item["text"].lower()
        has_wall = any(wp in text_lower for wp in WALL_PHRASES)
        has_x = _is_x_word(item["text"])
        
        if has_wall and has_x:
            if stale:
                stale_items.append(item)
                
    return stale_items

def main():
    memory_path = DEFAULT_MEMORY
    if not memory_path.exists():
        return 2
        
    try:
        content = memory_path.read_text(encoding="utf-8")
    except Exception as e:
        return 2
        
    try:
        items = parse_memory(content)
    except Exception:
        return 2

    try:
        pulse = get_pulse()
    except Exception:
        return 1
    if not isinstance(pulse, dict):
        return 1

    stale_walls = check_walls(items, pulse)
    
    state_dir = REPO / "state" / "home" / "work"
    try:
        state_dir.mkdir(parents=True, exist_ok=True)
    except Exception:
        return 2

    out_path = state_dir / "stale-walls.json"
    
    posts = pulse.get("x_posts") if isinstance(pulse, dict) else None
    landed_count = len(posts) if isinstance(posts, list) else None

    output = {
        "stale": len(stale_walls) > 0,
        "items": stale_walls,
        "landed_48h": landed_count,
    }
    
    try:
        import tempfile
        fd, tmp_path = tempfile.mkstemp(dir=state_dir, text=True)
        with os.fdopen(fd, "w", encoding="utf-8") as tmp:
            json.dump(output, tmp, indent=2)
        os.replace(tmp_path, out_path)
    except Exception:
        return 2

    print(json.dumps(output, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
