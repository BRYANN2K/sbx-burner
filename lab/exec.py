"""``lab exec APP --cmd CMD``: one command in a disposable sandbox, no agent.

The plan reuses the app steps of a preview (host copy, create, install
window) and then runs CMD once, after the install-only hosts are closed.
Nothing is published and nothing is started. The sandbox is removed when the
command ends, whatever its exit code, and the result is written to
``exec.json`` in the run directory.
"""

from __future__ import annotations

import datetime as _dt
import json
import secrets as _secrets
import shlex
import signal
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import evidence as evidence_mod
from . import preview, runner, sbx, sources
from .runner import Refused, Step

SCHEMA_VERSION = "1"
# The built-in sbx workload without an agent.
WORKLOAD = preview.WORKLOAD
DEFAULT_TIMEOUT_MIN = 30
OUTPUT_TAIL_LINES = 200
# Exit code recorded for a command stopped at the timeout (as timeout(1) does).
EXIT_TIMEOUT = 124

# Signals that end the run like Ctrl-C does: the sandbox is removed before burner exits.
STOP_SIGNALS = tuple(getattr(signal, n) for n in ("SIGTERM", "SIGHUP") if hasattr(signal, n))
# How long the check that the sandbox still answers may take, in seconds.
ALIVE_TIMEOUT = 60

# Runs the command: (argv, timeout in seconds, file for stdout+stderr) -> (exit code, timed out).
RunCommand = Callable[[list[str], "int | None", Path], "tuple[int, bool]"]


@dataclass
class ExecPlan:
    run_id: str
    run_dir: Path
    sandbox: str
    command: str
    timeout_min: int
    app: runner.AppSource
    install_only: list[str] = field(default_factory=list)
    steps: list[Step] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    @property
    def workspace(self) -> Path:
        return self.run_dir / "workspace"

    @property
    def workdir(self) -> Path:
        """The copy of APP, where the command runs."""
        return self.workspace / "app"

    @property
    def stop(self) -> list[str]:
        return sbx.rm(self.sandbox)


def _resolve_app(app_ref: str, command: str, app_install: str | None, app_env: str | None) -> runner.AppSource:
    """APP is a local folder. Its stack is read for the install only: nothing is started."""
    src = Path(app_ref).expanduser()
    if not src.is_dir():
        raise Refused(f"APP {app_ref}: not a folder (exec takes a local folder)")
    # The command stands where a preview has the start command, so the shared
    # prepare step accepts a folder with no detectable start command.
    app = runner.AppSource(src_path=src.resolve(), install=app_install, cmd=command)
    if app_env is not None:
        app.env_file = Path(app_env).expanduser().resolve()
        if not app.env_file.is_file():
            raise Refused(f"--app-env file not found: {app.env_file}")
        app.env_values = [v for v in sources.parse_env_file(app.env_file).values() if v]
    else:
        # The project's own .env is copied with the app: its values are masked too.
        own_env = app.src_path / ".env"
        if own_env.is_file() and not own_env.is_symlink():
            app.env_values = [v for v in sources.parse_env_file(own_env).values() if v]
    try:
        app.detected = sources.detect_stack(app.src_path, sources.parse_env_file(app.env_file) if app.env_file else {}) or {}
    except sources.SourceError as exc:
        raise Refused(f"APP {app_ref}: {exc}") from exc
    if app.install is None:
        app.install = app.detected.get("install")
    return app


def _with_toolchain(command: str, workspace: str, stack: str | None) -> str:
    """The command with the workspace's toolchain first on PATH, for a stack that may have downloaded one (npm: Node.js)."""
    if stack != "npm":
        return command
    return f'export PATH={shlex.quote(f"{workspace}/{sources.TOOLCHAIN_BIN}")}:"$PATH"\n{command}'


def build_plan(
    app_ref: str,
    command: str,
    *,
    app_install: str | None = None,
    app_env: str | None = None,
    timeout_min: int = DEFAULT_TIMEOUT_MIN,
    runs_dir: Path | None = None,
    now: _dt.datetime | None = None,
    suffix: str | None = None,
) -> ExecPlan:
    """Validate the request and build the plan. Runs nothing."""
    if not command or not command.strip():
        raise Refused("--cmd CMD is required: the command to run in the sandbox")
    if timeout_min < 1:
        raise Refused(f"--timeout-min {timeout_min}: must be at least 1")
    app = _resolve_app(app_ref, command, app_install, app_env)
    assert app.src_path is not None

    now = now or _dt.datetime.now()
    # Callers such as a build engine start several execs at once: the random
    # suffix keeps two runs of the same second apart, run dir and sandbox.
    suffix = suffix or _secrets.token_hex(2)
    run_id = f"{now.strftime('%Y%m%d-%H%M%S')}-exec-{suffix}"
    run_dir = (runs_dir or Path("runs")).expanduser().resolve() / run_id
    if sources._contains(app.src_path, run_dir):
        raise Refused(f"APP {app.src_path}: {sources.RUNS_INSIDE_APP}")
    sandbox = f"lab-exec-{now.strftime('%H%M%S')}-{suffix}"
    stack = app.detected.get("ecosystem")
    install_only = list(sources.ecosystem_hosts(stack))
    plan = ExecPlan(
        run_id=run_id, run_dir=run_dir, sandbox=sandbox, command=command, timeout_min=timeout_min, app=app, install_only=install_only
    )
    workspace = str(plan.workspace)
    plan.steps += runner.app_source_steps(app, app_ref, run_dir, workspace)
    plan.steps.append(
        Step("create", sbx.create(sandbox, WORKLOAD, workspace), "create the sandbox microVM with the app workspace; no port is published")
    )
    if install_only:
        plan.steps.append(
            Step("policy-allow-install", sbx.policy_allow(sandbox, install_only), "open the install-only hosts for the app install")
        )
    plan.steps.append(runner.app_install_step(sandbox, workspace, stack))
    for host in install_only:
        plan.steps.append(Step(f"policy-close:{host}", sbx.policy_rm(sandbox, host), "close an install-only host before the command runs"))
    plan.steps.append(
        Step(
            "exec",
            sbx.exec_(sandbox, ["sh", "-c", _with_toolchain(command, workspace, stack)], workdir=str(plan.workdir)),
            f"run the command in the copy of the app, stopped after {timeout_min} min; the sandbox is removed afterwards",
            timeout=timeout_min * 60,
        )
    )
    plan.notes.append(
        "The install and the command run inside the sandbox — lifecycle scripts (npm postinstall and similar) "
        "execute there, never on the host. The source was copied into the workspace; your folder is not modified."
    )
    if install_only:
        plan.notes.append("Install-only hosts are closed before the command runs: " + ", ".join(install_only))
    plan.notes.append("No agent, no credential and no published port. The command has the sandbox's default network policy and no more.")
    plan.notes.append(f"The sandbox is always removed at the end: {shlex.join(plan.stop)}")
    return plan


def render_plan(plan: ExecPlan) -> str:
    """The same text form as ``lab preview --dry-run``."""
    out = [
        "Plan for an exec (dry run: nothing is executed)",
        f"  sandbox:   {plan.sandbox}",
        f"  workload:  {WORKLOAD}",
        f"  run dir:   {plan.run_dir}",
        f"  app:       {plan.app.src_path}",
        f"  stack:     {plan.app.detected.get('ecosystem') or 'none detected'} · install: {plan.app.install or 'nothing to install'}",
        f"  command:   {plan.command}",
        f"  timeout:   {plan.timeout_min} min",
        f"  install:   {', '.join(plan.install_only) or 'no install-only host'}",
        "",
        "Steps:",
    ]
    for i, step in enumerate(plan.steps, 1):
        out += [f"  {i}. {step.name}{preview._flags(step)}: {step.why}", f"     $ {shlex.join(step.argv)}"]
    out += ["", "Notes:"] + [f"  - {n}" for n in plan.notes]
    return "\n".join(out)


def plan_json(plan: ExecPlan) -> dict[str, Any]:
    return {
        "schema_version": SCHEMA_VERSION,
        "sandbox": plan.sandbox,
        "command": plan.command,
        "timeout_min": plan.timeout_min,
        "steps": [{"name": s.name, "argv": s.argv} for s in plan.steps],
    }


class Stopped(Exception):
    """burner received a signal that asks it to stop (SIGTERM, SIGHUP)."""

    def __init__(self, signum: int) -> None:
        super().__init__(signal.Signals(signum).name)
        self.signum = signum


@contextmanager
def stop_signals_raise() -> Iterator[None]:
    """Turn SIGTERM and SIGHUP into ``Stopped`` so that ``finally`` blocks run.

    Their default action kills the process on the spot and would leave the
    sandbox behind. Handlers belong to the main thread: elsewhere this does nothing.
    """
    if threading.current_thread() is not threading.main_thread():
        yield
        return

    def stop(signum: int, _frame: Any) -> None:
        raise Stopped(signum)

    previous = {sig: signal.signal(sig, stop) for sig in STOP_SIGNALS}
    try:
        yield
    finally:
        for sig, handler in previous.items():
            signal.signal(sig, handler)


@contextmanager
def signals_ignored() -> Iterator[None]:
    """Ignore Ctrl-C, SIGTERM and SIGHUP while the sandbox is removed.

    A second signal must not stop the removal half-way. An ignored signal stays
    ignored in the ``sbx rm`` child, so a Ctrl-C sent to the whole terminal
    group does not kill it either. The removal has its own timeout.
    """
    if threading.current_thread() is not threading.main_thread():
        yield
        return
    previous = {sig: signal.signal(sig, signal.SIG_IGN) for sig in (signal.SIGINT, *STOP_SIGNALS)}
    try:
        yield
    finally:
        for sig, handler in previous.items():
            signal.signal(sig, handler)


def run_command(argv: list[str], timeout: int | None, out_path: Path) -> tuple[int, bool]:
    """Run the command with stdout and stderr in one file; stop it at the timeout."""
    with out_path.open("wb") as out:
        proc = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT)
        try:
            return proc.wait(timeout=timeout), False
        except subprocess.TimeoutExpired:
            return EXIT_TIMEOUT, True
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()


def execute_plan(
    plan: ExecPlan,
    execute: runner.Exec = runner._default_exec,
    run_cmd: RunCommand = run_command,
    log: Callable[[str], None] | None = None,
) -> tuple[int, dict[str, Any] | None]:
    """Run the steps, then remove the sandbox.

    Returns burner's exit code and the result object. The code is 0 once the
    command ran, whatever its own exit code; the result is None when the
    sandbox could not run it.
    """
    if log is None:

        def log(line: str) -> None:
            print(line, file=sys.stderr, flush=True)

    secrets = plan.app.env_values
    run_dir = plan.run_dir
    run_dir.parent.mkdir(parents=True, exist_ok=True)
    try:
        run_dir.mkdir(mode=0o700)
    except FileExistsError:
        raise Refused(f"{run_dir} already exists: another exec owns it. Run the command again.") from None
    (run_dir / "logs").mkdir(mode=0o700)
    plan.workspace.mkdir()

    def safe(text: str) -> str:
        return evidence_mod.redact(text or "", secrets)[0]

    def call(name: str, argv: list[str], timeout: int | None) -> tuple[int, str]:
        """Run one command, write its log, return its exit code and redacted stderr."""
        try:
            proc = execute(argv, timeout)
            rc, out, err = proc.returncode, proc.stdout, proc.stderr
        except subprocess.TimeoutExpired:
            rc, out, err = 124, "", f"timed out after {timeout}s"
        except OSError as exc:
            rc, out, err = 127, "", str(exc)
        (run_dir / "logs" / f"{name.replace(':', '_')}.log").write_text(
            f"$ {shlex.join(argv)}\n[exit {rc}]\n--- stdout ---\n{safe(out)}\n--- stderr ---\n{safe(err)}\n", encoding="utf-8"
        )
        return rc, preview._tail(safe(err).strip(), 15)

    def run_exec(step: Step) -> dict[str, Any] | None:
        log(f"==> {step.name}: {step.why}")
        log_path = run_dir / "exec.log"
        started = time.monotonic()
        try:
            rc, timed_out = run_cmd(step.argv, step.timeout, log_path)
        except OSError as exc:
            log(f"    the command could not be started: {exc}")
            return None
        seconds = round(time.monotonic() - started, 3)
        if rc != 0 and not timed_out:
            # `sbx exec` exits with the command's code, but also non-zero when it
            # could not reach the sandbox. Ask the sandbox: when it no longer
            # answers, the code is sbx's own and the command did not run.
            alive_rc, detail = call("exec-check", sbx.exec_(plan.sandbox, ["true"]), ALIVE_TIMEOUT)
            if alive_rc != 0:
                log(f"    sbx exec failed (exit {rc}) and the sandbox no longer answers: the command did not run; see {log_path}")
                if detail:
                    log(detail)
                return None
        try:
            output = safe(log_path.read_text(encoding="utf-8", errors="replace"))
        except OSError:
            output = ""
        log_path.write_text(output, encoding="utf-8")
        result = {
            "schema_version": SCHEMA_VERSION,
            "command": plan.command,
            "exit_code": rc,
            "timed_out": timed_out,
            "seconds": seconds,
            "output_tail": preview._tail(output, OUTPUT_TAIL_LINES),
        }
        (run_dir / "exec.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
        if timed_out:
            log(f"    stopped after {plan.timeout_min} min (--timeout-min)")
        return result

    def remove() -> None:
        log(f"==> remove: removing the sandbox {plan.sandbox}")
        rc, detail = call("remove", plan.stop, 300)
        if rc != 0:
            log(f"    could not remove the sandbox (exit {rc}): {plan.sandbox} may still run. Remove it yourself: {shlex.join(plan.stop)}")
            if detail:
                log(detail)

    # True only once `sbx create` succeeded: the sandbox is then this run's to remove.
    created = False
    current = ""
    result: dict[str, Any] | None = None
    with stop_signals_raise():
        try:
            for step in plan.steps:
                current = step.name
                if step.name == "exec":
                    result = run_exec(step)
                    continue
                log(f"==> {step.name}: {step.why}")
                rc, detail = call(step.name, step.argv, step.timeout)
                if rc != 0:
                    log(f"    failed (exit {rc}); see {run_dir / 'logs'}")
                    if detail:
                        log(detail)
                    return runner.EXIT_RUN_FAILED, None
                if step.name == "create":
                    created = True
        except (KeyboardInterrupt, Stopped) as exc:
            log("interrupted" if isinstance(exc, KeyboardInterrupt) else f"stopped by {exc}")
            # Stopped in the middle of `sbx create`: the sandbox may exist already.
            created = created or current == "create"
            return runner.EXIT_RUN_FAILED, None
        finally:
            if created:
                with signals_ignored():
                    remove()
    if result is None:
        return runner.EXIT_RUN_FAILED, None
    return runner.EXIT_OK, result


def result_text(result: dict[str, Any]) -> str:
    tail = result["output_tail"]
    last = f"exit {result['exit_code']}" + (" (timed out)" if result["timed_out"] else "")
    return f"{tail}\n{last}" if tail else last


def main(args: Any) -> int:
    """``lab exec`` after argument parsing."""
    try:
        plan = build_plan(
            args.app,
            args.cmd,
            app_install=args.app_install,
            app_env=args.app_env,
            timeout_min=args.timeout_min,
            runs_dir=args.runs_dir,
        )
        if args.dry_run:
            print(json.dumps(plan_json(plan), indent=2) if args.json else render_plan(plan))
            return runner.EXIT_OK
        preview.preflight(plan)
        code, result = execute_plan(plan)
        if result is not None:
            print(json.dumps(result, indent=2) if args.json else result_text(result))
        elif code != runner.EXIT_OK:
            print(f"error: the command did not run; step logs are in {plan.run_dir / 'logs'}", file=sys.stderr)
        return code
    except Refused as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return exc.code
    except OSError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return runner.EXIT_REFUSED
