#!/usr/bin/env python3
"""Run axe-core and a keyboard pass on each page, inside the pinned Playwright image.

    check_pages.py PAGES_TXT

PAGES_TXT holds one path per line (what `a11y.py pages` prints). Each page is
opened under $LAB_TARGET_URL in a fresh Chromium context. Written to
$LAB_A11Y_OUT (default /evidence/artifacts):

    axe.json            a list with axe-core's results object of each checked page
    keyboard.json       a list with the Tab / Shift+Tab pass of each checked page
    run.json            one entry per page: id, path, url, status, screenshots
    P<n>.png            the full page
    P<n>-<rule>.png     the first element of each critical or serious violation
    P<n>-focus-<k>.png  the viewport while a control without a visible focus has it

This script needs Playwright (it is in the image); it is not the standard-library
helper, that is a11y.py. It only reads the pages: it never submits a form,
clicks or writes to the app. Exit 0 when the run finished (a page that could
not be opened is in run.json), 2 on bad setup.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from urllib.parse import urlsplit

AXE_JS = Path(os.environ.get("LAB_AXE_JS", "/lab-tools/axe.min.js"))
OUT = Path(os.environ.get("LAB_A11Y_OUT", "/evidence/artifacts"))
# WCAG 2.0, 2.1 and 2.2, levels A and AA. axe-core tags the 2.2 rules it has
# `wcag22aa`; it ships no rule tagged `wcag22a`.
TAGS = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"]
AXE_OPTIONS = {"runOnly": {"type": "tag", "values": TAGS}, "resultTypes": ["violations", "incomplete"]}
KEPT_IMPACTS = ("critical", "serious")
# Tab presses that leave the focus where it was before the walk gives up.
STUCK = 3
MAX_PRESSES = 400
MAX_FOCUS_SHOTS = 5

# Installed in the page as window.__labA11y: the controls a keyboard user
# should reach, and what has the focus now. It reads the DOM and never
# changes it (blur() aside, so that no control starts with the focus).
KEYBOARD_JS = r"""
(() => {
  const SELECTOR = [
    "a[href]", "area[href]", "button", 'input:not([type="hidden"])', "select", "textarea",
    "summary", "audio[controls]", "video[controls]",
    '[contenteditable]:not([contenteditable="false"])', "[tabindex]", "[onclick]",
    '[role="button"]', '[role="link"]', '[role="checkbox"]', '[role="switch"]',
    '[role="textbox"]', '[role="searchbox"]', '[role="combobox"]', '[role="slider"]',
  ].join(",");
  const STYLE = [
    "outlineStyle", "outlineWidth", "outlineColor", "outlineOffset", "boxShadow",
    "backgroundColor", "color", "textDecorationLine",
    "borderTopColor", "borderRightColor", "borderBottomColor", "borderLeftColor",
    "borderTopWidth", "borderRightWidth", "borderBottomWidth", "borderLeftWidth",
  ];
  const unique = (el) => {
    if (!el.id) return false;
    try {
      return el.getRootNode().querySelectorAll("#" + CSS.escape(el.id)).length === 1;
    } catch (e) {
      return false;
    }
  };
  const css = (el) => {
    if (!el || el.nodeType !== 1) return "";
    const parts = [];
    let node = el;
    while (node && node.nodeType === 1 && node !== node.ownerDocument.documentElement) {
      if (unique(node)) {
        parts.unshift("#" + CSS.escape(node.id));
        break;
      }
      let part = node.localName;
      const parent = node.parentElement;
      if (parent) {
        const same = Array.from(parent.children).filter((c) => c.localName === node.localName);
        if (same.length > 1) part += ":nth-of-type(" + (same.indexOf(node) + 1) + ")";
      }
      parts.unshift(part);
      node = parent;
    }
    return parts.join(" > ") || el.localName;
  };
  const style = (el) => {
    const cs = getComputedStyle(el);
    return STYLE.map((p) => cs[p]).join("|");
  };
  const label = (el) => {
    const labelled = el.labels && el.labels[0] ? el.labels[0].innerText : "";
    const text = el.getAttribute("aria-label") || labelled || el.innerText
      || el.getAttribute("placeholder") || el.getAttribute("title") || el.getAttribute("alt") || "";
    return text.trim().replace(/\s+/g, " ").slice(0, 80);
  };
  const visible = (el) => {
    if (el.closest("[inert]")) return false;
    if (el.getClientRects().length === 0) return false;
    return getComputedStyle(el).visibility === "visible";
  };
  const expected = (el) => {
    if (el.matches(":disabled") || el.getAttribute("aria-disabled") === "true") return false;
    const tabindex = el.getAttribute("tabindex");
    return tabindex === null || !(parseInt(tabindex, 10) < 0);
  };
  const group = (el) => {
    if (el.localName !== "input" || el.type !== "radio" || !el.name) return "";
    return "radio:" + (el.form ? css(el.form) : "") + ":" + el.name;
  };
  const describe = (el) => ({
    selector: css(el), tag: el.localName, role: el.getAttribute("role") || "", name: label(el),
  });

  if (document.activeElement && document.activeElement !== document.body) document.activeElement.blur();
  const candidates = Array.from(document.querySelectorAll(SELECTOR)).filter((el) => visible(el) && expected(el));
  const base = new Map();
  for (const el of candidates) {
    base.set(el, style(el));
    if (el.parentElement && !base.has(el.parentElement)) base.set(el.parentElement, style(el.parentElement));
  }

  const read = () => {
    const top = document.activeElement;
    if (!top || top === document.body || top === document.documentElement) {
      return { key: "", index: -1, focus_visible: true, opaque: false };
    }
    const chain = [css(top)];
    let deep = top;
    let opaque = false;
    for (let depth = 0; depth < 10; depth += 1) {
      let next = null;
      if (deep.shadowRoot && deep.shadowRoot.activeElement) {
        next = deep.shadowRoot.activeElement;
      } else if (deep.localName === "iframe" || deep.localName === "frame") {
        let doc = null;
        try {
          doc = deep.contentDocument;
        } catch (e) {
          doc = null;
        }
        if (!doc) opaque = true;
        else if (doc.activeElement && doc.activeElement !== doc.body) next = doc.activeElement;
      }
      if (!next) break;
      deep = next;
      chain.push(css(deep));
    }
    const cs = deep.ownerDocument.defaultView.getComputedStyle(deep);
    const outline = cs.outlineStyle !== "none" && parseFloat(cs.outlineWidth) > 0
      && !/^transparent$|,\s*0\)$/.test(cs.outlineColor);
    let changed = false;
    for (const el of [deep, deep.parentElement]) {
      if (el && base.has(el) && base.get(el) !== style(el)) changed = true;
    }
    return {
      ...describe(deep), selector: chain[0], key: chain.join(" >>> "), index: candidates.indexOf(top),
      focus_visible: opaque || outline || changed, opaque,
    };
  };

  window.__labA11y = {
    candidates: () => candidates.map((el, index) => ({ index, ...describe(el), group: group(el) })),
    // The style is read a moment after the key press, so that a focus style
    // that fades in has started to show.
    active: () => new Promise((resolve) => setTimeout(() => resolve(read()), 40)),
  };
})();
"""


def same_site(url: str, base: str) -> bool:
    """True when `url` is still on the target (same scheme, host and port)."""
    one, two = urlsplit(url), urlsplit(base)
    return (one.scheme, one.hostname, one.port) == (two.scheme, two.hostname, two.port)


def walk(page, key: str, limit: int, shots: list[str], shot_prefix: str) -> tuple[list[dict], str]:
    """Press `key` until the focus comes back to a control already seen. Returns the stops and why it ended."""
    order: list[dict] = []
    seen: set[str] = set()
    previous, repeats = None, 0
    for _ in range(limit):
        page.keyboard.press(key)
        info = page.evaluate("() => window.__labA11y.active()")
        if info["key"] == previous:
            repeats += 1
            if repeats >= STUCK and not info["opaque"]:
                return order, "stuck"
            continue
        previous, repeats = info["key"], 0
        if not info["key"]:
            continue  # the focus is on the page itself: the next press goes on
        if info["key"] in seen:
            return order, "cycle"
        seen.add(info["key"])
        if not info["focus_visible"] and shot_prefix and len(shots) < MAX_FOCUS_SHOTS:
            name = f"{shot_prefix}-focus-{len(shots) + 1}.png"
            try:
                page.screenshot(path=str(OUT / name))
                shots.append(f"artifacts/{name}")
                info["screenshot"] = f"artifacts/{name}"
            except Exception as exc:  # noqa: BLE001 - a screenshot never stops the pass
                info["screenshot_error"] = str(exc).splitlines()[0]
        order.append(info)
    return order, "limit"


def keyboard_pass(page, pid: str) -> dict:
    page.evaluate(KEYBOARD_JS)
    candidates = page.evaluate("() => window.__labA11y.candidates()")
    limit = min(MAX_PRESSES, 2 * len(candidates) + 20)
    shots: list[str] = []
    forward, forward_end = walk(page, "Tab", limit, shots, pid)
    backward, backward_end = walk(page, "Shift+Tab", limit, shots, "")
    reached = {step["index"] for step in forward + backward if step["index"] >= 0}
    reached_groups = {candidates[i]["group"] for i in reached if candidates[i]["group"]}
    unreachable = [c for c in candidates if c["index"] not in reached and c["group"] not in reached_groups]
    forward_keys = {step["key"] for step in forward}
    backward_keys = {step["key"] for step in backward}
    trap = None
    if forward_end == "stuck" and unreachable and forward:
        trap = forward[-1]["selector"]
    return {
        "controls": len(candidates),
        "tab_order": [step["key"] for step in forward],
        "shift_tab_order": [step["key"] for step in backward],
        "tab_end": forward_end,
        "shift_tab_end": backward_end,
        "unreachable": [{k: c[k] for k in ("selector", "tag", "role", "name")} for c in unreachable],
        "no_visible_focus": [
            {k: step.get(k, "") for k in ("selector", "tag", "role", "name", "screenshot")} for step in forward if not step["focus_visible"]
        ],
        "only_with_tab": sorted(forward_keys - backward_keys),
        "only_with_shift_tab": sorted(backward_keys - forward_keys),
        "trap": trap,
    }


def element_shot(page, target: list, path: Path) -> bool:
    """Screenshot the node axe-core points at; False when it is in a frame or shadow root, or cannot be shot."""
    if len(target) != 1 or not isinstance(target[0], str):
        return False
    try:
        page.locator(target[0]).first.screenshot(path=str(path), timeout=5_000)
    except Exception:  # noqa: BLE001 - hidden or zero-size nodes fall back to the page screenshot
        return False
    return True


def check_page(browser, base: str, pid: str, path: str, axe_source: str) -> tuple[dict, dict | None, dict | None]:
    entry: dict = {"id": pid, "path": path, "url": base + path, "status": "checked", "screenshot": "", "finding_screenshots": {}}
    context = browser.new_context()  # fresh: no cookies, no storage
    page = context.new_page()
    page.set_default_timeout(15_000)
    try:
        response = page.goto(base + path, wait_until="load")
        try:
            page.wait_for_load_state("networkidle", timeout=5_000)
        except Exception:  # noqa: BLE001, S110 - a page that keeps polling is checked as it is
            pass
        entry["final_url"] = page.url
        entry["http_status"] = response.status if response else None
        entry["title"] = page.title()
        if not same_site(page.url, base):
            entry["status"] = "off_target"
            return entry, None, None
        if response is not None and response.status >= 400:
            entry["status"] = "unreachable"
            return entry, None, None
        page.screenshot(path=str(OUT / f"{pid}.png"), full_page=True)
        entry["screenshot"] = f"artifacts/{pid}.png"

        # Evaluated through the DevTools protocol, so a Content-Security-Policy
        # does not block it. Same-site frames get axe-core too.
        for frame in page.frames:
            try:
                frame.evaluate(axe_source)
            except Exception:  # noqa: BLE001, S110 - a frame that refuses is reported by axe-core as frame-tested
                pass
        results = page.evaluate("options => axe.run(document, options)", AXE_OPTIONS)
        entry["axe_version"] = results.get("testEngine", {}).get("version", "")
        for violation in results.get("violations", []):
            if violation.get("impact") not in KEPT_IMPACTS or not violation.get("nodes"):
                continue
            name = f"{pid}-{violation['id']}.png"
            if not element_shot(page, violation["nodes"][0].get("target") or [], OUT / name):
                (OUT / name).write_bytes((OUT / f"{pid}.png").read_bytes())
            entry["finding_screenshots"][violation["id"]] = f"artifacts/{name}"

        keyboard = {"id": pid, "path": path, "url": page.url, **keyboard_pass(page, pid)}
        return entry, results, keyboard
    except Exception as exc:  # noqa: BLE001 - the page could not be opened or checked: say so and go on
        entry["status"] = "unreachable" if not entry["screenshot"] else "error"
        entry["error"] = f"{type(exc).__name__}: {str(exc).splitlines()[0]}"
        return entry, None, None
    finally:
        context.close()


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    base = os.environ.get("LAB_TARGET_URL", "").rstrip("/")
    if len(args) != 1:
        print("usage: check_pages.py PAGES_TXT", file=sys.stderr)
        return 2
    if not base:
        print("check_pages.py: LAB_TARGET_URL is not set", file=sys.stderr)
        return 2
    try:
        paths = [line.strip() for line in Path(args[0]).read_text(encoding="utf-8").splitlines() if line.strip()]
        axe_source = AXE_JS.read_text(encoding="utf-8")
    except OSError as exc:
        print(f"check_pages.py: cannot read {exc.filename} ({exc.strerror})", file=sys.stderr)
        return 2
    if not paths or any(not path.startswith("/") for path in paths):
        print("check_pages.py: PAGES_TXT must hold one path per line, each starting with '/'", file=sys.stderr)
        return 2

    from playwright.sync_api import sync_playwright  # in the image only

    OUT.mkdir(parents=True, exist_ok=True)
    run, axe, keyboard = [], [], []
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        for number, path in enumerate(paths, start=1):
            entry, results, keys = check_page(browser, base, f"P{number}", path, axe_source)
            run.append(entry)
            if results is not None:
                axe.append(results)
                keyboard.append(keys)
        browser.close()
    for name, data in (("axe.json", axe), ("keyboard.json", keyboard), ("run.json", run)):
        (OUT / name).write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    json.dump(run, sys.stdout, indent=2)
    print()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
