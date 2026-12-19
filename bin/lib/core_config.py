"""Write Teeny's own tables into the core's config.toml before a boot.

    python3 bin/lib/core_config.py CONFIG_TOML ROOT

The core reads these tables only at boot and the spine is configured over
RPC for everything else (bin/spine), so they are rewritten here every boot,
from the checkout. Each section module in bin/lib/core_sections/ owns some
tables and exposes

    def tables(root: Path) -> dict[str, str]   # "[header]" -> the table's body

A table a module owns is replaced whole (its header and every subtable
under it, `[name.*]` and `[[name.*]]`); everything else in the file, which
the core writes itself, is left as it is. A new concern (the wallet's
`[wallet_policy]`, say) is a new module beside the others, so no two
concerns edit the same file. Modules run in name order, and two modules
claiming one table is an error.

A module may also set single keys inside a table the core owns (the
`[memory]` table, which the core writes itself), with

    def keys(root: Path) -> dict[str, dict[str, str]]  # table -> key -> TOML value

Only those keys change; the rest of the table, and its subtables, stay as
the core left them. Two modules setting one key is an error.

bin/lib/inbound_config.py writes the inbound-source tables the same way and
runs just before this.
"""

from __future__ import annotations

import importlib.util
import re
import sys
import tomllib
from pathlib import Path

SECTIONS = Path(__file__).resolve().parent / "core_sections"
_SEGMENT = r"""(?:[A-Za-z0-9_-]+|"(?:\\.|[^"\\])*"|'[^']*')"""
_HEADER = re.compile(
    rf"^\s*\[\[?\s*({_SEGMENT}(?:\s*\.\s*{_SEGMENT})*)\s*\]\]?\s*(#.*)?$"
)


def _segments(raw: str) -> tuple[str, ...]:
    """A table name as its segments, however it was written: spaces around
    the dots and quotes around a segment (`cron . jobs`)
    name the same table as the plain spelling. A quoted segment is decoded
    as TOML, so a quote character that belongs to the key itself
    (`"jobs'"`) stays part of it and names a different table."""
    parts, current, quote, escaped = [], "", "", False
    for char in raw:
        if quote:
            current += char
            if escaped:
                escaped = False
            elif quote == '"' and char == "\\":
                escaped = True
            elif char == quote:
                quote = ""
        elif char in "\"'":
            quote = char
            current += char
        elif char == ".":
            parts.append(current)
            current = ""
        else:
            current += char
    parts.append(current)
    decoded = []
    for part in parts:
        part = part.strip()
        if len(part) >= 2 and part[0] == part[-1] and part[0] in "\"'":
            try:
                part = tomllib.loads(f"key = {part}")["key"]
            except tomllib.TOMLDecodeError:
                part = part[1:-1]
        decoded.append(part)
    return tuple(decoded)


def _multiline_after(line: str, inside: str) -> str:
    """The multiline-string delimiter still open at the end of `line`,
    given the one open at its start ("" for none). A header-shaped line
    inside a multiline value is string content, not a table header, so
    drop and set_key must know where such values begin and end."""
    index = 0
    while index < len(line):
        if inside:
            end = line.find(inside, index)
            if end < 0:
                return inside
            index, inside = end + 3, ""
            continue
        char = line[index]
        if char == "#":
            break
        if line.startswith(('"""', "'''"), index):
            inside = line[index:index + 3]
            index += 3
            continue
        if char in "\"'":
            index += 1
            while index < len(line) and line[index] != char:
                index += 2 if char == '"' and line[index] == "\\" else 1
        index += 1
    return inside


def _name(header: str) -> str:
    match = _HEADER.match(header)
    if not match:
        raise ValueError(f"not a table header: {header!r}")
    return ".".join(_segments(match.group(1)))


def drop(text: str, name: str) -> str:
    """Removes table `name` and every table under it (`name.x`, `[[name.x]]`),
    each from its header line up to the next header. Headers are matched as
    TOML, segment by segment, so a subtable the core or a hand spelled
    `[ cron . jobs ] # note` or `["cron".jobs]` is the same table and goes
    with its parent instead of surviving to collide with the fresh table.
    A header-shaped line inside a multiline string is content, not a
    header, and a quoted neighbour (`["neighbor]key"]`)
    is a different table and stays."""
    target = _segments(name)
    out: list[str] = []
    skipping = False
    inside = ""
    for line in text.splitlines(keepends=True):
        if not inside:
            match = _HEADER.match(line)
            if match:
                table = _segments(match.group(1))
                skipping = table[:len(target)] == target
        inside = _multiline_after(line, inside)
        if not skipping:
            out.append(line)
    return "".join(out)


def modules(sections: Path = SECTIONS) -> list[Path]:
    return sorted(p for p in sections.glob("*.py") if not p.name.startswith("_"))


def _load(path: Path):
    spec = importlib.util.spec_from_file_location(f"teeny_core_section_{path.stem}", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def collect(root: Path, sections: Path = SECTIONS) -> dict[str, str]:
    """Every section module's tables, by header."""
    owned: dict[str, str] = {}
    owner: dict[str, str] = {}
    for path in modules(sections):
        module = _load(path)
        for header, body in module.tables(root).items():
            name = _name(header)
            if name in owner:
                raise ValueError(f"[{name}] is claimed by both {owner[name]} and {path.name}")
            owner[name] = path.name
            owned[header] = body
    return owned


def collect_keys(root: Path, sections: Path = SECTIONS) -> dict[tuple[str, str], str]:
    """Every section module's single keys, by (table, key)."""
    keys: dict[tuple[str, str], str] = {}
    owner: dict[tuple[str, str], str] = {}
    for path in modules(sections):
        module = _load(path)
        for table, values in getattr(module, "keys", lambda _root: {})(root).items():
            for key, value in values.items():
                if (table, key) in owner:
                    raise ValueError(f"[{table}] {key} is set by both {owner[table, key]} and {path.name}")
                owner[table, key] = path.name
                keys[table, key] = value
    return keys


def set_key(text: str, table: str, key: str, value: str) -> str:
    """Sets `key = value` in table `table` (its own lines, not a subtable's),
    replacing the key if it is there and adding it after the table's last
    line if not. A missing table is added at the end."""
    lines = text.splitlines(keepends=True)
    inside_before: list[str] = []
    inside = ""
    for line in lines:
        inside_before.append(inside)
        inside = _multiline_after(line, inside)
    start = None
    for i, line in enumerate(lines):
        if inside_before[i]:
            continue
        match = _HEADER.match(line)
        if match and _segments(match.group(1)) == _segments(table) and not line.lstrip().startswith("[["):
            start = i
            break
    if start is None:
        body = text.rstrip("\n")
        return (body + "\n\n" if body else "") + f"[{table}]\n{key} = {value}\n"
    end = len(lines)
    for i in range(start + 1, len(lines)):
        if not inside_before[i] and _HEADER.match(lines[i]):
            end = i
            break
    assign = re.compile(rf"^\s*{re.escape(key)}\s*=")
    for i in range(start + 1, end):
        if not inside_before[i] and assign.match(lines[i]):
            # A multiline value is replaced whole, closing delimiter and
            # all, not just its first line.
            last = i
            while _multiline_after(lines[last], inside_before[last]) and last + 1 < end:
                last += 1
            lines[i:last + 1] = [f"{key} = {value}\n"]
            return "".join(lines)
    last = start
    for i in range(start + 1, end):
        if lines[i].strip():
            last = i
    if not lines[last].endswith("\n"):
        lines[last] += "\n"
    lines.insert(last + 1, f"{key} = {value}\n")
    return "".join(lines)

def render(text: str, owned: dict[str, str]) -> str:
    for header in owned:
        text = drop(text, _name(header))
    text = text.rstrip("\n")
    blocks = [f"{header}\n{body.rstrip()}\n" for header, body in owned.items()]
    return (text + "\n\n" if text else "") + "\n".join(blocks)


def write(config: Path, root: Path) -> None:
    text = config.read_text() if config.exists() else ""
    # Keys first, so a table they add sits before the owned tables, which
    # render moves to the end: a second run then changes nothing.
    for (table, key), value in collect_keys(root).items():
        text = set_key(text, table, key, value)
    rendered = render(text, collect(root))
    tomllib.loads(rendered)  # never leave the core a file it cannot read
    config.write_text(rendered)


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit("usage: core_config.py CONFIG_TOML ROOT")
    try:
        write(Path(sys.argv[1]), Path(sys.argv[2]).resolve())
    except (OSError, ValueError, tomllib.TOMLDecodeError) as exc:
        sys.exit(f"core_config: {exc}")
