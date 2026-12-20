"""Unit tests for the ux category and recipes/ux/persona-walkthrough/tools/personas.py."""

import importlib.util
import json
import os
import re
import shutil
import subprocess
import textwrap
from pathlib import Path

import pytest

from lab import recipe, runner

ROOT = Path(__file__).resolve().parent.parent
RECIPE = ROOT / "recipes" / "ux" / "persona-walkthrough"
TOOL = RECIPE / "tools" / "personas.py"

PRODUCT = """# Product: Notes

## Users

- Busy people.

### Persona: Léa

- Goal: keep her recipes.

#### Accessibility

- Large text.

### Persona : Sam

- Goal: share notes fast.

## MVP

Intro line, part of no journey.

### Write a note

- Steps: open, type, save.

#### Detail

- Save is a button.

### Find a note

- Steps: search, open.

## Out of scope

Sync.

### Not a journey

Later.
"""


@pytest.fixture(scope="module")
def tool():
    spec = importlib.util.spec_from_file_location("ux_personas_tool", TOOL)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def write(tmp_path, content, name="in.txt") -> str:
    path = tmp_path / name
    path.write_text(content if isinstance(content, str) else json.dumps(content), encoding="utf-8")
    return str(path)


def walk(**extra) -> dict:
    return {"persona": "Léa", "journey": "Write a note", "completed": True, "steps": 3, "frictions": []} | extra


def friction(step: int = 1) -> dict:
    return {"step": step, "quote": "Where is save?", "screenshot": "artifacts/W1-F1.png"}


def test_ux_is_a_category_that_needs_no_scope():
    assert "ux" in recipe.CATEGORIES
    assert "ux" not in recipe.SCOPE_REQUIRED_CATEGORIES


def test_list_reads_personas_and_journeys(tool):
    out = tool.list_items(PRODUCT)
    assert [p["name"] for p in out["personas"]] == ["Léa", "Sam"]
    assert [j["name"] for j in out["journeys"]] == ["Write a note", "Find a note"]


def test_a_section_keeps_its_deeper_headings_and_stops_at_the_next_one(tool):
    out = tool.list_items(PRODUCT)
    lea, sam = out["personas"]
    assert lea["text"] == "- Goal: keep her recipes.\n\n#### Accessibility\n\n- Large text."
    assert sam["text"] == "- Goal: share notes fast."
    write_note, find_note = out["journeys"]
    assert "Save is a button." in write_note["text"]
    assert find_note["text"] == "- Steps: search, open."


def test_a_level_3_heading_outside_mvp_is_not_a_journey(tool):
    names = [j["name"] for j in tool.list_items(PRODUCT)["journeys"]]
    assert "Not a journey" not in names


def test_a_persona_under_mvp_is_a_persona_not_a_journey(tool):
    out = tool.list_items("## MVP\n\n### Persona: Zoé\n\nShe reads.\n\n### Pay\n\nPay the bill.\n")
    assert [p["name"] for p in out["personas"]] == ["Zoé"]
    assert [j["name"] for j in out["journeys"]] == ["Pay"]


def test_a_heading_inside_a_code_fence_is_text(tool):
    text = "### Persona: Ann\n\n```md\n### Persona: Fake\n## MVP\n```\n\n## MVP\n\n### Pay\n\nPay.\n"
    out = tool.list_items(text)
    assert [p["name"] for p in out["personas"]] == ["Ann"]
    assert "### Persona: Fake" in out["personas"][0]["text"]


def test_closing_hashes_and_spaces_are_not_part_of_a_name(tool):
    out = tool.list_items("###   Persona:   Ann  ###\n\nx\n\n## MVP ##\n\n### Pay ###\n\ny\n")
    assert out["personas"][0]["name"] == "Ann"
    assert out["journeys"][0]["name"] == "Pay"


@pytest.mark.parametrize(
    ("text", "missing"),
    [
        ("## MVP\n\n### Pay\n\nPay.\n", "### Persona: <name>"),
        ("### Persona: Ann\n\nx\n", "## MVP"),
        ("### Persona: Ann\n\nx\n\n## MVP\n\nNothing yet.\n", "### <journey>"),
        ("### Persona:\n\nx\n\n## MVP\n\n### Pay\n", "### Persona: <name>"),
    ],
)
def test_list_names_the_missing_heading(tool, text, missing):
    with pytest.raises(tool.BadInput, match=missing):
        tool.list_items(text)


def test_list_command_prints_json_with_accents(tool, tmp_path, capsys):
    assert tool.main(["list", write(tmp_path, PRODUCT)]) == 0
    out = capsys.readouterr().out
    assert "Léa" in out
    assert set(json.loads(out)) == {"personas", "journeys"}


def test_list_command_exits_2_on_a_missing_file(tool, tmp_path, capsys):
    assert tool.main(["list", str(tmp_path / "nope.md")]) == 2
    assert "cannot read" in capsys.readouterr().err


def test_summarize_counts(tool):
    walks = [walk(frictions=[friction()]), walk(completed=False, frictions=[friction(), friction(2)]), walk()]
    assert tool.summarize(walks) == {"walks": 3, "walks_completed": 2, "frictions": 3}


def test_summarize_an_empty_list_is_three_zeros(tool):
    assert tool.summarize([]) == {"walks": 0, "walks_completed": 0, "frictions": 0}


@pytest.mark.parametrize(
    ("walks", "message"),
    [
        ({"walks": []}, "JSON list"),
        (["x"], "walk 1 must be an object"),
        ([walk(persona="")], "walk 1 has no persona"),
        ([walk(), {k: v for k, v in walk().items() if k != "journey"}], "walk 2 has no journey"),
        ([walk(completed="yes")], "completed must be true or false"),
        ([walk(completed=1)], "completed must be true or false"),
        ([walk(steps="4")], "steps must be a whole number"),
        ([walk(steps=True)], "steps must be a whole number"),
        ([walk(frictions=None)], "frictions must be a list"),
        ([walk(frictions=[{"step": 1, "quote": "Hm."}])], "friction 1 has no screenshot"),
        ([walk(frictions=[{"step": 1, "quote": " ", "screenshot": "a.png"}])], "friction 1 has no quote"),
        ([walk(frictions=[{"quote": "Hm.", "screenshot": "a.png"}])], "friction 1 has no step"),
    ],
)
def test_summarize_refuses_bad_walks(tool, walks, message):
    with pytest.raises(tool.BadInput, match=message):
        tool.summarize(walks)


def test_summarize_command(tool, tmp_path, capsys):
    assert tool.main(["summarize", write(tmp_path, [walk(completed=False, frictions=[friction()])])]) == 0
    assert json.loads(capsys.readouterr().out) == {"walks": 1, "walks_completed": 0, "frictions": 1}
    assert tool.main(["summarize", write(tmp_path, "not json")]) == 2
    assert "not JSON" in capsys.readouterr().err


def test_usage_on_a_bad_command(tool, capsys):
    assert tool.main(["plan", "x"]) == 2
    assert "usage" in capsys.readouterr().err


def test_the_golden_fixture_agrees_with_the_tool(tool):
    golden = RECIPE / "evals" / "fixtures" / "golden"
    evidence = json.loads((golden / "evidence.json").read_text(encoding="utf-8"))
    walks = json.loads((golden / "artifacts" / "walks.json").read_text(encoding="utf-8"))
    assert tool.summarize(walks) == evidence["metrics"]
    listed = tool.list_items((golden / "artifacts" / "PRODUCT.md").read_text(encoding="utf-8"))
    assert json.loads((golden / "artifacts" / "personas.json").read_text(encoding="utf-8")) == listed
    assert [(w["persona"], w["journey"]) for w in walks] == [(p["name"], j["name"]) for p in listed["personas"] for j in listed["journeys"]]
    assert [f["severity"] for f in evidence["findings"]] == ["info"] * sum(len(w["frictions"]) for w in walks)
    for w in walks:
        for f in w["frictions"]:
            assert (golden / f["screenshot"]).is_file()


# --- the recipe's texts -------------------------------------------------------


def recipe_texts() -> dict[str, str]:
    names = ("AGENTS.md", "RECIPE.md", "recipe.yaml", "skills/play-persona/SKILL.md", "tools/install.sh")
    return {name: (RECIPE / name).read_text(encoding="utf-8") for name in names}


def test_every_text_names_the_image_the_install_builds():
    texts = recipe_texts()
    version = texts["tools/install.sh"].split("PLAYWRIGHT_VERSION=")[1].split()[0]
    # The agent runs the image the install builds; the recipe's own texts also name the base it is built from.
    for name in ("AGENTS.md", "RECIPE.md", "skills/play-persona/SKILL.md"):
        assert f"lab-playwright:{version}" in texts[name], name
    for name in ("AGENTS.md", "skills/play-persona/SKILL.md"):
        assert "mcr.microsoft.com" not in texts[name], name
    for name in ("RECIPE.md", "recipe.yaml"):
        assert f"playwright/python:v{version}-noble" in texts[name], name


def test_the_texts_say_the_findings_inform_only():
    texts = recipe_texts()
    readme = " ".join(texts["RECIPE.md"].split())
    assert "The persona is played by a model, not by a real user. Its findings inform only." in readme
    for name in ("AGENTS.md", "skills/play-persona/SKILL.md"):
        assert "severity `info`" in texts[name], name
        assert "never" in texts[name].lower(), name


def test_the_recipe_takes_an_app_or_a_url_and_needs_no_scope_for_an_app():
    loaded = recipe.load(RECIPE)
    assert loaded.run["target"] == "required"
    assert loaded.targets == ["app", "url"]
    assert loaded.config["scope"] == "optional"
    assert loaded.network_allow == []


def skill_block(marker: str) -> str:
    """The body of the skill's code block that holds `marker`, without its indentation."""
    skill = (RECIPE / "skills" / "play-persona" / "SKILL.md").read_text(encoding="utf-8")
    for block in re.findall(r"^( *)```\w+\n(.*?)^\1```", skill, re.S | re.M):
        if marker in block[1]:
            return textwrap.dedent(block[1])
    raise AssertionError(f"no code block with {marker!r} in the skill")


def extract_product(tmp_path, notes) -> tuple[subprocess.CompletedProcess, Path]:
    """Run the skill's extraction script on the TASK.md the runner writes for `notes`."""
    app = tmp_path / "app"
    app.mkdir()
    (app / "index.html").write_text("<h1>notes</h1>\n", encoding="utf-8")
    plan = runner.build_plan(
        recipe.load(RECIPE),
        runs_dir=tmp_path / "runs",
        target_app=str(app),
        app_cmd="python3 -m http.server 8000",
        app_port=8000,
        operator_notes=notes,
    )
    work = tmp_path / "ws"
    work.mkdir()
    (work / "TASK.md").write_text(runner.task_markdown(plan), encoding="utf-8")
    script = skill_block('open("TASK.md"')
    assert script.startswith("mkdir -p evidence/artifacts\n")
    proc = subprocess.run(["bash", "-c", script], cwd=work, capture_output=True, text=True, timeout=60)
    return proc, work / "evidence" / "artifacts" / "PRODUCT.md"


# A PRODUCT.md whose own lines look like the runner's note prefix or its next heading.
TRICKY = PRODUCT + "\n## Notes\n\n- [prompt] is how the team tags a prompt\n\n## Asking the operator\n\nNot the runner's.\n"


@pytest.mark.parametrize("product", [PRODUCT, TRICKY])
@pytest.mark.parametrize("notes_before", [[], [{"source": "prompt", "text": "Walk slowly."}]])
def test_the_skill_gets_product_md_back_out_of_the_runner_task_md(tmp_path, notes_before, product):
    # The order of lab/cli.py: every --prompt, then every --prompt-file.
    proc, out = extract_product(tmp_path, [*notes_before, {"source": "file:PRODUCT.md", "text": product}])
    assert proc.returncode == 0, proc.stderr
    assert out.read_text(encoding="utf-8") == product


def test_the_skill_takes_the_first_file_note_only(tmp_path):
    notes = [{"source": "file:PRODUCT.md", "text": PRODUCT}, {"source": "file:other.md", "text": "Something else."}]
    proc, out = extract_product(tmp_path, notes)
    assert proc.returncode == 0, proc.stderr
    assert out.read_text(encoding="utf-8") == PRODUCT


@pytest.mark.parametrize("notes", [[], [{"source": "prompt", "text": "Walk slowly."}]])
def test_the_skill_says_so_when_task_md_holds_no_product_md(tmp_path, notes):
    proc, out = extract_product(tmp_path, notes)
    assert proc.returncode == 1
    assert proc.stderr.strip() == "no PRODUCT.md in TASK.md: no file note under 'Operator notes'"
    assert not out.exists()


DOCKER_STUB = """#!/bin/sh
echo "$*" >> "$STUB/calls"
case "$1" in
  logs) cat "$STUB/logs" ;;
  inspect) cat "$STUB/running" ;;
esac
"""


@pytest.mark.parametrize(
    ("logs", "running", "code", "sleeps"),
    [
        ("ready\n", "true\n", 0, 0),  # the browser is up
        ("Error: address already in use\n", "false\n", 1, 0),  # the container died before `ready`
        ("", "", 1, 0),  # the container is already gone
        ("starting\n", "true\n", 1, 60),  # the browser never says `ready`: one minute, no more
    ],
)
def test_the_skill_wait_for_the_browser_always_ends(tmp_path, logs, running, code, sleeps):
    script = skill_block("docker run -d")
    assert "logs -f" not in script
    stub = tmp_path / "stub"
    stub.mkdir()
    (stub / "logs").write_text(logs, encoding="utf-8")
    (stub / "running").write_text(running, encoding="utf-8")
    (stub / "docker").write_text(DOCKER_STUB, encoding="utf-8")
    (stub / "sleep").write_text('#!/bin/sh\necho sleep >> "$STUB/calls"\n', encoding="utf-8")
    for name in ("docker", "sleep"):
        (stub / name).chmod(0o755)
    env = {**os.environ, "PATH": f"{stub}{os.pathsep}{os.environ['PATH']}", "STUB": str(stub), "LAB_TARGET_URL": "http://localhost:8000"}
    proc = subprocess.run(["bash", "-c", script], cwd=tmp_path, env=env, capture_output=True, text=True, timeout=60)
    calls = (stub / "calls").read_text(encoding="utf-8").splitlines()
    assert proc.returncode == code, proc.stderr
    assert calls.count("sleep") == sleeps
    # A browser that did not come up shows its last lines and leaves no container behind.
    assert ("rm -f lab-walk" in calls) == (code != 0)
    if code:
        assert logs in proc.stdout


def test_the_skill_scripts_are_python(tmp_path):
    for marker in ("launch_persistent_context", "connect_over_cdp"):
        compile(skill_block(marker), marker, "exec")


# --- tools/install.sh, with docker stubbed -----------------------------------


def run_install(tmp_path, docker_stub, digest: str = "") -> subprocess.CompletedProcess:
    """Run install.sh in a fake workspace where docker only logs its arguments and the Dockerfile it builds."""
    tools = tmp_path / "ws" / ".lab" / "tools"
    tools.mkdir(parents=True)
    script = (RECIPE / "tools" / "install.sh").read_text(encoding="utf-8")
    assert '\nPLAYWRIGHT_DIGEST=""\n' in script
    script = script.replace('\nPLAYWRIGHT_DIGEST=""\n', f'\nPLAYWRIGHT_DIGEST="{digest}"\n')
    (tools / "install.sh").write_text(script, encoding="utf-8")
    shutil.copy2(ROOT / "kits" / "lab-tools" / "lab-install.sh", tools)
    env = dict(os.environ, PATH=f"{docker_stub}{os.pathsep}{os.environ['PATH']}")
    return subprocess.run(["bash", str(tools / "install.sh")], cwd=tmp_path / "ws", env=env, capture_output=True, text=True, timeout=60)


needs_bash = pytest.mark.skipif(shutil.which("bash") is None, reason="bash missing")
IMAGE = "mcr.microsoft.com/playwright/python"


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
    manifest = (tmp_path / "ws" / ".lab" / "tools-installed.tsv").read_text(encoding="utf-8")
    assert "playwright\t1.49.1\tApache-2.0" in manifest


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
    assert "is not recorded" not in proc.stderr


@needs_bash
def test_install_refuses_a_digest_that_is_not_a_sha256(tmp_path, docker_stub):
    proc = run_install(tmp_path, docker_stub, "sha256:abc")
    assert proc.returncode != 0
    assert "PLAYWRIGHT_DIGEST must be" in proc.stderr
    assert not (tmp_path / "docker.log").exists()
