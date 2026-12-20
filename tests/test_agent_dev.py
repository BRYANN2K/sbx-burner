"""Unit tests for recipes/dev/agent-dev/tools/devpatch.py."""

import importlib.util
import json
import os
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
TOOL = ROOT / "recipes" / "dev" / "agent-dev" / "tools" / "devpatch.py"
GIT_ENV = {
    "GIT_AUTHOR_NAME": "t",
    "GIT_AUTHOR_EMAIL": "t@example.invalid",
    "GIT_COMMITTER_NAME": "t",
    "GIT_COMMITTER_EMAIL": "t@example.invalid",
    "GIT_CONFIG_GLOBAL": os.devnull,
    "GIT_CONFIG_NOSYSTEM": "1",
}


@pytest.fixture(scope="module")
def tool():
    spec = importlib.util.spec_from_file_location("agent_dev_devpatch", TOOL)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(autouse=True)
def git_env(monkeypatch):
    for key, value in GIT_ENV.items():
        monkeypatch.setenv(key, value)


def git(cwd: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True).stdout


def make_repo(tmp_path: Path, name: str = "repo") -> Path:
    repo = tmp_path / name
    repo.mkdir()
    git(repo, "init", "-q", "-b", "main")
    (repo / "calc.py").write_text("def add(a, b):\n    return a - b\n", encoding="utf-8")
    (repo / "old.txt").write_text("one\ntwo\n", encoding="utf-8")
    (repo / ".gitignore").write_text("*.log\n", encoding="utf-8")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "init")
    return repo


def clone(repo: Path, dest: Path) -> Path:
    git(repo.parent, "clone", "-q", str(repo), str(dest))
    return dest


def test_make_covers_modified_new_deleted_and_binary_files(tool, tmp_path, capsys):
    repo = make_repo(tmp_path)
    clean = clone(repo, tmp_path / "clean")
    (repo / "calc.py").write_text("def add(a, b):\n    return a + b\n", encoding="utf-8")
    (repo / "old.txt").unlink()
    (repo / "pkg").mkdir()
    (repo / "pkg" / "new file.py").write_text("x = 1\n", encoding="utf-8")
    blob = bytes(range(256)) * 4
    (repo / "logo.bin").write_bytes(blob)
    (repo / "debug.log").write_text("noise\n", encoding="utf-8")
    out = tmp_path / "changes.patch"

    assert tool.main(["make", str(repo), str(out)]) == 0

    assert json.loads(capsys.readouterr().out) == {"files": 4, "added": 2, "removed": 3}
    git(clean, "apply", str(out))
    assert (clean / "calc.py").read_text() == "def add(a, b):\n    return a + b\n"
    assert not (clean / "old.txt").exists()
    assert (clean / "pkg" / "new file.py").read_text() == "x = 1\n"
    assert (clean / "logo.bin").read_bytes() == blob
    assert not (clean / "debug.log").exists()


def test_make_leaves_the_index_and_the_history_alone(tool, tmp_path, capsys):
    repo = make_repo(tmp_path)
    (repo / "calc.py").write_text("def add(a, b):\n    return a + b\n", encoding="utf-8")
    (repo / "new.py").write_text("x = 1\n", encoding="utf-8")
    before = git(repo, "status", "--porcelain")

    assert tool.main(["make", str(repo), str(tmp_path / "p.patch")]) == 0

    assert git(repo, "status", "--porcelain") == before
    assert "?? new.py" in before
    assert git(repo, "rev-list", "--count", "HEAD").strip() == "1"


def test_make_includes_staged_changes_and_ignores_the_users_diff_config(tool, tmp_path, capsys):
    repo = make_repo(tmp_path)
    clean = clone(repo, tmp_path / "clean")
    git(repo, "config", "diff.noprefix", "true")
    git(repo, "config", "color.ui", "always")
    (repo / "calc.py").write_text("def add(a, b):\n    return a + b\n", encoding="utf-8")
    git(repo, "add", "calc.py")
    out = tmp_path / "p.patch"

    assert tool.main(["make", str(repo), str(out)]) == 0

    assert "diff --git a/calc.py b/calc.py" in out.read_text()
    git(clean, "apply", str(out))
    assert "a + b" in (clean / "calc.py").read_text()


def test_make_does_not_put_its_own_output_in_the_patch(tool, tmp_path, capsys):
    repo = make_repo(tmp_path)
    (repo / "new.py").write_text("x = 1\n", encoding="utf-8")
    out = repo / "changes.patch"
    out.write_text("stale\n", encoding="utf-8")

    assert tool.main(["make", str(repo), str(out)]) == 0

    assert json.loads(capsys.readouterr().out) == {"files": 1, "added": 1, "removed": 0}
    assert "changes.patch" not in out.read_text()


def test_make_without_a_change_writes_an_empty_file(tool, tmp_path, capsys):
    repo = make_repo(tmp_path)
    out = tmp_path / "p.patch"

    assert tool.main(["make", str(repo), str(out)]) == 0

    assert out.read_bytes() == b""
    assert json.loads(capsys.readouterr().out) == {"files": 0, "added": 0, "removed": 0}


def test_make_works_before_the_first_commit(tool, tmp_path, capsys):
    repo = tmp_path / "fresh"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "main")
    (repo / "a.py").write_text("a\nb\n", encoding="utf-8")

    assert tool.main(["make", str(repo), str(tmp_path / "p.patch")]) == 0

    assert json.loads(capsys.readouterr().out) == {"files": 1, "added": 2, "removed": 0}


@pytest.mark.parametrize("kind", ["plain", "missing", "subdirectory"])
def test_make_refuses_what_is_not_the_top_of_a_checkout(tool, tmp_path, capsys, kind):
    if kind == "subdirectory":
        workdir = make_repo(tmp_path) / "sub"
        workdir.mkdir()
    else:
        workdir = tmp_path / kind
        if kind == "plain":
            workdir.mkdir()
    out = tmp_path / "p.patch"

    assert tool.main(["make", str(workdir), str(out)]) == 2

    assert capsys.readouterr().err.strip()
    assert not out.exists()


def test_stats_reads_a_git_patch(tool):
    patch = (
        "diff --git a/a.py b/a.py\nindex 1..2 100644\n--- a/a.py\n+++ b/a.py\n@@ -1,2 +1,2 @@\n-x = 1\n+x = 2\n y = 3\n"
        "diff --git a/gone.py b/gone.py\ndeleted file mode 100644\n--- a/gone.py\n+++ /dev/null\n@@ -1,2 +0,0 @@\n-a\n-b\n"
        "diff --git a/old name.py b/new name.py\nsimilarity index 100%\nrename from old name.py\nrename to new name.py\n"
        "diff --git a/logo.bin b/logo.bin\nnew file mode 100644\nindex 0..1\nGIT binary patch\nliteral 3\nKcmZQzWMT#Y01f~L\n\nliteral 0\nHcmV?d00001\n\n"
        "diff --git a/run.sh b/run.sh\nold mode 100644\nnew mode 100755\n"
    )
    assert tool.stats(patch) == {"files": ["a.py", "gone.py", "new name.py", "logo.bin", "run.sh"], "added": 1, "removed": 3}


def test_stats_counts_only_lines_inside_hunks(tool):
    # A removed line "-- x" shows as "--- x" and an added "++ y" as "+++ y": they are content, not headers.
    patch = "diff --git a/q.sql b/q.sql\n--- a/q.sql\n+++ b/q.sql\n@@ -1,2 +1,2 @@\n--- x\n+++ y\n keep\n\\ No newline at end of file\n"
    assert tool.stats(patch) == {"files": ["q.sql"], "added": 1, "removed": 1}


def test_stats_reads_a_plain_unified_diff_and_quoted_paths(tool):
    patch = (
        "--- a.py\t2026-01-01 00:00:00\n+++ a.py\t2026-01-02 00:00:00\n@@ -1 +1 @@\n-x\n+y\n"
        "--- b.py\n+++ b.py\n@@ -0,0 +1 @@\n+z\n"
        'diff --git "a/caf\\303\\251.py" "b/caf\\303\\251.py"\n--- "a/caf\\303\\251.py"\n+++ "b/caf\\303\\251.py"\n@@ -1 +1 @@\n-x\n+y\n'
    )
    assert tool.stats(patch) == {"files": ["a.py", "b.py", "café.py"], "added": 3, "removed": 2}


def test_stats_of_an_empty_patch(tool):
    assert tool.stats("") == {"files": [], "added": 0, "removed": 0}


def test_stats_command_prints_json_and_refuses_a_missing_file(tool, tmp_path, capsys):
    path = tmp_path / "p.patch"
    path.write_text("--- a.py\n+++ a.py\n@@ -1 +1 @@\n-x\n+y\n", encoding="utf-8")
    assert tool.main(["stats", str(path)]) == 0
    assert json.loads(capsys.readouterr().out) == {"files": ["a.py"], "added": 1, "removed": 1}
    assert tool.main(["stats", str(tmp_path / "none.patch")]) == 2
    assert capsys.readouterr().err.strip()


def test_make_and_stats_agree(tool, tmp_path, capsys):
    repo = make_repo(tmp_path)
    (repo / "calc.py").write_text("def add(a, b):\n    return a + b\n", encoding="utf-8")
    (repo / "new.py").write_text("x = 1\ny = 2\n", encoding="utf-8")
    out = tmp_path / "p.patch"
    tool.main(["make", str(repo), str(out)])
    made = json.loads(capsys.readouterr().out)
    read = tool.stats(out.read_text())
    assert read["files"] == ["calc.py", "new.py"]
    assert made == {"files": 2, "added": read["added"], "removed": read["removed"]}
