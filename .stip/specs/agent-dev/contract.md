# agent-dev: dev/agent-dev, a coding agent that returns a patch

## Why
Stip 3's builders run on the tech lead's machine with `--permission-mode auto`, and so do the acceptance tests they write. With bots that start runs alone, that is the largest risk of the whole system (docs/design-cockpit-burner.fr.md in stipulate-skills, phase 6). burner's build plan already describes `dev/agent-dev`: a plain coding agent in a sandbox that works on a copy of the repository and delivers a patch. With it, Stip can send each build step into a sandbox and apply the returned patch, so what the agent runs never touches the host. Nothing implements it yet.

## Scope
- A new recipe `recipes/dev/agent-dev/`, started from `template/` in the existing `dev` category, that `python -m lab lint` accepts:
  - RECIPE.md: category `dev`, risk `low`, status `beta`, linux `beta`, macos `planned`, licence Apache-2.0, sources. It says that the target is mounted read-only and that the result is a patch.
  - recipe.yaml: the linux variant on a Debian image with `kits/lab-tools` (or a kit with git, Python 3 and Go when they are needed by the tools); `scope: none`; `target: required`, `targets: [path, repo]`.
  - AGENTS.md: the task comes from `--prompt-file` (a TASK.md); the agent copies the read-only target into its workspace with its git history, runs the project's tests before (`artifacts/tests-before.txt`), makes the change in small diffs, runs them after (`artifacts/tests-after.txt`), then writes the patch with `tools/devpatch.py make` to `artifacts/changes.patch`, a summary to `artifacts/summary.md`, and, when the task asks for a final JSON reply, that JSON alone to `artifacts/reply.json`. It records `tests_failed_after` in the evidence metrics. It never pushes, never commits to the target, never reads credentials, and adds no dependency without saying so in the summary.
  - a skill under `skills/` with the loop: read the task, test, change, test, patch.
  - `tools/devpatch.py` (standard library only, Python 3.10+), described below.
  - `run.py` (from the template), `fixtures/TASK.example.md`, and an eval under `evals/` with a golden fixture.
- `tools/devpatch.py make WORKDIR OUT`: WORKDIR is a git checkout. It writes to OUT one patch of every change against WORKDIR's HEAD, tracked and untracked files alike (ignored files excluded), in `git diff --binary` form, so that `git apply` on a clean checkout of that HEAD reproduces the change. It prints `{"files", "added", "removed"}` (numbers) as JSON and exits 0; no change writes an empty file. A WORKDIR that is not a git checkout exits 2.
- `tools/devpatch.py stats PATCH`: it prints `{"files": [paths], "added", "removed"}` for a unified diff, and exits 0.
- The eval `python -m lab eval dev/agent-dev` passes on its golden fixture, with the build plan's checks: no finding, `artifacts/changes.patch` present, the metric `tests_failed_after` equal to 0.
- The gallery index and README gallery list the recipe.

## Out of scope
- Stip calling the recipe for its builders (a stipulate-skills spec).
- Pushing branches or opening pull requests from the sandbox.
- Network access for the agent beyond burner's defaults (its API host); package downloads during the task.

## Acceptance criteria (EARS)
- AC-1: When a user runs `python -m lab lint`, the system shall exit 0 with `recipes/dev/agent-dev` present, and its RECIPE.md shall declare category `dev`, risk `low` and status `beta`.
- AC-2: When a user runs `python -m lab eval dev/agent-dev`, the system shall pass every check of its golden fixture, and the eval shall check `tests_failed_after` and `artifacts/changes.patch`.
- AC-3: When a user runs `python -m lab run dev/agent-dev --target <repo> --prompt-file TASK.md --dry-run`, the system shall print the plan for `dev/agent-dev`, exit 0, and run nothing.
- AC-4: When `tools/devpatch.py make` runs on a checkout with a modified file, a new file and an ignored file, the system shall write a patch that `git apply` reproduces on a clean clone (the ignored file excluded), and print the counts.
- AC-5: When `tools/devpatch.py make` finds no change, it shall write an empty patch; if WORKDIR is not a git checkout, then it shall exit 2.
- AC-6: When `tools/devpatch.py stats` reads a patch, the system shall print its files and its added and removed line counts.

## Builders' latitude
- Decide alone: the image and kit, the skill's content and name, the fixture beyond what AC-2 fixes, wording, unit tests under `tests/`.
- Park: a change to `lab/` beyond lint and the index, a new Python dependency for `lab/`, any change to other recipes, any change to an acceptance test.

## Risks and rollback
- Projects whose tests download packages fail inside the sandbox: stated in RECIPE.md; a later spec can open install-only hosts.
- A large patch can hide unrelated changes: the caller (Stip) reviews and checks the result as for any build.
- Rollback: revert the merge; nothing calls the recipe yet.
