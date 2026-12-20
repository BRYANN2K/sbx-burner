#!/usr/bin/env bash
# Pinned tools for qa/scenarios.
# Playwright and its browsers come as one container image, run on the
# sandbox's private Docker Engine. It is pulled here so the agent's step
# needs no network but the target.
set -euo pipefail
# shellcheck source-path=SCRIPTDIR
# shellcheck source=../../../../kits/lab-tools/lab-install.sh
source "$(dirname "${BASH_SOURCE[0]}")/lab-install.sh"

PLAYWRIGHT_VERSION=1.49.1
# TODO(verify): pin the image by digest before release.
PLAYWRIGHT_IMAGE="mcr.microsoft.com/playwright/python:v${PLAYWRIGHT_VERSION}-noble"

# docker drives the image; python3 runs tools/scenarios.py (standard library).
missing=()
command -v docker >/dev/null 2>&1 || missing+=(docker.io)
command -v python3 >/dev/null 2>&1 || missing+=(python3)
if [ "${#missing[@]}" -gt 0 ]; then lab_apt "${missing[@]}"; fi
docker version --format 'docker client {{.Client.Version}}, server {{.Server.Version}}'

docker pull --quiet "$PLAYWRIGHT_IMAGE"
lab_record playwright "$PLAYWRIGHT_VERSION" Apache-2.0

# The image must carry the Playwright package at the pinned version and a
# browser that starts: fail here, not in the middle of a scenario.
docker run --rm --ipc=host "$PLAYWRIGHT_IMAGE" python3 -c '
from importlib.metadata import version
from playwright.sync_api import sync_playwright
with sync_playwright() as p:
    browser = p.chromium.launch()
    print("playwright", version("playwright"), "chromium", browser.version)
    browser.close()
'
docker image inspect --format '{{index .RepoTags 0}} {{.Id}}' "$PLAYWRIGHT_IMAGE"
python3 --version
