# MizanBench — open LLM cost simulator

Estimate what your LLM workload actually costs — and what smarter routing
would save — before you spend a dollar. MizanBench models three strategies
over your real traffic numbers:

- **Single model** — everything to one model (your baseline)
- **Mix** — static traffic split across models
- **Cascade** — cheap model tries first, unresolved requests escalate

MizanBench's cascade accounting is deliberately **honest**: a request that
escalates past a cheap tier still *pays* for that tier's attempt, exactly
as real routers bill. Charging every tier a request reaches can make
cascade savings smaller than accounting that charges only the tier that
resolves it, at the same prices. Where a model is priced in bands, the lowest band
is entered, so a prompt above the band's limit costs more than shown (see
[Pricing catalog](#pricing-catalog)).

## Quickstart

```bash
pip install pyyaml
PYTHONPATH=src python -m mizanbench.cli simulate examples/workload.yaml
# (after `pip install -e .`: just `mizanbench simulate examples/workload.yaml`)
```

Output for the example workload (`examples/workload.yaml` in the repository),
a 20k-requests/day support assistant:

```
scenario                                 monthly  per-request    vs baseline
-----------------------------------------------------------------------------
all frontier (GPT-5.6 Sol)             $9,900.00        $0.02       baseline
all mid-tier (Claude Sonnet 5)         $3,540.00    $0.005900         -64.2%
70/30 mix (Flash + Sonnet 5)           $1,580.70    $0.002635         -84.0%
cascade nano -> small -> frontier      $1,285.35    $0.002142         -87.0%
```

List the pricing catalog:

```bash
PYTHONPATH=src python -m mizanbench.cli models
```

## Describe your own workload

Copy [`examples/workload.yaml`](https://github.com/GlobalMarkGroup/MizanBench/blob/main/examples/workload.yaml) and edit:

```yaml
workload:
  requests_per_day: 20000
  avg_input_tokens: 1200
  avg_output_tokens: 350
  days: 30

scenarios:
  - name: "baseline"
    type: single
    model: gpt-5.6-sol
    baseline: true

  - name: "cascade"
    type: cascade
    tiers:
      - { model: gpt-5.4-nano,     resolve_rate: 0.65 }  # fraction resolved here
      - { model: gemini-2.5-flash, resolve_rate: 0.80 }  # of what escalated
      - { model: claude-opus-4.8 }                       # final tier takes the rest
```

`resolve_rate` is the honest knob: it is the fraction of requests the tier
*successfully terminates*. Measure it from your own eval data — an
optimistic guess here produces optimistic savings.

## Pricing catalog

`src/mizanbench/data/pricing.yaml` ships with prices **as of 2026-12-02** (USD
per 1M tokens) for OpenAI, Anthropic, Google, DeepSeek and Groq models. That
is the catalogue's date; each entry records the provider page it was read
from (`source`) and its own date (`verified`), which `mizanbench models`
shows. Every price was read directly from its provider's page between
2026-11-28 and 2026-12-02, except one entry that could not be re-checked and
keeps its older date. The notes at the top of the file say which, and record
every modelling limit (price bands, DeepSeek's peak rate).

Where a model is priced in bands, the catalogue uses the lowest band, so
prompts above the band's limit cost more than shown. Newer banded entries
name their limit (for example `-le272k`); a few older entries keep their
original names, and the notes at the top of the file list every banded model.

Prices change often:

- override with your own file: `mizanbench -p my-pricing.yaml simulate ...`
- or better, **send a PR updating the catalog** — it's the easiest first
  contribution to this project, and the `as_of` field keeps us honest.

## Use as a library

```python
from mizanbench import PricingCatalog, Workload, simulate_cascade

catalog = PricingCatalog.load()
w = Workload(requests_per_day=20000, avg_input_tokens=1200, avg_output_tokens=350)
result = simulate_cascade(catalog, w, [
    {"model": "gpt-5.4-nano", "resolve_rate": 0.65},
    {"model": "claude-sonnet-5"},
])
print(result.monthly_cost, result.per_request_cost)
```

## Website and browser calculator

The project site is <https://mizan.globalmarkgroup.com/>. Its source is in
[`site/`](site/): one self-contained page with a calculator that runs in the
browser on this package's catalogue and arithmetic. Nothing typed into it is
sent anywhere, and it can export its inputs as a `workload.yaml` to check
with `mizanbench simulate workload.yaml`.

`python site/build.py` builds `site/dist/index.html` from the package: the
prices, the version and the terminal samples are read at build time. CI
fails if the committed page is out of date. CI also checks the calculator
against the package on the cases that `site/tests/` generates and runs: on
each of those cases the totals, the formatted figures and the accept/reject
decision must be the same. That is a check on those cases, not a proof for
every input. The page is deployed by hand, so the live site can trail this
repository.

## Tests

```bash
pip install pyyaml        # or: pip install -e .  The tests need the one dependency.
PYTHONPATH=src python -m unittest discover -s tests   # stdlib unittest
# or: pytest
```

## Roadmap

- Benchmark harness: measured (not assumed) resolve rates per model/task.
- Latency modeling alongside cost.

## License

Apache-2.0 — see [LICENSE](LICENSE).
