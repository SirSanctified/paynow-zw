# Contributing to paynow-zw

Thanks for helping. This page covers setup, what a good pull request looks like, and how releases work.

## Ground rules

- Follow the [Code of Conduct](CODE_OF_CONDUCT.md).
- Report security problems privately, as [SECURITY.md](SECURITY.md) explains. Never in a public issue.
- Never paste a real integration key, customer phone number or email into an issue, pull request,
  test, fixture or log. Use Paynow's published example key `3e9fed89-60e1-4ce5-ab6e-6b1eb2d4f977`
  and Paynow's test numbers and tokens.

## Before you start

- Bug fixes and small improvements: open a pull request, or an issue if you're unsure it's a bug.
- New features or public API changes: open an issue first so we agree on the design.
- Questions: ask in [Discussions](https://github.com/SirSanctified/paynow-zw/discussions).

## Set up

You need Python 3.11 or newer, [uv](https://docs.astral.sh/uv/) and git.

```bash
git clone https://github.com/SirSanctified/paynow-zw
cd paynow-zw/python
uv sync
uv run pre-commit install
```

## Run the checks

```bash
uv run ruff check . && uv run ruff format --check .
uv run mypy --strict src tests
uv run pytest              # unit, property and contract tests
uv run pytest -m live      # optional: needs the PAYNOW_TEST_* variables in docs/testing.md
```

## Pull requests

- One change per pull request. Small is better.
- Title in conventional-commit form, because it becomes the commit message and the changelog line:
  `fix: verify the hash on poll replies`, `feat(express): add the O'mari OTP step`, `docs: ...`.
  Mark a breaking change with `!` (`feat!: ...`) and explain it under "BREAKING CHANGE" in the description.
- Every bug fix starts with a failing test. Every change to how requests or replies are built or
  parsed adds a case in `fixtures/`.
- Update docstrings and docs for any public change.
- CI must be green. A maintainer replies within 7 days and squash-merges.

## Code standards

- Type hints everywhere; `mypy --strict` passes; no `Any` in public signatures.
- Money is `Decimal`, never `float`.
- httpx is the only runtime dependency. Adding another needs an issue and a maintainer's approval.
- Google-style docstrings with an example on every public class, method and exception.

## Fixtures

Fixtures in `fixtures/` are shared with the TypeScript port, and `fixtures/README.md` describes the
format. Never change what an existing fixture means; add a new one.

## Releases

Maintainers merge the release pull request that release-please keeps open, and GitHub Actions
publishes to PyPI. Contributors never bump versions or edit the changelog.

## Licence

There's no CLA. By contributing, you agree your work is licensed under the project's MIT licence.
