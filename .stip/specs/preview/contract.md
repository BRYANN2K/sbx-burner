# preview: burner preview, a PR's app in a sandbox, on 127.0.0.1

## Why
Stip 3 asks its tech lead to try every PR before merging it (docs/design-cockpit-burner.fr.md in stipulate-skills, phase 3). Today that try runs the bot's branch directly on the host: whatever the bots wrote, including its install scripts, runs with the human's rights. burner already knows how to install and start an app from a folder or a git ref inside a sandbox (`--target-app`), but only as the target of an agent run, and nothing publishes the app's port to the host. A preview command that starts the app in a disposable sandbox and publishes it on 127.0.0.1 only gives the human a safe try, and gives Stip a CLI to call. Without it, the human test stays the riskiest step of the night.

## Scope
- A new runner command `python -m lab preview APP` and its Go front `burner preview APP` (forwarded to the runner the way `burner run` is, through the catalog root; `--catalog DIR` works as for other commands; `burner help` lists it).
- APP is a local folder or `SRC[@REF]`, exactly as `--target-app`, with the same stack detection, the same `--app-install`, `--app-cmd`, `--app-port`, `--app-health`, `--app-env`, `--with-submodules` options and the same refusals (a remote APP needs `--app-port`; `--app-health` starts with `/`; the runs dir cannot be inside the app folder).
- New options: `--host-port N` (1 to 65535, default: the app port), `--runs-dir DIR` (default `./runs`), `--dry-run`, `--json`.
- The plan reuses the app steps of a `--target-app` run (target-clone and target-identity for a remote APP, target-app-prepare, create, policy-allow-install, app-install, the policy-close steps of the install-only hosts, app-start, app-health) and nothing else: no credential check, no tools, no agent, no report, no snapshot, no destroy.
- The sandbox is named `lab-preview-<HHMMSS>` and created with the built-in `shell` workload and `--publish 127.0.0.1:<host-port>:<app-port>`. The publish address is always 127.0.0.1; no option can widen it.
- Preflight for a preview checks only that sbx is on PATH (and disk, as today); it never asks for an agent credential.
- `--dry-run` prints the plan in the same text form as `lab run --dry-run`. `--dry-run --json` prints `{"schema_version": "1", "sandbox", "url", "steps": [{"name", "argv"}]}` and runs nothing.
- A real preview runs the steps. When app-health passes, it leaves the sandbox running and prints `Preview ready: http://127.0.0.1:<host-port>` and `Stop it: sbx rm --force <sandbox>` (with `--json`: `{"schema_version": "1", "sandbox", "url", "stop": ["sbx", "rm", "--force", "<sandbox>"], "run_dir"}`), and exits 0. Progress goes to stderr, so that with `--json` stdout holds only the JSON.
- When a step fails (for instance app-health), it prints the last lines of the app log when there is one, removes the sandbox (`sbx rm --force <sandbox>`), and exits 4.
- `docs/preview.md` explains the command, the try of a PR, what is and is not isolated (the app runs in the sandbox; install-only hosts are closed before the app starts; the port is on 127.0.0.1 only), and how to stop a preview. README.md links it.

## Out of scope
- Stopping previews with a dedicated `burner preview stop` (the printed `sbx rm` is enough for now), listing them, or a TTL.
- Opening a browser, or any GUI.
- `--pr N` on the Go CLI.
- QA recipes (a later spec), and the Stip side (`stip.py try --sandbox`, in stipulate-skills).
- Network access for the running app beyond what a `--target-app` run gives today.

## Acceptance criteria (EARS)
- AC-1: When a user runs `python -m lab preview <folder> --app-cmd <cmd> --app-port 8000 --dry-run`, the system shall print a plan whose create step runs `sbx create` with `--publish 127.0.0.1:8000:8000` and the `shell` workload, with app-start and app-health steps, and without credentials, tools, agent, snapshot or destroy steps, and run nothing.
- AC-2: When the user passes `--host-port 18080`, the system shall publish `127.0.0.1:18080:<app-port>` and report the URL `http://127.0.0.1:18080`.
- AC-3: When a tool runs `preview --dry-run --json`, the system shall print the versioned plan with `schema_version` "1", the sandbox name `lab-preview-<HHMMSS>`, the URL and every step's name and argv.
- AC-4: If the host port is outside 1 to 65535, a remote APP has no `--app-port`, or `--app-health` does not start with `/`, then the system shall refuse with exit 2 and create nothing.
- AC-5: When a real preview succeeds, the system shall leave the sandbox running, print the ready URL and the stop command (or the versioned JSON with `--json`), exit 0, and never call `sbx rm`; it shall not check an agent credential.
- AC-6: If app-health fails, then the system shall remove the sandbox with `sbx rm --force <sandbox>` and exit 4.
- AC-7: When a user runs `burner --catalog <repo> preview <folder> ... --dry-run`, the system shall print the same plan, and `burner help` shall list `preview`.
- AC-8: When a user reads `docs/preview.md`, the system shall explain usage, the 127.0.0.1-only publish, the closed install hosts and how to stop a preview, and README.md shall link it.

## Builders' latitude
- Decide alone: how the plan is built (a preview mode of `build_plan` or a separate builder), the refactor of shared app steps, wording, internal names, unit tests under `tests/` and Go tests next to the code.
- Park: any change to `lab run`'s plans or defaults (the CI parity check must stay green), any new dependency, any option that publishes beyond 127.0.0.1, any change to an acceptance test.

## Risks and rollback
- A previewed app is reachable by every local process on the host: acceptable for a human try, stated in the docs.
- A preview left running costs memory: the stop command is printed on success; a TTL is out of scope.
- `--publish` with a host address is new to burner: sbx v0.54 documents `[[HOST_IP:]HOST_PORT:]SANDBOX_PORT`; the first real try is checked by hand.
- Rollback: revert the merge; nothing else uses the command yet.
