# What the agent can reach

burner runs an agent with every permission, often on code it does not trust. One prompt injection in a target must not be enough to reach your account. This page says what the sandboxed agent can reach, what burner closes, how that was checked, and what remains.

Checked with sbx 0.54.0 on 2026-12-21, with the global policy set to deny-all.

## The problem

Measured on real sandboxes, before the rules below:

- sbx signs every request to the provider with your own login. Any program inside the sandbox could read your account: `api.anthropic.com/api/oauth/profile` and `/v1/files` answered 200, and so did `chatgpt.com/backend-api/me`, `/conversations` and `/wham/tasks` with codex.
- Claude Code loaded the connectors of your claude.ai account through `mcp-proxy.anthropic.com`: the agent had tools to read, change and delete your documents.
- The kit of the built-in agent opened hosts that no recipe asked for: 8 for claude, 12 for codex, GitHub and a package mirror included.

## What burner does

1. **No connector.** Every sandbox burner creates (`run`, `exec`, `preview`, the model probe, `approve`) gets `--static-mcp none`. Claude Code starts with `--strict-mcp-config`, headless and in its TUI. Every agent process gets `ENABLE_CLAUDEAI_MCP_SERVERS=false`, over ACP too.
2. **The kit's hosts.** For claude and codex, right after `sbx create` and before any command runs in the sandbox, the `account-wall` step reads the sandbox's rules (`sbx policy ls <name> --json`, the rules named `kit:<name>`). It denies, for this sandbox, each host a kit opened that the run does not declare. Declared hosts are: the agent's API and sign-in hosts, the recipe's `allow` and `install_allow` hosts, the scope's targets, and the hosts the runner adds. An install-only host that a kit also opens is denied by the `account-wall-install` step, after the install window and before the agent starts.
3. **The provider's paths.** In the same step, everything on the provider's hosts is denied but the paths below. A path covers itself and what is under it.

   | Agent | Host | Paths that stay open |
   |---|---|---|
   | claude | `api.anthropic.com:443` | `/v1/messages`, `/api/claude_code/settings`, `/api/claude_code/policy_limits`, `/api/claude_cli/bootstrap` |
   | claude | `platform.claude.com:443` (sign-in renewal) | `/v1/oauth/token` |
   | codex | `chatgpt.com:443` | `/backend-api/codex` |
   | codex | `api.openai.com:443` | `/v1/responses`, `/v1/chat/completions`, `/v1/models` |
   | codex | `auth.openai.com:443` | `/oauth/token` |

4. **Fail closed.** After the rules, the step asks `sbx policy check http --sandbox <name> --json <url>` for account paths of each of these hosts. If one is allowed, if the rules cannot be read, or if sbx refuses a deny, the run stops: nothing runs in the sandbox, the sandbox is removed, the exit code is not 0 and the report's status is `failed at step account-wall`. `--keep` does not keep a sandbox whose wall is not up: when the run stops before `account-wall` (or `account-wall-install`) succeeded, the sandbox is removed all the same.
5. **The report says what is open.** In `report.json`, `run.policy.closed` lists the kit's hosts that were denied and `run.policy.paths` maps each provider host to its open paths. `--dry-run` shows the two steps and the open paths. When the run stopped before the `account-wall` step succeeded, the report claims no wall: `run.policy.paths` is empty, `run.policy.wall` is `not applied` and `report.md` says so. `run.policy.closed` always lists only the hosts that were really denied. When no `kit:` rule of the sandbox opens the agent's provider, burner could not tell what the kit opened: the paths are closed and checked all the same, and `run.policy.unread` and `report.md` carry a warning.

## How the rules are written

sbx 0.54 has no "all but this path" rule. Its path globs know `[!x]`, `{a,b}`, `*` (any characters of one segment, or none) and `**`. A `?` is refused, and so is a path that ends with `/`, except `/` itself. So burner spells "every name but this one" letter by letter, a few rules per host:

```sh
sbx policy deny network --sandbox <name> --method ANY --path '/{,backend-api}' chatgpt.com:443
sbx policy deny network --sandbox <name> --method ANY --path '/{[!b],[!b]*,b,b[!a],b[!a]*,...,backend-api[!/],backend-api[!/]*}{,/**}' chatgpt.com:443
sbx policy deny network --sandbox <name> --method ANY --path '/backend-api/{[!c],[!c]*,c,c[!o],c[!o]*,...,codex[!/],codex[!/]*}{,/**}' chatgpt.com:443
```

A name that stays open is never written `codex*`: followed by `{,/**}`, it would also close `/backend-api/codex/responses`. A deny wins over the kit's allow. sbx compares a path without its query, in any letter case, after `..`, `//` and `%xx` are resolved. sbx refuses a rule when the same scope holds the opposite rule for the same host, so the runner removes its own allow of an install-only host before it denies that host.

The tables and the globs live in `lab/wall.py`.

## How it was checked

- On real claude and codex sandboxes (sbx 0.54.0, 2026-12-22): a whole `dev/agent-dev` run with each agent gave its patch, and every account path answered 403 from inside. 57 paths, open and closed, were asked to `sbx policy check http`: all as in the table.
- In the tests (`tests/acceptance/agent-account-wall/`): a fake sbx gives the rules recorded from those sandboxes. The tests read burner's globs with the matching rules above and hold them against the paths that were checked on the real sbx, open and closed. `tests/test_wall.py` reads `*` both ways, as some characters and as none, because a fake that got this wrong once hid a rule that closed `/v1/messages`.

## When an agent needs another path

An agent update may call a path that the table does not have. The run then fails at the agent's first request, with a 403 that names the path. Opening a path is a security decision: check what the path gives access to, then add one line to `OPEN_PATHS` in `lab/wall.py`, to the table above and to the tests.

## What remains

- **The model itself.** The agent, and anything it runs, can call the model on your plan. That costs usage. The report shows the cost the agent declared.
- **What the open paths themselves give.** A path covers what is under it, and the rules close no method. So the open paths still reach what the provider stores behind them, when your login is allowed to read it: `/v1/messages` covers `/v1/messages/batches` (the message batches of the account and their results), and a `GET` on `/v1/responses/{id}` or on `/v1/chat/completions` reads stored responses and stored completions. This follows from the table and was not tried on a real sandbox. Closing it means a narrower table or rules by method: a security decision, like opening a path.
- **Your account's e-mail.** sbx writes it in the agent's config file inside the sandbox. The agent can read it.
- **cursor, opencode and devin.** burner has no table for them: nothing above could be tried with them. Nothing is closed, and the account behind the agent is reachable from the sandbox. `--dry-run` and `report.md` warn about it, and `run.policy.kit_open` in `report.json` lists the hosts the kit opens beyond the declared ones. Use claude or codex on a target you do not trust.
- **A sandbox started by hand.** `sbx` commands run from a recipe's `sbxenv.yaml`, without burner, get none of these rules.
- **The model probe** (`burner models --refresh`) gets no connector, but not the host and path rules. It runs no target and no task.
- **Kit rules burner cannot read.** The kit's hosts are found by the name (`kit:<name>`) and the shape of the rules of sbx 0.54. If another sbx names them otherwise, or lists none, the provider's paths are still closed and checked, but hosts that only the kit opened stay open. The run goes on; `report.md` warns and `run.policy.unread` says it.
- **A kit wildcard that covers a declared host** cannot be denied without closing that host. It stays open and is listed in `run.policy.kit_open`. The built-in claude and codex kits have none.
- **Docker's MCP gateway host.** sbx always answers there. With `--static-mcp none` it offers no server.

See also [Scope and safety](../scope-and-safety.md) and the [ACP security model](acp.md).
