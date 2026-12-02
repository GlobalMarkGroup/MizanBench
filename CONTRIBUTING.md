# Contributing to MizanBench

Thanks for considering a contribution. Two kinds of PRs are especially
welcome.

## The governance loop

> See `CLAUDE.md` / `AGENTS.md` for the full set of rules this project's
> contribution flow is derived from.

1. Branch, make your change, open a PR against `main`.
2. PR → green CI → review → human merge. Nobody pushes to `main` directly
   — humans and AI agents alike.

## Pricing catalog PRs (the easiest first contribution)

Model prices go stale fast, and the catalog is only useful if it's current.
Updating it doesn't require touching any simulation logic:

1. Edit [`src/mizanbench/data/pricing.yaml`](src/mizanbench/data/pricing.yaml) — one
   model per entry, under the relevant provider comment block.
2. Prices are **USD per 1 million tokens**, split into `input` and `output`.
3. Every price change **must cite a source URL** in the PR description (the
   provider's own pricing page, not an aggregator or blog post) — this is
   not optional, since a stale or wrong number here undermines every
   cost estimate the tool produces.
4. Bump the top-level `as_of:` date to the date you verified the prices,
   in `YYYY-MM-DD` format.
5. On every entry you add or re-check, set `source` to the https URL of the
   provider page you read the price from, and `verified` to the date you
   read it there (`YYYY-MM-DD`, not later than `as_of`). An entry you could
   not re-check keeps its old `verified` date. `mizanbench models` shows
   this date on every row.
6. If you're adding a new model, also set `provider` and a `tier` (`nano`,
   `small`, `mid`, or `frontier`) so it slots correctly into cascade and mix
   scenarios.
7. Rebuild the website and commit the result. The page in
   [`site/dist/index.html`](site/dist/index.html) embeds the catalogue, so a
   pricing change leaves it out of date until you run:

   ```
   pip install -e .
   python site/build.py
   ```

   CI runs `python site/build.py --check` and fails if the committed page is
   not what the package builds.

CI runs [`scripts/validate_pricing.py`](scripts/validate_pricing.py) on every
PR to catch structural mistakes (missing fields, non-positive or non-finite
prices, a malformed `as_of` date, and in the bundled catalogue a missing
`source` or `verified`) — it does not and cannot verify that a price is
*correct*. That's what the source-URL requirement is for. Your own pricing
files (`mizanbench -p ...`) may leave out `source` and `verified`.

## Code PRs

- Run the test suite before submitting:

  ```
  PYTHONPATH=src python -m unittest discover -s tests
  ```

- New simulation logic (a new scenario type, a change to cascade/mix
  accounting, etc.) needs tests in `tests/`. See
  [`tests/test_simulator.py`](tests/test_simulator.py) for the existing
  style and fixtures.
- Keep the package dependency-light. `pyyaml` is the only runtime
  dependency — that's deliberate, not an oversight, so please don't add
  another one without discussing it in an issue first.
- A change to the arithmetic, the input checks, the CLI's number formats or
  the version also changes the website: [`site/src/engine.js`](site/src/engine.js)
  repeats them for the browser calculator, and the page shows real CLI
  output. Change `engine.js` to match, rebuild with `python site/build.py`,
  and run the parity check, which compares the two on generated cases:

  ```
  python site/tests/make_cases.py > cases.json
  node site/tests/parity.mjs cases.json
  ```

## Requirements for every PR

- No new dependency without licence + security review (see `SECURITY.md`)
  — on top of the dependency-light rule above.
- No secrets anywhere in the diff — including examples and fixtures.
- Update documentation the change makes stale (README, docs/, ADRs).
- AI-assisted code follows the same rules as human code, plus human review
  appropriate to its risk (see `AGENTS.md`).

## Developer Certificate of Origin (DCO)

All commits must be signed off. Add a `Signed-off-by` trailer to every
commit — `git commit -s` does this for you. Signing off certifies that
you wrote the contribution, or otherwise have the right to submit it,
under this project's licence (see [LICENSE](LICENSE)). PRs containing
unsigned commits will not be merged.

## Definition of Done

Implemented + tested + security-checked + documented + issue tracker
updated + acceptance criteria met. "The code exists" is not Done.

## Style

Small, focused PRs. Clear commit messages referencing the work item
(`Ref EVAL-3`). When AI agents co-author, credit them in the commit
trailer (e.g. `Co-Authored-By: Claude <noreply@anthropic.com>`).

## Everything else

Bug reports, doc fixes, and questions are all welcome as issues or PRs. If
you're unsure whether something is in scope, open an issue and ask before
writing code.
