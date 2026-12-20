#!/usr/bin/env bash
# Tools for ux/persona-walkthrough.
# The browser lives in a container image, lab-playwright:<version>, run on
# the sandbox's private Docker Engine: Microsoft's Playwright image (the
# browsers) plus the playwright package at the same version. It is built
# here so the agent's step needs no network but the target.
#
# A version is not a content pin. PLAYWRIGHT_DIGEST makes the base image one
# and is not recorded yet: until it is, the base is trusted by its tag. Each
# run prints the digest it observed; compare it with a second source before
# recording it. The package is fixed by its version on PyPI.
set -euo pipefail
# shellcheck source-path=SCRIPTDIR
# shellcheck source=../../../../kits/lab-tools/lab-install.sh
source "$(dirname "${BASH_SOURCE[0]}")/lab-install.sh"

PLAYWRIGHT_VERSION=1.49.1
# TODO(verify): record the base image's digest before release, as
# sha256:<64 hex>. Once set, the image is built from that content and the
# base's tag is not read.
PLAYWRIGHT_DIGEST=""

if [ -n "$PLAYWRIGHT_DIGEST" ]; then
  [[ "$PLAYWRIGHT_DIGEST" =~ ^sha256:[0-9a-f]{64}$ ]] || lab_die "PLAYWRIGHT_DIGEST must be sha256:<64 hex digits>"
fi

# docker drives the image; python3 runs tools/personas.py (standard library).
missing=()
command -v docker >/dev/null 2>&1 || missing+=(docker.io)
command -v python3 >/dev/null 2>&1 || missing+=(python3)
if [ "${#missing[@]}" -gt 0 ]; then lab_apt "${missing[@]}"; fi
docker version --format 'docker client {{.Client.Version}}, server {{.Server.Version}}'

if [ -z "$PLAYWRIGHT_DIGEST" ]; then
  lab_log "warning: PLAYWRIGHT_DIGEST is not recorded: the image is pinned by tag only; the base image's digest is printed below"
fi
# Builds the image, prints the base image's id and digest (the value to
# record above), checks the package's version and that Chromium starts in it
# (fail here, not in the middle of a walk), and records the tool.
PLAYWRIGHT_IMAGE="$(lab_playwright_image "$PLAYWRIGHT_VERSION" "$PLAYWRIGHT_DIGEST")"
docker image inspect --format '{{index .RepoTags 0}} {{.Id}}' "$PLAYWRIGHT_IMAGE"
python3 --version
