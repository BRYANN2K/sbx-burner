#!/usr/bin/env bash
# Tools for dev/agent-dev: git and Python 3, for tools/devpatch.py.
# A slim Debian image has neither: apt adds what is missing, as root and
# through the install_allow hosts of recipe.yaml. An image that already has
# both needs no network here. A failure stops the run before the agent starts.
# The project's own toolchain and dependencies are not installed here: the
# runner's project-install step does it (run.prepare_work in recipe.yaml).
set -euo pipefail
# shellcheck source-path=SCRIPTDIR
# shellcheck source=../../../../kits/lab-tools/lab-install.sh
source "$(dirname "${BASH_SOURCE[0]}")/lab-install.sh"

missing=()
command -v git >/dev/null 2>&1 || missing+=(git)
command -v python3 >/dev/null 2>&1 || missing+=(python3)
if [ "${#missing[@]}" -gt 0 ]; then lab_apt "${missing[@]}"; fi

git --version
python3 --version
# devpatch.py must start on this Python: fail here, not at the end of the task.
python3 "$(dirname "${BASH_SOURCE[0]}")/devpatch.py" --help >/dev/null
lab_log "devpatch.py ready"
