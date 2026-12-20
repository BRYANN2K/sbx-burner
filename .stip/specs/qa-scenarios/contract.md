# qa-scenarios: qa/scenarios plays a spec's try scenarios in a browser

## Why
Stip 3 asks its tech lead to try every PR by hand, scenario by scenario, before merging it (docs/design-cockpit-burner.fr.md in stipulate-skills, phase 4). Most of those scenarios are mechanical: open a page, click, read what shows. burner already starts the PR's app in a sandbox (`--target-app`) and gates an agent's evidence. A recipe that plays each try scenario in a real browser, failure path included, and returns one verdict per scenario lets Stip put a first, deterministic QA report in the PR. The human then tries only what the recipe could not settle. Without it, every UI spec costs a full manual pass.

## Scope
- `qa` becomes a recipe category: in `CATEGORIES` (lab/recipe.py) and in the category list of docs/recipe-format.md. It is not a scope-required category.
- A new recipe `recipes/qa/scenarios/`, started from `template/`, that `python -m lab lint` accepts:
  - RECIPE.md: category `qa`, risk `low`, status `beta`, linux `beta`, macos `planned`, licence Apache-2.0, sources (the Playwright docs it relies on).
  - recipe.yaml: the linux variant runs an image with Playwright and its browsers pinned to a version; `target: required`, `targets: [app, url]`; install-only hosts limited to what that image and the tools need.
  - AGENTS.md: the agent plays each scenario as written, in a real browser through Playwright, against the target only; it never edits the app; one verdict per scenario: `pass`, `fail` or `blocked` (could not be played: a missing precondition, the app down); for each scenario it records the steps it took, one screenshot, the console errors and the failed requests; it stops after the last scenario.
  - a skill under `skills/` that shows how to play one scenario with Playwright and record its evidence.
  - `tools/scenarios.py` (standard library only, Python 3.10+), described below.
  - `run.py` (from the template) and an eval under `evals/` with a golden fixture.
- `tools/scenarios.py plan FILE`: FILE is a Stip try block (`{"command": ..., "scenarios": [str, ...]}`) or a JSON list of strings. It prints one line per scenario, `S<n>. <text>`, numbered from 1, and exits 0. Empty scenarios, or a file that is not JSON, exit 2 with a message on stderr.
- `tools/scenarios.py summarize FILE`: FILE is the run's `artifacts/scenarios.json`, a list of `{"id", "scenario", "verdict", "steps", "screenshot", "console_errors", "note"}`. It prints `{"scenarios_total", "scenarios_passed", "scenarios_failed", "scenarios_blocked"}` as JSON and exits 0. An unknown verdict or a repeated id exits 2 with a message on stderr. The agent copies these counts into the evidence `metrics`, and records each failed scenario as a finding, with its steps and screenshot as proof.
- report.json gains a top-level `metrics` object, copied from the evidence (`{}` when the evidence has none). When `metrics` holds `scenarios_total`, report.md shows the line `Scenarios: <p> passed, <f> failed, <b> blocked`.
- The eval `python -m lab eval qa/scenarios` passes on its golden fixture: two scenarios, one passed and one failed, `artifacts/scenarios.json` present, the metric `scenarios_total` equal to 2, one finding, no demotion.
- The gallery index and README gallery list the recipe, as for any new recipe.

## Out of scope
- The Stip side: `"qa"` in spec.json and the engine calling this recipe (a stipulate-skills spec).
- Personas, design conformance, accessibility, break-it (later recipes, other categories).
- The macOS variant, mobile browsers, visual diffing.
- A real sandboxed run in CI: it needs `sbx login`; the eval runs on its fixture.

## Acceptance criteria (EARS)
- AC-1: The system shall list `qa` in `CATEGORIES`, outside `SCOPE_REQUIRED_CATEGORIES`, and docs/recipe-format.md shall name it.
- AC-2: When a user runs `python -m lab lint`, the system shall exit 0 with `recipes/qa/scenarios` present, and its RECIPE.md shall declare category `qa`, risk `low` and status `beta`.
- AC-3: When a user runs `python -m lab eval qa/scenarios`, the system shall pass every check of its golden fixture.
- AC-4: When a user runs `python -m lab run qa/scenarios --target-app <folder> --app-cmd <cmd> --app-port 8000 --prompt-file <try.json> --dry-run`, the system shall print the plan for `qa/scenarios`, exit 0, and run nothing.
- AC-5: When `tools/scenarios.py plan` reads a Stip try block or a JSON list, the system shall print `S1. <text>` to `S<n>. <text>`; if the list is empty or the file is not JSON, then it shall exit 2 with a message on stderr.
- AC-6: When `tools/scenarios.py summarize` reads a results list, the system shall print the four counts as JSON; if a verdict is unknown or an id repeats, then it shall exit 2.
- AC-7: When the evidence holds metrics, the system shall copy them to report.json `metrics` (an empty object otherwise), and report.md shall show `Scenarios: <p> passed, <f> failed, <b> blocked` when `scenarios_total` is present.

## Builders' latitude
- Decide alone: the Playwright image and version, the skill's content and name, the fixture's content beyond what AC-3 fixes, wording, unit tests under `tests/`.
- Park: a change to the evidence or events schemas, a new Python dependency for `lab/`, any change to other recipes, any change to an acceptance test.

## Risks and rollback
- A browser agent can misread a free-text scenario: each verdict carries its steps and screenshot, and a `fail` only informs until it reproduces (the Stip side decides what blocks).
- The image is large: pinned, pulled once per host; stated in RECIPE.md.
- Rollback: revert the merge; nothing calls the recipe yet.
