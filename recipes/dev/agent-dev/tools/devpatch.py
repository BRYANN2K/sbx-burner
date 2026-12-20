#!/usr/bin/env python3
"""Write and read the patch a dev/agent-dev run delivers. Standard library only, Python 3.10+.

    devpatch.py make WORKDIR OUT   one patch of every change against WORKDIR's HEAD
    devpatch.py stats PATCH        the files and line counts of a unified diff

make: WORKDIR is the top of a git checkout. OUT receives every change against
HEAD, tracked and untracked files alike, ignored files excluded, in
`git diff --binary` form: `git apply` on a clean checkout of that HEAD
reproduces the change. No change writes an empty file. The checkout's index,
history and files are left as they are. Prints {"files", "added", "removed"}
(numbers) as JSON. When the patch holds a file named like a credential (.env,
a key, a token file), it names each one in a warning on stderr; the patch is
still written, the JSON and the exit code are unchanged.

stats: prints {"files": [paths], "added", "removed"} as JSON.

Exit codes: 0 done, 2 the input cannot be used (not a git checkout, unreadable file).
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

HUNK = re.compile(r"@@ -\d+(?:,(\d+))? \+\d+(?:,(\d+))? @@")
ESCAPES = {"a": 7, "b": 8, "t": 9, "n": 10, "v": 11, "f": 12, "r": 13, '"': 34, "\\": 92}
# The diff must not depend on the user's or the repository's git configuration.
DIFF_CONFIG = ("diff.noprefix=false", "diff.mnemonicPrefix=false", "core.quotePath=true", "diff.renames=false")
DIFF_FLAGS = ("--binary", "--full-index", "--no-color", "--no-ext-diff", "--no-textconv", "--no-renames")


# File names that usually hold a secret. By name only: the tool never judges content.
SUSPECT = re.compile(
    r"""^(?:
        \.env(?:\..+)? | \.envrc | \.netrc | \.npmrc | \.pypirc | \.git-credentials | \.htpasswd
      | id_(?:rsa|dsa|ecdsa|ed25519) | credentials(?:\.json)? | secrets?\.(?:json|ya?ml|toml|env)
      | .+\.(?:pem|key|p12|pfx|jks|keystore|kdbx)
    )$""",
    re.VERBOSE | re.IGNORECASE,
)
NOT_SUSPECT = re.compile(r"\.(?:example|sample|template|dist|pub)$", re.IGNORECASE)


def suspect(paths: list[str]) -> list[str]:
    """The paths whose file name looks like a credential file, in order."""
    names = ((path, path.rsplit("/", 1)[-1]) for path in paths)
    return [path for path, name in names if SUSPECT.match(name) and not NOT_SUSPECT.search(name)]


class PatchError(Exception):
    """The input cannot be used; the message goes to stderr and the exit code is 2."""


def _unquote(name: str) -> str:
    """A path as git writes it: C-quoted, with octal escapes, when it holds special bytes."""
    if len(name) < 2 or not (name.startswith('"') and name.endswith('"')):
        return name
    out = bytearray()
    body = name[1:-1]
    i = 0
    while i < len(body):
        ch = body[i]
        if ch != "\\" or i + 1 == len(body):
            out += ch.encode("utf-8", "surrogateescape")
            i += 1
        elif (octal := re.match(r"[0-7]{1,3}", body[i + 1 :])) is not None:
            out.append(int(octal.group(), 8) & 0xFF)
            i += 1 + octal.end()
        else:
            out.append(ESCAPES.get(body[i + 1], ord(body[i + 1]) & 0xFF))
            i += 2
    return out.decode("utf-8", "replace")


def _side(text: str, prefix: str) -> str | None:
    """The path of a `--- ` or `+++ ` line, without its a/ or b/ prefix; None for /dev/null."""
    name = text if text.startswith('"') else text.split("\t")[0].rstrip()
    name = _unquote(name)
    if name == "/dev/null":
        return None
    return name[len(prefix) :] if name.startswith(prefix) else name


def _git_header_path(rest: str) -> str:
    """The new path of `diff --git a/X b/Y`. Exact when quoted or when X equals Y; a later line corrects a rename."""
    if rest.startswith('"') or rest.endswith('"'):
        match = re.search(r' ("b/(?:[^"\\]|\\.)*"|b/.*)$', rest)
        return _side(match.group(1), "b/") or rest if match else rest
    half = (len(rest) - 1) // 2
    if rest[:half].startswith("a/") and rest[half + 1 :].startswith("b/") and rest[half] == " " and rest[2:half] == rest[half + 3 :]:
        return rest[2:half]
    return rest.split(" b/", 1)[1] if " b/" in rest else rest


def stats(patch: str) -> dict:
    """The files a unified diff touches, in order, and its added and removed line counts."""
    files: list[str] = []
    added = removed = 0
    old_left = new_left = 0  # lines still expected in the current hunk
    in_git_header = False
    old_path: str | None = None
    for line in patch.splitlines():
        if old_left > 0 or new_left > 0:
            if line.startswith("\\"):
                continue
            if line.startswith("+"):
                added += 1
                new_left -= 1
            elif line.startswith("-"):
                removed += 1
                old_left -= 1
            else:
                old_left -= 1
                new_left -= 1
            continue
        if line.startswith("diff --git "):
            files.append(_git_header_path(line[len("diff --git ") :]))
            in_git_header, old_path = True, None
        elif line.startswith("--- "):
            old_path = _side(line[4:], "a/")
            if not in_git_header:
                files.append(old_path or "")
        elif line.startswith("+++ ") and files:
            files[-1] = _side(line[4:], "b/") or old_path or files[-1]
        elif line.startswith("rename to ") and in_git_header:
            files[-1] = _unquote(line[len("rename to ") :])
        elif (hunk := HUNK.match(line)) is not None:
            old_left = int(hunk.group(1)) if hunk.group(1) is not None else 1
            new_left = int(hunk.group(2)) if hunk.group(2) is not None else 1
            in_git_header = False
    return {"files": files, "added": added, "removed": removed}


def _git(workdir: Path, *args: str, env: dict | None = None) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(["git", "-C", str(workdir), *args], env=env, capture_output=True, check=False)
    except FileNotFoundError as exc:
        raise PatchError("git is not installed") from exc


def _checked(proc: subprocess.CompletedProcess, what: str) -> bytes:
    if proc.returncode != 0:
        raise PatchError(f"{what}: {proc.stderr.decode('utf-8', 'replace').strip() or f'git exited {proc.returncode}'}")
    return proc.stdout


def make(workdir: Path, out: Path) -> dict:
    """Write to ``out`` the patch of every change in ``workdir`` against its HEAD; return the counts."""
    if not workdir.is_dir():
        raise PatchError(f"{workdir} is not a directory")
    top = _git(workdir, "rev-parse", "--show-toplevel")
    if top.returncode != 0:
        raise PatchError(f"{workdir} is not a git checkout")
    top_path = Path(os.fsdecode(top.stdout).rstrip("\n")).resolve()
    if top_path != workdir.resolve():
        raise PatchError(f"{workdir} is not the top of a git checkout (the checkout is {top_path})")
    if _git(workdir, "rev-parse", "--verify", "--quiet", "HEAD^{commit}").returncode == 0:
        base = "HEAD"
    else:  # no commit yet: every file is new
        base = _checked(_git(workdir, "hash-object", "-t", "tree", os.devnull), "empty tree").decode().strip()

    # A patch written inside the checkout must not describe itself.
    pathspec = ["."]
    try:
        pathspec.append(":(exclude,top,literal)" + out.resolve().relative_to(top_path).as_posix())
    except ValueError:
        pass

    # Staging happens in a throwaway index: the checkout's own index, and what the user staged in it, stay untouched.
    with tempfile.TemporaryDirectory(prefix="devpatch-") as tmp:
        env = dict(os.environ, GIT_INDEX_FILE=str(Path(tmp) / "index"))
        if base == "HEAD":
            _checked(_git(workdir, "read-tree", "HEAD", env=env), "read HEAD")
        _checked(_git(workdir, "add", "--all", "--", *pathspec, env=env), "list the changes")
        config = [arg for item in DIFF_CONFIG for arg in ("-c", item)]
        patch = _checked(_git(workdir, *config, "diff", "--cached", *DIFF_FLAGS, base, "--", env=env), "write the patch")

    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(patch)
    counted = stats(patch.decode("utf-8", "replace"))
    # A warning, not a refusal: the name may be innocent, and the caller decides.
    for path in suspect(counted["files"]):
        print(f"devpatch: warning: {path} is in the patch and looks like a credential file", file=sys.stderr)
    return {"files": len(counted["files"]), "added": counted["added"], "removed": counted["removed"]}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="devpatch.py", description="Write and read the patch of a dev/agent-dev run.")
    sub = parser.add_subparsers(dest="command", required=True)
    p_make = sub.add_parser("make", help="write one patch of every change against WORKDIR's HEAD")
    p_make.add_argument("workdir", metavar="WORKDIR", type=Path, help="the top of a git checkout")
    p_make.add_argument("out", metavar="OUT", type=Path, help="the patch file to write")
    p_stats = sub.add_parser("stats", help="print the files and line counts of a unified diff")
    p_stats.add_argument("patch", metavar="PATCH", type=Path)
    args = parser.parse_args(argv)
    try:
        if args.command == "make":
            result = make(args.workdir, args.out)
        else:
            try:
                result = stats(args.patch.read_bytes().decode("utf-8", "replace"))
            except OSError as exc:
                raise PatchError(f"cannot read {args.patch}: {exc.strerror or exc}") from exc
    except PatchError as exc:
        print(f"devpatch: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
