"""Acceptance tests for exec: `python -m lab exec` and `burner exec`, with a fake sbx."""

import json
import os
import re
import shutil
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
CMD = "echo hello-from-cmd; exit 3"

# Logs every call. The call that runs the user's command prints its marker and exits 3; `secret ls` fails
# (no credential); everything else succeeds.
FAKE_SBX = """#!/usr/bin/env python3
import json, os, sys
args = sys.argv[1:]
with open(os.environ["FAKE_SBX_LOG"], "a") as f:
    f.write(json.dumps(args) + "\\n")
joined = " ".join(args)
if "hello-from-cmd" in joined:
    print("hello-from-cmd")
    sys.exit(3)
if args[:2] == ["secret", "ls"]:
    sys.exit(1)
sys.exit(0)
"""

STEP = re.compile(r"^\s*\d+\.\s+([\w:.-]+):", re.M)


def snapshot(folder: Path) -> dict:
    return {str(p.relative_to(folder)): p.read_bytes() for p in sorted(folder.rglob("*")) if p.is_file()}


class ExecTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        tmp = Path(self._tmp.name)
        self.app = tmp / "app"
        self.app.mkdir()
        (self.app / "index.html").write_text("<h1>hello</h1>\n")
        (self.app / "test.sh").write_text("echo ok\n")
        self.runs = tmp / "runs"
        bin_dir = tmp / "bin"
        bin_dir.mkdir()
        (bin_dir / "sbx").write_text(FAKE_SBX)
        (bin_dir / "sbx").chmod(0o755)
        self.log = tmp / "sbx.jsonl"
        self.env = {**os.environ, "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}", "FAKE_SBX_LOG": str(self.log)}

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def lab(self, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, "-m", "lab", "exec", *args], cwd=ROOT, env=self.env,
                              capture_output=True, text=True, timeout=300)

    def calls(self) -> list[list[str]]:
        return [json.loads(x) for x in self.log.read_text().splitlines()] if self.log.exists() else []

    def test_ac1_the_dry_run_plan_runs_the_command_and_nothing_else(self):
        p = self.lab(str(self.app), "--cmd", "node --test", "--runs-dir", str(self.runs), "--dry-run")
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        steps = STEP.findall(p.stdout)
        for name in ("create", "exec"):
            self.assertIn(name, steps, p.stdout)
        for name in ("credentials", "tools", "agent", "report", "app-start", "app-health"):
            self.assertNotIn(name, steps, p.stdout)
        create = next(x for x in p.stdout.splitlines() if "sbx create" in x)
        self.assertRegex(create, r"\sshell\s")
        self.assertNotIn("--publish", p.stdout)
        self.assertIn("node --test", p.stdout)

    def test_ac2_ac3_the_exit_code_comes_back_and_the_sandbox_is_removed(self):
        before = snapshot(self.app)
        p = self.lab(str(self.app), "--cmd", CMD, "--runs-dir", str(self.runs), "--json")
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        out = json.loads(p.stdout)
        self.assertEqual(out["schema_version"], "1")
        self.assertEqual(out["exit_code"], 3)
        self.assertEqual(out["command"], CMD)
        self.assertIn("hello-from-cmd", out["output_tail"])
        self.assertFalse(out["timed_out"])
        files = list(self.runs.rglob("exec.json"))
        self.assertEqual(len(files), 1, files)
        self.assertEqual(json.loads(files[0].read_text())["exit_code"], 3)
        self.assertTrue((files[0].parent / "exec.log").is_file())
        calls = self.calls()
        create = next(c for c in calls if c[:1] == ["create"])
        name = create[create.index("--name") + 1] if "--name" in create else None
        removes = [c for c in calls if c[:2] == ["rm", "--force"]]
        self.assertTrue(removes, calls)
        if name:
            self.assertIn(["rm", "--force", name], [c[:3] for c in removes])
        self.assertEqual(snapshot(self.app), before, "the user's folder changed")
        self.assertFalse(any("--publish" in c for c in calls))

    def test_ac4_bad_options_are_refused_before_any_sbx_call(self):
        p = self.lab(str(self.app), "--runs-dir", str(self.runs))
        self.assertNotEqual(p.returncode, 0)
        self.assertTrue(p.stderr.strip())
        p = self.lab(str(self.app / "missing"), "--cmd", "true", "--runs-dir", str(self.runs))
        self.assertNotEqual(p.returncode, 0)
        self.assertTrue(p.stderr.strip())
        self.assertEqual(self.calls(), [])


class GoFrontTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        if not shutil.which("go"):
            raise AssertionError("these tests need a Go toolchain")
        cls._tmp = tempfile.TemporaryDirectory()
        cls.burner = Path(cls._tmp.name) / "burner"
        subprocess.run(["go", "build", "-o", str(cls.burner), "./cmd/burner"], cwd=ROOT, check=True, capture_output=True, timeout=300)

    @classmethod
    def tearDownClass(cls) -> None:
        cls._tmp.cleanup()

    def test_ac5_burner_exec_forwards_to_the_runner(self):
        tmp = Path(self._tmp.name)
        app = tmp / "app"
        app.mkdir(exist_ok=True)
        (app / "index.html").write_text("hi\n")
        p = subprocess.run([str(self.burner), "--catalog", str(ROOT), "exec", str(app), "--cmd", "true",
                            "--runs-dir", str(tmp / "runs"), "--dry-run"],
                           cwd=tmp, capture_output=True, text=True, timeout=120)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn("exec", STEP.findall(p.stdout), p.stdout)
        h = subprocess.run([str(self.burner), "help"], capture_output=True, text=True, timeout=30)
        self.assertIn("exec", h.stdout + h.stderr)


class ExecDocsTest(unittest.TestCase):
    def test_ac6_exec_is_documented(self):
        doc = ROOT / "docs" / "exec.md"
        self.assertTrue(doc.is_file(), "docs/exec.md")
        text = doc.read_text()
        for needle in ("burner exec", "exec.json", "exit_code", "sbx rm --force"):
            self.assertIn(needle, text, needle)
        self.assertIn("install", text.lower())
        self.assertIn("docs/exec.md", (ROOT / "README.md").read_text())


if __name__ == "__main__":
    unittest.main()
