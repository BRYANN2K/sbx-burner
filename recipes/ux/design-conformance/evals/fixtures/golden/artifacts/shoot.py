import json
import os
import sys

from playwright.sync_api import sync_playwright

OUT = sys.argv[1]  # for example S1-built.png
STATE = sys.argv[2] if len(sys.argv) > 2 else "built"  # built, empty, loading or error
PATH = os.environ.get("SHOT_PATH", "/")  # the screen's address on the app
# The requests that bring the screen its data: a glob, for example "**/api/notes*".
REQUESTS = os.environ.get("SHOT_REQUESTS", "")
# What the app's API answers when there is nothing: "[]", '{"items": []}', ...
EMPTY_BODY = os.environ.get("SHOT_EMPTY_BODY", "[]")
width, height = (int(n) for n in os.environ.get("SHOT_VIEWPORT", "1280x800").split("x"))


def empty(route):
    route.fulfill(status=200, content_type="application/json", body=EMPTY_BODY)


def loading(route):
    pass  # never answered: the screen stays as it is while it waits


def error(route):
    route.fulfill(status=500, content_type="application/json", body='{"error": "forced by design-conformance"}')


with sync_playwright() as p:
    browser = p.chromium.launch()
    page = browser.new_page(viewport={"width": width, "height": height})
    page.set_default_timeout(10_000)
    if STATE != "built" and REQUESTS:
        page.route(REQUESTS, {"empty": empty, "loading": loading, "error": error}[STATE])
    problem = ""
    try:
        # A held request never ends: do not wait for the whole page then.
        page.goto(os.environ["LAB_TARGET_URL"].rstrip("/") + PATH, wait_until="domcontentloaded" if STATE == "loading" else "load")
        # --- the clicks that lead to the screen, when it has no address of its own ---
        # page.get_by_role("link", name="Notes").click()
        # -----------------------------------------------------------------------------
        page.wait_for_timeout(1500)  # let the screen settle: fonts, a spinner appearing
    except Exception as exc:
        problem = f"{type(exc).__name__}: {str(exc).splitlines()[0]}"
    page.screenshot(path=f"/evidence/artifacts/{OUT}", animations="disabled")
    seen = {"url": page.url, "title": page.title(), "state": STATE, "problem": problem, "text": page.locator("body").inner_text()[:2000]}
    json.dump(seen, sys.stdout, ensure_ascii=False, indent=2)
    browser.close()
