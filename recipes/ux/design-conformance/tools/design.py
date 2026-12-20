#!/usr/bin/env python3
"""Read a DESIGN.md and find the colours of an app that are not its tokens.

    design.py screens FILE              FILE is a DESIGN.md; print its screens as JSON
    design.py tokens FILE               print the colour tokens of its frontmatter as JSON
    design.py colors DESIGN SOURCE_DIR  print the hex colours under SOURCE_DIR that are not a token

Screens are the level-3 headings under "## Screens". A screen's capture is
the first image of its section; its states are the texts of its "- Empty:",
"- Loading:" and "- Error:" lines. Tokens are the hex values under "colors"
in the frontmatter, nested names joined with dots. Colours are compared
lowercased, with 3-digit hex expanded to 6 digits.

Standard library only, Python 3.10+. Exit 0 on success, 2 on bad input
(with a message on stderr).
"""

from __future__ import annotations

import json
import os
import re
import sys
from typing import Any

# An ATX heading: up to three spaces, one to six "#", a space, the title,
# and optional closing "#"s.
HEADING_RE = re.compile(r"^ {0,3}(#{1,6})[ \t]+(.*?)(?:[ \t]+#+)?[ \t]*$")
FENCE_RE = re.compile(r"^ {0,3}(`{3,}|~{3,})")
SCREENS_HEADING = "Screens"
# ![alt](path "title"), ![alt](<path with spaces>), then <img src="path">.
IMAGE_RE = re.compile(r"""!\[[^\]]*\]\(\s*(?:<([^>]+)>|([^\s)]+))[^)]*\)|<img\b[^>]*?\bsrc\s*=\s*["']([^"']+)["']""", re.I)
STATES = ("empty", "loading", "error")
# "- Empty: text", also "* empty : text" and "- **Empty:** text".
STATE_RE = re.compile(r"^\s*[-*+]\s+(?:\*\*|__)?(empty|loading|error)\s*(?:\*\*|__)?\s*:\s*(?:\*\*|__)?\s*(.*)$", re.I)

HEX_VALUE_RE = re.compile(r"#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6})")
# A hex colour in source text: "#rgb" or "#rrggbb", not the tail of a word or
# of an entity ("page#abc", "&#123;"), and not the head of a longer name
# ("#abc-title", "#ff000080").
HEX_IN_SOURCE_RE = re.compile(r"(?<![0-9A-Za-z_&#])#(?:[0-9a-fA-F]{6}|[0-9a-fA-F]{3})(?![0-9A-Za-z_-])")
SOURCE_SUFFIXES = (".css", ".scss", ".html", ".js", ".jsx", ".ts", ".tsx", ".vue", ".svelte")
SKIPPED_FOLDERS = ("node_modules", "dist", "build")

KEY_RE = re.compile(r"""^(?:"([^"]*)"|'([^']*)'|([^\s:#"'{][^:]*?))\s*:(?:\s+(.*))?$""")


class BadInput(ValueError):
    """The input cannot be used; the message goes to stderr and the exit code is 2."""


def read_text(path: str) -> str:
    try:
        with open(path, encoding="utf-8-sig") as handle:
            return handle.read()
    except OSError as exc:
        raise BadInput(f"{path}: cannot read ({exc.strerror or exc})") from exc
    except ValueError as exc:
        raise BadInput(f"{path}: not UTF-8 text ({exc})") from exc


def split_frontmatter(text: str) -> tuple[list[str] | None, list[str]]:
    """(the frontmatter's lines or None, the lines of the body)."""
    lines = text.lstrip("\ufeff").splitlines()
    if not lines or lines[0].rstrip() != "---":
        return None, lines
    for index in range(1, len(lines)):
        if lines[index].rstrip() in ("---", "..."):
            return lines[1:index], lines[index + 1 :]
    return None, lines


# --- screens -------------------------------------------------------------------


def _outside_fences(lines: list[str]) -> list[bool]:
    """For each line, whether it is prose (True) or a code fence and its content (False)."""
    prose = []
    fence = ""
    for line in lines:
        mark = FENCE_RE.match(line)
        if mark and not fence:
            fence = mark.group(1)
            prose.append(False)
        elif mark and mark.group(1)[0] == fence[0] and len(mark.group(1)) >= len(fence) and not line.strip().strip(fence[0]):
            fence = ""
            prose.append(False)
        else:
            prose.append(not fence)
    return prose


def screens(text: str) -> list[dict[str, Any]]:
    """The screens of a DESIGN.md: name, capture and states of each "### <screen>" under "## Screens"."""
    _, lines = split_frontmatter(text)
    prose = _outside_fences(lines)
    heads = []
    for index, line in enumerate(lines):
        match = HEADING_RE.match(line) if prose[index] else None
        if match:
            heads.append((index, len(match.group(1)), match.group(2).strip()))
    found: list[dict[str, Any]] = []
    has_heading = False
    under_screens = False
    for position, (index, level, title) in enumerate(heads):
        if level <= 2:
            under_screens = level == 2 and title.lower() == SCREENS_HEADING.lower()
            has_heading = has_heading or under_screens
            continue
        if level != 3 or not under_screens:
            continue
        # The section ends at the next heading of level 3 or higher (###, ##, #).
        end = next((i for i, lvl, _ in heads[position + 1 :] if lvl <= 3), len(lines))
        capture = None
        states: dict[str, str] = {}
        for at in range(index + 1, end):
            if not prose[at]:
                continue
            image = IMAGE_RE.search(lines[at]) if capture is None else None
            if image:
                capture = next(group for group in image.groups() if group).strip()
            state = STATE_RE.match(lines[at])
            if state and state.group(2).strip():
                states.setdefault(state.group(1).lower(), state.group(2).strip())
        found.append({"name": title, "capture": capture, "states": {key: states[key] for key in STATES if key in states}})
    if not has_heading:
        raise BadInput('no "## Screens" heading')
    return found


# --- tokens --------------------------------------------------------------------


def normalise(value: str) -> str | None:
    """ "#ABC" and "#AABBCC" as "#aabbcc"; None for anything else."""
    if not HEX_VALUE_RE.fullmatch(value):
        return None
    digits = value[1:].lower()
    if len(digits) == 3:
        digits = "".join(digit * 2 for digit in digits)
    return "#" + digits


def _scalar(raw: str) -> str:
    """A YAML scalar as text: unquoted, and without a trailing comment."""
    raw = raw.strip()
    if raw[:1] in ('"', "'"):
        close = raw.find(raw[0], 1)
        return raw[1:close] if close > 0 else raw[1:]
    # An unquoted "#fff" is a comment to YAML and plainly a colour to its author.
    return re.split(r"\s+#", raw, maxsplit=1)[0].strip()


def _flow_map(raw: str) -> dict[str, Any]:
    """A one-line map without nesting: {a: "#fff", b: "#000"}."""
    result: dict[str, Any] = {}
    for part in raw.strip()[1:].rsplit("}", 1)[0].split(","):
        match = KEY_RE.match(part.strip())
        if match:
            result[next(g for g in match.groups()[:3] if g is not None).strip()] = _scalar(match.group(4) or "")
    return result


def _block_maps(lines: list[str]) -> dict[str, Any]:
    """The nested maps of a YAML block, by indentation. Lists and anything else are skipped."""
    root: dict[str, Any] = {}
    stack: list[tuple[int, dict[str, Any]]] = [(-1, root)]
    for line in lines:
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        match = KEY_RE.match(stripped)
        if not match:
            continue
        indent = len(line) - len(line.lstrip(" "))
        while len(stack) > 1 and indent <= stack[-1][0]:
            stack.pop()
        key = next(g for g in match.groups()[:3] if g is not None).strip()
        rest = (match.group(4) or "").strip()
        parent = stack[-1][1]
        if not rest or rest.startswith("#") and normalise(_scalar(rest)) is None:
            parent[key] = {}
            stack.append((indent, parent[key]))
        elif rest.startswith("{"):
            parent[key] = _flow_map(rest)
        else:
            parent[key] = _scalar(rest)
    return root


def _flatten(value: Any, prefix: str, into: dict[str, str]) -> None:
    for key, item in value.items():
        name = f"{prefix}.{key}" if prefix else str(key)
        if isinstance(item, dict):
            _flatten(item, name, into)
        else:
            colour = normalise(str(item))
            if colour:
                into[name] = colour


def tokens(text: str) -> dict[str, str]:
    """The colour tokens of a DESIGN.md's frontmatter: {"text.primary": "#222222"}."""
    front, _ = split_frontmatter(text)
    result: dict[str, str] = {}
    colors = _block_maps(front or []).get("colors")
    if isinstance(colors, dict):
        _flatten(colors, "", result)
    return result


# --- colors --------------------------------------------------------------------


def colors(token_map: dict[str, str], source_dir: str | os.PathLike[str]) -> list[dict[str, Any]]:
    """Each hex colour under source_dir that is not a token value, with its file and line."""
    allowed = set(token_map.values())
    found: list[dict[str, Any]] = []
    for folder, subfolders, names in os.walk(source_dir):
        subfolders[:] = sorted(name for name in subfolders if name not in SKIPPED_FOLDERS and not name.startswith("."))
        for name in sorted(names):
            path = os.path.join(folder, name)
            if not name.lower().endswith(SOURCE_SUFFIXES) or os.path.islink(path) or not os.path.isfile(path):
                continue
            try:
                with open(path, encoding="utf-8", errors="replace") as handle:
                    lines = handle.read().splitlines()
            except OSError:
                continue
            relative = os.path.relpath(path, source_dir).replace(os.sep, "/")
            for number, line in enumerate(lines, start=1):
                seen: set[str] = set()
                for match in HEX_IN_SOURCE_RE.finditer(line):
                    colour = normalise(match.group(0))
                    if colour and colour not in allowed and colour not in seen:
                        seen.add(colour)
                        found.append({"file": relative, "line": number, "color": colour})
    return found


USAGE = "usage: design.py screens FILE | design.py tokens FILE | design.py colors DESIGN SOURCE_DIR"


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if not args or args[0] not in ("screens", "tokens", "colors") or len(args) != (3 if args[0] == "colors" else 2):
        print(USAGE, file=sys.stderr)
        return 2
    command = args[0]
    try:
        text = read_text(args[1])
        if command == "screens":
            result: Any = screens(text)
        elif command == "tokens":
            result = tokens(text)
        else:
            if not os.path.isdir(args[2]):
                raise BadInput(f"{args[2]}: not a folder")
            result = colors(tokens(text), args[2])
    except BadInput as exc:
        print(f"design.py {command}: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
