"""Acceptance tests for ux-design: the recipes/ux/design-conformance recipe, without a sandbox."""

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
RECIPE = ROOT / "recipes" / "ux" / "design-conformance"
TOOL = RECIPE / "tools" / "design.py"

DESIGN = """---
colors:
  primary: "#1A73E8"
  text:
    primary: "#222"
  surface: "#ffffff"
typography: {}
---

# Design: Notes

## Overview

Calm.

## Screens

### Note list

![Note list](design/screens/note-list.png)

- Purpose: see the notes.
- Empty: No note yet. Write one.
- Loading: three grey lines.
- Error: Could not load. Retry.

### Editor

- Purpose: write.
- Empty: a blank page.

## Voice and tone

Plain.
"""


def run(*argv: str) -> subprocess.CompletedProcess:
    env = dict(os.environ, PYTHONPATH=str(ROOT))
    return subprocess.run([*argv], cwd=ROOT, env=env, capture_output=True, text=True, timeout=120)


def frontmatter(path: Path) -> str:
    match = re.match(r"---\n(.*?)\n---\n", path.read_text(encoding="utf-8"), re.S)
    if not match:
        raise AssertionError(f"{path} has no frontmatter")
    return match.group(1)


def write(folder, name: str, content: str) -> Path:
    path = Path(folder) / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return path


class Recipe(unittest.TestCase):
    def test_ac1_lint_passes_with_the_recipe(self):
        for name in ("RECIPE.md", "recipe.yaml", "AGENTS.md", "run.py"):
            self.assertTrue((RECIPE / name).is_file(), f"recipes/ux/design-conformance/{name} is missing")
        self.assertTrue(TOOL.is_file(), "tools/design.py is missing")
        self.assertTrue(any((RECIPE / "skills").rglob("SKILL.md")), "no skill under skills/")
        meta = frontmatter(RECIPE / "RECIPE.md")
        self.assertRegex(meta, r"(?m)^category:\s*ux\s*$")
        self.assertRegex(meta, r"(?m)^risk:\s*low\s*$")
        self.assertRegex(meta, r"(?m)^status:\s*beta\s*$")
        one = run(sys.executable, "-m", "lab", "lint", "ux/design-conformance")
        self.assertEqual(one.returncode, 0, one.stdout + one.stderr)
        everything = run(sys.executable, "-m", "lab", "lint")
        self.assertEqual(everything.returncode, 0, everything.stdout + everything.stderr)

    def test_ac2_eval_passes_on_its_golden_fixture(self):
        proc = run(sys.executable, "-m", "lab", "eval", "ux/design-conformance")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        eval_yaml = "\n".join(p.read_text(encoding="utf-8") for p in (RECIPE / "evals").rglob("*.yaml"))
        self.assertIn("artifacts/screens.json", eval_yaml)

    def test_ac3_dry_run_with_an_app_and_design_md(self):
        with tempfile.TemporaryDirectory() as tmp:
            write(Path(tmp) / "app", "index.html", "<h1>notes</h1>\n")
            design = write(tmp, "DESIGN.md", DESIGN)
            proc = run(
                sys.executable, "-m", "lab", "run", "ux/design-conformance",
                "--target-app", str(Path(tmp) / "app"), "--app-cmd", "python3 -m http.server 8000", "--app-port", "8000",
                "--prompt-file", str(design), "--runs-dir", str(Path(tmp) / "runs"), "--dry-run",
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            self.assertIn("Plan for ux/design-conformance", proc.stdout)


class Screens(unittest.TestCase):
    def test_ac4_screens_with_capture_and_states(self):
        with tempfile.TemporaryDirectory() as tmp:
            proc = run(sys.executable, str(TOOL), "screens", str(write(tmp, "DESIGN.md", DESIGN)))
            self.assertEqual(proc.returncode, 0, proc.stderr)
            screens = json.loads(proc.stdout)
            self.assertEqual([s["name"] for s in screens], ["Note list", "Editor"])
            self.assertEqual(screens[0]["capture"], "design/screens/note-list.png")
            self.assertEqual(screens[0]["states"], {"empty": "No note yet. Write one.", "loading": "three grey lines.", "error": "Could not load. Retry."})
            self.assertIsNone(screens[1]["capture"])
            self.assertEqual(screens[1]["states"], {"empty": "a blank page."})

    def test_ac4_refuses_a_design_without_screens(self):
        with tempfile.TemporaryDirectory() as tmp:
            proc = run(sys.executable, str(TOOL), "screens", str(write(tmp, "DESIGN.md", DESIGN.split("## Screens", 1)[0])))
            self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
            self.assertTrue(proc.stderr.strip())


class Tokens(unittest.TestCase):
    def test_ac5_tokens_are_flattened_and_normalised(self):
        with tempfile.TemporaryDirectory() as tmp:
            proc = run(sys.executable, str(TOOL), "tokens", str(write(tmp, "DESIGN.md", DESIGN)))
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual(json.loads(proc.stdout), {"primary": "#1a73e8", "text.primary": "#222222", "surface": "#ffffff"})

    def test_ac5_no_frontmatter_gives_an_empty_object(self):
        with tempfile.TemporaryDirectory() as tmp:
            proc = run(sys.executable, str(TOOL), "tokens", str(write(tmp, "DESIGN.md", "# Design\n\n## Screens\n")))
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual(json.loads(proc.stdout), {})


class Colors(unittest.TestCase):
    def test_ac6_reports_colours_outside_the_tokens(self):
        with tempfile.TemporaryDirectory() as tmp:
            design = write(tmp, "DESIGN.md", DESIGN)
            src = Path(tmp) / "src"
            write(src, "app.css", "body { color: #222; }\n.btn {\n  background: #1A73E8;\n  border: 1px solid #ff0000;\n}\n")
            write(src, "components/Card.tsx", "const c = '#FFF';\nconst d = '#123456';\n")
            write(src, "node_modules/lib/x.css", "a { color: #abcdef; }\n")
            write(src, ".cache/y.css", "a { color: #abcdef; }\n")
            write(src, "notes.txt", "#abcdef\n")
            proc = run(sys.executable, str(TOOL), "colors", str(design), str(src))
            self.assertEqual(proc.returncode, 0, proc.stderr)
            found = sorted((x["file"], x["line"], x["color"].lower()) for x in json.loads(proc.stdout))
            # #222 and #1A73E8 and #FFF are tokens once normalised; node_modules, dot folders and .txt are skipped
            self.assertEqual(found, [("app.css", 4, "#ff0000"), ("components/Card.tsx", 2, "#123456")])


if __name__ == "__main__":
    unittest.main()
