# Changelog

All notable changes to MizanBench. Prices are USD per 1M tokens, written
`input / output`.

## 0.1.2 — unreleased

A correctness release. Valid inputs compute exactly what 0.1.1 computed.

### Fixed

- **One version.** `mizanbench.__version__` said `0.1.0` while the package
  was `0.1.1`, and the 0.1.1 wheel carried the wrong one. Both now say
  `0.1.2`, and a test fails if `pyproject.toml` and `__init__.py` ever
  disagree.
- **Bad input is rejected** instead of being accepted silently. The library
  raises `ValueError`; the CLI prints one line starting `mizanbench: error:`
  and exits with status 1, with no traceback:
  - negative or non-finite (`nan`, `inf`) `requests_per_day`,
    `avg_input_tokens`, `avg_output_tokens` or `days`; zero
    `requests_per_day` or `days`; zero tokens on both input and output;
  - a mix share below 0 or above 1 (previously `1.5` and `-0.5` passed the
    sum check), or non-finite;
  - a non-finite `resolve_rate` on any cascade tier, including the final
    tier, whose stated rate is otherwise still ignored;
  - a missing `resolve_rate` on a non-final cascade tier (was a `KeyError`);
  - an empty or missing `scenarios` list (was a bare `ValueError` from
    `max()`);
  - more than one scenario marked `baseline: true` (previously the last one
    won);
  - a price in a pricing file that is negative, zero, non-finite or not a
    number.
- The CLI also reports a missing file, malformed YAML, an unknown model and
  an unknown scenario type as one line instead of a traceback.
- `scripts/validate_pricing.py` now rejects an infinite price.

### Added

- `mizanbench --version` prints `mizanbench 0.1.2`.
- Per-entry provenance in the pricing catalogue: `source` (the provider page
  the price was read from) and `verified` (the date it was last checked
  there). `mizanbench models` shows the `verified` date on every row
  (`-` when a custom file has none). Both keys are optional in your own
  pricing files, so files written for 0.1.1 still load;
  `scripts/validate_pricing.py` requires them in the bundled catalogue.

### Catalogue (as of 2026-11-28)

Every entry was re-read on its provider's own pricing page. The catalogue
enters the standard pay-as-you-go text price and leaves out batch, flex,
cache, fast/priority, regional and promotional prices. Banded models enter
their lowest band; new banded entries carry the band in their name.

**Price changes**

| Model | 0.1.1 | 0.1.2 | Why |
| --- | --- | --- | --- |
| `deepseek-v4-pro` | 0.435 / 0.87 | 1.32 / 3.96 | DeepSeek now prices by time of day; the peak rate is entered (off-peak is half) |
| `deepseek-v4-flash` | 0.14 / 0.28 | 0.30 / 1.20 | Model retired; DeepSeek serves the name with DeepSeek-V4.1-Flash at the `deepseek-flash` peak rate |

All other 0.1.1 prices are unchanged. `llama-3.1-8b-groq` could **not** be
re-verified: Groq lists the model as Enterprise ("Contact Sales") with no
public price. It keeps its 0.1.1 price and its old `verified` date
(2026-07-27).

**Removed** — this breaks any workload file that names it:

- `lfm2-24b-together` — Together no longer lists the model.

**Added**

| Model | Price | Note |
| --- | --- | --- |
| `gpt-6.2-astra-le272k` | 8.00 / 40.00 | up to 272k input tokens |
| `gpt-6.2-sol-le272k` | 2.00 / 10.00 | up to 272k input tokens |
| `gpt-6.1-terra-le272k` | 1.00 / 5.00 | up to 272k input tokens |
| `gpt-6-luna-le272k` | 0.10 / 0.50 | up to 272k input tokens |
| `claude-fable-5.2` | 8.00 / 40.00 | |
| `claude-mythos-5.2` | 8.00 / 40.00 | |
| `claude-opus-5.5` | 4.00 / 20.00 | |
| `claude-sonnet-5.5` | 2.00 / 10.00 | |
| `claude-haiku-5.5-le100k` | 0.10 / 0.50 | up to 100k prompt tokens |
| `gemini-4-carbon` | 4.00 / 20.00 | price from 2026-12-01; introductory 2.00 / 10.00 left out |
| `gemini-4-argon` | 4.00 / 20.00 | price from 2026-12-01; introductory 2.00 / 10.00 left out |
| `gemini-4-neon` | 3.00 / 15.00 | |
| `gemini-4-hydrogen` | 1.50 / 7.50 | |
| `gemini-3.8-flash` | 1.50 / 7.50 | price from 2027-01-01; introductory 0.75 / 3.75 left out |
| `gemini-3.5-flash-lite` | 0.30 / 2.50 | |
| `gpt-oss-120b-groq` | 0.15 / 0.60 | |
| `gpt-oss-20b-groq` | 0.075 / 0.30 | |
| `kimi-k3-together` | 3.00 / 15.00 | |
| `qwen3.7-max-together` | 2.50 / 7.50 | |
| `kimi-k3.1-pro-together` | 2.00 / 10.00 | |
| `qwen4-max-together` | 1.50 / 4.50 | |
| `glm-5.3-together` | 1.40 / 4.40 | |
| `glm-5.2-together` | 1.40 / 4.40 | |
| `deepseek-v4-pro-together` | 1.32 / 3.96 | |
| `muse-spark-open-816b-together` | 1.25 / 4.25 | |
| `hy4-together` | 0.834 / 2.501 | |
| `glimpse-1.0-together` | 0.60 / 3.00 | |
| `qwen3.6-plus-together` | 0.50 / 3.00 | |
| `beam-1.0-501b-together` | 0.40 / 1.20 | |
| `muse-glimmer-30b-together` | 0.35 / 1.50 | |
| `qwen3.7-plus-together` | 0.32 / 1.28 | |
| `deepseek-v4.1-flash-together` | 0.30 / 1.20 | |
| `inkling-2-small-together` | 0.30 / 1.00 | |
| `qwen3.5-9b-together` | 0.17 / 0.25 | |
| `gpt-oss-120b-together` | 0.15 / 0.60 | |
| `minimax-m3.1-flash-together` | 0.15 / 0.60 | |
| `glm-5.3-flash-together` | 0.15 / 0.50 | |
| `nemotron-3.5-super-vl-together` | 0.15 / 0.50 | |
| `qwen3.8-flash-together` | 0.15 / 0.47 | |

**Worth knowing**

- `gpt-5.6-sol` stays at 5.00 / 30.00. OpenAI currently shows a promotional
  4.00 / 20.00 until 2026-11-30, which it describes as a 20% and 33%
  reduction from that price.
- Google has deprecated `gemini-2.5-pro` and `gemini-2.5-flash`. From
  2026-12-01 their requests are routed to `gemini-3.8-flash` and
  `gemini-3.5-flash-lite` and billed at those models' rates. Their entries
  remain because Google still lists them.
- Existing banded entries (`gpt-5.6-*`, `gpt-5.4` above 272k input tokens;
  `gemini-2.5-pro` above 200k) keep their names so workload files still
  resolve; their bands are recorded in the catalogue notes.

### Changed

- An input that 0.1.1 accepted and that is listed under *Fixed* now stops
  the run. That includes a final cascade tier stating a `resolve_rate`
  outside [0, 1], which 0.1.1 ignored.

## 0.1.1 — 2026-08-14

- Version bumped to 0.1.1 in `pyproject.toml`. (`mizanbench.__version__` was
  left at `0.1.0`; fixed in 0.1.2.)
- `README.md`: the pricing catalogue date corrected from 2026-07-27 to
  2026-08-13, matching the catalogue's `as_of`.
- The sdist now includes `scripts/validate_pricing.py`, which
  `tests/test_validate_pricing.py` imports, so the test suite runs from an
  unpacked sdist.
