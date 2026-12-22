# Recipe format

A recipe is a folder. The runner reads it, builds a sandbox, starts an agent and collects evidence.

## Layout

```
recipes/<category>/<name>/
├── RECIPE.md          # frontmatter: name, category, summary, risk (low|medium|high), time, tested_with (optional), variants, status, licence, sources
├── recipe.yaml        # variants: linux {kit, image, sbxenv}, macos {status: planned}
├── AGENTS.md          # role, scope rules, allowed tools, evidence format, stop conditions
├── scope.example.yaml # authorization, valid dates, targets, techniques (security recipes)
├── sbxenv.yaml        # stock sbx project file for the linux variant
├── skills/            # SKILL.md files
├── tools/             # install scripts (pinned versions)
├── run.py             # entry point using the lab runner
└── evals/             # checks that the recipe produces its evidence
```

`template/` holds a starting copy. The `recipe-lint` CI job checks every recipe against this contract.

## Categories

`devsecops`, `pentest`, `malware`, `detection`, `hardening`, `ir`, `ai-security`, `dev`, `ci`, `web`, `qa`, `ux`, `cu`, `apple` (macOS, planned).

`qa` recipes test the user's app in a real browser: `qa/scenarios` plays a spec's try scenarios and returns one verdict per scenario, `qa/a11y` checks pages with axe-core and the keyboard. They do not require a scope file.

`ux` recipes ask whether the product's users get to the end of its journeys: `ux/persona-walkthrough` walks each journey of a PRODUCT.md as each of its personas, in a real browser. The persona is played by a model, so every finding has the severity `info` and informs only. `ux/design-conformance` asks whether the built screens match the design: it puts a screenshot of each screen of a DESIGN.md next to its capture and notes each visible gap, which informs only, and it reports each hex colour of the source that is not a colour token as a finding of severity `low`. They do not require a scope file.

## RECIPE.md

Markdown with YAML frontmatter. The frontmatter feeds the README gallery. The body explains the recipe to a human.

| Field | Meaning |
|---|---|
| `name` | Folder name. Lowercase, dashes. |
| `category` | One of the categories above. |
| `summary` | One sentence. |
| `risk` | `low`, `medium` or `high`. How much harm a mistake could do. |
| `time` | Typical run time, for example `10 min`. |
| `tested_with` | Optional. Agents proven by a real run, for example `[codex]`. Information only. |
| `variants` | `linux`, `macos`. |
| `status` | For example `planned`, `experimental`, `stable`. |
| `licence` | SPDX id of the recipe itself. |
| `sources` | Upstream projects and their licences. Anything vendored or inspired by. |

Any agent the runner lists can run a recipe on the standard base; recipes with their own base image need an agent with a mixin kit (claude, codex today). `python -m lab agents` lists them (`burner agents` does the same). There is no `agents` field. An old `agents` key is ignored with a lint warning, so remove it.

Example:

```yaml
---
name: secrets-scan
category: devsecops
summary: Find committed secrets in a repository and its history.
risk: low
time: 10 min
tested_with: [codex]
variants: [linux]
status: experimental
licence: Apache-2.0
sources:
  - name: gitleaks
    url: https://github.com/gitleaks/gitleaks
    licence: MIT
---
```

## recipe.yaml

Describes how to run each variant.

```yaml
variants:
  linux:
    kit: <kit name or path>
    image: <OCI image>
    sbxenv: sbxenv.yaml
  macos:
    status: planned
```

- `kit` is the `sbx` kit that installs the tools.
- `image` is the base image for the sandbox.
- `sbxenv` points to the project file in the recipe folder.
- `macos` stays `status: planned` until macsbx can run the recipe.

## AGENTS.md

The instructions the agent reads. Keep it short and strict. It has:

- **Role.** What the agent does.
- **Scope rules.** It reads the scope file first. It refuses anything outside it.
- **Allowed tools.** The tools it may run.
- **Evidence format.** What a finding must contain. See [Evidence and reports](evidence-and-reports.md).
- **Stop conditions.** When to stop and ask: out-of-scope request, no proof, budget spent.

## scope.example.yaml

Required for security recipes. An example the user copies and edits. See [Scope and safety](scope-and-safety.md).

## sbxenv.yaml

The stock `sbx` project file for the Linux variant: agent, kits, workspace, environment. It uses the standard `sbx` grammar and nothing custom. The `sbx env` commands read it. A sandbox started by hand from this file gets none of the runner's account rules: see [What the agent can reach](security/agent-network.md). <!-- TODO(verify): the sbx docs list `sbx env create|plan|run|exec|rm` but I found no page describing the sbxenv.yaml schema. Confirm field names before documenting them. -->

## skills/

One folder per skill, each with a `SKILL.md`. Skills hold the method: how to test one class of issue, how to triage, how to write the report.

## tools/

Install scripts. Pin every version. Pull GPL and AGPL tools from their upstream at install time. Never copy them into the repo.

## run.py

The entry point. It uses the lab runner and adds recipe-specific steps. It must work with `--dry-run`.

## evals/

Checks that the recipe produces its evidence. For example: run against a known-vulnerable lab and assert the report lists the known finding with proof. A recipe without a passing eval is not merged.

## Target kinds

A recipe tests the user's own target. The sandbox is only the workbench. A recipe declares which kinds it accepts under `run` in `recipe.yaml`:

```yaml
run:
  target: required                 # required | optional | none
  targets: [path, repo, app, image, port, url]
  target_health: /                 # polled after --target-port starts the container
  network:
    install_allow: []              # hosts opened for the install step only
```

| Key | Meaning |
|---|---|
| `run.target` | Whether some target is needed: `required`, `optional` or `none`. |
| `run.targets` | Accepted kinds, a subset of `path`, `repo`, `app`, `image`, `port`, `url`. Default: `[path]` when `target` is not `none`, else `[]`. |
| `run.target_health` | HTTP path polled after `--target-port` starts the user's container. Starts with `/`. Default `/`. |

The kinds and their flags:

| Kind | Flag | Meaning |
|---|---|---|
| `path` | `--target PATH` | The user's files, read-only at `/home/agent/target`. |
| `repo` | `--target-repo SRC[@REF]` | A git repo cloned on the host, mounted read-only at `/home/agent/target`. Options: `--with-submodules`, `--pr N`. |
| `app` | `--target-app PATH\|SRC[@REF]` | A project installed and started in the sandbox on `localhost`. Options: `--app-install`, `--app-cmd`, `--app-port`, `--app-health`, `--app-env`. |
| `image` | `--target-image REF\|TAR` | Scan or inspect an image. A registry ref or a `docker save` tarball. |
| `port` | `--target-image` with `--target-port N\|HOST:CONTAINER` | Run the user's image as an app on `localhost:HOST`. Requires `image`. |
| `url` | `--target-url URL` | An authorized remote `http` or `https` app. |



### Refusals

The runner stops before it creates a sandbox when:

- the recipe has `target: required` and the run has no target: the message lists the accepted flags;
- a flag names a kind the recipe does not list in `targets`;
- more than one primary target is given. The only allowed combination is `--target PATH` as supporting input to `--target-image`, `--target-url` or `--target-app`, when the recipe lists both kinds;
- `--target-port` is used without `--target-image`, or a port is outside 1 to 65535;
- `--pr` is used without `--target-repo`, or `--with-submodules` without `--target-repo` or `--target-app`;
- `--target-repo` is a URL with credentials, a `file://` or `ext::` URL, plain `http://`, or starts with `-`;
- `--target-app` has no detectable start command and no `--app-cmd` and `--app-port`, or its source holds a symlink that points outside the tree;
- `--app-env` names a file that does not exist;
- `--target-image TAR` names a file that is missing or is not a regular file;
- `--target-url` has no `--scope`, a host that is not in scope, a scheme other than `http` or `https`, or credentials in the URL.

### What the agent sees

`TASK.md` gets a `## Target` section. The agent step gets these environment variables. Only the ones that apply are set.

| Variable | Value |
|---|---|
| `LAB_TARGET_KIND` | `path`, `repo`, `app`, `image`, or `url`. |
| `LAB_TARGET_PATH` | `/home/agent/target`. Set for `path` and `repo`. |
| `LAB_TARGET_REPO` | The repo URL, without credentials. |
| `LAB_TARGET_BASE`, `LAB_TARGET_HEAD` | The base and head of the pull request, with `--pr`. |
| `LAB_TARGET_IMAGE` | The image ref, or `tarball:<file>`. |
| `LAB_TARGET_URL` | `http://localhost:HOST` for `--target-port`, `http://localhost:PORT` for an app, or the `--target-url`. |

`AGENTS.md` or a skill must read each declared kind from its variable. `lab lint` fails when a declared kind is never mentioned. It looks for `LAB_TARGET_PATH` or `/home/agent/target` (`path`, `repo`), `LAB_TARGET_IMAGE` (`image`), `LAB_TARGET_URL` (`port`, `app`, `url`).

Lint also rejects: an unknown kind, `port` without `image`, `target: none` with a non-empty `targets`, a `target_health` that does not start with `/`, and the removed keys `run.demo` and `demo` in `run.targets`.

### Target identity in the report

`report.json` holds `run.target`, and `report.md` shows the same facts. They say exactly what was tested.

| Kind | Recorded |
|---|---|
| `path` | `identity.sha256` and `identity.files`. A file gets its sha256. A directory gets a tree digest over the sorted lines `relative path NUL file sha256`, skipping `.git/`. Above 20 000 files the digest is `skipped: too many files`. A git work tree also gets `git_head` and `dirty`. |
| `repo` | The repo URL without credentials, the commit SHA, the ref, the pull request number and a tree digest. |
| `app` | The source identity (path digest, or repo URL and commit), the detected stack and the start command. For `--app-env`, the keys only, never the values. |
| `image` | The resolved image digest and its `source`: `local`, `registry`, `registry-sandbox` or `tarball`. Local builds and tarballs fall back to the image ID. |
| `port` | The image, the host and container ports, the URL, and `added_by_runner`. |
| `url` | The URL as given. |

The path digest is computed on the host before the mount. It reads every file once, so a very large target takes time. Symlinks that point outside the tree are not read.

`report.json` also holds `run.operator_notes` and `run.asks`. See [Live runs](live-runs.md).

### Metrics in the report

`report.json` holds a top-level `metrics` object, copied from the `metrics` of the evidence. It is `{}` when the evidence has none and the agent's cost is not known. A recipe names its own metrics in its `AGENTS.md`, and an eval can assert them with a `metric` check.

One metric does not come from the evidence. `cost_usd` is what the agent step cost, in US dollars, and only the runner sets it. Claude Code ends its stream with a `result` line. The runner reads the `total_cost_usd` of the last one and writes that number to `metrics.cost_usd`:

```json
"metrics": {"files_changed": 2, "cost_usd": 0.9236052}
```

- A `cost_usd` in the `metrics` of the evidence is dropped, whether or not the runner knows the cost. An agent cannot state its own cost.
- `cost_usd` is absent when the cost is not known. It is never `0` for unknown. This is the case for Codex, for an ACP or interactive session, for a stream that ended before its `result` line, and for a `total_cost_usd` that is not a finite number of 0 or more.
- The cost is reported whenever the agent started, also when the run fails or the gate refuses the evidence.

When the cost is known, `report.md` shows it with two decimals, on one line after the status:

```
- Agent cost: $0.92
```

When `metrics` holds `scenarios_total`, `report.md` shows one line under the summary:

```
Scenarios: 1 passed, 1 failed, 0 blocked
```

The three numbers are `scenarios_passed`, `scenarios_failed` and `scenarios_blocked`. The `qa/scenarios` recipe writes them: its `tools/scenarios.py summarize` counts the verdicts of `artifacts/scenarios.json`.

The `qa/a11y` recipe writes `a11y_critical`, `a11y_serious`, `a11y_moderate`, `a11y_minor` and `a11y_pages`: its `tools/a11y.py summarize` counts the violating elements of `artifacts/axe.json` by impact. They are in `report.json` only; `report.md` has no line for them.

The `ux/persona-walkthrough` recipe writes `walks`, `walks_completed` and `frictions`: its `tools/personas.py summarize` counts the walks of `artifacts/walks.json`, the ones the persona finished and their frictions. They are in `report.json` only too.

The `ux/design-conformance` recipe writes `screens`, `screens_compared`, `gaps` and `off_token_colors`: the screens of DESIGN.md, the ones with both a capture and a screenshot in `artifacts/screens.json`, their visible gaps, and the colours of the source that are not a token (one finding each). They are in `report.json` only too.

## Runner

```
python -m lab run <recipe> [--scope file] [--agent claude|codex]
    [--target PATH] [--target-repo SRC[@REF] [--with-submodules] [--pr N]]
    [--target-app PATH|SRC[@REF]] [--target-image REF|TAR [--target-port N|HOST:CONTAINER]]
    [--target-url URL] [--prompt TEXT] [--prompt-file FILE]
    [--events FILE|-] [--on-ask MODE] [--dry-run]
```

- Python 3.11+, standard library only.
- Output: `runs/<YYYYMMDD>-<HHMMSS>-<recipe>-<xxxx>/report.md` and `report.json`. `<xxxx>` is 4 random hex digits, see [Evidence and reports](evidence-and-reports.md#run-ids-and-sandbox-names).
- It checks the agent credential, builds the sandbox, applies the network policy from the scope, starts the agent, collects evidence and writes the report.
