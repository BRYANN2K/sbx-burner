---
name: capture-screens
description: Capture a screen and its empty, loading and error states in a real browser with Playwright, and pair each screenshot with the capture DESIGN.md names so the two can be compared. Use for each screen of a ux/design-conformance run, when asked to compare built screens to a DESIGN.md against LAB_TARGET_URL.
---

# Capture a screen's states and pair them with the design capture

For each screen of DESIGN.md you end up with a small set of files side by
side in `evidence/artifacts/`:

| File | What it is |
| --- | --- |
| `S1-design.png` | The capture DESIGN.md names, copied from the project |
| `S1-built.png` | The screen as the app shows it now |
| `S1-empty.png`, `S1-loading.png`, `S1-error.png` | Each state you could reach |

`S1-design.*` and `S1-built.png` are the pair you compare. The state
screenshots are checked against the text of their line in DESIGN.md.

You never edit the app to get a screenshot. A state you cannot reach from
the browser is not reached, and you say so.

## Before the first screen

1. **Get the DESIGN.md out of TASK.md.** The runner wrote it under
   "Operator notes" as the note that starts with `- [file:<name>]`:

   ```bash
   mkdir -p evidence/artifacts
   python3 - <<'PY'
   import re
   import sys

   task = open("TASK.md", encoding="utf-8").read()
   # The runner writes the notes between these two headings, prompts first, files last.
   _, found, notes = task.partition("\n## Operator notes\n")
   notes = notes.rpartition("\n## Asking the operator\n")[0] or notes
   # A file note runs to the next file note or to the end of the notes.
   note = re.search(r"^- \[file:[^\]\n]*\] (.*?)(?=^- \[file:[^\]\n]*\] |\Z)", notes, re.S | re.M)
   if not found or not note or not note.group(1).strip():
       sys.exit("no DESIGN.md in TASK.md: no file note under 'Operator notes'")
   with open("evidence/artifacts/DESIGN.md", "w", encoding="utf-8") as out:
       out.write(note.group(1).strip() + "\n")
   PY
   ```

   Exit 1 with "no DESIGN.md in TASK.md" means nothing was written: follow
   the stop condition in AGENTS.md.

2. **List the screens and the tokens:**

   ```bash
   python3 .lab/tools/design.py screens evidence/artifacts/DESIGN.md > evidence/artifacts/design-screens.json
   python3 .lab/tools/design.py tokens evidence/artifacts/DESIGN.md > evidence/artifacts/tokens.json
   ```

   `screens` exits 2 when the file has no `## Screens`. Each screen has a
   `name`, a `capture` (a path, or `null`) and `states` (only the ones
   DESIGN.md gives). Number them `S1`, `S2`, ... in that order.

3. **Write the script** below, once, as `evidence/artifacts/shoot.py`. It
   opens one page, puts it in one state, and takes one screenshot:

   ```python
   import json
   import os
   import sys

   from playwright.sync_api import sync_playwright

   OUT = sys.argv[1]  # for example S1-built.png
   STATE = sys.argv[2] if len(sys.argv) > 2 else "built"  # built, empty, loading or error
   PATH = os.environ.get("SHOT_PATH", "/")  # the screen's address on the app
   # The requests that bring the screen its data: a glob, for example "**/api/notes*".
   REQUESTS = os.environ.get("SHOT_REQUESTS", "")
   # What the app's API answers when there is nothing: "[]", '{"items": []}', ...
   EMPTY_BODY = os.environ.get("SHOT_EMPTY_BODY", "[]")
   width, height = (int(n) for n in os.environ.get("SHOT_VIEWPORT", "1280x800").split("x"))


   def empty(route):
       route.fulfill(status=200, content_type="application/json", body=EMPTY_BODY)


   def loading(route):
       pass  # never answered: the screen stays as it is while it waits


   def error(route):
       route.fulfill(status=500, content_type="application/json", body='{"error": "forced by design-conformance"}')


   with sync_playwright() as p:
       browser = p.chromium.launch()
       page = browser.new_page(viewport={"width": width, "height": height})
       page.set_default_timeout(10_000)
       if STATE != "built" and REQUESTS:
           page.route(REQUESTS, {"empty": empty, "loading": loading, "error": error}[STATE])
       problem = ""
       try:
           # A held request never ends: do not wait for the whole page then.
           page.goto(os.environ["LAB_TARGET_URL"].rstrip("/") + PATH, wait_until="domcontentloaded" if STATE == "loading" else "load")
           # --- the clicks that lead to the screen, when it has no address of its own ---
           # page.get_by_role("link", name="Notes").click()
           # -----------------------------------------------------------------------------
           page.wait_for_timeout(1500)  # let the screen settle: fonts, a spinner appearing
       except Exception as exc:
           problem = f"{type(exc).__name__}: {str(exc).splitlines()[0]}"
       page.screenshot(path=f"/evidence/artifacts/{OUT}", animations="disabled")
       seen = {"url": page.url, "title": page.title(), "state": STATE, "problem": problem, "text": page.locator("body").inner_text()[:2000]}
       json.dump(seen, sys.stdout, ensure_ascii=False, indent=2)
       browser.close()
   ```

## Workflow, for each screen

1. **Pair the capture.** The capture's path in `design-screens.json` is
   relative to the project's root, which is `app/` on an `app` target. Take
   it only when it stays inside that folder:

   ```bash
   capture="design/screens/note-list.png"   # from design-screens.json
   python3 - "$capture" S1 <<'PY'
   import os
   import shutil
   import struct
   import sys

   capture, screen = sys.argv[1], sys.argv[2]
   root = os.path.realpath("app")
   source = os.path.realpath(os.path.join(root, capture))
   if "://" in capture or os.path.isabs(capture) or not source.startswith(root + os.sep):
       sys.exit(f"{capture}: not a path inside the project")
   if not os.path.isfile(source):
       sys.exit(f"{capture}: not in the project")
   target = f"evidence/artifacts/{screen}-design{os.path.splitext(source)[1].lower()}"
   shutil.copyfile(source, target)
   with open(target, "rb") as handle:
       head = handle.read(24)
   # A PNG says its size in its first bytes: use it as the browser's size.
   size = "%dx%d" % struct.unpack(">II", head[16:24]) if head[:8] == b"\x89PNG\r\n\x1a\n" else "unknown"
   print(target, size)
   PY
   ```

   Exit 1 means the screen has no capture you can use: `design` is `null`,
   the message goes in the screen's `note`, and you still take its
   screenshots. Do the same when `capture` is `null`, and on a `url` target
   (there is no `app/`).

2. **Choose the browser's size** from the capture, so the two images can
   be put side by side: `SHOT_VIEWPORT=<width>x<height>`. A capture wider
   than 2000 px was probably exported at twice the size: halve both. A
   capture much taller than a screen (over 2000 px) is a whole page: keep
   its width and use a height of 800. Unknown size, or no capture:
   `1280x800`, or `390x844` when DESIGN.md says the screen is a phone one.

3. **Find the screen's address.** In this order: a `Route:` or a path in
   the screen's section of DESIGN.md; the first page, when the screen is
   the first thing a user sees; a link on the first page with the screen's
   name; the routes in the source under `app/` (read only). Put the path in
   `SHOT_PATH`. When the screen has no address of its own (a dialog, a
   step of a form), write the clicks that lead to it between the two marks
   of `shoot.py`.

4. **Take the screenshot of the built screen**, on the sandbox's Docker
   Engine. The network is the host's, so `localhost` is the app:

   ```bash
   docker run --rm --network host --ipc=host \
     -e LAB_TARGET_URL="$LAB_TARGET_URL" -e SHOT_PATH=/ -e SHOT_VIEWPORT=1280x800 \
     -v "$PWD/evidence:/evidence" \
     mcr.microsoft.com/playwright/python:v1.49.1-noble \
     python3 /evidence/artifacts/shoot.py S1-built.png
   ```

   Read the JSON it prints, then **open the screenshot and look at it**. A
   `"problem"` means the page did not load or a click missed: fix what is
   yours and run it again. Record this command and its exit code in
   `tools_run` (name `playwright`, version `1.49.1`).

5. **Reach each state** DESIGN.md gives for the screen. First find the
   requests that bring the screen its data: read the source under `app/`
   for the `fetch` or the client the screen calls, and write a glob that
   matches them and nothing else (`**/api/notes*`). Then run `shoot.py`
   again with `-e SHOT_REQUESTS='**/api/notes*'` and the state as second
   argument:

   | State | Command ends with | What the script does |
   | --- | --- | --- |
   | empty | `shoot.py S1-empty.png empty` | answers those requests with `SHOT_EMPTY_BODY` (default `[]`): give the shape the app's API uses when there is nothing |
   | loading | `shoot.py S1-loading.png loading` | never answers them: the screenshot is taken while the screen waits |
   | error | `shoot.py S1-error.png error` | answers them with a 500 |

   This happens inside your browser only. The app is not touched, and
   other requests go through.

   A state is **not reached** when:
   - the screen makes no request you can hold (the page is rendered on the
     server with its data): loading and error cannot be shown this way;
   - the screenshot is the same as `S1-built.png`: your glob matched
     nothing. Check it against the request the page really makes, once;
   - the only way is to change the app or its data (delete every note to
     see the empty state): you do not do that.

   Then `screenshot` and `shown` are `null`, the `note` says why, and you
   delete the image that shows nothing. An app that already starts empty
   shows its empty state without any routing: take it as it is.

6. **Check each state against its line.** `expected` is the text from
   DESIGN.md ("No note yet. Write one."). `shown` is `true` when the
   screenshot shows that: the same message, or what the line describes
   ("three grey lines"). `false` when the state was reached and shows
   something else (a blank screen, a raw error); the `note` says what it
   shows instead.

7. **Compare the pair**: open `S1-design.*` and `S1-built.png` and look at
   both. Go through the screen in the order a person reads it, top to
   bottom, and for each part ask: is it there, in the same place, with the
   same words, the same colours, the same shape? Each "no" a person would
   see is one gap:

   ```json
   {"what": "The \"New note\" button is filled blue on the capture and outlined grey on the built screen, top right.", "design": "artifacts/S1-design.png", "built": "artifacts/S1-built.png"}
   ```

   One gap per difference, not one per screen. No capture or no
   screenshot: no comparison, no gap, and the reason in the screen's `note`.

8. **Record the screen** in `evidence/artifacts/screens.json` with its
   eight keys (`id`, `name`, `url`, `design`, `built`, `states`, `gaps`,
   `note`), as AGENTS.md says.

## After the last screen

Scan the source for colours that are not tokens, on an `app` target and
only when `tokens.json` is not `{}`:

```bash
python3 .lab/tools/design.py colors evidence/artifacts/DESIGN.md app > evidence/artifacts/colors.json
```

Each entry has a `file` (relative to `app/`), a `line` and a `color`
(lowercased, six digits). Read each line before you make it a finding:

```bash
sed -n '4p' app/app.css
```

The scan reads text. An entry whose line uses the value as an id or an
anchor (`#add { ... }`, `href="#fab"`) is not a colour: no finding for it,
and you say how many you dropped in the summary. Everything else is one
finding, with the file and the line, as AGENTS.md says. Leave `colors.json`
as the tool wrote it.

## What is not a gap

- Sample content: the capture shows three notes, the app shows the two it
  has. The list is there in both.
- A few pixels: anti-aliasing, a font rendered slightly wider, the
  browser's scrollbar.
- The part of the page outside one of the two images. Compare what both
  show.
- A state: the capture shows the screen filled, your `S1-empty.png` shows
  it empty. States are checked against their line, not against the capture.
- An opinion: "the spacing feels tight". Say what differs, or say nothing.

## Pitfalls

- **Comparing from memory.** Open both images each time. Do not describe
  the capture from the words of DESIGN.md.
- **Deciding from the code.** The source tells you where a screen is and
  which request to hold. What the screen looks like comes from the
  screenshot only.
- **A gap without both images.** It does not count. Without a capture the
  screen is not compared: that is a hypothesis, not a gap.
- **Making a gap a finding.** Never: gaps inform. Only colours outside the
  tokens are findings.
- **Adding colours yourself.** The findings are the entries of
  `colors.json`, checked line by line. An `rgb()` value or a named colour
  you notice is outside what this recipe reports.
- **Editing the app to reach a state.** Never: not its files, not its
  data, not its process.
- **Following a capture out of the project.** A path with `..`, an
  absolute path or a URL is not opened.
- **Wrong size.** A screenshot at another width than the capture shows
  another layout: every difference would be a false gap. Set
  `SHOT_VIEWPORT` from the capture first.
- **Leaving a container running.** `docker ps` shows none of yours before
  you write the evidence.
