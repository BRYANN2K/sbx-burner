"""lab_playwright_image (kits/lab-tools/lab-install.sh), with docker stubbed."""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
HELPERS = ROOT / "kits" / "lab-tools" / "lab-install.sh"
BASE = "mcr.microsoft.com/playwright/python"

pytestmark = pytest.mark.skipif(shutil.which("bash") is None, reason="bash missing")


def call(tmp_path, docker_stub, *args: str) -> subprocess.CompletedProcess:
    """Call the helper as an installer does: under set -e, its stdout captured into a variable."""
    script = f'set -euo pipefail; source "{HELPERS}"; tag="$(lab_playwright_image "$@")"; echo "tag=$tag"'
    env = dict(os.environ, PATH=f"{docker_stub}{os.pathsep}{os.environ['PATH']}", LAB_TOOLS_MANIFEST=str(tmp_path / "tools.tsv"))
    return subprocess.run(
        ["bash", "-c", script, "bash", *args], cwd=tmp_path, env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True
    )


def log(tmp_path) -> list[str]:
    """One line per docker call: the launch check's script spans several lines, only its first is kept."""
    path = tmp_path / "docker.log"
    lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
    return [line for line in lines if line.split(" ")[0] in ("image", "pull", "build", "run")]


def test_stdout_is_the_tag_alone_and_the_steps_come_in_order(tmp_path, docker_stub):
    proc = call(tmp_path, docker_stub, "1.49.1")
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout == "tag=lab-playwright:1.49.1\n"
    steps = [line.split()[0] for line in log(tmp_path)]
    assert steps == ["image", "pull", "image", "build", "run"]
    assert log(tmp_path)[3] == f"build --tag lab-playwright:1.49.1 --label lab.playwright.base={BASE}:v1.49.1-noble -"
    run = log(tmp_path)[4]
    assert run.startswith("run --rm --ipc=host -e PLAYWRIGHT_VERSION=1.49.1 lab-playwright:1.49.1 python3 -c")
    assert (tmp_path / "tools.tsv").read_text(encoding="utf-8") == "playwright\t1.49.1\tApache-2.0\n"
    assert "built lab-playwright:1.49.1" in proc.stderr


def test_the_version_names_the_base_the_package_and_the_tag(tmp_path, docker_stub):
    proc = call(tmp_path, docker_stub, "1.50.0")
    assert proc.stdout == "tag=lab-playwright:1.50.0\n", proc.stderr
    assert (tmp_path / "Dockerfile").read_text(encoding="utf-8") == (
        f"FROM {BASE}:v1.50.0-noble\nRUN pip install --no-cache-dir --break-system-packages playwright==1.50.0\n"
    )


def test_a_second_call_reuses_the_image_and_still_checks_it(tmp_path, docker_stub):
    assert call(tmp_path, docker_stub, "1.49.1").returncode == 0
    before = len(log(tmp_path))
    proc = call(tmp_path, docker_stub, "1.49.1")
    assert proc.stdout == "tag=lab-playwright:1.49.1\n", proc.stderr
    assert [line.split()[0] for line in log(tmp_path)[before:]] == ["image", "run"]
    assert "already present" in proc.stderr


def test_a_recorded_digest_names_the_base_by_content(tmp_path, docker_stub):
    digest = "sha256:" + "cd" * 32
    proc = call(tmp_path, docker_stub, "1.49.1", digest)
    assert proc.returncode == 0, proc.stderr
    assert f"pull --quiet {BASE}@{digest}" in log(tmp_path)
    assert (tmp_path / "Dockerfile").read_text(encoding="utf-8").splitlines()[0] == f"FROM {BASE}@{digest}"
    assert not any("-noble" in line for line in log(tmp_path))


def test_an_image_built_from_the_tag_is_built_again_when_a_digest_is_recorded(tmp_path, docker_stub):
    digest = "sha256:" + "cd" * 32
    assert call(tmp_path, docker_stub, "1.49.1").returncode == 0
    before = len(log(tmp_path))
    proc = call(tmp_path, docker_stub, "1.49.1", digest)
    assert proc.stdout == "tag=lab-playwright:1.49.1\n", proc.stderr
    after = log(tmp_path)[before:]
    assert [line.split()[0] for line in after] == ["image", "pull", "image", "build", "run"]
    assert after[1] == f"pull --quiet {BASE}@{digest}"
    assert (tmp_path / "Dockerfile").read_text(encoding="utf-8").splitlines()[-2] == f"FROM {BASE}@{digest}"
    assert "building it again" in proc.stderr


def test_an_image_built_from_another_digest_is_built_again(tmp_path, docker_stub):
    assert call(tmp_path, docker_stub, "1.49.1", "sha256:" + "ab" * 32).returncode == 0
    before = len(log(tmp_path))
    proc = call(tmp_path, docker_stub, "1.49.1", "sha256:" + "cd" * 32)
    assert proc.returncode == 0, proc.stderr
    assert "build" in [line.split()[0] for line in log(tmp_path)[before:]]


def test_an_image_built_from_the_recorded_digest_is_reused(tmp_path, docker_stub):
    digest = "sha256:" + "cd" * 32
    assert call(tmp_path, docker_stub, "1.49.1", digest).returncode == 0
    before = len(log(tmp_path))
    proc = call(tmp_path, docker_stub, "1.49.1", digest)
    assert proc.stdout == "tag=lab-playwright:1.49.1\n", proc.stderr
    assert [line.split()[0] for line in log(tmp_path)[before:]] == ["image", "run"]
    assert "already present" in proc.stderr


def test_a_failed_build_from_a_digest_does_not_fall_back_to_the_existing_image(tmp_path, docker_stub):
    assert call(tmp_path, docker_stub, "1.49.1").returncode == 0
    (tmp_path / "tools.tsv").unlink()
    stub = docker_stub / "docker"
    stub.write_text(stub.read_text(encoding="utf-8") + '[ "$1" != "pull" ] || exit 1\n', encoding="utf-8")
    proc = call(tmp_path, docker_stub, "1.49.1", "sha256:" + "cd" * 32)
    assert proc.returncode != 0
    assert "tag=" not in proc.stdout
    assert not (tmp_path / "tools.tsv").exists()


@pytest.mark.parametrize("args", [(), ("latest",), ("1.49",), ("1.49.1\nRUN id",), ("1.49.1", "sha256:abc"), ("1.49.1", "latest")])
def test_a_bad_version_or_digest_is_refused_before_docker_runs(tmp_path, docker_stub, args):
    proc = call(tmp_path, docker_stub, *args)
    assert proc.returncode != 0
    assert "lab_playwright_image" in proc.stderr
    assert "tag=" not in proc.stdout
    assert log(tmp_path) == []
    assert not (tmp_path / "tools.tsv").exists()


@pytest.mark.parametrize(("failing", "message"), [("pull", "pull failed"), ("build", "build failed"), ("run", "Chromium does not start")])
def test_a_failed_step_stops_the_installer_and_records_nothing(tmp_path, docker_stub, failing, message):
    stub = docker_stub / "docker"
    stub.write_text(stub.read_text(encoding="utf-8") + f'[ "$1" != "{failing}" ] || exit 1\n', encoding="utf-8")
    proc = call(tmp_path, docker_stub, "1.49.1")
    assert proc.returncode != 0
    assert message in proc.stderr
    assert "tag=" not in proc.stdout
    assert not (tmp_path / "tools.tsv").exists()
