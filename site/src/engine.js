// The calculator's arithmetic, validation, number formats and YAML export.
//
// No DOM code. This file follows the mizanbench package operation for
// operation, in the same order: src/mizanbench/pricing.py (cost),
// simulator.py (single, mix, cascade), cli.py (scenarios, baseline, output
// formats) and _numbers.py (input checks). JavaScript numbers are the same
// IEEE 754 doubles as Python floats, so the same operations in the same order
// give the same bits. Do not reorder or "simplify" the arithmetic.
//
// site/tests/parity.mjs compares this file with the package on every CI run.
// site/build.py inlines it into the page with the `export` keywords removed.

export class InputError extends Error {
  // `field` says where the problem is, so the page can show the message there:
  //   workload.<key> | scenarios | scenarios[i] | scenarios[i].<key>
  //   scenarios[i].mix[<model>] | scenarios[i].tiers[j].<key>
  constructor(message, field) {
    super(message);
    this.name = 'InputError';
    this.field = field || '';
  }
}

const WORKLOAD_FIELDS = ['requests_per_day', 'avg_input_tokens', 'avg_output_tokens', 'days'];

const has = (object, key) => Object.prototype.hasOwnProperty.call(object, key);
const isMapping = (v) => v !== null && typeof v === 'object' && !Array.isArray(v);

// Python's truth test, for the JSON-shaped values a workload file can hold.
function truthy(v) {
  if (v === null || v === undefined) return false;
  if (typeof v === 'boolean') return v;
  if (typeof v === 'number') return v !== 0;          // nan is true in Python; -0.0 is false
  if (typeof v === 'string') return v.length > 0;
  if (Array.isArray(v)) return v.length > 0;
  return Object.keys(v).length > 0;
}

// Python's str() of a scenario name. Exact for strings; other types are
// approximated (a workload file's name is text in practice).
function pyStr(v) {
  if (typeof v === 'string') return v;
  if (v === null || v === undefined) return 'None';
  if (v === true) return 'True';
  if (v === false) return 'False';
  return typeof v === 'object' ? JSON.stringify(v) : String(v);
}

// ------------------------------------------------------------ number text --

const SPACE = '[ \\t\\n\\v\\f\\r\\x85\\xa0\\u1680\\u2000-\\u200a\\u2028\\u2029\\u202f\\u205f\\u3000]';
const TRIM = new RegExp('^' + SPACE + '+|' + SPACE + '+$', 'g');
const DIGITS = '\\d(?:_?\\d)*';
const FLOAT_TEXT = new RegExp(
  '^[+-]?(?:' + DIGITS + '(?:\\.(?:' + DIGITS + ')?)?|\\.' + DIGITS + ')(?:[eE][+-]?' + DIGITS + ')?$');
const NON_FINITE_TEXT = /^[+-]?(?:inf|infinity|nan)$/i;

// Unicode decimal digits (Arabic-Indic, fullwidth, ...) as ASCII digits.
// Every run of such digits in Unicode starts at a zero and counts up in tens.
function asciiDigits(text) {
  return text.replace(/\p{Nd}/gu, (ch) => {
    const code = ch.codePointAt(0);
    if (code < 128) return ch;
    let zero = code;
    while (/\p{Nd}/u.test(String.fromCodePoint(zero - 1))) zero -= 1;
    return String((code - zero) % 10);
  });
}

// Python's float(text): a number, or null if `text` is not a number at all.
// "inf" and "nan" are numbers to Python; they come back as non-finite values
// and are refused later, as the package refuses them.
export function parseFloatText(text) {
  const s = asciiDigits(String(text).replace(TRIM, ''));
  if (FLOAT_TEXT.test(s)) return Number(s.replace(/_/g, ''));
  if (NON_FINITE_TEXT.test(s)) {
    if (/nan/i.test(s)) return NaN;
    return s[0] === '-' ? -Infinity : Infinity;
  }
  return null;
}

// What a form field holds: undefined when empty, a number when the text is
// one, and otherwise the text itself (which the checks below then refuse).
export function fieldValue(text) {
  if (String(text).replace(TRIM, '') === '') return undefined;
  const number = parseFloatText(text);
  return number === null ? String(text) : number;
}

// _numbers.finite_float: `value` as a finite number, or an InputError naming it.
function finiteFloat(name, value, field, allowText = true) {
  let number;
  if (typeof value === 'number') {
    number = value;
  } else if (typeof value === 'string' && allowText) {
    number = parseFloatText(value);
    if (number === null) throw new InputError(`${name} must be a number.`, field);
  } else {
    throw new InputError(`${name} must be a number.`, field);
  }
  if (!Number.isFinite(number)) throw new InputError(`${name} must be a finite number.`, field);
  return number;
}

// ---------------------------------------------------------------- catalog --

// `data` is the embedded catalogue: { as_of, models: [{ name, provider,
// input, output, tier, source, verified }] }, with prices in USD per 1M tokens.
export function makeCatalog(data) {
  const byName = new Map();
  for (const model of data.models) byName.set(model.name, model);
  return { as_of: data.as_of, models: data.models, byName };
}

function getModel(catalog, name, field) {
  const model = typeof name === 'string' ? catalog.byName.get(name) : undefined;
  if (!model) throw new InputError(`Unknown model '${pyStr(name)}'. Choose a model from the catalogue.`, field);
  return model;
}

// pricing.ModelPrice.cost: USD for one request.
function cost(price, inputTokens, outputTokens) {
  return (inputTokens * price.input + outputTokens * price.output) / 1000000;
}

// --------------------------------------------------------------- workload --

function workloadProblems(w) {
  const problems = [];
  const values = {};
  for (const key of WORKLOAD_FIELDS) {
    const field = `workload.${key}`;
    try {
      if (!has(w, key) || w[key] === undefined) {
        if (key !== 'days') throw new InputError(`${key} is required.`, field);
        values[key] = 30.0;
      } else {
        values[key] = finiteFloat(key, w[key], field);
      }
      if (values[key] < 0) throw new InputError(`${key} must not be negative.`, field);
      if ((key === 'requests_per_day' || key === 'days') && values[key] === 0) {
        throw new InputError(`${key} must be greater than 0.`, field);
      }
    } catch (error) {
      if (!(error instanceof InputError)) throw error;
      delete values[key];
      problems.push(error);
    }
  }
  if (has(values, 'avg_input_tokens') && has(values, 'avg_output_tokens')
      && values.avg_input_tokens === 0 && values.avg_output_tokens === 0) {
    problems.push(new InputError('avg_input_tokens and avg_output_tokens cannot both be 0.', 'workload.avg_output_tokens'));
  }
  if (has(values, 'requests_per_day') && has(values, 'days')
      && !Number.isFinite(values.requests_per_day * values.days)) {
    problems.push(new InputError('requests_per_day x days is too large to cost.', 'workload.requests_per_day'));
  }
  return { problems, values };
}

// cli.load_workload_file (after the YAML is read) and simulator.Workload.
export function loadWorkload(doc) {
  if (!isMapping(doc)) throw new InputError("Expected a mapping with 'workload' and 'scenarios'.", 'workload');
  if (!isMapping(doc.workload)) throw new InputError("The 'workload' mapping is missing.", 'workload');
  const { problems, values } = workloadProblems(doc.workload);
  if (problems.length) throw problems[0];
  return values;
}

function monthlyRequests(workload) {
  return workload.requests_per_day * workload.days;
}

// -------------------------------------------------------------- simulator --

function checked(result, field) {
  const values = [result.monthly_cost, result.per_request_cost];
  for (const t of result.tiers) values.push(t.cost, t.requests, t.resolved);
  if (!values.every(Number.isFinite)) {
    throw new InputError(
      `Scenario '${result.label}': the computed cost is not a finite number (the workload is too large to cost). `
      + 'Reduce requests_per_day, days or the token averages.', field);
  }
  return result;
}

export function simulateSingle(catalog, workload, model, label, field = '') {
  const price = getModel(catalog, model, `${field}.model`);
  const perReq = cost(price, workload.avg_input_tokens, workload.avg_output_tokens);
  const monthly = perReq * monthlyRequests(workload);
  const tiers = [{ model, requests: monthlyRequests(workload), resolved: monthlyRequests(workload), cost: monthly }];
  return checked({ label: label || `single:${model}`, monthly_cost: monthly, per_request_cost: perReq, tiers }, field);
}

// Python's sum() over floats (3.12 and later): Neumaier's compensated sum.
// Python 3.10 and 3.11 add plainly, so there the last bit of the total can
// differ; that only matters to a mix whose shares sit exactly on the edge of
// the 1e-6 tolerance below.
function pySum(values) {
  if (values.length === 0) return 0;
  let total = 0 + values[0];
  let c = 0.0;
  for (let i = 1; i < values.length; i += 1) {
    const x = values[i];
    const t = total + x;
    if (Math.abs(total) >= Math.abs(x)) c += (total - t) + x;
    else c += (x - t) + total;
    total = t;
  }
  if (c && Number.isFinite(c)) total += c;
  return total;
}

export function simulateMix(catalog, workload, mix, label, field = '') {
  if (!isMapping(mix) || Object.keys(mix).length === 0) {
    throw new InputError("A mix needs at least one 'model: share' entry.", `${field}.mix`);
  }
  const entries = Object.entries(mix);
  for (const [model, share] of entries) {
    const number = finiteFloat(`The mix share for '${model}'`, share, `${field}.mix[${model}]`, false);
    if (!(number >= 0.0 && number <= 1.0)) {
      throw new InputError(`The mix share for '${model}' must be between 0 and 1.`, `${field}.mix[${model}]`);
    }
  }
  const totalShare = pySum(entries.map(([, share]) => share));
  if (Math.abs(totalShare - 1.0) > 1e-6) {
    throw new InputError(`Mix shares must sum to 1 (they sum to ${shortNumber(totalShare)}).`, `${field}.mix`);
  }
  let monthly = 0.0;
  const tiers = [];
  for (const [model, share] of entries) {
    const price = getModel(catalog, model, `${field}.mix[${model}]`);
    const reqs = monthlyRequests(workload) * share;
    const tierCost = cost(price, workload.avg_input_tokens, workload.avg_output_tokens) * reqs;
    tiers.push({ model, requests: reqs, resolved: reqs, cost: tierCost });
    monthly += tierCost;
  }
  const perReq = monthlyRequests(workload) ? monthly / monthlyRequests(workload) : 0.0;
  return checked({ label: label || 'mix', monthly_cost: monthly, per_request_cost: perReq, tiers }, field);
}

export function simulateCascade(catalog, workload, tiers, label, field = '') {
  if (!Array.isArray(tiers) || tiers.length === 0) {
    throw new InputError('A cascade needs at least one tier.', `${field}.tiers`);
  }
  tiers.forEach((tier, i) => {
    if (!isMapping(tier) || !has(tier, 'model')) {
      throw new InputError(`Cascade tier ${i + 1} needs a model.`, `${field}.tiers[${i}].model`);
    }
  });
  let remaining = monthlyRequests(workload);
  let monthly = 0.0;
  const results = [];
  tiers.forEach((tier, i) => {
    const model = tier.model;
    const price = getModel(catalog, model, `${field}.tiers[${i}].model`);
    const final = i === tiers.length - 1;
    const rateField = `${field}.tiers[${i}].resolve_rate`;
    const rateName = `resolve_rate (cascade tier ${i + 1}, ${model})`;
    let rate;
    if (final) {
      if (has(tier, 'resolve_rate')) finiteFloat(rateName, tier.resolve_rate, rateField);  // checked, then ignored
      rate = 1.0;
    } else {
      if (!has(tier, 'resolve_rate')) {
        throw new InputError(`Cascade tier ${i + 1} (${model}) needs a resolve_rate between 0 and 1.`, rateField);
      }
      rate = finiteFloat(rateName, tier.resolve_rate, rateField);
      if (!(rate >= 0.0 && rate <= 1.0)) {
        throw new InputError(`${rateName} must be between 0 and 1.`, rateField);
      }
    }
    const tierCost = cost(price, workload.avg_input_tokens, workload.avg_output_tokens) * remaining;
    const resolved = remaining * rate;
    results.push({ model, requests: remaining, resolved, cost: tierCost });
    monthly += tierCost;
    remaining -= resolved;
  });
  const perReq = monthlyRequests(workload) ? monthly / monthlyRequests(workload) : 0.0;
  return checked({ label: label || 'cascade', monthly_cost: monthly, per_request_cost: perReq, tiers: results }, field);
}

// -------------------------------------------------------------- scenarios --

// cli.validate_scenarios.
export function validateScenarios(scenarios) {
  if (!Array.isArray(scenarios) || scenarios.length === 0) {
    throw new InputError('scenarios: add at least one scenario.', 'scenarios');
  }
  scenarios.forEach((scen, i) => {
    if (!isMapping(scen) || !has(scen, 'type')) {
      throw new InputError(`Scenario ${i + 1} needs a type.`, `scenarios[${i}].type`);
    }
  });
  const baselines = scenarios.filter((scen) => truthy(scen.baseline));
  if (baselines.length > 1) {
    throw new InputError(`Only one scenario may be the baseline (found ${baselines.length}).`, 'scenarios');
  }
}

function requireKey(scen, key, kind, field) {
  if (!has(scen, key)) throw new InputError(`This ${kind} scenario is missing '${key}'.`, `${field}.${key}`);
  return scen[key];
}

// One pass of the loop in cli.run_scenarios.
export function runScenario(catalog, workload, scen, index) {
  const field = `scenarios[${index}]`;
  const kind = scen.type;
  let name;
  let result;
  if (kind === 'single') {
    const model = requireKey(scen, 'model', kind, field);
    name = has(scen, 'name') ? scen.name : `single: ${pyStr(model)}`;
    result = simulateSingle(catalog, workload, model, pyStr(name), field);
  } else if (kind === 'mix') {
    name = has(scen, 'name') ? scen.name : 'mix';
    result = simulateMix(catalog, workload, requireKey(scen, 'mix', kind, field), pyStr(name), field);
  } else if (kind === 'cascade') {
    const tiers = requireKey(scen, 'tiers', kind, field);
    if (!Array.isArray(tiers)) throw new InputError("A cascade's 'tiers' must be a list.", `${field}.tiers`);
    name = has(scen, 'name') ? scen.name : 'cascade';
    result = simulateCascade(catalog, workload, tiers, pyStr(name), field);
  } else {
    throw new InputError(`Unknown scenario type: ${pyStr(kind)}. Use single, mix or cascade.`, `${field}.type`);
  }
  return { name: pyStr(name), type: kind, result, is_baseline: truthy(scen.baseline) };
}

// cli.run_scenarios: every scenario, and which one is the baseline.
export function runScenarios(catalog, workload, scenarios) {
  validateScenarios(scenarios);
  const results = [];
  let baseline = -1;
  scenarios.forEach((scen, i) => {
    results.push(runScenario(catalog, workload, scen, i));
    if (truthy(scen.baseline)) baseline = i;
  });
  if (baseline === -1) baseline = 0;
  return { results, baseline };
}

// ---------------------------------------------------------------- formats --

const scratch = new DataView(new ArrayBuffer(8));

// |x| * 10**digits rounded to an integer, exact ties going to the even
// neighbour, as Python's format() does. (Number.prototype.toFixed sends exact
// ties up: it gives 0.13 for 0.125 and 3 for 2.5, where Python gives 0.12 and 2.)
function scaledInteger(x, digits) {
  scratch.setFloat64(0, x);
  const high = scratch.getUint32(0);
  const low = scratch.getUint32(4);
  const exponent = (high >>> 20) & 0x7ff;
  let mantissa = (BigInt(high & 0xfffff) << 32n) | BigInt(low);
  let power;                                           // |x| = mantissa * 2**power
  if (exponent === 0) {
    power = -1074;
  } else {
    mantissa |= 1n << 52n;
    power = exponent - 1075;
  }
  const scaled = mantissa * 10n ** BigInt(digits);
  if (power >= 0) return scaled << BigInt(power);
  const shift = BigInt(-power);
  let n = scaled >> shift;
  const rest = scaled - (n << shift);
  const half = 1n << (shift - 1n);
  if (rest > half || (rest === half && (n & 1n) === 1n)) n += 1n;
  return n;
}

// Python's format(x, '.<digits>f'), or ',.<digits>f' when `comma` is true.
export function fixed(x, digits, comma = false) {
  if (Number.isNaN(x)) return 'nan';
  if (!Number.isFinite(x)) return x < 0 ? '-inf' : 'inf';
  const negative = x < 0 || Object.is(x, -0);
  let text = scaledInteger(x, digits).toString();
  let fraction = '';
  if (digits > 0) {
    text = text.padStart(digits + 1, '0');
    fraction = '.' + text.slice(-digits);
    text = text.slice(0, -digits);
  }
  if (comma) text = text.replace(/\B(?=(\d{3})+(?!\d))/g, ',');
  return (negative ? '-' : '') + text + fraction;
}

// cli._fmt_usd.
export function formatUsd(x) {
  return x >= 0.01 ? '$' + fixed(x, 2, true) : '$' + fixed(x, 6);
}

// Python's format(x, ',.0f'): a count.
export function formatCount(x) {
  return fixed(x, 0, true);
}

// Python's format(x, '.1%'): the value is multiplied by 100 first, as a float.
export function formatPercent(x) {
  return fixed(x * 100, 1) + '%';
}

// A short form for messages only (never for results).
function shortNumber(x) {
  return String(Number(x.toPrecision(12)));
}

const length = (text) => Array.from(text).length;     // Python's len(): code points
const padEnd = (text, width) => text + ' '.repeat(Math.max(0, width - length(text)));
const padStart = (text, width) => ' '.repeat(Math.max(0, width - length(text))) + text;

// --------------------------------------------------------------- simulate --

// cli.cmd_simulate, as data: every number the CLI computes and every string
// it prints. Throws the first InputError, as the CLI stops at the first.
export function simulate(doc, catalog) {
  const workload = loadWorkload(doc);
  const { results, baseline } = runScenarios(catalog, workload, doc.scenarios);
  return report(catalog, workload, results, baseline);
}

function report(catalog, workload, results, baseline) {
  const base = results[baseline].result;
  const rows = results.map(({ name, type, result, is_baseline }, i) => {
    // SimResult.savings_vs
    const saved = base.monthly_cost - result.monthly_cost;
    const frac = base.monthly_cost ? saved / base.monthly_cost : 0.0;
    const tag = i === baseline ? 'baseline'
      : saved > 0 ? '-' + formatPercent(frac) : '+' + formatPercent(-frac);
    return {
      name,
      type,
      is_baseline,
      monthly_cost: result.monthly_cost,
      per_request_cost: result.per_request_cost,
      saved,
      frac,
      monthly_text: formatUsd(result.monthly_cost),
      per_request_text: formatUsd(result.per_request_cost),
      tag,
      tiers: result.tiers.map((t) => ({
        model: t.model,
        requests: t.requests,
        resolved: t.resolved,
        cost: t.cost,
        requests_text: formatCount(t.requests),
        resolved_text: formatCount(t.resolved),
        cost_text: formatUsd(t.cost),
      })),
    };
  });
  return {
    as_of: catalog.as_of,
    workload: {
      requests_per_day: workload.requests_per_day,
      avg_input_tokens: workload.avg_input_tokens,
      avg_output_tokens: workload.avg_output_tokens,
      days: workload.days,
      monthly_requests: monthlyRequests(workload),
      requests_per_day_text: formatCount(workload.requests_per_day),
      days_text: fixed(workload.days, 0),
      avg_input_tokens_text: formatCount(workload.avg_input_tokens),
      avg_output_tokens_text: formatCount(workload.avg_output_tokens),
    },
    baseline,
    results: rows,
  };
}

// The text `mizanbench simulate` prints for a result of simulate().
export function cliText(sim) {
  const w = sim.workload;
  const lines = [
    `MizanBench cost simulation  (pricing as of ${sim.as_of})`,
    `workload: ${w.requests_per_day_text} req/day x ${w.days_text} days, `
      + `${w.avg_input_tokens_text} in / ${w.avg_output_tokens_text} out tokens avg`,
    '',
  ];
  const width = Math.max(...sim.results.map((r) => length(r.name))) + 2;
  lines.push(`${padEnd('scenario', width)} ${padStart('monthly', 12)} ${padStart('per-request', 12)} ${padStart('vs baseline', 14)}`);
  lines.push('-'.repeat(width + 42));
  for (const r of sim.results) {
    lines.push(`${padEnd(r.name, width)} ${padStart(r.monthly_text, 12)} ${padStart(r.per_request_text, 12)} ${padStart(r.tag, 14)}`);
  }
  lines.push('', 'Detail (cascade/mix tiers):');
  for (const r of sim.results) {
    if (r.tiers.length > 1) {
      lines.push(`  ${r.name}:`);
      for (const t of r.tiers) {
        lines.push(`    ${padEnd(t.model, 24)} reached ${padStart(t.requests_text, 12)}  resolved ${padStart(t.resolved_text, 12)}  cost ${t.cost_text}`);
      }
    }
  }
  return lines.join('\n') + '\n';
}

// For the page: the same decision as simulate(), but with every problem
// found, so each can be shown at its own field. `ok` is true exactly when
// simulate() would not throw.
export function evaluate(doc, catalog) {
  const problems = [];
  let workload = null;
  if (!isMapping(doc) || !isMapping(doc.workload)) {
    try { loadWorkload(doc); } catch (error) { problems.push(error); }
  } else {
    const found = workloadProblems(doc.workload);
    problems.push(...found.problems);
    if (!found.problems.length) workload = found.values;
  }
  const scenarios = isMapping(doc) ? doc.scenarios : undefined;
  let listOk = true;
  try {
    validateScenarios(scenarios);
  } catch (error) {
    if (!(error instanceof InputError)) throw error;
    listOk = false;
    problems.push(error);
  }
  const results = [];
  let baseline = -1;
  if (Array.isArray(scenarios)) {
    // Without a valid workload the scenarios are still checked, against a
    // stand-in, so that their own problems show at the same time.
    const stand = workload || { requests_per_day: 1, avg_input_tokens: 1, avg_output_tokens: 1, days: 1 };
    scenarios.forEach((scen, i) => {
      if (!isMapping(scen) || !has(scen, 'type')) return;   // already reported by validateScenarios
      try {
        results.push(runScenario(catalog, stand, scen, i));
        if (truthy(scen.baseline)) baseline = i;
      } catch (error) {
        if (!(error instanceof InputError)) throw error;
        problems.push(error);
      }
    });
  }
  if (problems.length || !workload || !listOk) return { ok: false, problems };
  if (baseline === -1) baseline = 0;
  return { ok: true, problems: [], sim: report(catalog, workload, results, baseline) };
}

// ------------------------------------------------------------------- YAML --

// A number written so that YAML reads back the same double. JavaScript's own
// text is the shortest that round-trips; YAML 1.1 (PyYAML) only takes it as a
// number if an exponent form has a decimal point and a signed exponent.
export function yamlNumber(x) {
  if (Object.is(x, -0)) return '-0.0';
  const text = String(x);
  const at = text.indexOf('e');
  if (at === -1) return text;
  const mantissa = text.slice(0, at);
  return (mantissa.includes('.') ? mantissa : mantissa + '.0') + text.slice(at);
}

// A YAML double-quoted string.
export function yamlString(text) {
  let out = '"';
  for (const ch of String(text)) {
    const code = ch.codePointAt(0);
    if (ch === '"') out += '\\"';
    else if (ch === '\\') out += '\\\\';
    else if (code >= 0x20 && code < 0x7f) out += ch;
    else if (code > 0xa0 && code !== 0x2028 && code !== 0x2029 && code !== 0xfeff
             && !(code >= 0xd800 && code <= 0xdfff) && code !== 0xfffe && code !== 0xffff) out += ch;
    else if (code <= 0xffff) out += '\\u' + code.toString(16).padStart(4, '0');
    else out += '\\U' + code.toString(16).padStart(8, '0');
  }
  return out + '"';
}

const PLAIN_NAME = /^[A-Za-z][A-Za-z0-9._-]*$/;
const YAML_WORDS = /^(?:y|n|yes|no|on|off|true|false|null)$/i;
const yamlName = (name) => (PLAIN_NAME.test(name) && !YAML_WORDS.test(name) ? name : yamlString(name));

// The current inputs as a workload file the CLI accepts. `doc` must be one
// that simulate() accepts; `note` is an optional comment for the first lines.
export function toYaml(doc, note = '') {
  const workload = loadWorkload(doc);
  const lines = [];
  for (const line of note ? note.split('\n') : []) lines.push(`# ${line}`.trimEnd());
  lines.push('workload:');
  for (const key of WORKLOAD_FIELDS) lines.push(`  ${key}: ${yamlNumber(workload[key])}`);
  lines.push('', 'scenarios:');
  for (const scen of doc.scenarios) {
    const body = [];
    if (has(scen, 'name')) body.push(`name: ${yamlString(scen.name)}`);
    body.push(`type: ${scen.type}`);
    if (scen.type === 'single') {
      body.push(`model: ${yamlName(scen.model)}`);
    } else if (scen.type === 'mix') {
      body.push('mix:');
      for (const [model, share] of Object.entries(scen.mix)) body.push(`  ${yamlName(model)}: ${yamlNumber(share)}`);
    } else {
      body.push('tiers:');
      scen.tiers.forEach((tier, i) => {
        const rate = i < scen.tiers.length - 1
          ? `, resolve_rate: ${yamlNumber(finiteFloat('resolve_rate', tier.resolve_rate, ''))}` : '';
        body.push(`  - { model: ${yamlName(tier.model)}${rate} }`);
      });
    }
    if (truthy(scen.baseline)) body.push('baseline: true');
    lines.push(`  - ${body[0]}`);
    for (const line of body.slice(1)) lines.push(`    ${line}`);
  }
  return lines.join('\n') + '\n';
}
