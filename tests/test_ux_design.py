"""Unit tests for recipes/ux/design-conformance/tools/design.py."""

import importlib.util
import json
from pathlib import Path

import pytest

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
