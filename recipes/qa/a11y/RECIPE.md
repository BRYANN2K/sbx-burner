---
name: a11y
category: qa
summary: Check the pages of the user's app with axe-core (WCAG 2.2 A and AA) and a keyboard pass; one finding per critical or serious violation.
risk: low
time: 15m
variants:
  linux: beta
  macos: planned
status: beta
licence: Apache-2.0
sources:
  - https://github.com/dequelabs/axe-core/blob/develop/doc/rule-descriptions.md
  - https://github.com/dequelabs/axe-core/blob/develop/doc/API.md
  - https://www.w3.org/TR/WCAG22/
  - https://www.w3.org/WAI/WCAG22/Understanding/keyboard.html
  - https://www.w3.org/WAI/WCAG22/Understanding/focus-visible.html
  - https://playwright.dev/python/docs/docker
---

# a11y

The agent opens each page you list in a real browser (Chromium, through
Playwright), runs axe-core on it with the WCAG 2.2 A and AA tags, then walks
the page with Tab and Shift+Tab. Each critical or serious violation is a
finding with its rule id, its selector, its impact and a screenshot;
moderate and minor ones are counted. Controls the keyboard cannot reach, or
that show no focus, are listed for a human to check.

## When to use it

- Before a promotion or a release, to get a repeatable accessibility line:
  how many critical and serious violations, on which elements.
- After a UI change, on the pages it touched.

## What you get

- `report.md` and `report.json` in `runs/<timestamp>-a11y-<xxxx>/`.
- `report.json` holds the counts under `metrics`: `a11y_critical`,
  `a11y_serious`, `a11y_moderate`, `a11y_minor` (violating elements, not
  rules) and `a11y_pages` (pages checked).
- One finding per page and per critical or serious rule, with every
  selector and a screenshot of the first element.
- One hypothesis per control the keyboard pass noted, and per page that
  could not be opened.
- The artifacts listed under "Evidence" below.

## Run

The pages come with `--prompt-file`: a JSON object `{"pages": ["/", "/settings"]}`
or a JSON list of paths. Each path starts with `/`. Without the file, the
agent checks `/` only.

```console
# The user's project, started in the sandbox on localhost:8000.
$ python -m lab run qa/a11y --target-app ./my-app \
    --app-cmd "python3 -m http.server 8000" --app-port 8000 \
    --prompt-file pages.json

# A pull request's branch (cloned on the host), stack detected by the runner.
$ python -m lab run qa/a11y --target-app owner/my-app@my-branch \
    --prompt-file pages.json

# An authorized remote app: its host must be a target in scope.yaml.
$ python -m lab run qa/a11y --scope scope.yaml \
    --target-url https://staging.example.com --prompt-file pages.json
```

Add `--dry-run` to print the plan and run nothing. A scope file is needed
only for `--target-url` (copy `scope.example.yaml`).

The agent checks `$LAB_TARGET_URL`, the user's app.

### The helper

`tools/a11y.py` (standard library only, Python 3.10+) is the deterministic
part. The agent uses it; you can too:

```console
$ python3 tools/a11y.py pages pages.json
/
/settings
$ python3 tools/a11y.py summarize runs/<id>/evidence/artifacts/axe.json
{"a11y_critical": 0, "a11y_serious": 1, "a11y_moderate": 0, "a11y_minor": 1, "a11y_pages": 1}
```

`pages` prints `/` for an empty list. `summarize` reads one axe-core results
object or a list of them (one per page) and counts elements, not rules.
Both exit 2 with a message on stderr on bad input: `pages` on a path that
does not start with `/` or a file that is not JSON, `summarize` on an impact
that is not `critical`, `serious`, `moderate` or `minor`.

`tools/check_pages.py` is the browser part. It runs inside the Playwright
image only (it needs Playwright): it opens the pages, loads axe-core, takes
the screenshots and does the keyboard pass.

## Evidence

| Artifact | Content |
| --- | --- |
| `artifacts/pages.json` | The pages as given with `--prompt-file` |
| `artifacts/pages.txt` | One path per line, as checked; line `n` is page `P<n>` |
| `artifacts/axe.json` | A list with axe-core's raw results object of each checked page |
| `artifacts/keyboard.json` | Per page: the Tab and Shift+Tab order, the controls not reached, the controls with no visible focus, a focus trap |
| `artifacts/run.json` | Per page: its URL, its status (`checked`, `unreachable`, `off_target`, `error`) and its screenshots |
| `artifacts/P<n>.png` | The full page `P<n>` |
| `artifacts/P<n>-<rule>.png` | The first element that breaks `<rule>` on page `P<n>` |
| `artifacts/P<n>-focus-<k>.png` | The viewport while a control with no visible focus has the focus |

## Limits

- axe-core finds only what a rule can see, about a third of WCAG issues. A
  run with no violation is not a conformance claim. The keyboard pass adds
  what a script can check: reachability and a visible focus.
- The keyboard pass is a heuristic. It reads the tab order and compares
  each control's style with and without the focus; it does not press Enter,
  open menus or use the arrow keys. Its notes are hypotheses, not findings.
- Pages are checked as loaded, signed out, at 1280 by 720, in Chromium. A
  page behind a login is checked as the login page it redirects to.
- No screen-reader output, no manual WCAG audit, and no colour contrast
  beyond axe-core's own rule.
- The tools are fixed by version, not yet by content. `tools/install.sh`
  pulls the Playwright base image by its tag, adds the `playwright` package
  by its version on PyPI, and checks the axe-core tarball
  against the sha512 the npm registry serves for it: that catches a corrupt
  download, not a substituted package or a moved tag. The script has a slot
  for the image digest (`PLAYWRIGHT_DIGEST`) and one for the tarball's
  sha512 (`AXE_SHA512`); both are empty, each install warns about it and
  prints the values it saw. Record them, checked against a second source,
  before relying on the recipe for a promotion.
- `check_pages.py` has not been played against a live browser in this
  repository's tests, which never start one: the first real run is its test.

## Safety

- The agent never edits the app. It opens pages, reads them and presses Tab.
  It does not click, type, submit a form or log in.
- It checks the listed pages only, under the target. It does not crawl.
- A violation informs; check the screenshot and the selector before acting
  on it.

## Variants

- Linux: Docker's Debian agent base with `kits/lab-tools`. The browser runs
  in the image `lab-playwright:1.49.1` on the sandbox's private Docker Engine:
  `mcr.microsoft.com/playwright/python:v1.49.1-noble` (the browsers) plus
  the `playwright` package 1.49.1 from PyPI. The image is large, about 2 GB:
  it is pulled and built once per sandbox, at install time, with axe-core
  4.10.2, so the agent's step needs no network but the target.
- macOS: planned, through macsbx.

## Licences

| Tool | Licence | How it is used |
| --- | --- | --- |
| Playwright for Python 1.49.1 | Apache-2.0 | Container image `lab-playwright:1.49.1`, built at install time from `mcr.microsoft.com/playwright/python:v1.49.1-noble` (pulled by tag) and the PyPI package `playwright==1.49.1` (see Limits) |
| Chromium (in the image) | BSD-3-Clause and others | Executed only, inside the image |
| axe-core 4.10.2 | MPL-2.0 | `axe.min.js` from the npm tarball, downloaded at install time and checked against the sha512 the registry publishes (see Limits); loaded unmodified into the page, never vendored |
