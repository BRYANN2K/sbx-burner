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

A plain coding agent, in a sandbox. You give it a repository and a task; it
copies the repository into its workspace, runs the project's tests, makes the
change in small diffs, runs the tests again and writes the whole change as one
patch. The target is mounted read-only: the agent cannot change your files,
and what it runs never touches your machine. The result is a patch, which you
read and apply yourself.

## When to use it

- To have a change made without running an agent's commands on your machine.
- To let a tool (Stip, a CI job) send a build step into a sandbox and apply
  the returned patch after review.
- For a task that the project's own tests can check without downloading
  anything (see "Limits").

## What you get

- `report.md` and `report.json` in `runs/<timestamp>-agent-dev/`.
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
- The agent writes code that you will run. The patch is a proposal: review
  it and run your checks, as for any change. A large patch can hide an
  unrelated edit; `devpatch.py stats` lists the files it touches.

## Limits

- A project whose tests download packages (`pip install`, `npm ci`,
  `go mod download`) cannot run them here: the run records
  `tests_failed_after: -1` and says why. Vendored or already installed
  dependencies work.
- The sandbox has git and Python 3 and nothing else of a toolchain. A
  project that needs another one to run its tests is in the same case.
- git and Python 3 are installed with apt before the agent starts when the
  image lacks them (`debian:stable-slim` does). That step needs root in the
  sandbox and `deb.debian.org` and `security.debian.org` on port 80; when
  it fails, the run stops there and no task is attempted.

## Variants

- Linux: a Debian image plus `kits/lab-tools`. `tools/install.sh` installs
  git and Python 3 with apt when the image lacks them, then checks that
  `devpatch.py` starts.
- macOS: planned, through macsbx.

## Licences

| Tool | Licence | How it is used |
| --- | --- | --- |
| git | GPL-2.0 | from the image, or apt before the agent starts; executed only |
| Python 3 | PSF-2.0 | from the image, or apt before the agent starts |
| `tools/devpatch.py` | Apache-2.0 | part of this recipe |
