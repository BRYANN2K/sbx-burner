"""Acceptance tests for agent-dev: the recipes/dev/agent-dev recipe, without a sandbox."""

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
RECIPE = ROOT / "recipes" / "dev" / "agent-dev"
TOOL = RECIPE / "tools" / "devpatch.py"
GIT_ENV = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid", "GIT_COMMITTER_NAME": "t",
           "GIT_COMMITTER_EMAIL": "t@example.invalid", "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}


def run(*argv: str, cwd: Path = ROOT) -> subprocess.CompletedProcess:
    env = dict(os.environ, PYTHONPATH=str(ROOT), **GIT_ENV)
    return subprocess.run([*argv], cwd=cwd, env=env, capture_output=True, text=True, timeout=120)


def git(cwd: Path, *args: str) -> str:
    p = run("git", *args, cwd=cwd)
    if p.returncode != 0:
        raise AssertionError(f"git {' '.join(args)}: {p.stderr}")
    return p.stdout


def frontmatter(path: Path) -> str:
    match = re.match(r"---\n(.*?)\n---\n", path.read_text(encoding="utf-8"), re.S)
    if not match:
        raise AssertionError(f"{path} has no frontmatter")
    return match.group(1)


def sample_repo(where: Path) -> Path:
    repo = where / "repo"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "main")
    (repo / "calc.py").write_text("def add(a, b):\n    return a - b\n", encoding="utf-8")
    (repo / ".gitignore").write_text("*.log\n", encoding="utf-8")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "init")
    return repo


class Recipe(unittest.TestCase):
    def test_ac1_lint_passes_with_the_recipe(self):
        for name in ("RECIPE.md", "recipe.yaml", "AGENTS.md", "run.py"):
            self.assertTrue((RECIPE / name).is_file(), f"recipes/dev/agent-dev/{name} is missing")
        self.assertTrue(TOOL.is_file(), "tools/devpatch.py is missing")
        self.assertTrue(any((RECIPE / "skills").rglob("SKILL.md")), "no skill under skills/")
        meta = frontmatter(RECIPE / "RECIPE.md")
        self.assertRegex(meta, r"(?m)^category:\s*dev\s*$")
        self.assertRegex(meta, r"(?m)^risk:\s*low\s*$")
        self.assertRegex(meta, r"(?m)^status:\s*beta\s*$")
        one = run(sys.executable, "-m", "lab", "lint", "dev/agent-dev")
        self.assertEqual(one.returncode, 0, one.stdout + one.stderr)
        everything = run(sys.executable, "-m", "lab", "lint")
        self.assertEqual(everything.returncode, 0, everything.stdout + everything.stderr)

    def test_ac2_eval_passes_on_its_golden_fixture(self):
        proc = run(sys.executable, "-m", "lab", "eval", "dev/agent-dev")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        eval_yaml = "\n".join(p.read_text(encoding="utf-8") for p in (RECIPE / "evals").rglob("*.yaml"))
        self.assertIn("tests_failed_after", eval_yaml)
        self.assertIn("changes.patch", eval_yaml)

    def test_ac3_dry_run_on_a_repository_with_a_task(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = sample_repo(Path(tmp))
            task = Path(tmp) / "TASK.md"
            task.write_text("Fix add() so that add(2, 3) == 5.\n", encoding="utf-8")
            proc = run(sys.executable, "-m", "lab", "run", "dev/agent-dev", "--target", str(repo),
                       "--prompt-file", str(task), "--runs-dir", str(Path(tmp) / "runs"), "--dry-run")
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            self.assertIn("Plan for dev/agent-dev", proc.stdout)


class Make(unittest.TestCase):
    def test_ac4_the_patch_reproduces_the_change_on_a_clean_clone(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            repo = sample_repo(tmp)
            clean = tmp / "clean"
            git(tmp, "clone", "-q", str(repo), str(clean))
            (repo / "calc.py").write_text("def add(a, b):\n    return a + b\n", encoding="utf-8")
            (repo / "test_calc.py").write_text("from calc import add\nassert add(2, 3) == 5\n", encoding="utf-8")
            (repo / "debug.log").write_text("noise\n", encoding="utf-8")
            out = tmp / "changes.patch"
            proc = run(sys.executable, str(TOOL), "make", str(repo), str(out))
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual(json.loads(proc.stdout), {"files": 2, "added": 3, "removed": 1})
            patch = out.read_text(encoding="utf-8")
            self.assertNotIn("debug.log", patch)
            git(clean, "apply", str(out))
            self.assertEqual((clean / "calc.py").read_text(), "def add(a, b):\n    return a + b\n")
            self.assertTrue((clean / "test_calc.py").is_file())
            self.assertEqual(git(repo, "rev-list", "--count", "HEAD").strip(), "1", "make must not commit")
            self.assertIn("a + b", (repo / "calc.py").read_text(), "make must leave the work in place")

    def test_ac5_no_change_and_not_a_checkout(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            repo = sample_repo(tmp)
            out = tmp / "empty.patch"
            proc = run(sys.executable, str(TOOL), "make", str(repo), str(out))
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual(out.read_text(), "")
            plain = tmp / "plain"
            plain.mkdir()
            proc = run(sys.executable, str(TOOL), "make", str(plain), str(tmp / "x.patch"))
            self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
            self.assertTrue(proc.stderr.strip())


class Stats(unittest.TestCase):
    def test_ac6_files_and_line_counts(self):
        patch = (
            "diff --git a/a.py b/a.py\n--- a/a.py\n+++ b/a.py\n@@ -1,2 +1,2 @@\n-x = 1\n+x = 2\n y = 3\n"
            "diff --git a/new.py b/new.py\nnew file mode 100644\n--- /dev/null\n+++ b/new.py\n@@ -0,0 +1,2 @@\n+a\n+b\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "p.patch"
            path.write_text(patch, encoding="utf-8")
            proc = run(sys.executable, str(TOOL), "stats", str(path))
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual(json.loads(proc.stdout), {"files": ["a.py", "new.py"], "added": 3, "removed": 1})


if __name__ == "__main__":
    unittest.main()
