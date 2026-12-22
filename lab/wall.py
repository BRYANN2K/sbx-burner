"""The account wall: what the sandboxed agent may reach of its provider.

sbx signs every request to the provider with the user's own login, and the
built-in agent kits open hosts no recipe asked for. For the agents with a
table below, the runner closes, per sandbox and before anything runs in it:

- every host a kit opened that the run does not declare;
- every path of the provider's hosts but the ones of the table.

Then it asks sbx whether one account path of each host is still allowed, and
stops the run when it is. Rules and facts: docs/security/agent-network.md
(checked on sbx 0.54).

Host steps call this file standalone, like sources.py: no lab imports.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

SBX = "sbx"

# agent → provider host → the paths that stay open. A path covers itself and
# what is under it. A new line here is a security decision: see the docs.
OPEN_PATHS: dict[str, dict[str, tuple[str, ...]]] = {
    "claude": {
        "api.anthropic.com:443": (
            "/v1/messages",
            "/api/claude_code/settings",
            "/api/claude_code/policy_limits",
            "/api/claude_cli/bootstrap",
        ),
        # Sign-in renewal.
        "platform.claude.com:443": ("/v1/oauth/token",),
    },
    "codex": {
        "chatgpt.com:443": ("/backend-api/codex",),
        "api.openai.com:443": ("/v1/responses", "/v1/chat/completions", "/v1/models"),
        "auth.openai.com:443": ("/oauth/token",),
    },
}

# Account paths asked to `sbx policy check http` after the rules: one allowed
# answer stops the run.
ACCOUNT_PATHS: dict[str, tuple[str, ...]] = {
    "api.anthropic.com:443": ("/api/oauth/profile", "/v1/files"),
    "platform.claude.com:443": ("/api/oauth/profile",),
    "chatgpt.com:443": ("/backend-api/me", "/backend-api/conversations", "/backend-api/wham/tasks"),
    "api.openai.com:443": ("/v1/files",),
    "auth.openai.com:443": ("/oauth/authorize",),
}

STATE_FILE = "account-wall.json"
_SEGMENT = re.compile(r"[a-z0-9_.-]+")


def has_table(agent: str) -> bool:
    return agent in OPEN_PATHS


def no_table_warning(agent: str) -> str:
    return (
        f"The account behind {agent} is reachable from the sandbox: burner has no path rules for this agent, so any program in "
        "the sandbox can call the provider with your login, and the hosts its kit opens stay open (docs/security/agent-network.md)."
    )


def no_kit_rule_warning(agent: str) -> str:
    return (
        f"No kit rule of the sandbox opens {agent}'s provider (sbx policy ls), so burner could not tell which hosts the kit opened: "
        "the provider's paths were closed and checked, but hosts that only the kit opened may still be open."
    )


def open_paths(agent: str) -> dict[str, list[str]]:
    return {host: list(paths) for host, paths in OPEN_PATHS.get(agent, {}).items()}


# --- path globs -----------------------------------------------------------
#
# sbx 0.54 has no "all but this path" rule. Its globs know `[!x]`, `{a,b}`,
# `*` (any characters of a segment, or none) and `**`; `?` and a trailing `/`
# are refused. So "every segment but these names" is spelled letter by letter,
# and each rule has the shape PREFIX/{...}{,/**}. A name that stays open is
# never written `name*`: with `{,/**}` that also closes what is under it.


def _other_names(names: set[str]) -> list[str]:
    """Globs that match, together, every non-empty segment that is not in ``names``."""
    out: list[str] = []
    for prefix in sorted({name[:i] for name in names for i in range(len(name) + 1)}):
        nxt = sorted(
            {name[len(prefix)] for name in names if name.startswith(prefix) and len(name) > len(prefix)}, key=lambda c: (c == "-", c)
        )
        if prefix and prefix not in names:
            out.append(prefix)
        if nxt:
            out += [f"{prefix}[!{''.join(nxt)}]", f"{prefix}[!{''.join(nxt)}]*"]
        else:
            out += [f"{prefix}[!/]", f"{prefix}[!/]*"]
    return out


def deny_globs(paths: tuple[str, ...] | list[str]) -> list[str]:
    """The path globs that deny everything but ``paths`` and what is under them."""
    for path in paths:
        if not path.startswith("/") or not all(_SEGMENT.fullmatch(s) for s in path[1:].split("/")):
            raise ValueError(f"not a path the wall can keep open: {path!r}")
    keep = sorted({p.lower() for p in paths})
    # A leaf (None) is an open path; a path under another open path adds nothing.
    tree: dict[str, dict | None] = {}
    for path in (p for p in keep if not any(p.startswith(q + "/") for q in keep)):
        node, segments = tree, path[1:].split("/")
        for segment in segments[:-1]:
            node = node.setdefault(segment, {})  # type: ignore[assignment]
        node[segments[-1]] = None
    exact: list[str] = [""]  # "/" itself and every prefix above an open path
    globs: list[str] = []

    def walk(node: dict[str, dict | None], prefix: str) -> None:
        globs.append(f"{prefix}/{{{','.join(_other_names(set(node)))}}}{{,/**}}")
        for name, child in sorted(node.items()):
            if child:
                exact.append(f"{prefix}/{name}".lstrip("/"))
                walk(child, f"{prefix}/{name}")

    walk(tree, "")
    return ["/" if exact == [""] else f"/{{{','.join(exact)}}}", *globs]


# --- sbx commands ---------------------------------------------------------


def policy_ls(name: str) -> list[str]:
    return [SBX, "policy", "ls", name, "--json"]


def deny_hosts(name: str, hosts: list[str]) -> list[str]:
    return [SBX, "policy", "deny", "network", "--sandbox", name, ",".join(hosts)]


def deny_path(name: str, host: str, glob: str) -> list[str]:
    return [SBX, "policy", "deny", "network", "--sandbox", name, "--method", "ANY", "--path", glob, host]


def check_http(name: str, url: str) -> list[str]:
    return [SBX, "policy", "check", "http", "--sandbox", name, "--json", url]


def close_argv(sandbox: str, agent: str, declared: list[str], later: list[str], state: Path) -> list[str]:
    argv = [sys.executable, str(Path(__file__).resolve()), "close", "--sandbox", sandbox, "--agent", agent, "--state", str(state)]
    return argv + ["--declared", ",".join(declared), "--later", ",".join(later)]


def close_later_argv(sandbox: str, state: Path) -> list[str]:
    return [sys.executable, str(Path(__file__).resolve()), "close-later", "--sandbox", sandbox, "--state", str(state)]


# --- the step ---------------------------------------------------------------


class WallError(Exception):
    pass


def _run(argv: list[str]) -> subprocess.CompletedProcess[str]:
    try:
        return subprocess.run(argv, capture_output=True, text=True, timeout=120)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return subprocess.CompletedProcess(argv, 127, "", str(exc))


def _covers(pattern: str, host: str) -> bool:
    """True when the declared ``pattern`` (host[:port], ``*.`` or ``**.`` wildcard) covers ``host``."""
    (p_host, _, p_port), (h_host, _, h_port) = pattern.lower().partition(":"), host.lower().partition(":")
    if p_port and h_port and p_port != h_port:
        return False
    if p_host.startswith("**."):
        return h_host.endswith(p_host[2:])
    if p_host.startswith("*."):
        return h_host.endswith(p_host[1:]) and "." not in h_host[: -len(p_host[1:])]
    return p_host == h_host


def kit_hosts(sandbox: str) -> list[str]:
    """The hosts the sandbox's kits opened: the network allow rules named ``kit:<name>``."""
    proc = _run(policy_ls(sandbox))
    try:
        rules = json.loads(proc.stdout)["rules"] if proc.returncode == 0 else None
    except (ValueError, KeyError, TypeError):
        rules = None
    if not isinstance(rules, list):
        raise WallError(f"the sandbox's rules cannot be read (sbx policy ls): {(proc.stderr or proc.stdout).strip()[-300:]}")
    hosts: list[str] = []
    for rule in rules:
        if isinstance(rule, dict) and str(rule.get("name", "")).startswith("kit:") and rule.get("decision") == "allow":
            if rule.get("resource_type") == "network":
                hosts += [str(r) for r in rule.get("resources") or []]
    return list(dict.fromkeys(hosts))


def _deny(argv: list[str], what: str) -> None:
    proc = _run(argv)
    if proc.returncode != 0:
        raise WallError(f"sbx refused to deny {what}: {(proc.stderr or proc.stdout).strip()[-300:]}")


def close(sandbox: str, agent: str, declared: list[str], later: list[str], state: Path) -> None:
    """Close the kit's undeclared hosts and the provider's account paths, then check; raises WallError."""
    result: dict[str, list[str]] = {"closed": [], "kit_open": [], "later": [], "unread": []}
    try:
        opened = kit_hosts(sandbox)
        if has_table(agent) and not any(_covers(h, p) for h in opened for p in OPEN_PATHS[agent]):
            # A built-in kit always opens its provider, so the kit's rules were not understood (another name,
            # another field). The paths are still closed and checked below; the kit's other hosts cannot be told.
            result["unread"] = [no_kit_rule_warning(agent)]
            print(f"account wall: {result['unread'][0]}", file=sys.stderr)
        declared = declared + list(OPEN_PATHS.get(agent, {}))  # the provider's hosts stay, path by path
        extra = [h for h in opened if not any(_covers(d, h) for d in declared)]
        # A kit wildcard that covers a declared host cannot be denied without closing that host too.
        wide = [h for h in extra if "*" in h and any(_covers(h, d) for d in declared)]
        if not has_table(agent):
            result["kit_open"] = extra
            return
        result["kit_open"] = wide
        result["later"] = [h for h in extra if h not in wide and any(_covers(x, h) for x in later)]
        now = [h for h in extra if h not in wide and h not in result["later"]]
        if now:
            _deny(deny_hosts(sandbox, now), "the kit's hosts " + ", ".join(now))
            result["closed"] = now
        for host, paths in OPEN_PATHS[agent].items():
            for glob in deny_globs(paths):
                _deny(deny_path(sandbox, host, glob), f"the account paths of {host}")
        for host in OPEN_PATHS[agent]:
            for path in ACCOUNT_PATHS[host]:
                url = f"https://{host.removesuffix(':443')}{path}"
                proc = _run(check_http(sandbox, url))
                try:
                    allowed = json.loads(proc.stdout)["allowed"]
                except (ValueError, KeyError, TypeError):
                    raise WallError(f"sbx policy check gave no answer for {url}: {(proc.stderr or proc.stdout).strip()[-300:]}") from None
                if allowed is not False:
                    raise WallError(f"the account path {url} is still allowed from the sandbox")
    finally:
        state.write_text(json.dumps(result, indent=1) + "\n", encoding="utf-8")


def close_later(sandbox: str, state: Path) -> None:
    """Deny the install-only hosts a kit also opens, once the runner's own allow is gone."""
    result = json.loads(state.read_text(encoding="utf-8"))
    hosts = result.get("later") or []
    if hosts:
        _deny(deny_hosts(sandbox, hosts), "the kit's install-only hosts " + ", ".join(hosts))
        result["closed"] = list(result.get("closed") or []) + hosts
    result["later"] = []
    state.write_text(json.dumps(result, indent=1) + "\n", encoding="utf-8")


def read_state(state: Path) -> dict[str, list[str]]:
    try:
        data = json.loads(state.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {k: [str(x) for x in v] for k, v in data.items() if isinstance(v, list)} if isinstance(data, dict) else {}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="close the user's account to the sandboxed agent (runner host step)")
    parser.add_argument("action", choices=("close", "close-later"))
    parser.add_argument("--sandbox", required=True)
    parser.add_argument("--state", required=True, type=Path)
    parser.add_argument("--agent", default="")
    parser.add_argument("--declared", default="")
    parser.add_argument("--later", default="")
    args = parser.parse_args(argv)
    try:
        if args.action == "close":
            close(args.sandbox, args.agent, [h for h in args.declared.split(",") if h], [h for h in args.later.split(",") if h], args.state)
        else:
            close_later(args.sandbox, args.state)
    except (WallError, OSError, ValueError) as exc:
        print(f"account wall: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
