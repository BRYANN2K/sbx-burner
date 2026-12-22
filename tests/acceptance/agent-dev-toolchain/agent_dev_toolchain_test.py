"""Acceptance tests for agent-dev-toolchain: work/, Node.js and the dependencies are ready before the agent starts."""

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
RECIPE = ROOT / "recipes" / "dev" / "agent-dev"

# Logs every call. A credential is there. FAKE_FAIL=<text>: the call whose arguments contain it fails.
FAKE_SBX = """#!/usr/bin/env python3
import json, os, sys
args = sys.argv[1:]
with open(os.environ["FAKE_SBX_LOG"], "a") as f:
    f.write(json.dumps(args) + "\\n")
if args[:2] == ["secret", "ls"]:
    print("anthropic")
if args[:2] == ["policy", "ls"]:
    print(json.dumps({"rules": [{"name": "kit:" + args[2], "resource_type": "network", "decision": "allow",
                                 "resources": ["api.anthropic.com:443"]}]}))
if args[:3] == ["policy", "check", "http"]:
    print(json.dumps({"allowed": False}))
    sys.exit(1)
fail = os.environ.get("FAKE_FAIL")
sys.exit(1 if fail and args[:1] == ["exec"] and fail in " ".join(args) else 0)
"""

# Logs its arguments and makes node_modules, as an install does.
FAKE_NPM = """#!/usr/bin/env python3
import os, sys
from pathlib import Path
with open(os.environ["FAKE_NPM_LOG"], "a") as f:
    f.write(" ".join(sys.argv[1:]) + "\\n")
if os.environ.get("FAKE_NPM_FAIL"):
    print("npm error 404", file=sys.stderr)
    sys.exit(1)
Path("node_modules/x").mkdir(parents=True, exist_ok=True)
Path("node_modules/x/index.js").write_text("1\\n")
"""

GIT = ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false"]
NODE_PKG = {"name": "t", "version": "1.0.0", "engines": {"node": "^20.11"}, "devDependencies": {"x": "1.0.0"}}


def git(repo: Path, *args: str) -> str:
    return subprocess.run([*GIT, "-C", str(repo), *args], check=True, capture_output=True, text=True).stdout.strip()


class Base(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name).resolve()
        self.bin = self.tmp / "bin"
        self.bin.mkdir()
        for name, body in (("sbx", FAKE_SBX), ("npm", FAKE_NPM)):
            (self.bin / name).write_text(body)
            (self.bin / name).chmod(0o755)
        self.sbx_log = self.tmp / "sbx.jsonl"
        self.npm_log = self.tmp / "npm.log"
        self.env = {**os.environ, "PATH": f"{self.bin}{os.pathsep}{os.environ['PATH']}",
                    "FAKE_SBX_LOG": str(self.sbx_log), "FAKE_NPM_LOG": str(self.npm_log)}

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def target(self, files: dict, commits: int = 1) -> Path:
        d = Path(tempfile.mkdtemp(prefix="target-", dir=self.tmp))
        git(d, "init", "-q")
        for rel, text in files.items():
            (d / rel).write_text(text)
        git(d, "add", "-A")
        git(d, "commit", "-q", "-m", "one")
        for i in range(1, commits):
            (d / f"more{i}.txt").write_text(f"{i}\n")
            git(d, "add", "-A")
            git(d, "commit", "-q", "-m", f"more {i}")
        return d

    def run_recipe(self, target: Path, **env) -> tuple[subprocess.CompletedProcess, Path]:
        task = self.tmp / "task.md"
        task.write_text("Add a file.\n")
        runs = Path(tempfile.mkdtemp(prefix="runs-", dir=self.tmp))
        p = subprocess.run([sys.executable, "-m", "lab", "run", "dev/agent-dev", "--target", str(target), "--prompt-file", str(task),
                            "--runs-dir", str(runs)], cwd=ROOT, env={**self.env, **env}, capture_output=True, text=True, timeout=300)
        return p, runs

    def calls(self) -> list[str]:
        return [" ".join(json.loads(x)) for x in self.sbx_log.read_text().splitlines()] if self.sbx_log.exists() else []

    def script(self, runs: Path, name: str) -> str:
        found = list(runs.glob(f"*/workspace/.lab/{name}"))
        self.assertEqual(len(found), 1, f".lab/{name} under {runs}: {found}")
        return found[0].read_text()

    def index(self, needle: str, *, last: bool = False) -> int:
        hits = [i for i, c in enumerate(self.calls()) if needle in c]
        self.assertTrue(hits, f"no sbx call with {needle!r} in:\n" + "\n".join(self.calls()))
        return hits[-1] if last else hits[0]


class RunnerTest(Base):
    def test_ac1_ac2_a_node_target_is_installed_before_the_agent(self):
        _, runs = self.run_recipe(self.target({"package.json": json.dumps(NODE_PKG)}))
        calls = self.calls()
        tools = self.index(".lab/tools/install.sh")
        project = self.index(".lab/project-install.sh")
        agent = self.index("--dangerously-skip-permissions")
        self.assertLess(tools, project)
        self.assertLess(project, agent)
        for host in ("registry.npmjs.org:443", "nodejs.org:443"):
            opened = [i for i, c in enumerate(calls) if c.startswith("policy allow") and host in c]
            closed = [i for i, c in enumerate(calls) if c.startswith("policy rm") and host in c]
            self.assertTrue(opened and closed, f"{host}: {calls}")
            self.assertLess(max(opened), project)
            self.assertLess(project, min(closed))
            self.assertLess(max(closed), agent)
        self.assertIn("latest-v20.x", self.script(runs, "node-toolchain.sh"))
        install = self.script(runs, "project-install.sh")
        self.assertIn("/usr/local/bin", install)
        for name in ("node", "npm", "npx"):
            self.assertRegex(install, rf"\b{name}\b")
        self.assertLess(install.index("node-toolchain.sh"), install.index("project-prepare.sh"))

    def test_ac5_a_target_without_package_json_opens_no_npm_host(self):
        _, runs = self.run_recipe(self.target({"calc.py": "x = 1\n"}))
        self.assertFalse([c for c in self.calls() if "registry.npmjs.org" in c or "nodejs.org" in c])
        self.assertEqual(list(runs.glob("*/workspace/.lab/node-toolchain.sh")), [])
        self.assertLess(self.index(".lab/project-install.sh"), self.index("--dangerously-skip-permissions"))

    def test_ac6_a_failed_project_install_never_starts_the_agent(self):
        p, _ = self.run_recipe(self.target({"package.json": json.dumps(NODE_PKG)}), FAKE_FAIL="project-install.sh")
        self.assertNotEqual(p.returncode, 0)
        self.assertTrue([c for c in self.calls() if ".lab/project-install.sh" in c])
        self.assertFalse([c for c in self.calls() if "--dangerously-skip-permissions" in c])


class PrepareTest(Base):
    def prepare(self, target: Path, **env) -> tuple[subprocess.CompletedProcess, Path]:
        """Run the rendered project-prepare.sh on the host, in a workspace of its own."""
        _, runs = self.run_recipe(target)
        ws = Path(tempfile.mkdtemp(prefix="ws-", dir=self.tmp))
        (ws / ".lab").mkdir()
        (ws / "evidence" / "artifacts").mkdir(parents=True)
        (ws / ".lab" / "project-prepare.sh").write_text(self.script(runs, "project-prepare.sh"))
        self.npm_log.unlink(missing_ok=True)
        clean = {k: v for k, v in self.env.items() if not k.startswith("GIT_")}
        p = subprocess.run(["bash", ".lab/project-prepare.sh"], cwd=ws, capture_output=True, text=True, timeout=120,
                           env={**clean, "HOME": str(ws), "LAB_TARGET_PATH": str(target), **env})
        return p, ws

    def npm_calls(self) -> list[str]:
        return self.npm_log.read_text().splitlines() if self.npm_log.exists() else []

    def assert_clean(self, ws: Path) -> None:
        self.assertEqual(git(ws / "work", "status", "--porcelain"), "")

    def test_ac3_the_history_the_dependencies_and_a_clean_status(self):
        p, ws = self.prepare(self.target({"package.json": json.dumps(NODE_PKG)}, commits=2))
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertEqual(git(ws / "work", "rev-list", "--count", "HEAD"), "2")
        self.assertTrue((ws / "work" / "node_modules" / "x").is_dir())
        self.assertEqual(len(self.npm_calls()), 1, self.npm_calls())
        self.assertTrue(self.npm_calls()[0].startswith("install"), self.npm_calls())
        self.assertIn("--no-package-lock", self.npm_calls()[0])
        self.assert_clean(ws)

    def test_ac3_a_lock_file_uses_npm_ci(self):
        p, ws = self.prepare(self.target({"package.json": json.dumps(NODE_PKG), "package-lock.json": "{}\n"}))
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertEqual([c.split()[0] for c in self.npm_calls()], ["ci"])
        self.assert_clean(ws)

    def test_ac3_no_dependency_no_npm(self):
        p, ws = self.prepare(self.target({"package.json": json.dumps({"name": "t"})}))
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertEqual(self.npm_calls(), [])
        self.assert_clean(ws)

    def test_ac3_uncommitted_work_is_the_baseline(self):
        target = self.target({"calc.py": "x = 1\n"})
        (target / "calc.py").write_text("x = 2\n")
        p, ws = self.prepare(target)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn("calc.py", (ws / "evidence/artifacts/status-before.txt").read_text())
        self.assert_clean(ws)
        self.assertEqual(git(ws / "work", "show", "HEAD:calc.py"), "x = 2")

    def test_ac4_a_worktree_without_its_git_folder_becomes_a_checkout(self):
        target = self.target({"package.json": json.dumps(NODE_PKG), "a.txt": "a\n"})
        subprocess.run(["rm", "-rf", str(target / ".git")], check=True)
        (target / ".git").write_text("gitdir: /nonexistent/x\n")
        p, ws = self.prepare(target)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertEqual(git(ws / "work", "rev-list", "--count", "HEAD"), "1")
        self.assertEqual(sorted(git(ws / "work", "ls-files").splitlines()), ["a.txt", "package.json"])
        self.assert_clean(ws)
        self.assertEqual((target / ".git").read_text(), "gitdir: /nonexistent/x\n", "the target changed")

    def test_ac6_a_failed_dependency_install_fails_the_step(self):
        p, _ = self.prepare(self.target({"package.json": json.dumps(NODE_PKG)}), FAKE_NPM_FAIL="1")
        self.assertNotEqual(p.returncode, 0)


class RecipeTest(unittest.TestCase):
    def test_ac7_the_texts_say_work_is_prepared(self):
        self.assertIn("prepare_work: true", (RECIPE / "recipe.yaml").read_text())
        agents = (RECIPE / "AGENTS.md").read_text()
        skill = (RECIPE / "skills" / "patch-loop" / "SKILL.md").read_text()
        self.assertNotIn('cp -a "$LAB_TARGET_PATH"', agents)
        self.assertNotIn('cp -a "$T"', skill)
        for text in (agents, skill, (RECIPE / "RECIPE.md").read_text()):
            self.assertIn("prepared", text)
            self.assertIn("work/", text)

    def test_ac7_lint_and_eval_pass(self):
        for args in (["lint"], ["eval", "dev/agent-dev"]):
            p = subprocess.run([sys.executable, "-m", "lab", *args], cwd=ROOT, capture_output=True, text=True, timeout=300)
            self.assertEqual(p.returncode, 0, p.stdout[-2000:] + p.stderr[-2000:])


if __name__ == "__main__":
    unittest.main()
