"""Acceptance tests for preview: `python -m lab preview` and `burner preview`, with a fake sbx."""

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

FAKE_SBX = """#!/usr/bin/env python3
import json, os, sys
args = sys.argv[1:]
with open(os.environ["FAKE_SBX_LOG"], "a") as f:
    f.write(json.dumps(args) + "\\n")
joined = " ".join(args)
if os.environ.get("FAKE_SBX_FAIL_HEALTH") and "http_code" in joined:
    print("the app did not answer", file=sys.stderr)
    sys.exit(1)
if args[:2] == ["secret", "ls"]:
    sys.exit(1)
sys.exit(0)
"""


class PreviewTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        tmp = Path(self._tmp.name)
        self.app = tmp / "app"
        self.app.mkdir()
        (self.app / "index.html").write_text("<h1>hello</h1>\n")
        self.runs = tmp / "runs"
        bin_dir = tmp / "bin"
        bin_dir.mkdir()
        (bin_dir / "sbx").write_text(FAKE_SBX)
        (bin_dir / "sbx").chmod(0o755)
        self.log = tmp / "sbx.jsonl"
        self.env = {**os.environ, "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}", "FAKE_SBX_LOG": str(self.log)}

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def lab(self, *args: str, env: dict | None = None) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, "-m", "lab", "preview", *args], cwd=ROOT, env=env or self.env, capture_output=True, text=True, timeout=300
        )

    def base(self, *extra: str) -> list[str]:
        return [str(self.app), "--app-cmd", "python3 -m http.server 8000", "--app-port", "8000", "--runs-dir", str(self.runs), *extra]

    def calls(self) -> list[list[str]]:
        return [json.loads(x) for x in self.log.read_text().splitlines()] if self.log.exists() else []

    def test_ac1_the_dry_run_plan_starts_the_app_and_nothing_else(self):
        p = self.lab(*self.base("--dry-run"))
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        out = p.stdout
        create = next(x for x in out.splitlines() if "sbx create" in x)
        self.assertIn("--publish 127.0.0.1:8000:8000", create)
        self.assertRegex(create, r"\sshell\s")
        steps = re.findall(r"^\s*\d+\.\s+([\w:.-]+):", out, re.M)
        for name in ("create", "app-start", "app-health"):
            self.assertIn(name, steps)
        for name in ("credentials", "tools", "agent", "snapshot", "destroy", "report"):
            self.assertNotIn(name, steps)
        self.assertNotIn("sbx rm", out)
        self.assertEqual(self.calls(), [], "a dry run runs nothing")

    def test_ac2_the_host_port_is_chosen(self):
        p = self.lab(*self.base("--host-port", "18080", "--dry-run"))
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn("--publish 127.0.0.1:18080:8000", p.stdout)
        self.assertIn("http://127.0.0.1:18080", p.stdout)

    def test_ac3_the_json_plan_is_versioned(self):
        p = self.lab(*self.base("--host-port", "18080", "--dry-run", "--json"))
        self.assertEqual(p.returncode, 0, p.stderr)
        plan = json.loads(p.stdout)
        self.assertEqual(plan["schema_version"], "1")
        self.assertRegex(plan["sandbox"], r"^lab-preview-\d{6}$")
        self.assertEqual(plan["url"], "http://127.0.0.1:18080")
        names = [s["name"] for s in plan["steps"]]
        self.assertIn("app-health", names)
        create = next(s for s in plan["steps"] if s["name"] == "create")
        self.assertEqual(create["argv"][:2], ["sbx", "create"])
        self.assertIn("127.0.0.1:18080:8000", create["argv"])
        self.assertEqual(self.calls(), [])

    def test_ac4_bad_options_are_refused_before_anything_runs(self):
        for extra in (["--host-port", "0"], ["--host-port", "70000"], ["--app-health", "health"]):
            p = self.lab(*self.base(*extra))
            self.assertEqual(p.returncode, 2, f"{extra}: {p.stdout}{p.stderr}")
        p = self.lab("example/app@main", "--app-cmd", "npm start", "--runs-dir", str(self.runs))
        self.assertEqual(p.returncode, 2, p.stdout + p.stderr)
        self.assertFalse([c for c in self.calls() if c[:1] == ["create"]])

    def test_ac5_a_real_preview_leaves_the_sandbox_running(self):
        p = self.lab(*self.base("--host-port", "18080", "--json"))
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        try:
            out = json.loads(p.stdout)
        except ValueError:
            out = json.loads(p.stdout.strip().splitlines()[-1])
        self.assertEqual(out["schema_version"], "1")
        self.assertEqual(out["url"], "http://127.0.0.1:18080")
        self.assertEqual(out["stop"], ["sbx", "rm", "--force", out["sandbox"]])
        calls = self.calls()
        creates = [c for c in calls if c[:1] == ["create"]]
        self.assertEqual(len(creates), 1)
        self.assertIn("127.0.0.1:18080:8000", creates[0])
        self.assertIn(out["sandbox"], creates[0])
        self.assertTrue(any("http_code" in " ".join(c) for c in calls), "app-health ran")
        self.assertFalse([c for c in calls if c[:1] == ["rm"]], "the sandbox must stay up")
        self.assertFalse([c for c in calls if c[:2] == ["secret", "ls"]], "no agent credential is needed")
        self.runs = self.runs.with_name("runs-2")
        text = self.lab(*self.base("--host-port", "18081"))
        self.assertEqual(text.returncode, 0, text.stdout + text.stderr)
        self.assertIn("Preview ready: http://127.0.0.1:18081", text.stdout)
        self.assertRegex(text.stdout, r"Stop it: sbx rm --force lab-preview-\d{6}")

    def test_ac6_a_failed_health_check_removes_the_sandbox(self):
        env = {**self.env, "FAKE_SBX_FAIL_HEALTH": "1"}
        p = self.lab(*self.base(), env=env)
        self.assertEqual(p.returncode, 4, p.stdout + p.stderr)
        calls = self.calls()
        name = next(c[c.index("--name") + 1] for c in calls if c[:1] == ["create"])
        self.assertIn(["rm", "--force", name], [c[:3] for c in calls if c[:1] == ["rm"]])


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

    def test_ac7_burner_preview_forwards_to_the_runner(self):
        tmp = Path(self._tmp.name)
        app = tmp / "app"
        app.mkdir(exist_ok=True)
        (app / "index.html").write_text("hi\n")
        p = subprocess.run(
            [
                str(self.burner),
                "--catalog",
                str(ROOT),
                "preview",
                str(app),
                "--app-cmd",
                "python3 -m http.server 8000",
                "--app-port",
                "8000",
                "--runs-dir",
                str(tmp / "runs"),
                "--dry-run",
            ],
            cwd=tmp,
            capture_output=True,
            text=True,
            timeout=120,
        )
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn("--publish 127.0.0.1:8000:8000", p.stdout)
        h = subprocess.run([str(self.burner), "help"], capture_output=True, text=True, timeout=30)
        self.assertIn("preview", h.stdout + h.stderr)


class PreviewDocsTest(unittest.TestCase):
    def test_ac8_the_preview_is_documented(self):
        doc = ROOT / "docs" / "preview.md"
        self.assertTrue(doc.is_file(), "docs/preview.md")
        text = doc.read_text()
        for needle in ("burner preview", "127.0.0.1", "sbx rm --force", "--host-port"):
            self.assertIn(needle, text, needle)
        self.assertIn("install", text.lower())
        self.assertIn("docs/preview.md", (ROOT / "README.md").read_text())


if __name__ == "__main__":
    unittest.main()
