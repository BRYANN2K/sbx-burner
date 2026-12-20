#!/usr/bin/env python3
"""List the pages of an accessibility run and count axe-core's violations.

    a11y.py pages FILE      print one path per line ("/" when the list is empty)
    a11y.py summarize FILE  print the node counts by impact and the page count as JSON

Standard library only, Python 3.10+. Exit 0 on success, 2 on bad input
(with a message on stderr).
"""

from __future__ import annotations

import json
import sys
from typing import Any

# axe-core's four impacts, from the worst to the mildest.
IMPACTS = ("critical", "serious", "moderate", "minor")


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


def pages(data: Any) -> list[str]:
    """The paths to check, from ``{"pages": [...]}`` or a plain list; ``["/"]`` when it is empty."""
    if isinstance(data, dict):
        if "pages" not in data:
            raise BadInput('expected {"pages": ["/", ...]} or a JSON list of paths: the object has no "pages"')
        data = data["pages"]
    if not isinstance(data, list):
        raise BadInput('expected {"pages": ["/", ...]} or a JSON list of paths')
    paths: list[str] = []
    for number, item in enumerate(data, start=1):
        if not isinstance(item, str) or not item.startswith("/"):
            raise BadInput(f"page {number} ({item!r}) must be a path starting with '/'")
        # One path per line of output, and one URL per path: no blank inside.
        if any(char.isspace() for char in item):
            raise BadInput(f"page {number} ({item!r}) must not hold a space or a line break (percent-encode it)")
        if item not in paths:
            paths.append(item)
    return paths or ["/"]


def summarize(data: Any) -> dict[str, int]:
    """Count the violating nodes by impact over one axe-core results object or a list of them."""
    results = [data] if isinstance(data, dict) else data
    if not isinstance(results, list):
        raise BadInput("expected axe-core results: an object with 'violations', or a list of them (one per page)")
    counts = {f"a11y_{impact}": 0 for impact in IMPACTS}
    for number, page in enumerate(results, start=1):
        if not isinstance(page, dict) or not isinstance(page.get("violations"), list):
            raise BadInput(f"page {number}: expected an axe-core results object with a 'violations' list")
        for violation in page["violations"]:
            if not isinstance(violation, dict):
                raise BadInput(f"page {number}: a violation must be an object")
            rule = violation.get("id")
            impact = violation.get("impact")
            if not isinstance(impact, str) or impact not in IMPACTS:
                raise BadInput(f"page {number}: rule {rule!r} has an unknown impact {impact!r} (expected one of: {', '.join(IMPACTS)})")
            nodes = violation.get("nodes")
            if not isinstance(nodes, list):
                raise BadInput(f"page {number}: rule {rule!r} has no 'nodes' list")
            counts[f"a11y_{impact}"] += len(nodes)
    counts["a11y_pages"] = len(results)
    return counts


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 2 or args[0] not in ("pages", "summarize"):
        print("usage: a11y.py pages FILE | a11y.py summarize FILE", file=sys.stderr)
        return 2
    command, path = args
    try:
        data = read_json(path)
        if command == "pages":
            print("\n".join(pages(data)))
        else:
            print(json.dumps(summarize(data)))
    except BadInput as exc:
        print(f"a11y.py {command}: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
