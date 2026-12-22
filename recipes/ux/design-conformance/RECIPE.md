---
name: design-conformance
category: ux
summary: Compare each built screen and its states to the capture in DESIGN.md, and report each colour in the source that is not a design token.
risk: low
time: 20m
variants:
  linux: beta
  macos: planned
status: beta
licence: Apache-2.0
sources:
  - https://playwright.dev/python/docs/screenshots
  - https://playwright.dev/python/docs/docker
  - https://playwright.dev/python/docs/library
  - https://playwright.dev/python/docs/mock
  - https://playwright.dev/python/docs/emulation
---

# design-conformance

The agent reads your DESIGN.md, opens each screen it lists in a real
browser (Chromium, through Playwright) against your app, takes a
screenshot of the screen and, when it can reach them, of its empty, loading
and error states, and puts each one next to the capture DESIGN.md names.
Then it scans the app's source for hex colours and reports each one that is
not a colour token of DESIGN.md.

It answers two questions that drift apart quietly: does the screen still
look like its capture, and is every colour in the code a token.

**A visual gap informs. A colour outside the tokens is a finding.** The
gaps are the reading of a model that looked at two images: each one carries
both images so you can judge it yourself, none is a finding, and nothing
should be blocked on one. A colour that is not a token is a fact found by a
deterministic scan, with its file and line: it is a finding of severity
`low`.

## When to use it

- Before a promotion to staging, to see whether the built screens match
  what the design says.
- After a change to a screen or to the tokens, with a DESIGN.md cut down to
  the screens you want compared.

It complements `ux/persona-walkthrough` (does a given person get to the
end) and `qa/a11y` (does a page break an accessibility rule).

## What you get

- `report.md` and `report.json` in `runs/<timestamp>-design-conformance-<xxxx>/`.
- `report.json` holds four counts under `metrics`: `screens` (screens of
  DESIGN.md), `screens_compared` (screens with both a capture and a
  screenshot), `gaps` and `off_token_colors`.
- `artifacts/screens.json`: one entry per screen, with the capture, the
  screenshot, each state and each visible gap with both images.
- One finding of severity `low` per colour that is not a token, with its
  file and line.
- One hypothesis per screen that could not be compared (no capture, a
  capture that is not in the project, a screen the agent could not open).
- The artifacts listed under "Evidence" below.

## What DESIGN.md must hold

The recipe reads two things from the file given with `--prompt-file`:

- **Colour tokens**: the hex values under `colors` in the frontmatter.
  Nested names are joined with dots (`text.primary`).
- **Screens**: each level-3 heading under `## Screens`. In its section, the
  first image is the capture, and the lines `- Empty:`, `- Loading:` and
  `- Error:` say what each state shows.

```markdown
---
colors:
  primary: "#1A73E8"
  text:
    primary: "#222"
  surface: "#ffffff"
---

## Screens

### Note list

![Note list](design/screens/note-list.png)

- Purpose: see the notes.
- Empty: No note yet. Write one.
- Loading: three grey lines.
- Error: Could not load. Retry.
```

The capture's path is relative to the project's root, the folder you give
with `--target-app`: the capture must be in it. A screen without a capture
still gets its screenshots, and is not compared. A line such as
`- Route: /notes` in a screen's section helps the agent find the screen;
without one it looks for it from the first page.

Quote the hex values (`"#222"`): to YAML an unquoted `#222` is a comment.
The helper reads it as a colour anyway.

## Run

```console
# The user's project, started in the sandbox on localhost:8000.
$ python -m lab run ux/design-conformance --target-app ./my-app \
    --app-cmd "python3 -m http.server 8000" --app-port 8000 \
    --prompt-file DESIGN.md

# A branch (cloned on the host), stack detected by the runner.
$ python -m lab run ux/design-conformance --target-app owner/my-app@my-branch \
    --prompt-file DESIGN.md

# An authorized remote app: its host must be a target in scope.yaml.
$ python -m lab run ux/design-conformance --scope scope.yaml \
    --target-url https://staging.example.com --prompt-file DESIGN.md
```

Add `--dry-run` to print the plan and run nothing. A scope file is needed
only for `--target-url` (copy `scope.example.yaml`).

With `--target-url` the agent has the app but not the project: it takes
the screenshots and checks the states against their lines, but it has no
capture to compare with and no source to scan. Use `--target-app` for the
whole check.

### The helper

`tools/design.py` (standard library only, Python 3.10+) is the
deterministic part. The agent uses it; you can too, for example to check
what the recipe will read from your DESIGN.md, or to scan your source
without a sandbox:

```console
$ python3 tools/design.py screens DESIGN.md
[{"name": "Note list", "capture": "design/screens/note-list.png", "states": {"empty": "No note yet. Write one.", "loading": "three grey lines.", "error": "Could not load. Retry."}}]
$ python3 tools/design.py tokens DESIGN.md
{"primary": "#1a73e8", "text.primary": "#222222", "surface": "#ffffff"}
$ python3 tools/design.py colors DESIGN.md ./my-app/src
[{"file": "app.css", "line": 4, "color": "#ff0000"}]
```

- `screens`: `capture` is `null` when the section has no image; a state is
  absent when its line is missing. A file without `## Screens` exits 2.
- `tokens`: hex values are lowercased and 3-digit hex is expanded to 6
  digits. A file without frontmatter, or without `colors`, prints `{}`.
  A token that is not `#rgb` or `#rrggbb` (an `rgb()` value, a name, a hex
  with alpha) is left out.
- `colors`: it reads the files with the extensions `.css`, `.scss`,
  `.html`, `.js`, `.jsx`, `.ts`, `.tsx`, `.vue` and `.svelte`, and skips
  `node_modules`, `dist`, `build` and the folders whose name starts with a
  dot. Paths are relative to the folder given. It exits 0 whatever it
  finds, and 2 when DESIGN.md cannot be read or the folder does not exist.

### What the colour scan does not see

- **Only `#rgb` and `#rrggbb`.** A colour written `rgb()`, `hsl()`, as a
  name (`red`) or as hex with alpha (`#rrggbbaa`) is not read: a clean scan
  does not prove every colour is a token.
- **It reads text, not CSS.** An id selector or an anchor that looks like a
  hex colour (`#add`, `#facade`) is listed too. The agent reads each line
  and keeps only the ones that use the value as a colour; the raw list
  stays in `artifacts/colors.json`.
- It does not check fonts, spacing or radii, and it does not diff pixels.

## Evidence

| Artifact | Content |
| --- | --- |
| `artifacts/DESIGN.md` | The DESIGN.md as given with `--prompt-file` |
| `artifacts/design-screens.json` | The screens read from it, by `design.py screens` |
| `artifacts/tokens.json` | Its colour tokens, by `design.py tokens` |
| `artifacts/screens.json` | One entry per screen: `id`, `name`, `url`, `design`, `built`, `states` (`expected`, `screenshot`, `shown`, `note`), `gaps` (`what`, `design`, `built`), `note` |
| `artifacts/S<n>-design.<ext>` | The capture of screen `S<n>`, copied from the project |
| `artifacts/S<n>-built.png` | The screenshot of the built screen |
| `artifacts/S<n>-empty.png`, `S<n>-loading.png`, `S<n>-error.png` | The screenshot of each state the agent could reach |
| `artifacts/colors.json` | The colours outside the tokens, by `design.py colors`, unchanged |
| `artifacts/shoot.py` | The Playwright script that took the screenshots |

## Safety

- The agent never edits the app: not its files, not its process, not its
  data. It opens pages and takes screenshots.
- To show a loading or an error state it holds or fails the app's own
  requests inside its browser only (Playwright request routing). Nothing
  is sent to the app that a user's browser would not send.
- It reads the copied source to scan it for colours and to find a screen's
  address. It runs none of it.
- A capture is read only from inside the project folder: a path that
  leaves it, or a URL, is not opened.
- A model comparing two images can be wrong, in both directions. That is
  why each gap carries both images and informs only: look at them before
  you act on one.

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
