"""Acceptance tests for agent-account-wall: the agent in the sandbox reaches its model, never the user's account."""

import json
import os
import re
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
RULES = Path(__file__).resolve().parent / "recorded_rules.json"
AGENT_FLAG = {"claude": "--dangerously-skip-permissions", "codex": "--dangerously-bypass-approvals-and-sandbox", "cursor": "cursor-agent"}

# Logs every call. `policy ls` gives the rules recorded from a real sandbox of FAKE_AGENT, `policy check http` says
# denied. FAKE_LS_FAIL, FAKE_DENY_FAIL: that call fails. FAKE_ACCOUNT_OPEN: the check says allowed.
FAKE_SBX = """#!/usr/bin/env python3
import json, os, sys
a = sys.argv[1:]
with open(os.environ["FAKE_SBX_LOG"], "a") as f:
    f.write(json.dumps(a) + "\\n")
env = os.environ.get
if a[:2] == ["secret", "ls"]:
    print("anthropic openai cursor devin")
elif a[:2] == ["policy", "ls"]:
    if env("FAKE_LS_FAIL"):
        sys.exit("error: daemon is not running")
    name = next((x for x in a[2:] if not x.startswith("-")), "unknown")
    agent = env("FAKE_AGENT", "claude")
    rules = json.load(open(env("FAKE_RULES")))["rules"]
    print(json.dumps({"rules": rules.get(agent, rules["codex"])}).replace("SANDBOX", name))
elif a[:3] == ["policy", "deny", "network"]:
    if env("FAKE_DENY_FAIL"):
        sys.exit("error: rule refused")
elif a[:3] == ["policy", "check", "http"]:
    url = next(x for x in a[3:] if x.startswith("https://"))
    allowed = bool(env("FAKE_ACCOUNT_OPEN"))
    print(json.dumps({"action": "http:request:get", "allowed": allowed, "resource_type": "http:endpoint", "target": url, "type": "http"}))
    sys.exit(0 if allowed else 1)
"""

# Checked one by one on real sandboxes (sbx 0.54.0) with the rules this spec describes.
OPEN = {
    "api.anthropic.com": ["/v1/messages", "/v1/messages/count_tokens", "/api/claude_code/settings", "/api/claude_code/policy_limits",
                          "/api/claude_cli/bootstrap"],
    "platform.claude.com": ["/v1/oauth/token"],
    "chatgpt.com": ["/backend-api/codex", "/backend-api/codex/responses", "/backend-api/codex/models"],
    "api.openai.com": ["/v1/responses", "/v1/chat/completions", "/v1/models"],
    "auth.openai.com": ["/oauth/token"],
}
CLOSED = {
    "api.anthropic.com": ["/", "/v1", "/v1/m", "/v1/messagesx", "/v1/messagesx/y", "/v1/models", "/v1/mcp_servers", "/v1/memory_stores/x",
                          "/v1/files", "/v1/files/x/content", "/v1/code/triggers", "/v1/code/sessions/x/events", "/v1/sessions",
                          "/v1/organizations/me", "/api", "/api/oauth/profile", "/api/claude_code", "/api/claude_code/organizations",
                          "/api/claude_cli_profile", "/api/organizations/x/files", "/apix", "/v2/messages", "/z"],
    "platform.claude.com": ["/", "/v1", "/v1/files", "/v1/oauth", "/v1/oauth/tokenx", "/v1/oauth/x", "/api/oauth/profile"],
    "chatgpt.com": ["/", "/x", "/back/x", "/backend-api", "/backend-apix/y", "/backend-api/me", "/backend-api/c", "/backend-api/cx",
                    "/backend-api/codexx", "/backend-api/codexx/y", "/backend-api/conversations", "/backend-api/conversation/x",
                    "/backend-api/wham/tasks", "/backend-api/accounts/check", "/public-api/x"],
    "api.openai.com": ["/", "/v1", "/v1/files", "/v1/fine_tuning/jobs", "/v1/chat", "/v1/chat/completionsx", "/v1/organization/users"],
    "auth.openai.com": ["/", "/oauth", "/oauth/authorize", "/oauth/tokenx", "/api/accounts"],
}
HOSTS = {"claude": ("api.anthropic.com", "platform.claude.com"), "codex": ("chatgpt.com", "api.openai.com", "auth.openai.com")}
KIT_ONLY = {
    "claude": {"downloads.claude.ai:443", "claude.com:443", "mcp-proxy.anthropic.com:443", "bridge.claudeusercontent.com:443", "dhi.io:80"},
    "codex": {"openai.com:443", "files.openai.com:443", "releases.openai.com:443", "api.github.com:443", "github.com:443",
              "release-assets.githubusercontent.com:443", "codeload.github.com:443", "dhi.io:80"},
}


def glob_re(glob: str) -> re.Pattern:
    """The path globs of sbx 0.54 as observed: `*` is one character or more inside a segment, `**` anything, [!x], {a,b}."""
    out, i, depth = "", 0, 0
    while i < len(glob):
        c = glob[i]
        if glob.startswith("**", i):
            out, i = out + ".*", i + 2
            continue
        if c == "*":
            out += "[^/]+"
        elif c == "[":
            end = glob.index("]", i + 2)
            body = glob[i + 1:end]
            out += "[^/" + re.escape(body[1:]) + "]" if body[0] in "!^" else "[" + re.escape(body) + "]"
            i = end
        elif c == "{":
            out, depth = out + "(?:", depth + 1
        elif c == "}":
            out, depth = out + ")", depth - 1
        elif c == "," and depth:
            out += "|"
        else:
            out += re.escape(c)
        i += 1
    return re.compile(out, re.IGNORECASE)


class WallTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name).resolve()
        (self.tmp / "bin").mkdir()
        (self.tmp / "bin" / "sbx").write_text(FAKE_SBX)
        (self.tmp / "bin" / "sbx").chmod(0o755)
        self.log = self.tmp / "sbx.jsonl"
        self.target = self.tmp / "target"
        self.target.mkdir()
        (self.target / "calc.py").write_text("x = 1\n")
        git = ["git", "-C", str(self.target), "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false"]
        for args in (["init", "-q"], ["add", "-A"], ["commit", "-q", "-m", "one"]):
            subprocess.run([*git, *args], check=True, capture_output=True)
        (self.tmp / "task.md").write_text("Change calc.py.\n")

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def lab(self, *args: str, **env) -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, "-m", "lab", *args], cwd=ROOT, capture_output=True, text=True, timeout=300,
                              env={**os.environ, "PATH": f"{self.tmp / 'bin'}{os.pathsep}{os.environ['PATH']}",
                                   "FAKE_SBX_LOG": str(self.log), "FAKE_RULES": str(RULES), **env})

    def run_agent(self, agent: str = "claude", *more: str, **env) -> tuple[subprocess.CompletedProcess, Path]:
        self.log.unlink(missing_ok=True)
        runs = Path(tempfile.mkdtemp(prefix="runs-", dir=self.tmp))
        p = self.lab("run", "dev/agent-dev", "--agent", agent, "--target", str(self.target), "--prompt-file", str(self.tmp / "task.md"),
                     "--runs-dir", str(runs), *more, FAKE_AGENT=agent, **env)
        return p, runs

    def calls(self) -> list[list[str]]:
        return [json.loads(x) for x in self.log.read_text().splitlines()] if self.log.exists() else []

    def report(self, runs: Path) -> dict:
        found = list(runs.glob("*/report.json"))
        self.assertEqual(len(found), 1, "no report.json")
        return json.loads(found[0].read_text())

    def first_exec(self) -> int:
        return next((i for i, c in enumerate(self.calls()) if c[0] == "exec"), len(self.calls()))

    def agent_call(self, agent: str) -> int:
        return next(i for i, c in enumerate(self.calls()) if c[0] == "exec" and AGENT_FLAG[agent] in c)

    def denies(self, start: int = 0, end: int | None = None) -> tuple[set[str], dict[str, list[str]]]:
        """The hosts denied as a whole, and the path globs denied per host, among the calls [start, end)."""
        whole: set[str] = set()
        globs: dict[str, list[str]] = {}
        for c in self.calls()[start:end]:
            if c[:3] != ["policy", "deny", "network"]:
                continue
            self.assertIn("--sandbox", c, "a deny that is not scoped to the sandbox")
            if "--path" in c:
                self.assertEqual(c[c.index("--method") + 1], "ANY", c)
                host = next(x for x in c[3:] if re.fullmatch(r"[a-z0-9.-]+\.[a-z]+:\d+", x))
                globs.setdefault(host.rsplit(":", 1)[0], []).append(c[c.index("--path") + 1])
            else:
                for x in c[3:]:
                    whole.update(h for h in x.split(",") if re.fullmatch(r"[a-z0-9.-]+:\d+", h))
        return whole, globs

    # --- AC-1 ---------------------------------------------------------------------------------------------------

    def test_ac1_no_connector_in_a_run(self):
        self.run_agent("claude")
        create = next(c for c in self.calls() if c[0] == "create")
        self.assertEqual(create[create.index("--static-mcp") + 1], "none")
        agent = self.calls()[self.agent_call("claude")]
        self.assertIn("--strict-mcp-config", agent)
        self.assertLess(agent.index("--strict-mcp-config"), agent.index("-p"), "a flag after the prompt")
        self.assertIn("ENABLE_CLAUDEAI_MCP_SERVERS=false", agent)

    def test_ac1_no_connector_in_the_other_modes_and_commands(self):
        base = ("run", "dev/agent-dev", "--target", str(self.target), "--prompt-file", str(self.tmp / "task.md"), "--runs-dir",
                str(self.tmp / "dry"), "--dry-run")
        self.assertIn("--strict-mcp-config", self.lab(*base, "--interactive").stdout)
        self.assertIn("ENABLE_CLAUDEAI_MCP_SERVERS=false", self.lab(*base, "--acp").stdout)
        app = self.tmp / "app"
        app.mkdir()
        (app / "package.json").write_text(json.dumps({"name": "t", "scripts": {"start": "node s.js"}}))
        (app / "s.js").write_text("1\n")
        for args in (("exec", str(app), "--cmd", "true", "--dry-run"), ("preview", str(app), "--dry-run")):
            p = self.lab(*args)
            self.assertIn("--static-mcp none", p.stdout, args[0] + p.stderr[-500:])

    # --- AC-2, AC-3, AC-4 -----------------------------------------------------------------------------------------

    def check_wall(self, agent: str) -> None:
        self.run_agent(agent)
        whole, globs = self.denies(0, self.first_exec())
        self.assertLess(self.first_exec(), len(self.calls()), "nothing ran in the sandbox")
        self.assertEqual(KIT_ONLY[agent] - whole, set(), "a host the kit opened stays open")
        for host in HOSTS[agent]:
            self.assertNotIn(f"{host}:443", whole, "the agent's own host is closed")
            patterns = globs.get(host, [])
            for g in patterns:
                self.assertNotIn("?", g)
                self.assertTrue(g == "/" or not g.endswith("/"), g)
            res = [glob_re(g) for g in patterns]
            self.assertEqual([p for p in CLOSED[host] if not any(r.fullmatch(p) for r in res)], [], f"{host}: account paths left open")
            self.assertEqual([p for p in OPEN[host] if any(r.fullmatch(p) for r in res)], [], f"{host}: paths the agent needs are closed")

    def test_ac2_ac4_a_claude_run(self):
        self.check_wall("claude")

    def test_ac2_ac4_a_codex_run(self):
        self.check_wall("codex")

    def test_ac3_an_install_only_host_of_the_kit_is_closed_before_the_agent(self):
        self.run_agent("claude")
        first, agent = self.first_exec(), self.agent_call("claude")
        self.assertNotIn("deb.debian.org:80", self.denies(0, first)[0], "closed while the tools still need it")
        rm = next(i for i, c in enumerate(self.calls()) if c[:2] == ["policy", "rm"] and "deb.debian.org:80" in c)
        self.assertIn("deb.debian.org:80", self.denies(rm + 1, agent)[0], "the kit still opens it for the agent")

    # --- AC-5 ---------------------------------------------------------------------------------------------------

    def check_stops(self, **env) -> None:
        p, runs = self.run_agent("claude", **env)
        self.assertNotEqual(p.returncode, 0)
        self.assertEqual([c for c in self.calls() if c[0] == "exec"], [], "something ran in the sandbox")
        self.assertTrue([c for c in self.calls() if c[0] == "rm"], "the sandbox was not removed")
        self.assertRegex(self.report(runs)["run"]["status"], r"(?i)polic|account|egress|network")

    def test_ac5_rules_that_cannot_be_read(self):
        self.check_stops(FAKE_LS_FAIL="1")

    def test_ac5_a_deny_that_fails(self):
        self.check_stops(FAKE_DENY_FAIL="1")

    def test_ac5_an_account_path_that_is_still_allowed(self):
        self.check_stops(FAKE_ACCOUNT_OPEN="1")
        checked = {re.match(r"https://([^/:]+)", u).group(1) for c in self.calls() if c[:3] == ["policy", "check", "http"] for u in c
                   if u.startswith("https://")}
        self.assertTrue(checked & set(HOSTS["claude"]), checked)

    def test_ac5_every_provider_host_is_checked(self):
        for agent in ("claude", "codex"):
            self.run_agent(agent)
            urls = [u for c in self.calls()[:self.first_exec()] if c[:3] == ["policy", "check", "http"] for u in c if u.startswith("https://")]
            self.assertEqual({re.match(r"https://([^/:]+)", u).group(1) for u in urls}, set(HOSTS[agent]))

    # --- AC-6, AC-7 ----------------------------------------------------------------------------------------------

    def test_ac6_the_report_says_what_is_open(self):
        _, runs = self.run_agent("claude")
        policy = self.report(runs)["run"]["policy"]
        self.assertEqual(KIT_ONLY["claude"] - set(policy["closed"]), set())
        self.assertIn("deb.debian.org:80", policy["closed"])
        paths = {h.rsplit(":", 1)[0] if ":" in h else h: v for h, v in policy["paths"].items()}
        self.assertIn("/v1/messages", paths["api.anthropic.com"])
        self.assertEqual(list(paths["platform.claude.com"]), ["/v1/oauth/token"])

    def test_ac6_an_agent_without_a_table_is_named(self):
        _, runs = self.run_agent("cursor")
        self.assertTrue(self.report(runs)["run"]["policy"]["kit_open"])
        md = next(runs.glob("*/report.md")).read_text()
        self.assertRegex(md, r"(?i)account.*cursor|cursor.*account")

    def test_ac7_the_docs(self):
        page = (ROOT / "docs" / "security" / "agent-network.md").read_text()
        for needle in ("/v1/messages", "/backend-api/codex", "/v1/oauth/token", "mcp-proxy.anthropic.com", "0.54", "cursor", "opencode", "devin"):
            self.assertIn(needle, page)
        for name in ("SECURITY.md", "docs/scope-and-safety.md"):
            self.assertIn("agent-network.md", (ROOT / name).read_text(), name)


if __name__ == "__main__":
    unittest.main()
