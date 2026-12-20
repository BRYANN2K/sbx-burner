"""Acceptance tests for doctor-docker-api: `burner doctor --json` and the Docker engine kit builds need, with fake docker, container and colima."""

import json
import os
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

FAKE_DOCKER = """#!/bin/sh
case "$1 $2" in
  "info "*|"info --format") [ "$FAKE_DOCKER_UP" = 1 ] && { echo 29.5.2; exit 0; }; echo "Cannot connect to the Docker daemon" >&2; exit 1 ;;
  "buildx version") echo "github.com/docker/buildx v0.20.0"; exit 0 ;;
esac
[ "$1" = info ] && { [ "$FAKE_DOCKER_UP" = 1 ] && { echo 29.5.2; exit 0; }; exit 1; }
exit 0
"""
FAKE_CONTAINER = """#!/bin/sh
[ "$1 $2" = "system status" ] && { echo "status running"; exit 0; }
exit 0
"""
FAKE_COLIMA = """#!/bin/sh
echo "colima is not running" >&2
exit 1
"""


@unittest.skipUnless(shutil.which("go"), "Go is needed to build burner")
class DoctorDockerApiTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp = tempfile.TemporaryDirectory()
        tmp = Path(cls._tmp.name)
        cls.burner = tmp / "burner"
        p = subprocess.run(["go", "build", "-o", str(cls.burner), "./cmd/burner"], cwd=ROOT, capture_output=True,
                           text=True, timeout=600)
        if p.returncode != 0:
            raise AssertionError(f"go build failed:\n{p.stderr}")
        cls.bin = tmp / "bin"
        cls.bin.mkdir()
        for name, body in (("docker", FAKE_DOCKER), ("container", FAKE_CONTAINER), ("colima", FAKE_COLIMA)):
            (cls.bin / name).write_text(body)
            (cls.bin / name).chmod(0o755)

    @classmethod
    def tearDownClass(cls) -> None:
        cls._tmp.cleanup()

    def runtime(self, docker_up: bool) -> dict:
        env = {**os.environ, "PATH": f"{self.bin}{os.pathsep}{os.environ['PATH']}", "FAKE_DOCKER_UP": "1" if docker_up else "0"}
        p = subprocess.run([str(self.burner), "--catalog", str(ROOT), "doctor", "--json"], cwd=ROOT, env=env,
                           capture_output=True, text=True, timeout=300)
        try:
            data = json.loads(p.stdout)
        except ValueError as e:
            raise AssertionError(f"doctor --json printed no JSON ({p.returncode}):\n{p.stdout}\n{p.stderr}") from e
        return next(c for c in data["checks"] if c["id"] == "runtime")

    def test_ac1_apple_container_alone_is_a_warning(self):
        check = self.runtime(docker_up=False)
        self.assertEqual(check["level"], "warn", check)
        detail = check["detail"]
        for needle in ("Apple container", "buildx", "Docker engine"):
            self.assertIn(needle, detail)

    @unittest.skipUnless(sys.platform == "darwin", "the start actions are the macOS ones")
    def test_ac2_the_actions_start_a_docker_engine(self):
        check = self.runtime(docker_up=False)
        argvs = [" ".join(a.get("argv") or []) for a in check.get("actions") or []]
        self.assertIn("colima start", argvs, check)
        self.assertNotIn("container system start", argvs, check)

    def test_ac3_a_running_docker_engine_is_ok(self):
        check = self.runtime(docker_up=True)
        self.assertEqual(check["level"], "ok", check)
        self.assertIn("docker 29.5.2", check["detail"])

    def test_ac4_getting_started_says_kits_need_a_docker_engine(self):
        doc = (ROOT / "docs" / "getting-started.md").read_text(encoding="utf-8")
        self.assertIn("Docker engine", doc)
        self.assertIn("Apple container alone", doc)


if __name__ == "__main__":
    unittest.main()
