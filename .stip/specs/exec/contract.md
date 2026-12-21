# exec: run one command in a disposable sandbox, with no agent

## Why
Stip can already build a spec in a burner sandbox (`dev/agent-dev`): the builder agent never touches the host. But the engine then runs the acceptance tests and the repository checks on the host, on the code the builder wrote. A test file, a postinstall script or a poisoned dependency still runs with the tech lead's keys and disk. Stip needs a way to run one command (a test suite, a check script) in a fresh sandbox and get its exit code and output back. burner can only run recipes, which always start an agent, and `preview`, which starts a server and leaves it running. Neither fits.

## Scope
- `python -m lab exec APP --cmd CMD [--app-install CMD] [--app-env FILE] [--timeout-min N] [--runs-dir DIR] [--json] [--dry-run]` and `burner exec` with the same flags (the Go CLI forwards to the runner, with paths made absolute, like `preview`).
- The plan reuses the app steps of `preview`: copy APP into the run's workspace (the user's folder is never modified), create the sandbox with the `shell` workload, open the install-only hosts, install the app's dependencies (detected stack, or `--app-install`), close the install hosts. Then one step `exec` runs CMD with `sh -c` in the workspace, with no network beyond the sandbox's default deny, and stops it after `--timeout-min` minutes (default 30). The sandbox is always removed at the end, also on failure.
- No agent, no credential, no tools step, no report.md, no published port.
- The run writes `exec.json` in the run dir: `{"schema_version": "1", "command": CMD, "exit_code": <the command's exit code>, "timed_out": <bool>, "seconds": <float>, "output_tail": <the last 200 lines of stdout and stderr>}`, and the full output in `exec.log`. With `--json`, it prints that object on stdout once the sandbox is removed; without it, the output tail and `exit <code>`.
- burner's own exit code is 0 when the command ran, whatever its exit code; it is non-zero only when the sandbox could not run it (refused options, sbx failure, install failure), with the reason on stderr.
- `--dry-run` prints the plan (`--json`: versioned JSON plan, like `preview`).
- docs/exec.md explains the command, what runs where, and the JSON; README.md links it; `burner help` lists `exec`.

## Out of scope
- Starting a server or publishing a port (that is `preview`).
- Recipes, agents, evidence and reports.
- Stip's use of it (a later Stip spec).

## Acceptance criteria (EARS)
- AC-1: When `lab exec --dry-run` is given an app and a command, the plan shall have the steps create, the install window and exec, and no credentials, tools, agent, report or published port.
- AC-2: When the command runs and exits with a code, `exec.json` shall hold that code, the command and the output tail, `--json` shall print the same object, and burner shall exit 0.
- AC-3: When the run ends, the sandbox shall have been removed (`sbx rm --force <name>`), also when the command fails, and the user's APP folder shall be unchanged.
- AC-4: If the options are wrong (no `--cmd`, APP missing), then burner shall refuse before any sbx call, with a non-zero exit and the reason on stderr.
- AC-5: When `burner exec ... --dry-run` runs (the Go CLI), it shall forward to the runner and print the same plan; `burner help` shall list `exec`.
- AC-6: When a reader opens docs/exec.md, it shall explain `burner exec`, the workspace copy, the install window, the exit codes and `exec.json`; README.md shall link it.

## How it is tested
- AC-1: the plan
  1. Run `python -m lab exec <app> --cmd "node --test" --runs-dir <tmp> --dry-run` with a fake sbx.
  → Steps include create and exec; none of credentials, tools, agent, report; no `--publish`; the create line uses the `shell` workload.
- AC-2: the command's exit code comes back
  1. Fake sbx: a call whose arguments contain `hello-from-cmd` prints `hello-from-cmd` and exits 3; other calls exit 0.
  2. Run `python -m lab exec <app> --cmd "echo hello-from-cmd; exit 3" --runs-dir <tmp> --json`.
  → Exit 0; stdout is one JSON object with `exit_code` 3, `command` equal to the command, `output_tail` containing `hello-from-cmd`; exec.json in the run dir holds the same.
- AC-3: cleanup
  1. After AC-2's run, read the fake sbx log.
  → An `rm --force <name>` call for the created sandbox; the app folder's files are the same as before.
- AC-4: refusals
  1. Run without `--cmd`, then with a missing APP.
  → Non-zero exit, a reason on stderr, no sbx call logged.
- AC-5: the Go CLI
  1. `go build ./cmd/burner`, then `burner --catalog <repo> exec <app> --cmd "true" --runs-dir <tmp> --dry-run` from another folder.
  → Exit 0 and the plan with the exec step; `burner help` mentions `exec`.
- AC-6: the docs
  → docs/exec.md has `burner exec`, `exec.json`, `exit_code`, the word install and `sbx rm --force`; README.md links docs/exec.md.

## Builders' latitude
- Decide alone: the module layout (a new lab/exec.py beside lab/preview.py is expected), how much of preview's plan code is shared, the sandbox name prefix, the text output.
- Park: any change to `preview`'s behaviour, to recipes, or to the network policy defaults.

## Risks and rollback
- A command that never ends: `--timeout-min` stops it, `timed_out` is true, and the sandbox is removed.
- Rollback: revert the merge commit; nothing else calls `exec` yet.
