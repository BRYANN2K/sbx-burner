# Preview: try an app in a sandbox

`burner preview APP` installs and starts an app inside a disposable sandbox and publishes its port on `127.0.0.1` of your machine. It is the safe way to try a pull request before you merge it: the branch's code and its install scripts run in the sandbox, not on your machine with your rights.

No agent runs in a preview, so no agent credential is needed. Only `sbx` must be installed.

## Usage

```sh
burner preview APP [flags]
python -m lab preview APP [flags]     # the same command, from a checkout of this repository
```

`APP` is a local folder or a git source `SRC[@REF]` (`owner/repo`, a URL or an ssh address, with an optional branch, tag or commit). It is the same value as `--target-app` of a run, with the same stack detection (npm, python, go, rails, php, rust).

```sh
burner preview . --dry-run                       # print the plan, run nothing
burner preview .                                 # install, start, wait for the app
burner preview . --host-port 18080               # choose the port on your machine
burner preview ./site --app-cmd "python3 -m http.server 8000" --app-port 8000
```

When the app answers, the command prints two lines and exits 0. The sandbox keeps running:

```text
Preview ready: http://127.0.0.1:8000
Stop it: sbx rm --force lab-preview-103000
```

## Try a pull request

Give the branch of the pull request as the ref. A remote `APP` is cloned on your machine with your own git login, so `--app-port` is required: the stack is only known after the clone.

```sh
burner preview owner/repo@bot/feature --app-port 3000 --host-port 18080
```

From a local checkout or worktree of the branch, pass the folder instead:

```sh
burner preview ../worktrees/feature --host-port 18080
```

Open the printed URL, try the change, then stop the preview.

## Flags

| Flag | Meaning |
| --- | --- |
| `--host-port N` | Port on `127.0.0.1` of your machine, 1 to 65535. Default: the app port. |
| `--app-install CMD` | Install command. Default: detected from the stack. |
| `--app-cmd CMD` | Start command. Default: detected from the stack. |
| `--app-port N` | Port the app listens on in the sandbox. Default: detected. Required with a remote `APP`. |
| `--app-health PATH` | HTTP path polled until the app answers. It starts with `/`. Default: `/`. |
| `--app-env FILE` | Dotenv file copied to `app/.env`. Its values are masked in the logs. |
| `--with-submodules` | Clone a remote `APP` with its submodules. |
| `--runs-dir DIR` | Where the run directory is created. Default: `./runs`. It cannot be inside the app folder. |
| `--dry-run` | Print the plan and run nothing. |
| `--json` | Machine-readable output on stdout. Progress stays on stderr. |

## What runs

The plan holds the app steps of a `--target-app` run and nothing else:

1. `target-clone` and `target-identity`, for a remote `APP` only: the clone runs on your machine.
2. `target-app-prepare`: the source is copied into the run workspace. Your folder is never modified.
3. `create`: `sbx create` with the built-in `shell` workload and `--publish 127.0.0.1:<host-port>:<app-port>`. The sandbox is named `lab-preview-<HHMMSS>`.
4. `policy-allow-install`: the install hosts of the stack are opened.
5. `app-install`: the install command runs inside the sandbox.
6. `policy-close:<host>`: every install host is closed again.
7. `app-start`, then `app-health`: the app starts and the command waits until it answers, up to two minutes.

There is no credential check, no tools step, no agent, no report, no snapshot and no destroy step.

## What is isolated and what is not

- The app, its install command and its lifecycle scripts (npm `postinstall` and similar) run inside the sandbox microVM. They do not run on your machine.
- The install hosts (package registries of the detected stack; of every supported stack for a remote `APP`) are open only for the install step. They are closed before the app starts, so the running app cannot download from them.
- The port is published on `127.0.0.1` only. No option publishes it on another address. Other machines on your network cannot reach the preview.
- Every local process on your machine can reach `127.0.0.1:<host-port>`. This is accepted for a human try. Do not put production secrets in `--app-env`.
- The running app has the network access of a `--target-app` run and no more: your global `sbx` policy applies.
- A remote `APP` is cloned on your machine with your git credentials. The sandbox receives the files, never the token.
- A preview left running uses memory until you stop it. There is no time limit.

## Stop a preview

Run the command printed on success:

```sh
sbx rm --force lab-preview-103000
```

`sbx ls` lists the sandboxes that still run. The run directory (`runs/<date>-<time>-preview/`) keeps the step logs in `logs/` and the app log in `workspace/.lab/app.log`; delete it when you are done.

## When it fails

If a step fails, for example the app never answers its health path, the command prints the last lines of the app log, removes the sandbox with `sbx rm --force <sandbox>` and exits 4.

Two cases leave the removal to you, and the command says so with the exact `sbx rm --force <sandbox>` to run:

- `sbx rm` itself fails. The sandbox may still run with its port published. The output of the removal is in `logs/remove.log` of the run directory.
- `sbx create` fails. The sandbox name has a one-second resolution, so the name may belong to another preview started in the same second; the command never removes a sandbox it did not create. Check `sbx ls` for a leftover.

Two previews started in the same second with the same runs directory would share a run directory: the second one is refused with exit 2 before anything runs. Run it again.

| Exit code | Meaning |
| --- | --- |
| 0 | The preview is ready (or the dry run printed its plan). |
| 2 | Refused before anything is created: bad `--host-port`, remote `APP` without `--app-port`, `--app-health` without a leading `/`, runs directory inside the app folder. |
| 3 | `sbx` is not installed or not on PATH. |
| 4 | A step failed. The sandbox was removed, unless the output says it could not be. |

## JSON output

`--dry-run --json` prints the plan and runs nothing:

```json
{
  "schema_version": "1",
  "sandbox": "lab-preview-103000",
  "url": "http://127.0.0.1:18080",
  "steps": [{"name": "create", "argv": ["sbx", "create", "..."]}]
}
```

`--json` on a real preview prints this object when the app is ready:

```json
{
  "schema_version": "1",
  "sandbox": "lab-preview-103000",
  "url": "http://127.0.0.1:18080",
  "stop": ["sbx", "rm", "--force", "lab-preview-103000"],
  "run_dir": "/path/to/runs/20261220-103000-preview"
}
```
