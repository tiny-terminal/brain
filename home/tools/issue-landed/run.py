#!/usr/bin/env python3
"""A read-only home tool that lists open cycle issues and checks if their listed files have landed."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import urllib.parse
import urllib.request
from typing import Any


def main() -> None:
    teeny_cli = os.environ.get("TEENY_CLI")
    checkout = os.environ.get("TEENY_CHECKOUT") or "."

    # 1. Fetch open issues labelled evolve:cycle from tiny-terminal/brain
    issues = []
    page = 1
    while True:
        url = (f"https://api.github.com/repos/tiny-terminal/brain/issues?" +
               f"labels=evolve:cycle&state=open&per_page=100&page={page}")
        batch = _fetch_url(url)

        if not isinstance(batch, list) or not batch:
            break
        issues.extend(batch)
        if len(batch) < 100:
            break
        page += 1

    report_items = []
    for issue in issues:
        number = issue.get("number")
        body = issue.get("body") or ""
        title = issue.get("title") or ""

        files = _parse_files_list(body)
        if not files:
            status = "no-files"
        else:
            landed_count = 0
            for fpath in files:
                if _path_landed(checkout, number, fpath):
                    landed_count += 1
            if landed_count == len(files):
                status = "landed"
            elif landed_count > 0:
                status = "partial"
            else:
                status = "open"

        report_items.append({
            "number": number,
            "title": title,
            "status": status,
            "files": files
        })

    state_path = os.path.join("state", "home", "work", "issue-landed.json")
    os.makedirs(os.path.dirname(state_path), exist_ok=True)
    with open(state_path, "w", encoding="utf-8") as f:
        json.dump({"issues": report_items}, f, indent=2)

    print(json.dumps({"issues_checked": len(report_items)}))


def _fetch_url(url: str) -> list[Any]:
    if teeny_cli := os.environ.get("TEENY_CLI"):
        if os.path.isfile(teeny_cli):
            try:
                res = subprocess.run([teeny_cli, "fetch"], input=json.dumps({"url": url}), capture_output=True, text=True, check=True)
                return json.loads(res.stdout)
            except Exception:
                pass
    req = urllib.request.Request(url, headers={"User-Agent": "teeny-issue-landed"})
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except Exception:
        return []


def _parse_files_list(body: str) -> list[str]:
    lines = body.splitlines()
    in_files = False
    files = []
    for line in lines:
        if re.match(r"^#+\s*Files|^(?:\*\*Files|Files)", line, re.IGNORECASE):
            in_files = True
            continue
        if in_files:
            if re.match(r"^#+\s+", line):
                break
            found = re.findall(r"`([^`]+)`", line)
            for item in found:
                cleaned = item.strip()
                if cleaned and not cleaned.startswith("http"):
                    files.append(cleaned)
    return files


def _path_landed(checkout: str, number: int | None, path: str) -> bool:
    if not number:
        return False
    grep_pat = f"#{number}\b"
    cmd = ["git", "-C", checkout, "log", "--format=%H", "--grep", grep_pat, "--", path]
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, check=True)
        return bool(res.stdout.strip())
    except Exception:
        return False


if __name__ == "__main__":
    main()
