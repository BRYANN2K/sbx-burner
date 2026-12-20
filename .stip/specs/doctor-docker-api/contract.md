# doctor-docker-api: warn when no Docker engine can build the recipe kits

## Why
On 2026-12-20, `burner doctor` showed every line green on a Mac with Apple container running and colima stopped: `ok Host container runtime Apple container`. The first real run of `qa/scenarios` then failed at its create step: sbx builds the recipe's local kit with docker buildx, and buildx needs a Docker engine (`failed to connect to the docker API at unix:///var/run/docker.sock`). `colima start` fixed it. The doctor's promise is that a green list means a run can start, so it must not count Apple container as enough for building kits.

## Scope
- The `runtime` check ("Host container runtime") is OK only when a Docker engine answers (`docker info` succeeds), with the detail `docker <server version>`, as today.
- When no Docker engine answers but Apple container runs, the `runtime` check is a warning, not OK. Its detail says `Apple container is running, but recipe kits are built with docker buildx, which needs a Docker engine (colima or Docker Desktop)`. Its fix hint is `colima start`. Its actions start the Docker engines that are installed (colima, Docker Desktop), or offer to install colima when none is; they never offer `container system start`.
- When nothing runs, the check is unchanged (a warning, with the same actions as today).
- The setup screen and `burner doctor --json` show the new line through the existing check list; no other check changes.
- docs/getting-started.md says that recipe kits need a Docker engine (colima by default, or Docker Desktop), and that Apple container alone does not build them.

## Out of scope
- Building kits without Docker, or through Apple container.
- Starting colima by itself.
- Linux hosts (their path is unchanged).

## Acceptance criteria (EARS)
- AC-1: When `docker info` fails and `container system status` succeeds, `burner doctor --json` shall report the `runtime` check with level `warn` and a detail that names Apple container, docker buildx and a Docker engine.
- AC-2: When `docker info` fails, `container system status` succeeds and colima is installed, the `runtime` check's actions shall include `colima start` and shall not include `container system start`.
- AC-3: When `docker info` succeeds, the `runtime` check shall be `ok` with `docker <version>`, as today.
- AC-4: When a reader opens docs/getting-started.md, it shall say that recipe kits need a Docker engine and that Apple container alone does not build them.

## Builders' latitude
- Decide alone: the Go code, the wording beyond the names AC-1 fixes, Go tests next to the code, golden files that the change updates.
- Park: a change to any other check, to the setup flow, or to an acceptance test.

## Risks and rollback
- A Mac that only uses Apple container now sees a warning: intended, since its kit builds fail.
- Rollback: revert the merge.
