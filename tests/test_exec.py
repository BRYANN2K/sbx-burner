"""Unit tests for lab/exec.py: the plan and its execution with a fake sbx."""

import datetime as dt
import json
import os
import signal
import subprocess
import sys
import textwrap
import time
from pathlib import Path

import pytest

from lab import exec as exec_mod
from lab import runner

NOW = dt.datetime(2026, 11, 21, 10, 30, 0)


def _app(tmp_path, **files):
    app = tmp_path / "app"
    app.mkdir()
    for name, text in (files or {"index.html": "hi\n"}).items():
        (app / name).write_text(text)
    return app


def _plan(tmp_path, app, command="sh test.sh", **kw):
    return exec_mod.build_plan(str(app), command, runs_dir=tmp_path / "runs", now=NOW, suffix="ab12", **kw)


def _fake(fail: str | None, calls: list):
    def execute(argv, timeout):
        calls.append(argv)
        failed = fail is not None and fail in " ".join(argv)
        return subprocess.CompletedProcess(argv, 1 if failed else 0, "", "boom" if failed else "")

    return execute


def _command(code: int, output: str, calls: list, timed_out: bool = False):
    def run_command(argv, timeout, out_path):
        calls.append(argv)
        out_path.write_text(output)
        return code, timed_out

    return run_command


def test_plan_holds_the_app_steps_and_one_exec_step(tmp_path):
    plan = _plan(tmp_path, _app(tmp_path))
    assert plan.sandbox == "lab-exec-103000-ab12" and plan.run_id == "20261121-103000-exec-ab12"
    assert [s.name for s in plan.steps] == ["target-app-prepare", "create", "app-install", "exec"]
    create = plan.steps[1].argv
    assert create[:2] == ["sbx", "create"] and create[-2] == "shell" and create[-1] == str(plan.workspace)
    assert "--publish" not in create
    step = plan.steps[-1]
    assert step.argv[-3:] == ["sh", "-c", "sh test.sh"]
    assert step.argv[step.argv.index("--workdir") + 1] == str(plan.workspace / "app")
    assert step.timeout == 30 * 60
    assert plan.stop == ["sbx", "rm", "--force", "lab-exec-103000-ab12"]


def test_a_node_app_opens_nodejs_org_for_the_install_and_runs_with_the_toolchain_on_path(tmp_path):
    plan = _plan(tmp_path, _app(tmp_path, **{"package.json": "{}"}), command="node --test")
    names = [s.name for s in plan.steps]
    assert "nodejs.org:443" in plan.install_only
    assert names.index("app-install") < names.index("policy-close:nodejs.org:443") < names.index("exec")
    step = plan.steps[-1]
    assert step.argv[-3:-1] == ["sh", "-c"]
    script = step.argv[-1]
    assert script.endswith("node --test")
    assert script.index(f"{plan.workspace}/.lab/toolchain/bin") < script.index("node --test")
    # Another stack runs its command as given, and nodejs.org stays closed.
    (tmp_path / "py").mkdir()
    other = _plan(tmp_path, _app(tmp_path / "py", **{"requirements.txt": ""}))
    assert other.steps[-1].argv[-3:] == ["sh", "-c", "sh test.sh"]
    assert "nodejs.org:443" not in other.install_only


def test_two_plans_of_the_same_second_do_not_share_a_name(tmp_path):
    app = _app(tmp_path)
    first = exec_mod.build_plan(str(app), "true", runs_dir=tmp_path / "runs", now=NOW)
    second = exec_mod.build_plan(str(app), "true", runs_dir=tmp_path / "runs", now=NOW)
    assert first.sandbox != second.sandbox and first.run_dir != second.run_dir


def test_install_hosts_open_for_the_install_and_close_before_the_command(tmp_path):
    app = _app(tmp_path, **{"package.json": '{"scripts": {"test": "node --test"}}'})
    plan = _plan(tmp_path, app, command="npm test", timeout_min=5)
    names = [s.name for s in plan.steps]
    assert plan.install_only, "a node app has install-only hosts"
    closes = [n for n in names if n.startswith("policy-close:")]
    assert closes == [f"policy-close:{h}" for h in plan.install_only]
    assert names.index("policy-allow-install") < names.index("app-install") < names.index(closes[0])
    assert names.index(closes[-1]) < names.index("exec") == len(names) - 1
    assert plan.steps[-1].timeout == 300
    assert not {"credentials", "tools", "agent", "report", "app-start", "app-health"} & set(names)


@pytest.mark.parametrize("kw", [{"command": ""}, {"command": "  "}, {"timeout_min": 0}, {"timeout_min": -1}, {"app_env": "missing.env"}])
def test_bad_options_are_refused(tmp_path, kw):
    with pytest.raises(runner.Refused) as exc:
        _plan(tmp_path, _app(tmp_path), **kw)
    assert exc.value.code == runner.EXIT_REFUSED


def test_app_must_be_a_folder_outside_the_runs_dir(tmp_path):
    app = _app(tmp_path)
    with pytest.raises(runner.Refused, match="not a folder"):
        exec_mod.build_plan(str(tmp_path / "missing"), "true", runs_dir=tmp_path / "runs")
    with pytest.raises(runner.Refused, match="not a folder"):
        exec_mod.build_plan("owner/repo@main", "true", runs_dir=tmp_path / "runs")
    with pytest.raises(runner.Refused, match="runs folder"):
        exec_mod.build_plan(str(app), "true", runs_dir=app / "runs")


def test_the_exit_code_comes_back_and_the_sandbox_is_removed(tmp_path):
    plan = _plan(tmp_path, _app(tmp_path))
    calls, lines = [], []
    output = "".join(f"line {i}\n" for i in range(300))
    code, result = exec_mod.execute_plan(plan, _fake(None, calls), _command(3, output, calls), lines.append)
    assert code == runner.EXIT_OK
    check = ["sbx", "exec", plan.sandbox, "--", "true"]
    assert calls == [s.argv for s in plan.steps] + [check, plan.stop]
    assert result["schema_version"] == "1" and result["command"] == "sh test.sh"
    assert result["exit_code"] == 3 and result["timed_out"] is False and isinstance(result["seconds"], float)
    tail = result["output_tail"].splitlines()
    assert len(tail) == 200 and tail[0] == "line 100" and tail[-1] == "line 299"
    assert json.loads((plan.run_dir / "exec.json").read_text()) == result
    assert (plan.run_dir / "exec.log").read_text() == output
    assert list(result) == ["schema_version", "command", "exit_code", "timed_out", "seconds", "output_tail"]


def test_a_timeout_is_reported_and_the_sandbox_is_removed(tmp_path):
    plan = _plan(tmp_path, _app(tmp_path))
    calls = []
    code, result = exec_mod.execute_plan(plan, _fake(None, calls), _command(124, "partial\n", calls, True), lambda _: None)
    assert code == runner.EXIT_OK and result["timed_out"] is True and result["exit_code"] == 124
    assert result["output_tail"] == "partial" and calls[-1] == plan.stop


def test_env_values_never_reach_the_output(tmp_path):
    app = _app(tmp_path, **{"index.html": "hi\n", ".env": "TOKEN=s3cr3t-value\n"})
    plan = _plan(tmp_path, app)
    _, result = exec_mod.execute_plan(plan, _fake(None, []), _command(0, "token s3cr3t-value\n", []), lambda _: None)
    assert "s3cr3t-value" not in result["output_tail"] and "token" in result["output_tail"]
    assert "s3cr3t-value" not in (plan.run_dir / "exec.log").read_text()
    assert "s3cr3t-value" not in (plan.run_dir / "exec.json").read_text()


def test_failed_install_removes_the_sandbox_and_writes_no_result(tmp_path):
    plan = _plan(tmp_path, _app(tmp_path))
    calls, ran, lines = [], [], []
    code, result = exec_mod.execute_plan(plan, _fake("app-install.sh", calls), _command(0, "", ran), lines.append)
    assert code == runner.EXIT_RUN_FAILED and result is None
    assert ran == [] and calls[-1] == plan.stop
    assert not (plan.run_dir / "exec.json").exists()
    assert "app-install" in "\n".join(lines)


def test_failure_before_create_removes_nothing(tmp_path):
    plan = _plan(tmp_path, _app(tmp_path))
    calls = []
    code, result = exec_mod.execute_plan(plan, _fake("prepare-app", calls), _command(0, "", calls), lambda _: None)
    assert code == runner.EXIT_RUN_FAILED and result is None and len(calls) == 1


def test_failed_create_removes_nothing(tmp_path):
    plan = _plan(tmp_path, _app(tmp_path))
    calls = []
    code, _ = exec_mod.execute_plan(plan, _fake("sbx create", calls), _command(0, "", calls), lambda _: None)
    assert code == runner.EXIT_RUN_FAILED and plan.stop not in calls


def test_a_command_that_cannot_start_is_a_failed_run(tmp_path):
    plan = _plan(tmp_path, _app(tmp_path))
    calls, lines = [], []

    def run_command(argv, timeout, out_path):
        raise FileNotFoundError("sbx")

    code, result = exec_mod.execute_plan(plan, _fake(None, calls), run_command, lines.append)
    assert code == runner.EXIT_RUN_FAILED and result is None and calls[-1] == plan.stop
    assert not (plan.run_dir / "exec.json").exists()


def test_a_failing_sbx_exec_is_a_failed_run_not_the_commands_exit_code(tmp_path):
    plan = _plan(tmp_path, _app(tmp_path))
    calls, lines = [], []
    # The sandbox is gone: `sbx exec` fails for the command and for the check after it.
    execute = _fake(f"sbx exec {plan.sandbox} -- true", calls)
    code, result = exec_mod.execute_plan(plan, execute, _command(1, "Error: no such sandbox\n", calls), lines.append)
    assert code == runner.EXIT_RUN_FAILED and result is None
    assert not (plan.run_dir / "exec.json").exists()
    assert "no such sandbox" in (plan.run_dir / "exec.log").read_text()
    assert calls[-1] == plan.stop
    assert "the command did not run" in "\n".join(lines)


def test_a_command_that_exits_zero_needs_no_check(tmp_path):
    plan = _plan(tmp_path, _app(tmp_path))
    calls = []
    code, result = exec_mod.execute_plan(plan, _fake(None, calls), _command(0, "ok\n", calls), lambda _: None)
    assert code == runner.EXIT_OK and result["exit_code"] == 0
    assert calls == [s.argv for s in plan.steps] + [plan.stop]


@pytest.mark.parametrize("signame", ["SIGTERM", "SIGHUP"])
def test_a_stop_signal_removes_the_sandbox(tmp_path, signame):
    plan = _plan(tmp_path, _app(tmp_path))
    calls, lines = [], []

    def run_command(argv, timeout, out_path):
        os.kill(os.getpid(), getattr(signal, signame))
        time.sleep(5)  # the handler raises here, as it would in a real wait
        raise AssertionError("the signal did not interrupt the command")

    before = signal.getsignal(signal.SIGTERM)
    code, result = exec_mod.execute_plan(plan, _fake(None, calls), run_command, lines.append)
    assert code == runner.EXIT_RUN_FAILED and result is None and calls[-1] == plan.stop
    assert f"stopped by {signame}" in lines
    assert signal.getsignal(signal.SIGTERM) is before, "the handlers are restored"


def test_a_stop_signal_during_create_still_removes_the_sandbox(tmp_path):
    plan = _plan(tmp_path, _app(tmp_path))
    calls = []

    def execute(argv, timeout):
        calls.append(argv)
        if argv[:2] == ["sbx", "create"]:
            raise exec_mod.Stopped(signal.SIGTERM)
        return subprocess.CompletedProcess(argv, 0, "", "")

    code, _ = exec_mod.execute_plan(plan, execute, _command(0, "", calls), lambda _: None)
    assert code == runner.EXIT_RUN_FAILED and calls[-1] == plan.stop


def test_sigterm_on_the_real_process_removes_the_sandbox(tmp_path):
    """End to end: `python -m lab exec` with a fake sbx whose command hangs, then SIGTERM."""
    app = _app(tmp_path)
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    log = tmp_path / "sbx.jsonl"
    started = tmp_path / "started"
    fake = bin_dir / "sbx"
    fake.write_text(
        textwrap.dedent(
            """\
            #!/usr/bin/env python3
            import json, os, sys, time
            args = sys.argv[1:]
            with open(os.environ["FAKE_SBX_LOG"], "a") as f:
                f.write(json.dumps(args) + "\\n")
            if "hang-here" in " ".join(args):
                open(os.environ["FAKE_SBX_STARTED"], "w").close()
                time.sleep(60)
            if args[:2] == ["secret", "ls"]:
                sys.exit(1)
            """
        )
    )
    fake.chmod(0o755)
    env = {**os.environ, "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}", "FAKE_SBX_LOG": str(log), "FAKE_SBX_STARTED": str(started)}
    root = Path(exec_mod.__file__).resolve().parents[1]
    argv = [sys.executable, "-m", "lab", "exec", str(app), "--cmd", "hang-here", "--runs-dir", str(tmp_path / "runs")]
    proc = subprocess.Popen(argv, cwd=root, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        deadline = time.monotonic() + 60
        while not started.exists() and proc.poll() is None and time.monotonic() < deadline:
            time.sleep(0.05)
        assert started.exists(), "the command never started"
        proc.send_signal(signal.SIGTERM)
        _, err = proc.communicate(timeout=60)
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()
    assert proc.returncode == runner.EXIT_RUN_FAILED, err
    sent = [json.loads(x) for x in log.read_text().splitlines()]
    create = next(c for c in sent if c[:1] == ["create"])
    assert ["rm", "--force", create[create.index("--name") + 1]] in [c[:3] for c in sent]
    assert not list((tmp_path / "runs").rglob("exec.json"))


def test_failed_removal_is_reported_with_the_stop_command(tmp_path):
    plan = _plan(tmp_path, _app(tmp_path))
    lines = []

    def execute(argv, timeout):
        failed = argv == plan.stop
        return subprocess.CompletedProcess(argv, 1 if failed else 0, "", "rm: daemon unreachable" if failed else "")

    code, result = exec_mod.execute_plan(plan, execute, _command(0, "ok\n", []), lines.append)
    text = "\n".join(lines)
    assert code == runner.EXIT_OK and result["exit_code"] == 0
    assert "could not remove the sandbox" in text and "sbx rm --force lab-exec-103000-ab12" in text and "daemon unreachable" in text


def test_an_existing_run_dir_is_refused_before_anything_runs(tmp_path):
    plan = _plan(tmp_path, _app(tmp_path))
    plan.run_dir.mkdir(parents=True)
    calls = []
    with pytest.raises(runner.Refused):
        exec_mod.execute_plan(plan, _fake(None, calls), _command(0, "", calls), lambda _: None)
    assert calls == []


def test_the_default_command_runner_merges_output_and_stops_at_the_timeout(tmp_path):
    out = tmp_path / "out.log"
    argv = [sys.executable, "-c", "import sys; print('to-stdout'); print('to-stderr', file=sys.stderr); sys.exit(7)"]
    assert exec_mod.run_command(argv, 60, out) == (7, False)
    assert "to-stdout" in out.read_text() and "to-stderr" in out.read_text()
    argv = [sys.executable, "-c", "import time; print('started', flush=True); time.sleep(60)"]
    assert exec_mod.run_command(argv, 2, out) == (exec_mod.EXIT_TIMEOUT, True)
    assert "started" in out.read_text()


def test_renderings(tmp_path):
    plan = _plan(tmp_path, _app(tmp_path), command="node --test")
    text = exec_mod.render_plan(plan)
    assert "lab-exec-103000-ab12" in text and "node --test" in text and "exec:" in text
    data = exec_mod.plan_json(plan)
    assert data["schema_version"] == "1" and data["command"] == "node --test" and data["timeout_min"] == 30
    assert [s["name"] for s in data["steps"]] == [s.name for s in plan.steps]
    result = {"exit_code": 3, "timed_out": False, "output_tail": "a\nb"}
    assert exec_mod.result_text(result) == "a\nb\nexit 3"
    assert exec_mod.result_text({"exit_code": 0, "timed_out": False, "output_tail": ""}) == "exit 0"
    assert exec_mod.result_text({"exit_code": 124, "timed_out": True, "output_tail": ""}) == "exit 124 (timed out)"
