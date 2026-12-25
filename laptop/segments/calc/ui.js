// The Shop calculator screen. Every number comes from formulas.py on the laptop; this page only asks and shows.
const CSS = `.cz{display:grid;gap:20px}.cz .two{display:grid;gap:20px;align-items:start}@media (min-width:1000px){.cz .two{grid-template-columns:minmax(0,1fr) minmax(0,1fr)}}
.cz .grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(138px,1fr));gap:14px;align-items:end}.cz .full{grid-column:1/-1}.cz .unit input{max-width:none}.cz .big{font:680 38px/1.1 var(--head);overflow-wrap:anywhere}
.cz .out{display:grid;gap:14px}.cz .out h2{margin:0;color:var(--soft);font-size:17px;font-weight:550}.cz .draw{display:block;width:100%;height:190px;color:var(--link)}.cz .draw path{fill:none;stroke:currentColor}
.cz .scroll{overflow-x:auto}.cz table{border-collapse:collapse;width:100%;font-variant-numeric:tabular-nums}.cz th{font-weight:550;color:var(--soft);font-size:15px;text-align:left;padding:4px 6px 4px 0;vertical-align:bottom}.cz td{padding:3px 6px 3px 0}
.cz .res td,.cz .res th{text-align:right;padding:6px 0 6px 12px;border-top:1px solid var(--line);white-space:nowrap}.cz .res :first-child{text-align:left;padding-left:0}.cz .res tr:first-child>*{border:0}.cz .res .sum>*{font-weight:680;color:var(--ink);font-size:18px}
.cz td input{min-width:74px}.cz td input.name{min-width:172px}.cz td select{min-width:150px}.cz .why{margin:0;padding-left:20px;color:var(--soft);font-size:16px}.cz .why li+li{margin-top:5px}.cz .warn p+p{margin-top:6px}.cz .btn{white-space:nowrap;overflow-wrap:normal}.cz .old{opacity:.5}`;
const SHEETS = [['', 'Pick a size'], ['1000x2000', '1000 × 2000'], ['1250x2500', '1250 × 2500'], ['1500x3000', '1500 × 3000'], ['2000x4000', '2000 × 4000']];
const FIRST = {
  tab: 'bend',
  bend: { legs: ['', ''], angles: ['90'], turns: ['up'], dims: 'outside' }, spin: { shape: 'cup', datum: 'inner' }, weight: { shape: 'plate' },
  cost: { cut: 'rect', gap: '', edge: '', qty: '1, 10, 100', ops: [{}, {}] }, test: { angle: '90' },
};
const PIECES = { plate: [['a', 'Length'], ['b', 'Width'], ['t', 'Thickness']], disc: [['d', 'Diameter'], ['t', 'Thickness'], ['bore', 'Hole in the middle']], round: [['d', 'Diameter'], ['l', 'Length']],
  tube: [['d', 'Outside diameter'], ['t', 'Wall'], ['l', 'Length']], square: [['a', 'Side'], ['l', 'Length']], hex: [['a', 'Across flats'], ['l', 'Length']],
  box: [['a', 'Height'], ['b', 'Width'], ['t', 'Wall'], ['l', 'Length']], angle: [['a', 'First leg'], ['b', 'Second leg'], ['t', 'Thickness'], ['l', 'Length']], volume: [['volume', 'Volume', 'cm³']] };

export default async function (el, { lib: { h, fill, add, act, toast, go, api: core }, api }) {
  let tab, n = 0;
  const copy = x => JSON.parse(JSON.stringify(x));
  const st = (() => { try { return { ...copy(FIRST), ...JSON.parse(localStorage.getItem('calc') || '{}') }; } catch { return copy(FIRST); } })();
  const save = () => { try { localStorage.setItem('calc', JSON.stringify(st)); } catch { /* private window */ } };
  let T = await api('tables');
  const body = h('div', { class: 'cz' });
  const names = { bend: 'Bends', spin: 'Spinning', weight: 'Weight', cost: 'Cost', tables: 'My tables' };
  const tabs = h('div', { class: 'pick', role: 'radiogroup', 'aria-label': 'What to calculate' });
  const open = t => { st.tab = tab = t; save(); fill(tabs, Object.entries(names).map(([k, l]) => h('label', {}, h('input', { type: 'radio', name: 'calc-tab', checked: k === t, onchange: () => open(k) }), h('span', {}, l))));
    fill(body, t === 'tables' ? tablesPage() : page(t)); };

  // ---- small parts of a form; o is the object that holds the values
  const field = (label, input, unit, help, cls) => { input.id ||= 'cz' + (++n); return h('div', { class: 'field ' + (cls || '') }, h('label', { for: input.id }, label), unit ? h('div', { class: 'unit' }, input, h('span', {}, unit)) : input, help && h('p', { class: 'help' }, help)); };
  const text = (o, k, ch, x = {}) => h('input', { type: 'text', inputMode: x.words ? undefined : 'decimal', autocomplete: 'off', value: o[k] ?? '', placeholder: x.placeholder || '', 'aria-label': x.name, class: x.cls, oninput: e => { o[k] = e.target.value; ch(); } });
  const F = (o, k, label, ch, x = {}) => field(label, text(o, k, ch, x), x.unit === undefined ? 'mm' : x.unit, x.help, x.cls);
  const choose = (o, k, opts, ch, name) => h('select', { 'aria-label': name, onchange: e => { o[k] = e.target.value; ch(); } }, opts.map(([v, l]) => h('option', { value: v, selected: v === (o[k] ?? '') }, l)));
  const buttons = (o, k, opts, ch, name) => { const id = 'cz' + (++n); return h('div', { class: 'pick full', role: 'radiogroup', 'aria-label': name }, opts.map(([v, l]) => h('label', {}, h('input', { type: 'radio', name: id, checked: v === o[k], onchange: () => { o[k] = v; ch(); } }), h('span', {}, l)))); };
  const mat = (o, ch) => { if (!T.materials.some(m => m.name === o.material)) o.material = T.materials[0].name; return field('Material', choose(o, 'material', T.materials.map(m => [m.name, m.name]), ch), '', null, 'full'); };

  // ---- a calculator: form on the left, the answer on the right, worked out again after every change
  function page(what) {
    const o = st[what], form = h('div', { class: 'grid' }), out = h('div', { class: 'out plate', 'aria-live': 'polite' }), past = h('div', {});
    let timer, turn = 0, last;
    const work = async () => {
      const mine = ++turn;
      try { last = await api('work', { what, inputs: o }); if (mine === turn) { out.classList.remove('old'); show(what, o, last, out); } }
      catch (e) { if (mine === turn) { last = null; out.classList.remove('old'); fill(out, h('h2', {}, names[what]), h('p', { class: 'soft' }, e.message + '.')); } }
    };
    const change = () => { save(); out.classList.add('old'); clearTimeout(timer); timer = setTimeout(work, 250); };
    const again = () => { fill(form, FORMS[what](o, change, again)); change(); };
    again();
    core(`jobs?limit=40&kind=calc`).then(js => {
      const kept = js.filter(j => j.params?.what === what && j.params.inputs);
      if (kept.length) fill(past, field('Start from one you kept', h('select', { onchange: e => { const j = kept[e.target.value]; if (j) { for (const k in o) delete o[k]; Object.assign(o, copy(FIRST[what]), copy(j.params.inputs)); again(); } } },
        h('option', { value: '' }, 'Pick one'), kept.map((j, i) => h('option', { value: i }, j.text)))));
    }).catch(() => {});
    return h('div', { class: 'two' }, h('div', { style: 'display:grid;gap:16px' }, past, form,
      h('div', { class: 'row' }, h('button', { class: 'btn quiet', style: 'padding-left:0', onclick: () => { for (const k in o) delete o[k]; Object.assign(o, copy(FIRST[what])); again(); } }, 'Clear the form'))), out);
  }

  const rateOf = p => String(T.rates.find(r => r.name === p.name)?.rate ?? 'not set');
  const FORMS = {
    bend: (o, ch, again) => [mat(o, ch), F(o, 'thickness', 'Sheet thickness', ch), F(o, 'radius', 'Inner radius', ch, { placeholder: '= sheet' }), F(o, 'v', 'Die opening V', ch, { placeholder: '8 × s' }), F(o, 'width', 'Width of the part', ch),
      field('Legs are measured', choose(o, 'dims', [['outside', 'Outside'], ['corner', 'Outside, to the corner point'], ['inside', 'Inside']], ch), '', o.angles.some(a => +a > 90) && 'Above 90° “outside” means the outermost edge of the bend.', 'full'),
      h('div', { class: 'full scroll' }, h('table', {}, h('tr', {}, ['Leg', 'Length, mm', 'then bends by, °', ''].map(x => h('th', {}, x))), o.legs.map((_, i) => h('tr', {}, h('td', {}, i + 1),
        h('td', {}, text(o.legs, i, ch, { name: `Leg ${i + 1}, length` })), i < o.legs.length - 1 && [h('td', {}, text(o.angles, i, ch, { name: `Bend ${i + 1}, degrees` })), h('td', {}, choose(o.turns, i, [['up', 'up'], ['down', 'down']], ch, `Bend ${i + 1}, direction`))])))),
      h('div', { class: 'row full' }, o.legs.length < 20 && h('button', { class: 'btn', onclick: () => { o.legs.push(''); o.angles.push('90'); o.turns.push('up'); again(); } }, 'Add a leg'),
        o.legs.length > 2 && h('button', { class: 'btn quiet', onclick: () => { o.legs.pop(); o.angles.pop(); o.turns.pop(); again(); } }, 'Remove the last')),
      F(o, 'k', 'Own K-factor', ch, { unit: '', placeholder: T.method === 'DIN 6935' ? 'from the table or DIN' : String(T.k), cls: 'full', help: 'Leave it empty to use your bend table, and ' + (T.method === 'DIN 6935' ? 'DIN 6935' : 'K ' + T.k) + ' where the table has no row.' })],
    spin: (o, ch, again) => [buttons(o, 'shape', [['cup', 'Cup'], ['cone', 'Cone'], ['dome', 'Dome'], ['steps', 'Own shape']], again, 'Shape'), mat(o, ch), F(o, 'thickness', 'Sheet thickness', ch),
      o.shape !== 'steps' ? [F(o, 'rim', o.shape === 'cone' ? 'Diameter at the rim' : 'Diameter', ch), o.shape === 'cone' && F(o, 'bottom', 'Flat bottom to the corner', ch, { placeholder: '0 = point' }), F(o, 'depth', 'Depth', ch, { placeholder: o.shape === 'dome' ? 'half sphere' : '' }),
        o.shape !== 'dome' && F(o, 'radius', 'Inner corner radius', ch, { placeholder: '= sheet' })]
        : field('Bottom to rim, one point per line: diameter, height, inner corner radius', h('textarea', { rows: 5, value: o.steps || '', placeholder: '60 0 5\n80 40 3\n160 60 10\n200 120', oninput: e => { o.steps = e.target.value; ch(); } }), '', null, 'full'),
      F(o, 'flange', 'Flange diameter', ch, { placeholder: 'none' }), F(o, 'hole', 'Hole in the bottom', ch, { placeholder: 'none' }), F(o, 'trim', 'Trim allowance at the rim', ch, { placeholder: '0' }), F(o, 'wall', 'Wall after spinning', ch, { placeholder: '= sheet' }),
      field('Sizes are measured', choose(o, 'datum', [['inner', 'Inside (on the mandrel)'], ['outer', 'Outside']], ch), '', null, 'full')],
    weight: (o, ch, again) => [field('Shape', choose(o, 'shape', Object.entries(T.shapes), again), '', o.shape === 'volume' && 'Copy the volume from your CAD program.', 'full'), mat(o, ch),
      PIECES[o.shape].map(([k, l, u]) => F(o, k, l, ch, { unit: u || 'mm' })), ['plate', 'disc'].includes(o.shape) && [F(o, 'holes', 'Number of holes', ch, { unit: '', placeholder: '0' }), F(o, 'hole_d', 'Hole diameter', ch)], F(o, 'count', 'Pieces', ch, { unit: '', placeholder: '1' })],
    cost: (o, ch, again) => [F(o, 'name', 'Part', ch, { unit: '', words: true, placeholder: 'Name or drawing number', cls: 'full' }), field('Material is cut from', choose(o, 'cut', [['rect', 'A sheet, rectangular blanks'], ['disc', 'A sheet, round blanks'], ['weight', 'Something else, I know the weight'], ['none', 'The customer brings it']], again), '', null, 'full'),
      o.cut !== 'none' && [mat(o, () => { o.price = ''; again(); }), F(o, 'price', 'Price per kg', ch, { unit: T.currency, placeholder: String(T.materials.find(m => m.name === o.material)?.price ?? 'not set') })],
      o.cut === 'weight' && F(o, 'gross', 'Bought per part', ch, { unit: 'kg' }),
      ['rect', 'disc'].includes(o.cut) && [F(o, 'thickness', 'Sheet thickness', ch), o.cut === 'disc' ? F(o, 'd', 'Blank diameter', ch) : [F(o, 'a', 'Blank length', ch), F(o, 'b', 'Blank width', ch)],
        field('Sheet', choose({ v: SHEETS.some(s => s[0] === `${o.sheet_w}x${o.sheet_l}`) ? `${o.sheet_w}x${o.sheet_l}` : '' }, 'v', SHEETS, () => {}), ''), F(o, 'sheet_w', 'Sheet width', ch), F(o, 'sheet_l', 'Sheet length', ch), F(o, 'gap', 'Gap between parts', ch, { placeholder: '0' }), F(o, 'edge', 'Unused edge', ch, { placeholder: '0' })],
      h('div', { class: 'full scroll' }, h('table', {}, h('tr', {}, ['Work', 'Set-up, min', 'Per part, min', `${T.currency} per hour`].map(x => h('th', {}, x))), o.ops.map((p, i) => h('tr', {}, h('td', {}, (() => { const x = text(p, 'name', ch, { words: true, name: `Step ${i + 1}`, cls: 'name', placeholder: ['Laser', 'Press brake', 'Spinning', 'Welding'][i] || '' }); x.setAttribute('list', 'cz-rates'); x.addEventListener('input', () => { x.closest('tr').querySelector('.rate').placeholder = rateOf(p); }); return x; })()),
        ['setup', 'run'].map(k => h('td', {}, text(p, k, ch, { name: `Step ${i + 1}, ${k === 'run' ? 'minutes per part' : 'set-up minutes'}` }))), h('td', {}, text(p, 'rate', ch, { name: `Step ${i + 1}, rate per hour`, cls: 'rate', placeholder: rateOf(p) })))))),
      h('datalist', { id: 'cz-rates' }, T.rates.map(r => h('option', { value: r.name }))), h('div', { class: 'row full' }, h('button', { class: 'btn', onclick: () => { o.ops.push({}); again(); } }, 'Add a step')),
      F(o, 'each', 'Bought-in per part', ch, { unit: T.currency, placeholder: '0' }), F(o, 'once', 'One-time cost (tools)', ch, { unit: T.currency, placeholder: '0' }), F(o, 'overhead', 'Overhead', ch, { unit: '%', placeholder: String(T.overhead ?? 0) }), F(o, 'markup', 'Markup', ch, { unit: '%', placeholder: String(T.markup ?? 0) }),
      F(o, 'qty', 'Quantities', ch, { unit: '', words: true, cls: 'full' })],
  };
  body.addEventListener('change', e => {                     // a standard sheet fills in both sizes
    const m = tab === 'cost' && e.target.tagName === 'SELECT' && /^(\d+)x(\d+)$/.exec(e.target.value);
    if (m) { Object.assign(st.cost, { sheet_w: m[1], sheet_l: m[2] }); open('cost'); }
  });

  function drawing(s) {
    if (!s) return null;
    const p = (more = {}) => h('path', { d: s.d, 'stroke-width': s.w, ...more });
    return h('svg', { class: 'draw', viewBox: s.box, role: 'img', 'aria-label': 'Cross-section, to scale' }, p(), s.mirror && p({ transform: 'scale(-1 1)' }));
  }
  function show(what, o, r, out) {
    const use = more => () => { Object.assign(st.cost, { material: r.material, thickness: String(r.thickness ?? '') }, more); open('cost'); };
    fill(out, h('div', {}, h('h2', {}, r.main[0]), h('div', { class: 'big' }, r.main[1])), drawing(r.sketch), r.warn.length > 0 && h('div', { class: 'warn' }, r.warn.map(w => h('p', {}, w))),
      r.rows && h('div', { class: 'scroll' }, h('table', { class: 'res' }, h('tr', {}, h('th', {}, `Per part, ${r.currency}`), r.rows.map(x => h('th', {}, `${x.qty} pc${x.qty > 1 ? 's' : ''}`))),
        ['Material', 'Work', 'Set-up', 'Other', 'Overhead', 'Cost each', 'Price each', 'Total'].filter(k => k.length > 9 || r.rows.some(x => x[k])).map(k => h('tr', { class: k === 'Price each' ? 'sum' : '' }, h('th', {}, k === 'Total' ? 'Whole order' : k), r.rows.map(x => h('td', {}, x[k].toFixed(2))))))),
      h('dl', { class: 'facts' }, r.facts.map(([k, v]) => h('div', {}, h('dt', {}, k), h('dd', {}, v)))), h('ul', { class: 'why' }, r.notes.map(x => h('li', {}, x))),
      h('div', { class: 'row' }, h('button', { class: 'btn main', onclick: act(async () => { const j = await api('keep', { what, inputs: o }); toast('Kept'); go('#/jobs/' + j.job); }) }, 'Keep it'),
        what === 'bend' && h('button', { class: 'btn', onclick: use({ cut: 'rect', a: String(r.flat), b: String(r.width ?? '') }) }, 'Work out the cost'), what === 'spin' && h('button', { class: 'btn', onclick: use({ cut: 'disc', d: String(r.cut) }) }, 'Work out the cost'),
        what === 'weight' && h('button', { class: 'btn', onclick: use({ cut: 'weight', gross: r.kg.toFixed(4), thickness: '' }) }, 'Work out the cost')));
  }

  // ---- the owner's own numbers
  function tablesPage() {
    const t = copy(T), touched = () => { bar.hidden = false; };
    const bar = h('div', { class: 'row', hidden: true }, h('button', { class: 'btn main', onclick: act(async () => { T = await api('tables', t); toast('Saved'); open('tables'); }) }, 'Save my tables'), h('button', { class: 'btn quiet', onclick: () => open('tables') }, 'Undo'));
    const list = (key, cols, blank, label) => {
      const box = h('div', { style: 'display:grid;gap:10px' });
      const draw = () => fill(box, h('div', { class: 'scroll' }, t[key].length > 0 && h('table', {}, h('tr', {}, cols.map(c => h('th', {}, c[1])), h('th')), t[key].map((r, i) => h('tr', {}, cols.map(([k, l, x = {}]) => h('td', {}, x.pick ? choose(r, k, x.pick(), touched, l) : text(r, k, touched, { ...x, name: `${l}, row ${i + 1}` }))),
        h('td', {}, h('button', { class: 'btn quiet', 'aria-label': `Remove row ${i + 1}`, onclick: () => { t[key].splice(i, 1); touched(); draw(); } }, 'Remove')))))), h('div', { class: 'row' }, h('button', { class: 'btn', onclick: () => { t[key].push({ ...blank }); touched(); draw(); } }, label)));
      draw(); return box;
    };
    const test = st.test, res = h('div', { class: 'help', 'aria-live': 'polite' }), addRow = h('button', { class: 'btn main', disabled: true, onclick: act(async () => { T = await api('row', { inputs: test }); st.test = copy(FIRST.test); toast('Added to your bend table'); open('tables'); }) }, 'Add it to my bend table');
    let timer, turn = 0;
    const measure = () => { save(); clearTimeout(timer); addRow.disabled = true; timer = setTimeout(async () => { const mine = ++turn; try { const r = await api('work', { what: 'test', inputs: test }); if (mine !== turn) return; addRow.disabled = false; fill(res, h('b', {}, `Deduction ${r.main[1]}, K-factor ${r.facts[0][1]}. `), `DIN 6935 would say ${r.facts[1][1]}. `, r.warn.join(' ')); } catch (e) { if (mine === turn) fill(res, e.message + '.'); } }, 250); };
    const page = h('div', { style: 'display:grid;gap:30px' },
      h('section', {}, h('h2', {}, 'Test bend'), h('p', { class: 'soft', style: 'margin-bottom:12px' }, 'Bend one strip, measure both legs on the outside, and every later bend in that sheet uses your own number. Save other changes on this page first.'),
        h('div', { class: 'grid' }, field('Material', choose(test, 'material', [['', 'Any'], ...T.materials.map(m => [m.name, m.name])], measure), '', null, 'full'), F(test, 'thickness', 'Sheet thickness', measure), F(test, 'radius', 'Inner radius, measured', measure), F(test, 'v', 'Die opening V', measure),
          F(test, 'angle', 'Bend angle', measure, { unit: '°' }), F(test, 'flat', 'Strip before bending', measure), F(test, 'a', 'First leg after', measure), F(test, 'b', 'Second leg after', measure)), h('div', { style: 'height:12px' }), res, h('div', { style: 'height:12px' }), addRow),
      h('section', {}, h('h2', {}, 'Bend table'), list('bends', [['material', 'Material', { pick: () => [['', 'Any'], ...t.materials.map(m => [m.name, m.name])] }], ['thickness', 'Sheet, mm'], ['v', 'V, mm'], ['radius', 'Inner radius, mm'], ['angle', 'Angle, °'], ['deduction', 'Deduction, mm']], { material: '', angle: 90 }, 'Add a row'),
        h('p', { class: 'help' }, 'Deduction = both outside legs added up, minus the flat length. For other angles the K-factor of the nearest row is used.')),
      h('section', {}, h('h2', {}, 'Materials'), list('materials', [['name', 'Name', { words: true, cls: 'name' }], ['price', `${T.currency} per kg`, { placeholder: 'not set' }], ['density', 'Density, kg/dm³'], ['rm', 'Strength, N/mm²'], ['rv', 'Radius ÷ V']], { density: '7.85', rm: '510', rv: '0.16' }, 'Add a material'),
        h('p', { class: 'help' }, 'Densities and strengths are textbook values, with strength at the upper end so the press force is on the safe side. Prices are yours to fill in.')),
      h('section', {}, h('h2', {}, 'Hourly rates'), list('rates', [['name', 'Machine or work', { words: true, cls: 'name' }], ['rate', `${T.currency} per hour`, { placeholder: 'not set' }]], {}, 'Add a rate')),
      h('section', {}, h('h2', {}, 'Used everywhere'), h('div', { class: 'grid' }, field('Bends without a row in the table', choose(t, 'method', T.methods.map(m => [m, m]), touched), '', null, 'full'), F(t, 'k', 'The fixed K-factor', touched, { unit: '' }), F(t, 'overhead', 'Overhead', touched, { unit: '%' }), F(t, 'markup', 'Markup', touched, { unit: '%' }),
        F(t, 'currency', 'Currency', touched, { unit: '', words: true }))));
    measure();
    return [page, h('div', { style: 'position:sticky;bottom:calc(var(--nav) + 12px)' }, bar)];
  }

  fill(el, h('style', {}, CSS), h('div', { class: 'cz' }, tabs, body));
  open(names[st.tab] ? st.tab : 'bend');
}
