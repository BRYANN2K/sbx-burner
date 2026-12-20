"""Acceptance tests for qa-scenarios: the qa category and the recipes/qa/scenarios recipe, without a sandbox."""

import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


def repo_root() -> Path:
    """The repository holding this test: drafts live in .stip/drafts/<id>/tests/, builds copy the tests to tests/acceptance/<id>/."""
    for parent in Path(__file__).resolve().parents:
        if (parent / ".stip" / "config.json").is_file():
            return parent
    raise AssertionError(f"no repository with .stip/config.json above {__file__}")


ROOT = repo_root()
RECIPE = ROOT / "recipes" / "qa" / "scenarios"
TOOL = RECIPE / "tools" / "scenarios.py"
sys.path.insert(0, str(ROOT))


def run(*argv: str, cwd: Path = ROOT) -> subprocess.CompletedProcess:
    env = dict(os.environ, PYTHONPATH=str(ROOT))
    return subprocess.run([*argv], cwd=cwd, env=env, capture_output=True, text=True, timeout=120)


def frontmatter(path: Path) -> str:
    text = path.read_text(encoding="utf-8")
    match = re.match(r"---\n(.*?)\n---\n", text, re.S)
    if not match:
        raise AssertionError(f"{path} has no frontmatter")
    return match.group(1)


class Category(unittest.TestCase):
    def test_ac1_qa_is_a_category_without_required_scope(self):
        from lab import recipe

        self.assertIn("qa", recipe.CATEGORIES)
        self.assertNotIn("qa", recipe.SCOPE_REQUIRED_CATEGORIES)
        doc = (ROOT / "docs" / "recipe-format.md").read_text(encoding="utf-8")
        section = doc.split("## Categories", 1)[1].split("\n## ", 1)[0]
        self.assertIn("`qa`", section)


class Recipe(unittest.TestCase):
    def test_ac2_lint_passes_with_the_recipe(self):
        for name in ("RECIPE.md", "recipe.yaml", "AGENTS.md", "run.py"):
            self.assertTrue((RECIPE / name).is_file(), f"recipes/qa/scenarios/{name} is missing")
        self.assertTrue(TOOL.is_file(), "recipes/qa/scenarios/tools/scenarios.py is missing")
        self.assertTrue(any((RECIPE / "skills").rglob("SKILL.md")), "no skill under recipes/qa/scenarios/skills/")
        meta = frontmatter(RECIPE / "RECIPE.md")
        self.assertRegex(meta, r"(?m)^category:\s*qa\s*$")
        self.assertRegex(meta, r"(?m)^risk:\s*low\s*$")
        self.assertRegex(meta, r"(?m)^status:\s*beta\s*$")
        one = run(sys.executable, "-m", "lab", "lint", "qa/scenarios")
        self.assertEqual(one.returncode, 0, one.stdout + one.stderr)
        everything = run(sys.executable, "-m", "lab", "lint")
        self.assertEqual(everything.returncode, 0, everything.stdout + everything.stderr)

    def test_ac3_eval_passes_on_its_golden_fixture(self):
        proc = run(sys.executable, "-m", "lab", "eval", "qa/scenarios")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("qa/scenarios", proc.stdout + proc.stderr)
        eval_yaml = "\n".join(p.read_text(encoding="utf-8") for p in (RECIPE / "evals").rglob("*.yaml"))
        self.assertIn("scenarios_total", eval_yaml)
        self.assertIn("artifacts/scenarios.json", eval_yaml)

    def test_ac4_dry_run_with_an_app_and_the_scenarios(self):
        with tempfile.TemporaryDirectory() as tmp:
            app = Path(tmp) / "app"
            app.mkdir()
            (app / "index.html").write_text("hi\n", encoding="utf-8")
            try_file = Path(tmp) / "try.json"
            try_file.write_text(json.dumps({"command": "", "scenarios": ["Open / and read hi."]}), encoding="utf-8")
            proc = run(
                sys.executable, "-m", "lab", "run", "qa/scenarios",
                "--target-app", str(app), "--app-cmd", "python3 -m http.server 8000", "--app-port", "8000",
                "--prompt-file", str(try_file), "--runs-dir", str(Path(tmp) / "runs"), "--dry-run",
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            self.assertIn("Plan for qa/scenarios", proc.stdout)
            self.assertFalse((Path(tmp) / "runs").exists() and any((Path(tmp) / "runs").rglob("report.json")))


class Plan(unittest.TestCase):
    def write(self, tmp: str, name: str, content: str) -> Path:
        path = Path(tmp) / name
        path.write_text(content, encoding="utf-8")
        return path

    def test_ac5_plan_numbers_a_try_block(self):
        with tempfile.TemporaryDirectory() as tmp:
            block = {"command": "make try", "scenarios": ["Open / and read hi.", "Click Save: Saved shows.", "Failure path: an empty name is refused."]}
            proc = run(sys.executable, str(TOOL), "plan", str(self.write(tmp, "try.json", json.dumps(block))))
            self.assertEqual(proc.returncode, 0, proc.stderr)
            lines = [line for line in proc.stdout.splitlines() if line.strip()]
            self.assertEqual(lines, ["S1. Open / and read hi.", "S2. Click Save: Saved shows.", "S3. Failure path: an empty name is refused."])

    def test_ac5_plan_reads_a_plain_list(self):
        with tempfile.TemporaryDirectory() as tmp:
            proc = run(sys.executable, str(TOOL), "plan", str(self.write(tmp, "list.json", json.dumps(["One.", "Two."]))))
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual([line for line in proc.stdout.splitlines() if line.strip()], ["S1. One.", "S2. Two."])

    def test_ac5_plan_refuses_empty_or_broken_input(self):
        with tempfile.TemporaryDirectory() as tmp:
            for name, content in (("empty.json", json.dumps({"scenarios": []})), ("broken.json", "not json {")):
                proc = run(sys.executable, str(TOOL), "plan", str(self.write(tmp, name, content)))
                self.assertEqual(proc.returncode, 2, f"{name}: {proc.stdout}{proc.stderr}")
                self.assertTrue(proc.stderr.strip(), f"{name}: no message on stderr")


RUN = {"id": "20261220-000000-qa-scenarios", "recipe": "qa/scenarios", "agent": "claude", "status": "done"}


def result(sid: str, verdict: str) -> dict:
    return {"id": sid, "scenario": f"scenario {sid}", "verdict": verdict, "steps": ["goto /"], "screenshot": f"artifacts/{sid}.png", "console_errors": [], "note": ""}


class Summarize(unittest.TestCase):
    def summarize(self, results) -> subprocess.CompletedProcess:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "scenarios.json"
            path.write_text(json.dumps(results), encoding="utf-8")
            return run(sys.executable, str(TOOL), "summarize", str(path))

    def test_ac6_counts_each_verdict(self):
        proc = self.summarize([result("S1", "pass"), result("S2", "fail"), result("S3", "blocked"), result("S4", "pass")])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(
            json.loads(proc.stdout),
            {"scenarios_total": 4, "scenarios_passed": 2, "scenarios_failed": 1, "scenarios_blocked": 1},
        )

    def test_ac6_refuses_an_unknown_verdict_or_a_repeated_id(self):
        for results in ([result("S1", "maybe")], [result("S1", "pass"), result("S1", "fail")]):
            proc = self.summarize(results)
            self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
            self.assertTrue(proc.stderr.strip())


class Report(unittest.TestCase):
    def evidence(self, **extra) -> dict:
        ev = {
            "schema_version": "1",
            "recipe": "qa/scenarios",
            "summary": "2 scenarios played.",
            "tools_run": [],
            "findings": [],
            "hypotheses": [],
            "artifacts": [],
        }
        ev.update(extra)
        return ev

    def test_ac7_report_json_carries_the_metrics(self):
        from lab import report
        from lab.evidence import GateResult

        metrics = {"scenarios_total": 3, "scenarios_passed": 1, "scenarios_failed": 1, "scenarios_blocked": 1}
        built = report.build(RUN, GateResult(evidence=self.evidence(metrics=metrics)))
        self.assertEqual(built["metrics"], metrics)
        empty = report.build(RUN, GateResult(evidence=self.evidence()))
        self.assertEqual(empty["metrics"], {})

    def test_ac7_report_md_shows_the_scenario_line(self):
        from lab import report
        from lab.evidence import GateResult

        render = report.render_markdown
        metrics = {"scenarios_total": 3, "scenarios_passed": 1, "scenarios_failed": 1, "scenarios_blocked": 1}
        built = report.build(RUN, GateResult(evidence=self.evidence(metrics=metrics)))
        self.assertIn("Scenarios: 1 passed, 1 failed, 1 blocked", render(built))
        plain = report.build(RUN, GateResult(evidence=self.evidence()))
        self.assertNotIn("Scenarios:", render(plain))


if __name__ == "__main__":
    unittest.main()
