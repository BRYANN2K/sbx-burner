#!/usr/bin/env bash
# Shared helpers for recipe tool installers (tools/install.sh).
# The runner copies this file next to the recipe's tools as
# .lab/tools/lab-install.sh. Source it; do not execute it.
#
# Rules for installers:
#   - pin every version;
#   - verify downloads against the upstream checksum file;
#   - never pipe a download into a shell;
#   - GPL/AGPL tools are installed here at run time, never vendored.

LAB_BIN_DIR="${LAB_BIN_DIR:-/usr/local/bin}"
LAB_TOOLS_MANIFEST="${LAB_TOOLS_MANIFEST:-${PWD}/.lab/tools-installed.tsv}"

lab_log() { printf '[lab-install] %s\n' "$*" >&2; }

lab_die() {
  lab_log "error: $*"
  exit 1
}

# lab_arch amd64-name arm64-name → prints the name for this machine.
lab_arch() {
  case "$(uname -m)" in
    x86_64 | amd64) printf '%s' "$1" ;;
    aarch64 | arm64) printf '%s' "$2" ;;
    *) lab_die "unsupported architecture: $(uname -m)" ;;
  esac
}

lab_sudo() {
  if [ "$(id -u)" -eq 0 ]; then "$@"; else sudo "$@"; fi
}

lab_download() { # url dest
  curl --fail --silent --show-error --location --retry 3 --output "$2" "$1" \
    || lab_die "download failed: $1 (is the host in the recipe's run.network.install_allow?)"
}

# lab_verify file checksums-file: the checksum file must list the file's
# basename with its SHA-256.
lab_verify() {
  local file="$1" sums="$2" name expected actual
  name="$(basename "$file")"
  expected="$(awk -v n="$name" '{f=$2; sub(/^\*/, "", f); sub(/^.*\//, "", f); if (f == n) {print $1; exit}}' "$sums")"
  [ -n "$expected" ] || lab_die "no checksum for $name in $(basename "$sums")"
  actual="$(sha256sum "$file" | awk '{print $1}')"
  [ "$expected" = "$actual" ] || lab_die "checksum mismatch for $name"
  lab_log "verified $name"
}

lab_record() { # name version licence
  mkdir -p "$(dirname "$LAB_TOOLS_MANIFEST")"
  printf '%s\t%s\t%s\n' "$1" "$2" "${3:-unknown}" >>"$LAB_TOOLS_MANIFEST"
}

# lab_gh_release repo tag asset checksums-asset binary [licence]
# Downloads a GitHub release asset, verifies it, and installs one binary.
# The asset may be a raw binary, a .tar.gz or a .zip.
lab_gh_release() {
  local repo="$1" tag="$2" asset="$3" sums="$4" bin="$5" licence="${6:-unknown}"
  local base="https://github.com/${repo}/releases/download/${tag}" tmp found
  if command -v "$bin" >/dev/null 2>&1 && [ -z "${LAB_FORCE_INSTALL:-}" ]; then
    lab_log "$bin already present, skipping"
    return 0
  fi
  tmp="$(mktemp -d)"
  lab_download "${base}/${asset}" "${tmp}/${asset}"
  lab_download "${base}/${sums}" "${tmp}/${sums}"
  lab_verify "${tmp}/${asset}" "${tmp}/${sums}"
  case "$asset" in
    *.tar.gz | *.tgz) tar -xzf "${tmp}/${asset}" -C "$tmp" ;;
    *.zip) unzip -q -o "${tmp}/${asset}" -d "$tmp" ;;
    *) cp "${tmp}/${asset}" "${tmp}/${bin}" ;;
  esac
  found="$(find "$tmp" -type f -name "$bin" | head -n 1)"
  [ -n "$found" ] || lab_die "binary $bin not found in $asset"
  lab_sudo install -m 0755 "$found" "${LAB_BIN_DIR}/${bin}"
  rm -rf "$tmp"
  lab_record "$bin" "$tag" "$licence"
  lab_log "installed $bin $tag"
}

lab_apt() {
  lab_sudo env DEBIAN_FRONTEND=noninteractive apt-get update -qq
  lab_sudo env DEBIAN_FRONTEND=noninteractive apt-get install -y -qq --no-install-recommends "$@"
  local pkg
  for pkg in "$@"; do lab_record "$pkg" "apt" "distro"; done
}

# lab_pipx package==version binary [licence]: isolated Python tool install.
lab_pipx() {
  local spec="$1" bin="$2" licence="${3:-unknown}"
  if command -v "$bin" >/dev/null 2>&1 && [ -z "${LAB_FORCE_INSTALL:-}" ]; then
    lab_log "$bin already present, skipping"
    return 0
  fi
  case "$spec" in *==*) ;; *) lab_die "pin the version: $spec" ;; esac
  command -v pipx >/dev/null 2>&1 || lab_apt pipx
  PIPX_HOME=/opt/pipx PIPX_BIN_DIR="$LAB_BIN_DIR" lab_sudo env PIPX_HOME=/opt/pipx PIPX_BIN_DIR="$LAB_BIN_DIR" pipx install "$spec"
  lab_record "$bin" "${spec##*==}" "$licence"
}

# lab_playwright_image version [digest] → prints the tag lab-playwright:<version>.
# A browser for the agent: Microsoft's Playwright image carries the browsers
# and Python but not the playwright package, so this builds a derived image
# with the package at the same version, on the sandbox's Docker Engine, and
# checks that Chromium starts in it. The recipe opens, in install_allow,
# mcr.microsoft.com:443 and "*.data.mcr.microsoft.com:443" (the base image)
# and pypi.org:443 and files.pythonhosted.org:443 (the package).
# Only the tag goes to stdout: tag="$(lab_playwright_image 1.49.1)".
# digest, when recorded (sha256:<64 hex>), names the base image by content
# and not by its tag. An existing tag is reused, not built again, unless a
# digest is recorded and the image was not built from it.
lab_playwright_image() {
  local version="${1:-}" digest="${2:-}"
  local repo="mcr.microsoft.com/playwright/python" label="lab.playwright.base" tag base built_from present=""
  [[ "$version" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]] || lab_die "lab_playwright_image: pin the version as X.Y.Z, got '${version}'"
  if [ -n "$digest" ]; then
    [[ "$digest" =~ ^sha256:[0-9a-f]{64}$ ]] || lab_die "lab_playwright_image: the digest must be sha256:<64 hex digits>"
    base="${repo}@${digest}"
  else
    base="${repo}:v${version}-noble"
  fi
  tag="lab-playwright:${version}"
  command -v docker >/dev/null 2>&1 || lab_die "lab_playwright_image needs docker"
  # The build labels the image with its base. With a recorded digest, an
  # existing tag is trusted only when it was built from that same base: an
  # image built from the tag, or from another digest, is built again.
  if built_from="$(docker image inspect --format "{{index .Config.Labels \"${label}\"}}" "$tag" 2>/dev/null)"; then
    present=1
  fi
  if [ -n "$present" ] && { [ -z "$digest" ] || [ "$built_from" = "$base" ]; }; then
    lab_log "${tag} already present, not built again"
  else
    [ -z "$present" ] || lab_log "${tag} was built from ${built_from:-an unrecorded base}, not from the recorded digest: building it again"
    docker pull --quiet "$base" >&2 \
      || lab_die "pull failed: ${base} (are mcr.microsoft.com:443 and *.data.mcr.microsoft.com:443 in the recipe's run.network.install_allow?)"
    # The base image's id and the digest it was pulled by: the value to record.
    docker image inspect --format '{{.Id}} {{join .RepoDigests " "}}' "$base" >&2 || true
    # The Dockerfile comes on stdin: the build has no context.
    docker build --tag "$tag" --label "${label}=${base}" - >&2 <<DOCKERFILE || lab_die "build failed: ${tag} (are pypi.org:443 and files.pythonhosted.org:443 in the recipe's run.network.install_allow?)"
FROM ${base}
RUN pip install --no-cache-dir --break-system-packages playwright==${version}
DOCKERFILE
    lab_log "built ${tag} from ${base}"
  fi
  # The package must be at the pinned version and a browser must start: fail
  # here, not in the middle of the agent's step.
  docker run --rm --ipc=host -e PLAYWRIGHT_VERSION="$version" "$tag" python3 -c '
import os
from importlib.metadata import version
from playwright.sync_api import sync_playwright
with sync_playwright() as p:
    browser = p.chromium.launch()
    print("playwright", version("playwright"), "chromium", browser.version)
    browser.close()
assert version("playwright") == os.environ["PLAYWRIGHT_VERSION"], version("playwright")
' >&2 || lab_die "${tag}: the playwright package is not at ${version} or Chromium does not start"
  lab_record playwright "$version" Apache-2.0
  printf '%s\n' "$tag"
}
