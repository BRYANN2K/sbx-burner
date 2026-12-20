#!/usr/bin/env python3
"""Number a spec's try scenarios and count their verdicts.

    scenarios.py plan FILE       print "S<n>. <text>", one line per scenario
    scenarios.py summarize FILE  print the four scenario counts as JSON

Standard library only, Python 3.10+. Exit 0 on success, 2 on bad input
(with a message on stderr).
"""

from __future__ import annotations

import json
import sys
from typing import Any

VERDICTS = ("pass", "fail", "blocked")
# Metric name for each verdict, as copied into the evidence `metrics`.
COUNT_KEYS = {"pass": "scenarios_passed", "fail": "scenarios_failed", "blocked": "scenarios_blocked"}


class BadInput(ValueError):
    """The file cannot be used; the message goes to stderr and the exit code is 2."""


def read_json(path: str) -> Any:
    try:
        with open(path, encoding="utf-8") as handle:
            return json.load(handle)
    except OSError as exc:
        raise BadInput(f"{path}: cannot read ({exc.strerror or exc})") from exc
    except ValueError as exc:
        raise BadInput(f"{path}: not JSON ({exc})") from exc


def scenarios_of(data: Any) -> list[str]:
    """The scenario texts of a Stip try block or of a plain JSON list."""
    if isinstance(data, dict):
        data = data.get("scenarios")
    if not isinstance(data, list):
        raise BadInput('expected a try block {"command": ..., "scenarios": [...]} or a JSON list of strings')
    if not data:
        raise BadInput("no scenario to play: the list is empty")
    texts = []
    for number, item in enumerate(data, start=1):
        if not isinstance(item, str) or not item.strip():
            raise BadInput(f"scenario {number} must be a non-empty string")
        # One line per scenario, whatever the source wrapped.
        texts.append(" ".join(item.split()))
    return texts


def plan(data: Any) -> list[str]:
    return [f"S{number}. {text}" for number, text in enumerate(scenarios_of(data), start=1)]


def summarize(data: Any) -> dict[str, int]:
    """Count the verdicts of a results list (the run's artifacts/scenarios.json)."""
    if not isinstance(data, list):
        raise BadInput("expected a JSON list of scenario results")
    counts = {"scenarios_total": len(data), **{key: 0 for key in COUNT_KEYS.values()}}
    seen: set[str] = set()
    for index, item in enumerate(data):
        if not isinstance(item, dict):
            raise BadInput(f"result {index + 1} must be an object")
        sid = item.get("id")
        if not isinstance(sid, str) or not sid:
            raise BadInput(f"result {index + 1} has no id")
        if sid in seen:
            raise BadInput(f"id {sid!r} is repeated")
        seen.add(sid)
        verdict = item.get("verdict")
        if verdict not in VERDICTS:
            raise BadInput(f"{sid}: unknown verdict {verdict!r} (expected one of: {', '.join(VERDICTS)})")
        counts[COUNT_KEYS[verdict]] += 1
    return counts


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 2 or args[0] not in ("plan", "summarize"):
        print("usage: scenarios.py plan FILE | scenarios.py summarize FILE", file=sys.stderr)
        return 2
    command, path = args
    try:
        data = read_json(path)
        if command == "plan":
            print("\n".join(plan(data)))
        else:
            print(json.dumps(summarize(data)))
    except BadInput as exc:
        print(f"scenarios.py {command}: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
