---
name: patch-loop
description: The loop of a dev/agent-dev run - read the task, check the prepared copy work/, test, change in small diffs, test again, write the patch with devpatch.py. Use when TASK.md asks for a code change, a fix or a feature that must come back as a patch.
---

# Patch loop

Read the task, test, change, test, patch. `T=$LAB_TARGET_PATH`
(`/home/agent/target`, read-only), `W=work`, `A=evidence/artifacts`
throughout. Commands run from the workspace root.

## 1. Read the task

Read TASK.md, section "Operator notes". Write down, before any edit:

- what must be true when you are done (the task's "done when", or your own
  one-line reading of it);
- which files it names or forbids;
- the test command, if it gives one;
- whether it asks for a final JSON reply, and its exact shape.

## 2. Check the prepared copy

`work/` is prepared by the runner before you start: a copy of the target,
with its history, as a clean git checkout. Do not copy `$T` again and do
not commit.

```bash
mkdir -p "$A"
git -C "$W" rev-parse --show-toplevel   # must print the path of work/
git -C "$W" status --porcelain          # must print nothing
git -C "$W" log --oneline -n 3
```

- A last commit `baseline: the target as given` means the target had
  uncommitted work (its status is in `$A/status-before.txt`) or was not a
  usable git checkout. Say so in the summary under "Noticed".
- For a project with a `package.json`, `node --version` and
  `npm --version` answer and the dependencies are in `work/node_modules`,
  which git ignores (`work/.git/info/exclude`).
- `rev-parse` fails or `status` prints lines: the preparation went wrong.
  Record it and stop; do not rebuild the copy.

Read the project's own AGENTS.md, README and CONTRIBUTING in `work/` for
how it is tested and styled.

## 3. Test before

Find the test command: the task, then the project's docs, then its files
(`Makefile`, `scripts/`, `pyproject.toml`, `package.json`, `go.mod`,
`Cargo.toml`, a CI workflow). Prefer the one CI runs. A Node project's
command (`npm test`, `node --test`) runs as it is: Node.js and the
dependencies are installed.

```bash
( cd "$W" && { echo '$ python3 -m unittest -q'; PYTHONDONTWRITEBYTECODE=1 python3 -m unittest -q; echo "exit code: $?"; } ) > "$A/tests-before.txt" 2>&1
```

`PYTHONDONTWRITEBYTECODE=1` goes in front of every Python command you run in
`work/`, this one included: without it `__pycache__` files that the project
does not ignore land in the patch. Count the failing tests from the output:
that is `tests_failed_before`. A
failure that exists before your change is not yours to hide: note it.

If the command cannot start (no toolchain, a download refused), keep the
output, set the count to `-1`, and look for a smaller command that does run
(one package, one test file). Say which one you used.

## 4. Change, in small diffs

- When the task describes a bug, write the failing test first and see it
  fail for the right reason.
- One step at a time: edit, run the nearest test, read `git -C "$W" diff`.
- Keep the diff to the task. Match the file's style; do not reformat.
- Do not commit. The change stays in the working tree.
- Do not leave build output, caches or logs that the project's `.gitignore`
  does not already cover: an untracked file that is not ignored goes into
  the patch. Check with `git -C "$W" status --short`.

## 5. Test after

```bash
( cd "$W" && { echo '$ python3 -m unittest -q'; PYTHONDONTWRITEBYTECODE=1 python3 -m unittest -q; echo "exit code: $?"; } ) > "$A/tests-after.txt" 2>&1
```

Same command as before. Count the failing tests: `tests_failed_after`. If it
is not `0`, go back to step 4, at most three times for the same failure.
Run the project's linter or formatter check too when it has one and it runs
offline.

## 6. Write the patch

```bash
python3 .lab/tools/devpatch.py make "$W" "$A/changes.patch"
# {"files": 2, "added": 3, "removed": 1}  -> files_changed, lines_added, lines_removed
python3 .lab/tools/devpatch.py stats "$A/changes.patch"
# {"files": ["calc.py", "test_calc.py"], "added": 3, "removed": 1}
```

Read the list of files: each one is there because the task needed it. A
file that should not be there (a cache, a stray note) is removed from
`work/`, then `make` runs again.

`make` writes `devpatch: warning: PATH is in the patch and looks like a
credential file` on stderr when the patch holds a `.env`, a key or a token
file. Read stderr; do not send it to `/dev/null`. Such a file is never delivered: remove it
from `work/` when you created it (`git -C "$W" checkout -- PATH` when it was
tracked and you changed it), run `make` again until the warning is gone, and
name the file in the summary under "Noticed". Do not open it.

Check that the patch applies to the target as given:

```bash
rm -rf /tmp/check && git clone -q "$W" /tmp/check && git -C /tmp/check apply --check "$PWD/$A/changes.patch"
```

Any edit after this point means step 5 and step 6 again.

## 7. Summary, reply, evidence

Write `$A/summary.md` (Change, Tests, Dependencies, Commit message,
Noticed), `$A/reply.json` when the task asked for a JSON reply, then
`evidence/evidence.json` with the metrics. AGENTS.md gives the exact form.

## Pitfalls

- Committing the change: `make` diffs against `HEAD`, so a committed change
  gives an empty patch. Undo with `git -C "$W" reset --soft HEAD~1`, back to
  the `HEAD` that `work/` had when you started, never further.
- Writing the patch with `git diff > file`: it misses new files. Use
  `devpatch.py make`.
- Running `make` from inside `work/` with a relative OUT: the paths are
  relative to where you run it. Run it from the workspace root.
- A Python test that ignores an edit made a moment ago: stale bytecode in
  `__pycache__` (same size, same second). Every Python command in `work/`
  runs with `PYTHONDONTWRITEBYTECODE=1`, as in steps 3 and 5.
- Fixing a test instead of the code, or adding `skip`, to reach `0`.
- Reporting `tests_failed_after: 0` when the tests did not run: that is `-1`.
- `pip install`, `npm install`, `go get`: the network is closed. What
  `package.json` declared is already in `work/node_modules`; a new
  dependency that cannot be fetched cannot be tested; say so instead.
- Opening `.env` or a key file "to see how the app is configured": never.
- A JSON reply wrapped in a code fence or followed by a sentence: the file
  holds the object alone.
