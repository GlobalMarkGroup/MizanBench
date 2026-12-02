// Compare site/src/engine.js with the mizanbench package.
//
//   python site/tests/make_cases.py > cases.json
//   node site/tests/parity.mjs cases.json
//
// For every case the package's answer is in cases.json. This script requires:
//   - the same accept or reject decision;
//   - every computed number to be the same double (Object.is, which is ===
//     and also tells 0 from -0);
//   - every formatted string, and the whole of the CLI's output, to be identical;
//   - a workload file exported by the calculator, run back through the
//     package (site/tests/check_yaml.py), to give the same totals.
// It also checks that the catalogue embedded in site/dist/index.html is the
// package's catalogue. PYTHON names the interpreter to use (default: python).

import { execFileSync } from 'node:child_process';
import { existsSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

import * as engine from '../src/engine.js';

const here = dirname(fileURLToPath(import.meta.url));
const casesPath = process.argv[2];
if (!casesPath) {
  console.error('usage: node site/tests/parity.mjs cases.json');
  process.exit(2);
}

const decode = (v) => {
  if (Array.isArray(v)) return v.map(decode);
  if (v !== null && typeof v === 'object') {
    if (Object.keys(v).length === 1 && typeof v.$float === 'string') {
      return { nan: NaN, inf: Infinity, '-inf': -Infinity }[v.$float];
    }
    return Object.fromEntries(Object.entries(v).map(([k, x]) => [k, decode(x)]));
  }
  return v;
};

const data = JSON.parse(readFileSync(casesPath, 'utf8'));
const catalog = engine.makeCatalog(data.catalog);
const failures = [];
const checked = { decisions: 0, numbers: 0, strings: 0 };
const fail = (where, what) => failures.push(`${where}: ${what}`);

function sameNumber(where, name, got, want) {
  checked.numbers += 1;
  if (typeof got !== 'number' || !Object.is(got, want)) fail(where, `${name}: got ${got}, package has ${want}`);
}

function sameString(where, name, got, want) {
  checked.strings += 1;
  if (got !== want) fail(where, `${name}: got ${JSON.stringify(got)}, package has ${JSON.stringify(want)}`);
}

function compareSim(where, sim, want) {
  for (const key of ['requests_per_day', 'avg_input_tokens', 'avg_output_tokens', 'days', 'monthly_requests']) {
    sameNumber(where, `workload.${key}`, sim.workload[key], want.workload[key]);
  }
  for (const key of ['requests_per_day_text', 'days_text', 'avg_input_tokens_text', 'avg_output_tokens_text']) {
    sameString(where, `workload.${key}`, sim.workload[key], want.workload[key]);
  }
  sameNumber(where, 'baseline', sim.baseline, want.baseline);
  if (sim.results.length !== want.results.length) {
    fail(where, `got ${sim.results.length} results, package has ${want.results.length}`);
    return;
  }
  sim.results.forEach((row, i) => {
    const w = want.results[i];
    const at = `${where} / scenario ${i + 1}`;
    sameString(at, 'name', row.name, w.name);
    if (row.is_baseline !== w.is_baseline) fail(at, `is_baseline: got ${row.is_baseline}, package has ${w.is_baseline}`);
    for (const key of ['monthly_cost', 'per_request_cost', 'saved', 'frac']) sameNumber(at, key, row[key], w[key]);
    for (const key of ['monthly_text', 'per_request_text', 'tag']) sameString(at, key, row[key], w[key]);
    if (row.tiers.length !== w.tiers.length) {
      fail(at, `got ${row.tiers.length} tiers, package has ${w.tiers.length}`);
      return;
    }
    row.tiers.forEach((t, j) => {
      const wt = w.tiers[j];
      sameString(`${at} / tier ${j + 1}`, 'model', t.model, wt.model);
      for (const key of ['requests', 'resolved', 'cost']) sameNumber(`${at} / tier ${j + 1}`, key, t[key], wt[key]);
      for (const key of ['requests_text', 'resolved_text', 'cost_text']) sameString(`${at} / tier ${j + 1}`, key, t[key], wt[key]);
    });
  });
  sameString(where, 'the CLI output', engine.cliText(sim), want.cli_text);
}

// ------------------------------------------------------------ the catalogue --

const distPath = join(here, '..', 'dist', 'index.html');
if (existsSync(distPath)) {
  const page = readFileSync(distPath, 'utf8');
  const found = page.match(/<script type="application\/json" id="mb-catalog">([\s\S]*?)<\/script>/);
  if (!found) {
    fail('site/dist/index.html', 'no embedded catalogue found');
  } else if (JSON.stringify(JSON.parse(found[1])) !== JSON.stringify(data.catalog)) {
    fail('site/dist/index.html', "the embedded catalogue is not the package's catalogue; run python site/build.py");
  }
} else {
  fail('site/dist/index.html', 'missing; run python site/build.py');
}

// ---------------------------------------------------------- workload cases --

const counts = {};
const exported = {};
const sims = {};
for (const item of data.cases) {
  const where = `case ${item.id} [${item.kind}] ${item.label}`;
  counts[item.kind] = (counts[item.kind] || 0) + 1;
  const doc = decode(item.doc);
  let sim = null;
  let error = null;
  try {
    sim = engine.simulate(doc, catalog);
  } catch (e) {
    if (!(e instanceof engine.InputError)) {
      fail(where, `the engine threw ${e && e.stack ? e.stack : e}`);
      continue;
    }
    error = e;
  }
  checked.decisions += 1;
  const verdict = engine.evaluate(doc, catalog);
  if (verdict.ok !== (sim !== null)) fail(where, 'evaluate() and simulate() disagree on whether the input is valid');

  if (item.expect.ok) {
    if (!sim) {
      fail(where, `the package accepts this, the engine rejects it: ${error.message}`);
      continue;
    }
    compareSim(where, sim, item.expect);
    if (JSON.stringify(verdict.sim) !== JSON.stringify(sim)) fail(where, 'evaluate() and simulate() give different results');
    sims[item.id] = sim;
    try {
      exported[item.id] = engine.toYaml(doc, 'exported by the parity test');
    } catch (e) {
      fail(where, `toYaml threw ${e && e.stack ? e.stack : e}`);
    }
  } else {
    if (sim) {
      fail(where, `the package rejects this (${item.expect.error}), the engine accepts it`);
      continue;
    }
    if (!error.field) fail(where, `the message has no field: ${error.message}`);
    if (item.names !== undefined) {
      if (!error.message.includes(item.names)) fail(where, `the message does not name '${item.names}': ${error.message}`);
      if (!verdict.problems.some((p) => p.message.includes(item.names) && p.field)) {
        fail(where, `evaluate() has no problem naming '${item.names}'`);
      }
    }
  }
}

// ----------------------------------------------------------------- formats --

const formatters = {
  usd: engine.formatUsd,
  count: engine.formatCount,
  days: (x) => engine.fixed(x, 0),
  percent: engine.formatPercent,
  price3: (x) => engine.fixed(x, 3),
  price2: (x) => engine.fixed(x, 2),
};
let tiesWhereToFixedDiffers = 0;
for (const row of data.formats) {
  for (const [name, fn] of Object.entries(formatters)) {
    sameString(`format ${name}(${row.x})`, name, fn(row.x), row[name]);
  }
  if (Math.abs(row.x) < 1e21 && row.x.toFixed(2) !== row.price2) tiesWhereToFixedDiffers += 1;
}

// -------------------------------------------------------------------- text --

for (const row of data.texts) {
  const where = `text ${JSON.stringify(row.text)}`;
  const parsed = engine.parseFloatText(row.text);
  const accepted = parsed !== null && Number.isFinite(parsed);
  checked.decisions += 1;
  if (accepted !== row.ok) fail(where, `the package ${row.ok ? 'accepts' : 'rejects'} this text, the engine does not`);
  if (row.ok && accepted) {
    sameNumber(where, 'value', parsed, row.value);
    sameNumber(where, 'fieldValue', engine.fieldValue(row.text), row.value);
  }
}

// ------------------------------------------------- exported YAML, read back --

const numbers = data.formats.map((row) => row.x).concat([
  0, -0, 1, -1, 0.1, 0.1 + 0.2, 1 / 3, 2 / 3, 1e-7, 1.5e-7, 5e-324, 2.2250738585072014e-308, 1e21, 1e22,
  1.2345e21, 123456789012345680000, 2 ** 53, 2 ** 53 + 2, 1e300, 1.7976931348623157e308, 20000, 0.65, 1e-9,
]);
const work = mkdtempSync(join(tmpdir(), 'mizanbench-parity-'));
let reply;
try {
  const request = join(work, 'exported.json');
  writeFileSync(request, JSON.stringify({
    files: exported,
    numbers: numbers.map((x) => `- ${engine.yamlNumber(x)}\n`).join(''),
  }));
  const python = process.env.PYTHON || 'python';
  reply = JSON.parse(execFileSync(python, [join(here, 'check_yaml.py'), request],
    { encoding: 'utf8', maxBuffer: 1 << 28 }));
} finally {
  rmSync(work, { recursive: true, force: true });
}

let roundTrips = 0;
for (const item of data.cases) {
  if (!(item.id in exported)) continue;
  const where = `case ${item.id} [${item.kind}] ${item.label} / exported YAML`;
  const back = reply.files[item.id];
  const sim = sims[item.id];
  roundTrips += 1;
  if (!back || !back.ok) {
    fail(where, `the package rejects the exported file: ${back ? back.error : 'no reply'}\n${exported[item.id]}`);
    continue;
  }
  sameNumber(where, 'baseline', back.baseline, sim.baseline);
  sim.results.forEach((row, i) => {
    sameString(where, `name ${i + 1}`, back.names[i], row.name);
    sameNumber(where, `monthly_cost ${i + 1}`, back.monthly_cost[i], row.monthly_cost);
    sameNumber(where, `per_request_cost ${i + 1}`, back.per_request_cost[i], row.per_request_cost);
  });
  sameString(where, 'the CLI output', back.cli_text, item.expect.cli_text);
}
numbers.forEach((x, i) => {
  const back = reply.numbers[i];
  const where = `yamlNumber(${x}) = ${engine.yamlNumber(x)}`;
  if (!back || !back.number) fail(where, 'YAML does not read this back as a number');
  else sameNumber(where, 'value', back.value, x);
});

// ------------------------------------------------------------------ report --

console.log(`node ${process.version}; mizanbench ${data.meta.mizanbench} on Python ${data.meta.python}; seed ${data.meta.seed}`);
console.log('workload cases by kind:');
for (const [kind, n] of Object.entries(counts)) console.log(`  ${String(n).padStart(5)}  ${kind}`);
console.log(`  ${String(data.cases.length).padStart(5)}  total`);
console.log(`format values: ${data.formats.length} x ${Object.keys(formatters).length} formats `
  + `(${tiesWhereToFixedDiffers} where toFixed(2) would differ from Python)`);
console.log(`text values: ${data.texts.length}`);
console.log(`exported workload files read back by the package: ${roundTrips}; numbers read back from YAML: ${numbers.length}`);
console.log(`compared: ${checked.decisions} accept/reject decisions, ${checked.numbers} numbers, ${checked.strings} strings`);

if (failures.length) {
  console.error(`\nPARITY FAILED: ${failures.length} difference(s)`);
  for (const line of failures.slice(0, 40)) console.error(`  ${line}`);
  if (failures.length > 40) console.error(`  ... and ${failures.length - 40} more`);
  process.exit(1);
}
console.log('parity: OK');
