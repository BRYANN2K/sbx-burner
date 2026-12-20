# Agent rules

These rules apply to every coding agent working in this repository, including the Stip builders.

- Read [CONTRIBUTING.md](CONTRIBUTING.md) before you change `lab/`, a recipe or a kit. A new recipe starts from `template/` and follows [docs/recipe-format.md](docs/recipe-format.md).
- Commits follow Conventional Commits, checked by commitlint on every pull request ([commitlint.config.mjs](commitlint.config.mjs)):
  - the header is at most 100 characters;
  - the type is one of `feat`, `fix`, `docs`, `test`, `ci`, `chore`, `refactor`, `perf`, `build`, `revert`;
  - the scope, when there is one, is one of `runner`, `recipe`, `kit`, `skill`, `schema`, `lint`, `index`, `template`, `eval`, `scope`, `deps`, `ci`, `proving-ground`;
  - the subject is not in upper case, Pascal case or start case.
- Run `bash scripts/check.sh` before you say you are done. Do not skip, delete or loosen a test to make it pass.
- Never write a host path, a secret or a real target into a recipe, a fixture or a report.
