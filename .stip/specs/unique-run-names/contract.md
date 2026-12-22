# unique-run-names: give each run its own sandbox name and run folder

## Why
A run's id and its sandbox's name hold the recipe and the second it started, nothing else: `20261222-014805-agent-dev`, `lab-agent-dev-014805`. Two runs of one recipe started in the same second get the same names. Seen on real sandboxes (sbx 0.54.0, 2026-12-22):

- the second `sbx create` failed: `error: request failed: 409 Conflict: sandbox "lab-agent-dev-014805" already exists`;
- the cleanup of that second run then removed the sandbox, which was the first run's, with its agent at work. Both runs were lost.

With one `--runs-dir`, the two runs also write into the same run folder. Stipulate starts up to three builders at once, with one recipe, so in the same second.

`burner exec` already has a random suffix for this reason, and `burner preview` never removes a sandbox whose create failed. `run` and the model probe have neither.

## Scope
- A run's id is `<YYYYMMDD>-<HHMMSS>-<recipe>-<xxxx>` and its sandbox is `lab-<recipe>-<HHMMSS>-<xxxx>`. `<xxxx>` is 4 random hex digits, the same in both, as in `burner exec`. `lab-<recipe>` is still cut at 48 characters. The run folder has the id's name. The snapshot tag of a recipe that asks for one gets the digits too.
- `run` never removes a sandbox of another run: when `sbx create` fails because the name exists, no `sbx rm` is called, the run fails at step `create`, and the log names the sandbox and says that it belongs to another run. This holds with and without `--keep`.
- Any other failure or a timeout of `sbx create` stays as today: it may have left a sandbox of this run, which is removed.
- The model probe (`burner models --refresh`): the same digits in its sandbox's name, the same rule for a name that exists.
- The Go side finds a run's sandbox from the run's id, in three copies of one rule: `engine.SandboxName`, `events.SandboxForRun`, the TUI's `expectedSandbox`. The hint after a stopped run, `burner sandboxes` and `burner burn` after `--keep`, the handoff of an interactive run and the TUI depend on them. They shall give the new name for a new id, `exec`'s name for an `exec` id, and the old name for an id without the digits. One function is enough.
- Docs: the shape of the id and of the sandbox's name in docs/evidence-and-reports.md, and every page that shows one.

## Out of scope
- The names that `burner preview` and `burner exec` give.
- A lock between runs, a limit on parallel runs.
- The run folders that already exist.

## Acceptance criteria (EARS)
- AC-1: When a run is planned, its id shall be `<YYYYMMDD>-<HHMMSS>-<recipe>-<xxxx>` and its sandbox `lab-<recipe>-<HHMMSS>-<xxxx>`, with the same 4 hex digits, and no two plans shall share them.
- AC-2: When several runs of one recipe start in the same second with the same `--runs-dir`, each shall have its own sandbox and its own run folder, finish, and remove its own sandbox only.
- AC-3: If `sbx create` fails because the name exists, then the runner shall call no `sbx rm`, with or without `--keep`, exit non-zero, and say that the sandbox belongs to another run.
- AC-4: If `sbx create` fails for another reason, then the runner shall still remove its sandbox.
- AC-5: When a run ended with `--keep`, `burner sandboxes --json` shall list the name that was given to `sbx create`, and `burner burn` shall remove that one.
- AC-6: When a reader opens docs/evidence-and-reports.md, they shall find the shape of a run id and of its sandbox's name.

## How it is tested
A fake sbx keeps the sandboxes it created. It refuses a name that exists with the text recorded from sbx 0.54.0, and an agent cannot start in a sandbox that is gone.
- AC-1: three dry runs → the shapes above, three different suffixes.
- AC-2: three runs started together, one runs folder → three folders, three sandboxes, each run exits 0 and removed its own, none is left.
- AC-3: the name exists already, without and with `--keep` → no `sbx rm`, exit code not 0, the message.
- AC-4: `failed to run sandbox container` → `sbx rm --force <the name of this run>`.
- AC-5: the built `burner`, a kept run → `burner sandboxes --json`, then `burner burn`.
- AC-6: the docs.
- Go unit tests (the builder's): the sandbox's name for a new id, an `exec` id, an old id, a long recipe name, junk. A Python unit test holds the probe to the same rule.

## Builders' latitude
- Decide alone: how the digits reach the plan (as `suffix` in lab/exec.py), how the create step's failure is recognised, which of the Go functions stays, what the parity script masks.
- Park: another shape for the names; a change to what `preview` or `exec` print.

## Risks and rollback
- A script that finds a run's folder with `*-<recipe>` no longer matches. burner's own code, recipes and docs are updated here; Stipulate reads the folder from the `done` event.
- Rollback: revert the merge commit. Run folders of both shapes can live side by side.
