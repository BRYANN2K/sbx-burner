"""lab/wall.py: the path globs and the account-wall step, with sbx faked in-process."""

import json
import re
import subprocess

import pytest

from lab import wall

KIT = ["api.anthropic.com:443", "platform.claude.com:443", "mcp-proxy.anthropic.com:443", "deb.debian.org:80", "*.claude.ai:443"]


def _re(glob: str, star: str) -> re.Pattern:
    """The path globs of sbx 0.54. Measured on a real sandbox: `/v1*` closes `/v1` and `/v1*{,/**}` closes
    `/v1/messages`, so `*` also takes nothing, but `/v1*{,/**}` leaves `/v1` open. The rules must hold both ways."""
    out = re.escape(glob).replace(r"\*\*", ".*").replace(r"\*", star)
    out = re.sub(r"\\\[!([^\]]+)\\\]", r"[^/\1]", out).replace(r"\{", "(?:").replace(r"\}", ")").replace(",", "|")
    return re.compile(out.replace(r"\-", "-"), re.IGNORECASE)


def _denied(paths: tuple[str, ...], path: str) -> bool:
    """True or False when both readings of `*` agree; anything else fails the test."""
    some, one = (any(_re(g, star).fullmatch(path) for g in wall.deny_globs(paths)) for star in ("[^/]*", "[^/]+"))
    assert some == one, f"{path}: closed or not, depending on how sbx reads *"
    return some


def test_globs_deny_everything_but_the_open_paths_and_what_is_under_them():
    paths = ("/v1/messages", "/api/claude_code/settings", "/api/claude_cli/bootstrap")
    for path in ("/v1/messages", "/V1/Messages", "/v1/messages/count_tokens", "/api/claude_code/settings/x", "/api/claude_cli/bootstrap"):
        assert not _denied(paths, path), path
    for path in ("/", "/v1", "/v", "/v1/m", "/v1/messagesx", "/v1/messagesx/y", "/v1/files", "/api", "/api/claude_code", "/api/claude_c"):
        assert _denied(paths, path), path
    for path in (
        "/api/claude_cli_profile",
        "/api/claude_code/organizations",
        "/apix",
        "/v2/messages",
        "/z/v1/messages",
        "/api/oauth/profile",
    ):
        assert _denied(paths, path), path
    for glob in wall.deny_globs(paths):
        assert "?" not in glob and (glob == "/" or not glob.endswith("/"))


@pytest.mark.parametrize("agent", sorted(wall.OPEN_PATHS))
def test_every_open_path_of_the_tables_stays_open(agent):
    for host, paths in wall.OPEN_PATHS[agent].items():
        for path in paths:
            for open_path in (path, f"{path}/x", f"{path}/x/y"):
                assert not _denied(paths, open_path), f"{host}{open_path}"
            for closed in (f"{path}x", f"{path}x/y", path[:-1], path.rsplit("/", 1)[0] or "/"):
                assert _denied(paths, closed), f"{host}{closed}"
        for path in wall.ACCOUNT_PATHS[host]:
            assert _denied(paths, path), f"{host}{path}"


def test_a_path_under_another_open_path_adds_no_rule_and_a_bad_path_is_refused():
    assert (
        wall.deny_globs(("/v1", "/v1/messages")) == wall.deny_globs(("/v1",)) == ["/", "/{[!v],[!v]*,v,v[!1],v[!1]*,v1[!/],v1[!/]*}{,/**}"]
    )
    for bad in ("v1", "/v1/", "/v1/*", "/a?b"):
        with pytest.raises(ValueError):
            wall.deny_globs((bad,))


def _fake(monkeypatch, *, rules=None, ls_out=None, check=None, fail=""):
    calls: list[list[str]] = []
    rules = [{"name": "kit:s", "decision": "allow", "resource_type": "network", "resources": KIT}] if rules is None else rules

    def run(argv):
        calls.append(argv[1:])
        rc, out = (1 if fail and fail in argv else 0), ""
        if argv[1:3] == ["policy", "ls"]:
            out = json.dumps({"rules": rules}) if ls_out is None else ls_out
        elif argv[1:3] == ["policy", "check"]:
            out = '{"allowed": false}' if check is None else check
        return subprocess.CompletedProcess(argv, rc, out, "")

    monkeypatch.setattr(wall, "_run", run)
    return calls


def test_close_denies_the_undeclared_kit_hosts_then_the_paths_then_checks(monkeypatch, tmp_path):
    calls, state = _fake(monkeypatch), tmp_path / "wall.json"
    wall.close("s", "claude", ["api.anthropic.com:443"], ["deb.debian.org:80", "security.debian.org:80"], state)
    kinds = [c[1] for c in calls]
    assert kinds[:2] == ["ls", "deny"] and set(kinds[2:-3]) == {"deny"} and kinds[-3:] == ["check", "check", "check"]
    assert calls[1] == ["policy", "deny", "network", "--sandbox", "s", "mcp-proxy.anthropic.com:443,*.claude.ai:443"]
    assert all(c[5:7] == ["--method", "ANY"] and c[7] == "--path" for c in calls[2:-3])
    assert wall.read_state(state) == {
        "closed": ["mcp-proxy.anthropic.com:443", "*.claude.ai:443"],
        "kit_open": [],
        "later": ["deb.debian.org:80"],
        "unread": [],
    }
    wall.close_later("s", state)
    assert calls[-1] == ["policy", "deny", "network", "--sandbox", "s", "deb.debian.org:80"]
    assert wall.read_state(state)["closed"][-1] == "deb.debian.org:80" and wall.read_state(state)["later"] == []


def test_a_kit_wildcard_over_a_declared_host_stays_open_and_is_named(monkeypatch, tmp_path):
    _fake(monkeypatch)
    wall.close("s", "claude", ["downloads.claude.ai:443"], [], tmp_path / "w.json")
    assert wall.read_state(tmp_path / "w.json")["kit_open"] == ["*.claude.ai:443"]


@pytest.mark.parametrize(
    "kw",
    [
        {"ls_out": ""},
        {"ls_out": "{}"},
        {"fail": "ls"},
        {"fail": "deny"},
        {"check": '{"allowed": true}'},
        {"check": ""},
        {"check": "{}"},
    ],
)
def test_close_fails_closed(monkeypatch, tmp_path, kw):
    _fake(monkeypatch, **kw)
    with pytest.raises(wall.WallError):
        wall.close("s", "claude", ["api.anthropic.com:443"], [], tmp_path / "w.json")
    assert (tmp_path / "w.json").is_file()


@pytest.mark.parametrize(
    "rules",
    [
        [],
        [{"name": "kits:s", "decision": "allow", "resource_type": "network", "resources": KIT}],
        [{"name": "kit:s", "decision": "allow", "resource_type": "network", "hosts": KIT}],
        [{"name": "kit:s", "decision": "allow", "resource_type": "network", "resources": ["mcp-proxy.anthropic.com:443"]}],
    ],
)
def test_kit_rules_that_do_not_open_the_provider_are_said_and_the_paths_are_still_closed(monkeypatch, tmp_path, rules):
    calls = _fake(monkeypatch, rules=rules)
    wall.close("s", "claude", ["api.anthropic.com:443"], [], tmp_path / "w.json")
    assert [c for c in calls if "--path" in c] and [c[1] for c in calls][-3:] == ["check", "check", "check"]
    assert wall.read_state(tmp_path / "w.json")["unread"] == [wall.no_kit_rule_warning("claude")]


def test_kit_rules_that_open_the_provider_give_no_warning(monkeypatch, tmp_path):
    _fake(monkeypatch)
    wall.close("s", "claude", ["api.anthropic.com:443"], [], tmp_path / "w.json")
    wall.close("s", "cursor", [], [], tmp_path / "c.json")
    assert wall.read_state(tmp_path / "w.json")["unread"] == [] == wall.read_state(tmp_path / "c.json")["unread"]


def test_an_agent_without_a_table_closes_nothing_and_lists_what_its_kit_opens(monkeypatch, tmp_path):
    calls = _fake(monkeypatch)
    wall.close("s", "cursor", ["api2.cursor.sh:443"], [], tmp_path / "w.json")
    assert [c[1] for c in calls] == ["ls"] and wall.read_state(tmp_path / "w.json")["kit_open"] == KIT
    assert "cursor" in wall.no_table_warning("cursor") and not wall.has_table("opencode")


def test_every_provider_host_has_an_account_path_to_check():
    for hosts in wall.OPEN_PATHS.values():
        assert all(wall.ACCOUNT_PATHS.get(host) for host in hosts)
