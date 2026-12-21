import json

from lab import agent_stream, report
from lab.evidence import GateResult

RUN = {"id": "r1", "recipe": "dev/agent-dev", "agent": "claude", "status": "completed"}


def _result(cost) -> str:
    return json.dumps({"type": "result", "subtype": "success", "total_cost_usd": cost})


def _evidence(**over):
    base = {
        "schema_version": "1",
        "recipe": "dev/agent-dev",
        "summary": "s",
        "tools_run": [],
        "findings": [],
        "hypotheses": [],
        "artifacts": [],
    }
    base.update(over)
    return base


def test_claude_result_line_gives_the_cost():
    read = agent_stream.cost_reader("claude")
    assert read(_result(0.9236052)) == (True, 0.9236052)
    assert read(_result(0)) == (True, 0.0)
    assert read(_result(3)) == (True, 3.0)


def test_other_lines_are_not_result_lines():
    read = agent_stream.cost_reader("claude")
    for line in ("", "not json", "[1]", json.dumps({"type": "assistant", "total_cost_usd": 1.0})):
        assert read(line) == (False, None)


def test_an_unusable_cost_is_unknown():
    read = agent_stream.cost_reader("claude")
    for raw in ('"0.5"', "-1", "NaN", "Infinity", "true", "null", "[1]"):
        assert read('{"type":"result","total_cost_usd":' + raw + "}") == (True, None), raw
    assert read('{"type":"result"}') == (True, None)


def test_only_claude_has_a_cost():
    assert agent_stream.cost_reader("codex")(_result(0.5)) == (False, None)


def test_report_takes_the_runner_cost_and_drops_the_evidence_claim():
    gated = GateResult(evidence=_evidence(metrics={"files_changed": 2, "cost_usd": 99}))
    built = report.build(RUN, gated, cost_usd=0.9236052)
    assert built["metrics"] == {"files_changed": 2, "cost_usd": 0.9236052}
    assert "- Status: completed\n- Agent cost: $0.92\n" in report.render_markdown(built)
    unknown = report.build(RUN, gated)
    assert unknown["metrics"] == {"files_changed": 2}
    assert "Agent cost" not in report.render_markdown(unknown)
    assert gated.evidence["metrics"]["cost_usd"] == 99


def test_report_without_evidence_metrics_still_has_the_cost(tmp_path):
    written = report.write(tmp_path, RUN, GateResult(evidence=_evidence()), cost_usd=0.3)
    assert written["metrics"] == {"cost_usd": 0.3}
    assert json.loads((tmp_path / "report.json").read_text())["metrics"] == {"cost_usd": 0.3}
