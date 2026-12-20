"""Acceptance tests for qa-a11y: the recipes/qa/a11y recipe, without a sandbox."""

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
RECIPE = ROOT / "recipes" / "qa" / "a11y"
TOOL = RECIPE / "tools" / "a11y.py"


def run(*argv: str) -> subprocess.CompletedProcess:
    env = dict(os.environ, PYTHONPATH=str(ROOT))
    return subprocess.run([*argv], cwd=ROOT, env=env, capture_output=True, text=True, timeout=120)


def frontmatter(path: Path) -> str:
    match = re.match(r"---\n(.*?)\n---\n", path.read_text(encoding="utf-8"), re.S)
    if not match:
        raise AssertionError(f"{path} has no frontmatter")
    return match.group(1)


def write(tmp: str, name: str, content: str) -> Path:
    path = Path(tmp) / name
    path.write_text(content, encoding="utf-8")
    return path


class Recipe(unittest.TestCase):
    def test_ac1_lint_passes_with_the_recipe(self):
        for name in ("RECIPE.md", "recipe.yaml", "AGENTS.md", "run.py"):
            self.assertTrue((RECIPE / name).is_file(), f"recipes/qa/a11y/{name} is missing")
        self.assertTrue(TOOL.is_file(), "recipes/qa/a11y/tools/a11y.py is missing")
        self.assertTrue(any((RECIPE / "skills").rglob("SKILL.md")), "no skill under recipes/qa/a11y/skills/")
        meta = frontmatter(RECIPE / "RECIPE.md")
        self.assertRegex(meta, r"(?m)^category:\s*qa\s*$")
        self.assertRegex(meta, r"(?m)^risk:\s*low\s*$")
        self.assertRegex(meta, r"(?m)^status:\s*beta\s*$")
        one = run(sys.executable, "-m", "lab", "lint", "qa/a11y")
        self.assertEqual(one.returncode, 0, one.stdout + one.stderr)
        everything = run(sys.executable, "-m", "lab", "lint")
        self.assertEqual(everything.returncode, 0, everything.stdout + everything.stderr)

    def test_ac2_eval_passes_on_its_golden_fixture(self):
        proc = run(sys.executable, "-m", "lab", "eval", "qa/a11y")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        eval_yaml = "\n".join(p.read_text(encoding="utf-8") for p in (RECIPE / "evals").rglob("*.yaml"))
        self.assertIn("a11y_serious", eval_yaml)
        self.assertIn("artifacts/axe.json", eval_yaml)

    def test_ac3_dry_run_with_an_app_and_pages(self):
        with tempfile.TemporaryDirectory() as tmp:
            app = Path(tmp) / "app"
            app.mkdir()
            (app / "index.html").write_text("<h1>hi</h1>\n", encoding="utf-8")
            pages = write(tmp, "pages.json", json.dumps({"pages": ["/"]}))
            proc = run(
                sys.executable, "-m", "lab", "run", "qa/a11y",
                "--target-app", str(app), "--app-cmd", "python3 -m http.server 8000", "--app-port", "8000",
                "--prompt-file", str(pages), "--runs-dir", str(Path(tmp) / "runs"), "--dry-run",
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            self.assertIn("Plan for qa/a11y", proc.stdout)


class Pages(unittest.TestCase):
    def lines(self, proc: subprocess.CompletedProcess) -> list[str]:
        return [line for line in proc.stdout.splitlines() if line.strip()]

    def test_ac4_pages_from_an_object_a_list_or_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            obj = run(sys.executable, str(TOOL), "pages", str(write(tmp, "a.json", json.dumps({"pages": ["/", "/settings"]}))))
            self.assertEqual(obj.returncode, 0, obj.stderr)
            self.assertEqual(self.lines(obj), ["/", "/settings"])
            lst = run(sys.executable, str(TOOL), "pages", str(write(tmp, "b.json", json.dumps(["/about"]))))
            self.assertEqual(self.lines(lst), ["/about"])
            empty = run(sys.executable, str(TOOL), "pages", str(write(tmp, "c.json", json.dumps({"pages": []}))))
            self.assertEqual(empty.returncode, 0, empty.stderr)
            self.assertEqual(self.lines(empty), ["/"])

    def test_ac4_pages_refuses_a_bad_path_or_broken_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            for name, content in (("rel.json", json.dumps(["settings"])), ("broken.json", "{ nope")):
                proc = run(sys.executable, str(TOOL), "pages", str(write(tmp, name, content)))
                self.assertEqual(proc.returncode, 2, f"{name}: {proc.stdout}{proc.stderr}")
                self.assertTrue(proc.stderr.strip(), f"{name}: no message on stderr")


def violation(rule: str, impact: str, nodes: int) -> dict:
    return {"id": rule, "impact": impact, "nodes": [{"target": [f"#n{i}"]} for i in range(nodes)]}


class Summarize(unittest.TestCase):
    def summarize(self, results) -> subprocess.CompletedProcess:
        with tempfile.TemporaryDirectory() as tmp:
            return run(sys.executable, str(TOOL), "summarize", str(write(tmp, "axe.json", json.dumps(results))))

    def test_ac5_counts_nodes_by_impact_for_one_page(self):
        proc = self.summarize({"violations": [violation("button-name", "critical", 2), violation("region", "moderate", 1)]})
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(json.loads(proc.stdout), {"a11y_critical": 2, "a11y_serious": 0, "a11y_moderate": 1, "a11y_minor": 0, "a11y_pages": 1})

    def test_ac5_counts_several_pages(self):
        pages = [
            {"violations": [violation("color-contrast", "serious", 3)]},
            {"violations": [violation("color-contrast", "serious", 1), violation("tabindex", "minor", 2)]},
        ]
        proc = self.summarize(pages)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(json.loads(proc.stdout), {"a11y_critical": 0, "a11y_serious": 4, "a11y_moderate": 0, "a11y_minor": 2, "a11y_pages": 2})

    def test_ac5_refuses_an_unknown_impact(self):
        proc = self.summarize({"violations": [violation("x", "catastrophic", 1)]})
        self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
        self.assertTrue(proc.stderr.strip())


if __name__ == "__main__":
    unittest.main()
