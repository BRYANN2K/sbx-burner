# agent-cost: report what the agent cost in report.json

## Why
Claude Code ends its stream with the session's cost. burner reads that stream, keeps it in `logs/agent.log` and drops the figure: a real `dev/agent-dev` run spent $0.92 and its report.json has no cost. Whoever starts runs by the dozen needs it. Stipulate already reads `metrics.cost_usd` of report.json to hold a spec's budget and the day's budget; without it every sandboxed step counts as free and no budget ever stops anything.

`metrics` is copied from the evidence the agent writes. The cost must come from the runner, not from what the agent says about itself.

## Scope
- After the agent step, report.json has `metrics.cost_usd`: the `total_cost_usd` of the last `result` line of Claude Code's stream, a number in US dollars.
- The runner is the only source. A `cost_usd` in the evidence's `metrics` is dropped, whether or not the runner knows the cost.
- When the cost is not known, `metrics` has no `cost_usd`: Codex, an ACP or interactive session, a stream that ended before its result, a value that is not a finite number of 0 or more. Never 0 for unknown.
- The cost is reported whenever report.json is written after the agent started, also when the run fails or its evidence is refused by the gate.
- report.md shows one line after the status: `- Agent cost: $0.92` (two decimals; no line when unknown).
- docs/recipe-format.md, "Metrics in the report": what `cost_usd` is, that the runner sets it, and when it is absent.

## Out of scope
- Tokens, a price table for Codex, the cost of ACP sessions.
- A budget or a limit in burner.
- `burner status` and the TUI.

## Acceptance criteria (EARS)
- AC-1: When Claude Code's stream has a result line with `total_cost_usd`, the runner shall write that number to `metrics.cost_usd` of report.json, beside the evidence's own metrics.
- AC-2: If the evidence's metrics hold a `cost_usd`, then report.json shall not have that value: it has the runner's, or none.
- AC-3: If the stream has no usable cost, then report.json shall have no `metrics.cost_usd`.
- AC-4: If the agent leaves no evidence or exits non-zero after its result line, then report.json shall still have `metrics.cost_usd`.
- AC-5: When the cost is known, report.md shall have the line `- Agent cost: $` with two decimals, and no such line when it is unknown.
- AC-6: When a reader opens docs/recipe-format.md, it shall explain `cost_usd`, its source and when it is absent.

## How it is tested
A fake sbx succeeds at every call. At the agent's call it writes the golden evidence of agent-dev's eval and prints a stream whose last line has the shape recorded from a real run.
- AC-1, AC-5: a run whose result line says 0.9236052
  → `metrics.cost_usd` is 0.9236052, the evidence's `files_changed` is still there, report.md has `- Agent cost: $0.92`.
- AC-1: two result lines → the last one counts.
- AC-2: the evidence claims `cost_usd: 99`
  → With a result line: the runner's value. Without: no key.
- AC-3: no result line, then `total_cost_usd` as text, negative, NaN and true
  → No key, no line in report.md.
- AC-4: no evidence, then an agent that exits 1
  → The cost is there and the run still fails as today.
- AC-6: the docs.

## Builders' latitude
- Decide alone: where the value is read (the stream handler or the log), its name inside the runner.
- Park: a new key elsewhere in report.json, a change to the events.

## Risks and rollback
- An additive key. Rollback: revert the merge commit.
