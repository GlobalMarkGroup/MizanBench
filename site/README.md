# The MizanBench site

One self-contained page, `dist/index.html`, in the look of the AGOS site,
with a calculator that runs in the browser. It is not part of the Python
package: neither the wheel nor the sdist contains this folder.

| Path | What it is |
| --- | --- |
| `src/page.html`, `src/page.css` | The page template and its styles. |
| `src/engine.js` | The calculator's arithmetic, input checks, number formats and YAML export. No DOM code. It repeats the package operation for operation. |
| `src/ui.js` | The calculator's form: reads the fields, calls the engine, shows the result. |
| `src/fonts/` | Saira (WOFF2 subset) and its licence, the SIL Open Font License 1.1. |
| `build.py` | Builds `dist/index.html`. Standard library plus the package and PyYAML. |
| `dist/index.html` | The built page. **Committed**: it is the file that gets deployed. |
| `tests/` | The parity test between `engine.js` and the package. |

## Build

```
pip install -e .
python site/build.py
```

The build reads the pricing catalogue through the package's own loader, the
version from `mizanbench.__version__`, and the terminal samples from the real
output of `mizanbench models` and `mizanbench simulate examples/workload.yaml`.
It is deterministic: the same inputs give the same bytes.

`python site/build.py --check` rebuilds and exits non-zero if the committed
`dist/index.html` differs. CI runs it, so a change to the catalogue, the
version or the CLI's output must come with a rebuilt page.

Every build also checks the page it made, and stops if a check fails: under
400 KB; nothing that loads or stores anything outside the file; none of the
statements that were wrong on the old page; one `h1` and headings in order;
and no character the embedded font cannot draw (so no emoji).

## Parity test

```
python site/tests/make_cases.py > cases.json
node site/tests/parity.mjs cases.json
```

`make_cases.py` runs the package on the example workload, on every catalogue
model, on fixed mixes and cascades, on formatting ties, on 600 seeded random
workloads and on invalid inputs for each rule, and writes what the package
answered. `parity.mjs` then requires `engine.js` to give the same double for
every number, the same text for every formatted figure and for the CLI's
whole output, and the same accept or reject decision. It also exports each
valid case as YAML and has the package read it back (`check_yaml.py`).

`PYTHON` names the interpreter `parity.mjs` uses for that last step (default
`python`). There is no npm dependency; `package.json` only tells Node that
`src/*.js` are ES modules.

CI runs both steps on Python 3.10 and 3.12, the oldest supported version
and the one where the built-in `sum()` changed. The package adds a mix's
shares one after another so that the version makes no difference, and
`engine.js` does the same; the cases include mixes exactly on the edge of
the 1e-6 tolerance, on both sides.

One thing the test cannot make equal, stated in `engine.js`: a scenario name
that is not text (a number, say) is shown as JavaScript writes it, not as
Python does.

## Deploy

By hand, by the owner: `dist/index.html` is the whole site. Before swapping
it in, check that the file on the host has the same SHA-256 as the one in
the pull request.
