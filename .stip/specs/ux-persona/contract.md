# ux-persona: ux/persona-walkthrough walks a journey as a persona

## Why
At promotion to staging, Stip 3 wants to know whether the product's users can finish its journeys (docs/design-cockpit-burner.fr.md in stipulate-skills, phases 5 and 6). The project already describes its journeys in PRODUCT.md (`## MVP`, one `### <journey>` each) and will describe its personas there too (`### Persona: <name>` under `## Users`: goal, digital ease, device, accessibility needs, patience, language). An agent playing a persona on a journey, in a real browser, finds frictions a test never sees: a label the persona does not understand, a step that needs a skill she lacks. It is not a real user, so its findings only inform. Nothing does this today.

## Scope
- `ux` becomes a recipe category: in `CATEGORIES` (lab/recipe.py) and in the category list of docs/recipe-format.md. It is not a scope-required category.
- A new recipe `recipes/ux/persona-walkthrough/`, started from `template/`, that `python -m lab lint` accepts:
  - RECIPE.md: category `ux`, risk `low`, status `beta`, linux `beta`, macos `planned`, licence Apache-2.0, sources (the Playwright docs; a cognitive walkthrough reference). It says plainly that the persona is played by a model and its findings inform only.
  - recipe.yaml: the linux variant runs an image with Playwright and its browsers pinned to a version; `target: required`, `targets: [app, url]`.
  - AGENTS.md: the agent reads the project's PRODUCT.md (given with `--prompt-file`), lists its personas and journeys with `tools/personas.py list`, and walks each journey as each persona, in a real browser, keeping to what that persona knows and can do; it never edits the app; for each walk it records whether the persona finished, the number of steps, and each friction with the step, a short quote of what the persona would say, and a screenshot; it records each friction as a finding with severity `info`; it stops after the last walk.
  - a skill under `skills/` that shows how to play a persona on a journey and record a friction.
  - `tools/personas.py` (standard library only, Python 3.10+), described below.
  - `run.py` (from the template) and an eval under `evals/` with a golden fixture.
- `tools/personas.py list FILE`: FILE is a PRODUCT.md. Personas are the level-3 headings `### Persona: <name>` (also `### Persona : <name>`), anywhere in the file; journeys are the other level-3 headings under `## MVP`. Each item's `text` is its section, up to the next heading of level 3 or higher. It prints `{"personas": [{"name", "text"}], "journeys": [{"name", "text"}]}` as JSON and exits 0. A file without a persona or without a journey exits 2 with a message on stderr that names the missing heading.
- `tools/personas.py summarize FILE`: FILE is the run's `artifacts/walks.json`, a list of `{"persona", "journey", "completed", "steps", "frictions"}` (`frictions` a list of `{"step", "quote", "screenshot"}`). It prints `{"walks", "walks_completed", "frictions"}` as JSON and exits 0. A walk without `persona`, `journey` or a boolean `completed` exits 2.
- The eval `python -m lab eval ux/persona-walkthrough` passes on its golden fixture: one persona, one journey, one walk not completed with one friction (one finding of severity `info`), `artifacts/walks.json` present, the metric `walks_completed` equal to 0, no demotion.
- The gallery index and README gallery list the recipe.

## Out of scope
- ux/design-conformance (the next spec), and Stip running the recipe at promotion (a stipulate-skills spec).
- Writing personas into a project's PRODUCT.md, and changing Stip's PRODUCT.md template.
- Real users, recordings, analytics.

## Acceptance criteria (EARS)
- AC-1: The system shall list `ux` in `CATEGORIES`, outside `SCOPE_REQUIRED_CATEGORIES`, and docs/recipe-format.md shall name it.
- AC-2: When a user runs `python -m lab lint`, the system shall exit 0 with `recipes/ux/persona-walkthrough` present, and its RECIPE.md shall declare category `ux`, risk `low` and status `beta`, and say that the findings inform only.
- AC-3: When a user runs `python -m lab eval ux/persona-walkthrough`, the system shall pass every check of its golden fixture, and the eval shall check `walks_completed` and `artifacts/walks.json`.
- AC-4: When a user runs `python -m lab run ux/persona-walkthrough --target-app <folder> --app-cmd <cmd> --app-port 8000 --prompt-file PRODUCT.md --dry-run`, the system shall print the plan for `ux/persona-walkthrough`, exit 0, and run nothing.
- AC-5: When `tools/personas.py list` reads a PRODUCT.md, the system shall print its personas and its journeys with their sections; if it has no persona or no journey, then it shall exit 2 and name what is missing.
- AC-6: When `tools/personas.py summarize` reads a walks list, the system shall print the walk, completed-walk and friction counts as JSON; if a walk lacks `persona`, `journey` or a boolean `completed`, then it shall exit 2.

## Builders' latitude
- Decide alone: the image, the skill's content and name, the fixture beyond what AC-3 fixes, wording, unit tests under `tests/`.
- Park: a change to `lab/` beyond the category, lint and the index, a new Python dependency for `lab/`, any change to other recipes, any change to an acceptance test.

## Risks and rollback
- A model playing a persona can invent frictions: every friction carries its step, quote and screenshot, has severity `info`, and the Stip side never blocks on it.
- Many personas times many journeys costs time: the agent walks what it is given; the caller chooses.
- Rollback: revert the merge; nothing calls the recipe yet.
