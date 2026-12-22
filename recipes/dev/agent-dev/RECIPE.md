---
name: agent-dev
category: dev
summary: A coding agent does the task in TASK.md on a copy of your repository, runs the tests before and after, and returns the change as one patch.
risk: low
time: 60m
variants:
  linux: beta
  macos: planned
status: beta
licence: Apache-2.0
sources:
  - https://git-scm.com/docs/git-diff
  - https://git-scm.com/docs/git-apply
  - https://www.conventionalcommits.org/en/v1.0.0/
---

# agent-dev

A plain coding agent, in a sandbox. You give it a repository and a task; the
runner copies the repository into the workspace, the agent runs the project's
tests, makes the change in small diffs, runs the tests again and writes the whole change as one
patch. The target is mounted read-only: the agent cannot change your files,
and what it runs never touches your machine. The result is a patch, which you
read and apply yourself.

## When to use it

- To have a change made without running an agent's commands on your machine.
- To let a tool (Stip, a CI job) send a build step into a sandbox and apply
  the returned patch after review.
- For a task that the project's own tests can check with Python 3, or with
  Node.js and the project's npm dependencies (see "Limits").

## What you get

- `report.md` and `report.json` in `runs/<timestamp>-agent-dev-<xxxx>/`.
- `evidence/artifacts/changes.patch`: the change, in `git diff --binary` form.
- `evidence/artifacts/summary.md`: what was done and why, in a few lines.
- The test output before and after the change.
- `metrics.tests_failed_after` in `report.json`: `0` when every test passes.

## Run

```console
$ python -m lab run dev/agent-dev --target ./my-repo --prompt-file TASK.md --dry-run
$ python -m lab run dev/agent-dev --target ./my-repo --prompt-file TASK.md
$ python -m lab run dev/agent-dev --target-repo owner/my-repo@main --prompt-file TASK.md
```

The task is the file given with `--prompt-file`; `fixtures/TASK.example.md`
shows the shape. The target is a local folder (`--target PATH`) or a git
repository (`--target-repo SRC[@REF]`: `owner/repo`, an https or ssh URL),
cloned on the host with your own git login, so no credential enters the
sandbox. Either way it is mounted read-only at `/home/agent/target` and the
agent works on a copy, `work/`, with the git history.

`work/` is prepared by the runner before the agent starts (step
`project-install`, `run.prepare_work: true` in `recipe.yaml`):

- The target is copied into `work/`, history included, and `work/` is a
  clean git checkout. A target with uncommitted changes gets them in one
  baseline commit, with its `git status` saved to
  `evidence/artifacts/status-before.txt`. A plain folder, or a git worktree
  whose `.git` points outside the folder, becomes a new repository with one
  baseline commit; files your repository tracks although `.gitignore` names
  them are in it. A submodule with uncommitted work stops the run before
  the agent: commit or stash it first.
- For a target with a `package.json` at its root, Node.js is installed when
  the sandbox has none or an older one: the latest release of the major in
  `engines.node`, 22 without it, from nodejs.org, checked against its
  checksum file. `node`, `npm` and `npx` are linked into `/usr/local/bin`.
- Its npm dependencies are installed in `work/node_modules`: `npm ci` with
  a `package-lock.json`, `npm install --no-package-lock` without one.
  `node_modules` is ignored through `work/.git/info/exclude` and is never
  in the patch; a `node_modules` folder of your machine is not used, unless
  your repository tracks it. For a pnpm or yarn project (`pnpm-lock.yaml`
  or `yarn.lock`, no `package-lock.json`) Node.js is installed but the
  dependencies are not.
- `registry.npmjs.org:443` and `nodejs.org:443` are open for that step only
  and closed before the agent starts. They are opened for a target with a
  `package.json` at its root, folder or `--target-repo`; never for a target
  without one.
- When the install fails (a private registry, a `package.json` that cannot
  be read), the run stops there and no task is attempted.

Apply the result on a clean checkout of the commit the target was at:

```console
$ python3 recipes/dev/agent-dev/tools/devpatch.py stats runs/<id>/evidence/artifacts/changes.patch
$ git apply --check runs/<id>/evidence/artifacts/changes.patch
$ git apply runs/<id>/evidence/artifacts/changes.patch
```

The patch is against the target as it was given. A folder with uncommitted
changes, or one that is not a git checkout, gets a patch against that exact
state; the summary says so.

## Evidence

| Artifact | Content |
| --- | --- |
| `artifacts/tests-before.txt` | The project's test command and its output before any change |
| `artifacts/tests-after.txt` | The same command and its output after the change |
| `artifacts/changes.patch` | Every change, tracked and new files alike, ignored files excluded; empty when nothing changed |
| `artifacts/summary.md` | What changed and why, the tests' result, any dependency added, a commit message |
| `artifacts/reply.json` | Only when the task asks for a final JSON reply: that JSON, alone |

`metrics` holds `tests_failed_before` and `tests_failed_after` (failing tests;
`-1` when the tests could not run), and `files_changed`, `lines_added`,
`lines_removed` as `devpatch.py make` printed them. A run has no finding:
what the agent could not do is in the summary and in `hypotheses`.

`tools/devpatch.py` (Python 3.10+, standard library and `git`) also works
outside the sandbox:

```console
$ python3 tools/devpatch.py make WORKDIR OUT   # {"files": 2, "added": 3, "removed": 1}
$ python3 tools/devpatch.py stats PATCH        # {"files": ["calc.py", "test_calc.py"], "added": 3, "removed": 1}
```

`make` exits 2 when WORKDIR is not the top of a git checkout. It does not
commit and leaves the index as it is. When the patch holds a file named like
a credential, it names it in a warning on stderr; the JSON and the exit code
stay the same.

## Safety

- The target is read-only. The agent never commits to it and never pushes;
  the sandbox holds no git credential.
- It never reads credentials: no `.env`, key or token file is opened, and
  none ends up in the patch on purpose. `devpatch.py make` warns on stderr
  when a patch holds a file named like
  a credential (`.env`, `*.pem`, `id_rsa`, `.npmrc`...); the agent must take
  it out. The check goes by file name only: read the patch before you
  apply it.
- No dependency is added without the summary saying which and why.
- The network is closed except for the agent's API host. Nothing is
  downloaded during the task.
- The project's npm install scripts (`postinstall` and similar) run inside
  the sandbox, before the agent, with the two npm hosts open: never on your
  machine.
- The agent writes code that you will run. The patch is a proposal: review
  it and run your checks, as for any change. A large patch can hide an
  unrelated edit; `devpatch.py stats` lists the files it touches.

## Limits

- Only Node.js and npm dependencies are prepared, from a `package.json` at
  the root of the target. Not covered: a `package.json` below the root
  (monorepos), pnpm and yarn projects' dependencies, private registries.
- A project whose tests need other packages (`pip install`,
  `go mod download`) cannot run them here: the run records
  `tests_failed_after: -1` and says why. Vendored dependencies work.
- Besides Node.js, the sandbox has git and Python 3 and nothing else of a
  toolchain. A project that needs another one to run its tests is in the
  same case.
- git and Python 3 are installed with apt before the agent starts when the
  image lacks them (`debian:stable-slim` does). That step needs root in the
  sandbox and `deb.debian.org` and `security.debian.org` on port 80; when
  it fails, the run stops there and no task is attempted.

## Variants

- Linux: a Debian image plus `kits/lab-tools`. `tools/install.sh` installs
  git and Python 3 with apt when the image lacks them, then checks that
  `devpatch.py` starts. Node.js is downloaded from nodejs.org for a target
  with a `package.json`.
- macOS: planned, through macsbx.

## Licences

| Tool | Licence | How it is used |
| --- | --- | --- |
| git | GPL-2.0 | from the image, or apt before the agent starts; executed only |
| Python 3 | PSF-2.0 | from the image, or apt before the agent starts |
| Node.js | MIT | downloaded from nodejs.org before the agent starts, for a target with a `package.json` |
| `tools/devpatch.py` | Apache-2.0 | part of this recipe |
