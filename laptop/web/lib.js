// lib.js - the parts every screen (and every segment's ui.js) is built from.

// ---------------------------------------------------------------- DOM
export function h(tag, props, ...kids) {
  const svg = ['svg', 'path', 'circle', 'rect', 'g', 'line'].includes(tag);
  const el = svg ? document.createElementNS('http://www.w3.org/2000/svg', tag) : document.createElement(tag);
  for (const [k, v] of Object.entries(props || {})) {
    if (v == null || v === false) continue;
    if (k.startsWith('on')) el.addEventListener(k.slice(2).toLowerCase(), v);
    else if (k === 'class') el.setAttribute('class', v);
    else if (k === 'style') el.style.cssText = v;
    else if (k in el && !svg && k !== 'list' && k !== 'form') el[k] = v;
    else el.setAttribute(k, v === true ? '' : v);
  }
  add(el, kids);
  return el;
}
export function add(el, ...kids) {
  for (const k of kids.flat(Infinity)) if (k != null && k !== false) el.append(k);
  return el;
}
export const fill = (el, ...kids) => { el.replaceChildren(); return add(el, kids); };

const PATHS = {
  house: 'M4 11.2 12 4.500l8 6.700V20h-5.500v-5.500h-5V20H4z', chat: 'M4 5h16v11h-8.500L7 19.800V16H4z',
  jobs: 'M4 6.500h16M4 12h16M4 17.500h10', tools: 'M4 4h6.500v6.500H4zM13.500 4H20v6.500h-6.500zM4 13.500h6.500V20H4zM13.500 13.500H20V20h-6.500z',
  gear: 'M4 7.500h9M17.500 7.500H20M4 16.500h2.500M11 16.500h9M15.200 5.200a2.300 2.300 0 1 0 0 4.600 2.300 2.300 0 0 0 0-4.600zM8.700 14.200a2.300 2.300 0 1 0 0 4.600 2.300 2.300 0 0 0 0-4.600z',
  send: 'M5 12h13M12.500 5.500 19 12l-6.500 6.500', back: 'M19 12H6M11.500 5.500 5 12l6.500 6.500', down: 'M12 4v11M6.500 10 12 15.500 17.500 10M5 20h14',
  bin: 'M5 7h14M9.500 7V4.500h5V7M7 7l.8 13h8.400L17 7', out: 'M9 5H5v14h14v-4M13 4.500h6.500V11M19 5l-8.500 8.500', plus: 'M12 5v14M5 12h14',
  close: 'M6 6l12 12M18 6 6 18', mic: 'M12 3.500a3 3 0 0 0-3 3v5a3 3 0 0 0 6 0v-5a3 3 0 0 0-3-3zM5.500 11.500a6.500 6.500 0 0 0 13 0M12 18v3', loud: 'M4 9.500v5h3.500L12 18.500v-13L7.500 9.500zM15 9a4 4 0 0 1 0 6M17.500 6.500a7.500 7.500 0 0 1 0 11', stop: 'M7 7h10v10H7z', edit: 'M5 19l1-4L16.500 4.500l3 3L9 18z', chats: 'M4 6h16M4 12h10M4 18h13', open: 'M7 10l5 5 5-5', again: 'M19.500 12a7.500 7.500 0 1 1-2.200-5.300M19.500 4v4.500H15',
};
export function icon(name) {
  return h('svg', { viewBox: '0 0 24 24', class: 'ic', 'aria-hidden': 'true' }, h('path', { d: PATHS[name] || PATHS.tools }));
}
/** A segment's own icon.svg, coloured like the text around it. */
export function segIcon(seg) {
  if (!seg || !seg.icon) return icon('tools');
  const s = h('span', { class: 'ic mask', 'aria-hidden': 'true' });
  s.style.setProperty('--i', `url(/seg/${seg.id}/icon.svg)`);
  return s;
}

// ---------------------------------------------------------------- talking to the core
export async function api(path, data, method) {
  let r;
  try {
    r = await fetch(path.startsWith('/') ? path : '/api/' + path, data !== undefined || method
      ? { method: method || 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(data || {}) } : {});
  } catch { throw new Error("Can't reach Embron. Check that Tailscale is on and the laptop is running."); }
  const out = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(out.error || `The server answered ${r.status}.`);
  return out;
}

const bus = new EventTarget();
export const store = { status: null, vitals: null, app: { segments: [], links: [], errors: {} }, online: true };
/** on('job' | 'job-deleted' | 'partial' | 'status' | 'vitals' | 'reminder' | 'chat' | 'voice' | 'online', fn, el): stops by itself when el leaves the page. */
export function on(kind, fn, el) {
  const f = e => { if (el && el._was && !el.isConnected) return bus.removeEventListener(kind, f); if (el && el.isConnected) el._was = true; fn(e.detail); };
  bus.addEventListener(kind, f);
  return () => bus.removeEventListener(kind, f);
}
export const fire = (kind, detail) => bus.dispatchEvent(new CustomEvent(kind, { detail }));
let es, lost;
export function connect() {
  es?.close();
  es = new EventSource('/api/events');
  for (const k of ['job', 'job-deleted', 'partial', 'status', 'chat', 'vitals', 'reminder'])
    es.addEventListener(k, e => { const d = JSON.parse(e.data); if (k === 'status' || k === 'vitals') store[k] = d; fire(k, d); });
  es.onopen = () => { clearTimeout(lost); if (!store.online) { store.online = true; fire('online', true); } };
  es.onerror = () => {
    clearTimeout(lost);
    lost = setTimeout(() => { if (es.readyState !== 1) { store.online = false; fire('online', false); } }, 4000);
    if (es.readyState === 2) setTimeout(connect, 5000);
  };
}

export function toast(text, bad) {
  const t = document.getElementById('toast');
  t.textContent = text; t.className = 'show' + (bad ? ' bad' : '');
  clearTimeout(toast.t); toast.t = setTimeout(() => t.className = '', bad ? 6000 : 3000);
}
/** Run an async action from a button: blocks double taps, shows what went wrong. */
export function act(fn) {
  return async e => {
    e?.preventDefault?.();
    const b = e?.submitter || (e?.currentTarget?.tagName === 'BUTTON' ? e.currentTarget : null);
    if (b) b.disabled = true;
    try { return await fn(e); } catch (err) { toast(err.message, true); } finally { if (b) b.disabled = false; }
  };
}
export const go = hash => { location.hash = hash; };
export const segment = id => store.app.segments.find(s => s.id === id);

// ---------------------------------------------------------------- words and time
export function ago(ts) {
  const s = Date.now() / 1000 - ts;
  if (s < 60) return 'just now';
  if (s < 3600) return `${Math.floor(s / 60)} min ago`;
  const d = new Date(ts * 1000), today = new Date();
  const t = d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
  if (d.toDateString() === today.toDateString()) return t;
  return d.toLocaleDateString([], { day: 'numeric', month: 'short' }) + ', ' + t;
}
export const STATUS = { queued: 'Waiting its turn', waking: 'Waking the desktop', running: 'Working', done: 'Done', partial: 'Needs a check', failed: 'Failed', cancelled: 'Cancelled' };
export const busy = j => ['queued', 'waking', 'running'].includes(j.status);
export const isPic = f => /\.(png|jpe?g|webp)$/i.test(f);

/** Small, safe Markdown: headings, lists, bold, code, links, tables stay readable as text. */
export function md(text) {
  const root = h('div', { class: 'md' });
  const inline = s => {
    const out = [], re = /(`[^`]+`)|(\*\*[^*]+\*\*)|\[([^\]]+)\]\((https?:\/\/[^)\s]+)\)/g;
    let i = 0, m;
    while ((m = re.exec(s))) {
      out.push(s.slice(i, m.index));
      out.push(m[1] ? h('code', {}, m[1].slice(1, -1)) : m[2] ? h('strong', {}, m[2].slice(2, -2)) : h('a', { href: m[4], target: '_blank', rel: 'noopener' }, m[3]));
      i = re.lastIndex;
    }
    return [...out, s.slice(i)];
  };
  let list = null, para = null, code = null;
  for (const line of String(text || '').split('\n')) {
    if (/^\s*```/.test(line)) { if (code) code = null; else { code = h('code'); add(root, h('pre', {}, code)); } list = para = null; continue; }
    if (code) { code.append(line + '\n'); continue; }
    const li = line.match(/^\s*([-*•]|\d+[.)])\s+(.*)/), hd = line.match(/^(#{1,4})\s+(.*)/);
    if (!line.trim()) { list = para = null; continue; }
    if (hd) { list = para = null; add(root, h('h3', {}, inline(hd[2]))); continue; }
    if (li) {
      para = null;
      const kind = /\d/.test(li[1]) ? 'ol' : 'ul';
      if (!list || list.tagName.toLowerCase() !== kind) { list = h(kind, kind === 'ol' ? { start: parseInt(li[1]) } : {}); add(root, list); }
      add(list, h('li', {}, inline(li[2]))); continue;
    }
    list = null;
    if (para) add(para, h('br'), inline(line)); else { para = h('p', {}, inline(line)); add(root, para); }
  }
  return root;
}

// ---------------------------------------------------------------- forms made from segment.json
export function uploadFiles(files, onProgress) {
  const total = [...files].reduce((n, f) => n + f.size, 0);
  let sent = 0, batch = '';
  const one = f => new Promise((ok, no) => {
    const x = new XMLHttpRequest();
    x.open('POST', `/api/uploads?name=${encodeURIComponent(f.name)}&batch=${batch}`);
    x.setRequestHeader('X-Embron', '1');
    x.upload.onprogress = e => onProgress?.((sent + e.loaded) / total);
    x.onload = () => { const r = JSON.parse(x.responseText || '{}'); if (x.status !== 200) return no(new Error(r.error || 'The upload failed.')); batch = r.batch; sent += f.size; ok(); };
    x.onerror = () => no(new Error('The upload was interrupted.'));
    x.send(f);
  });
  return [...files].reduce((p, f) => p.then(() => one(f)), Promise.resolve()).then(() => batch);
}

let uid = 0;
/** form(action, run): action = one entry of "actions" in segment.json; run(params) sends it. */
export function form(action, run, opts = {}) {
  const get = {}, el = h('form', { class: 'form' });
  for (const f of action.fields || []) {
    const id = 'f' + (++uid), type = f.type || 'text';
    let input;
    if (type === 'hidden') { get[f.name] = () => f.default; continue; }
    if (type === 'switch') {
      input = h('input', { type: 'checkbox', id, checked: !!f.default, role: 'switch' });
      get[f.name] = () => input.checked;
      add(el, h('label', { class: 'field switch', for: id }, input, h('span', {}, f.label)));
      continue;
    }
    const label = h('label', { for: id }, f.label);
    if (type === 'long') {
      input = h('textarea', { id, rows: f.rows || 3, placeholder: f.placeholder || '', required: !!f.required, value: f.default || '' });
      input.addEventListener('keydown', e => { if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) el.requestSubmit(); });
      get[f.name] = () => input.value;
    } else if (type === 'choice' && f.style === 'buttons') {
      input = h('div', { class: 'pick', role: 'radiogroup', 'aria-label': f.label }, f.options.map(o => h('label', {},
        h('input', { type: 'radio', name: id, value: o, checked: o === (f.default ?? f.options[0]) }), h('span', {}, o))));
      get[f.name] = () => input.querySelector(':checked')?.value;
    } else if (type === 'choice') {
      input = h('select', { id }, f.options.map(o => h('option', { value: o, selected: o === f.default }, o || 'Not set')));
      get[f.name] = () => input.value;
    } else if (type === 'model') {
      input = h('select', { id }, h('option', { value: f.default }, f.default));
      api('models').then(m => m.models.length && fill(input, (m.models.some(x => x.id === f.default) ? [] : [{ id: f.default, name: f.default }]).concat(m.models)
        .map(x => h('option', { value: x.id, selected: x.id === f.default }, x.size_gb ? `${x.name} (${x.size_gb} GB)` : x.name)))).catch(() => {});
      get[f.name] = () => input.value;
    } else if (type === 'files') {
      const names = h('span', { class: 'soft' }, 'None chosen');
      const pick = h('input', { type: 'file', id, multiple: true, accept: f.accept || '', required: !!f.required });
      pick.onchange = () => names.textContent = pick.files.length === 1 ? pick.files[0].name : `${pick.files.length} files`;
      input = h('div', { class: 'files' }, pick, h('label', { class: 'btn', for: id }, 'Choose ' + (f.label || 'files').toLowerCase()), names);
      get[f.name] = () => pick.files;
    } else {
      input = h('input', { id, type: type === 'number' ? 'number' : 'text', step: 'any', inputMode: type === 'number' ? 'decimal' : undefined,
        placeholder: f.placeholder || '', required: !!f.required, value: f.default ?? '' });
      get[f.name] = () => input.value;
    }
    add(el, h('div', { class: 'field ' + type + (f.warn ? ' doubt' : '') }, label,
      f.unit ? h('div', { class: 'unit' }, input, h('span', {}, f.unit)) : input,
      f.warn && h('p', { class: 'check' }, f.warn),
      f.help && h('p', { class: 'help' }, f.help),
      f.examples && h('details', { class: 'examples' }, h('summary', {}, 'Examples'),
        f.examples.map(x => h('button', { type: 'button', onclick: () => { input.value = x; input.focus(); } }, x)))));
  }
  const go = h('button', { class: 'btn main' }, action.label || 'Send'), bar = h('progress', { max: 1, hidden: true });
  add(el, h('div', { class: 'row' }, go, opts.cancel && h('button', { type: 'button', class: 'btn', onclick: opts.cancel }, 'Close'), bar));
  el.addEventListener('submit', act(async () => {
    const params = {};
    for (const [k, fn] of Object.entries(get)) {
      let v = fn();
      if (v instanceof FileList) { if (!v.length) continue; bar.hidden = false; v = await uploadFiles(v, p => bar.value = p).finally(() => bar.hidden = true); }
      params[k] = v;
    }
    await run(params);
    if (!opts.keep) el.querySelectorAll('textarea').forEach(t => t.value = '');
  }));
  return el;
}

// ---------------------------------------------------------------- jobs
/** A line in a list of jobs. Keeps itself up to date. */
export function jobRow(job) {
  const el = h('a', { class: 'jobrow', href: `#/jobs/${job.id}` });
  const draw = j => {
    const pic = j.files.findIndex(isPic), seg = segment(j.kind);
    el.dataset.status = j.status;
    fill(el, pic >= 0 ? h('img', { src: j.file_urls[pic], alt: '', loading: 'lazy' }) : h('span', { class: 'thumb' }, j.kind === 'auto' ? icon('chat') : segIcon(seg)),
      h('span', { class: 'what' }, h('span', { class: 'title' }, j.text), h('span', { class: 'soft' },
        busy(j) ? h('b', { class: 'st' }, STATUS[j.status]) : j.status !== 'done' ? h('b', { class: 'st' }, STATUS[j.status]) : (seg?.name || j.kind), ' ',
        busy(j) && j.status === 'running' ? (j.log.at(-1) || '').replace(/^\d\d:\d\d:\d\d /, '').slice(0, 80) : ago(j.updated)),
        busy(j) && j.progress != null && h('progress', { max: 1, value: j.progress })));
  };
  draw(job);
  on('job', j => j.id === job.id && draw(j), el);
  on('job-deleted', d => d.id === job.id && el.remove(), el);
  return el;
}

/** The whole job: live steps, result, numbers, pictures, 3D view, files and what to do next.
 *  opts.inChat: no title, smaller. opts.onNew(result): after "Change", "Run again". */
export function jobView(job, opts = {}) {
  const el = h('article', { class: 'job' + (opts.inChat ? ' inchat' : '') });
  let j = job, drawn = '';
  const draw = () => {
    const seg = segment(j.kind), chatty = opts.inChat && ['ask', 'auto'].includes(j.kind), key = busy(j) ? 'busy' + chatty : j.status + j.updated;
    el.dataset.status = j.status;
    if (busy(j) && drawn === key) return live();
    drawn = key;
    if (chatty) {
      const cancelled = j.status === 'cancelled' || j.status === 'failed';
      fill(el, busy(j) ? h('div', { class: 'answer' }) : cancelled ? h('p', { class: j.status === 'failed' ? 'problem' : 'soft' }, j.result) : md(j.result),
        h('div', { class: 'under' }, busy(j) ? h('button', { class: 'btn quiet', onclick: stop }, icon('stop'), 'Stop') : cancelled && h('button', { class: 'btn', onclick: retry }, icon('again'), 'Try again'),
          !busy(j) && !cancelled && aloud(() => j.result),
          !busy(j) && j.params?.model && h('span', { class: 'soft' }, j.params.model)));
      return busy(j) && live();
    }
    const pics = j.files.map((f, i) => [f, j.file_urls[i]]).filter(([f]) => isPic(f));
    const stl = j.files.findIndex(f => /\.stl$/i.test(f));
    const others = j.files.map((f, i) => [f, j.file_urls[i]]).filter(([f]) => !isPic(f) && !/^(log\.txt|photos-log\.txt)$/.test(f));
    fill(el,
      !opts.inChat && h('header', {}, h('h1', { class: j.text.length > 90 ? 'longer' : '' }, j.text)),
      h('p', { class: 'state' }, h('b', { class: 'st' }, STATUS[j.status]), h('span', { class: 'soft' }, ` ${seg?.name || ''} job ${j.id}, ${ago(j.updated)}`)),
      busy(j) && h('div', { class: 'live' }),
      j.facts.length > 0 && h('dl', { class: 'facts' }, j.facts.map(([k, v]) => h('div', {}, h('dt', {}, k), h('dd', {}, v)))),
      stl >= 0 && viewer3d(j.file_urls[stl], opts.inChat),
      pics.length > 0 && h('div', { class: 'pics' + (pics.length > 1 ? ' many' : '') }, pics.map(([f, u]) => h('a', { href: u, target: '_blank' }, h('img', { src: u, alt: f, loading: 'lazy' })))),
      !busy(j) && j.result && (j.status === 'failed' ? h('p', { class: 'problem' }, j.result) : md(j.result)),
      others.length > 0 && h('div', { class: 'filelist' }, others.map(([f, u]) => h('a', { href: u + '?dl', download: f, class: /\.(step|stp)$/i.test(f) ? 'btn main' : 'btn' }, icon('down'), f))),
      !busy(j) && j.params?.ask && h('section', { class: 'asked' }, j.params.ask.title && h('h2', {}, j.params.ask.title), form(j.params.ask, p => send(j.params.ask, p), { keep: true })),
      actions(seg),
      !opts.inChat && j.log.length > 0 && !busy(j) && h('details', { class: 'steps' }, h('summary', {}, 'What it did'), h('pre', {}, j.log.join('\n'))));
    if (busy(j)) live();
  };
  const stop = act(async () => { await api(`jobs/${j.id}/cancel`, {}); toast('Stopping.'); });
  const retry = act(async () => { await api(`jobs/${j.id}/retry`, {}); });
  const live = () => {
    const a = el.querySelector('.answer');
    if (a) return fill(a, j.partial ? md(j.partial) : h('p', { class: 'soft working' }, j.status === 'running' ? j.result || 'Thinking' : STATUS[j.status]));
    const box = el.querySelector('.live');
    if (box) fill(box, h('progress', j.progress != null ? { max: 1, value: j.progress } : { max: 1 }),
      h('ol', {}, (j.log.length ? j.log.slice(-4) : [j.result || STATUS[j.status]]).map(l => h('li', {}, l.replace(/^\d\d:\d\d:\d\d /, '')))));
    const st = el.querySelector('.state .st');
    if (st) st.textContent = STATUS[j.status];
  };
  const slot = h('div', { class: 'slot' });
  const send = async (a, params) => {
    const r = await api(`jobs/${j.id}/do`, { action: a.id, params });
    fill(slot);
    if (r.reply) return toast(r.reply);
    opts.onNew ? opts.onNew(r.job) : go(`#/jobs/${r.job}`);
  };
  const actions = seg => {
    fill(slot); delete slot.dataset.sure;
    return [h('div', { class: 'row' },
      busy(j) && h('button', { class: 'btn', onclick: act(async () => { await api(`jobs/${j.id}/cancel`, {}); toast('Stopping at the next step.'); }) }, icon('stop'), 'Cancel'),
      ['ask', 'auto'].includes(j.kind) && ['failed', 'cancelled'].includes(j.status) && h('button', { class: 'btn main', onclick: retry }, icon('again'), 'Try again'),
      !busy(j) && ['done', 'partial'].includes(j.status) && aloud(async () => (await import('/voice.js')).inWords(j)),
      !busy(j) && (seg?.job_actions || []).map(a => h('button', { class: 'btn', onclick: act(() => a.fields?.length
        ? (fill(slot, form(a, p => send(a, p), { cancel: () => fill(slot) })), slot.querySelector('textarea,input')?.focus()) : send(a, {})) }, a.label)),
      !busy(j) && !opts.inChat && h('button', { class: 'btn quiet', onclick: act(async () => {
        if (!slot.dataset.sure) { slot.dataset.sure = 1; fill(slot, h('p', {}, 'Delete this job and its files from the laptop? Tap Delete again.')); return; }
        await api(`jobs/${j.id}`, {}, 'DELETE'); history.length > 1 ? history.back() : go('#/jobs');
      }) }, icon('bin'), 'Delete')), slot];
  };
  draw();
  on('job', n => { if (n.id === job.id) { const partial = j.partial; j = n; if (busy(n) && n.status === 'running') j.partial = partial; draw(); opts.onGrow?.(); } }, el);
  on('partial', p => { if (p.id === job.id) { j.partial = p.text; live(); opts.onGrow?.(); } }, el);
  return el;
}

/** "Read aloud" on an answer or a result; a second tap stops it. Nothing when the voice is not installed. */
export function aloud(text) {
  if (!store.app.voice?.speak) return false;
  let on1 = false;
  const b = h('button', { type: 'button', class: 'btn quiet', onclick: act(async () => {
    const v = await import('/voice.js');
    if (on1) return v.hush();
    v.hush(); on1 = true; b.setAttribute('aria-pressed', 'true'); v.say(await text());
  }) }, icon('loud'), 'Read aloud');
  on('voice', e => { if (e.state === 'quiet' && on1) { on1 = false; b.setAttribute('aria-pressed', 'false'); } }, b);
  return b;
}

const FIT = { gpu: 'fits the graphics card', mixed: 'only partly fits the graphics card, slower', big: 'very big for this PC, may be very slow or not load' };
/** The button that shows which model answers, and the sheet to pick another one.
 *  state = { model, think }; onPick(change) saves { model } or { think }. */
export function modelPicker(state, onPick) {
  let data = { models: [], live: false };
  const now = h('span', {}), btn = h('button', { type: 'button', class: 'btn quiet model', 'aria-haspopup': 'dialog' }, now, icon('open'));
  const info = () => data.models.find(m => m.id === state.model);
  const label = () => { const m = info(); now.textContent = (m?.name || state.model || 'Choose a model') + (state.think && (!m || m.think) ? ', thinks first' : ''); };
  const load = async () => { data = await api('models'); state.model ||= data.default; state.think ??= data.think; label(); };
  const pick = async change => { const old = { ...state }; Object.assign(state, change); label(); try { await onPick(change); } catch (e) { Object.assign(state, old); label(); throw e; } };
  btn.onclick = act(async () => {
    const list = h('div', { class: 'models', role: 'radiogroup', 'aria-label': 'Model' }), foot = h('div', { class: 'foot' });
    const box = h('dialog', { class: 'sheet', 'aria-label': 'Choose the model for this chat' }, h('div', { class: 'head' }, h('h2', {}, 'Model for this chat'),
      h('button', { class: 'btn quiet', 'aria-label': 'Close', onclick: () => box.close() }, icon('close'))), list, foot);
    const draw = () => {
      fill(list, data.models.length ? data.models.map(m => h('label', {}, h('input', { type: 'radio', name: 'model', checked: m.id === state.model, onchange: act(async () => { try { await pick({ model: m.id }); } finally { draw(); } }) }),
        h('span', { class: 'grow' }, h('b', {}, m.name), h('span', { class: 'soft' }, [`${m.size_gb} GB`, m.loaded && data.live ? 'loaded now' : FIT[m.fit]].filter(Boolean).join(', ')))))
        : h('p', { class: 'empty' }, 'The list comes from LM Studio on the PC. Wake the PC once to fill it.'));
      const m = info();
      fill(foot, h('label', { class: 'field switch' }, h('input', { type: 'checkbox', role: 'switch', checked: state.think && (!m || m.think), disabled: m && !m.think, onchange: act(async e => { try { await pick({ think: e.target.checked }); } finally { draw(); } }) }),
          h('span', {}, 'Think before answering', h('span', { class: 'help' }, m && !m.think ? 'This model can\'t do that.' : 'Better with numbers, but slower.'))),
        state.model !== data.default && m && h('button', { class: 'btn', onclick: act(async () => { await api('settings', { CHAT_MODEL: state.model }); data.default = state.model; draw(); toast(`New chats start with ${m.name}`); }) }, 'Use it for new chats too'),
        !data.live && data.models.length > 0 && h('p', { class: 'help' }, 'The PC is not answering now. This is the last list it sent.'));
    };
    draw();
    box.addEventListener('click', e => e.target === box && box.close());
    box.addEventListener('close', () => { box.remove(); btn.focus(); });
    document.body.append(box); box.showModal();
    await load(); draw();
  });
  label(); load().catch(() => {});
  return btn;
}

/** A 3D view of an STL file. Loads the viewer only when it is needed. */
export function viewer3d(url, small) {
  const el = h('div', { class: 'viewer' + (small ? ' small' : '') }, h('p', { class: 'soft' }, 'Loading the 3D view'));
  import('/stl.js').then(m => m.show(el, url)).catch(e => fill(el, h('p', { class: 'soft' }, 'No 3D view: ' + e.message)));
  return el;
}

/** A list of jobs with "Show older". kind = a segment id, or nothing for all. */
export function jobList(kind, empty) {
  const list = h('div', { class: 'joblist' }), more = h('button', { class: 'btn', hidden: true }, 'Show older'), el = h('div', {}, list, more);
  let last;
  const load = async () => {
    const rows = await api(`jobs?limit=20${kind ? '&kind=' + kind : ''}${last ? '&before=' + last : ''}`);
    add(list, rows.map(jobRow));
    last = rows.at(-1)?.id ?? last;
    more.hidden = rows.length < 20;
    if (!list.children.length) add(list, h('p', { class: 'empty' }, empty || 'Nothing here yet.'));
  };
  more.onclick = act(load);
  load().catch(e => add(list, h('p', { class: 'problem' }, e.message)));
  on('job', j => {
    if (list.querySelector(`[href="#/jobs/${j.id}"]`) || (kind && j.kind !== kind) || j.id < (last || 0)) return;
    list.querySelector('.empty')?.remove();
    list.prepend(jobRow(j));
  }, el);
  return el;
}
