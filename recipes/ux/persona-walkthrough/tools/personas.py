#!/usr/bin/env python3
"""List a product's personas and journeys, and count the walks of a run.

    personas.py list FILE       FILE is a PRODUCT.md; print its personas and journeys as JSON
    personas.py summarize FILE  FILE is a walks list; print the three counts as JSON

Personas are the level-3 headings "### Persona: <name>", anywhere in the
file. Journeys are the other level-3 headings under "## MVP". An item's text
is its section, up to the next heading of level 3 or higher.

Standard library only, Python 3.10+. Exit 0 on success, 2 on bad input
(with a message on stderr).
"""

from __future__ import annotations

import json
import re
import sys
from typing import Any

# An ATX heading: up to three spaces, one to six "#", a space, the title,
# and optional closing "#"s.
HEADING_RE = re.compile(r"^ {0,3}(#{1,6})[ \t]+(.*?)(?:[ \t]+#+)?[ \t]*$")
FENCE_RE = re.compile(r"^ {0,3}(`{3,}|~{3,})")
# "Persona: Léa", and "Persona : Léa" as French punctuation writes it.
PERSONA_RE = re.compile(r"^Persona\s*:\s*(.*)$")
JOURNEYS_HEADING = "MVP"


class BadInput(ValueError):
    """The file cannot be used; the message goes to stderr and the exit code is 2."""


def read_text(path: str) -> str:
    try:
        with open(path, encoding="utf-8") as handle:
            return handle.read()
    except OSError as exc:
        raise BadInput(f"{path}: cannot read ({exc.strerror or exc})") from exc
    except ValueError as exc:
        raise BadInput(f"{path}: not UTF-8 text ({exc})") from exc


def read_json(path: str) -> Any:
    try:
        return json.loads(read_text(path))
    except json.JSONDecodeError as exc:
        raise BadInput(f"{path}: not JSON ({exc})") from exc


def headings(lines: list[str]) -> list[tuple[int, int, str]]:
    """(line index, level, title) of each heading outside a code fence."""
    found = []
    fence = ""
    for index, line in enumerate(lines):
        mark = FENCE_RE.match(line)
        if mark:
            if not fence:
                fence = mark.group(1)
            elif mark.group(1)[0] == fence[0] and len(mark.group(1)) >= len(fence) and not line.strip().strip(fence[0]):
                fence = ""
            continue
        if fence:
            continue
        match = HEADING_RE.match(line)
        if match:
            found.append((index, len(match.group(1)), match.group(2).strip()))
    return found


def list_items(text: str) -> dict[str, list[dict[str, str]]]:
    """The personas and journeys of a PRODUCT.md, each with its section."""
    lines = text.splitlines()
    heads = headings(lines)
    personas: list[dict[str, str]] = []
    journeys: list[dict[str, str]] = []
    has_journeys_heading = False
    under_journeys = False
    for position, (index, level, title) in enumerate(heads):
        if level <= 2:
            under_journeys = level == 2 and title == JOURNEYS_HEADING
            has_journeys_heading = has_journeys_heading or under_journeys
            continue
        if level != 3:
            continue
        # The section ends at the next heading of level 3 or higher (###, ##, #).
        end = next((i for i, lvl, _ in heads[position + 1 :] if lvl <= 3), len(lines))
        section = "\n".join(lines[index + 1 : end]).strip()
        persona = PERSONA_RE.match(title)
        if persona:
            if persona.group(1):
                personas.append({"name": persona.group(1), "text": section})
        elif under_journeys:
            journeys.append({"name": title, "text": section})
    if not personas:
        raise BadInput('no persona: expected at least one "### Persona: <name>" heading')
    if not has_journeys_heading:
        raise BadInput('no journey: the "## MVP" heading is missing')
    if not journeys:
        raise BadInput('no journey: expected at least one "### <journey>" heading under "## MVP"')
    return {"personas": personas, "journeys": journeys}


def _text(item: dict[str, Any], key: str) -> bool:
    return isinstance(item.get(key), str) and bool(item[key].strip())


def _whole(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def summarize(data: Any) -> dict[str, int]:
    """Count the walks of a run (its artifacts/walks.json), the completed ones and the frictions."""
    if not isinstance(data, list):
        raise BadInput("expected a JSON list of walks")
    counts = {"walks": len(data), "walks_completed": 0, "frictions": 0}
    for number, item in enumerate(data, start=1):
        if not isinstance(item, dict):
            raise BadInput(f"walk {number} must be an object")
        for key in ("persona", "journey"):
            if not _text(item, key):
                raise BadInput(f"walk {number} has no {key}")
        if not isinstance(item.get("completed"), bool):
            raise BadInput(f"walk {number}: completed must be true or false")
        if "steps" in item and not _whole(item["steps"]):
            raise BadInput(f"walk {number}: steps must be a whole number")
        frictions = item.get("frictions", [])
        if not isinstance(frictions, list):
            raise BadInput(f"walk {number}: frictions must be a list")
        for rank, friction in enumerate(frictions, start=1):
            if not isinstance(friction, dict):
                raise BadInput(f"walk {number}: friction {rank} must be an object")
            if not _whole(friction.get("step")):
                raise BadInput(f"walk {number}: friction {rank} has no step (a whole number)")
            for key in ("quote", "screenshot"):
                if not _text(friction, key):
                    raise BadInput(f"walk {number}: friction {rank} has no {key}")
        counts["walks_completed"] += item["completed"]
        counts["frictions"] += len(frictions)
    return counts


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 2 or args[0] not in ("list", "summarize"):
        print("usage: personas.py list FILE | personas.py summarize FILE", file=sys.stderr)
        return 2
    command, path = args
    try:
        if command == "list":
            result: Any = list_items(read_text(path))
        else:
            result = summarize(read_json(path))
    except BadInput as exc:
        print(f"personas.py {command}: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
