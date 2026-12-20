#!/usr/bin/env bash
# Tools for ux/persona-walkthrough.
# Playwright and its browsers come as one container image, at a fixed
# version, run on the sandbox's private Docker Engine. It is pulled here so
# the agent's step needs no network but the target.
#
# A version is not a content pin. PLAYWRIGHT_DIGEST makes it one and is not
# recorded yet: until it is, the image is trusted by its tag. Each run prints
# the digest it observed; compare it with a second source before recording it.
set -euo pipefail
# shellcheck source-path=SCRIPTDIR
# shellcheck source=../../../../kits/lab-tools/lab-install.sh
source "$(dirname "${BASH_SOURCE[0]}")/lab-install.sh"

PLAYWRIGHT_VERSION=1.49.1
PLAYWRIGHT_REPO="mcr.microsoft.com/playwright/python"
PLAYWRIGHT_TAG="${PLAYWRIGHT_REPO}:v${PLAYWRIGHT_VERSION}-noble"
# TODO(verify): record the image's digest before release, as sha256:<64 hex>.
# Once set, the image is pulled by digest and the tag only names it locally.
PLAYWRIGHT_DIGEST=""

if [ -n "$PLAYWRIGHT_DIGEST" ]; then
  [[ "$PLAYWRIGHT_DIGEST" =~ ^sha256:[0-9a-f]{64}$ ]] || lab_die "PLAYWRIGHT_DIGEST must be sha256:<64 hex digits>"
  PLAYWRIGHT_IMAGE="${PLAYWRIGHT_REPO}@${PLAYWRIGHT_DIGEST}"
else
  PLAYWRIGHT_IMAGE="$PLAYWRIGHT_TAG"
fi

# docker drives the image; python3 runs tools/personas.py (standard library).
missing=()
command -v docker >/dev/null 2>&1 || missing+=(docker.io)
command -v python3 >/dev/null 2>&1 || missing+=(python3)
if [ "${#missing[@]}" -gt 0 ]; then lab_apt "${missing[@]}"; fi
docker version --format 'docker client {{.Client.Version}}, server {{.Server.Version}}'

if [ -z "$PLAYWRIGHT_DIGEST" ]; then
  lab_log "warning: PLAYWRIGHT_DIGEST is not recorded: the image is pinned by tag only; its digest is printed below"
fi
docker pull --quiet "$PLAYWRIGHT_IMAGE"
if [ -n "$PLAYWRIGHT_DIGEST" ]; then
  # The agent runs the image by its tag, without network: name the verified
  # content with it locally, so the tag is never resolved by the registry.
  docker tag "$PLAYWRIGHT_IMAGE" "$PLAYWRIGHT_TAG"
fi
lab_record playwright "$PLAYWRIGHT_VERSION" Apache-2.0

# The image must carry the Playwright package at the expected version and a
# browser that starts: fail here, not in the middle of a walk.
docker run --rm --ipc=host -e PLAYWRIGHT_VERSION="$PLAYWRIGHT_VERSION" "$PLAYWRIGHT_IMAGE" python3 -c '
import os
from importlib.metadata import version
from playwright.sync_api import sync_playwright
with sync_playwright() as p:
    browser = p.chromium.launch()
    print("playwright", version("playwright"), "chromium", browser.version)
    browser.close()
assert version("playwright") == os.environ["PLAYWRIGHT_VERSION"], version("playwright")
'
# The image id and the digest it was pulled by: the value to record above.
docker image inspect --format '{{.Id}} {{join .RepoDigests " "}}' "$PLAYWRIGHT_IMAGE"
python3 --version
