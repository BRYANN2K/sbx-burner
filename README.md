<p align="center"><img src="docs/assets/banner.png" alt="burner" width="100%"></p>

**burner runs coding agents inside disposable Docker Sandboxes to work through security recipes, and hands you a report with proof.**

- **Recipes.** 11 DevSecOps, 7 pentest and 2 QA recipes: pick one, give it a target and a scope, get findings.
- **Sandboxes.** Each run lives in its own `sbx` VM. Burn it when the run ends, or keep it to look around.
- **Subscriptions, not API keys.** You sign in once through `sbx run <agent>`. Credentials stay on the host.
- **One TUI.** Setup, scope, agent, model, plan, live view and reports all happen in `burner`. Every screen has a CLI equivalent.

## Install

```sh
curl -fsSL https://raw.githubusercontent.com/BRYANN2K/sbx-burner/main/install.sh | sh
burner
```

The script checks the cosign signature and the sha256 before it installs. Other options: [docs/install.md](docs/install.md).

Requirements:

- macOS or Linux, arm64 or amd64.
- [Docker Sandboxes (`sbx`)](https://docs.docker.com/ai/sandboxes/install/).
- python3 3.11 or newer and git. The setup screen checks for them.

The first `burner` launch opens setup. It checks the machine, connects your agents and saves your defaults.

## Tour

### Live run

![A finished webapp-blackbox run: steps on the left, agent output in the middle, findings and network status on the right.](docs/assets/run.png)

Steps, agent activity, findings, and which hosts are in scope or blocked, all in one view.

### Home

![Home screen with categories, recipes and agent status.](docs/assets/home.png)

Categories, recipes and the status of each agent.

### Scope

![Scope form with targets, authorization, techniques and a risky group.](docs/assets/scope.png)

Targets, authorization, allowed techniques, and a separate group for risky ones.

### Flow

![The run flow: target, scope, agent, mode, model, permissions, notes, plan.](docs/assets/model.png)

Target, scope, agent, mode, model, permissions, notes, then plan.

### Plan

![Dry-run plan listing the sandbox, allowed hosts and every step.](docs/assets/plan.png)

A dry run of every step before anything runs. Choose burn or keep for the sandbox afterwards.

## Recipes

Linux variants are beta. macOS variants are planned.

| Category | Recipe | What it does |
| --- | --- | --- |
| pentest | `web-recon` | Maps the attack surface of in-scope web hosts. |
| pentest | `webapp-blackbox` | Black-box test of a web app: auth, session, access control, injection. |
| pentest | `api-greybox` | Grey-box API test with two users; proves broken authorization. |
| pentest | `whitebox-review` | Source review with reachability, a trace and a fix diff per finding. |
| pentest | `dast-light` | Passive ZAP baseline scan, then manual confirmation of each alert. |
| pentest | `binary-blackbox` | Black-box analysis of a Linux binary. |
| pentest | `bug-bounty` | Authorized testing of one bug-bounty program. |
| devsecops | `secrets-scan` | Finds leaked credentials in a repo and its history with gitleaks. |
| devsecops | `sast-semgrep` | Static analysis with semgrep; every hit is checked against the code. |
| devsecops | `sca-osv` | Known dependency vulnerabilities from lockfiles with osv-scanner. |
| devsecops | `container-scan` | Scans a Dockerfile context or image with trivy and grype. |
| devsecops | `iac-scan` | Terraform, Kubernetes and Dockerfile misconfigurations. |
| devsecops | `sbom-sign` | CycloneDX and SPDX SBOMs, signed with a throwaway cosign key. |
| devsecops | `license-compliance` | Checks SBOM licences against an allow, review and deny policy. |
| devsecops | `supply-chain-risk` | Dependency risk: install scripts, floating versions, look-alikes. |
| devsecops | `pr-security-review` | Reviews a pull request diff; reports only proven issues. |
| devsecops | `fuzzing` | Fuzzes C and Go harnesses, then dedupes and classifies crashes. |
| devsecops | `gate` | Runs secrets, SCA, SAST, IaC and licence checks; decides pass or fail. |
| dev | `agent-dev` | A coding agent does a task on a copy of your repository and returns a patch. |
| qa | `a11y` | Checks pages with axe-core (WCAG 2.2 A and AA) and a keyboard pass. |
| qa | `scenarios` | Plays a spec's try scenarios in a real browser; one verdict per scenario. |
| ux | `design-conformance` | Compares each built screen to its capture in DESIGN.md; reports each colour that is not a design token. |
| ux | `persona-walkthrough` | Walks the product's journeys as each of its personas; each friction is an `info` finding. |

Nine `apple` recipes (iOS audit, Mach-O triage, Xcode CI and others) are planned and need [macsbx](https://github.com/BRYANN2K/macsbx). Details: [docs/roadmap.md](docs/roadmap.md).

## Agents

Sign in once with `sbx run <agent> <folder>`, then quit. sbx keeps the credential on the host.

| Agent | Sign-in | ACP live view |
| --- | --- | --- |
| claude | `sbx run claude <folder>`, with your plan | yes |
| codex | `sbx run codex <folder>`, with your plan | yes |
| cursor | `sbx run cursor <folder>`, with your plan | yes |
| devin | `sbx run devin <folder>` | yes |
| opencode | `sbx run opencode <folder>`, providers set in OpenCode | yes |

Pass `--acp` to drive the agent over the Agent Client Protocol. `burner acp agents` lists the wired agents. Devin keeps a real token inside the sandbox; read [Scope and safety](docs/scope-and-safety.md#credentials) first.

## Try a pull request's scenarios

`qa/scenarios` plays the scenarios a spec asks you to try by hand. Put them in a JSON file, a list of strings or a Stip try block (`{"command": "...", "scenarios": ["Open / and read hi.", "Failure path: an empty name is refused."]}`), and point the recipe at the app:

```sh
python -m lab run qa/scenarios --target-app ./my-app --app-cmd "python3 -m http.server 8000" --app-port 8000 --prompt-file try.json
```

The agent starts nothing itself: burner runs the app in the sandbox, the agent drives Chromium through Playwright against it and never edits it. Each scenario gets a verdict, `pass`, `fail` or `blocked`, with the steps taken, a screenshot, the console errors and the failed requests. `report.md` shows `Scenarios: <p> passed, <f> failed, <b> blocked`, `report.json` holds the counts under `metrics`, and each failed scenario is a finding. No scope file is needed for `--target-app`. Details: [recipes/qa/scenarios/RECIPE.md](recipes/qa/scenarios/RECIPE.md).

## Check a page's accessibility

`qa/a11y` runs [axe-core](https://github.com/dequelabs/axe-core) on the pages you list, then walks each one with Tab and Shift+Tab. Put the paths in a JSON file, `{"pages": ["/", "/settings"]}` or a plain list, and point the recipe at the app. Without the file it checks `/`.

```sh
python -m lab run qa/a11y --target-app ./my-app --app-cmd "python3 -m http.server 8000" --app-port 8000 --prompt-file pages.json
```

burner runs the app in the sandbox; the agent opens each page in Chromium through Playwright, reads it and never edits it. Each critical or serious violation is a finding with its rule id, its selector, its impact and a screenshot. Moderate and minor ones are counted only. `report.json` holds the counts under `metrics`: `a11y_critical`, `a11y_serious`, `a11y_moderate`, `a11y_minor` (violating elements, not rules) and `a11y_pages`. Controls the keyboard cannot reach, or that show no focus, come back as hypotheses for a human to check. axe-core finds only what a rule can see, about a third of WCAG issues: a clean run is not a conformance claim. Playwright and axe-core are fixed by version, not yet by content hash: the install step warns about it and prints the image digest and the tarball's sha512 to record in `tools/install.sh`. No scope file is needed for `--target-app`. Details: [recipes/qa/a11y/RECIPE.md](recipes/qa/a11y/RECIPE.md).

## Walk a journey as a persona

`ux/persona-walkthrough` plays the users your PRODUCT.md describes. It reads the personas (each `### Persona: <name>` heading, usually under `## Users`: goal, digital ease, device, accessibility needs, patience, language) and the journeys (the other `###` headings under `## MVP`), then walks each journey as each persona, in a real browser:

```sh
python -m lab run ux/persona-walkthrough --target-app ./my-app --app-cmd "python3 -m http.server 8000" --app-port 8000 --prompt-file PRODUCT.md
```

burner runs the app in the sandbox; the agent drives Chromium through Playwright against it, keeps to what the persona knows and can do, and never edits the app. For each walk it records whether the persona finished, the number of steps, and each friction with its step, a short quote of what the persona would say and a screenshot. `report.json` holds `walks`, `walks_completed` and `frictions` under `metrics`. The persona is played by a model, not by a real user: every friction is a finding of severity `info` and informs only. Read the screenshot before you act on one, and block nothing on it. The agent walks every persona on every journey in the file, so give it only the ones you want. To see what it will read, run `python3 recipes/ux/persona-walkthrough/tools/personas.py list PRODUCT.md`. No scope file is needed for `--target-app`. Details: [recipes/ux/persona-walkthrough/RECIPE.md](recipes/ux/persona-walkthrough/RECIPE.md).

## Compare the screens to the design

`ux/design-conformance` checks the built screens against your DESIGN.md. It reads the colour tokens (the hex values under `colors` in the frontmatter) and the screens (each `###` heading under `## Screens`: the first image of the section is the capture, and the lines `- Empty:`, `- Loading:` and `- Error:` say what each state shows):

```sh
python -m lab run ux/design-conformance --target-app ./my-app --app-cmd "python3 -m http.server 8000" --app-port 8000 --prompt-file DESIGN.md
```

burner runs the app in the sandbox; the agent opens each screen in Chromium through Playwright, takes a screenshot of it and of each state it can reach, puts it next to the capture and never edits the app. A capture's path is relative to the folder given with `--target-app`, and the capture must be in it. `artifacts/screens.json` holds one entry per screen with the capture, the screenshot, the states and each visible gap with both images. A gap is a model's reading of two images: it informs only and is never a finding. Then the agent scans the app's source for hex colours: each one that is not a token is a finding of severity `low` with its file and line. The scan reads `#rgb` and `#rrggbb` only, not `rgb()`, `hsl()` or named colours. `report.json` holds `screens`, `screens_compared`, `gaps` and `off_token_colors` under `metrics`. To see what it will read, or to scan your source without a sandbox:

```sh
python3 recipes/ux/design-conformance/tools/design.py screens DESIGN.md
python3 recipes/ux/design-conformance/tools/design.py tokens DESIGN.md
python3 recipes/ux/design-conformance/tools/design.py colors DESIGN.md ./my-app/src
```

No scope file is needed for `--target-app`. Details: [recipes/ux/design-conformance/RECIPE.md](recipes/ux/design-conformance/RECIPE.md).

## Get a change as a patch

`dev/agent-dev` is a plain coding agent in a sandbox. Write the task in a file, point the recipe at your repository, a folder or `owner/repo@branch`:

```
python -m lab run dev/agent-dev --target ./my-repo --prompt-file TASK.md
```

Your repository is mounted read-only. The agent copies it, with its git history, runs the project's tests, makes the change in small diffs, runs the tests again and writes every change, new files included, to `evidence/artifacts/changes.patch`. It never pushes and never commits to your repository, reads no credentials, and names any dependency it adds in `evidence/artifacts/summary.md`. When the task asks for a final JSON reply, that JSON alone is in `evidence/artifacts/reply.json`. `report.json` holds `tests_failed_after` under `metrics`: `0` when every test passes, `-1` when the tests could not run. Read the patch, then apply it on the commit the target was at:

```
python3 recipes/dev/agent-dev/tools/devpatch.py stats runs/<id>/evidence/artifacts/changes.patch
git apply runs/<id>/evidence/artifacts/changes.patch
```

`stats` prints the files the patch touches and its added and removed line counts. `devpatch.py make WORKDIR OUT` writes the same kind of patch from any git checkout, against its HEAD. The sandbox downloads nothing during the task, so a project whose tests install packages cannot run them there. A task file to start from: [recipes/dev/agent-dev/fixtures/TASK.example.md](recipes/dev/agent-dev/fixtures/TASK.example.md). No scope file is needed. Details: [recipes/dev/agent-dev/RECIPE.md](recipes/dev/agent-dev/RECIPE.md).

## Preview a pull request

`burner preview APP` starts an app (a folder or `owner/repo@branch`) in a disposable sandbox and publishes it on `127.0.0.1` only, so you can try a branch without running its code on your machine. It prints the URL and the `sbx rm --force` command that stops it. Details: [docs/preview.md](docs/preview.md).

## Run a command in a sandbox

`burner exec APP --cmd CMD` copies a folder into a disposable sandbox, installs its dependencies there, runs one command (a test suite, a check script) with no agent, and returns its exit code and output in `exec.json`. The sandbox is always removed at the end. Details: [docs/exec.md](docs/exec.md).

## Safety

- Pentest recipes need a scope file. burner refuses to start without one.
- The scope says `own-lab` or `written` authorization. A third-party target needs a written reference.
- The sandbox network is deny-all. Only the scope hosts and the agent's API host are allowed.
- Secrets stay in sbx. The sandbox sees a placeholder.
- burner never writes sbx credentials.
- Findings need evidence: a command, its output, a file.

Use burner for defensive work and authorized testing only. Full rules: [docs/scope-and-safety.md](docs/scope-and-safety.md).

## CLI

The plan screen prints the exact command for the run you configured. A few more:

```sh
burner run pentest/webapp-blackbox --scope scope.yaml --agent claude
burner run devsecops/secrets-scan --target . --dry-run
burner run devsecops/gate --target . --keep --acp
burner list
burner scope scope.yaml --host app.example.com
burner sandboxes
burner burn --kept
burner doctor
burner update
```

`burner --help` lists every flag.

## Docs

- [Getting started](docs/getting-started.md)
- [Install](docs/install.md)
- [Scope and safety](docs/scope-and-safety.md)
- [Live runs](docs/live-runs.md)
- [Preview: try a pull request's app in a sandbox](docs/preview.md)
- [Exec: run one command in a sandbox](docs/exec.md)
- [Recipe format](docs/recipe-format.md) and [writing a recipe](docs/writing-a-recipe.md)
- [Evidence and reports](docs/evidence-and-reports.md)
- [Roadmap](docs/roadmap.md)

## Project

- [Contributing](CONTRIBUTING.md): Conventional Commits and a DCO sign-off.
- [Security policy](SECURITY.md): acceptable use and how to report a vulnerability.
- [Code of conduct](CODE_OF_CONDUCT.md).
- License: [Apache-2.0](LICENSE).
