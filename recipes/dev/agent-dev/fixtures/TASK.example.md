# Task

Fix `add()` in `calc.py`: `add(2, 3)` returns `-1`; it must return `5`.

## Done when

- `add(2, 3) == 5` and `add(-1, 1) == 0`.
- A test in `test_calc.py` covers both cases.
- `python3 -m unittest -q` passes.

## Keep to

- Change `calc.py` and `test_calc.py` only.
- No new dependency.

## Tests

`python3 -m unittest -q`

## Final reply

Reply with this JSON object alone:

```json
{"status": "done" or "blocked", "note": "one sentence"}
```
