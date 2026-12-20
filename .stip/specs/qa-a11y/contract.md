# qa-a11y: qa/a11y checks pages with axe-core and the keyboard

## Why
Stip 3 runs a full QA when dev is promoted to staging (docs/design-cockpit-burner.fr.md in stipulate-skills, phase 5), and accessibility is its most deterministic part: axe-core reports rule violations with a selector, and a keyboard pass shows whether every control can be reached. A serious violation can block a promotion; nothing checks it today. A burner recipe that runs both against the app in a sandbox, and keeps each serious or critical violation as a finding with its selector, gives the promotion report a repeatable accessibility line.

## Scope
- A new recipe `recipes/qa/a11y/`, started from `template/` in the `qa` category, that `python -m lab lint` accepts:
  - RECIPE.md: category `qa`, risk `low`, status `beta`, linux `beta`, macos `planned`, licence Apache-2.0, sources (axe-core's rule docs and WCAG 2.2).
  - recipe.yaml: the linux variant runs an image with Playwright and its browsers pinned to a version, with axe-core pinned and installed by `tools/`; `target: required`, `targets: [app, url]`.
  - AGENTS.md: the agent opens each page it is given (or `/` when none), runs axe-core with the WCAG 2.2 A and AA tags, then walks the page with Tab and Shift+Tab and notes any control it cannot reach or that shows no focus; it never edits the app; it records each critical or serious violation as a finding with the rule id, the selector, the impact and a screenshot, and moderate or minor ones in the counts only.
  - a skill under `skills/` that shows how to run axe-core through Playwright and record its evidence.
  - `tools/a11y.py` (standard library only, Python 3.10+), described below.
  - `run.py` (from the template) and an eval under `evals/` with a golden fixture.
- `tools/a11y.py pages FILE`: FILE is a JSON object with `pages` (a list of paths starting with `/`) or a JSON list of such paths. It prints one path per line; an empty list prints `/`. A path that does not start with `/`, or a file that is not JSON, exits 2 with a message on stderr.
- `tools/a11y.py summarize FILE`: FILE is axe-core's results, either one results object (with `violations`) or a list of them (one per page). Each violation has `id`, `impact` and `nodes` (each with `target`). It prints `{"a11y_critical", "a11y_serious", "a11y_moderate", "a11y_minor", "a11y_pages"}` as JSON, counting nodes (not rules), and exits 0. A violation whose impact is not one of the four exits 2.
- The eval `python -m lab eval qa/a11y` passes on its golden fixture: one page, one serious violation (one finding, its selector in the finding), one minor (counted only), `artifacts/axe.json` present, the metric `a11y_serious` equal to 1, no demotion.
- The gallery index and README gallery list the recipe.

## Out of scope
- Stip running the recipe at promotion (a stipulate-skills spec).
- Screen-reader output, colour contrast beyond axe-core's own rule, manual WCAG audits.
- The macOS variant.

## Acceptance criteria (EARS)
- AC-1: When a user runs `python -m lab lint`, the system shall exit 0 with `recipes/qa/a11y` present, and its RECIPE.md shall declare category `qa`, risk `low` and status `beta`.
- AC-2: When a user runs `python -m lab eval qa/a11y`, the system shall pass every check of its golden fixture, and the eval shall check `a11y_serious` and `artifacts/axe.json`.
- AC-3: When a user runs `python -m lab run qa/a11y --target-app <folder> --app-cmd <cmd> --app-port 8000 --prompt-file <pages.json> --dry-run`, the system shall print the plan for `qa/a11y`, exit 0, and run nothing.
- AC-4: When `tools/a11y.py pages` reads a pages object or list, the system shall print one path per line, or `/` for an empty list; if a path does not start with `/` or the file is not JSON, then it shall exit 2 with a message on stderr.
- AC-5: When `tools/a11y.py summarize` reads axe-core results for one or several pages, the system shall print the node counts by impact and the page count as JSON; if an impact is unknown, then it shall exit 2.

## Builders' latitude
- Decide alone: the image, the axe-core version and how it is injected, the skill's content and name, the fixture beyond what AC-2 fixes, wording, unit tests under `tests/`.
- Park: a change to `lab/` beyond what lint and the index need, a new Python dependency for `lab/`, any change to other recipes, any change to an acceptance test.

## Risks and rollback
- axe-core finds only what rules can see (about a third of WCAG issues): RECIPE.md says so, and the keyboard pass adds what a script can check.
- Rollback: revert the merge; nothing calls the recipe yet.
