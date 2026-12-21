"""Acceptance tests for app-toolchain: Node.js is installed in the sandbox when a Node app needs it (fake sbx, fake curl)."""

import hashlib
import io
import json
import os
import subprocess
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path


def repo_root() -> Path:
    """The repository holding this test: drafts live in .stip/drafts/<id>/tests/, builds copy the tests to tests/acceptance/<id>/."""
    for parent in Path(__file__).resolve().parents:
        if (parent / ".stip" / "config.json").is_file():
            return parent
    raise AssertionError(f"no repository with .stip/config.json above {__file__}")


ROOT = repo_root()

FAKE_SBX = """#!/usr/bin/env python3
import json, os, sys
with open(os.environ["FAKE_SBX_LOG"], "a") as f:
    f.write(json.dumps(sys.argv[1:]) + "\\n")
if sys.argv[1:3] == ["secret", "ls"]:
    sys.exit(1)
sys.exit(0)
"""

# Serves FAKE_DIST/<file> for any URL ending in /<file>; FAKE_CURL_FAIL=1 fails like curl -f on a 404.
FAKE_CURL = """#!/usr/bin/env python3
import os, sys
from pathlib import Path
args = sys.argv[1:]
if os.environ.get("FAKE_CURL_FAIL"):
    print("curl: (22) The requested URL returned error: 404", file=sys.stderr)
    sys.exit(22)
url = next(a for a in args if a.startswith("http"))
out = None
for i, a in enumerate(args):
    if a == "-o" or a == "--output":
        out = args[i + 1]
    elif a.startswith("-") and not a.startswith("--") and a.endswith("o") and i + 1 < len(args):
        out = args[i + 1]
with open(os.environ["FAKE_CURL_LOG"], "a") as f:
    f.write(url + "\\n")
src = Path(os.environ["FAKE_DIST"]) / url.rsplit("/", 1)[1]
if not src.is_file():
    print("curl: (22) The requested URL returned error: 404", file=sys.stderr)
    sys.exit(22)
data = src.read_bytes()
if out and out != "-":
    Path(out).write_bytes(data)
else:
    sys.stdout.buffer.write(data)
"""

FAKE_SHA256SUM = """#!/usr/bin/env python3
import hashlib, sys
from pathlib import Path
args = [a for a in sys.argv[1:] if not a.startswith("-")]
check = "-c" in sys.argv[1:] or "--check" in sys.argv[1:]
if check:
    text = Path(args[0]).read_text() if args and args[0] != "-" else sys.stdin.read()
    ok = True
    for line in text.splitlines():
        if not line.strip():
            continue
        digest, name = line.split(None, 1)
        name = name.lstrip("*").strip()
        good = hashlib.sha256(Path(name).read_bytes()).hexdigest() == digest
        print(f"{name}: {'OK' if good else 'FAILED'}")
        ok = ok and good
    sys.exit(0 if ok else 1)
for name in args:
    print(f"{hashlib.sha256(Path(name).read_bytes()).hexdigest()}  {name}")
"""


def node_tarball(arch: str) -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        top = f"node-v22.1.0-linux-{arch}"
        body = b"#!/bin/sh\necho v22.1.0\n"
        info = tarfile.TarInfo(f"{top}/bin/node")
        info.size = len(body)
        info.mode = 0o755
        tar.addfile(info, io.BytesIO(body))
    return buf.getvalue()


class AppToolchainTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.bin = self.tmp / "bin"
        self.bin.mkdir()
        for name, body in (("sbx", FAKE_SBX), ("curl", FAKE_CURL), ("sha256sum", FAKE_SHA256SUM)):
            (self.bin / name).write_text(body)
            (self.bin / name).chmod(0o755)
        self.sbx_log = self.tmp / "sbx.jsonl"
        self.curl_log = self.tmp / "curl.log"
        self.env = {**os.environ, "PATH": f"{self.bin}{os.pathsep}{os.environ['PATH']}", "FAKE_SBX_LOG": str(self.sbx_log)}

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def app(self, name: str, files: dict) -> Path:
        d = self.tmp / name
        d.mkdir()
        for rel, text in files.items():
            (d / rel).write_text(text)
        return d

    def exec_run(self, app: Path) -> Path:
        runs = self.tmp / f"runs-{app.name}"
        p = subprocess.run([sys.executable, "-m", "lab", "exec", str(app), "--cmd", "node --test", "--runs-dir", str(runs), "--json"],
                           cwd=ROOT, env=self.env, capture_output=True, text=True, timeout=300)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        return runs

    def sbx_calls(self) -> list[list[str]]:
        return [json.loads(x) for x in self.sbx_log.read_text().splitlines()] if self.sbx_log.exists() else []

    def rendered(self, runs: Path, name: str) -> str:
        found = list(runs.rglob(f".lab/{name}"))
        self.assertEqual(len(found), 1, f".lab/{name} under {runs}: {found}")
        return found[0].read_text()

    def test_ac1_the_install_script_fetches_the_major_from_engines(self):
        for engines, major in (({"node": ">=22"}, "22"), ({"node": "^20.11"}, "20"), (None, "22")):
            with self.subTest(engines=engines):
                pkg = {"name": "t", "version": "1.0.0", **({"engines": engines} if engines else {})}
                runs = self.exec_run(self.app(f"app-{major}-{bool(engines)}", {"package.json": json.dumps(pkg), "t.test.js": ""}))
                tool = self.rendered(runs, "node-toolchain.sh")
                install = self.rendered(runs, "app-install.sh")
                self.assertIn(f"nodejs.org/dist/latest-v{major}.x", tool)
                self.assertIn("SHASUMS256.txt", tool)
                self.assertIn(".lab/toolchain", tool)
                self.assertIn("node-toolchain.sh", install)
                self.assertLess(install.index("node-toolchain.sh"), install.index("npm "), install)

    def test_ac1_ac4_the_node_script_installs_checks_and_fails_loudly(self):
        runs = self.exec_run(self.app("app", {"package.json": json.dumps({"name": "t", "engines": {"node": ">=22"}})}))
        script = self.rendered(runs, "node-toolchain.sh")
        dist = self.tmp / "dist"
        dist.mkdir()
        sums = []
        for arch in ("x64", "arm64"):
            name = f"node-v22.1.0-linux-{arch}.tar.gz"
            (dist / name).write_bytes(node_tarball(arch))
            sums.append(f"{hashlib.sha256((dist / name).read_bytes()).hexdigest()}  {name}")
        (dist / "SHASUMS256.txt").write_text("\n".join(sums) + "\n")

        def run_script(extra_env: dict) -> subprocess.CompletedProcess:
            ws = Path(tempfile.mkdtemp(dir=self.tmp))
            (ws / ".lab").mkdir()
            (ws / ".lab" / "node-toolchain.sh").write_text(script)
            env = {"PATH": f"{self.bin}:/usr/bin:/bin", "HOME": str(ws), "FAKE_DIST": str(dist),
                   "FAKE_CURL_LOG": str(self.curl_log), **extra_env}
            p = subprocess.run(["bash", ".lab/node-toolchain.sh"], cwd=ws, env=env, capture_output=True, text=True, timeout=120)
            p.ws = ws
            return p

        ok = run_script({})
        self.assertEqual(ok.returncode, 0, ok.stdout + ok.stderr)
        self.assertTrue((ok.ws / ".lab" / "toolchain" / "bin" / "node").exists(), list(ok.ws.rglob("*")))
        self.assertIn("latest-v22.x", self.curl_log.read_text())

        (dist / "SHASUMS256.txt").write_text("\n".join(s.replace(s[:8], "00000000", 1) for s in sums) + "\n")
        bad = run_script({})
        self.assertNotEqual(bad.returncode, 0)
        self.assertIn("node checksum mismatch", bad.stdout + bad.stderr)

        down = run_script({"FAKE_CURL_FAIL": "1"})
        self.assertNotEqual(down.returncode, 0)
        self.assertIn("node download failed", down.stdout + down.stderr)

    def test_ac2_ac3_nodejs_org_is_install_only_and_the_toolchain_is_on_path(self):
        self.exec_run(self.app("app", {"package.json": json.dumps({"name": "t"})}))
        calls = [" ".join(c) for c in self.sbx_calls()]
        opened = [i for i, c in enumerate(calls) if "nodejs.org:443" in c and "policy" in c and " rm" not in c and "remove" not in c]
        closed = [i for i, c in enumerate(calls) if "nodejs.org:443" in c and (" rm" in c or "remove" in c)]
        run_cmd = [i for i, c in enumerate(calls) if "node --test" in c]
        self.assertTrue(opened, calls)
        self.assertTrue(closed, calls)
        self.assertTrue(run_cmd, calls)
        self.assertLess(max(closed), min(run_cmd))
        self.assertIn(".lab/toolchain/bin", calls[run_cmd[0]])

    def test_ac2_a_python_app_never_opens_nodejs_org(self):
        self.exec_run(self.app("pyapp", {"requirements.txt": "", "app.py": "print(1)\n"}))
        self.assertFalse([c for c in self.sbx_calls() if "nodejs.org:443" in " ".join(c)])

    def test_ac3_preview_starts_the_app_with_the_toolchain_on_path(self):
        app = self.app("webapp", {"package.json": json.dumps({"name": "t", "scripts": {"start": "node server.js"}}),
                                  "server.js": ""})
        runs = self.tmp / "runs-preview"
        p = subprocess.run([sys.executable, "-m", "lab", "preview", str(app), "--app-cmd", "node server.js", "--app-port", "8000",
                            "--runs-dir", str(runs)], cwd=ROOT, env=self.env, capture_output=True, text=True, timeout=300)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn(".lab/toolchain/bin", self.rendered(runs, "app-start.sh"))


class Docs(unittest.TestCase):
    def test_ac5_the_docs_say_node_is_installed_when_missing(self):
        for name in ("exec.md", "preview.md"):
            text = (ROOT / "docs" / name).read_text()
            self.assertIn("nodejs.org", text, name)
            self.assertIn("Node.js", text, name)


if __name__ == "__main__":
    unittest.main()
