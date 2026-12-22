"""Acceptance tests of unique-run-names: two runs started in the same second never share a sandbox or a run folder."""

from __future__ import annotations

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
GOLDEN = ROOT / "recipes" / "dev" / "agent-dev" / "evals" / "fixtures" / "golden"
RUN_ID = re.compile(r"^\d{8}-(\d{6})-agent-dev-([0-9a-f]{4})$")
SANDBOX = re.compile(r"^lab-agent-dev-(\d{6})-([0-9a-f]{4})$")

# Keeps one folder per sandbox in FAKE_BOXES and logs every call with FAKE_RUN. `create` refuses a name that exists with the
# text recorded from sbx 0.54.0; FAKE_CREATE=exists: every name exists, FAKE_CREATE=broken: another failure. The agent needs its
# sandbox, before and after its work, and leaves the golden evidence.
FAKE_SBX = """#!/usr/bin/env python3
import json, os, shutil, sys, time
from pathlib import Path
args = sys.argv[1:]
boxes = Path(os.environ["FAKE_BOXES"])
with open(os.environ["FAKE_SBX_LOG"], "a") as f:
    f.write(json.dumps({"run": os.environ.get("FAKE_RUN", ""), "args": args}) + "\\n")
if args[:1] == ["version"] or args[:1] == ["--version"]:
    print("sbx version: v0.54.0")
if args[:2] == ["secret", "ls"]:
    print("anthropic")
if args[:2] == ["policy", "ls"]:
    print(json.dumps({"rules": [{"name": "kit:" + args[2], "resource_type": "network", "decision": "allow",
                                 "resources": ["api.anthropic.com:443"]}]}))
if args[:3] == ["policy", "check", "http"]:
    print(json.dumps({"allowed": False}))
    sys.exit(1)
if args[:1] == ["ls"]:
    names = sorted(p.name for p in boxes.iterdir())
    print(json.dumps([{"name": n, "status": "running"} for n in names]) if "--json" in args else "\\n".join(names))
if args[:1] == ["create"]:
    name, how = args[args.index("--name") + 1], os.environ.get("FAKE_CREATE", "")
    if how == "broken":
        sys.exit("error: failed to run sandbox container")
    try:
        (boxes / name).mkdir()
    except FileExistsError:
        how = "exists"
    if how == "exists":
        sys.exit(f'error: request failed: 409 Conflict: sandbox "{name}" already exists')
if args[:1] == ["rm"]:
    shutil.rmtree(boxes / args[-1], ignore_errors=True)
if args[:1] == ["exec"] and "--dangerously-skip-permissions" in args:
    mine = [p for p in boxes.iterdir() if p.name in args]
    time.sleep(1)
    if not mine or not mine[0].exists():
        sys.exit("error: sandbox not found")
    shutil.copytree(os.environ["GOLDEN"], Path(args[args.index("--workdir") + 1]) / "evidence", dirs_exist_ok=True)
    print('{"type":"result","subtype":"success","is_error":false}', flush=True)
"""


class RunNamesTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name).resolve()
        for name in ("bin", "boxes", "target", "home"):
            (self.tmp / name).mkdir()
        (self.tmp / "bin" / "sbx").write_text(FAKE_SBX)
        (self.tmp / "bin" / "sbx").chmod(0o755)
        git = ["git", "-C", str(self.tmp / "target"), "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false"]
        (self.tmp / "target" / "calc.py").write_text("x = 1\n")
        for args in (["init", "-q"], ["add", "-A"], ["commit", "-q", "-m", "one"]):
            subprocess.run([*git, *args], check=True, capture_output=True)
        (self.tmp / "task.md").write_text("Change calc.py.\n")
        self.runs = self.tmp / "runs"
        self.log = self.tmp / "sbx.jsonl"
        self.env = {
            **os.environ,
            "PATH": f"{self.tmp / 'bin'}{os.pathsep}{os.environ['PATH']}",
            "FAKE_BOXES": str(self.tmp / "boxes"),
            "FAKE_SBX_LOG": str(self.log),
            "GOLDEN": str(GOLDEN),
            "BURNER_HOME": str(self.tmp / "home"),
        }
        self.args = ["run", "dev/agent-dev", "--target", str(self.tmp / "target"), "--prompt-file", str(self.tmp / "task.md"),
                     "--runs-dir", str(self.runs)]

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def start(self, *flags: str, **env) -> subprocess.Popen:
        return subprocess.Popen([sys.executable, "-m", "lab", *self.args, *flags], cwd=ROOT, env={**self.env, **env}, text=True,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT)

    def lab(self, *flags: str, **env) -> tuple[int, str]:
        p = self.start(*flags, **env)
        out, _ = p.communicate(timeout=300)
        return p.returncode, out

    def calls(self, verb: str, run: str = "") -> list[list[str]]:
        rows = [json.loads(x) for x in self.log.read_text().splitlines()] if self.log.exists() else []
        return [r["args"] for r in rows if r["args"][:1] == [verb] and r["run"] == run]

    def created(self, run: str = "") -> list[str]:
        return [args[args.index("--name") + 1] for args in self.calls("create", run)]

    def removed(self, run: str = "") -> list[str]:
        return [args[-1] for args in self.calls("rm", run)]

    def test_ac1_the_id_and_the_sandbox_share_four_random_digits(self):
        seen = set()
        for p in [self.start("--dry-run") for _ in range(3)]:
            out, _ = p.communicate(timeout=300)
            self.assertEqual(p.returncode, 0, out[-1500:])
            sandbox = SANDBOX.match(re.search(r"^\s*sandbox:\s*(\S+)$", out, re.M).group(1))
            run_id = RUN_ID.match(Path(re.search(r"^\s*run dir:\s*(\S+)$", out, re.M).group(1)).name)
            self.assertTrue(sandbox and run_id, out[:600])
            self.assertEqual(sandbox.groups(), run_id.groups())
            seen.add(sandbox.group(2))
        self.assertEqual(len(seen), 3, seen)

    def test_ac2_runs_of_the_same_second_do_not_touch_each_other(self):
        procs = {str(n): self.start(FAKE_RUN=str(n)) for n in (1, 2, 3)}
        for run, p in procs.items():
            out, _ = p.communicate(timeout=300)
            self.assertEqual(p.returncode, 0, f"run {run}:\n{out[-1500:]}")
        names = [self.created(run) for run in procs]
        self.assertEqual([len(n) for n in names], [1, 1, 1])
        self.assertEqual(len({n[0] for n in names}), 3, names)
        for run, name in zip(procs, names):
            self.assertEqual(set(self.removed(run)), set(name))
        self.assertEqual(list((self.tmp / "boxes").iterdir()), [])
        folders = sorted(p.name for p in self.runs.iterdir())
        self.assertEqual(len(folders), 3, folders)
        for folder in folders:
            self.assertRegex(folder, RUN_ID)
            self.assertTrue((self.runs / folder / "report.json").is_file(), folder)

    def test_ac3_a_name_that_exists_is_another_runs_sandbox(self):
        for flags in ([], ["--keep"]):
            with self.subTest(flags=flags):
                self.log.unlink(missing_ok=True)
                code, out = self.lab(*flags, FAKE_CREATE="exists")
                self.assertNotEqual(code, 0)
                self.assertEqual(self.removed(), [], "the sandbox of another run was removed")
                self.assertEqual(self.calls("exec"), [])
                self.assertIn("another run", out)
                self.assertIn(self.created()[0], out)

    def test_ac4_any_other_failure_still_removes_the_sandbox(self):
        code, out = self.lab(FAKE_CREATE="broken")
        self.assertNotEqual(code, 0)
        self.assertEqual(self.removed(), self.created(), out[-1500:])

    def test_ac5_burner_lists_and_burns_the_sandbox_that_was_kept(self):
        self.assertTrue(shutil.which("go"), "this test needs a Go toolchain")
        burner = self.tmp / "burner"
        subprocess.run(["go", "build", "-o", str(burner), "./cmd/burner"], cwd=ROOT, check=True, capture_output=True, timeout=300)

        def run(*args: str) -> subprocess.CompletedProcess:
            return subprocess.run([str(burner), "--catalog", str(ROOT), *args], cwd=self.tmp, env=self.env, capture_output=True,
                                  text=True, timeout=300, stdin=subprocess.DEVNULL)

        p = run(*self.args, "--keep", "--yes")
        self.assertEqual(p.returncode, 0, p.stdout[-1500:] + p.stderr[-1500:])
        created = self.created()
        self.assertEqual(len(created), 1)
        self.assertRegex(created[0], SANDBOX)
        listed = run("sandboxes", "--json")
        self.assertEqual([s["name"] for s in json.loads(listed.stdout)["sandboxes"]], created, listed.stderr)
        burned = run("burn", "--kept")
        self.assertEqual(burned.returncode, 0, burned.stderr)
        self.assertEqual(self.removed(), created)

    def test_ac6_the_names_are_documented(self):
        text = (ROOT / "docs" / "evidence-and-reports.md").read_text()
        for needle in ("<YYYYMMDD>-<HHMMSS>-<recipe>-<xxxx>", "lab-<recipe>-<HHMMSS>-<xxxx>"):
            self.assertIn(needle, text)


if __name__ == "__main__":
    unittest.main()
