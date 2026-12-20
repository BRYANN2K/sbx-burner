"""Acceptance tests for playwright-image: lab_playwright_image and the browser recipes, with a fake docker."""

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
HELPERS = ROOT / "kits" / "lab-tools" / "lab-install.sh"
BROWSER_RECIPES = ["qa/scenarios", "qa/a11y", "ux/persona-walkthrough", "ux/design-conformance"]

# A fake docker: logs argv and stdin. FAKE_IMAGE_EXISTS=1: the derived tag exists.
# FAKE_BUILD_FAIL=1 / FAKE_RUN_FAIL=1: build / run exit 1.
FAKE_DOCKER = r"""#!/usr/bin/env python3
import json, os, sys
args = sys.argv[1:]
stdin = "" if sys.stdin.isatty() else sys.stdin.read()
with open(os.environ["FAKE_DOCKER_LOG"], "a") as f:
    f.write(json.dumps({"argv": args, "stdin": stdin}) + "\n")
exists = os.environ.get("FAKE_IMAGE_EXISTS") == "1"
joined = " ".join(args)
if args[:2] == ["image", "inspect"] or args[:1] == ["inspect"]:
    sys.exit(0 if exists else 1)
if args[:1] == ["images"]:
    print("sha256:abc" if exists else "")
    sys.exit(0)
if args[:1] == ["build"] or args[:2] == ["buildx", "build"]:
    sys.exit(1 if os.environ.get("FAKE_BUILD_FAIL") == "1" else 0)
if args[:1] == ["run"]:
    if os.environ.get("FAKE_RUN_FAIL") == "1":
        print("ModuleNotFoundError: No module named 'playwright'", file=sys.stderr)
        sys.exit(1)
    print("playwright 1.49.1 chromium 131.0.6778.33")
    sys.exit(0)
sys.exit(0)
"""


class Helper(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        bin_dir = self.tmp / "bin"
        bin_dir.mkdir()
        (bin_dir / "docker").write_text(FAKE_DOCKER)
        (bin_dir / "docker").chmod(0o755)
        self.log = self.tmp / "docker.jsonl"
        self.manifest = self.tmp / "tools-installed.tsv"
        self.env = {**os.environ, "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}", "FAKE_DOCKER_LOG": str(self.log),
                    "LAB_TOOLS_MANIFEST": str(self.manifest)}

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def call(self, **env) -> subprocess.CompletedProcess:
        script = f'set -euo pipefail; source "{HELPERS}"; lab_playwright_image 1.49.1'
        return subprocess.run(["bash", "-c", script], cwd=self.tmp, env={**self.env, **env}, stdin=subprocess.DEVNULL,
                              capture_output=True, text=True, timeout=60)

    def calls(self) -> list[dict]:
        return [json.loads(x) for x in self.log.read_text().splitlines()] if self.log.exists() else []

    def builds(self) -> list[dict]:
        return [c for c in self.calls() if c["argv"][:1] == ["build"] or c["argv"][:2] == ["buildx", "build"]]

    def test_ac1_builds_checks_records_and_prints_the_tag(self):
        p = self.call()
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(p.stdout.strip().splitlines()[-1], "lab-playwright:1.49.1")
        builds = self.builds()
        self.assertEqual(len(builds), 1, self.calls())
        argv, dockerfile = " ".join(builds[0]["argv"]), builds[0]["stdin"]
        self.assertRegex(argv, r"(-t|--tag)[ =]lab-playwright:1\.49\.1")
        self.assertIn("FROM mcr.microsoft.com/playwright/python:v1.49.1-noble", dockerfile)
        self.assertRegex(dockerfile, r"pip install .*playwright==1\.49\.1")
        runs = [c for c in self.calls() if c["argv"][:1] == ["run"]]
        self.assertTrue(runs and "lab-playwright:1.49.1" in runs[-1]["argv"], self.calls())
        self.assertIn("playwright\t1.49.1", self.manifest.read_text())

    def test_ac2_an_existing_tag_is_not_built_again(self):
        p = self.call(FAKE_IMAGE_EXISTS="1")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(self.builds(), [])
        self.assertEqual(p.stdout.strip().splitlines()[-1], "lab-playwright:1.49.1")

    def test_ac3_a_failed_build_or_launch_fails(self):
        self.assertNotEqual(self.call(FAKE_BUILD_FAIL="1").returncode, 0)
        self.assertNotEqual(self.call(FAKE_RUN_FAIL="1").returncode, 0)


def recipe_texts(recipe: Path, *patterns: str) -> str:
    return "\n".join(p.read_text(encoding="utf-8") for pat in patterns for p in recipe.glob(pat) if p.is_file())


class Recipes(unittest.TestCase):
    def test_ac4_browser_recipes_use_the_derived_image(self):
        users = sorted(str(p.parent.parent.relative_to(ROOT / "recipes")) for p in (ROOT / "recipes").glob("*/*/tools/install.sh")
                       if "playwright" in p.read_text(encoding="utf-8").lower())
        for rid in BROWSER_RECIPES:
            self.assertIn(rid, users, f"{rid} should exist and use Playwright")
        for rid in users:
            recipe = ROOT / "recipes" / rid
            install = (recipe / "tools" / "install.sh").read_text(encoding="utf-8")
            self.assertIn("lab_playwright_image", install, rid)
            self.assertNotRegex(install, r"docker (pull|run)[^\n]*mcr\.microsoft\.com/playwright", rid)
            agent_text = recipe_texts(recipe, "AGENTS.md", "skills/**/*.md")
            self.assertIn("lab-playwright:", agent_text, rid)
            self.assertNotRegex(agent_text, r"docker run[^\n]*mcr\.microsoft\.com/playwright", rid)
            yaml = (recipe / "recipe.yaml").read_text(encoding="utf-8")
            allow = yaml.split("install_allow:", 1)[1] if "install_allow:" in yaml else ""
            self.assertIn("pypi.org:443", allow, rid)
            self.assertIn("files.pythonhosted.org:443", allow, rid)

    def test_ac5_lint_and_evals_pass(self):
        env = dict(os.environ, PYTHONPATH=str(ROOT))
        lint = subprocess.run([sys.executable, "-m", "lab", "lint"], cwd=ROOT, env=env, capture_output=True, text=True, timeout=300)
        self.assertEqual(lint.returncode, 0, lint.stdout + lint.stderr)
        for rid in BROWSER_RECIPES:
            ev = subprocess.run([sys.executable, "-m", "lab", "eval", rid], cwd=ROOT, env=env, capture_output=True, text=True, timeout=300)
            self.assertEqual(ev.returncode, 0, f"{rid}: {ev.stdout}{ev.stderr}")


if __name__ == "__main__":
    unittest.main()
