// The calculator's page code: it reads the form, hands a workload document to
// engine.js, and shows what comes back. There is no arithmetic and no
// validation rule here; both live in engine.js, which CI compares with the
// mizanbench package. Nothing is stored and nothing is sent: no network
// request, no storage, no inputs in the URL.
//
// site/build.py puts engine.js and this file into one function scope, so the
// engine's functions (evaluate, fieldValue, toYaml, fixed, makeCatalog) are
// used here by name.

const MAX_SCENARIOS = 6;
const WORKLOAD_KEYS = ['requests_per_day', 'avg_input_tokens', 'avg_output_tokens', 'days'];
const TYPES = [['single', 'Single model'], ['mix', 'Mix'], ['cascade', 'Cascade']];
const DASH = '–';

const page = JSON.parse(document.getElementById('mb-example').textContent);
const catalog = makeCatalog(JSON.parse(document.getElementById('mb-catalog').textContent));

// The picker lists models as `mizanbench models` does: by provider, then input price.
const picker = catalog.models
  .map((model, at) => ({ model, at }))
  .sort((a, b) => (a.model.provider < b.model.provider ? -1 : a.model.provider > b.model.provider ? 1
    : (a.model.input - b.model.input) || (a.at - b.at)))
  .map((entry) => entry.model);

const $ = (id) => document.getElementById(id);

function el(tag, attrs, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(attrs || {})) {
    if (value === false || value === null || value === undefined) continue;
    node.setAttribute(key, value === true ? '' : value);
  }
  node.append(...children.filter((child) => child !== null && child !== undefined));
  return node;
}

function icon(path) {
  const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  svg.setAttribute('class', 'ico');
  svg.setAttribute('viewBox', '0 0 16 16');
  svg.setAttribute('aria-hidden', 'true');
  svg.setAttribute('focusable', 'false');
  const shape = document.createElementNS('http://www.w3.org/2000/svg', 'path');
  shape.setAttribute('d', path);
  svg.append(shape);
  return svg;
}

const modelSelect = el('select', { class: 'sel' });
{
  let group = null;
  for (const model of picker) {
    if (!group || group.label !== model.provider) {
      group = el('optgroup', { label: model.provider });
      modelSelect.append(group);
    }
    group.append(el('option', { value: model.name }, `${model.name} (${model.tier})`));
  }
}

// ------------------------------------------------------------------ state --

let nextId = 1;
const newId = () => nextId++;
const state = { w: {}, scens: [] };
let views = {};

const text = (value) => (value === undefined || value === null ? '' : String(value));

function otherModel(taken) {
  const free = picker.find((model) => !taken.includes(model.name));
  return (free || picker[0]).name;
}

function newScenario(model) {
  return { id: newId(), name: '', type: 'single', model, baseline: false, mix: null, tiers: null };
}

function ensureRows(s) {
  if (s.type === 'mix' && !s.mix) {
    s.mix = [{ id: newId(), model: s.model, share: '0.5' },
             { id: newId(), model: otherModel([s.model]), share: '0.5' }];
  }
  if (s.type === 'cascade' && !s.tiers) {
    s.tiers = [{ id: newId(), model: otherModel([s.model]), rate: '0.7' },
               { id: newId(), model: s.model, rate: '' }];
  }
}

function loadDocument(doc) {
  for (const key of WORKLOAD_KEYS) state.w[key] = text(doc.workload[key]);
  state.scens = doc.scenarios.map((scen) => {
    const s = newScenario(picker[0].name);
    s.name = text(scen.name);
    s.type = scen.type;
    s.baseline = Boolean(scen.baseline);
    if (scen.type === 'single') s.model = scen.model;
    if (scen.type === 'mix') {
      s.mix = Object.entries(scen.mix).map(([model, share]) => ({ id: newId(), model, share: text(share) }));
      if (s.mix.length) s.model = s.mix[0].model;
    }
    if (scen.type === 'cascade') {
      s.tiers = scen.tiers.map((tier) => ({ id: newId(), model: tier.model, rate: text(tier.resolve_rate) }));
      if (s.tiers.length) s.model = s.tiers[s.tiers.length - 1].model;
    }
    return s;
  });
  if (state.scens.length && !state.scens.some((s) => s.baseline)) state.scens[0].baseline = true;
}

// The form as a workload document, in the shape the package reads from YAML.
// An empty field is left out, as a missing key; text that is not a number is
// passed on as it is, and the engine refuses it.
function buildDocument() {
  const doc = { workload: {}, scenarios: [] };
  const local = [];
  for (const key of WORKLOAD_KEYS) {
    const value = fieldValue(state.w[key]);
    if (value !== undefined) doc.workload[key] = value;
  }
  for (const s of state.scens) {
    const scen = {};
    if (s.name.trim() !== '') scen.name = s.name.trim();
    scen.type = s.type;
    if (s.type === 'single') {
      scen.model = s.model;
    } else if (s.type === 'mix') {
      scen.mix = {};
      for (const row of s.mix) {
        if (Object.prototype.hasOwnProperty.call(scen.mix, row.model)) {
          // A YAML mapping cannot hold a model twice, so neither can a mix here.
          local.push({ scen: s.id, row: row.id, message: `${row.model} is already in this mix. Use one row for each model.` });
          continue;
        }
        const value = fieldValue(row.share);
        scen.mix[row.model] = value === undefined ? null : value;
      }
    } else {
      scen.tiers = s.tiers.map((row, at) => {
        const tier = { model: row.model };
        const value = fieldValue(row.rate);
        if (at < s.tiers.length - 1 && value !== undefined) tier.resolve_rate = value;
        return tier;
      });
    }
    if (s.baseline) scen.baseline = true;
    doc.scenarios.push(scen);
  }
  return { doc, local };
}

// ----------------------------------------------------------------- render --

function field(label, code, control, id) {
  const lab = el('label', { for: id }, label);
  if (code) lab.append(' ', el('code', null, code));
  control.id = id;
  return el('div', { class: 'fld' }, lab, control);
}

function describe(model) {
  const meta = el('p', { class: 'meta' });
  if (!model) return meta;
  meta.append(`${model.provider}, ${model.tier}. $${fixed(model.input, 3)} in, $${fixed(model.output, 2)} out per 1M tokens. `);
  // A price that was not re-checked says so, in place of its date. build.py
  // decides which entries those are, from their dates, and writes the words.
  const carried = page.carried[model.name];
  if (carried) meta.append(el('span', { class: 'carried' }, carried));
  else meta.append(`Verified ${model.verified || 'on no recorded date'}`);
  if (model.source) meta.append(' (', el('a', { href: model.source, rel: 'noopener' }, 'source'), ')');
  if (!carried) meta.append('.');
  return meta;
}

function defaultName(s) {
  return s.type === 'single' ? `single: ${s.model}` : s.type;
}

function renderRow(s, at, number, row, kind) {
  const view = {};
  const last = at === s.tiers?.length - 1;
  const select = modelSelect.cloneNode(true);
  select.value = row.model;
  select.dataset.row = row.id;
  select.dataset.key = 'model';
  view.model = select;
  const item = el('li', { class: 'tier' });
  const modelField = field(kind === 'cascade' ? `Tier ${at + 1}` : 'Model', null, select, `r${row.id}-model`);
  modelField.classList.add('f-model');
  item.append(modelField);
  if (kind === 'cascade' && last) {
    item.append(el('p', { class: 'rest' }, 'Resolves the rest'));
  } else {
    const input = el('input', {
      class: 'in', type: 'text', inputmode: 'decimal', autocomplete: 'off', spellcheck: 'false',
      'aria-describedby': `r${row.id}-msg`,
    });
    input.value = kind === 'cascade' ? row.rate : row.share;
    input.dataset.row = row.id;
    input.dataset.key = kind === 'cascade' ? 'rate' : 'share';
    view.input = input;
    const numField = kind === 'cascade'
      ? field('Resolved here', 'resolve_rate', input, `r${row.id}-num`)
      : field('Share', '0 to 1', input, `r${row.id}-num`);
    numField.classList.add('f-num');
    item.append(numField);
  }
  const remove = el('button', {
    type: 'button', class: 'icon-btn rm', 'data-act': 'rm-row', 'data-row': row.id, id: `r${row.id}-rm`,
    'aria-label': kind === 'cascade' ? `Remove tier ${at + 1} from scenario ${number}` : `Remove ${row.model} from scenario ${number}`,
  }, icon('M4 4l8 8M12 4l-8 8'));
  view.remove = remove;
  item.append(remove);
  view.meta = describe(catalog.byName.get(row.model));
  view.out = el('p', { class: 'tier-out' });
  view.msg = el('p', { class: 'msg', id: `r${row.id}-msg` });
  item.append(view.meta, view.out, view.msg);
  view.item = item;
  return view;
}

function renderScenario(s, at) {
  const number = at + 1;
  const view = { rows: {} };
  ensureRows(s);

  const radio = el('input', { type: 'radio', name: 'mb-baseline', id: `s${s.id}-base`, 'data-scen': s.id, 'data-key': 'baseline' });
  radio.checked = s.baseline;
  const base = el('label', { class: 'base' }, radio, el('span', null, 'Baseline'));

  const name = el('input', { class: 'in', type: 'text', autocomplete: 'off', spellcheck: 'false', 'data-scen': s.id, 'data-key': 'name' });
  name.value = s.name;
  name.placeholder = defaultName(s);
  view.name = name;
  const nameField = field('Name', null, name, `s${s.id}-name`);
  nameField.classList.add('f-name');

  const type = el('select', { class: 'sel', 'data-scen': s.id, 'data-key': 'type' });
  for (const [value, label] of TYPES) type.append(el('option', { value }, label));
  type.value = s.type;
  const typeField = field('Type', null, type, `s${s.id}-type`);
  typeField.classList.add('f-type');

  const remove = el('button', {
    type: 'button', class: 'icon-btn rm', 'data-act': 'rm-scen', 'data-scen': s.id, 'aria-label': `Remove scenario ${number}`,
  }, icon('M4 4l8 8M12 4l-8 8'));

  const body = el('div', { class: 'scen-body' });
  view.msg = el('p', { class: 'msg scen-msg', id: `s${s.id}-msg` });
  if (s.type === 'single') {
    const select = modelSelect.cloneNode(true);
    select.value = s.model;
    select.dataset.scen = s.id;
    select.dataset.key = 'model';
    view.model = select;
    view.meta = describe(catalog.byName.get(s.model));
    body.append(field('Model', null, select, `s${s.id}-model`), view.meta, view.msg);
  } else {
    const rows = s.type === 'mix' ? s.mix : s.tiers;
    const list = el(s.type === 'cascade' ? 'ol' : 'ul', { class: 'tiers' });
    rows.forEach((row, i) => {
      view.rows[row.id] = renderRow(s, i, number, row, s.type);
      list.append(view.rows[row.id].item);
    });
    body.append(list, view.msg, el('button', {
      type: 'button', class: 'btn btn-line btn-sm add', 'data-act': 'add-row', 'data-scen': s.id, id: `s${s.id}-add`,
    }, s.type === 'mix' ? 'Add model' : 'Add tier'));
  }
  const out = (label, cls) => {
    const value = el('span', { class: cls }, DASH);
    return [el('p', { class: 'o' }, el('span', { class: 'o-l' }, label), value), value];
  };
  const [monthlyBox, monthly] = out('Monthly', 'o-v');
  const [perBox, per] = out('Per request', 'o-v');
  const [tagBox, tag] = out('vs baseline', 'o-v tag');
  view.monthly = monthly;
  view.per = per;
  view.tag = tag;
  view.fill = el('i');
  view.bar = el('div', { class: 'weigh', 'aria-hidden': 'true' }, view.fill);

  view.item = el('li', { class: 'scen' },
    el('fieldset', null,
      el('legend', { class: 'sr' }, `Scenario ${number}`),
      el('div', { class: 'scen-grid' },
        el('div', null, el('div', { class: 'scen-top' }, base, nameField, typeField, remove), body),
        el('div', { class: 'scen-out' }, monthlyBox, perBox, tagBox, view.bar))));
  return view;
}

function renderAll(focusId) {
  const list = $('scens');
  views = {};
  list.replaceChildren(...state.scens.map((s, i) => {
    views[s.id] = renderScenario(s, i);
    return views[s.id].item;
  }));
  $('add-scen').disabled = state.scens.length >= MAX_SCENARIOS;
  if (focusId && $(focusId)) $(focusId).focus();
  update();
}

// ----------------------------------------------------------------- update --

function mark(control, message, at) {
  if (control) control.setAttribute('aria-invalid', 'true');
  if (at && !at.textContent) at.textContent = message;
}

function clearMarks() {
  for (const node of $('calc').querySelectorAll('[aria-invalid]')) node.removeAttribute('aria-invalid');
  for (const node of $('calc').querySelectorAll('.msg')) node.textContent = '';
}

function showProblem(problem) {
  let m;
  if (problem.row !== undefined) {                      // found here, not by the engine
    const row = views[problem.scen].rows[problem.row];
    mark(row.model, problem.message, row.msg);
  } else if ((m = /^workload\.(\w+)$/.exec(problem.field))) {
    mark($(`w-${m[1]}`), problem.message, $(`w-${m[1]}-msg`));
  } else if ((m = /^scenarios\[(\d+)\](?:\.(.*))?$/.exec(problem.field))) {
    const s = state.scens[Number(m[1])];
    const view = views[s.id];
    const rest = m[2] || '';
    let r;
    if ((r = /^tiers\[(\d+)\]\.(\w+)$/.exec(rest)) && s.tiers[Number(r[1])]) {
      const row = view.rows[s.tiers[Number(r[1])].id];
      mark(r[2] === 'model' ? row.model : row.input, problem.message, row.msg);
    } else if ((r = /^mix\[(.*)\]$/.exec(rest)) && s.mix.some((x) => x.model === r[1])) {
      const row = view.rows[s.mix.find((x) => x.model === r[1]).id];
      mark(row.input, problem.message, row.msg);
    } else {
      mark(rest === 'model' ? view.model : null, problem.message, view.msg);
      if (rest === 'mix') for (const row of Object.values(view.rows)) mark(row.input);   // the shares, together, are the problem
    }
  } else {
    mark(null, problem.message, $('scens-msg'));
  }
}

let statusTimer = 0;
function announce(message) {
  clearTimeout(statusTimer);
  statusTimer = setTimeout(() => { $('calc-status').textContent = message; }, 700);
}

function showResults(sim) {
  let top = 0;
  for (const row of sim.results) if (row.monthly_cost > top) top = row.monthly_cost;
  state.scens.forEach((s, i) => {
    const view = views[s.id];
    const row = sim.results[i];
    view.monthly.textContent = row.monthly_text;
    view.per.textContent = row.per_request_text;
    view.tag.textContent = row.tag;
    view.tag.className = 'o-v tag' + (row.tag[0] === '-' ? ' less' : row.tag[0] === '+' ? ' more' : '');
    view.bar.className = 'weigh' + (i === sim.baseline ? ' is-base' : '');
    view.fill.style.width = (top > 0 ? Math.max(0.5, (row.monthly_cost / top) * 100) : 0) + '%';
    const rows = s.type === 'mix' ? s.mix : s.type === 'cascade' ? s.tiers : [];
    rows.forEach((item, j) => {
      const tier = row.tiers[j];
      view.rows[item.id].out.replaceChildren(
        'Reached ', el('b', null, tier.requests_text),
        ', resolved ', el('b', null, tier.resolved_text),
        ', cost ', el('b', null, tier.cost_text), '.');
    });
  });
}

function showNothing() {
  for (const s of state.scens) {
    const view = views[s.id];
    view.monthly.textContent = DASH;
    view.per.textContent = DASH;
    view.tag.textContent = DASH;
    view.tag.className = 'o-v tag';
    view.fill.style.width = '0%';
    for (const row of Object.values(view.rows)) row.out.replaceChildren();
  }
}

function update() {
  const { doc, local } = buildDocument();
  const verdict = evaluate(doc, catalog);
  const flagged = new Set(local.map((problem) => state.scens.findIndex((s) => s.id === problem.scen)));
  const problems = local.concat(verdict.problems.filter((problem) => {
    const m = /^scenarios\[(\d+)\]/.exec(problem.field);
    return !(m && flagged.has(Number(m[1])));
  }));

  clearMarks();
  const copy = $('copy-yaml');
  const full = state.scens.length >= MAX_SCENARIOS ? 'Six scenarios at most.' : '';
  if (problems.length === 0 && verdict.ok) {
    showResults(verdict.sim);
    $('scens-hint').textContent = full;
    $('yaml').textContent = toYaml(doc,
      `Exported from the MizanBench calculator: mizanbench ${page.version}, prices as of ${catalog.as_of}.\n`
      + 'Check it with: mizanbench simulate workload.yaml');
    copy.disabled = false;
    let best = verdict.sim.results[0];
    for (const row of verdict.sim.results) if (row.monthly_cost < best.monthly_cost) best = row;
    const n = verdict.sim.results.length;
    announce(`${n} ${n === 1 ? 'scenario' : 'scenarios'} costed. Lowest monthly cost: ${best.name}, ${best.monthly_text}.`);
  } else {
    showNothing();
    problems.forEach(showProblem);
    $('scens-hint').textContent = ('Nothing is costed until every field is valid, as with the CLI. ' + full).trim();
    $('yaml').textContent = '# Nothing to copy yet. Every field has to be valid first, as with the CLI.';
    copy.disabled = true;
    announce(`Not costed. ${problems[0].message}`);
  }
}

// ----------------------------------------------------------------- events --

const findScen = (id) => state.scens.find((s) => String(s.id) === String(id));

function findRow(id) {
  for (const s of state.scens) {
    for (const rows of [s.mix, s.tiers]) {
      const at = rows ? rows.findIndex((row) => String(row.id) === String(id)) : -1;
      if (at !== -1) return { s, rows, at, row: rows[at] };
    }
  }
  return null;
}

function onInput(event) {
  const target = event.target;
  const key = target.dataset.key;
  if (target.id && target.id.startsWith('w-')) {
    state.w[target.id.slice(2)] = target.value;
    update();
  } else if (target.dataset.row) {
    const found = findRow(target.dataset.row);
    found.row[key] = target.value;
    if (key === 'model') {
      const view = views[found.s.id].rows[found.row.id];
      const fresh = describe(catalog.byName.get(found.row.model));
      view.meta.replaceWith(fresh);
      view.meta = fresh;
      if (found.s.type === 'mix') {
        view.remove.setAttribute('aria-label', `Remove ${found.row.model} from scenario ${state.scens.indexOf(found.s) + 1}`);
      }
    }
    update();
  } else if (target.dataset.scen) {
    const s = findScen(target.dataset.scen);
    if (key === 'baseline') {
      for (const other of state.scens) other.baseline = other === s;
      update();
    } else if (key === 'type') {
      s.type = target.value;
      renderAll(target.id);
    } else if (key === 'model') {
      s.model = target.value;
      const view = views[s.id];
      const fresh = describe(catalog.byName.get(s.model));
      view.meta.replaceWith(fresh);
      view.meta = fresh;
      view.name.placeholder = defaultName(s);
      update();
    } else {
      s[key] = target.value;
      update();
    }
  }
}

function onClick(event) {
  const button = event.target.closest('button[data-act]');
  if (!button) return;
  const act = button.dataset.act;
  if (act === 'rm-scen') {
    const at = state.scens.findIndex((s) => String(s.id) === button.dataset.scen);
    const [gone] = state.scens.splice(at, 1);
    if (gone.baseline && state.scens.length) state.scens[0].baseline = true;
    const next = state.scens[at] || state.scens[at - 1];
    renderAll(next ? `s${next.id}-name` : 'add-scen');
  } else if (act === 'add-row') {
    const s = findScen(button.dataset.scen);
    const rows = s.type === 'mix' ? s.mix : s.tiers;
    const row = { id: newId(), model: otherModel(rows.map((r) => r.model)), share: '0', rate: '' };
    if (s.type === 'cascade' && rows.length && rows[rows.length - 1].rate.trim() === '') rows[rows.length - 1].rate = '0.5';
    rows.push(row);
    renderAll(`r${row.id}-model`);
  } else if (act === 'rm-row') {
    const found = findRow(button.dataset.row);
    found.rows.splice(found.at, 1);
    const next = found.rows[found.at] || found.rows[found.at - 1];
    renderAll(next ? `r${next.id}-model` : `s${found.s.id}-add`);
  }
}

$('calc').addEventListener('input', onInput);
$('calc').addEventListener('change', (event) => {
  if (event.target.type === 'radio') onInput(event);
});
$('calc').addEventListener('click', onClick);

$('add-scen').addEventListener('click', () => {
  if (state.scens.length >= MAX_SCENARIOS) return;
  const s = newScenario(picker[0].name);
  if (!state.scens.length) s.baseline = true;
  state.scens.push(s);
  renderAll(`s${s.id}-name`);
});

$('copy-yaml').addEventListener('click', () => {
  const box = $('yaml');
  const say = (message) => { $('copy-said').textContent = message; };
  const copied = () => {
    say('Copied');
    setTimeout(() => say(''), 2500);
  };
  const byHand = () => {
    const range = document.createRange();
    range.selectNodeContents(box);
    const selection = window.getSelection();
    selection.removeAllRanges();
    selection.addRange(range);
    try {
      if (document.execCommand('copy')) return copied();
    } catch (error) { /* fall through */ }
    say('Select the text below and copy it.');
  };
  if (navigator.clipboard && navigator.clipboard.writeText) navigator.clipboard.writeText(box.textContent).then(copied, byHand);
  else byHand();
});

// ------------------------------------------------------------------ start --

loadDocument(page.doc);
for (const key of WORKLOAD_KEYS) $(`w-${key}`).value = state.w[key];
renderAll();
document.documentElement.classList.add('calc-on');
