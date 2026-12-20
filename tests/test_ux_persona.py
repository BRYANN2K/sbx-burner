"""Unit tests for the ux category and recipes/ux/persona-walkthrough/tools/personas.py."""

import importlib.util
import json
from pathlib import Path

import pytest

from lab import recipe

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

