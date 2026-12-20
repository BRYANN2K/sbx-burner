#!/usr/bin/env bash
# Pinned tools for qa/scenarios.
# The browser lives in a container image, lab-playwright:<version>, run on
# the sandbox's private Docker Engine: Microsoft's Playwright image (the
# browsers) plus the playwright package at the same version. It is built
# here so the agent's step needs no network but the target.
set -euo pipefail
# shellcheck source-path=SCRIPTDIR
# shellcheck source=../../../../kits/lab-tools/lab-install.sh
source "$(dirname "${BASH_SOURCE[0]}")/lab-install.sh"

PLAYWRIGHT_VERSION=1.49.1
# TODO(verify): pin the base image by digest before release.

# docker drives the image; python3 runs tools/scenarios.py (standard library).
missing=()
command -v docker >/dev/null 2>&1 || missing+=(docker.io)
command -v python3 >/dev/null 2>&1 || missing+=(python3)
if [ "${#missing[@]}" -gt 0 ]; then lab_apt "${missing[@]}"; fi
docker version --format 'docker client {{.Client.Version}}, server {{.Server.Version}}'

# Builds the image, checks the package's version and that Chromium starts in
# it (fail here, not in the middle of a scenario), and records the tool.
PLAYWRIGHT_IMAGE="$(lab_playwright_image "$PLAYWRIGHT_VERSION")"
docker image inspect --format '{{index .RepoTags 0}} {{.Id}}' "$PLAYWRIGHT_IMAGE"
python3 --version
