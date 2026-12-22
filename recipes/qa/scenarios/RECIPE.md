---
name: scenarios
category: qa
summary: Play a spec's try scenarios in a real browser against the user's app; one verdict per scenario with steps, a screenshot and browser errors.
risk: low
time: 15m
variants:
  linux: beta
  macos: planned
status: beta
licence: Apache-2.0
sources:
  - https://playwright.dev/python/docs/docker
  - https://playwright.dev/python/docs/library
  - https://playwright.dev/python/docs/locators
  - https://playwright.dev/python/docs/screenshots
  - https://playwright.dev/python/docs/network
---

# scenarios

The agent plays each try scenario of a spec in a real browser (Chromium,
through Playwright), exactly as written and failure path included, against
the user's app. It returns one verdict per scenario: `pass`, `fail` or
`blocked` (it could not be played: a missing precondition, the app down).
Each verdict carries the steps taken, one screenshot, the console errors and
the failed requests, so a human can check it without replaying it.

## When to use it

- A pull request ships a UI change and its spec lists scenarios to try by hand.
- You want a first QA pass before a human tries only what the recipe could
  not settle.

## What you get

- `report.md` and `report.json` in `runs/<timestamp>-scenarios-<xxxx>/`.
- `report.md` shows `Scenarios: <p> passed, <f> failed, <b> blocked`;
  `report.json` holds the same counts under `metrics`.
- One finding per failed scenario, with its steps and screenshot as proof.
- One hypothesis per blocked scenario, with what was missing.
- The artifacts listed under "Evidence" below.

## Run

The scenarios come with `--prompt-file`: a Stip try block
(`{"command": "...", "scenarios": ["...", "..."]}`) or a JSON list of strings.

```console
# The user's project, started in the sandbox on localhost:8000.
$ python -m lab run qa/scenarios --target-app ./my-app \
    --app-cmd "python3 -m http.server 8000" --app-port 8000 \
    --prompt-file try.json

# A pull request's branch (cloned on the host), stack detected by the runner.
$ python -m lab run qa/scenarios --target-app owner/my-app@my-branch \
    --prompt-file try.json

# An authorized remote app: its host must be a target in scope.yaml.
$ python -m lab run qa/scenarios --scope scope.yaml \
    --target-url https://staging.example.com --prompt-file try.json
```

Add `--dry-run` to print the plan and run nothing. A scope file is needed
only for `--target-url` (copy `scope.example.yaml`).

The agent plays `$LAB_TARGET_URL`, the user's app.

### The helper

`tools/scenarios.py` (standard library only, Python 3.10+) is the
deterministic part. The agent uses it; you can too:

```console
$ python3 tools/scenarios.py plan try.json
S1. Open / and read hi.
S2. Click Save: Saved shows.
$ python3 tools/scenarios.py summarize runs/<id>/evidence/artifacts/scenarios.json
{"scenarios_total": 2, "scenarios_passed": 1, "scenarios_failed": 1, "scenarios_blocked": 0}
```

Both exit 2 with a message on stderr on bad input: `plan` on an empty list
or a file that is not JSON, `summarize` on an unknown verdict or a repeated id.

## Evidence

| Artifact | Content |
| --- | --- |
| `artifacts/try.json` | The scenarios as given with `--prompt-file` |
| `artifacts/plan.txt` | The numbered scenarios, `S<n>. <text>`, as played |
| `artifacts/scenarios.json` | One entry per scenario: `id`, `scenario`, `verdict`, `steps`, `screenshot`, `console_errors`, `note` |
| `artifacts/S<n>.png` | The screenshot taken at the end of scenario `S<n>` |
| `artifacts/S<n>-browser.json` | The console errors and failed requests seen during `S<n>` |
| `artifacts/S<n>.py` | The Playwright script that played `S<n>` |
| `artifacts/S<n>-result.json` | What that script printed: its steps and proposed verdict |

## Safety

- The agent never edits the app. It only drives a browser against it.
- It plays the scenarios as written, against the target only. It does not
  explore, fuzz or attack; a scenario that asks for a destructive step on a
  remote app is `blocked`, not played.
- A free-text scenario can be misread: check the steps and the screenshot
  of a `fail` before acting on it. A `fail` informs; it proves a bug only
  when it reproduces.

## Variants

- Linux: Docker's Debian agent base with `kits/lab-tools`. The browser runs
  in the image `lab-playwright:1.49.1` on the sandbox's private Docker Engine:
  `mcr.microsoft.com/playwright/python:v1.49.1-noble` (the browsers) plus
  the `playwright` package 1.49.1 from PyPI. The image is large, about 2 GB:
  it is pulled and built once per sandbox, at install time, so the agent's step needs no network but the target.
- macOS: planned, through macsbx.

## Licences

| Tool | Licence | How it is used |
| --- | --- | --- |
| Playwright for Python 1.49.1 | Apache-2.0 | Container image `lab-playwright:1.49.1`, built at install time from `mcr.microsoft.com/playwright/python:v1.49.1-noble` (pulled) and the PyPI package `playwright==1.49.1` |
| Chromium (in the image) | BSD-3-Clause and others | Executed only, inside the image |
