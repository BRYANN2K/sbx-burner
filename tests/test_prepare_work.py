"""run.prepare_work: the plan, the lint rule and the rendered project scripts."""

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from lab import lint, runner, sources
from tests.test_runner import _argv, _names, _plan

NPM_HOSTS = ["registry.npmjs.org:443", "nodejs.org:443"]
ON = ("  snapshot: false\n", "  snapshot: false\n  prepare_work: true\n")
GIT = ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false"]

FAKE_NPM = """#!/usr/bin/env bash
echo "$*" >>"$FAKE_NPM_LOG"
mkdir -p node_modules/x
echo 1 >node_modules/x/index.js
if [ -n "${FAKE_NPM_LEAVES:-}" ]; then echo built >"$FAKE_NPM_LEAVES"; fi
"""


def git(repo: Path, *args: str) -> str:
    return subprocess.run([*GIT, "-C", str(repo), *args], check=True, capture_output=True, text=True).stdout.strip()


def _target(tmp_path: Path, files: dict[str, str], *, init: bool = True) -> Path:
    target = tmp_path / "target"
    target.mkdir()
    for rel, text in files.items():
        (target / rel).parent.mkdir(parents=True, exist_ok=True)
        (target / rel).write_text(text)
    if init:
        git(target, "init", "-q")
        git(target, "add", "-A")
        git(target, "commit", "-q", "-m", "one")
    return target


def _prepare(tmp_path: Path, target: Path, **env: str) -> tuple[subprocess.CompletedProcess, Path, Path]:
    """Run the rendered project-prepare.sh in a workspace of its own, with a fake npm."""
    ws = tmp_path / "ws"
    (ws / "evidence").mkdir(parents=True)
    sources.write_project_scripts(target, ws)
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    (fake_bin / "npm").write_text(FAKE_NPM)
    (fake_bin / "npm").chmod(0o755)
    npm_log = tmp_path / "npm.log"
    base = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    proc = subprocess.run(
        ["bash", ".lab/project-prepare.sh"],
        cwd=ws,
        capture_output=True,
        text=True,
        timeout=120,
        env={
            **base,
            "PATH": f"{fake_bin}{os.pathsep}{base['PATH']}",
            "HOME": str(ws),
            "FAKE_NPM_LOG": str(npm_log),
            "LAB_TARGET_PATH": str(target),
            **env,
        },
    )
    return proc, ws, npm_log


# --- the plan ---------------------------------------------------------------


def test_without_the_key_the_plan_is_as_before(make_recipe, repo, tmp_path):
    target = _target(tmp_path, {"package.json": "{}"}, init=False)
    plan = _plan(make_recipe(), repo, tmp_path, target=str(target))
    assert "project-install" not in _names(plan) and "project-scripts" not in _names(plan)
    assert not any(h in " ".join(_argv(plan, "policy-allow-install")) for h in NPM_HOSTS)
    assert "work/" not in runner.workspace_manifest(plan)


def test_a_node_target_gets_the_step_and_the_npm_hosts(make_recipe, repo, tmp_path):
    target = _target(tmp_path, {"package.json": "{}"}, init=False)
    plan = _plan(make_recipe(**{"recipe.yaml": ON}), repo, tmp_path, target=str(target))
    names = _names(plan)
    assert _argv(plan, "policy-allow-install")[-1].split(",")[-2:] == NPM_HOSTS
    assert names.index("project-scripts") < names.index("create") < names.index("tools") < names.index("project-install")
    for host in NPM_HOSTS:
        assert names.index("project-install") < names.index(f"policy-close:{host}") < names.index("agent")
    assert all(host not in _argv(plan, "policy-allow")[-1] for host in NPM_HOSTS)
    step = next(s for s in plan.all_steps() if s.name == "project-install")
    assert step.argv[-2:] == ["bash", ".lab/project-install.sh"]
    assert "LAB_TARGET_PATH=/home/agent/target" in step.argv
    assert step.argv[step.argv.index("--workdir") + 1] == str(plan.workspace)
    scripts = next(s for s in plan.all_steps() if s.name == "project-scripts")
    assert scripts.host and scripts.argv[-3:] == ["project-scripts", str(target.resolve()), str(plan.workspace)]
    assert {"work/", ".lab/project-install.sh", ".lab/project-prepare.sh"} <= set(runner.workspace_manifest(plan))
    task = runner.task_markdown(plan)
    assert "`work/` in the workspace is prepared by the runner" in task


def test_a_target_without_package_json_opens_no_npm_host(make_recipe, repo, tmp_path):
    target = _target(tmp_path, {"calc.py": "x = 1\n"}, init=False)
    plan = _plan(make_recipe(**{"recipe.yaml": ON}), repo, tmp_path, target=str(target))
    assert "project-install" in _names(plan)
    assert not any(host in " ".join(s.argv) for s in plan.all_steps() for host in NPM_HOSTS)


def test_a_repo_target_opens_the_npm_hosts_only_for_a_clone_with_package_json(make_recipe, repo, tmp_path):
    recipe = make_recipe(**{"recipe.yaml": ("  targets: [path]\n", "  targets: [path, repo]\n  prepare_work: true\n")})
    plan = _plan(recipe, repo, tmp_path, target_repo="owner/project")
    names = _names(plan)
    assert names.index("target-clone") < names.index("project-scripts") < names.index("create")
    assert _argv(plan, "project-scripts")[-2:] == [str(plan.run_dir / "target-repo"), str(plan.workspace)]
    # The content of the clone is not known when the plan is built: no step opens the hosts without a guard.
    # The account wall names them only to deny them, after the install window, when a kit opens them too.
    named = [s.name for s in plan.all_steps() if any(h in " ".join(s.argv) for h in NPM_HOSTS)]
    unguarded = [n for n in named if "policy-" not in n and n != "account-wall"]
    assert unguarded == []
    assert not any(n.startswith("policy-close:") and n.split(":", 1)[1] in NPM_HOSTS for n in names)
    assert (
        names.index("create")
        < names.index("policy-allow-project")
        < names.index("project-install")
        < names.index("policy-close-project")
        < names.index("agent")
    )
    for name in ("policy-allow-project", "policy-close-project"):
        step = next(s for s in plan.all_steps() if s.name == name)
        assert step.host and step.argv[:2] == ["bash", "-c"]
        assert all(host in step.argv[2] for host in NPM_HOSTS)


@pytest.mark.parametrize("files,opened", [({"package.json": "{}"}, True), ({"calc.py": "x = 1\n"}, False)])
def test_the_guard_of_a_repo_target_reads_the_rendered_scripts(make_recipe, repo, tmp_path, files, opened):
    recipe = make_recipe(**{"recipe.yaml": ("  targets: [path]\n", "  targets: [path, repo]\n  prepare_work: true\n")})
    plan = _plan(recipe, repo, tmp_path, target_repo="owner/project")
    sources.write_project_scripts(_target(tmp_path, files), Path(plan.workspace))
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    log = tmp_path / "sbx.log"
    (fake_bin / "sbx").write_text(f'#!/usr/bin/env bash\necho "$*" >>{log}\n')
    (fake_bin / "sbx").chmod(0o755)
    env = {**os.environ, "PATH": f"{fake_bin}{os.pathsep}{os.environ['PATH']}"}
    for name in ("policy-allow-project", "policy-close-project"):
        proc = subprocess.run(_argv(plan, name), env=env, capture_output=True, text=True, timeout=60)
        assert proc.returncode == 0, proc.stderr
    calls = log.read_text().splitlines() if log.exists() else []
    if opened:
        assert [c.split()[:2] for c in calls] == [["policy", "allow"], ["policy", "rm"], ["policy", "rm"]]
        assert all(any(host in c for c in calls[:1]) and any(host in c for c in calls[1:]) for host in NPM_HOSTS)
    else:
        assert calls == []


# --- lint -------------------------------------------------------------------


@pytest.mark.parametrize(
    "old,new,needle",
    [
        (ON[0], '  snapshot: false\n  prepare_work: "yes"\n', "run.prepare_work must be true or false"),
        (ON[0], "  snapshot: false\n  prepare_work: 1\n", "run.prepare_work must be true or false"),
        ("  targets: [path]\n", "  targets: [url]\n  prepare_work: true\n", "needs a 'path' or 'repo' target"),
    ],
)
def test_lint_refuses_a_bad_prepare_work(make_recipe, repo, old, new, needle):
    make_recipe(**{"recipe.yaml": (old, new)})
    errors = "\n".join(lint.lint_all(repo).get("devsecops/demo", []))
    assert needle in errors, errors


@pytest.mark.parametrize("value", ["true", "false"])
def test_lint_accepts_a_boolean_prepare_work(make_recipe, repo, value):
    make_recipe(**{"recipe.yaml": (ON[0], f"  snapshot: false\n  prepare_work: {value}\n")})
    assert not any("prepare_work" in e for e in lint.lint_all(repo).get("devsecops/demo", []))


# --- the rendered scripts ---------------------------------------------------


def test_scripts_for_a_node_target(tmp_path):
    target = _target(tmp_path, {"package.json": json.dumps({"engines": {"node": ">=18"}})}, init=False)
    assert sources.write_project_scripts(target, tmp_path / "ws") == {"node": 18}
    lab = tmp_path / "ws" / ".lab"
    assert "latest-v18.x" in (lab / "node-toolchain.sh").read_text()
    install = (lab / "project-install.sh").read_text()
    assert install.index("bash .lab/node-toolchain.sh") < install.index("ln -sf") < install.index("bash .lab/project-prepare.sh")
    assert 'ln -sf "$PWD/.lab/toolchain/bin/$name" "/usr/local/bin/$name"' in install
    assert "for name in node npm npx; do" in install
    for name in ("project-install.sh", "project-prepare.sh"):
        assert subprocess.run(["bash", "-n", str(lab / name)]).returncode == 0


def test_scripts_for_a_target_without_package_json(tmp_path):
    target = _target(tmp_path, {"calc.py": "x = 1\n"}, init=False)
    assert sources.write_project_scripts(target, tmp_path / "ws") == {"node": None}
    lab = tmp_path / "ws" / ".lab"
    assert not (lab / "node-toolchain.sh").exists()
    install = (lab / "project-install.sh").read_text()
    assert "node" not in install and "/usr/local/bin" not in install
    assert install.rstrip().endswith("bash .lab/project-prepare.sh")


def test_project_scripts_action_refuses_a_missing_folder(tmp_path, capsys):
    assert sources.main(["project-scripts", str(tmp_path / "nope"), str(tmp_path / "ws")]) == 2
    assert "not a folder" in capsys.readouterr().err


# --- project-prepare.sh on the host -----------------------------------------


def test_a_plain_folder_becomes_a_checkout_with_one_commit(tmp_path):
    target = _target(tmp_path, {"calc.py": "x = 1\n", "sub/a.txt": "a\n"}, init=False)
    proc, ws, npm_log = _prepare(tmp_path, target)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    work = ws / "work"
    assert git(work, "rev-list", "--count", "HEAD") == "1"
    assert git(work, "log", "-1", "--format=%s|%an|%ae") == "baseline: the target as given|agent-dev|agent-dev@example.invalid"
    assert sorted(git(work, "ls-files").splitlines()) == ["calc.py", "sub/a.txt"]
    assert git(work, "status", "--porcelain") == ""
    assert not (ws / "evidence/artifacts/status-before.txt").exists()
    assert not npm_log.exists()


def test_a_subfolder_of_a_repository_gets_its_own_checkout(tmp_path):
    """work/ must be the top of its checkout, not a folder inside an outer one."""
    outer = _target(tmp_path, {"pkg/calc.py": "x = 1\n"})
    ws = outer / "runs" / "ws"
    (ws / "evidence").mkdir(parents=True)
    sources.write_project_scripts(outer / "pkg", ws)
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    proc = subprocess.run(
        ["bash", ".lab/project-prepare.sh"],
        cwd=ws,
        capture_output=True,
        text=True,
        timeout=120,
        env={**env, "HOME": str(ws), "LAB_TARGET_PATH": str(outer / "pkg")},
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert (ws / "work" / ".git").is_dir()
    assert git(ws / "work", "ls-files") == "calc.py"


def test_a_host_node_modules_is_replaced_and_never_in_the_patch(tmp_path):
    pkg = json.dumps({"name": "t", "dependencies": {"x": "1.0.0"}})
    target = _target(tmp_path, {"package.json": pkg, ".gitignore": "node_modules/\n"})
    (target / "node_modules" / "host-build").mkdir(parents=True)
    proc, ws, npm_log = _prepare(tmp_path, target)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    work = ws / "work"
    assert not (work / "node_modules" / "host-build").exists()
    assert (work / "node_modules" / "x").is_dir()
    assert npm_log.read_text().split()[:2] == ["install", "--no-package-lock"]
    assert "/node_modules/" in (work / ".git/info/exclude").read_text()
    assert git(work, "status", "--porcelain") == ""
    assert (target / "node_modules" / "host-build").is_dir(), "the target changed"


def test_a_vendored_node_modules_is_kept_and_nothing_is_installed(tmp_path):
    pkg = json.dumps({"name": "t", "dependencies": {"x": "1.0.0"}})
    target = _target(tmp_path, {"package.json": pkg, "node_modules/x/index.js": "vendored\n"})
    proc, ws, npm_log = _prepare(tmp_path, target)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert not npm_log.exists()
    assert (ws / "work/node_modules/x/index.js").read_text() == "vendored\n"
    assert git(ws / "work", "status", "--porcelain") == ""


def test_a_file_left_by_the_install_is_never_in_the_patch(tmp_path):
    pkg = json.dumps({"name": "t", "optionalDependencies": {"x": "1.0.0"}})
    target = _target(tmp_path, {"package.json": pkg})
    proc, ws, _ = _prepare(tmp_path, target, FAKE_NPM_LEAVES="postinstall.out")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert (ws / "work/postinstall.out").is_file()
    assert git(ws / "work", "status", "--porcelain") == ""
    assert git(ws / "work", "rev-list", "--count", "HEAD") == "1"


def test_an_install_that_changes_a_tracked_file_fails_the_step(tmp_path):
    pkg = json.dumps({"name": "t", "dependencies": {"x": "1.0.0"}})
    target = _target(tmp_path, {"package.json": pkg, "built.txt": "source\n"})
    proc, _, _ = _prepare(tmp_path, target, FAKE_NPM_LEAVES="built.txt")
    assert proc.returncode != 0
    assert "work/ is not clean after the install" in proc.stderr


def test_prepare_refuses_without_the_target_or_over_an_existing_work(tmp_path):
    target = _target(tmp_path, {"calc.py": "x = 1\n"})
    proc, ws, _ = _prepare(tmp_path, target, LAB_TARGET_PATH="")
    assert proc.returncode != 0 and "LAB_TARGET_PATH" in proc.stderr
    (ws / "work").mkdir()
    proc = subprocess.run(
        ["bash", ".lab/project-prepare.sh"], cwd=ws, capture_output=True, text=True, env={**os.environ, "LAB_TARGET_PATH": str(target)}
    )
    assert proc.returncode != 0 and "already there" in proc.stderr


# --- the reviewer's findings ---------------------------------------------------


@pytest.mark.parametrize("init", [True, False])
def test_a_host_node_modules_the_target_does_not_ignore_is_not_the_baseline(tmp_path, init):
    pkg = json.dumps({"name": "t", "dependencies": {"x": "1.0.0"}})
    target = _target(tmp_path, {"package.json": pkg}, init=init)
    (target / "node_modules" / "host-build").mkdir(parents=True)
    (target / "node_modules" / "host-build" / "index.js").write_text("host\n")
    proc, ws, npm_log = _prepare(tmp_path, target)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    work = ws / "work"
    assert npm_log.read_text().split()[:2] == ["install", "--no-package-lock"]
    assert not (work / "node_modules" / "host-build").exists()
    assert git(work, "ls-files", "node_modules") == ""
    assert git(work, "status", "--porcelain") == ""
    if init:
        assert not (ws / "evidence/artifacts/status-before.txt").exists(), "node_modules is not uncommitted work"


def test_a_worktree_keeps_the_files_tracked_despite_gitignore(tmp_path):
    target = _target(tmp_path, {"calc.py": "x = 1\n", ".gitignore": "dist/\n"})
    (target / "dist").mkdir()
    (target / "dist" / "kept.js").write_text("kept\n")
    (target / "dist" / "gone.js").write_text("gone\n")
    (target / "dist" / "junk.js").write_text("junk\n")
    git(target, "add", "-f", "dist/kept.js", "dist/gone.js")
    git(target, "commit", "-q", "-m", "two")
    (target / "dist" / "gone.js").unlink()
    ws = tmp_path / "ws"
    # Rendered on the host, where the repository is there; in the sandbox it is not.
    sources.write_project_scripts(target, ws)
    assert (ws / ".lab" / sources.FORCE_ADD_FILE).read_bytes().split(b"\0")[:2] == [b"dist/gone.js", b"dist/kept.js"]
    shutil.rmtree(target / ".git")
    (target / ".git").write_text("gitdir: /nonexistent/x\n")
    (ws / "evidence").mkdir()
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    proc = subprocess.run(
        ["bash", ".lab/project-prepare.sh"],
        cwd=ws,
        capture_output=True,
        text=True,
        timeout=120,
        env={**env, "HOME": str(ws), "LAB_TARGET_PATH": str(target)},
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    work = ws / "work"
    assert git(work, "ls-files").split() == [".gitignore", "calc.py", "dist/kept.js"]
    assert git(work, "rev-list", "--count", "HEAD") == "1"
    assert git(work, "status", "--porcelain") == ""
    (work / "dist" / "kept.js").write_text("edited\n")
    assert git(work, "status", "--porcelain") == "M dist/kept.js"


def test_a_worktree_with_its_folder_there_is_not_used_as_the_checkout(tmp_path):
    main = _target(tmp_path, {"calc.py": "x = 1\n"})
    tree = tmp_path / "tree"
    git(main, "worktree", "add", "-q", "-b", "side", str(tree))
    head = git(main, "rev-parse", "side")
    (tree / "new.py").write_text("y = 2\n")
    proc, ws, _ = _prepare(tmp_path, tree)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert (ws / "work" / ".git").is_dir()
    assert git(ws / "work", "rev-list", "--count", "HEAD") == "1"
    assert git(main, "rev-parse", "side") == head, "the target's repository got a commit"
    assert git(tree, "status", "--porcelain") == "?? new.py"


@pytest.mark.parametrize("text", ["{not json", "[]", '"x"'])
def test_a_package_json_that_cannot_be_read_fails_the_step(tmp_path, text):
    target = _target(tmp_path, {"package.json": text})
    proc, _, npm_log = _prepare(tmp_path, target)
    assert proc.returncode != 0
    assert "package.json cannot be read" in proc.stderr
    assert not npm_log.exists()


def test_a_package_json_with_a_bom_has_its_dependencies_installed(tmp_path):
    target = _target(tmp_path, {"package.json": "\ufeff" + json.dumps({"name": "t", "devDependencies": {"x": "1.0.0"}})})
    proc, ws, npm_log = _prepare(tmp_path, target)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert npm_log.read_text().split()[:2] == ["install", "--no-package-lock"]
    assert (ws / "work/node_modules/x").is_dir()


@pytest.mark.parametrize("lock", ["pnpm-lock.yaml", "yarn.lock"])
def test_the_dependencies_of_a_pnpm_or_yarn_project_are_not_installed(tmp_path, lock):
    pkg = json.dumps({"name": "t", "dependencies": {"x": "workspace:*"}})
    target = _target(tmp_path, {"package.json": pkg, lock: "\n"})
    proc, ws, npm_log = _prepare(tmp_path, target)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert not npm_log.exists()
    assert "pnpm or yarn project" in proc.stdout
    assert git(ws / "work", "status", "--porcelain") == ""


def test_a_lock_of_npm_wins_over_a_yarn_lock(tmp_path):
    pkg = json.dumps({"name": "t", "dependencies": {"x": "1.0.0"}})
    target = _target(tmp_path, {"package.json": pkg, "yarn.lock": "\n", "package-lock.json": "{}"})
    proc, _, npm_log = _prepare(tmp_path, target)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert npm_log.read_text().split()[0] == "ci"


def test_a_dirty_submodule_stops_before_the_install_with_its_own_message(tmp_path):
    sub = tmp_path / "sub"
    sub.mkdir()
    (sub / "lib.py").write_text("a = 1\n")
    git(sub, "init", "-q")
    git(sub, "add", "-A")
    git(sub, "commit", "-q", "-m", "sub")
    pkg = json.dumps({"name": "t", "dependencies": {"x": "1.0.0"}})
    target = _target(tmp_path, {"package.json": pkg})
    git(target, "-c", "protocol.file.allow=always", "submodule", "add", "-q", str(sub), "vendor")
    git(target, "commit", "-q", "-m", "two")
    (target / "vendor" / "lib.py").write_text("a = 2\n")
    proc, _, npm_log = _prepare(tmp_path, target)
    assert proc.returncode != 0
    assert "after the baseline commit" in proc.stderr and "submodule" in proc.stderr
    assert "after the install" not in proc.stderr
    assert not npm_log.exists()
