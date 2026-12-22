# agent-account-wall: close the user's account to the sandboxed agent

## Why
burner runs an agent without permission prompts, often on code it does not trust, and says that its network is limited to the model's API. On sbx 0.54 with a deny-all policy, that is not what happens. Measured on real sandboxes on 2026-12-21:

- sbx signs every request to the provider with the user's own login. From inside the sandbox, any program reads the user's account: `api.anthropic.com/api/oauth/profile` and `/v1/files` answer 200, and so do `chatgpt.com/backend-api/me`, `/conversations` and `/wham/tasks` with codex.
- Claude Code loads the connectors of the user's claude.ai account (`mcp-proxy.anthropic.com`): on 3 recorded runs out of 3 the agent had tools to read, change and delete the user's documents. No run used them.
- The kit of the built-in agent opens hosts that no recipe asked for: 8 for claude, 12 for codex, GitHub and a package mirror included. `run.policy` in report.json does not show them, and closing an install-only host that the kit also opens leaves it open.

One prompt injection in a target is enough to reach the user's documents and conversations. This spec closes all of it, with rules that were tried on real sandboxes: both agents still work, and every account path answers 403.

## Scope
1. **No connector.** Every sandbox that burner creates (run, exec, preview, probe, approve) gets `--static-mcp none`. Claude Code is started with `--strict-mcp-config`, headless and in its TUI, and every agent process gets `ENABLE_CLAUDEAI_MCP_SERVERS=false`, ACP included.
2. **The kit's hosts.** For claude and codex, after `sbx create` and before anything runs in the sandbox, the runner reads the sandbox's rules (`sbx policy ls <name> --json`, the rules named `kit:<name>`) and denies, for this sandbox, each host that a kit opened and that the run does not declare. Declared means: the agent's API hosts and sign-in host, the recipe's allow and install-only hosts, the scope's targets, the hosts the runner adds. An install-only host that a kit also opens is denied when the install window closes, before the agent starts.
3. **The provider's paths.** For claude and codex, at the same moment, everything on the provider's hosts is denied but the paths below. A path covers itself and what is under it.

   | Host | Paths that stay open |
   |---|---|
   | api.anthropic.com:443 | `/v1/messages`, `/api/claude_code/settings`, `/api/claude_code/policy_limits`, `/api/claude_cli/bootstrap` |
   | platform.claude.com:443 (sign-in renewal) | `/v1/oauth/token` |
   | chatgpt.com:443 | `/backend-api/codex` |
   | api.openai.com:443 | `/v1/responses`, `/v1/chat/completions`, `/v1/models` |
   | auth.openai.com:443 | `/oauth/token` |

4. **Fail closed.** After the rules, and before anything runs in the sandbox, the runner asks `sbx policy check http --sandbox <name> --json <url>` for at least one account path of each of these hosts. If one is allowed, if the rules cannot be read, or if a deny fails, the run stops there, the sandbox is removed, and the status names the step.
5. **Say what is open.** `run.policy` in report.json gains `closed` (the kit's hosts that were denied) and `paths` (host to the paths left open). For an agent without a table here (cursor, opencode, devin) nothing is closed: `run.policy.kit_open` lists the hosts its kit opens beyond the declared ones, and the plan and report.md warn that the account behind this agent is reachable from the sandbox.
6. **Docs.** A new page, docs/security/agent-network.md: what an agent can reach, the table, how it was checked and with which sbx version, and what remains (the model itself on the user's plan; the account's e-mail, which sbx writes in the agent's config file; the agents without a table; a sandbox started by hand from sbxenv.yaml). SECURITY.md and docs/scope-and-safety.md link to it.

### Facts about sbx 0.54 path rules, observed
- A deny wins over the kit's allow, in the same scope too. The rule is `sbx policy deny network --sandbox <name> --method ANY --path <glob> <host>:443`.
- There is no "all but this path" rule, but globs know `[!x]`, `{a,b}`, `*` and `**`. All but one prefix can be written letter by letter: `/{[!v],[!v]*,v,v[!1],v[!1]*,...}{,/**}`. One long rule per host works and takes a quarter of a second; 50 small rules take 12 seconds.
- `*` needs one character at least and stops at `/`. `?` is refused, and so is a path that ends with `/`, except `/` itself.
- A path is compared without its query, in any letter case, after `..`, `//` and `%xx` are resolved.
- A rule is refused when the same scope holds the opposite rule for the same host: remove the runner's own allow of an install-only host before denying it.

## Out of scope
- cursor, opencode and devin: nothing here could be tried with them. They are named in the report and the docs.
- The model's own cost, and what an agent may write in its answers.
- Docker's MCP gateway host: sbx always answers there. With `--static-mcp none` it offers no server.

## Acceptance criteria (EARS)
- AC-1: When burner creates a sandbox, it shall pass `--static-mcp none`; Claude Code shall get `--strict-mcp-config`, and every agent process `ENABLE_CLAUDEAI_MCP_SERVERS=false`.
- AC-2: When a claude or codex run has created its sandbox, the runner shall deny each host that a kit opened and the run does not declare, before the first command runs in the sandbox.
- AC-3: When an install-only host is also opened by a kit, the runner shall deny it after the install window and before the agent starts.
- AC-4: When a claude or codex run has created its sandbox, the runner shall deny, before the first command runs in it, every path of the provider's hosts but those of the table.
- AC-5: If the rules cannot be read, a deny fails or a checked account path is allowed, then the runner shall run nothing in the sandbox, remove it, exit non-zero and name the step in the report's status.
- AC-6: When a run ends, report.json shall have `run.policy.closed` and `run.policy.paths`; for an agent without a table it shall have `run.policy.kit_open`, and report.md shall warn.
- AC-7: When a reader opens docs/security/agent-network.md, they shall find the open paths, the checked sbx version and what remains; SECURITY.md shall link to it.

## How it is tested
A fake sbx logs its calls and gives the rules recorded from real claude and codex sandboxes (`recorded_rules.json`). The tests read the path globs with the matching rules observed above, and hold them against a list of paths that were checked on the real sbx.
- AC-1: the argv of run, exec and preview; the agent's argv and environment.
- AC-2, AC-4: a claude run and a codex run
  → Before the first `sbx exec`: each undeclared kit host is denied, no declared host is denied as a whole, every path of the closed list is matched by a deny, no path of the open list is. No glob holds `?` or ends with `/`.
- AC-3: agent-dev opens deb.debian.org:80 for its tools, and so does the kit
  → It is not denied before the tools; it is denied after `policy rm` and before the agent.
- AC-5: the rules cannot be read; a deny fails; the check says an account path is allowed
  → No `sbx exec` at all, `sbx rm` was called, the exit code is not 0, the status names the step.
- AC-6: the report of a claude run, and of a cursor run.
- AC-7: the docs.

## Builders' latitude
- Decide alone: where the tables live, how the globs are built, how a step that depends on the sandbox's rules is planned and shown by `--dry-run`, the steps' names.
- Park: a path or a host to open that the table does not have; anything that would weaken a rule to make a test pass.

## Risks and rollback
- An agent update may need another path: the run fails at its first request with a 403 that names the path, and the table gets one line. The docs say where.
- Rollback: revert the merge commit. The account is then reachable again.
