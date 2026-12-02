"""The "vs baseline" column for a scenario that costs exactly what the baseline
costs. 0.1.2 printed "+-0.0%" there: the saving is 0, so the code took the
"costs more" branch and formatted minus zero. It now prints "0.0%".

Nothing else in the column changes: a saving too small to show still prints
"-0.0%", and an extra cost too small to show still prints "+0.0%".
"""
from test_validation import TempFiles

PRICING = """\
as_of: "2026-12-02"
models:
  base:    { provider: t, input: 1.0,    output: 2.0 }
  same:    { provider: t, input: 1.0,    output: 2.0 }
  dearer:  { provider: t, input: 1.0001, output: 2.0 }
  cheaper: { provider: t, input: 0.9999, output: 2.0 }
  double:  { provider: t, input: 2.0,    output: 4.0 }
"""

WORKLOAD = """\
workload: { requests_per_day: 1000, avg_input_tokens: 1000, avg_output_tokens: 500, days: 30 }
scenarios:
"""


class TestSameCostAsBaseline(TempFiles):
    def tags(self, scenarios: str) -> dict[str, str]:
        """Run the CLI; return {scenario name: its "vs baseline" text}."""
        pricing = self.write("pricing.yaml", PRICING)
        workload = self.write("w.yaml", WORKLOAD + scenarios)
        code, out, err = self.run_cli(["-p", pricing, "simulate", workload])
        self.assertEqual(code, 0, err)
        lines = out.splitlines()
        rule = next(i for i, line in enumerate(lines) if line and set(line) == {"-"})
        rows = lines[rule + 1:lines.index("", rule)]
        return {line.split()[0]: line.split()[-1] for line in rows}

    def test_same_price_prints_zero_percent(self):
        tags = self.tags("""\
  - { name: base, type: single, model: base, baseline: true }
  - { name: same, type: single, model: same }
""")
        self.assertEqual(tags, {"base": "baseline", "same": "0.0%"})

    def test_same_model_as_a_mix_and_as_a_cascade(self):
        tags = self.tags("""\
  - { name: base, type: single, model: base, baseline: true }
  - { name: mixed, type: mix, mix: { same: 1.0 } }
  - { name: chained, type: cascade, tiers: [ { model: same } ] }
""")
        self.assertEqual(tags, {"base": "baseline", "mixed": "0.0%", "chained": "0.0%"})

    def test_no_baseline_set_and_same_cost_as_the_first(self):
        tags = self.tags("""\
  - { name: first, type: single, model: base }
  - { name: second, type: single, model: same }
""")
        self.assertEqual(tags, {"first": "baseline", "second": "0.0%"})

    def test_minus_zero_is_never_printed(self):
        pricing = self.write("pricing.yaml", PRICING)
        workload = self.write("w.yaml", WORKLOAD + """\
  - { name: base, type: single, model: base, baseline: true }
  - { name: same, type: single, model: same }
""")
        _, out, _ = self.run_cli(["-p", pricing, "simulate", workload])
        self.assertNotIn("+-", out)

    # ---- unchanged: differences that are real, however small ----

    def test_a_tiny_extra_cost_still_prints_plus(self):
        tags = self.tags("""\
  - { name: base, type: single, model: base, baseline: true }
  - { name: dearer, type: single, model: dearer }
""")
        self.assertEqual(tags["dearer"], "+0.0%")

    def test_a_tiny_saving_still_prints_minus(self):
        tags = self.tags("""\
  - { name: base, type: single, model: base, baseline: true }
  - { name: cheaper, type: single, model: cheaper }
""")
        self.assertEqual(tags["cheaper"], "-0.0%")

    def test_larger_differences_are_unchanged(self):
        tags = self.tags("""\
  - { name: base, type: single, model: base, baseline: true }
  - { name: double, type: single, model: double }
  - { name: back, type: mix, mix: { base: 0.5, double: 0.5 } }
""")
        self.assertEqual(tags, {"base": "baseline", "double": "+100.0%", "back": "+50.0%"})

    def test_a_saving_against_a_dearer_baseline(self):
        tags = self.tags("""\
  - { name: base, type: single, model: base }
  - { name: double, type: single, model: double, baseline: true }
""")
        self.assertEqual(tags, {"base": "-50.0%", "double": "baseline"})
