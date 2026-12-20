#!/usr/bin/env bash
# Pinned tools for qa/a11y.
# Playwright and its browsers come as one container image, run on the
# sandbox's private Docker Engine. axe-core is one JavaScript file, taken
# from its npm tarball and left next to this script as .lab/tools/axe.min.js.
# Both are fetched here so the agent's step needs no network but the target.
set -euo pipefail
# shellcheck source-path=SCRIPTDIR
# shellcheck source=../../../../kits/lab-tools/lab-install.sh
source "$(dirname "${BASH_SOURCE[0]}")/lab-install.sh"
TOOLS_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

PLAYWRIGHT_VERSION=1.49.1
# TODO(verify): pin the image by digest before release.
PLAYWRIGHT_IMAGE="mcr.microsoft.com/playwright/python:v${PLAYWRIGHT_VERSION}-noble"
AXE_VERSION=4.10.2
AXE_TARBALL="axe-core-${AXE_VERSION}.tgz"
# TODO(verify): record the tarball's sha512 here before release; until then
# it is checked against the integrity the registry publishes for the version.
AXE_SHA512=""

# docker drives the image; python3 runs tools/a11y.py (standard library);
# curl fetches the axe-core tarball.
missing=()
command -v docker >/dev/null 2>&1 || missing+=(docker.io)
command -v python3 >/dev/null 2>&1 || missing+=(python3)
command -v curl >/dev/null 2>&1 || missing+=(curl ca-certificates)
if [ "${#missing[@]}" -gt 0 ]; then lab_apt "${missing[@]}"; fi
docker version --format 'docker client {{.Client.Version}}, server {{.Server.Version}}'

# --- axe-core ---------------------------------------------------------------
tmp="$(mktemp -d)"
lab_download "https://registry.npmjs.org/axe-core/-/${AXE_TARBALL}" "${tmp}/${AXE_TARBALL}"
lab_download "https://registry.npmjs.org/axe-core/${AXE_VERSION}" "${tmp}/meta.json"
AXE_SHA512="$AXE_SHA512" python3 - "${tmp}/${AXE_TARBALL}" "${tmp}/meta.json" <<'PY' || lab_die "axe-core tarball does not match its published sha512"
import base64, hashlib, json, os, sys

tarball, meta = sys.argv[1:3]
with open(tarball, "rb") as handle:
    actual = hashlib.sha512(handle.read()).digest()
pinned = os.environ.get("AXE_SHA512", "")
if pinned:
    expected = bytes.fromhex(pinned)
else:
    with open(meta, encoding="utf-8") as handle:
        integrity = json.load(handle)["dist"]["integrity"]
    algorithm, _, digest = integrity.partition("-")
    if algorithm != "sha512":
        sys.exit(f"unexpected integrity algorithm: {algorithm}")
    expected = base64.b64decode(digest)
sys.exit(0 if actual == expected else 1)
PY
lab_log "verified ${AXE_TARBALL}"
tar -xzf "${tmp}/${AXE_TARBALL}" -C "$tmp" package/axe.min.js package/package.json
python3 - "${tmp}/package/package.json" "$AXE_VERSION" <<'PY' || lab_die "the tarball is not axe-core ${AXE_VERSION}"
import json, sys

with open(sys.argv[1], encoding="utf-8") as handle:
    package = json.load(handle)
sys.exit(0 if (package.get("name"), package.get("version")) == ("axe-core", sys.argv[2]) else 1)
PY
install -m 0644 "${tmp}/package/axe.min.js" "${TOOLS_DIR}/axe.min.js"
rm -rf "$tmp"
lab_record axe-core "$AXE_VERSION" MPL-2.0
lab_log "installed axe-core ${AXE_VERSION} as ${TOOLS_DIR}/axe.min.js"

# --- Playwright ---------------------------------------------------------------
docker pull --quiet "$PLAYWRIGHT_IMAGE"
lab_record playwright "$PLAYWRIGHT_VERSION" Apache-2.0

# The image must carry the Playwright package at the pinned version, a
# browser that starts, and axe-core must load in it at the pinned version:
# fail here, not in the middle of a page.
docker run --rm --ipc=host -e AXE_VERSION="$AXE_VERSION" -v "${TOOLS_DIR}:/lab-tools:ro" "$PLAYWRIGHT_IMAGE" python3 -c '
import os
from importlib.metadata import version
from playwright.sync_api import sync_playwright
with sync_playwright() as p:
    browser = p.chromium.launch()
    page = browser.new_page()
    page.set_content("<!doctype html><html lang=en><title>t</title><main><h1>t</h1></main></html>")
    page.evaluate(open("/lab-tools/axe.min.js", encoding="utf-8").read())
    axe = page.evaluate("axe.version")
    print("playwright", version("playwright"), "chromium", browser.version, "axe-core", axe)
    browser.close()
assert axe == os.environ["AXE_VERSION"], axe
'
docker image inspect --format '{{index .RepoTags 0}} {{.Id}}' "$PLAYWRIGHT_IMAGE"
python3 --version
