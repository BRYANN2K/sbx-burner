---
name: persona-walkthrough
category: ux
summary: Walk the product's journeys as each of its personas in a real browser; each friction is an info finding with its step, a quote and a screenshot.
risk: low
time: 30m
variants:
  linux: beta
  macos: planned
status: beta
licence: Apache-2.0
sources:
  - https://playwright.dev/python/docs/docker
  - https://playwright.dev/python/docs/library
  - https://playwright.dev/python/docs/locators
  - https://playwright.dev/python/docs/emulation
  - https://playwright.dev/python/docs/screenshots
  - https://playwright.dev/python/docs/api/class-browsertype#browser-type-connect-over-cdp
  - https://en.wikipedia.org/wiki/Cognitive_walkthrough
  - https://www.nngroup.com/articles/cognitive-walkthroughs/
---

# persona-walkthrough

The agent reads your PRODUCT.md, takes each persona it describes and walks
each journey of the MVP as that persona, in a real browser (Chromium,
through Playwright), against your app. It keeps to what the persona knows
and can do: her goal, her ease with screens, her device, her accessibility
needs, her patience, her language. For each walk it says whether the
persona finished, in how many steps, and where she hesitated, went wrong or
gave up.

**The persona is played by a model, not by a real user. Its findings inform
only.** A friction is a lead to look at, with the step, what the persona
would say and a screenshot so you can judge it yourself. It is never a
verdict, every finding has the severity `info`, and nothing should be
blocked on it. A walk without friction does not prove the journey is easy.

## When to use it

- Before a promotion to staging, to hear where the product's users could
  stumble on its journeys: a label a persona does not understand, a step
  that needs a skill she lacks.
- After a change to a journey, with a PRODUCT.md cut down to the personas
  and journeys you want walked.

It complements `qa/scenarios` (does the app do what the spec says) and
`qa/a11y` (does a page break an accessibility rule): this recipe asks
whether a given person gets to the end.

## What you get

- `report.md` and `report.json` in `runs/<timestamp>-persona-walkthrough-<xxxx>/`.
- `report.json` holds three counts under `metrics`: `walks` (persona and
  journey pairs walked), `walks_completed` (walks the persona finished) and
  `frictions`.
- One finding of severity `info` per friction, with the persona, the
  journey, the step, a short quote of what the persona would say and a
  screenshot of that moment.
- One hypothesis per walk that could not be played (the app down, a step
  the agent must not do on a remote app).
- The artifacts listed under "Evidence" below.

## What PRODUCT.md must hold

The recipe reads two things from the file given with `--prompt-file`:

- **Personas**: each level-3 heading `### Persona: <name>` (or
  `### Persona : <name>`), anywhere in the file, usually under `## Users`.
  Its section describes the persona: goal, digital ease, device,
  accessibility needs, patience, language.
- **Journeys**: every other level-3 heading under `## MVP`. Its section
  says what the user wants to get done.

```markdown
## Users

### Persona: Léa

- Goal: keep her family recipes in one place.
- Digital ease: low. She uses a phone for messages and photos only.
- Device: phone.
- Accessibility needs: none.
- Patience: low. She gives up when a screen does not answer her.
- Language: French; she reads simple English.

## MVP

### Write a note

- Goal: save a note with a title and a text.
```

A file without a persona or without a journey stops the run with a message
that names the missing heading. The agent walks every persona on every
journey it is given: the time grows with personas times journeys, so give
it a file with only the ones you want.

## Run

```console
# The user's project, started in the sandbox on localhost:8000.
$ python -m lab run ux/persona-walkthrough --target-app ./my-app \
    --app-cmd "python3 -m http.server 8000" --app-port 8000 \
    --prompt-file PRODUCT.md

# A branch (cloned on the host), stack detected by the runner.
$ python -m lab run ux/persona-walkthrough --target-app owner/my-app@my-branch \
    --prompt-file PRODUCT.md

# An authorized remote app: its host must be a target in scope.yaml.
$ python -m lab run ux/persona-walkthrough --scope scope.yaml \
    --target-url https://staging.example.com --prompt-file PRODUCT.md
```

Add `--dry-run` to print the plan and run nothing. A scope file is needed
only for `--target-url` (copy `scope.example.yaml`).

The personas walk `$LAB_TARGET_URL`, the user's app, from its first page.

### The helper

`tools/personas.py` (standard library only, Python 3.10+) is the
deterministic part. The agent uses it; you can too, for example to check
what the recipe will read from your PRODUCT.md before a run:

```console
$ python3 tools/personas.py list PRODUCT.md
{"personas": [{"name": "Léa", "text": "- Goal: keep her family recipes in one place.\n..."}], "journeys": [{"name": "Write a note", "text": "- Goal: save a note with a title and a text."}]}
$ python3 tools/personas.py summarize runs/<id>/evidence/artifacts/walks.json
{"walks": 1, "walks_completed": 0, "frictions": 1}
```

An item's `text` is its section, up to the next heading of level 3 or
higher. Both commands exit 2 with a message on stderr on bad input: `list`
on a file without a `### Persona: <name>` heading, without `## MVP` or
without a journey under it; `summarize` on a walk without `persona`,
`journey` or a boolean `completed`, or on a friction without its step,
quote and screenshot.

## Evidence

| Artifact | Content |
| --- | --- |
| `artifacts/PRODUCT.md` | The PRODUCT.md as given with `--prompt-file` |
| `artifacts/personas.json` | The personas and journeys read from it, by `personas.py list` |
| `artifacts/walks.json` | One entry per walk: `id`, `persona`, `journey`, `completed`, `steps`, `frictions` (`step`, `quote`, `screenshot`), `note` |
| `artifacts/W<n>-steps.txt` | The steps of walk `W<n>`, one line each, in the order taken |
| `artifacts/W<n>-S<k>.png` | What the persona saw after step `k` of walk `W<n>` (step 0 is the first page) |
| `artifacts/browser.py`, `artifacts/step.py` | The Playwright scripts that held the browser open and played each step |

## Safety

- The agent never edits the app. It only drives a browser against it.
- It walks the journeys against the target only, as a user would. It does
  not fuzz, attack or read the source to find its way.
- On a remote app it does not delete or change data it did not create
  during the walk; a journey that needs it is recorded as not walked.
- A model playing a persona can invent a friction. That is why each one
  carries its step, a quote and a screenshot, why its severity is always
  `info`, and why it informs only: read the screenshot before you act on it,
  and ask real users before you decide anything that matters.

## Variants

- Linux: Docker's Debian agent base with `kits/lab-tools`. The browser runs
  in the image `lab-playwright:1.49.1` on the sandbox's private Docker Engine:
  `mcr.microsoft.com/playwright/python:v1.49.1-noble` (the browsers) plus
  the `playwright` package 1.49.1 from PyPI. The image is large, about 2 GB:
  it is pulled and built once per sandbox, at install time, so the agent's step needs no network but the target. The
  base image is fixed by version, not yet by content hash: the install step
  warns about it and prints the digest to record in `tools/install.sh`.
- macOS: planned, through macsbx.

## Licences

| Tool | Licence | How it is used |
| --- | --- | --- |
| Playwright for Python 1.49.1 | Apache-2.0 | Container image `lab-playwright:1.49.1`, built at install time from `mcr.microsoft.com/playwright/python:v1.49.1-noble` (pulled) and the PyPI package `playwright==1.49.1` |
| Chromium (in the image) | BSD-3-Clause and others | Executed only, inside the image |
