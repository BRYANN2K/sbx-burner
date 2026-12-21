# Exec: run one command in a sandbox

`burner exec APP --cmd CMD` copies a project folder into a disposable sandbox, installs its dependencies there, runs one command and gives you its exit code and output. It is the safe way to run a test suite or a check script on code you did not write: the test files, the install scripts and the dependencies run in the sandbox, not on your machine with your keys and your disk.

No agent runs, so no agent credential is needed. Only `sbx` must be installed. Nothing is started in the background and no port is published; to try a running app, use [`burner preview`](preview.md).

## Usage

```sh
burner exec APP --cmd CMD [flags]
python -m lab exec APP --cmd CMD [flags]     # the same command, from a checkout of this repository
```

`APP` is a local folder. `CMD` is one string, run with `sh -c`, so it can hold several commands.

```sh
burner exec . --cmd "npm test" --dry-run             # print the plan, run nothing
burner exec . --cmd "npm test"                       # install, run, remove the sandbox
burner exec . --cmd "bash scripts/check.sh" --json   # the result as JSON on stdout
burner exec ./api --cmd "pytest -q" --app-install "pip install -e '.[dev]'" --timeout-min 10
```

Without `--json`, the command prints the last lines of the output, then `exit <code>`:

```text
# tests 12
# pass 11
# fail 1
exit 1
```

Progress (one line per step) goes to stderr, so stdout holds the result only.

## Flags

| Flag | Meaning |
| --- | --- |
| `--cmd CMD` | The command to run. Required. |
| `--app-install CMD` | Install command. Default: detected from the stack (npm, python, go, rails, php, rust), or nothing when no stack is found. |
| `--app-env FILE` | Dotenv file copied to `.env` in the copy of the folder. Its values are masked in the output and the logs. |
| `--timeout-min N` | Stop the command after N minutes, at least 1. Default: 30. |
| `--runs-dir DIR` | Where the run directory is created. Default: `./runs`. It cannot be inside the app folder. |
| `--dry-run` | Print the plan and run nothing. |
| `--json` | Machine-readable output on stdout: the plan with `--dry-run`, the content of `exec.json` otherwise. |

## What runs where

The plan reuses the app steps of a preview and adds one step:

1. `target-app-prepare`, on your machine: the folder is copied into the run workspace, `runs/<run>/workspace/app`. Your folder is never modified, and what the command writes lands in the copy. These folders are not copied: `.git`, `node_modules`, `.venv`, `venv`, `vendor`, `target`, `dist`, `__pycache__`.
2. `create`: `sbx create` with the built-in `shell` workload and the workspace. The sandbox is named `lab-exec-<HHMMSS>-<4 hex digits>`.
3. `policy-allow-install`: the install hosts of the detected stack (its package registries) are opened.
4. `app-install`: the install command runs inside the sandbox.
5. `policy-close:<host>`: every install host is closed again. This is the install window: the registries are reachable during the install and at no other time.
6. `exec`: `sbx exec ... -- sh -c CMD` runs the command inside the sandbox, in the copy of the folder.
7. The sandbox is removed with `sbx rm --force <sandbox>`. This always happens once the sandbox was created: when the command fails, when it is stopped at the timeout, when the install fails, when you press Ctrl-C and when burner receives SIGTERM or SIGHUP (a closed terminal, a supervisor that stops it). Signals are ignored while the removal runs, so a second Ctrl-C does not leave the sandbox behind. Only SIGKILL cannot be handled: after one, run `sbx rm --force <sandbox>` yourself.

There is no credential check, no tools step, no agent, no report and no published port.

## What is isolated and what is not

- The install command, its lifecycle scripts (npm `postinstall` and similar) and the command run inside the sandbox microVM. They do not run on your machine.
- The command has no network beyond the sandbox's default policy: the install hosts are closed before it starts, so a test that downloads a package fails. Install everything the command needs in the install step (`--app-install`).
- The workspace is shared with the sandbox: the command can read and write the copy of your folder under the run directory, and nothing else on your disk.
- Do not put production secrets in `--app-env`: the command can read them.
- `.git` is not copied, so a command that needs the git history does not find it. The same holds for `vendor` and `dist`: the install step or the command must rebuild them.

## Exit codes

burner's exit code says whether the command **ran**, not whether it passed. Read the command's own code in `exit_code`.

| Exit code | Meaning |
| --- | --- |
| 0 | The command ran. Its exit code is in `exec.json` (and on the `exit <code>` line). Also: the dry run printed its plan. |
| 2 | Refused before any `sbx` call: no `--cmd`, `APP` is not a folder, `--timeout-min` below 1, `--app-env` file not found, runs directory inside the app folder. |
| 3 | `sbx` is not installed or not on PATH. |
| 4 | The sandbox could not run the command: `sbx create`, the install or another step failed, `sbx exec` could not reach the sandbox, or burner was interrupted or stopped by a signal. The reason is on stderr, the step logs are in `logs/` of the run directory, and no `exec.json` is written. |

`sbx exec` exits with the command's code, but it also exits non-zero when the sandbox is gone or the daemon is down. So after a non-zero exit burner asks the sandbox once more (`sbx exec <sandbox> -- true`, logged in `logs/exec-check.log`). When the sandbox answers, the code is the command's and burner exits 0. When it does not, the command did not run: burner exits 4, writes no `exec.json`, and what `sbx` printed is in `exec.log`. A command that takes its own sandbox down is reported the same way.

A command stopped at the timeout counts as a command that ran: burner exits 0, `timed_out` is `true` and `exit_code` is 124.

If `sbx rm` itself fails, stderr says so with the exact `sbx rm --force <sandbox>` to run yourself; the result of the command is still returned.

## exec.json

The run directory (`runs/<date>-<time>-exec-<4 hex digits>/`) holds:

- `exec.json`: the result, below.
- `exec.log`: the full output of the command, stdout and stderr together.
- `logs/`: one log per step (create, install, removal).
- `workspace/app/`: the copy of your folder, as the command left it.

```json
{
  "schema_version": "1",
  "command": "npm test",
  "exit_code": 1,
  "timed_out": false,
  "seconds": 12.345,
  "output_tail": "# tests 12\n# pass 11\n# fail 1"
}
```

| Field | Meaning |
| --- | --- |
| `schema_version` | `"1"`. |
| `command` | The value of `--cmd`. |
| `exit_code` | The command's exit code, as `sbx exec` returns it. 124 when it was stopped at the timeout. |
| `timed_out` | `true` when `--timeout-min` stopped the command. |
| `seconds` | How long the command ran. |
| `output_tail` | The last 200 lines of stdout and stderr. The full output is in `exec.log`. |

`--json` prints this object on stdout once the sandbox is removed.

`--dry-run --json` prints the plan and runs nothing:

```json
{
  "schema_version": "1",
  "sandbox": "lab-exec-103000-ab12",
  "command": "npm test",
  "timeout_min": 30,
  "steps": [{"name": "create", "argv": ["sbx", "create", "..."]}]
}
```

Delete the run directory when you are done; nothing else is left behind.
