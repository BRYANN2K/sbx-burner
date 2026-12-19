"""Unit tests for lab/preview.py: the plan and its execution with a fake sbx."""

import datetime as dt
import subprocess

import pytest

from lab import preview, runner

NOW = dt.datetime(2026, 11, 21, 10, 30, 0)


def _app(tmp_path, **files):
    app = tmp_path / "app"
    app.mkdir()
    for name, text in (files or {"index.html": "hi\n"}).items():
        (app / name).write_text(text)
    return app


def _plan(tmp_path, app, **kw):
    kw.setdefault("app_cmd", "python3 -m http.server 8000")
    kw.setdefault("app_port", 8000)
    return preview.build_plan(str(app), runs_dir=tmp_path / "runs", now=NOW, **kw)


def test_local_plan_holds_only_the_app_steps(tmp_path):
    plan = _plan(tmp_path, _app(tmp_path))
    assert plan.sandbox == "lab-preview-103000" and plan.run_id == "20261121-103000-preview"
    assert [s.name for s in plan.steps] == ["target-app-prepare", "create", "app-install", "app-start", "app-health"]
    create = plan.steps[1].argv
    assert create[:2] == ["sbx", "create"] and create[-2] == "shell" and create[-1] == str(plan.workspace)
    assert create[create.index("--publish") + 1] == "127.0.0.1:8000:8000"
    assert plan.url == "http://127.0.0.1:8000" and plan.stop == ["sbx", "rm", "--force", "lab-preview-103000"]


def test_install_hosts_open_for_the_install_and_close_before_the_start(tmp_path):
    app = _app(tmp_path, **{"package.json": '{"scripts": {"start": "node server.js"}}'})
    plan = _plan(tmp_path, app, host_port=18080)
    names = [s.name for s in plan.steps]
    assert plan.install_only, "a node app has install-only hosts"
    closes = [n for n in names if n.startswith("policy-close:")]
    assert closes == [f"policy-close:{h}" for h in plan.install_only]
    assert names.index("policy-allow-install") < names.index("app-install") < names.index(closes[0])
    assert names.index(closes[-1]) < names.index("app-start") < names.index("app-health")
    assert "127.0.0.1:18080:8000" in plan.steps[names.index("create")].argv


def test_remote_app_is_cloned_on_the_host(tmp_path):
    plan = preview.build_plan("example/app@main", app_cmd="npm start", app_port=3000, runs_dir=tmp_path / "runs", now=NOW)
    names = [s.name for s in plan.steps]
    assert names[:4] == ["target-clone", "target-app-prepare", "target-identity", "create"]
    assert all(s.host for s in plan.steps[:3])
    assert not {"credentials", "tools", "agent", "snapshot", "destroy"} & set(names)


@pytest.mark.parametrize(
    "kw",
    [{"host_port": 0}, {"host_port": 65536}, {"app_health": "health"}, {"app_port": 70000}],
)
def test_bad_options_are_refused(tmp_path, kw):
    with pytest.raises(runner.Refused) as exc:
        _plan(tmp_path, _app(tmp_path), **kw)
    assert exc.value.code == runner.EXIT_REFUSED


def test_remote_app_needs_a_port_and_runs_dir_stays_outside_the_app(tmp_path):
    with pytest.raises(runner.Refused, match="--app-port N is required with a remote APP"):
        preview.build_plan("example/app", app_cmd="npm start", runs_dir=tmp_path / "runs")
    app = _app(tmp_path)
    with pytest.raises(runner.Refused, match="runs folder"):
        preview.build_plan(str(app), app_cmd="x", app_port=8000, runs_dir=app / "runs")


def _fake(fail: str | None, calls: list):
    def execute(argv, timeout):
        calls.append(argv)
        failed = fail is not None and fail in " ".join(argv)
        return subprocess.CompletedProcess(argv, 1 if failed else 0, "", "boom s3cr3t-value" if failed else "")

    return execute


def test_success_leaves_the_sandbox_running(tmp_path):
    plan = _plan(tmp_path, _app(tmp_path))
    calls, lines = [], []
    assert preview.execute_plan(plan, _fake(None, calls), lines.append) == runner.EXIT_OK
    assert calls == [s.argv for s in plan.steps]
    assert (plan.run_dir / "logs" / "app-health.log").is_file()
    assert preview.ready_json(plan)["stop"] == plan.stop
    assert preview.ready_text(plan).splitlines() == ["Preview ready: http://127.0.0.1:8000", "Stop it: sbx rm --force lab-preview-103000"]


def test_failed_step_shows_the_app_log_and_removes_the_sandbox(tmp_path):
    app = _app(tmp_path, **{"index.html": "hi\n", ".env": "TOKEN=s3cr3t-value\n"})
    plan = _plan(tmp_path, app)
    calls, lines = [], []
    fake = _fake("http_code", calls)

    def execute(argv, timeout):
        if argv == plan.steps[-2].argv:  # app-start: the app writes its log in the workspace
            (plan.workspace / ".lab").mkdir(parents=True)
            (plan.workspace / ".lab" / "app.log").write_text("Traceback\nport in use s3cr3t-value\n")
        return fake(argv, timeout)

    assert preview.execute_plan(plan, execute, lines.append) == runner.EXIT_RUN_FAILED
    assert calls[-1] == plan.stop
    text = "\n".join(lines)
    assert "port in use" in text and "s3cr3t-value" not in text
    assert "s3cr3t-value" not in (plan.run_dir / "logs" / "app-health.log").read_text()


def test_failure_before_create_removes_nothing(tmp_path):
    plan = _plan(tmp_path, _app(tmp_path))
    calls = []
    assert preview.execute_plan(plan, _fake("prepare-app", calls), lambda _: None) == runner.EXIT_RUN_FAILED
    assert len(calls) == 1


def test_failed_removal_is_reported_with_the_stop_command(tmp_path):
    plan = _plan(tmp_path, _app(tmp_path))
    calls, lines = [], []

    def execute(argv, timeout):
        calls.append(argv)
        failed = "http_code" in " ".join(argv) or argv == plan.stop
        return subprocess.CompletedProcess(argv, 1 if failed else 0, "", "rm: daemon unreachable" if failed else "")

    assert preview.execute_plan(plan, execute, lines.append) == runner.EXIT_RUN_FAILED
    assert calls[-1] == plan.stop
    text = "\n".join(lines)
    assert "could not remove the sandbox" in text and "may still run" in text
    assert "sbx rm --force lab-preview-103000" in text and "daemon unreachable" in text
    assert "[exit 1]" in (plan.run_dir / "logs" / "remove.log").read_text()


def test_successful_removal_is_not_reported_as_a_failure(tmp_path):
    plan = _plan(tmp_path, _app(tmp_path))
    lines = []
    assert preview.execute_plan(plan, _fake("http_code", []), lines.append) == runner.EXIT_RUN_FAILED
    assert "could not remove" not in "\n".join(lines)


def test_failed_create_never_removes_a_sandbox_it_does_not_own(tmp_path):
    """Names have one-second resolution: a create that fails may have hit another preview's sandbox."""
    plan = _plan(tmp_path, _app(tmp_path))
    calls, lines = [], []
    assert preview.execute_plan(plan, _fake("sbx create", calls), lines.append) == runner.EXIT_RUN_FAILED
    assert plan.stop not in calls
    text = "\n".join(lines)
    assert "not removed" in text and "sbx rm --force lab-preview-103000" in text


def test_a_second_preview_in_the_same_second_is_refused_before_anything_runs(tmp_path):
    app = _app(tmp_path)
    first, second = _plan(tmp_path, app), _plan(tmp_path, app)
    assert first.run_dir == second.run_dir and first.sandbox == second.sandbox
    assert preview.execute_plan(first, _fake(None, []), lambda _: None) == runner.EXIT_OK
    marker = first.workspace / "marker"
    marker.write_text("first\n")
    calls = []
    with pytest.raises(runner.Refused) as exc:
        preview.execute_plan(second, _fake(None, calls), lambda _: None)
    assert exc.value.code == runner.EXIT_REFUSED and calls == []
    assert marker.read_text() == "first\n"


def test_preflight_needs_only_sbx(tmp_path):
    plan = _plan(tmp_path, _app(tmp_path))
    preview.preflight(plan, which=lambda _: "/usr/bin/sbx")
    with pytest.raises(runner.Refused) as exc:
        preview.preflight(plan, which=lambda _: None)
    assert exc.value.code == runner.EXIT_PREFLIGHT
