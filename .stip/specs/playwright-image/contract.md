# playwright-image: browser recipes build a Playwright image with the package

## Why
The first real run of `qa/scenarios` (2026-12-20, sbx signed in, policy deny-all, colima) stopped at its tools step: `ModuleNotFoundError: No module named 'playwright'`. The pinned image `mcr.microsoft.com/playwright/python:v1.49.1-noble` carries the browsers (`/ms-playwright`) and Python 3.12, but not the `playwright` package. A derived image fixes it: `pip install --no-cache-dir --break-system-packages playwright==1.49.1` on top of it, then `chromium.launch()` prints `playwright 1.49.1 chromium 131.0.6778.33` (checked by hand with colima). The browser recipes built after it copy the same pattern (`qa/a11y`, `ux/persona-walkthrough`, `ux/design-conformance`). Until this is fixed, none of them can play a scenario for real.

## Scope
- `kits/lab-tools/lab-install.sh` gains `lab_playwright_image VERSION`:
  - it builds, on the sandbox's Docker Engine, the image `lab-playwright:<VERSION>` from `mcr.microsoft.com/playwright/python:v<VERSION>-noble`, with one added layer `RUN pip install --no-cache-dir --break-system-packages playwright==<VERSION>`. The Dockerfile goes on stdin, so the build has no context.
  - it then checks that the package is at VERSION and that chromium launches (`docker run --rm --ipc=host lab-playwright:<VERSION> python3 -c ...`), and fails the install otherwise;
  - it records the tool with `lab_record playwright <VERSION> Apache-2.0`, and prints the tag `lab-playwright:<VERSION>` on stdout.
  - It reuses the image when that tag already exists.
- Every recipe whose `tools/install.sh` uses Playwright (today `qa/scenarios`, `qa/a11y`, `ux/persona-walkthrough`, `ux/design-conformance`) calls `lab_playwright_image` instead of pulling and checking the mcr image itself.
- Its AGENTS.md and skills run the derived tag `lab-playwright:<version>` and never the mcr image directly.
- The `install_allow` of those recipes adds `pypi.org:443` and `files.pythonhosted.org:443`, with a comment saying they serve the pinned Playwright package. They stay install-only.
- docs/writing-a-recipe.md tells a recipe that needs a browser to call `lab_playwright_image` and use the tag it prints.
- The recipes' evals and fixtures still pass; `scripts/check.sh` (shellcheck included) passes.

## Out of scope
- Pinning the base image by digest (the existing TODO stays).
- Moving the browsers out of Docker, or another browser engine.
- Other recipes.

## Acceptance criteria (EARS)
- AC-1: When an installer calls `lab_playwright_image 1.49.1`, the system shall build `lab-playwright:1.49.1` from `mcr.microsoft.com/playwright/python:v1.49.1-noble` with `pip install` of `playwright==1.49.1`, run a launch check on that tag, record `playwright 1.49.1`, and print `lab-playwright:1.49.1`.
- AC-2: When the tag `lab-playwright:1.49.1` already exists, the system shall not build it again.
- AC-3: If the build or the launch check fails, then `lab_playwright_image` shall exit non-zero.
- AC-4: When a recipe's `tools/install.sh` uses Playwright, it shall call `lab_playwright_image`. Its AGENTS.md and skills shall name `lab-playwright:` and never run `mcr.microsoft.com/playwright` directly. Its `install_allow` shall list `pypi.org:443` and `files.pythonhosted.org:443`.
- AC-5: When a user runs `python -m lab lint` and `python -m lab eval` on each of those recipes, the system shall pass.

## Builders' latitude
- Decide alone: the helper's internals, its log lines, wording in the recipes, unit tests under `tests/`.
- Park: a change to `lab/`, to the evidence or events schemas, to recipes that do not use Playwright, or to an acceptance test.

## Risks and rollback
- The tools step now also reaches PyPI during install: install-only, closed before the agent starts, like the image hosts.
- The derived image is built once per sandbox (about a minute): acceptable for runs measured in minutes.
- Rollback: revert the merge; the recipes go back to failing at their tools step.
