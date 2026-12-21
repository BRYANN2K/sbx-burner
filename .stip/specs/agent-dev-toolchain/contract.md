# agent-dev-toolchain: give agent-dev the project's Node.js and dependencies

## Why
`dev/agent-dev` changes a repository inside a sandbox and must prove the change with the project's tests. Its sandbox has git and Python only. On the first real run from Stip, on a Node 22 project, the agent wrote the whole change (5 files, 350 lines) but could not run one test: `node: command not found`, and its network is closed. It reported `tests_failed_after: -1` and asked for an environment with Node. So agent-dev is of no use on a Node project today. `exec` and `preview` already install Node.js when it is missing (`.lab/node-toolchain.sh`); agent-dev must get the same, plus the project's dependencies, before its agent starts.

The same run showed a second waste: the target was a git worktree, whose `.git` file points to a folder that is not mounted, so the agent had to find out that its copy was not a checkout and rebuild one.

## Scope
- A recipe can ask for a prepared copy of its target with `run.prepare_work: true` in recipe.yaml. agent-dev sets it. `lab lint` accepts the key (a boolean) and refuses another type. Without the key, a recipe behaves as today.
- With it, on a `path` or `repo` target, the runner adds one step `project-install` after `tools`, inside the install window. It runs `.lab/project-install.sh`, rendered by the runner, which:
  1. for a target with a package.json at its root, runs `.lab/node-toolchain.sh` (the script `exec` uses, with the major of the target's `engines.node`) and links `node`, `npm` and `npx` of the toolchain into `/usr/local/bin`, so that they resolve in every shell of the agent, login shells included;
  2. runs `.lab/project-prepare.sh`.
- `.lab/project-prepare.sh` is its own script, runs from the workspace root and reads the target's folder in `LAB_TARGET_PATH`:
  1. it copies the target into `work/`, history included;
  2. when `work/` is not a usable git checkout (no `.git`, or a worktree's `.git` file whose folder is not there), it makes one with a single commit of the target as given; when the target has uncommitted work, it saves `git status --porcelain` to `evidence/artifacts/status-before.txt` and commits it as the baseline;
  3. for a package.json with dependencies (`dependencies`, `devDependencies` or `optionalDependencies`), it installs them in `work/`: `npm ci` with a package-lock.json, `npm install --no-package-lock` without one. `node_modules` is ignored through `work/.git/info/exclude`, so it can never be in the patch;
  4. afterwards `git -C work status --porcelain` prints nothing.
- For a target with a package.json, the npm ecosystem's hosts (`registry.npmjs.org:443`, `nodejs.org:443`) are install-only: opened with the recipe's own, closed before the agent starts. For another target they are not opened.
- agent-dev's AGENTS.md, its patch-loop skill and RECIPE.md say that `work/` is ready when the agent starts, and that Node.js and npm dependencies are installed.

## Out of scope
- Other ecosystems (Python packages, Go, Rust, Ruby, PHP), pnpm and yarn projects' dependencies, private registries.
- A package.json below the root (monorepos).
- The agent's network: it stays closed except for its API.

## Acceptance criteria (EARS)
- AC-1: When agent-dev runs on a target with a package.json, the runner shall run `.lab/project-install.sh` after the tools step and before the agent, with `registry.npmjs.org:443` and `nodejs.org:443` opened before it and closed before the agent starts.
- AC-2: When that target asks for a Node.js major, `.lab/node-toolchain.sh` shall fetch that major, and `.lab/project-install.sh` shall link node, npm and npx into `/usr/local/bin`.
- AC-3: When `.lab/project-prepare.sh` runs, `work/` shall be a clean git checkout of the target as given, with its history when it has one, and its dependencies installed and never part of the patch.
- AC-4: If the target's `.git` is a worktree file whose folder is missing, then `work/` shall be a new checkout with one baseline commit holding every file of the target.
- AC-5: When the target has no package.json, the runner shall open no npm host and install no Node.js, and shall still prepare `work/`.
- AC-6: If a dependency install fails, then `.lab/project-prepare.sh` shall exit non-zero and the run shall stop before the agent starts.
- AC-7: When a reader opens agent-dev's AGENTS.md, patch-loop skill or RECIPE.md, they shall say that `work/` is prepared by the runner; the recipe shall pass `lab lint` and its eval.

## How it is tested
A fake sbx logs its calls and succeeds. `.lab/project-prepare.sh` is also run on the host in a temporary workspace, with a fake `npm`.
- AC-1, AC-2: a Node target
  1. Run `python -m lab run dev/agent-dev` on a repository whose package.json has `engines.node` `^20.11` and a devDependency.
  → The sbx calls come in this order: the npm hosts opened, tools, project-install, the npm hosts closed, the agent. node-toolchain.sh names `latest-v20.x`. project-install.sh names `/usr/local/bin`, node-toolchain.sh and project-prepare.sh.
- AC-3: a clean checkout with dependencies
  1. Run project-prepare.sh on a repository with two commits and a devDependency.
  → `work/` has the two commits, a clean status, and `node_modules/`; `npm install --no-package-lock` was called. With a package-lock.json, `npm ci`. With no dependency, npm is not called.
- AC-3: uncommitted work
  → status-before.txt lists the change, the status of `work/` is clean, and the change is in its HEAD.
- AC-4: a worktree
  1. Make the target's `.git` a file `gitdir: /nonexistent/x`.
  → `work/` has exactly one commit, holding every file, and a clean status.
- AC-5: a Python target
  → No call names registry.npmjs.org or nodejs.org; no node-toolchain.sh; the project-install step still runs before the agent.
- AC-6: npm fails
  → project-prepare.sh exits non-zero. A run whose project-install step fails never starts the agent.
- AC-7: the texts, `python -m lab lint` and `python -m lab eval dev/agent-dev`.

## Builders' latitude
- Decide alone: how the scripts are rendered and shared with `exec`, the baseline commit's message and identity, how root is taken for the links.
- Park: a new host, a change to what the agent may reach, a change to another recipe.

## Risks and rollback
- The dependencies' install scripts run in the sandbox during the install window, with the npm hosts open: same exposure as `exec` and `preview`, never on the host.
- Rollback: remove `prepare_work` from the recipe, or revert the merge commit.
