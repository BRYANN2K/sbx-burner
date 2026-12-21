# app-toolchain: install Node.js in the sandbox when a Node app needs it

## Why
`exec`, `preview` and the QA recipes copy a project into a sandbox and run its install there (`.lab/app-install.sh`, rendered from the detected stack). For a Node app that script runs `npm install` or `npm ci`. The `shell` workload has no Node.js, so the first real `burner exec` on a Node project failed with `npm: command not found` (exit 127). The same happens to `preview` and to QA on any Node app that the recipe's image does not happen to cover. Stip now runs its tests through `burner exec`, so a Node project cannot be built in the sandbox at all today.

## Scope
- For the npm ecosystem (npm or pnpm), `.lab/app-install.sh` first makes sure Node.js is there: when `node` is missing, or older than the major version the app asks for, it downloads the latest release of that major from nodejs.org (`https://nodejs.org/dist/latest-v<major>.x/`, the linux tarball for the sandbox's CPU: x64 or arm64), checks it against `SHASUMS256.txt`, and unpacks it into `.lab/toolchain/` of the workspace. pnpm comes from corepack when the app uses it.
- The Node part is its own script, `.lab/node-toolchain.sh`, rendered next to `app-install.sh`, which calls it first. It needs only bash, coreutils (`sha256sum`), curl and tar, takes no argument, and works from the workspace root (it writes `.lab/toolchain/`).
- The major version comes from `engines.node` in package.json (the first number in it, so `>=22` gives 22). Without it, 22.
- `nodejs.org:443` joins the npm ecosystem's install-only hosts: open for the install window only, closed before the agent, the app or the command runs.
- The toolchain's `bin` is on `PATH` for the install, for `.lab/app-start.sh` and for `exec`'s command.
- A checksum mismatch or a failed download stops the install with a clear message (`node download failed` or `node checksum mismatch`), and the run fails as an install failure.
- docs/exec.md and docs/preview.md say that Node.js is installed when missing, from where, and that only nodejs.org is opened for it.

## Out of scope
- Other toolchains (Python, Go, Ruby, PHP, Rust): later, the same way.
- Caching the download between runs.
- Recipes' own images.

## Acceptance criteria (EARS)
- AC-1: When the detected stack is npm, `.lab/app-install.sh` shall, before the dependency install, download Node.js `latest-v<major>.x` from nodejs.org when `node` is missing or older than `<major>`, verify it against `SHASUMS256.txt`, and unpack it into `.lab/toolchain/`; `<major>` shall come from `engines.node`, 22 without it.
- AC-2: When the stack is npm, the install-only hosts shall include `nodejs.org:443`, and it shall be closed before the command or the app runs; for other stacks it shall not be opened.
- AC-3: When `exec` runs its command or the app starts, `.lab/toolchain/bin` shall be on `PATH`.
- AC-4: If the download or the checksum fails, then the install shall stop with `node download failed` or `node checksum mismatch` and a non-zero exit.
- AC-5: When a reader opens docs/exec.md or docs/preview.md, it shall say that Node.js is installed when missing, from nodejs.org, during the install window.

## How it is tested
A fake sbx logs every call and succeeds; the runs use `python -m lab exec` on a temp app.
- AC-1: the rendered script
  1. App with package.json `{"engines": {"node": ">=22"}}`; run `lab exec <app> --cmd "node --test" --runs-dir <tmp> --json`.
  2. Read the run's `workspace/.lab/app-install.sh`.
  → It contains `nodejs.org/dist/latest-v22.x`, `SHASUMS256.txt`, `.lab/toolchain`, a check of the installed `node` version, and the dependency install comes after it. With `"node": "^20.11"` it says `latest-v20.x`; without engines, `latest-v22.x`.
- AC-1 and AC-4: the script's behaviour, run on the host with a fake `curl` and no `node` on PATH
  1. Copy the rendered `.lab/node-toolchain.sh` to a temp workspace and run it with bash, PATH limited to a fake `curl` (serves `SHASUMS256.txt` and a `node-v22.1.0-linux-<arch>.tar.gz` holding `bin/node`), a `sha256sum` and the system's /usr/bin:/bin.
  → With the right checksum, `.lab/toolchain/bin/node` exists. With a wrong checksum: exit non-zero and `node checksum mismatch`. With curl failing: `node download failed`.
- AC-2: the hosts
  → The npm run's sbx calls open then close `nodejs.org:443`, both before the exec step; a Python app's run never opens it.
- AC-3: PATH
  → The sbx call that runs the command, and `.lab/app-start.sh` of a preview, put `.lab/toolchain/bin` on `PATH`.
- AC-5: the docs
  → docs/exec.md and docs/preview.md mention `nodejs.org` and Node.js.

## Builders' latitude
- Decide alone: the shell code (bash, coreutils, curl and tar; no xz; `uname -m` mapped to x64 or arm64), the PATH wiring.
- Park: a toolchain other than Node, or any new host besides nodejs.org.

## Risks and rollback
- nodejs.org is down: the install fails with `node download failed`; the run reports an install failure, nothing is half-installed in the user's folder (the workspace is a copy).
- Rollback: revert the merge commit.
