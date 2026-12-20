"""Acceptance tests for ux-persona: the ux category and the recipes/ux/persona-walkthrough recipe, without a sandbox."""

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
RECIPE = ROOT / "recipes" / "ux" / "persona-walkthrough"
TOOL = RECIPE / "tools" / "personas.py"
sys.path.insert(0, str(ROOT))

PRODUCT = """# Product: Notes

## Problem

People lose their notes.

## Users

- Busy people who write a lot.

### Persona: Léa

- Goal: keep her recipes.
- Digital ease: low.

### Persona : Sam

- Goal: share notes fast.

## MVP

### Write a note

- Goal: save a note.
- Steps: open, type, save.

### Find a note

- Steps: search, open.

## Out of scope

Sync.
"""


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


class Category(unittest.TestCase):
    def test_ac1_ux_is_a_category_without_required_scope(self):
        from lab import recipe

        self.assertIn("ux", recipe.CATEGORIES)
        self.assertNotIn("ux", recipe.SCOPE_REQUIRED_CATEGORIES)
        doc = (ROOT / "docs" / "recipe-format.md").read_text(encoding="utf-8")
        section = doc.split("## Categories", 1)[1].split("\n## ", 1)[0]
        self.assertIn("`ux`", section)


class Recipe(unittest.TestCase):
    def test_ac2_lint_passes_with_the_recipe(self):
        for name in ("RECIPE.md", "recipe.yaml", "AGENTS.md", "run.py"):
            self.assertTrue((RECIPE / name).is_file(), f"recipes/ux/persona-walkthrough/{name} is missing")
        self.assertTrue(TOOL.is_file(), "tools/personas.py is missing")
        self.assertTrue(any((RECIPE / "skills").rglob("SKILL.md")), "no skill under skills/")
        meta = frontmatter(RECIPE / "RECIPE.md")
        self.assertRegex(meta, r"(?m)^category:\s*ux\s*$")
        self.assertRegex(meta, r"(?m)^risk:\s*low\s*$")
        self.assertRegex(meta, r"(?m)^status:\s*beta\s*$")
        self.assertRegex((RECIPE / "RECIPE.md").read_text(encoding="utf-8").lower(), r"inform")
        one = run(sys.executable, "-m", "lab", "lint", "ux/persona-walkthrough")
        self.assertEqual(one.returncode, 0, one.stdout + one.stderr)
        everything = run(sys.executable, "-m", "lab", "lint")
        self.assertEqual(everything.returncode, 0, everything.stdout + everything.stderr)

    def test_ac3_eval_passes_on_its_golden_fixture(self):
        proc = run(sys.executable, "-m", "lab", "eval", "ux/persona-walkthrough")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        eval_yaml = "\n".join(p.read_text(encoding="utf-8") for p in (RECIPE / "evals").rglob("*.yaml"))
        self.assertIn("walks_completed", eval_yaml)
        self.assertIn("artifacts/walks.json", eval_yaml)

    def test_ac4_dry_run_with_an_app_and_product_md(self):
        with tempfile.TemporaryDirectory() as tmp:
            app = Path(tmp) / "app"
            app.mkdir()
            (app / "index.html").write_text("<h1>notes</h1>\n", encoding="utf-8")
            product = write(tmp, "PRODUCT.md", PRODUCT)
            proc = run(
                sys.executable, "-m", "lab", "run", "ux/persona-walkthrough",
                "--target-app", str(app), "--app-cmd", "python3 -m http.server 8000", "--app-port", "8000",
                "--prompt-file", str(product), "--runs-dir", str(Path(tmp) / "runs"), "--dry-run",
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            self.assertIn("Plan for ux/persona-walkthrough", proc.stdout)


class List(unittest.TestCase):
    def test_ac5_lists_personas_and_journeys(self):
        with tempfile.TemporaryDirectory() as tmp:
            proc = run(sys.executable, str(TOOL), "list", str(write(tmp, "PRODUCT.md", PRODUCT)))
            self.assertEqual(proc.returncode, 0, proc.stderr)
            out = json.loads(proc.stdout)
            self.assertEqual([p["name"] for p in out["personas"]], ["Léa", "Sam"])
            self.assertEqual([j["name"] for j in out["journeys"]], ["Write a note", "Find a note"])
            self.assertIn("keep her recipes", out["personas"][0]["text"])
            self.assertNotIn("share notes fast", out["personas"][0]["text"])
            self.assertIn("open, type, save", out["journeys"][0]["text"])
            self.assertNotIn("Sync.", out["journeys"][1]["text"])

    def test_ac5_names_what_is_missing(self):
        with tempfile.TemporaryDirectory() as tmp:
            no_persona = PRODUCT.replace("### Persona: Léa", "### Lea").replace("### Persona : Sam", "### Sam")
            proc = run(sys.executable, str(TOOL), "list", str(write(tmp, "a.md", no_persona)))
            self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
            self.assertIn("Persona", proc.stderr)
            no_journey = PRODUCT.split("## MVP", 1)[0]
            proc = run(sys.executable, str(TOOL), "list", str(write(tmp, "b.md", no_journey)))
            self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
            self.assertIn("MVP", proc.stderr)


def walk(completed, frictions: int, **extra) -> dict:
    w = {"persona": "Léa", "journey": "Write a note", "completed": completed, "steps": 4,
         "frictions": [{"step": i + 1, "quote": "Where is save?", "screenshot": f"artifacts/f{i}.png"} for i in range(frictions)]}
    w.update(extra)
    return w


class Summarize(unittest.TestCase):
    def summarize(self, walks) -> subprocess.CompletedProcess:
        with tempfile.TemporaryDirectory() as tmp:
            return run(sys.executable, str(TOOL), "summarize", str(write(tmp, "walks.json", json.dumps(walks))))

    def test_ac6_counts_walks_and_frictions(self):
        proc = self.summarize([walk(True, 1), walk(False, 2), walk(True, 0)])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(json.loads(proc.stdout), {"walks": 3, "walks_completed": 2, "frictions": 3})

    def test_ac6_refuses_an_incomplete_walk(self):
        bad = walk(True, 0)
        del bad["journey"]
        for walks in ([bad], [walk("yes", 0)]):
            proc = self.summarize(walks)
            self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
            self.assertTrue(proc.stderr.strip())


if __name__ == "__main__":
    unittest.main()
