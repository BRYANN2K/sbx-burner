# Summary

## Change

- `calc.py`: `add()` subtracted its arguments; it now adds them.
- `test_calc.py`: one more case, `add(-1, 1) == 0`, as the task asks.

## Tests

`python3 -m unittest -q`

- Before: 2 tests, 1 failed (`test_positive`: `-1 != 5`).
- After: 3 tests, 0 failed.

## Dependencies

None added.

## Commit message

```
fix(calc): add() returns the sum of its arguments
```
