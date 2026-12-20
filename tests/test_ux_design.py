"""Unit tests for recipes/ux/design-conformance: tools/design.py, the golden fixture and the recipe's texts."""

import importlib.util
import json
import os
import re
import shlex
import shutil
import subprocess
import textwrap
from pathlib import Path

import pytest

from lab import recipe, runner

ROOT = Path(__file__).resolve().parent.parent
RECIPE = ROOT / "recipes" / "ux" / "design-conformance"
TOOL = RECIPE / "tools" / "design.py"

DESIGN = """---
# The normative tokens.
colors:
  primary: "#1A73E8"
  text:
    primary: '#222'
    muted: "#6B7280"  # grey
  surface: "#ffffff"
  overlay: rgba(0, 0, 0, 0.4)
  brand: {accent: "#F60", dark: "#0b0b0b"}
typography:
  body:
    color: "#abcdef"
spacing: {}
---

# Design: Notes

## Overview

### Not a screen

![Logo](design/logo.png)

## Screens

Intro, part of no screen.

### Note list

Some words first.

![Note list](design/screens/note-list.png "The list")
![Second](design/screens/other.png)

- Purpose: see the notes.
- Empty: No note yet. Write one.
- Loading: three grey lines.
- Error: Could not load. Retry.

#### Detail

- Error: not this one, the first line wins.

### Editor

- Purpose: write.
- **Empty:** a blank page.

```md
### Not a screen either
- Loading: inside a fence.
```

## Voice and tone

### Plain

- Empty: not a state.
"""


@pytest.fixture(scope="module")
def tool():
    spec = importlib.util.spec_from_file_location("ux_design_tool", TOOL)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def put(folder: Path, name: str, content: str) -> Path:
    path = folder / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return path


# --- screens -------------------------------------------------------------------


def test_screens_are_the_level_3_headings_under_screens(tool):
    assert [s["name"] for s in tool.screens(DESIGN)] == ["Note list", "Editor"]


def test_a_screen_has_its_first_capture_and_its_states(tool):
    note_list, editor = tool.screens(DESIGN)
    assert note_list["capture"] == "design/screens/note-list.png"
    assert note_list["states"] == {"empty": "No note yet. Write one.", "loading": "three grey lines.", "error": "Could not load. Retry."}
    assert editor == {"name": "Editor", "capture": None, "states": {"empty": "a blank page."}}


@pytest.mark.parametrize(
    ("image", "path"),
    [
        ("![x](a/b.png)", "a/b.png"),
        ("![](<a b/c.png>)", "a b/c.png"),
        ("![x]( a.webp 'title' )", "a.webp"),
        ('<img alt="x" src="shots/a.png">', "shots/a.png"),
        ("[a link](a.png)", None),
    ],
)
def test_capture_forms(tool, image, path):
    assert tool.screens(f"## Screens\n\n### One\n\n{image}\n")[0]["capture"] == path


def test_state_lines_ignore_case_and_an_empty_one_is_absent(tool):
    text = "## Screens\n\n### One\n\n* empty: nothing\n- Loading:\n+ ERROR : broken\n"
    assert tool.screens(text)[0]["states"] == {"empty": "nothing", "error": "broken"}


def test_screens_heading_with_no_screen_is_an_empty_list(tool):
    assert tool.screens("# D\n\n## Screens\n\nSoon.\n") == []


@pytest.mark.parametrize("text", ["# Design\n", "### Screens\n", "---\n# ## Screens\n---\n\n# D\n", "```\n## Screens\n```\n"])
def test_screens_refuses_a_file_without_the_heading(tool, text):
    with pytest.raises(tool.BadInput, match="## Screens"):
        tool.screens(text)


def test_a_frontmatter_comment_is_not_a_heading(tool):
    text = "---\n## Screens\n### Fake\n---\n\n## Screens\n\n### Real\n"
    assert [s["name"] for s in tool.screens(text)] == ["Real"]


# --- tokens --------------------------------------------------------------------


def test_tokens_are_the_hex_colours_flattened_and_normalised(tool):
    assert tool.tokens(DESIGN) == {
        "primary": "#1a73e8",
        "text.primary": "#222222",
        "text.muted": "#6b7280",
        "surface": "#ffffff",
        "brand.accent": "#ff6600",
        "brand.dark": "#0b0b0b",
    }


@pytest.mark.parametrize(
    "text",
    [
        "# Design\n",
        "",
        "---\ntypography: {}\n---\n",
        "---\ncolors: {}\n---\n",
        "---\ncolors:\n---\n",
        '---\ncolors: "#fff"\n---\n',
        '---\ncolors:\n  a: "#fff"\n',
    ],
)
def test_tokens_without_colours_or_frontmatter_is_empty(tool, text):
    assert tool.tokens(text) == {}


def test_tokens_take_an_unquoted_hex_and_stop_at_the_next_key(tool):
    text = '---\ncolors:\n  a: #ABC\n  b:\n    c: "#000000"\n    d: #12345\nrounded:\n  e: "#111"\n---\n'
    assert tool.tokens(text) == {"a": "#aabbcc", "b.c": "#000000"}


def test_tokens_read_crlf_and_a_bom(tool):
    assert tool.tokens('\ufeff---\r\ncolors:\r\n  "a": "#FFF"\r\n---\r\n') == {"a": "#ffffff"}


# --- colors --------------------------------------------------------------------


def test_colors_reports_what_is_not_a_token_with_file_and_line(tool, tmp_path):
    put(tmp_path, "app.css", "body { color: #222; }\n.btn {\n  background: #1A73E8;\n  border: 1px solid #ff0000;\n}\n")
    put(tmp_path, "src/Card.tsx", "const c = '#FFF';\nconst d = '#123456';\n")
    found = tool.colors(tool.tokens(DESIGN), tmp_path)
    assert found == [{"file": "app.css", "line": 4, "color": "#ff0000"}, {"file": "src/Card.tsx", "line": 2, "color": "#123456"}]


def test_colors_skips_folders_and_other_extensions(tool, tmp_path):
    for name in (
        "node_modules/x/a.css",
        "dist/a.css",
        "build/a.css",
        ".cache/a.css",
        "src/.hidden/a.css",
        "notes.txt",
        "README.md",
        "a.py",
    ):
        put(tmp_path, name, "a { color: #abcdef; }\n")
    for name in ("a.scss", "a.html", "a.js", "a.jsx", "a.ts", "a.vue", "a.svelte", "deep/builder/A.CSS"):
        put(tmp_path, name, "x #abcdef\n")
    assert sorted(x["file"] for x in tool.colors({}, tmp_path)) == sorted(
        ["a.scss", "a.html", "a.js", "a.jsx", "a.ts", "a.vue", "a.svelte", "deep/builder/A.CSS"]
    )


def test_colors_reads_only_3_and_6_digit_hex(tool, tmp_path):
    lines = [
        "a { color: #ff000080; }",  # 8 digits: not read
        "a { color: #fffa; }",  # 4 digits: not read
        "&#123; &#xabc; page#abc",  # entities and a fragment glued to a word
        "#abc-title { }",  # an id that goes on
        "a{color:#ABC;background:#abc}",  # the same colour twice on a line: once
        "b{color:#010203;border-color:#040506}",
    ]
    put(tmp_path, "a.css", "\n".join(lines) + "\n")
    found = [(x["line"], x["color"]) for x in tool.colors({}, tmp_path)]
    assert found == [(5, "#aabbcc"), (6, "#010203"), (6, "#040506")]


def test_colors_survives_a_file_that_is_not_utf8(tool, tmp_path):
    (tmp_path / "a.css").write_bytes(b"\xff\xfe a { color: #BADA55 }\n")
    assert tool.colors({}, tmp_path) == [{"file": "a.css", "line": 1, "color": "#bada55"}]


# --- the command line ----------------------------------------------------------


def test_commands_print_json(tool, tmp_path, capsys):
    design = str(put(tmp_path, "DESIGN.md", DESIGN))
    put(tmp_path, "src/a.css", "a { color: #000; }\n")
    assert tool.main(["screens", design]) == 0
    assert [s["name"] for s in json.loads(capsys.readouterr().out)] == ["Note list", "Editor"]
    assert tool.main(["tokens", design]) == 0
    assert json.loads(capsys.readouterr().out)["primary"] == "#1a73e8"
    assert tool.main(["colors", design, str(tmp_path / "src")]) == 0
    assert json.loads(capsys.readouterr().out) == [{"file": "a.css", "line": 1, "color": "#000000"}]


@pytest.mark.parametrize(
    ("argv", "message"),
    [
        (["screens"], "usage"),
        (["plan", "x"], "usage"),
        (["colors", "DESIGN.md"], "usage"),
        (["tokens", "nope.md"], "cannot read"),
        (["screens", "nope.md"], "cannot read"),
        (["colors", "nope.md", "."], "cannot read"),
    ],
)
def test_bad_calls_exit_2_with_a_message(tool, tmp_path, capsys, monkeypatch, argv, message):
    monkeypatch.chdir(tmp_path)
    assert tool.main(argv) == 2
    assert message in capsys.readouterr().err


def test_colors_exits_2_when_the_source_is_not_a_folder(tool, tmp_path, capsys):
    design = str(put(tmp_path, "DESIGN.md", DESIGN))
    assert tool.main(["colors", design, str(tmp_path / "nope")]) == 2
    assert "not a folder" in capsys.readouterr().err


# --- the golden fixture --------------------------------------------------------

GOLDEN = RECIPE / "evals" / "fixtures" / "golden"


def golden(name: str):
    return json.loads((GOLDEN / "artifacts" / name).read_text(encoding="utf-8"))


def test_the_golden_fixture_agrees_with_the_tool(tool):
    design = (GOLDEN / "artifacts" / "DESIGN.md").read_text(encoding="utf-8")
    assert golden("design-screens.json") == tool.screens(design)
    assert golden("tokens.json") == tool.tokens(design)
    listed, recorded = golden("design-screens.json"), golden("screens.json")
    assert [s["name"] for s in recorded] == [s["name"] for s in listed]
    assert [s["id"] for s in recorded] == [f"S{n}" for n in range(1, len(listed) + 1)]
    for screen, source in zip(recorded, listed, strict=True):
        assert set(screen) == {"id", "name", "url", "design", "built", "states", "gaps", "note"}
        assert {key: state["expected"] for key, state in screen["states"].items()} == source["states"]
        for state in screen["states"].values():
            assert set(state) == {"expected", "screenshot", "shown", "note"}
        for gap in screen["gaps"]:
            assert set(gap) == {"what", "design", "built"}
            assert (gap["design"], gap["built"]) == (screen["design"], screen["built"])
        images = [screen["design"], screen["built"], *(state["screenshot"] for state in screen["states"].values())]
        for image in filter(None, images):
            assert (GOLDEN / image).is_file(), image


def test_the_golden_evidence_counts_what_its_artifacts_hold():
    evidence = json.loads((GOLDEN / "evidence.json").read_text(encoding="utf-8"))
    recorded, off_token = golden("screens.json"), golden("colors.json")
    assert evidence["metrics"] == {
        "screens": len(recorded),
        "screens_compared": sum(1 for s in recorded if s["design"] and s["built"]),
        "gaps": sum(len(s["gaps"]) for s in recorded),
        "off_token_colors": len(off_token),
    }
    # One finding per colour outside the tokens, with its file and line; a gap is never one.
    assert [(f["id"], f["severity"], f["rule"], f["location"], f["target"]) for f in evidence["findings"]] == [
        (f"UX-C{n}", "low", c["color"], f"{c['file']}:{c['line']}", f"app/{c['file']}") for n, c in enumerate(off_token, start=1)
    ]
    listed = {a["path"] for a in evidence["artifacts"]}
    assert {"artifacts/screens.json", "artifacts/colors.json", "artifacts/tokens.json", "artifacts/DESIGN.md"} <= listed
    for path in listed:
        assert (GOLDEN / path).is_file(), path


# --- the recipe's texts --------------------------------------------------------

SKILL = "skills/capture-screens/SKILL.md"


def recipe_texts() -> dict[str, str]:
    names = ("AGENTS.md", "RECIPE.md", "recipe.yaml", SKILL, "tools/install.sh")
    return {name: (RECIPE / name).read_text(encoding="utf-8") for name in names}


def test_every_text_names_the_image_the_install_builds():
    texts = recipe_texts()
    version = texts["tools/install.sh"].split("PLAYWRIGHT_VERSION=")[1].split()[0]
    # The agent runs the image the install builds; the recipe's own texts also name the base it is built from.
    for name in ("AGENTS.md", "RECIPE.md", SKILL):
        assert f"lab-playwright:{version}" in texts[name], name
    for name in ("AGENTS.md", SKILL):
        assert "mcr.microsoft.com" not in texts[name], name
    for name in ("RECIPE.md", "recipe.yaml"):
        assert f"playwright/python:v{version}-noble" in texts[name], name


def test_the_texts_say_a_gap_informs_and_a_colour_is_a_finding():
    texts = recipe_texts()
    readme = " ".join(texts["RECIPE.md"].split())
    assert "A visual gap informs. A colour outside the tokens is a finding." in readme
    assert "rgb()" in readme  # what the hex scan misses is stated
    agents = " ".join(texts["AGENTS.md"].split())
    assert "A visual gap informs." in agents
    assert "A colour outside the tokens is a finding." in agents
    for name in ("AGENTS.md", SKILL):
        assert "never edit" in " ".join(texts[name].lower().split()), name
        for command in ("design.py screens", "design.py tokens", "design.py colors"):
            assert command in texts[name], (name, command)


def test_the_recipe_takes_an_app_or_a_url_and_needs_no_scope_for_an_app():
    loaded = recipe.load(RECIPE)
    assert loaded.run["target"] == "required"
    assert loaded.targets == ["app", "url"]
    assert loaded.config["scope"] == "optional"
    assert loaded.network_allow == []


def skill_block(marker: str) -> str:
    """The body of the skill's code block that holds `marker`, without its indentation."""
    skill = (RECIPE / SKILL).read_text(encoding="utf-8")
    for block in re.findall(r"^( *)```\w+\n(.*?)^\1```", skill, re.S | re.M):
        if marker in block[1]:
            return textwrap.dedent(block[1])
    raise AssertionError(f"no code block with {marker!r} in the skill")


def extract_design(tmp_path, notes) -> tuple[subprocess.CompletedProcess, Path]:
    """Run the skill's extraction script on the TASK.md the runner writes for `notes`."""
    app = tmp_path / "app"
    put(app, "index.html", "<h1>notes</h1>\n")
    plan = runner.build_plan(
        recipe.load(RECIPE),
        runs_dir=tmp_path / "runs",
        target_app=str(app),
        app_cmd="python3 -m http.server 8000",
        app_port=8000,
        operator_notes=notes,
    )
    work = tmp_path / "ws"
    put(work, "TASK.md", runner.task_markdown(plan))
    script = skill_block('open("TASK.md"')
    assert script.startswith("mkdir -p evidence/artifacts\n")
    proc = subprocess.run(["bash", "-c", script], cwd=work, capture_output=True, text=True, timeout=60)
    return proc, work / "evidence" / "artifacts" / "DESIGN.md"


@pytest.mark.parametrize("notes_before", [[], [{"source": "prompt", "text": "Only the list."}]])
def test_the_skill_gets_design_md_back_out_of_the_runner_task_md(tool, tmp_path, notes_before):
    proc, out = extract_design(tmp_path, [*notes_before, {"source": "file:DESIGN.md", "text": DESIGN}])
    assert proc.returncode == 0, proc.stderr
    assert out.read_text(encoding="utf-8") == DESIGN
    # The frontmatter survives the trip: the tokens are read from the copy.
    assert tool.tokens(out.read_text(encoding="utf-8"))["primary"] == "#1a73e8"


def test_the_skill_says_so_when_task_md_holds_no_design_md(tmp_path):
    proc, out = extract_design(tmp_path, [{"source": "prompt", "text": "Only the list."}])
    assert proc.returncode == 1
    assert proc.stderr.strip() == "no DESIGN.md in TASK.md: no file note under 'Operator notes'"
    assert not out.exists()


def pair(tmp_path, capture: str) -> subprocess.CompletedProcess:
    """Run the skill's pairing script for `capture`, in a workspace with an app/ folder."""
    script = skill_block("shutil.copyfile").replace('capture="design/screens/note-list.png"', f"capture={shlex.quote(capture)}")
    assert shlex.quote(capture) in script
    (tmp_path / "evidence" / "artifacts").mkdir(parents=True, exist_ok=True)
    return subprocess.run(["bash", "-c", script], cwd=tmp_path, capture_output=True, text=True, timeout=60)


def test_the_skill_pairs_a_capture_and_reads_its_size(tmp_path):
    shot = tmp_path / "app" / "design" / "screens" / "note-list.png"
    shot.parent.mkdir(parents=True)
    shot.write_bytes((GOLDEN / "artifacts" / "S1-design.png").read_bytes())
    proc = pair(tmp_path, "design/screens/note-list.png")
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.split() == ["evidence/artifacts/S1-design.png", "320x200"]
    assert (tmp_path / "evidence" / "artifacts" / "S1-design.png").read_bytes() == shot.read_bytes()


@pytest.mark.parametrize(
    ("capture", "message"),
    [
        ("../secret.png", "not a path inside the project"),
        ("design/../../secret.png", "not a path inside the project"),
        ("/etc/hostname", "not a path inside the project"),
        ("https://example.com/a.png", "not a path inside the project"),
        ("link.png", "not a path inside the project"),
        ("design/missing.png", "not in the project"),
    ],
)
def test_the_skill_never_takes_a_capture_from_outside_the_project(tmp_path, capture, message):
    (tmp_path / "app" / "design").mkdir(parents=True)
    (tmp_path / "secret.png").write_bytes(b"secret")
    (tmp_path / "app" / "link.png").symlink_to(tmp_path / "secret.png")
    proc = pair(tmp_path, capture)
    assert proc.returncode == 1
    assert message in proc.stderr
    assert list((tmp_path / "evidence" / "artifacts").iterdir()) == []


def test_the_skill_script_is_python_and_is_the_one_in_the_fixture():
    script = skill_block("sync_playwright")
    compile(script, "shoot.py", "exec")
    assert (GOLDEN / "artifacts" / "shoot.py").read_text(encoding="utf-8") == script
    # Holding and failing requests happens in the browser, and the screenshot is always taken.
    for needle in ("page.route(", "route.fulfill(status=500", "page.screenshot("):
        assert needle in script


# --- tools/install.sh, with docker stubbed -------------------------------------

needs_bash = pytest.mark.skipif(shutil.which("bash") is None, reason="bash missing")
IMAGE = "mcr.microsoft.com/playwright/python"


def run_install(tmp_path, docker_stub, digest: str = "") -> subprocess.CompletedProcess:
    """Run install.sh in a fake workspace where docker only logs its arguments and the Dockerfile it builds."""
    tools = tmp_path / "ws" / ".lab" / "tools"
    tools.mkdir(parents=True)
    script = (RECIPE / "tools" / "install.sh").read_text(encoding="utf-8")
    assert '\nPLAYWRIGHT_DIGEST=""\n' in script
    put(tools, "install.sh", script.replace('\nPLAYWRIGHT_DIGEST=""\n', f'\nPLAYWRIGHT_DIGEST="{digest}"\n'))
    shutil.copy2(ROOT / "kits" / "lab-tools" / "lab-install.sh", tools)
    env = dict(os.environ, PATH=f"{docker_stub}{os.pathsep}{os.environ['PATH']}")
    return subprocess.run(["bash", str(tools / "install.sh")], cwd=tmp_path / "ws", env=env, capture_output=True, text=True, timeout=60)


@needs_bash
def test_install_builds_from_the_tag_and_says_the_digest_is_not_recorded(tmp_path, docker_stub):
    proc = run_install(tmp_path, docker_stub)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    log = (tmp_path / "docker.log").read_text(encoding="utf-8")
    assert f"pull --quiet {IMAGE}:v1.49.1-noble" in log
    assert 'image inspect --format {{.Id}} {{join .RepoDigests " "}}' in log
    # The agent's image is built from it, with the package, and Chromium is tried in that image.
    assert "build --tag lab-playwright:1.49.1 -" in log
    assert (tmp_path / "Dockerfile").read_text(encoding="utf-8") == (
        f"FROM {IMAGE}:v1.49.1-noble\nRUN pip install --no-cache-dir --break-system-packages playwright==1.49.1\n"
    )
    runs = [line for line in log.splitlines() if line.startswith("run ")]
    assert len(runs) == 1 and "lab-playwright:1.49.1 python3 -c" in runs[0]
    assert "PLAYWRIGHT_DIGEST is not recorded: the image is pinned by tag only" in proc.stderr
    assert "playwright\t1.49.1\tApache-2.0" in (tmp_path / "ws" / ".lab" / "tools-installed.tsv").read_text(encoding="utf-8")


@needs_bash
def test_install_builds_from_a_recorded_digest_and_not_from_the_tag(tmp_path, docker_stub):
    digest = "sha256:" + "ab" * 32
    proc = run_install(tmp_path, docker_stub, digest)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    log = (tmp_path / "docker.log").read_text(encoding="utf-8").splitlines()
    assert f"pull --quiet {IMAGE}@{digest}" in log
    # The agent's image is built from the verified content, never from the tag.
    assert (tmp_path / "Dockerfile").read_text(encoding="utf-8").splitlines()[0] == f"FROM {IMAGE}@{digest}"
    assert not any("python:v1.49.1-noble" in line for line in log)
    assert any("lab-playwright:1.49.1 python3 -c" in line for line in log)
