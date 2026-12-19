"""``lab preview APP``: a PR's app in a disposable sandbox, on 127.0.0.1.

The plan reuses the app steps of a ``--target-app`` run (host clone and
prepare, create, install window, start, health) and nothing else: no agent,
no credential, no tools, no report. The app's port is published on the
host's loopback address only; no option widens it.
"""

from __future__ import annotations

import datetime as _dt
import json
import shlex
import shutil
import subprocess
import sys
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import evidence as evidence_mod
from . import runner, sbx, sources
from .runner import Refused, Step

SCHEMA_VERSION = "1"
# The built-in sbx workload without an agent.
WORKLOAD = "shell"
# The only address a preview is ever published on.
PUBLISH_HOST = "127.0.0.1"
APP_LOG_TAIL = 40


@dataclass
class PreviewPlan:
    run_id: str
    run_dir: Path
    sandbox: str
    url: str
    app: runner.AppSource
    source: str
    host_port: int
    install_only: list[str] = field(default_factory=list)
    steps: list[Step] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    @property
    def workspace(self) -> Path:
        return self.run_dir / "workspace"

    @property
    def stop(self) -> list[str]:
        return [sbx.SBX, "rm", "--force", self.sandbox]


def build_plan(
    app_ref: str,
    *,
    app_install: str | None = None,
    app_cmd: str | None = None,
    app_port: int | None = None,
    app_health: str | None = None,
    app_env: str | None = None,
    with_submodules: bool = False,
    host_port: int | None = None,
    runs_dir: Path | None = None,
    now: _dt.datetime | None = None,
) -> PreviewPlan:
    """Validate the request and build the preview plan. Runs nothing."""
    if host_port is not None and not 1 <= host_port <= 65535:
        raise Refused(f"--host-port {host_port}: not in 1-65535")
    if app_port is not None and not 1 <= app_port <= 65535:
        raise Refused(f"--app-port {app_port}: not in 1-65535")
    if app_health is not None and not app_health.startswith("/"):
        raise Refused(f"--app-health must be an HTTP path starting with '/', got {app_health!r}")
    app = runner.resolve_app(
        app_ref, app_install=app_install, app_cmd=app_cmd, app_port=app_port, app_health=app_health, app_env=app_env, label="APP"
    )
    assert app.port is not None
    if not 1 <= app.port <= 65535:
        raise Refused(f"APP {app_ref}: detected port {app.port} is not in 1-65535; pass --app-port N")
    host_port = app.port if host_port is None else host_port

    now = now or _dt.datetime.now()
    run_id = f"{now.strftime('%Y%m%d-%H%M%S')}-preview"
    run_dir = (runs_dir or Path("runs")).expanduser().resolve() / run_id
    if app.src_path is not None and sources._contains(app.src_path, run_dir):
        raise Refused(f"APP {app.src_path}: {sources.RUNS_INSIDE_APP}")
    sandbox = f"lab-preview-{now.strftime('%H%M%S')}"
    stack = app.detected.get("ecosystem")
    # Ecosystem hosts: the detected stack for a folder, the union for a repo
    # (its stack is only known after the host clone). Open for the install only.
    install_only = sources.all_ecosystem_hosts() if app.is_repo else list(sources.ecosystem_hosts(stack))
    plan = PreviewPlan(
        run_id=run_id,
        run_dir=run_dir,
        sandbox=sandbox,
        url=f"http://{PUBLISH_HOST}:{host_port}",
        app=app,
        source=app.repo_url or str(app.src_path),
        host_port=host_port,
        install_only=install_only,
    )
    workspace = str(plan.workspace)
    plan.steps += runner.app_source_steps(app, app_ref, run_dir, workspace, with_submodules=with_submodules)
    plan.steps.append(
        Step(
            "create",
            sbx.create(sandbox, WORKLOAD, workspace, publish=[f"{PUBLISH_HOST}:{host_port}:{app.port}"]),
            f"create the sandbox microVM with the app workspace; its port {app.port} is published on {PUBLISH_HOST}:{host_port} only",
        )
    )
    if install_only:
        plan.steps.append(
            Step("policy-allow-install", sbx.policy_allow(sandbox, install_only), "open the install-only hosts for the app install")
        )
    plan.steps.append(runner.app_install_step(sandbox, workspace, stack))
    for host in install_only:
        plan.steps.append(Step(f"policy-close:{host}", sbx.policy_rm(sandbox, host), "close an install-only host before the app starts"))
    plan.steps += runner.app_late_steps(sandbox, workspace, app.port, app.health or "/")
    plan.notes.append(
        "App install runs the ecosystem install inside the sandbox — lifecycle scripts (npm postinstall and similar) "
        "execute there, never on the host. The source was copied into the workspace; your folder is not modified."
    )
    if install_only:
        plan.notes.append("Install-only hosts are closed before the app starts: " + ", ".join(install_only))
    plan.notes.append(
        f"The app is published on {PUBLISH_HOST}:{host_port} only: every local process on this machine can reach it, nothing else can."
    )
    plan.notes.append("A successful preview leaves the sandbox running until you remove it.")
    return plan


def _flags(step: Step) -> str:
    return " [host]" if step.host else ""


def render_plan(plan: PreviewPlan) -> str:
    """The same text form as ``lab run --dry-run``."""
    app = plan.app
    parts = [app.detected.get("ecosystem") or "app"]
    if app.install:
        parts.append(f"install: {app.install}")
    parts += [f"start: {app.cmd or '(detected by target-app-prepare)'}", f"port {app.port}", f"health {app.health or '/'}"]
    out = [
        "Plan for a preview (dry run: nothing is executed)",
        f"  sandbox:   {plan.sandbox}",
        f"  workload:  {WORKLOAD}",
        f"  run dir:   {plan.run_dir}",
        f"  app:       {plan.source}",
        "  app run:   " + " · ".join(str(p) for p in parts),
        f"  url:       {plan.url}",
        f"  install:   {', '.join(plan.install_only) or 'no install-only host'}",
        "",
        "Steps:",
    ]
    for i, step in enumerate(plan.steps, 1):
        out += [f"  {i}. {step.name}{_flags(step)}: {step.why}", f"     $ {shlex.join(step.argv)}"]
    out += ["", "Notes:"] + [f"  - {n}" for n in plan.notes]
    return "\n".join(out)


def plan_json(plan: PreviewPlan) -> dict[str, Any]:
    return {
        "schema_version": SCHEMA_VERSION,
        "sandbox": plan.sandbox,
        "url": plan.url,
        "steps": [{"name": s.name, "argv": s.argv} for s in plan.steps],
    }


def ready_json(plan: PreviewPlan) -> dict[str, Any]:
    return {"schema_version": SCHEMA_VERSION, "sandbox": plan.sandbox, "url": plan.url, "stop": plan.stop, "run_dir": str(plan.run_dir)}


def preflight(plan: PreviewPlan, which: Callable[[str], str | None] = shutil.which) -> None:
    """A preview needs sbx and nothing else: no agent, so no credential."""
    if which(sbx.SBX) is None:
        raise Refused(
            "sbx is not installed or not on PATH. Install Docker Sandboxes: https://docs.docker.com/ai/sandboxes/install/",
            runner.EXIT_PREFLIGHT,
        )


def _tail(text: str, lines: int = APP_LOG_TAIL) -> str:
    return "\n".join(text.splitlines()[-lines:])


def execute_plan(
    plan: PreviewPlan,
    execute: runner.Exec = runner._default_exec,
    log: Callable[[str], None] | None = None,
) -> int:
    """Run the steps. Success leaves the sandbox running; a failure removes it."""
    if log is None:

        def log(line: str) -> None:
            print(line, file=sys.stderr, flush=True)

    secrets = plan.app.env_values
    run_dir = plan.run_dir
    # The run id and the sandbox name have one-second resolution. Claiming the
    # run directory is atomic: a second preview of the same second stops here,
    # before it can touch the first one's workspace or sandbox.
    run_dir.parent.mkdir(parents=True, exist_ok=True)
    try:
        run_dir.mkdir(mode=0o700)
    except FileExistsError:
        raise Refused(
            f"{run_dir} already exists: another preview started in the same second "
            f"(it owns the sandbox {plan.sandbox}). Run the command again."
        ) from None
    (run_dir / "logs").mkdir(mode=0o700)
    plan.workspace.mkdir()
    # True only once `sbx create` succeeded: the sandbox is then this run's to remove.
    created = False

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
        return rc, _tail(safe(err).strip(), 15)

    def run_step(step: Step) -> bool:
        log(f"==> {step.name}: {step.why}")
        rc, detail = call(step.name, step.argv, step.timeout)
        if rc != 0:
            log(f"    failed (exit {rc}); see {run_dir / 'logs'}")
            if detail:
                log(detail)
        return rc == 0

    def remove() -> None:
        log(f"==> remove: the preview failed, removing the sandbox {plan.sandbox}")
        rc, detail = call("remove", plan.stop, 300)
        if rc != 0:
            log(
                f"    could not remove the sandbox (exit {rc}): {plan.sandbox} may still run, "
                f"with its port published on {plan.url}. Remove it yourself: {shlex.join(plan.stop)}"
            )
            if detail:
                log(detail)

    def not_removed() -> None:
        log(
            f"    the sandbox {plan.sandbox} was not removed: `sbx create` did not succeed, so the name may belong "
            f"to another preview started in the same second. If `sbx ls` shows a leftover of this run, "
            f"remove it: {shlex.join(plan.stop)}"
        )

    creating = False
    try:
        for step in plan.steps:
            creating = step.name == "create"
            ok = run_step(step)
            if creating and ok:
                created = True
            if not ok:
                app_log = plan.workspace / ".lab" / "app.log"
                try:
                    tail = _tail(safe(app_log.read_text(encoding="utf-8", errors="replace")))
                except OSError:
                    tail = ""
                if tail:
                    log(f"--- last lines of the app log ({app_log}) ---\n{tail}")
                if created:
                    remove()
                elif creating:
                    not_removed()
                return runner.EXIT_RUN_FAILED
    except KeyboardInterrupt:
        log("interrupted")
        if created:
            remove()
        elif creating:
            not_removed()
        return runner.EXIT_RUN_FAILED
    return runner.EXIT_OK


def ready_text(plan: PreviewPlan) -> str:
    return f"Preview ready: {plan.url}\nStop it: {shlex.join(plan.stop)}"


def main(args: Any) -> int:
    """``lab preview`` after argument parsing."""
    try:
        plan = build_plan(
            args.app,
            app_install=args.app_install,
            app_cmd=args.app_cmd,
            app_port=args.app_port,
            app_health=args.app_health,
            app_env=args.app_env,
            with_submodules=args.with_submodules,
            host_port=args.host_port,
            runs_dir=args.runs_dir,
        )
        if args.dry_run:
            print(json.dumps(plan_json(plan), indent=2) if args.json else render_plan(plan))
            return runner.EXIT_OK
        preflight(plan)
        code = execute_plan(plan)
        if code == runner.EXIT_OK:
            print(json.dumps(ready_json(plan), indent=2) if args.json else ready_text(plan))
        return code
    except Refused as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return exc.code
    except OSError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return runner.EXIT_REFUSED
