---
name: axe-playwright
description: Run axe-core through Playwright on a list of pages, walk each page with Tab and Shift+Tab, and record the evidence (axe.json, screenshots, keyboard pass, counts by impact). Use for a qa/a11y run, when asked to check accessibility, a11y, WCAG, axe violations or keyboard focus against LAB_TARGET_URL.
---

# Check pages with axe-core and the keyboard

axe-core is a JavaScript rule engine: once it is loaded in a page,
`axe.run()` returns the rules the page breaks, each with an `impact` and the
elements (`nodes`) that break it. Playwright only opens the page and loads
it. `.lab/tools/check_pages.py` does both for every page, then presses Tab
and Shift+Tab through it. You run it, read what it wrote, and write the
evidence.

## Workflow

1. **List the pages.** Copy the JSON from TASK.md, then:

   ```bash
   mkdir -p evidence/artifacts
   python3 .lab/tools/a11y.py pages evidence/artifacts/pages.json > evidence/artifacts/pages.txt
   ```

   One path per line; line `n` is page `P<n>`. An empty list gives `/`.

2. **Run the check** in the Playwright image, on the sandbox's Docker Engine.
   The network is the host's, so `localhost` is the app:

   ```bash
   docker run --rm --network host --ipc=host \
     -e LAB_TARGET_URL="$LAB_TARGET_URL" \
     -v "$PWD/evidence:/evidence" \
     -v "$PWD/.lab/tools:/lab-tools:ro" \
     mcr.microsoft.com/playwright/python:v1.49.1-noble \
     python3 /lab-tools/check_pages.py /evidence/artifacts/pages.txt
   ```

   It prints `run.json`. Record the command and its exit code in
   `tools_run`, once as `playwright` (version `1.49.1`) and once as
   `axe-core` (version `4.10.2`, the `axe_version` of `run.json`).

3. **Count.**

   ```bash
   python3 .lab/tools/a11y.py summarize evidence/artifacts/axe.json
   ```

   Copy the five numbers into the evidence `metrics`, unchanged. They count
   elements: one rule broken by three elements is 3.

4. **Write one finding per page and per critical or serious rule.** The
   `n`-th object of `axe.json` is the `n`-th *checked* page of `run.json`
   (its `url` says which). For each of its `violations` whose `impact` is
   `critical` or `serious`, take `id`, `impact`, `help`, `helpUrl`, and from
   each node `target` (the selector) and `failureSummary`. The screenshot is
   in `run.json` under `finding_screenshots`. Open it before you write the
   finding: it shows the first element, or the whole page when the element
   could not be shot alone.

5. **Read the keyboard pass**, `keyboard.json`, one object per checked page:

   | Key | Meaning |
   | --- | --- |
   | `tab_order`, `shift_tab_order` | the controls that took the focus, in order |
   | `unreachable` | visible, enabled controls that never took the focus |
   | `no_visible_focus` | controls whose look did not change when focused |
   | `trap` | the control the focus could not leave, or `null` |
   | `only_with_tab`, `only_with_shift_tab` | controls reached in one direction only |

   The pass is a heuristic, so look before you write a hypothesis:
   - `no_visible_focus`: open its `P<n>-focus-<k>.png`. If you can see a
     ring, an underline or a colour change on the control, drop it.
   - `unreachable`: a tab, menu item or option inside a widget that moves
     with the arrow keys is fine when the widget itself is in `tab_order`;
     drop it. A `div` or `span` with a click handler and no `tabindex` is a
     real one.
   - `trap`: keep it; say which controls come after it in the page.

## How axe-core is loaded

`check_pages.py` reads `.lab/tools/axe.min.js` (axe-core 4.10.2, put there
by the installer) and evaluates it in the page and its frames:

```python
page.goto(base + path, wait_until="load")
page.evaluate(axe_source)  # through DevTools: a Content-Security-Policy does not block it
results = page.evaluate(
    "options => axe.run(document, options)",
    {
        "runOnly": {"type": "tag", "values": ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"]},
        "resultTypes": ["violations", "incomplete"],
    },
)
```

The tags select the rules for WCAG 2.0, 2.1 and 2.2 at levels A and AA.
axe-core has no `wcag22a` tag. Best-practice rules are left out on purpose.

If the script fails for a reason of its own (not the app), copy it to
`evidence/artifacts/check_pages.py`, fix the copy, run the copy the same
way, and say what you changed in the summary. Keep the tags, the axe-core
file and the read-only behaviour.

## Pitfalls

- **Editing `axe.json`.** It is the raw output; the counts and the findings
  come from it. Never trim or correct it.
- **Counting rules.** The metrics count elements (`nodes`), per impact.
- **Reporting moderate or minor violations.** They are in the counts only.
- **Reporting `incomplete`.** axe-core could not decide; it is not a violation.
- **Calling a clean run conformant.** Rules see about a third of WCAG
  issues. Write "no violation found by axe-core", never "accessible".
- **Checking more pages.** Only the listed paths, under `LAB_TARGET_URL`.
- **Interacting.** No click, no typing, no login: open, read, Tab.
- **Running twice to compare.** One run. A page that is still loading gives
  what it gives; say so if `run.json` shows an error.
