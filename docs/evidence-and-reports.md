# Evidence and reports

No proof, no finding. A claim without evidence goes to the hypotheses list.

## Findings

Each finding in the report has:

| Field | Content |
|---|---|
| `id` | Stable id, for example `F-001`. |
| `title` | One line. |
| `severity` | CVSS v3.1 or v4.0 vector and score, or a recipe-defined scale. State which. |
| `scope_ref` | The target from the scope file. |
| `description` | What is wrong, in plain words. |
| `proof` | What proves it. See below. |
| `impact` | What an attacker gains. |
| `fix` | A concrete remediation. |

## What counts as proof

Proof lets a reader reproduce the finding. Accepted forms:

- the exact command and its output,
- the HTTP request and response,
- a file, log excerpt or tool report with a hash,
- a failing test or a minimal reproduction.

A screenshot alone is not proof. A scanner line alone is not proof. Confirm the result by hand and record how.

## Hypotheses

Leads without proof are listed separately as `hypotheses`, with what was tried and what is missing. They never get a severity.

## Redaction

Reports are redacted before they are written:

- Secrets and tokens are masked, with the first and last characters kept so a human can match them.
- Personal data is removed or masked.
- Hosts outside the scope never appear.

## Report files

```
runs/<YYYYMMDD>-<HHMMSS>-<recipe>-<xxxx>/
├── report.md     # for people
├── report.json   # for tools
└── evidence/     # raw artifacts the report cites
```

## Run ids and sandbox names

Every run has an id, and the run folder has the id's name:

| | Shape | Example |
| --- | --- | --- |
| Run id, run folder | `<YYYYMMDD>-<HHMMSS>-<recipe>-<xxxx>` | `20261222-014805-agent-dev-3f9a` |
| Sandbox | `lab-<recipe>-<HHMMSS>-<xxxx>` | `lab-agent-dev-014805-3f9a` |
| Snapshot, for a recipe that asks for one | `lab-<recipe>:<YYYYMMDD>-<HHMMSS>-<xxxx>` | `lab-agent-dev:20261222-014805-3f9a` |

- `<YYYYMMDD>-<HHMMSS>` is the local time the run was planned and `<recipe>` is the recipe's name without its category.
- `<xxxx>` is 4 random hex digits, the same in the id, the sandbox and the snapshot of one run. Two runs of one recipe started in the same second, with the same `--runs-dir`, get different digits: each has its own run folder and its own sandbox.
- In the sandbox's name, `lab-<recipe>` is cut at 48 characters.
- The id is the `id` under `run` in `report.json`, next to `sandbox`, and the `run_id` of every event. To find the folder of a run you started, read it from the plan (`run dir:`) or from the `report` path of the `done` event. Do not search for `*-<recipe>`: the digits come last.
- `burner exec` uses the same shape with `exec` in place of the recipe: `<YYYYMMDD>-<HHMMSS>-exec-<xxxx>` and `lab-exec-<HHMMSS>-<xxxx>`. A preview has no digits: `<YYYYMMDD>-<HHMMSS>-preview` and `lab-preview-<HHMMSS>`.
- Run folders made before the digits (`<YYYYMMDD>-<HHMMSS>-<recipe>`) stay as they are and can live next to the new ones. `burner` still finds their sandbox, `lab-<recipe>-<HHMMSS>`.

A run only removes its own sandbox. If `sbx create` answers that the name exists already, the sandbox belongs to another run: the run fails at the step `create`, says so with the sandbox's name, and calls no `sbx rm`, with or without `--keep`. After any other failure of `sbx create`, or a timeout, the run removes its sandbox as usual, because the create may have left one. With `--keep`, a run is listed by `burner sandboxes` only when its own `sbx create` succeeded, so `burner burn` never reaches a sandbox of another run. `burner models --refresh` follows the same rule for its sandbox, `lab-models-<agent>-<HHMMSS>-<xxxx>`.

`report.json` has these top-level keys: `recipe`, `agent`, `scope`, `started`, `finished`, `findings`, `hypotheses`, `contacts`. <!-- TODO(verify): align key names with the runner schema once lab/ lands. -->

`report.md` mirrors it: summary, scope, findings, hypotheses, contacts, appendix.

## Reports come from evidence

The reporter writes only from the evidence directory. It does not add claims the evidence does not support.

## Evals

Each recipe has evals. An eval runs the recipe against a known target and checks that:

- every expected finding appears,
- each has proof,
- no unproven item has a severity,
- no out-of-scope contact is logged.

## Retention

`runs/` is git-ignored. Do not commit run output. Clean up with `rm -r runs/<run>`.
