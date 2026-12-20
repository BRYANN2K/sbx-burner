---
name: play-persona
description: Play one persona on one journey in a real browser with Playwright, one step at a time, keeping to what the persona knows and can do, and record each friction with its step, a quote and a screenshot. Use for each walk of a ux/persona-walkthrough run, when asked to walk a journey as a persona against LAB_TARGET_URL.
---

# Play one persona on one journey

A walk is one persona trying one journey. You are not testing whether the
app works: you are finding out whether *this person* gets to the end, and
where she stumbles. You look at the screen as she would, decide the one
thing she would do next, do it, and look again.

You are a model playing a persona. Everything you report informs a human;
nothing here is a verdict. Report only what a screenshot shows.

## Before the first walk

1. **Get the PRODUCT.md out of TASK.md.** The runner wrote it under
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
       sys.exit("no PRODUCT.md in TASK.md: no file note under 'Operator notes'")
   with open("evidence/artifacts/PRODUCT.md", "w", encoding="utf-8") as out:
       out.write(note.group(1).strip() + "\n")
   PY
   ```

   Exit 1 with "no PRODUCT.md in TASK.md" means TASK.md has no "Operator
   notes" or no `file:` note: nothing was written, there is no PRODUCT.md,
   follow the stop condition in AGENTS.md.

2. **List the personas and the journeys:**

   ```bash
   python3 .lab/tools/personas.py list evidence/artifacts/PRODUCT.md > evidence/artifacts/personas.json
   ```

   Exit 2 means a heading is missing; the message on stderr names it. The
   walks are every persona on every journey, numbered `W1`, `W2`, ... with
   the personas in the outer loop.

3. **Write the two scripts** below, once, as
   `evidence/artifacts/browser.py` and `evidence/artifacts/step.py`.

   `browser.py` opens the app's first page and keeps the browser open for
   the whole walk, so each step continues from the one before:

   ```python
   import os
   import time

   from playwright.sync_api import sync_playwright

   width, height = (int(n) for n in os.environ.get("WALK_VIEWPORT", "1280x800").split("x"))
   lang = os.environ.get("WALK_LANG", "en-US")
   with sync_playwright() as p:
       context = p.chromium.launch_persistent_context(
           "/tmp/walk-profile",  # inside the container: gone with it, so each walk starts fresh
           args=["--remote-debugging-port=9222", f"--lang={lang}"],
           viewport={"width": width, "height": height},
           locale=lang,
       )
       page = context.pages[0] if context.pages else context.new_page()
       page.goto(os.environ["LAB_TARGET_URL"])
       print("ready", flush=True)
       while True:
           time.sleep(3600)
   ```

   `step.py` joins that browser, does one action, and shows you what the
   persona now sees. Change only the block between the two marks:

   ```python
   import json
   import os
   import sys

   from playwright.sync_api import sync_playwright

   SHOT = sys.argv[1]  # for example W1-S3.png
   width, height = (int(n) for n in os.environ.get("WALK_VIEWPORT", "1280x800").split("x"))
   with sync_playwright() as p:
       browser = p.chromium.connect_over_cdp("http://127.0.0.1:9222")
       page = browser.contexts[0].pages[-1]  # the last tab opened is the one she looks at
       page.set_viewport_size({"width": width, "height": height})
       page.set_default_timeout(10_000)
       error = ""
       try:
           # --- the one thing the persona does now (nothing here for step 0) ---
           page.get_by_role("button", name="Save").click()
           # ---------------------------------------------------------------------
           page.wait_for_load_state()
       except Exception as exc:
           error = f"{type(exc).__name__}: {str(exc).splitlines()[0]}"
       page.screenshot(path=f"/evidence/artifacts/{SHOT}")  # the screen, not the full page: what she sees
       seen = {"url": page.url, "title": page.title(), "error": error, "text": page.locator("body").inner_text()[:4000]}
       json.dump(seen, sys.stdout, ensure_ascii=False, indent=2)
   # Leaving the block only disconnects: the browser stays open for the next step.
   ```

## Workflow, for each walk

1. **Read the persona and the journey**, their `text` in `personas.json`.
   Before you open anything, write down:
   - her goal on this journey, in her words;
   - her limits (the table below);
   - what "finished" will look like on the screen for her.

2. **Start a fresh browser** with her device and language, on the
   sandbox's Docker Engine. The network is the host's, so `localhost` is
   the app:

   ```bash
   docker run -d --rm --name lab-walk --network host --ipc=host \
     -e LAB_TARGET_URL="$LAB_TARGET_URL" -e WALK_VIEWPORT=390x844 -e WALK_LANG=fr-FR \
     -v "$PWD/evidence:/evidence" \
     mcr.microsoft.com/playwright/python:v1.49.1-noble \
     python3 /evidence/artifacts/browser.py
   ready=1
   for _ in $(seq 60); do
     if docker logs lab-walk 2>&1 | grep -qx ready; then ready=0; break; fi
     [ "$(docker inspect -f '{{.State.Running}}' lab-walk 2>/dev/null)" = true ] || break
     sleep 1
   done
   [ "$ready" -eq 0 ] || { docker logs lab-walk 2>&1 | tail -n 20; docker rm -f lab-walk; }
   (exit "$ready")
   ```

   The wait ends within a minute: exit 0 when the browser printed `ready`,
   exit 1 when the container stopped or stayed silent for 60 seconds, with
   its last lines printed (drop `--rm` and run again when you need the
   logs of a container that died at once). Never follow the logs with
   `docker logs -f`: it does not return. On exit 1 the walk cannot be
   played: fix what is yours (the scripts, a port already in use) and
   start again; if the app itself does not answer, that is a stop
   condition of AGENTS.md, not a friction.

   Record this command and its exit code in `tools_run` (name
   `playwright`, version `1.49.1`). If the app listens on port 9222 itself,
   use another port in both scripts.

3. **Look at the first page** (step 0): empty the block of `step.py`, then

   ```bash
   docker exec -e WALK_VIEWPORT=390x844 lab-walk python3 /evidence/artifacts/step.py W1-S0.png
   ```

   Read the JSON it prints, then **open the screenshot and look at it**.
   The screenshot is what she sees; the text is only there to help you
   read it. Something in the text that is not visible on the screenshot
   (hidden, below the screen, tiny, grey on grey) is not there for her
   until she scrolls or finds it.

4. **Ask the four questions**, as the persona, before each step:
   1. Does she know what to try next to reach her goal?
   2. Does she notice the control that does it? Is it on her screen, and
      can she perceive it?
   3. Does she link that control to what she wants? Do its words or its
      icon mean that to her?
   4. After she acts, does the screen tell her she moved forward?

   A "no" or a "not sure" is a friction at this step (see below). Then do
   what she would really do: the right control if she would find it after
   a moment, the wrong one if its label would draw her, nothing if she
   would give up.

5. **Play that one action**: put it in the block of `step.py`, run it with
   the next screenshot name (`W1-S1.png`, `W1-S2.png`, ...), add one line
   to `evidence/artifacts/W1-steps.txt` ("click the button "Save"") and
   look at the new screenshot. A `"error"` in the output means the action
   did not happen: if the cause is your locator, fix it and play the step
   again under the same number; it is not a step she took and not a
   friction.

6. **Repeat 4 and 5** until one of these:
   - the screen shows her the goal is reached: `completed` is `true`;
   - she would give up, or her patience is spent (table below):
     `completed` is `false`, and the last friction is where she stopped;
   - a stop condition of AGENTS.md applies.

7. **Stop the browser and record the walk:**

   ```bash
   docker rm -f lab-walk
   ```

   Append the walk to `evidence/artifacts/walks.json` with its seven keys
   (`id`, `persona`, `journey`, `completed`, `steps`, `frictions`, `note`).
   `steps` is the number of lines in `W<n>-steps.txt`.

8. **After the last walk**, count, and copy the three numbers into the
   evidence `metrics`:

   ```bash
   python3 .lab/tools/personas.py summarize evidence/artifacts/walks.json
   ```

## Keeping to the persona

Turn each line of her section into a limit you can hold. When the section
says nothing about one, use the middle row and do not invent a handicap.

| Her section says | What you do |
| --- | --- |
| Device: phone | `WALK_VIEWPORT=390x844`. Tablet: `820x1180`. Computer, or nothing: `1280x800`. |
| Language | `WALK_LANG` (`fr-FR`, `en-US`, ...). A text in a language she does not read tells her nothing: she cannot answer questions 2 and 3 from it. |
| Digital ease: low | She acts only on controls with plain words on them. She does not guess an icon without a label, does not open a menu hidden behind "⋮" or "☰" unless nothing else is left, does not know shortcuts, drag and drop or the browser's back button as a way out. Jargon ("sync", "workspace", "token") stops her. |
| Digital ease: medium, or nothing | She knows common icons (magnifier, cross, pencil, bin) and menus. She reads a short label but not a manual. |
| Digital ease: high | She tries menus, shortcuts and settings, and recovers from a wrong turn alone. |
| Accessibility: keyboard only | No click, ever: `page.keyboard.press("Tab")`, `"Shift+Tab"`, `"Enter"`, `"Space"`, arrows, and typing. A control Tab never reaches, or a focus she cannot see on the screenshot, is a friction. |
| Accessibility: screen reader | She has no screenshot. Decide from roles and names only: `print(page.locator("body").aria_snapshot())` in the block. A control without a name is "button" to her and tells her nothing. |
| Accessibility: low vision | Halve `WALK_VIEWPORT` (for example `640x400`): the same page at 200 % zoom. Text that leaves the screen or overlaps is a friction. |
| Patience: low | She gives up at the first step where she finds no way forward, and after 10 steps in all. |
| Patience: medium, or nothing | She tries one other way when stuck, then gives up; 20 steps in all. |
| Patience: high | She tries up to three ways when stuck; 30 steps in all. |

## Choosing locators

Reach a control the way she perceives it, in this order: role and name
(`page.get_by_role("button", name="Save")`), label
(`page.get_by_label("Title")`), placeholder, visible text
(`page.get_by_text("New note")`). To type: `page.get_by_label("Title").fill("Tarte")`
or `page.keyboard.type("Tarte")`. To scroll as she would:
`page.mouse.wheel(0, 600)`; scrolling to look for something is a step.

A CSS selector is allowed only for a control she can see on the screenshot
that has no name (an icon); say so in the step line. Never use one to
reach something she cannot see.

## Telling a friction

A friction is a moment where the app, as shown on the screen, makes this
persona hesitate, go wrong or stop. Each one needs all three of:

- **a step**: the number of the step after which she is in trouble (0 on
  the first page);
- **something on that step's screenshot**: the label she misreads, the
  message she does not understand, the control that is missing or that she
  cannot perceive. Name it in the finding, in quotes;
- **a quote**: what she would say, one sentence, first person, in her
  language, 140 characters at most: "Where do I save? I only see a disk
  picture."

Then write the finding as AGENTS.md says: `UX-W<n>-F<m>`, severity `info`,
the step's screenshot and `artifacts/walks.json` as proof.

Not a friction:

- a trouble of yours: a locator that misses, a timeout of the script, the
  container;
- a general opinion: "the page is cluttered", "the colours are dull";
- something another persona would meet, but not this one;
- a bug she does not meet on her way (leave those to `qa/scenarios`);
- the same trouble twice: one friction per cause and per walk, at the first
  step where it shows.

One friction does not end a walk. She goes on if she would, and the walk
can be completed with frictions.

## Pitfalls

- **Knowing too much.** You read the page's text and code faster than any
  user. Decide from the screenshot, with her eyes and her words.
- **Being too kind or too harsh.** Do not carry her past a step she would
  not pass; do not make her fail on a step any user passes. When unsure,
  record the friction with what you saw and let the human weigh it.
- **Inventing.** No screenshot, no friction. No quote of the screen in the
  description, no friction.
- **Grading.** The severity is `info`, always. You are not ranking
  defects; you are pointing at moments.
- **Reading the source or the DOM to find the way.** She cannot. If the
  only way forward is one she cannot perceive, that is the friction and the
  end of the walk.
- **Editing the app to get further.** Never. A missing account or data is
  a walk that could not be played, with a hypothesis.
- **Leaving the target.** A link to another site is a step you note, not a
  page you open.
- **Sharing state between walks.** `docker rm -f lab-walk` after each walk,
  a new container for the next one.
- **Walking on after the last walk.** Stop: no exploration, no second pass.
- **Leaving a browser running.** Check `docker ps` is empty of `lab-walk`
  before you write the evidence.
