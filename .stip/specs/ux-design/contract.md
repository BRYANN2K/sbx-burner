# ux-design: ux/design-conformance compares screens to DESIGN.md

## Why
At promotion to staging, Stip 3 wants to know whether the built screens match what the design says (docs/design-cockpit-burner.fr.md in stipulate-skills, phase 5). A project's DESIGN.md carries the normative tokens in its frontmatter (`colors`, `typography`, `spacing`, `rounded`) and one `### <screen>` section per screen under `## Screens`, with a capture and its empty, loading and error states. Two drifts are cheap to detect and costly to miss: a screen that no longer looks like its capture, and a colour in the code that is not a token. Nothing checks either today.

## Scope
- A new recipe `recipes/ux/design-conformance/`, started from `template/` in the `ux` category, that `python -m lab lint` accepts:
  - RECIPE.md: category `ux`, risk `low`, status `beta`, linux `beta`, macos `planned`, licence Apache-2.0, sources (the Playwright screenshot docs). It says that a visual gap informs and a colour outside the tokens is a finding.
  - recipe.yaml: the linux variant runs an image with Playwright and its browsers pinned to a version; `target: required`, `targets: [app, url]`.
  - AGENTS.md: the agent reads the project's DESIGN.md (given with `--prompt-file`), lists its screens and tokens with `tools/design.py screens` and `tools/design.py tokens`, opens each screen in a real browser and, when it can reach them, its empty, loading and error states; it takes a screenshot of each and puts it next to the capture named in DESIGN.md; it notes each visible gap with both images; it runs `tools/design.py colors` on the app's source and records each colour that is not a token as a finding with the file and line; it never edits the app.
  - a skill under `skills/` that shows how to capture a screen's states and pair them with the design capture.
  - `tools/design.py` (standard library only, Python 3.10+), described below.
  - `run.py` (from the template) and an eval under `evals/` with a golden fixture.
- `tools/design.py screens FILE`: FILE is a DESIGN.md. It prints `[{"name", "capture", "states"}]` as JSON for each level-3 heading under `## Screens`: `capture` is the first image path of the section (or null), `states` maps `empty`, `loading` and `error` to the text of the section's `- Empty:`, `- Loading:` and `- Error:` lines (absent when the line is missing). A file without `## Screens` exits 2.
- `tools/design.py tokens FILE`: it prints the frontmatter's colour tokens as `{"<name>": "<#hex>"}` JSON, with hex values lowercased and 3-digit hex expanded to 6 digits. Nested maps flatten with dots (`text.primary`). A file without frontmatter prints `{}`.
- `tools/design.py colors DESIGN SOURCE_DIR`: it scans the text files under SOURCE_DIR with the extensions `.css`, `.scss`, `.html`, `.js`, `.jsx`, `.ts`, `.tsx`, `.vue`, `.svelte` (skipping `node_modules`, `dist`, `build` and dot folders) for hex colours (`#rgb`, `#rrggbb`), and prints `[{"file", "line", "color"}]` for each one that is not a token value, after the same normalisation; paths are relative to SOURCE_DIR. It exits 0.
- The eval `python -m lab eval ux/design-conformance` passes on its golden fixture: one screen with one gap noted, one colour outside the tokens (one finding with its file and line), `artifacts/screens.json` present, no demotion.
- The gallery index and README gallery list the recipe.

## Out of scope
- Pixel diffing with a threshold, fonts and spacing checks, component inventories.
- Stip running the recipe at promotion (a stipulate-skills spec).
- Exporting DESIGN.md from Figma.

## Acceptance criteria (EARS)
- AC-1: When a user runs `python -m lab lint`, the system shall exit 0 with `recipes/ux/design-conformance` present, and its RECIPE.md shall declare category `ux`, risk `low` and status `beta`.
- AC-2: When a user runs `python -m lab eval ux/design-conformance`, the system shall pass every check of its golden fixture, and the eval shall check `artifacts/screens.json`.
- AC-3: When a user runs `python -m lab run ux/design-conformance --target-app <folder> --app-cmd <cmd> --app-port 8000 --prompt-file DESIGN.md --dry-run`, the system shall print the plan for `ux/design-conformance`, exit 0, and run nothing.
- AC-4: When `tools/design.py screens` reads a DESIGN.md, the system shall print each screen's name, capture and states; if it has no `## Screens`, then it shall exit 2.
- AC-5: When `tools/design.py tokens` reads a DESIGN.md, the system shall print its colour tokens, flattened and normalised, or `{}` without frontmatter.
- AC-6: When `tools/design.py colors` scans a source folder, the system shall print each hex colour that is not a token, with its relative file and line, and skip `node_modules` and dot folders.

## Builders' latitude
- Decide alone: the image, the skill's content and name, the fixture beyond what AC-2 fixes, how the frontmatter is parsed (lab's miniyaml is fine), wording, unit tests under `tests/`.
- Park: a change to `lab/` beyond lint and the index, a new Python dependency for `lab/`, any change to other recipes, any change to an acceptance test.

## Risks and rollback
- A model judging visual gaps can be wrong: each gap carries both images, and gaps inform only.
- Hex scanning misses `rgb()` and named colours: stated in RECIPE.md.
- Rollback: revert the merge; nothing calls the recipe yet.
