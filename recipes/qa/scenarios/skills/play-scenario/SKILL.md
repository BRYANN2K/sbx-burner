---
name: play-scenario
description: Play one try scenario in a real browser with Playwright and record its evidence (steps, screenshot, console errors, failed requests, verdict). Use for each scenario of a qa/scenarios run, when asked to try, play or QA a scenario against LAB_TARGET_URL.
---

# Play one scenario

A scenario is one sentence a human would try by hand: "Open / and read hi.",
"Click Save: Saved shows.", "Failure path: an empty name is refused." You
turn it into a short Playwright script, run it in the pinned image, and
record what happened.

## Workflow

1. **Read the scenario and split it.** Write down, before any code, the
   actions (open, click, fill, press) and the expectations (a text shows, a
   field is refused, the URL changes). If you cannot name at least one
   expectation, the expectation is "the last action completes without an
   error page".

2. **Write the script** as `evidence/artifacts/S<n>.py`, from this one.
   Change only `SID` and the block between the two marks.

   ```python
   import json, os, sys
   from playwright.sync_api import sync_playwright, expect

   SID = "S1"
   BASE = os.environ["LAB_TARGET_URL"].rstrip("/")
   OUT = "/evidence/artifacts"
   steps, console_errors, failed_requests = [], [], []
   verdict, note = "pass", ""


   def step(text):
       steps.append(text)


   with sync_playwright() as p:
       browser = p.chromium.launch()
       context = browser.new_context()  # fresh: no cookies, no storage
       page = context.new_page()
       page.set_default_timeout(10_000)
       page.on("console", lambda m: console_errors.append(m.text) if m.type == "error" else None)
       page.on("pageerror", lambda e: console_errors.append(str(e)))
       page.on("requestfailed", lambda r: failed_requests.append({"method": r.method, "url": r.url, "error": r.failure}))
       page.on(
           "response",
           lambda r: failed_requests.append({"method": r.request.method, "url": r.url, "status": r.status}) if r.status >= 400 else None,
       )
       try:
           # --- the scenario, as written -------------------------------
           step("goto /")
           page.goto(BASE + "/")
           step('expect the text "hi"')
           expect(page.get_by_text("hi", exact=True)).to_be_visible()
           # -------------------------------------------------------------
       except AssertionError as exc:  # an expectation did not hold
           verdict, note = "fail", str(exc).splitlines()[0]
       except Exception as exc:  # the scenario could not be played
           verdict, note = "blocked", f"{type(exc).__name__}: {str(exc).splitlines()[0]}"
       shot = ""
       try:
           page.screenshot(path=f"{OUT}/{SID}.png", full_page=True)
           shot = f"artifacts/{SID}.png"
       except Exception:
           pass
       browser.close()

   with open(f"{OUT}/{SID}-browser.json", "w") as f:
       json.dump({"console_errors": console_errors, "failed_requests": failed_requests}, f, indent=2)
   json.dump({"id": SID, "verdict": verdict, "steps": steps, "screenshot": shot, "console_errors": console_errors, "note": note}, sys.stdout)
   ```

3. **Run it** in the pinned image, on the sandbox's Docker Engine. The
   network is the host's, so `localhost` is the app:

   ```bash
   docker run --rm --network host --ipc=host \
     -e LAB_TARGET_URL="$LAB_TARGET_URL" \
     -v "$PWD/evidence:/evidence" \
     mcr.microsoft.com/playwright/python:v1.49.1-noble \
     python3 /evidence/artifacts/S1.py > evidence/artifacts/S1-result.json
   ```

   Record the command and its exit code in `tools_run` (name `playwright`,
   version `1.49.1`).

4. **Read the result, then look at the screenshot.** The script proposes a
   verdict; you decide it:
   - `pass`: every expectation held, and the screenshot shows it.
   - `fail`: an expectation did not hold and the page was there. Say in
     `note` what was expected and what showed.
   - `blocked`: the page never loaded, a precondition is missing, or you
     cannot tell what the scenario asks. Say what is missing.

   A timeout on a locator is a `fail` only if the element should exist
   according to the scenario; if your selector was a guess, fix the selector
   and run again (three tries at most).

5. **Append the entry to `evidence/artifacts/scenarios.json`**: add the
   scenario text from `plan.txt` as `scenario`, keep the seven keys `id`,
   `scenario`, `verdict`, `steps`, `screenshot`, `console_errors`, `note`.

6. **After the last scenario**, count:

   ```bash
   python3 .lab/tools/scenarios.py summarize evidence/artifacts/scenarios.json
   ```

   Copy the four numbers into the evidence `metrics`.

## Choosing locators

Find elements the way a user does, in this order: role and name
(`page.get_by_role("button", name="Save")`), label
(`page.get_by_label("Name")`), placeholder, visible text
(`page.get_by_text("Saved")`). Use a CSS selector only when nothing else
identifies the element, and say so in the step.

Expectations use `expect(...)`, which waits and retries:
`to_be_visible()`, `to_have_text()`, `to_have_value()`, `to_have_url()`.
Never `time.sleep`.

## Failure-path scenarios

"An empty name is refused" expects the refusal. Do the action (submit with
the field empty), then expect what a refusal looks like: an error message
visible, the field marked invalid
(`page.get_by_label("Name").evaluate("e => !e.validity.valid")`), or the
page not moving on. The refusal showing is a `pass`. The app accepting the
empty name is a `fail`.

## Pitfalls

- **Editing the app to make a scenario play.** Never. A missing account or
  fixture is `blocked`, with what a human must prepare.
- **Reading the source to decide.** The verdict comes from the browser only.
- **Leaving the target.** Build every URL from `LAB_TARGET_URL`. A link to
  another site is a step you record, not a page you open.
- **Calling a console error a failure.** Record it. The verdict follows the
  scenario's expectation.
- **A screenshot of the wrong moment.** Take it right after the expectation
  that decides the verdict, before closing the page.
- **Sharing state between scenarios.** One fresh context per scenario,
  unless the scenario says it continues the previous one.
- **Playing on after the last scenario.** Stop: no exploration, no replay.
