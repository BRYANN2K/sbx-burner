"""Unit tests for recipes/qa/a11y: tools/a11y.py and the recipe's wiring."""

import base64
import hashlib
import importlib.util
import io
import json
import os
import re
import shutil
import subprocess
import tarfile
from pathlib import Path
from urllib.parse import urlsplit

import pytest

from lab import lint
from lab.recipe import discover

ROOT = Path(__file__).resolve().parent.parent
RECIPE = ROOT / "recipes" / "qa" / "a11y"
TOOL = RECIPE / "tools" / "a11y.py"


@pytest.fixture(scope="module")
def tool():
    spec = importlib.util.spec_from_file_location("qa_a11y_tool", TOOL)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def write(tmp_path, content) -> str:
    path = tmp_path / "in.json"
    path.write_text(content if isinstance(content, str) else json.dumps(content), encoding="utf-8")
    return str(path)


def violation(rule: str, impact, nodes: int) -> dict:
    return {"id": rule, "impact": impact, "nodes": [{"target": [f"#n{i}"]} for i in range(nodes)]}


def test_pages_from_an_object_or_a_list(tool):
    assert tool.pages({"pages": ["/", "/settings"]}) == ["/", "/settings"]
    assert tool.pages(["/about"]) == ["/about"]


def test_pages_defaults_to_the_root(tool):
    assert tool.pages([]) == ["/"]
    assert tool.pages({"pages": []}) == ["/"]


def test_pages_keeps_the_order_and_drops_repeats(tool):
    assert tool.pages(["/b", "/a", "/b"]) == ["/b", "/a"]


@pytest.mark.parametrize(
    "data",
    [["settings"], ["/", ""], ["/ok", 3], {"pages": "/"}, {"urls": ["/"]}, "/", 3, None, ["http://example.com/"], ["/a b"], ["/a\n/b"]],
)
def test_pages_refuses_what_is_not_a_list_of_paths(tool, data):
    with pytest.raises(tool.BadInput):
        tool.pages(data)


def test_summarize_counts_nodes_not_rules(tool):
    results = {"violations": [violation("button-name", "critical", 2), violation("region", "moderate", 1)]}
    assert tool.summarize(results) == {"a11y_critical": 2, "a11y_serious": 0, "a11y_moderate": 1, "a11y_minor": 0, "a11y_pages": 1}


def test_summarize_adds_several_pages(tool):
    pages = [
        {"violations": [violation("color-contrast", "serious", 3)]},
        {"violations": [violation("color-contrast", "serious", 1), violation("tabindex", "minor", 2)]},
        {"violations": []},
    ]
    assert tool.summarize(pages) == {"a11y_critical": 0, "a11y_serious": 4, "a11y_moderate": 0, "a11y_minor": 2, "a11y_pages": 3}


def test_summarize_of_no_page_is_all_zeros(tool):
    assert tool.summarize([]) == {"a11y_critical": 0, "a11y_serious": 0, "a11y_moderate": 0, "a11y_minor": 0, "a11y_pages": 0}


@pytest.mark.parametrize(
    "data",
    [
        {"violations": [violation("x", "catastrophic", 1)]},
        {"violations": [violation("x", None, 1)]},
        {"violations": [{"id": "x", "impact": "minor"}]},
        {"violations": [{"id": "x", "impact": "minor", "nodes": "a"}]},
        {"violations": ["x"]},
        {"violations": "none"},
        {"passes": []},
        [{"violations": []}, "page"],
        "text",
    ],
)
def test_summarize_refuses_bad_results(tool, data):
    with pytest.raises(tool.BadInput):
        tool.summarize(data)


def test_main_prints_and_exits_0(tool, tmp_path, capsys):
    assert tool.main(["pages", write(tmp_path, {"pages": ["/", "/settings"]})]) == 0
    assert capsys.readouterr().out == "/\n/settings\n"
    assert tool.main(["summarize", write(tmp_path, {"violations": [violation("label", "critical", 1)]})]) == 0
    assert json.loads(capsys.readouterr().out)["a11y_critical"] == 1


@pytest.mark.parametrize(
    "argv",
    [[], ["pages"], ["count", "x.json"], ["pages", "a", "b"]],
)
def test_main_usage_errors_exit_2(tool, argv, capsys):
    assert tool.main(argv) == 2
    assert "usage" in capsys.readouterr().err


def test_main_bad_input_exits_2_with_a_message(tool, tmp_path, capsys):
    assert tool.main(["pages", write(tmp_path, "{ nope")]) == 2
    assert "not JSON" in capsys.readouterr().err
    assert tool.main(["pages", str(tmp_path / "missing.json")]) == 2
    assert "cannot read" in capsys.readouterr().err
    assert tool.main(["summarize", write(tmp_path, {"violations": [violation("x", "catastrophic", 1)]})]) == 2
    captured = capsys.readouterr()
    assert "catastrophic" in captured.err
    assert captured.out == ""


def recipe():
    return next(r for r in discover(ROOT / "recipes") if r.id == "qa/a11y")


def test_recipe_lints_and_needs_a_target_app_or_url():
    found = recipe()
    assert not lint.is_failure(lint.lint_recipe(found))
    assert found.run["target"] == "required"
    assert found.targets == ["app", "url"]
    assert found.config["scope"] == "optional"


def test_golden_fixture_metrics_are_what_summarize_prints(tool):
    """The fixture is hand-written: keep its metrics honest against its own axe.json."""
    golden = RECIPE / "evals" / "fixtures" / "golden"
    evidence = json.loads((golden / "evidence.json").read_text(encoding="utf-8"))
    results = json.loads((golden / "artifacts" / "axe.json").read_text(encoding="utf-8"))
    assert evidence["metrics"] == tool.summarize(results)


def test_golden_fixture_has_one_finding_per_serious_or_critical_rule(tool):
    golden = RECIPE / "evals" / "fixtures" / "golden"
    evidence = json.loads((golden / "evidence.json").read_text(encoding="utf-8"))
    results = json.loads((golden / "artifacts" / "axe.json").read_text(encoding="utf-8"))
    kept = [v for page in results for v in page["violations"] if v["impact"] in ("critical", "serious")]
    assert [f["rule"] for f in evidence["findings"]] == [v["id"] for v in kept]
    for finding, found in zip(evidence["findings"], kept, strict=True):
        assert finding["location"] == found["nodes"][0]["target"][0]


def test_the_pinned_versions_agree_across_the_recipe():
    install = (RECIPE / "tools" / "install.sh").read_text(encoding="utf-8")
    texts = [(RECIPE / name).read_text(encoding="utf-8") for name in ("AGENTS.md", "RECIPE.md", "recipe.yaml")]
    texts += [p.read_text(encoding="utf-8") for p in (RECIPE / "skills").rglob("SKILL.md")]
    axe = install.split("AXE_VERSION=")[1].split()[0]
    playwright = install.split("PLAYWRIGHT_VERSION=")[1].split()[0]
    # The agent runs the image the install builds; the recipe's own texts also name the base it is built from.
    for text in texts[:2] + texts[3:]:
        assert f"lab-playwright:{playwright}" in text
        assert "docker run" not in text or not re.search(r"docker run[^`]*mcr\.microsoft\.com", text)
    for text in texts[1:3]:
        assert f"playwright/python:v{playwright}-noble" in text
    for text in texts[:2] + texts[3:]:
        assert f"axe-core {axe}" in text


# --- tools/install.sh, with curl and docker stubbed -------------------------


def axe_tarball(version: str = "4.10.2") -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        files = {
            "package/axe.min.js": b"/* axe */\n",
            "package/package.json": json.dumps({"name": "axe-core", "version": version}).encode(),
        }
        for name, data in files.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    return buf.getvalue()


def run_install(tmp_path, docker_stub, tarball: bytes, published: bytes, pins: dict[str, str] | None = None) -> subprocess.CompletedProcess:
    """Run install.sh in a fake workspace: curl serves `tarball` and the integrity of `published`, docker only logs.

    `pins` records values in the copy's pin lines (`AXE_SHA512`, `PLAYWRIGHT_DIGEST`), as a release would.
    """
    tools = tmp_path / "ws" / ".lab" / "tools"
    tools.mkdir(parents=True)
    script = (RECIPE / "tools" / "install.sh").read_text(encoding="utf-8")
    for name, value in (pins or {}).items():
        assert f'\n{name}=""\n' in script, name
        script = script.replace(f'\n{name}=""\n', f'\n{name}="{value}"\n')
    (tools / "install.sh").write_text(script, encoding="utf-8")
    shutil.copy2(ROOT / "kits" / "lab-tools" / "lab-install.sh", tools)
    served = tmp_path / "served"
    served.mkdir()
    (served / "axe-core-4.10.2.tgz").write_bytes(tarball)
    integrity = "sha512-" + base64.b64encode(hashlib.sha512(published).digest()).decode()
    (served / "4.10.2").write_text(json.dumps({"dist": {"integrity": integrity}}), encoding="utf-8")
    stubs = tmp_path / "bin"
    stubs.mkdir()
    curl = (
        "#!/bin/sh\n"
        'while [ $# -gt 1 ]; do if [ "$1" = "--output" ]; then out="$2"; fi; shift; done\n'
        f'echo "$1" >> "{tmp_path}/curl.log"\n'
        f'cp "{served}/$(basename "$1")" "$out"\n'
    )
    (stubs / "curl").write_text(curl, encoding="utf-8")
    (stubs / "curl").chmod(0o755)
    env = dict(os.environ, PATH=f"{stubs}{os.pathsep}{docker_stub}{os.pathsep}{os.environ['PATH']}")
    return subprocess.run(["bash", str(tools / "install.sh")], cwd=tmp_path / "ws", env=env, capture_output=True, text=True, timeout=60)


needs_shell = pytest.mark.skipif(shutil.which("bash") is None or shutil.which("tar") is None, reason="bash or tar missing")


@needs_shell
def test_install_puts_the_verified_axe_core_next_to_the_tools(tmp_path, docker_stub):
    data = axe_tarball()
    proc = run_install(tmp_path, docker_stub, data, data)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert (tmp_path / "ws" / ".lab" / "tools" / "axe.min.js").read_text(encoding="utf-8") == "/* axe */\n"
    assert (tmp_path / "curl.log").read_text(encoding="utf-8").splitlines() == [
        "https://registry.npmjs.org/axe-core/-/axe-core-4.10.2.tgz",
        "https://registry.npmjs.org/axe-core/4.10.2",
    ]
    manifest = (tmp_path / "ws" / ".lab" / "tools-installed.tsv").read_text(encoding="utf-8")
    assert "axe-core\t4.10.2\tMPL-2.0" in manifest
    assert "playwright\t1.49.1\tApache-2.0" in manifest
    log = (tmp_path / "docker.log").read_text(encoding="utf-8")
    assert "pull --quiet mcr.microsoft.com/playwright/python:v1.49.1-noble" in log
    # The agent's image is built from it, with the package, and axe-core is tried in that image.
    assert "build --tag lab-playwright:1.49.1 -" in log
    assert (tmp_path / "Dockerfile").read_text(encoding="utf-8") == (
        "FROM mcr.microsoft.com/playwright/python:v1.49.1-noble\n"
        "RUN pip install --no-cache-dir --break-system-packages playwright==1.49.1\n"
    )
    runs = [line for line in log.splitlines() if line.startswith("run ")]
    assert len(runs) == 2 and all("lab-playwright:1.49.1 python3 -c" in line for line in runs)
    assert "AXE_VERSION=4.10.2" in runs[1] and "/lab-tools:ro" in runs[1]
    assert "docker run" not in log and not any("mcr.microsoft.com" in line for line in runs)


@needs_shell
def test_install_refuses_a_tarball_that_differs_from_its_published_sha512(tmp_path, docker_stub):
    proc = run_install(tmp_path, docker_stub, axe_tarball(), b"another tarball")
    assert proc.returncode != 0
    assert "sha512" in proc.stderr
    assert not (tmp_path / "ws" / ".lab" / "tools" / "axe.min.js").exists()
    # Nothing is pulled or run once the download is refused.
    assert "pull" not in (tmp_path / "docker.log").read_text(encoding="utf-8")


@needs_shell
def test_install_refuses_another_version_of_axe_core(tmp_path, docker_stub):
    data = axe_tarball("4.0.0")
    proc = run_install(tmp_path, docker_stub, data, data)
    assert proc.returncode != 0
    assert not (tmp_path / "ws" / ".lab" / "tools" / "axe.min.js").exists()


@needs_shell
def test_install_says_which_pins_are_not_recorded_and_prints_the_values_to_record(tmp_path, docker_stub):
    data = axe_tarball()
    proc = run_install(tmp_path, docker_stub, data, data)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert (
        f"AXE_SHA512 is not recorded: axe-core is checked against the registry only; observed sha512 {hashlib.sha512(data).hexdigest()}"
        in proc.stderr
    )
    assert "PLAYWRIGHT_DIGEST is not recorded: the image is pinned by tag only" in proc.stderr
    assert 'image inspect --format {{.Id}} {{join .RepoDigests " "}}' in (tmp_path / "docker.log").read_text(encoding="utf-8")


@needs_shell
def test_install_checks_a_recorded_sha512_without_asking_the_registry(tmp_path, docker_stub):
    data = axe_tarball()
    # The registry publishes another integrity: it is not consulted once the hash is recorded.
    proc = run_install(tmp_path, docker_stub, data, b"what the registry says", pins={"AXE_SHA512": hashlib.sha512(data).hexdigest()})
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert (tmp_path / "curl.log").read_text(encoding="utf-8").splitlines() == ["https://registry.npmjs.org/axe-core/-/axe-core-4.10.2.tgz"]
    assert "AXE_SHA512 is not recorded" not in proc.stderr


@needs_shell
def test_install_refuses_a_tarball_that_differs_from_the_recorded_sha512(tmp_path, docker_stub):
    # The registry serves a substituted package with a matching integrity: only the recorded hash catches it.
    data = axe_tarball()
    proc = run_install(tmp_path, docker_stub, data, data, pins={"AXE_SHA512": hashlib.sha512(b"the release").hexdigest()})
    assert proc.returncode != 0
    assert "sha512" in proc.stderr
    assert not (tmp_path / "ws" / ".lab" / "tools" / "axe.min.js").exists()
    assert "pull" not in (tmp_path / "docker.log").read_text(encoding="utf-8")


@needs_shell
def test_install_pulls_and_runs_the_image_by_its_recorded_digest(tmp_path, docker_stub):
    data = axe_tarball()
    digest = "sha256:" + "ab" * 32
    proc = run_install(tmp_path, docker_stub, data, data, pins={"PLAYWRIGHT_DIGEST": digest})
    assert proc.returncode == 0, proc.stdout + proc.stderr
    log = (tmp_path / "docker.log").read_text(encoding="utf-8")
    assert f"pull --quiet mcr.microsoft.com/playwright/python@{digest}" in log
    assert "pull --quiet mcr.microsoft.com/playwright/python:" not in log
    # The agent's docker run uses lab-playwright: it is built from the verified content, never from the tag.
    assert (tmp_path / "Dockerfile").read_text(encoding="utf-8").splitlines()[0] == f"FROM mcr.microsoft.com/playwright/python@{digest}"
    assert "python:v1.49.1-noble" not in log
    assert "lab-playwright:1.49.1 python3 -c" in log
    assert "PLAYWRIGHT_DIGEST is not recorded" not in proc.stderr


@needs_shell
@pytest.mark.parametrize("pins", [{"AXE_SHA512": "abc123"}, {"PLAYWRIGHT_DIGEST": "latest"}])
def test_install_refuses_a_malformed_pin(tmp_path, docker_stub, pins):
    data = axe_tarball()
    proc = run_install(tmp_path, docker_stub, data, data, pins=pins)
    assert proc.returncode != 0
    assert next(iter(pins)) in proc.stderr
    assert not (tmp_path / "curl.log").exists()


def test_install_only_downloads_from_hosts_the_recipe_opens():
    install = (RECIPE / "tools" / "install.sh").read_text(encoding="utf-8")
    hosts = {urlsplit(url).hostname for url in re.findall(r"https?://[^\s\"']+", install)}
    assert hosts == {"registry.npmjs.org"}
    assert "registry.npmjs.org:443" in recipe().install_allow


# --- tools/check_pages.py, without a browser ----------------------------------


@pytest.fixture(scope="module")
def checker():
    spec = importlib.util.spec_from_file_location("qa_a11y_check_pages", RECIPE / "tools" / "check_pages.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_check_pages_runs_the_wcag_a_and_aa_tags_only(checker):
    assert checker.TAGS == ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"]
    assert checker.AXE_OPTIONS["runOnly"] == {"type": "tag", "values": checker.TAGS}


def test_check_pages_knows_when_a_redirect_left_the_target(checker):
    assert checker.same_site("http://localhost:8000/settings?x=1", "http://localhost:8000")
    assert not checker.same_site("http://localhost:9000/", "http://localhost:8000")
    assert not checker.same_site("https://example.com/", "http://localhost:8000")


def test_check_pages_refuses_a_bad_setup_before_starting_a_browser(checker, tmp_path, monkeypatch, capsys):
    pages = tmp_path / "pages.txt"
    pages.write_text("/\n", encoding="utf-8")
    monkeypatch.delenv("LAB_TARGET_URL", raising=False)
    assert checker.main([str(pages)]) == 2
    assert "LAB_TARGET_URL" in capsys.readouterr().err
    monkeypatch.setenv("LAB_TARGET_URL", "http://localhost:8000")
    assert checker.main([]) == 2
    monkeypatch.setattr(checker, "AXE_JS", tmp_path / "missing.js")
    assert checker.main([str(pages)]) == 2
    assert "missing.js" in capsys.readouterr().err
    axe = tmp_path / "axe.min.js"
    axe.write_text("/* axe */", encoding="utf-8")
    monkeypatch.setattr(checker, "AXE_JS", axe)
    pages.write_text("settings\n", encoding="utf-8")
    assert checker.main([str(pages)]) == 2
    assert "starting with '/'" in capsys.readouterr().err
