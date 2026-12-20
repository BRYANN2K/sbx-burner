"""Unit tests for the qa category, report metrics and recipes/qa/scenarios/tools/scenarios.py."""

import importlib.util
import json
from pathlib import Path

import pytest

from lab import recipe, report
from lab.evidence import GateResult

ROOT = Path(__file__).resolve().parent.parent
TOOL = ROOT / "recipes" / "qa" / "scenarios" / "tools" / "scenarios.py"
RUN = {"id": "r1", "recipe": "qa/scenarios", "agent": "claude", "status": "done"}


@pytest.fixture(scope="module")
def tool():
    spec = importlib.util.spec_from_file_location("qa_scenarios_tool", TOOL)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def write(tmp_path, content) -> str:
    path = tmp_path / "in.json"
    path.write_text(content if isinstance(content, str) else json.dumps(content), encoding="utf-8")
    return str(path)


def result(sid: str, verdict: str) -> dict:
    return {"id": sid, "scenario": sid, "verdict": verdict, "steps": [], "screenshot": "", "console_errors": [], "note": ""}


def evidence(**extra) -> dict:
    return {
        "schema_version": "1",
        "recipe": "qa/scenarios",
        "summary": "s",
        "tools_run": [],
        "findings": [],
        "hypotheses": [],
        "artifacts": [],
    } | extra


def test_qa_is_a_category_that_needs_no_scope():
    assert "qa" in recipe.CATEGORIES
    assert "qa" not in recipe.SCOPE_REQUIRED_CATEGORIES


def test_plan_numbers_from_one_and_keeps_one_line_per_scenario(tool):
    assert tool.plan({"command": "make try", "scenarios": ["Open /.", "Click Save:\n  Saved shows."]}) == [
        "S1. Open /.",
        "S2. Click Save: Saved shows.",
    ]
    assert tool.plan(["One."]) == ["S1. One."]


@pytest.mark.parametrize("data", [[], {"scenarios": []}, {"command": "x"}, "text", [""], ["ok", 3]])
def test_plan_refuses_unusable_input(tool, data):
    with pytest.raises(tool.BadInput):
        tool.plan(data)


def test_summarize_counts_each_verdict(tool):
    counts = tool.summarize([result("S1", "pass"), result("S2", "fail"), result("S3", "blocked"), result("S4", "pass")])
    assert counts == {"scenarios_total": 4, "scenarios_passed": 2, "scenarios_failed": 1, "scenarios_blocked": 1}
    assert tool.summarize([])["scenarios_total"] == 0


@pytest.mark.parametrize(
    "data",
    [[result("S1", "maybe")], [result("S1", "pass"), result("S1", "fail")], {"id": "S1"}, ["S1"], [{"verdict": "pass"}]],
)
def test_summarize_refuses_bad_results(tool, data):
    with pytest.raises(tool.BadInput):
        tool.summarize(data)


def test_main_exit_codes_and_streams(tool, tmp_path, capsys):
    assert tool.main(["plan", write(tmp_path, ["One.", "Two."])]) == 0
    assert capsys.readouterr().out == "S1. One.\nS2. Two.\n"
    assert tool.main(["summarize", write(tmp_path, [result("S1", "pass")])]) == 0
    assert json.loads(capsys.readouterr().out)["scenarios_passed"] == 1
    for argv in (["plan", write(tmp_path, "not json {")], ["plan", str(tmp_path / "missing.json")], ["plan"], ["nope", "x"]):
        assert tool.main(argv) == 2
        captured = capsys.readouterr()
        assert captured.err.strip() and not captured.out


def test_report_copies_metrics_and_shows_the_scenario_line():
    metrics = {"scenarios_total": 3, "scenarios_passed": 1, "scenarios_failed": 1, "scenarios_blocked": 1}
    built = report.build(RUN, GateResult(evidence=evidence(metrics=metrics)))
    assert built["metrics"] == metrics
    assert "Scenarios: 1 passed, 1 failed, 1 blocked" in report.render_markdown(built)


def test_report_without_scenario_metrics_has_no_scenario_line():
    plain = report.build(RUN, GateResult(evidence=evidence()))
    assert plain["metrics"] == {}
    assert "Scenarios:" not in report.render_markdown(plain)
    other = report.build(RUN, GateResult(evidence=evidence(metrics={"alerts_total": 7})))
    assert other["metrics"] == {"alerts_total": 7}
    assert "Scenarios:" not in report.render_markdown(other)
