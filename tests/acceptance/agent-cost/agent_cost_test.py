"""Acceptance tests for agent-cost: report.json says what the agent cost, from its stream and never from its evidence."""

import json
import os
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
GOLDEN = ROOT / "recipes" / "dev" / "agent-dev" / "evals" / "fixtures" / "golden"

# At the agent's call: writes the golden evidence (unless FAKE_NO_EVIDENCE), with FAKE_CLAIM as its own cost_usd,
# then prints FAKE_STREAM and exits FAKE_AGENT_EXIT.
FAKE_SBX = """#!/usr/bin/env python3
import json, os, shutil, sys
from pathlib import Path
args = sys.argv[1:]
if args[:2] == ["secret", "ls"]:
    print("anthropic")
if args[:2] == ["policy", "ls"]:
    print(json.dumps({"rules": [{"name": "kit:" + args[2], "resource_type": "network", "decision": "allow",
                                 "resources": ["api.anthropic.com:443"]}]}))
if args[:3] == ["policy", "check", "http"]:
    print(json.dumps({"allowed": False}))
    sys.exit(1)
if args[:1] == ["exec"] and "--dangerously-skip-permissions" in args:
    evidence = Path(args[args.index("--workdir") + 1]) / "evidence"
    if not os.environ.get("FAKE_NO_EVIDENCE"):
        shutil.copytree(os.environ["GOLDEN"], evidence, dirs_exist_ok=True)
        if os.environ.get("FAKE_CLAIM"):
            data = json.loads((evidence / "evidence.json").read_text())
            data["metrics"]["cost_usd"] = float(os.environ["FAKE_CLAIM"])
            (evidence / "evidence.json").write_text(json.dumps(data))
    print(os.environ["FAKE_STREAM"], flush=True)
    sys.exit(int(os.environ.get("FAKE_AGENT_EXIT", "0")))
"""

SAY = json.dumps({"type": "assistant", "message": {"content": [{"type": "text", "text": "Done."}]}})


def result(cost: str) -> str:
    """A result line with the keys of a recorded one; `cost` is raw JSON."""
    return ('{"type":"result","subtype":"success","is_error":false,"duration_api_ms":115173,"stop_reason":"end_turn",'
            f'"total_cost_usd":{cost},"usage":{{"input_tokens":28,"output_tokens":14363}},"terminal_reason":"completed"}}')


class AgentCostTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name).resolve()
        (self.tmp / "bin").mkdir()
        (self.tmp / "bin" / "sbx").write_text(FAKE_SBX)
        (self.tmp / "bin" / "sbx").chmod(0o755)
        self.target = self.tmp / "target"
        self.target.mkdir()
        git = ["git", "-C", str(self.target), "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false"]
        (self.target / "calc.py").write_text("x = 1\n")
        for args in (["init", "-q"], ["add", "-A"], ["commit", "-q", "-m", "one"]):
            subprocess.run([*git, *args], check=True, capture_output=True)
        (self.tmp / "task.md").write_text("Change calc.py.\n")

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def run_recipe(self, *stream: str, **env) -> tuple[int, dict, str]:
        runs = Path(tempfile.mkdtemp(prefix="runs-", dir=self.tmp))
        p = subprocess.run(
            [sys.executable, "-m", "lab", "run", "dev/agent-dev", "--target", str(self.target), "--prompt-file", str(self.tmp / "task.md"),
             "--runs-dir", str(runs)],
            cwd=ROOT, capture_output=True, text=True, timeout=300,
            env={**os.environ, "PATH": f"{self.tmp / 'bin'}{os.pathsep}{os.environ['PATH']}", "GOLDEN": str(GOLDEN),
                 "FAKE_STREAM": "\n".join(stream), **env})
        reports = list(runs.glob("*/report.json"))
        self.assertEqual(len(reports), 1, p.stdout[-2000:] + p.stderr[-2000:])
        return p.returncode, json.loads(reports[0].read_text()), (reports[0].parent / "report.md").read_text()

    def test_ac1_ac5_the_cost_of_the_stream(self):
        code, report, md = self.run_recipe(SAY, result("0.9236052"))
        self.assertEqual(code, 0)
        self.assertAlmostEqual(report["metrics"]["cost_usd"], 0.9236052)
        self.assertIn("files_changed", report["metrics"])
        self.assertIn("- Agent cost: $0.92\n", md)

    def test_ac1_the_last_result_line_counts(self):
        _, report, _ = self.run_recipe(result("0.1"), SAY, result("0.4"))
        self.assertAlmostEqual(report["metrics"]["cost_usd"], 0.4)

    def test_ac2_the_evidence_never_sets_the_cost(self):
        _, report, _ = self.run_recipe(SAY, result("0.25"), FAKE_CLAIM="99")
        self.assertAlmostEqual(report["metrics"]["cost_usd"], 0.25)
        _, report, md = self.run_recipe(SAY, FAKE_CLAIM="99")
        self.assertNotIn("cost_usd", report["metrics"])
        self.assertNotIn("Agent cost", md)

    def test_ac3_an_unknown_cost_is_absent(self):
        for stream in ([SAY], [SAY, result('"0.5"')], [SAY, result("-1")], [SAY, result("NaN")], [SAY, result("true")]):
            with self.subTest(stream=stream[-1][:140]):
                _, report, md = self.run_recipe(*stream)
                self.assertIn("files_changed", report["metrics"])
                self.assertNotIn("cost_usd", report["metrics"])
                self.assertNotIn("Agent cost", md)

    def test_ac4_a_failed_run_still_has_its_cost(self):
        code, report, _ = self.run_recipe(SAY, result("0.3"), FAKE_NO_EVIDENCE="1")
        self.assertNotEqual(code, 0)
        self.assertAlmostEqual(report["metrics"]["cost_usd"], 0.3)
        _, report, _ = self.run_recipe(SAY, result("0.3"), FAKE_AGENT_EXIT="1")
        self.assertAlmostEqual(report["metrics"]["cost_usd"], 0.3)

    def test_ac6_the_docs(self):
        docs = (ROOT / "docs" / "recipe-format.md").read_text()
        for needle in ("cost_usd", "total_cost_usd", "Agent cost"):
            self.assertIn(needle, docs)


if __name__ == "__main__":
    unittest.main()
