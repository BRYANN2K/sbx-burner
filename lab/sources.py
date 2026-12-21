"""Target sources: repo, app and image resolution.

Everything in this module runs on the HOST, before the sandbox exists, and
uses only the user's own credentials (git, gh, docker): the sandbox receives
a cloned tree or a saved image tarball, never a credential. The runner calls
the pure helpers at plan time and the ``python3 -m lab.sources <action>``
entry points from host steps.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import shutil
import stat
import subprocess
import sys
from pathlib import Path

GIT_SAFE_OPTS = (
    "-c",
    "protocol.allow=never",
    "-c",
    "protocol.https.allow=always",
    "-c",
    "protocol.ssh.allow=always",
    "-c",
    "protocol.git.allow=always",
    # Every host git call on a clone: no hooks, no fsmonitor command.
    "-c",
    "core.hooksPath=/dev/null",
    "-c",
    "core.fsmonitor=false",
)
# Never let git ask for a credential: a missing login fails fast and loud.
GIT_QUIET_ENV = {"GIT_TERMINAL_PROMPT": "0", "GIT_PROTOCOL_FROM_USER": "0"}

ECOSYSTEM_HOSTS: dict[str, list[str]] = {
    # nodejs.org: Node.js itself, downloaded by .lab/node-toolchain.sh when the sandbox has none.
    "npm": ["registry.npmjs.org:443", "nodejs.org:443"],
    "pypi": ["pypi.org:443", "files.pythonhosted.org:443"],
    "go": ["proxy.golang.org:443", "sum.golang.org:443"],
    "rubygems": ["rubygems.org:443", "index.rubygems.org:443"],
    "composer": ["repo.packagist.org:443"],
    "crates": ["index.crates.io:443", "static.crates.io:443"],
}

APP_COPY_MAX_FILES = 20000
APP_COPY_MAX_BYTES = 2 << 30  # 2 GiB, skipped folders excluded
# Caches and VCS data are not worth copying into the workspace.
APP_COPY_SKIP_DIRS = {".git", "node_modules", ".venv", "venv", "vendor", "target", "dist", "__pycache__"}


class SourceError(Exception):
    """A source could not be resolved; the message is shown to the user."""


# --- repo sources -----------------------------------------------------------

_GH_SHORTHAND = re.compile(r"^[A-Za-z0-9-]+/[A-Za-z0-9_.-]+$")
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")
_BRANCH = re.compile(r"^[A-Za-z0-9._/-]{1,200}$")
_SCP_FORM = re.compile(r"^(?P<user>[A-Za-z0-9_.-]+)@(?P<host>[A-Za-z0-9_.:-]+):(?P<path>\S+)$")


def scrub_url(url: str) -> str:
    """Remove any userinfo from a URL (``https://u:tok@h/p`` -> ``https://h/p``)."""
    match = re.match(r"^(?P<scheme>[a-z][a-z0-9+.-]*://)(?P<auth>[^/@]+)@(?P<rest>\S+)$", url, re.I)
    if match:
        return f"{match.group('scheme')}{match.group('rest')}"
    return url


def parse_repo(src: str) -> tuple[str, str | None]:
    """Split ``SRC[@REF]`` into a clone URL and an optional ref.

    ``owner/repo`` expands to GitHub https. Credentials are refused: a
    ``user:token@`` userinfo always is, and any userinfo is on a http(s) URL.
    A bare ssh user (``git@host:path`` or ``ssh://git@host/path``) is fine —
    ssh users carry no password.
    """
    if not src or src.startswith("-"):
        raise SourceError(f"--target-repo {src!r}: must not start with '-'")
    if _CONTROL.search(src):
        raise SourceError("--target-repo: control characters are refused")
    if src.startswith(("ext::", "fd::", "file://")):
        raise SourceError(f"--target-repo {src!r}: forbidden transport (a local path goes through --target)")

    if "://" in src:
        scheme, rest = src.split("://", 1)
        if scheme == "http":
            raise SourceError(f"--target-repo {src!r}: plain http is refused; use https or ssh")
        if scheme not in ("https", "ssh", "git"):
            raise SourceError(f"--target-repo {src!r}: scheme {scheme!r} is not cloneable here")
        authority, _, path = rest.partition("/")
        ref = None
        if "@" in path:
            path, _, ref = path.rpartition("@")
            if not ref:
                raise SourceError(f"--target-repo {src!r}: empty ref after '@'")
        if authority.startswith("-") or authority.split("@")[-1].startswith("-"):
            raise SourceError(f"--target-repo {src!r}: a host must not start with '-'")
        if ref is not None and ref.startswith("-"):
            raise SourceError(f"--target-repo {src!r}: a ref must not start with '-'")
        if "@" in authority:
            userinfo, _, hostport = authority.rpartition("@")
            if ":" in userinfo:
                raise SourceError(f"--target-repo {src!r}: URLs must not carry credentials; clone uses your own host git login")
            if scheme != "ssh":
                raise SourceError(f"--target-repo {src!r}: userinfo is only accepted on ssh URLs")
            authority = f"{userinfo}@{hostport}"
        return f"{scheme}://{authority}/{path}", ref

    match = _SCP_FORM.match(src)
    if match:
        if match.group("host").startswith("-"):
            raise SourceError(f"--target-repo {src!r}: a host must not start with '-'")
        path = match.group("path")
        ref = None
        if "@" in path:
            path, _, ref = path.rpartition("@")
            if not ref:
                raise SourceError(f"--target-repo {src!r}: empty ref after '@'")
            if ref.startswith("-"):
                raise SourceError(f"--target-repo {src!r}: a ref must not start with '-'")
        return f"{match.group('user')}@{match.group('host')}:{path}", ref

    base, at, tail = src.rpartition("@")
    ref = tail if at and tail else None
    candidate = base if ref else src
    if at and not tail:
        raise SourceError(f"--target-repo {src!r}: empty ref after '@'")
    if ref is not None and ref.startswith("-"):
        raise SourceError(f"--target-repo {src!r}: a ref must not start with '-'")
    if _GH_SHORTHAND.match(candidate):
        return f"https://github.com/{candidate}.git", ref
    raise SourceError(f"--target-repo {src!r}: use owner/repo, a https:// or ssh URL, or a path via --target")


def _git(argv: list[str], **kw) -> subprocess.CompletedProcess[str]:
    env = {**os.environ, **GIT_QUIET_ENV}
    return subprocess.run(["git", *GIT_SAFE_OPTS, *argv], capture_output=True, text=True, env=env, check=False, **kw)


def scrub_git_config(repo_dir: Path) -> None:
    """Replace ``.git/config`` with a fresh minimal one and drop hooks.

    Filtering lines is not enough: a template or include can carry
    ``core.fsmonitor`` (a command run on the next git op), ``core.hooksPath``,
    ``core.sshCommand``, ``include``/``includeIf`` or a tokenised
    ``[url "https://x:TOKEN@…"]`` section header. Later git ops on the clone
    run on the host, and the tree is mounted into the sandbox, so nothing
    from the original config survives: only the remote (credential-free)
    and the checked-out branch are written back.
    """
    hooks = repo_dir / ".git" / "hooks"
    if hooks.is_dir():
        for hook in hooks.iterdir():
            if hook.is_file() and not hook.name.endswith(".sample"):
                hook.unlink()
    git_dir = repo_dir / ".git"
    if not git_dir.is_dir():
        return
    origin = _git(["-C", str(repo_dir), "config", "--file", str(git_dir / "config"), "--get", "remote.origin.url"])
    remote = scrub_url(origin.stdout.strip()) if origin.returncode == 0 else ""
    branch = _git(["-C", str(repo_dir), "symbolic-ref", "--short", "-q", "HEAD"]).stdout.strip()
    lines = [
        "[core]",
        "\trepositoryformatversion = 0",
        "\tfilemode = true",
        "\tbare = false",
        "\tlogallrefupdates = true",
    ]
    if remote and not _CONTROL.search(remote) and '"' not in remote:
        lines += ['[remote "origin"]', f"\turl = {remote}", "\tfetch = +refs/heads/*:refs/remotes/origin/*"]
        if branch and _BRANCH.match(branch):
            lines += [f'[branch "{branch}"]', "\tremote = origin", f"\tmerge = refs/heads/{branch}"]
    (git_dir / "config").write_text("\n".join(lines) + "\n", encoding="utf-8")


def clone_repo(src: str, dest: Path, *, ref: str | None = None, pr: int | None = None, submodules: bool = False) -> dict:
    """Clone on the host with the user's own credentials, then scrub them."""
    url, parsed_ref = parse_repo(src)
    ref = ref if ref is not None else parsed_ref
    if ref and ref.startswith("-"):
        raise SourceError(f"--target-repo ref {ref!r}: must not start with '-'")
    if dest.exists():
        raise SourceError(f"clone destination already exists: {dest}")
    dest.parent.mkdir(parents=True, exist_ok=True)
    argv = ["clone", "--quiet"]
    if submodules:
        argv.append("--recurse-submodules")
    proc = _git([*argv, "--", url, str(dest)])
    if proc.returncode != 0:
        raise SourceError(
            f"git clone {url} failed ({proc.stderr.strip().splitlines()[-1] if proc.stderr.strip() else 'exit ' + str(proc.returncode)}); "
            "the repo needs credentials on the host (gh auth, ssh-agent or a credential helper)"
        )
    base = None
    if pr is not None:
        proc = _git(["-C", str(dest), "fetch", "--quiet", "origin", f"+pull/{pr}/head:pr-{pr}"])
        if proc.returncode != 0:
            raise SourceError(f"fetching pull/{pr}/head failed: {proc.stderr.strip()}")
        base = "origin/HEAD"
        ref = f"pr-{pr}"
    if ref:
        proc = _git(["-C", str(dest), "checkout", "--quiet", ref])
        if proc.returncode != 0:
            raise SourceError(f"checkout {ref!r} failed: {proc.stderr.strip()}")
    scrub_git_config(dest)
    return repo_identity(dest, url=url, ref=ref, pr=pr, base=base)


def repo_identity(
    repo_dir: Path, *, url: str | None = None, ref: str | None = None, pr: int | None = None, base: str | None = None
) -> dict:
    """Commit SHA and the credential-free URL for ``run.target``."""
    head = _git(["-C", str(repo_dir), "rev-parse", "HEAD"])
    if head.returncode != 0:
        raise SourceError(f"cannot resolve HEAD in {repo_dir}: {head.stderr.strip()}")
    origin = _git(["-C", str(repo_dir), "config", "--get", "remote.origin.url"])
    remote = scrub_url(origin.stdout.strip()) if origin.returncode == 0 else None
    identity: dict = {"repo": scrub_url(url or remote or ""), "commit": head.stdout.strip()}
    if ref:
        identity["ref"] = ref
    if pr is not None:
        identity["pr"] = pr
    if base:
        identity["base"] = base
    return identity


# --- app sources ------------------------------------------------------------


def parse_env_file(path: Path) -> dict[str, str]:
    """``KEY=value`` lines from a dotenv file; comments and blanks skipped."""
    values: dict[str, str] = {}
    for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip().removeprefix("export").strip()
        values[key] = value.strip().strip("'\"")
    return values


def _node_stack(app_dir: Path, env: dict[str, str]) -> dict | None:
    pkg = app_dir / "package.json"
    if not pkg.is_file():
        return None
    try:
        data = json.loads(pkg.read_text(encoding="utf-8", errors="replace"))
    except json.JSONDecodeError:
        data = {}
    scripts = data.get("scripts") or {}
    if (app_dir / "pnpm-lock.yaml").is_file():
        manager, install = "pnpm", "pnpm install"
    elif (app_dir / "yarn.lock").is_file():
        manager, install = "yarn", "yarn install"
    else:
        manager = "npm"
        install = "npm ci" if (app_dir / "package-lock.json").is_file() else "npm install"
    script = "dev" if "dev" in scripts else "start" if "start" in scripts else None
    cmd = f"{manager} run {script}" if script == "dev" else (f"{manager} start" if script else None)
    port = None
    if script and scripts.get(script):
        flag = re.search(r"(?:--port[=\s]|-p\s?)(\d+)", str(scripts[script]))
        if flag:
            port = int(flag.group(1))
    if port is None and env.get("PORT", "").isdigit():
        port = int(env["PORT"])
    if port is None:
        deps = {**data.get("dependencies", {}), **data.get("devDependencies", {})}
        port = 5173 if "vite" in deps else 4200 if "@angular/core" in deps else 3000
    return {"ecosystem": "npm", "manager": manager, "install": install, "cmd": cmd, "port": port, "health": "/"}


def _python_stack(app_dir: Path, env: dict[str, str]) -> dict | None:
    pyproject = app_dir / "pyproject.toml"
    requirements = app_dir / "requirements.txt"
    if not pyproject.is_file() and not requirements.is_file():
        return None
    text = ""
    for f in (requirements, pyproject):
        if f.is_file():
            text += f.read_text(encoding="utf-8", errors="replace").lower()
    install = "pip install -r requirements.txt" if requirements.is_file() else "pip install ."
    cmd = None
    if (app_dir / "manage.py").is_file() or "django" in text:
        cmd, port = "python manage.py runserver 0.0.0.0:8000", 8000
    elif "fastapi" in text or "uvicorn" in text:
        module = "main" if (app_dir / "main.py").is_file() else "app" if (app_dir / "app.py").is_file() else "main"
        cmd, port = f"uvicorn {module}:app --host 0.0.0.0 --port 8000", 8000
    elif "flask" in text:
        cmd, port = "flask --app app run --host 0.0.0.0 --port 5000", 5000
    elif "gunicorn" in text:
        cmd, port = "gunicorn app:app --bind 0.0.0.0:8000", 8000
    if cmd is None:
        cmd, port = "python -m http.server 8000 --bind 0.0.0.0", 8000
    if env.get("PORT", "").isdigit():
        port = int(env["PORT"])
    return {"ecosystem": "pypi", "manager": "pip", "install": install, "cmd": cmd, "port": port, "health": "/"}


def _outside_link(app_dir: Path, name: str) -> bool:
    """True when ``name`` is a symlink resolving outside ``app_dir``."""
    path = app_dir / name
    if not path.is_symlink():
        return False
    try:
        path.resolve().relative_to(app_dir.resolve())
        return False
    except (ValueError, OSError):
        return True


MANIFESTS = ("package.json", "requirements.txt", "pyproject.toml", "go.mod", "Gemfile", "composer.json", "Cargo.toml", ".env")


def detect_stack(app_dir: Path, env: dict[str, str] | None = None) -> dict | None:
    """Detect the app stack from files only; never executes project code.

    Manifests that are symlinks pointing outside the project are refused:
    the host must not read files the project does not contain.
    """
    env = env or {}
    for name in MANIFESTS:
        if _outside_link(app_dir, name):
            raise SourceError(f"{name} in the app folder links outside it; refused")
    for probe in (_node_stack, _python_stack):
        found = probe(app_dir, env)
        if found:
            break
    if not found:
        if (app_dir / "go.mod").is_file():
            found = {"ecosystem": "go", "manager": "go", "install": "go mod download", "cmd": "go run .", "port": 8080, "health": "/"}
        elif (app_dir / "Gemfile").is_file():
            cmd = None
            gemfile = (app_dir / "Gemfile").read_text(encoding="utf-8", errors="replace").lower()
            if (app_dir / "bin" / "rails").is_file() or "rails" in gemfile:
                cmd = "bin/rails server -b 0.0.0.0 -p 3000"
            found = {"ecosystem": "rubygems", "manager": "bundle", "install": "bundle install", "cmd": cmd, "port": 3000, "health": "/"}
        elif (app_dir / "composer.json").is_file():
            cmd = "php artisan serve --host 0.0.0.0 --port 8000" if (app_dir / "artisan").is_file() else None
            found = {"ecosystem": "composer", "manager": "composer", "install": "composer install", "cmd": cmd, "port": 8000, "health": "/"}
        elif (app_dir / "Cargo.toml").is_file():
            found = {"ecosystem": "crates", "manager": "cargo", "install": "cargo fetch", "cmd": "cargo run", "port": 8080, "health": "/"}
    if found and env.get("PORT", "").isdigit():
        found["port"] = int(env["PORT"])
    return found


def ecosystem_hosts(ecosystem: str | None) -> list[str]:
    return list(ECOSYSTEM_HOSTS.get(ecosystem or "", []))


def all_ecosystem_hosts() -> list[str]:
    return [host for hosts in ECOSYSTEM_HOSTS.values() for host in hosts]


def _check_no_outside_link(app_dir: Path) -> None:
    for p in app_dir.rglob("*"):
        if p.is_symlink():
            target = p.resolve()
            try:
                target.relative_to(app_dir.resolve())
            except ValueError:
                raise SourceError(f"symlink {p.relative_to(app_dir)} points outside the source tree ({target}); refusing to copy") from None


RUNS_INSIDE_APP = "the app folder contains burner's runs folder; pick the project folder"


def _contains(outer: Path, inner: Path) -> bool:
    try:
        inner.resolve().relative_to(outer.resolve())
        return True
    except ValueError:
        return False


def copy_app(src: Path, dst: Path) -> int:
    """Copy the app without following symlinks; never touches ``src``.

    Refuses a source that contains the destination (the runs folder), skips
    sockets, FIFOs and devices, and caps the file count and total size.
    """
    if dst.exists():
        raise SourceError(f"app destination already exists: {dst}")
    if _contains(src, dst):
        raise SourceError(f"{src}: {RUNS_INSIDE_APP}")
    _check_no_outside_link(src)
    count, size = 0, 0
    for root, dirs, files in os.walk(src):
        dirs[:] = [d for d in dirs if d not in APP_COPY_SKIP_DIRS or (Path(root) / d).is_symlink()]
        for name in files:
            try:
                st = os.lstat(Path(root) / name)
            except OSError:
                continue
            if stat.S_ISREG(st.st_mode):
                count += 1
                size += st.st_size
        if count > APP_COPY_MAX_FILES:
            raise SourceError(f"{src}: more than {APP_COPY_MAX_FILES} files; pick the project folder or pass a smaller one")
        if size > APP_COPY_MAX_BYTES:
            raise SourceError(f"{src}: more than {APP_COPY_MAX_BYTES >> 20} MiB to copy; pick the project folder")

    def ignore(directory: str, names: list[str]) -> set[str]:
        skipped = set()
        for name in names:
            p = Path(directory) / name
            try:
                st = os.lstat(p)
            except OSError:
                skipped.add(name)
                continue
            if stat.S_ISDIR(st.st_mode) and name in APP_COPY_SKIP_DIRS:
                skipped.add(name)
            elif not (stat.S_ISDIR(st.st_mode) or stat.S_ISREG(st.st_mode) or stat.S_ISLNK(st.st_mode)):
                skipped.add(name)  # sockets, FIFOs, devices
        return skipped

    shutil.copytree(src, dst, symlinks=True, ignore=ignore)
    return count


DEFAULT_NODE_MAJOR = 22
# Where the sandbox keeps a toolchain it had to download, relative to the workspace.
TOOLCHAIN_DIR = ".lab/toolchain"
TOOLCHAIN_BIN = TOOLCHAIN_DIR + "/bin"

# Needs bash, coreutils (sha256sum), curl and tar; runs from the workspace root.
NODE_TOOLCHAIN_SH = r"""#!/usr/bin/env bash
# Rendered by the runner: makes sure Node.js __MAJOR__ or newer is there.
# When node is missing or older, the latest __MAJOR__.x release is downloaded
# from nodejs.org, checked against SHASUMS256.txt and unpacked into .lab/toolchain/.
set -euo pipefail
major=__MAJOR__
toolchain="$PWD/.lab/toolchain"
PATH="$toolchain/bin:$PATH"

have=""
if command -v node >/dev/null 2>&1; then
  have="$(node --version 2>/dev/null | sed -e 's/^v//' -e 's/\..*$//' || true)"
fi
# A missing node, or a version that cannot be read, is never recent enough.
case "$have" in
  *[!0-9]*) have="" ;;
esac
if [ -n "$have" ] && [ "$have" -ge "$major" ]; then
  echo "node $(node --version) is there: nothing to download"
  exit 0
fi

case "$(uname -m)" in
  x86_64 | amd64) arch=x64 ;;
  aarch64 | arm64) arch=arm64 ;;
  *)
    echo "node download failed: no Node.js build for the CPU $(uname -m)" >&2
    exit 1
    ;;
esac

base="https://nodejs.org/dist/latest-v__MAJOR__.x"
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT

fetch() {
  curl -fsSL --retry 2 -o "$tmp/$1" "$base/$1" || {
    echo "node download failed: $base/$1" >&2
    exit 1
  }
}

fetch SHASUMS256.txt
line="$(grep -E "^[0-9a-f]{64}  node-v[0-9.]+-linux-${arch}\.tar\.gz\$" "$tmp/SHASUMS256.txt" | head -n 1 || true)"
if [ -z "$line" ]; then
  echo "node download failed: no linux-${arch} tarball in $base/SHASUMS256.txt" >&2
  exit 1
fi
want="${line%% *}"
tarball="${line##* }"
fetch "$tarball"
got="$(sha256sum "$tmp/$tarball" | cut -d ' ' -f 1)"
if [ "$got" != "$want" ]; then
  echo "node checksum mismatch: $tarball has $got, SHASUMS256.txt says $want" >&2
  exit 1
fi

rm -rf "$toolchain"
mkdir -p "$toolchain"
tar -xzf "$tmp/$tarball" -C "$toolchain" --strip-components=1
if [ ! -x "$toolchain/bin/node" ]; then
  echo "node download failed: $tarball holds no bin/node" >&2
  exit 1
fi
echo "node ${tarball%-linux-*} installed in .lab/toolchain"
"""

# pnpm is not shipped with Node.js: corepack provides it. Node.js ships corepack
# up to 24; from 25 on it does not, so npm installs it from the registry first.
PNPM_SH = """if ! command -v pnpm >/dev/null 2>&1; then
  export COREPACK_ENABLE_DOWNLOAD_PROMPT=0
  mkdir -p "$PWD/.lab/toolchain/bin"
  if ! command -v corepack >/dev/null 2>&1; then
    npm install --global --prefix "$PWD/.lab/toolchain" --no-audit --no-fund corepack
  fi
  corepack enable --install-directory "$PWD/.lab/toolchain/bin" pnpm
fi
"""


def node_major(app_dir: Path) -> int:
    """The Node.js major the app asks for: the first number in ``engines.node``, 22 without it.

    A range that starts at 0 (``>=0.10``) also gives 22: nodejs.org has no
    ``latest-v0.x``, and any current Node.js meets such a range.
    """
    try:
        data = json.loads((app_dir / "package.json").read_text(encoding="utf-8", errors="replace"))
    except (OSError, json.JSONDecodeError):
        return DEFAULT_NODE_MAJOR
    engines = data.get("engines") if isinstance(data, dict) else None
    wanted = engines.get("node") if isinstance(engines, dict) else None
    found = re.search(r"\d+", wanted) if isinstance(wanted, str) else None
    return (int(found.group()) if found else 0) or DEFAULT_NODE_MAJOR


def write_app_scripts(work_dir: Path, stack: dict) -> None:
    """Render ``.lab/app-install.sh`` and ``.lab/app-start.sh`` for the sandbox.

    An npm stack also gets ``.lab/node-toolchain.sh``, which the install runs first.
    """
    lab = work_dir / ".lab"
    lab.mkdir(exist_ok=True)
    install = stack.get("install") or "true"
    head = "#!/usr/bin/env bash\n# Rendered by the runner from the detected stack.\nset -euo pipefail\n"
    toolchain = ""
    if stack.get("ecosystem") == "npm":
        (lab / "node-toolchain.sh").write_text(NODE_TOOLCHAIN_SH.replace("__MAJOR__", str(node_major(work_dir / "app"))), encoding="utf-8")
        # The workspace root is the working directory of both scripts.
        toolchain = f'export PATH="$PWD/{TOOLCHAIN_BIN}:$PATH"\n'
    (lab / "app-install.sh").write_text(
        head
        + ("bash .lab/node-toolchain.sh\n" + toolchain if toolchain else "")
        + (PNPM_SH if toolchain and stack.get("manager") == "pnpm" else "")
        + "cd app\n"
        + install
        + "\n",
        encoding="utf-8",
    )
    cmd = stack["cmd"]
    (lab / "app-start.sh").write_text(
        head
        + toolchain
        + "cd app\n"
        + "if [ -f .env ]; then set -a; . ./.env; set +a; fi\n"
        + f"mkdir -p ../.lab\nnohup bash -c {shlex.quote(cmd)} > ../.lab/app.log 2>&1 & echo $! > ../.lab/app.pid\n"
        + 'echo "app started: pid $(cat ../.lab/app.pid), log .lab/app.log"\n',
        encoding="utf-8",
    )


# --- a prepared copy of the target (run.prepare_work) ------------------------

# Where the target is mounted in the sandbox (runner.TARGET_MOUNT).
WORK_TARGET_MOUNT = "/home/agent/target"

# Needs bash, git and cp; npm only for a package.json with dependencies. Runs
# from the workspace root, in the sandbox, and reads the target in LAB_TARGET_PATH.
PROJECT_PREPARE_SH = r"""#!/usr/bin/env bash
# Rendered by the runner (run.prepare_work): makes work/ a clean git checkout
# of the target as given, with its npm dependencies installed.
# Runs from the workspace root; the target's folder is in LAB_TARGET_PATH.
set -euo pipefail
target="${LAB_TARGET_PATH:?LAB_TARGET_PATH is not set: the folder of the target}"
work="$PWD/work"
artifacts="$PWD/evidence/artifacts"
# Files the target's repository tracks although its .gitignore names them
# (NUL-separated, listed on the host): a new checkout must hold them too.
force_add="$PWD/.lab/__FORCE_ADD__"
say() { echo "project-prepare: $*"; }
die() {
  echo "project-prepare: $*" >&2
  exit 1
}
# The copy's own identity and no hook of the target: only the baseline commit uses it.
wgit() {
  git -C "$work" -c user.name=agent-dev -c user.email=agent-dev@example.invalid \
    -c commit.gpgsign=false -c core.hooksPath=/dev/null -c core.fsmonitor=false "$@"
}

[ -d "$target" ] || die "$target is not a folder"
[ ! -e "$work" ] || die "work/ is already there"
mkdir -p "$work" "$artifacts"
cp -a "$target"/. "$work"/

# 1. A usable checkout: work/ is the top of its own repository. A .git file
# (a worktree, a submodule) is never one: its folder, when it is there, belongs
# to the target's repository, and a commit from work/ would write into it.
usable=""
if [ -d "$work/.git" ]; then
  top="$(wgit rev-parse --show-toplevel 2>/dev/null || true)"
  if [ -n "$top" ] && [ "$(cd "$top" && pwd -P)" = "$(cd "$work" && pwd -P)" ]; then usable=1; fi
fi
if [ -z "$usable" ]; then
  # No .git, or a worktree's .git file.
  rm -rf "$work/.git"
  wgit init -q
  say "the target is not a usable git checkout: work/ gets a new one"
fi

# 2. HEAD is the target as given. node_modules is excluded first: one copied
# from the host and not ignored by the target would be committed as if vendored.
if [ -f "$work/package.json" ]; then
  mkdir -p "$work/.git/info"
  echo "/node_modules/" >>"$work/.git/info/exclude"
fi
status="$(wgit status --porcelain)"
if ! wgit rev-parse --verify -q HEAD >/dev/null || [ -n "$status" ]; then
  if [ -n "$usable" ]; then
    printf '%s\n' "$status" >"$artifacts/status-before.txt"
    say "the target has uncommitted work: see evidence/artifacts/status-before.txt"
  fi
  wgit add -A
  if [ -z "$usable" ] && [ -s "$force_add" ]; then
    while IFS= read -r -d '' rel; do
      if [ -e "$work/$rel" ] || [ -L "$work/$rel" ]; then wgit --literal-pathspecs add -f -- "$rel"; fi
    done <"$force_add"
  fi
  wgit commit -q --allow-empty -m "baseline: the target as given"
  say "baseline commit made in work/"
fi

left="$(wgit status --porcelain)"
if [ -n "$left" ]; then
  say "a submodule or a nested repository with uncommitted work cannot be part of the baseline: commit or stash it in the target first" >&2
  die "work/ is not clean after the baseline commit: $left"
fi

# 3. npm dependencies, never part of the patch.
# Exit 0 with a dependency, 1 without one, another code when package.json cannot be read.
has_deps() {
  local keys='["dependencies", "devDependencies", "optionalDependencies"]'
  if command -v node >/dev/null 2>&1; then
    node -e 'let p;
try {
  p = JSON.parse(require("fs").readFileSync("package.json", "utf8").replace(/^\uFEFF/, ""));
} catch (e) {
  console.error(String(e));
  process.exit(2);
}
if (!p || typeof p !== "object" || Array.isArray(p)) { console.error("package.json is not an object"); process.exit(2); }
const full = (v) => v && typeof v === "object" && Object.keys(v).length > 0;
process.exit(JSON.parse(process.argv[1]).some((k) => full(p[k])) ? 0 : 1);' "$keys"
  elif command -v python3 >/dev/null 2>&1; then
    python3 -c 'import json, sys
try:
    p = json.load(open("package.json", encoding="utf-8-sig"))
    if not isinstance(p, dict):
        raise ValueError("package.json is not an object")
except (OSError, ValueError) as exc:
    print(exc, file=sys.stderr)
    sys.exit(2)
sys.exit(0 if any(p.get(k) for k in json.loads(sys.argv[1])) else 1)' "$keys"
  else
    return 0
  fi
}
if [ -f "$work/package.json" ]; then
  deps=0
  (cd "$work" && has_deps) || deps=$?
  if [ "$deps" -gt 1 ]; then
    die "package.json cannot be read: its dependencies are unknown"
  elif [ -n "$(wgit ls-files node_modules | head -n 1)" ]; then
    say "node_modules is part of the repository: nothing is installed"
  elif [ "$deps" -eq 1 ]; then
    say "package.json has no dependency: nothing to install"
  elif [ ! -f "$work/package-lock.json" ] && { [ -f "$work/pnpm-lock.yaml" ] || [ -f "$work/yarn.lock" ]; }; then
    # npm install fails on such a project (workspace: dependencies).
    say "a pnpm or yarn project: its dependencies are not installed (only npm projects are)"
  else
    # A node_modules copied from the host was built for another machine.
    rm -rf "$work/node_modules"
    if [ -f "$work/package-lock.json" ]; then
      install=(npm ci --no-audit --no-fund)
    else
      install=(npm install --no-package-lock --no-audit --no-fund)
    fi
    say "${install[*]}"
    (cd "$work" && "${install[@]}") || die "the dependency install failed: ${install[*]}"
  fi
fi

# 4. A clean status. A file the install wrote is never part of the patch.
wgit status --porcelain | while IFS= read -r line; do
  case "$line" in
    '?? '*) printf '/%s\n' "${line#?? }" >>"$work/.git/info/exclude" ;;
  esac
done
left="$(wgit status --porcelain)"
[ -z "$left" ] || die "work/ is not clean after the install: $left"
say "work/ is ready: $(wgit rev-list --count HEAD) commit(s), HEAD $(wgit rev-parse --short HEAD)"
"""

# The links make node, npm and npx resolve in every shell of the agent, login
# shells included: .lab/toolchain/bin is on no PATH but the install scripts'.
PROJECT_NODE_SH = """bash .lab/node-toolchain.sh
if [ -x "$PWD/__BIN__/node" ]; then
  as_root() { if [ "$(id -u)" -eq 0 ]; then "$@"; else sudo "$@"; fi; }
  as_root mkdir -p /usr/local/bin
  for name in node npm npx; do
    as_root ln -sf "$PWD/__BIN__/$name" "/usr/local/bin/$name"
  done
fi
"""


def needs_node(target_dir: Path) -> bool:
    """True for a target with a package.json at its root."""
    pkg = target_dir / "package.json"
    return pkg.is_file() and not pkg.is_symlink()


FORCE_ADD_FILE = "project-force-add.lst"


def tracked_ignored(target_dir: Path) -> bytes:
    """The files the target's repository tracks although an ignore rule names them, NUL-separated.

    Read on the host, where a worktree still has its repository: in the sandbox
    it has not, and a new checkout made with ``git add -A`` would leave them out.
    """
    argv = ["git", "-C", str(target_dir), "-c", "core.fsmonitor=false", "ls-files", "-z", "--cached", "--ignored", "--exclude-standard"]
    try:
        proc = subprocess.run(argv, capture_output=True, timeout=120, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return b""
    return proc.stdout if proc.returncode == 0 else b""


def write_project_scripts(target_dir: Path, work_dir: Path) -> dict:
    """Render ``.lab/project-install.sh`` and ``.lab/project-prepare.sh`` for the sandbox.

    A target with a package.json at its root also gets ``.lab/node-toolchain.sh``
    (the script of ``exec``), run first, with node, npm and npx linked into /usr/local/bin.
    """
    lab = work_dir / ".lab"
    lab.mkdir(parents=True, exist_ok=True)
    node = needs_node(target_dir)
    if node:
        (lab / "node-toolchain.sh").write_text(NODE_TOOLCHAIN_SH.replace("__MAJOR__", str(node_major(target_dir))), encoding="utf-8")
    (lab / "project-prepare.sh").write_text(PROJECT_PREPARE_SH.replace("__FORCE_ADD__", FORCE_ADD_FILE), encoding="utf-8")
    forced = tracked_ignored(target_dir)
    if forced:
        (lab / FORCE_ADD_FILE).write_bytes(forced)
    (lab / "project-install.sh").write_text(
        "#!/usr/bin/env bash\n# Rendered by the runner (run.prepare_work): the project's toolchain, then work/.\nset -euo pipefail\n"
        + f'export LAB_TARGET_PATH="${{LAB_TARGET_PATH:-{WORK_TARGET_MOUNT}}}"\n'
        + (PROJECT_NODE_SH.replace("__BIN__", TOOLCHAIN_BIN) if node else "")
        + "bash .lab/project-prepare.sh\n",
        encoding="utf-8",
    )
    return {"node": node_major(target_dir) if node else None}


def prepare_app(
    src: Path,
    work_dir: Path,
    *,
    install: str | None,
    cmd: str | None,
    port: int | None,
    health: str | None,
    env_file: Path | None,
) -> dict:
    """Copy the source into the workspace, detect the stack, render scripts."""
    app_dest = work_dir / "app"
    files = copy_app(src, app_dest)
    env = parse_env_file(env_file) if env_file else {}
    stack = detect_stack(app_dest, env) or {"ecosystem": None, "install": None, "cmd": None, "port": port, "health": "/"}
    for key, value in (("install", install), ("cmd", cmd), ("port", port), ("health", health)):
        if value is not None:
            stack[key] = value
    if not stack.get("cmd"):
        raise SourceError(
            "could not determine how to start the app; pass --app-cmd CMD and --app-port N "
            "(compose files are not supported yet: no --target-compose)"
        )
    stack.setdefault("health", "/")
    if stack.get("port") is None:
        stack["port"] = port
    if env_file:
        shutil.copy2(env_file, app_dest / ".env")
        stack["env_keys"] = sorted(env)
    stack["files"] = files
    lab = work_dir / ".lab"
    lab.mkdir(exist_ok=True)
    (lab / "app.json").write_text(json.dumps(stack, indent=2) + "\n", encoding="utf-8")
    write_app_scripts(work_dir, stack)
    return stack


# --- image sources ----------------------------------------------------------


def _docker_config_auths() -> set[str]:
    """Registry NAMES the user is logged into; never reads or prints tokens."""
    config = Path.home() / ".docker" / "config.json"
    if not config.is_file():
        return set()
    try:
        data = json.loads(config.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return set()
    names = set((data.get("auths") or {}).keys()) | set((data.get("credHelpers") or {}).keys())
    return {n.replace("https://", "").replace("http://", "").split("/")[0] for n in names}


def _registry_of(ref: str) -> str:
    first = ref.split("/", 1)[0] if "/" in ref else ""
    return first if ("." in first or ":" in first or first == "localhost") else "docker.io"


def resolve_image(ref: str, out_tar: Path, *, source_file: Path | None = None, identity_file: Path | None = None) -> dict:
    """Save ``ref`` to a tarball, preferring the host's own daemon.

    Order: local ``docker save``, host ``docker pull`` + save, or - when the
    host has no daemon and the ref looks public - source ``registry-sandbox``
    so the sandbox pulls it through install_allow itself. Registry credentials
    never leave the host.
    """
    out_tar.parent.mkdir(parents=True, exist_ok=True)
    result: dict = {"ref": ref}

    def finish(source: str, digest: str | None = None) -> dict:
        result["source"] = source
        if digest:
            result["digest"] = digest
        if source_file:
            source_file.parent.mkdir(parents=True, exist_ok=True)
            source_file.write_text(json.dumps({"source": source, "ref": ref, "digest": digest}, indent=2) + "\n", encoding="utf-8")
        if identity_file:
            identity_file.parent.mkdir(parents=True, exist_ok=True)
            identity = {k: v for k, v in result.items() if v}
            identity_file.write_text(json.dumps(identity, indent=2) + "\n", encoding="utf-8")
        return result

    rt = host_runtime()
    if rt is None:
        registry = _registry_of(ref)
        if registry in _registry_logins() or registry not in ("docker.io", "index.docker.io", "ghcr.io", "registry-1.docker.io"):
            raise SourceError(
                f"no container runtime on the host and {registry} looks private: "
                "start Docker (or colima) or Apple container (`container system start`), or pass a tarball to --target-image"
            )
        return finish("registry-sandbox")
    result["runtime"] = rt.name

    digest = rt.inspect_digest(ref)
    if digest is not None:
        rt.save(ref, out_tar)
        return finish("local", digest or None)

    rt.pull(ref)
    digest = rt.inspect_digest(ref)
    rt.save(ref, out_tar)
    return finish("registry", digest or None)


# --- host container runtimes ----------------------------------------------


class HostRuntime:
    """A host container runtime used to save local images and to pull with
    the user's own registry login. Implementations: Docker (incl. colima)
    and Apple container. Nothing here runs inside the sandbox."""

    name = ""

    def available(self) -> bool:
        raise NotImplementedError

    def inspect_digest(self, ref: str) -> str | None:
        """``repo@sha256:…`` (or an id) when the image is local, else None."""
        raise NotImplementedError

    def save(self, ref: str, out_tar: Path) -> None:
        raise NotImplementedError

    def pull(self, ref: str) -> None:
        raise NotImplementedError


def _run(argv: list[str], timeout: int | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(argv, capture_output=True, text=True, check=False, timeout=timeout)


def _last(proc: subprocess.CompletedProcess[str]) -> str:
    err = proc.stderr.strip()
    return err.splitlines()[-1] if err else f"exit {proc.returncode}"


class DockerRuntime(HostRuntime):
    name = "docker"
    INSPECT = "{{if .RepoDigests}}{{index .RepoDigests 0}}{{else}}{{.Id}}{{end}}"

    def available(self) -> bool:
        return shutil.which("docker") is not None and _run(["docker", "info"], timeout=60).returncode == 0

    def inspect_digest(self, ref: str) -> str | None:
        proc = _run(["docker", "image", "inspect", "--format", self.INSPECT, "--", ref])
        return proc.stdout.strip() if proc.returncode == 0 else None

    def save(self, ref: str, out_tar: Path) -> None:
        proc = _run(["docker", "save", "-o", str(out_tar), "--", ref])
        if proc.returncode != 0:
            raise SourceError(f"docker save {ref} failed: {_last(proc)}")

    def pull(self, ref: str) -> None:
        proc = _run(["docker", "pull", "--", ref])
        if proc.returncode != 0:
            raise SourceError(f"docker pull {ref} failed on the host ({_last(proc)}); check `docker login` for private registries")


class AppleContainerRuntime(HostRuntime):
    """Apple's `container` CLI (macOS). Saves OCI archives; `docker load` in
    the sandbox reads them."""

    name = "container"

    def available(self) -> bool:
        return shutil.which("container") is not None and _run(["container", "system", "status"], timeout=60).returncode == 0

    def inspect_digest(self, ref: str) -> str | None:
        proc = _run(["container", "image", "inspect", "--", ref])
        if proc.returncode != 0:
            return None
        try:
            data = json.loads(proc.stdout)
        except json.JSONDecodeError:
            return ""
        item = data[0] if isinstance(data, list) and data else data
        conf = item.get("configuration", {}) if isinstance(item, dict) else {}
        digest = (conf.get("descriptor") or {}).get("digest")
        name = conf.get("name") or ref
        return f"{name.split('@')[0].rsplit(':', 1)[0] if ':' in name.split('/')[-1] else name}@{digest}" if digest else ""

    def save(self, ref: str, out_tar: Path) -> None:
        proc = _run(["container", "image", "save", "--output", str(out_tar), "--", ref])
        if proc.returncode != 0:
            raise SourceError(f"container image save {ref} failed: {_last(proc)}")

    def pull(self, ref: str) -> None:
        proc = _run(["container", "image", "pull", "--", ref])
        if proc.returncode != 0:
            raise SourceError(
                f"container image pull {ref} failed on the host ({_last(proc)}); check `container registry login` for private registries"
            )


RUNTIMES: dict[str, type[HostRuntime]] = {"docker": DockerRuntime, "container": AppleContainerRuntime}


def host_runtime() -> HostRuntime | None:
    """The runtime from $LAB_HOST_RUNTIME (docker | container), else the first
    one that answers: Docker, then Apple container. None when neither does."""
    forced = os.environ.get("LAB_HOST_RUNTIME", "").strip()
    if forced:
        if forced not in RUNTIMES:
            raise SourceError(f"LAB_HOST_RUNTIME={forced!r}: use docker or container")
        rt = RUNTIMES[forced]()
        if not rt.available():
            raise SourceError(f"LAB_HOST_RUNTIME={forced} is not running on this host")
        return rt
    for cls in (DockerRuntime, AppleContainerRuntime):
        rt = cls()
        if rt.available():
            return rt
    return None


def _registry_logins() -> set[str]:
    """Registry names the user is logged into, for Docker and Apple container."""
    names = _docker_config_auths()
    if shutil.which("container"):
        proc = _run(["container", "registry", "list"], timeout=30)
        if proc.returncode == 0:
            for line in proc.stdout.splitlines()[1:]:
                host = line.split()[0] if line.split() else ""
                if host:
                    names.add(host)
    return names


# --- host CLI ---------------------------------------------------------------


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="lab.sources", description="Host-side target source actions for the lab runner.")
    sub = parser.add_subparsers(dest="action", required=True)

    p_clone = sub.add_parser("clone", help="clone a repo with the host's own credentials")
    p_clone.add_argument("src")
    p_clone.add_argument("dest", type=Path)
    p_clone.add_argument("--ref")
    p_clone.add_argument("--pr", type=int)
    p_clone.add_argument("--submodules", action="store_true")
    p_clone.add_argument("--identity", type=Path)

    p_ident = sub.add_parser("repo-identity", help="write the clone identity JSON")
    p_ident.add_argument("src_dir", type=Path)
    p_ident.add_argument("out", type=Path)

    p_app = sub.add_parser("prepare-app", help="copy an app source into the workspace and render its scripts")
    p_app.add_argument("src_dir", type=Path)
    p_app.add_argument("work_dir", type=Path)
    p_app.add_argument("--install")
    p_app.add_argument("--cmd")
    p_app.add_argument("--port", type=int)
    p_app.add_argument("--health")
    p_app.add_argument("--env", type=Path)

    p_work = sub.add_parser("project-scripts", help="render the scripts that prepare work/ from a path or repo target")
    p_work.add_argument("target_dir", type=Path)
    p_work.add_argument("work_dir", type=Path)

    sub.add_parser("host-runtime", help="print the host container runtime burner will use (docker | container | none)")
    p_img = sub.add_parser("resolve-image", help="save an image ref to a tarball via the host runtime (Docker or Apple container)")
    p_img.add_argument("ref")
    p_img.add_argument("out_tar", type=Path)
    p_img.add_argument("--source-file", type=Path)
    p_img.add_argument("--identity", type=Path)

    args = parser.parse_args(argv)
    try:
        if args.action == "clone":
            identity = clone_repo(args.src, args.dest, ref=args.ref, pr=args.pr, submodules=args.submodules)
            if args.identity:
                args.identity.parent.mkdir(parents=True, exist_ok=True)
                args.identity.write_text(json.dumps(identity, indent=2) + "\n", encoding="utf-8")
            print(json.dumps(identity))
        elif args.action == "repo-identity":
            identity = repo_identity(args.src_dir)
            args.out.parent.mkdir(parents=True, exist_ok=True)
            args.out.write_text(json.dumps(identity, indent=2) + "\n", encoding="utf-8")
            print(json.dumps(identity))
        elif args.action == "prepare-app":
            stack = prepare_app(
                args.src_dir, args.work_dir, install=args.install, cmd=args.cmd, port=args.port, health=args.health, env_file=args.env
            )
            summary = {k: v for k, v in stack.items() if k != "env_keys"}
            summary["env_keys"] = stack.get("env_keys", [])
            print(json.dumps(summary))
        elif args.action == "project-scripts":
            if not args.target_dir.is_dir():
                raise SourceError(f"{args.target_dir}: not a folder (a prepared work/ needs a folder or a repository)")
            print(json.dumps(write_project_scripts(args.target_dir, args.work_dir)))
        elif args.action == "host-runtime":
            rt = host_runtime()
            print(rt.name if rt else "none")
        elif args.action == "resolve-image":
            print(json.dumps(resolve_image(args.ref, args.out_tar, source_file=args.source_file, identity_file=args.identity)))
    except SourceError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
