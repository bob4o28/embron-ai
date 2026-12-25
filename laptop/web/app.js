// app.js - the shell: menu, screens and the core. Segments bring their own forms (segment.json) and screens (ui.js).
import * as lib from '/lib.js';
import * as voice from '/voice.js';
import { Core } from '/core.js';
import { h, add, fill, icon, segIcon, api, on, store, connect, toast, act, go, segment, busy, form, jobRow, jobView, jobList, modelPicker, viewer3d, aloud, ago } from '/lib.js';

const view = document.getElementById('view'), nav = document.getElementById('nav');
const visible = () => store.app.segments.filter(s => !s.hidden);

// ---------------------------------------------------------------- how things are, as the core shows it
const working = new Map();                          // jobs that run now: id -> kind
function deskState() {
  const s = store.status, d = s?.desktop;
  if (!s) return ['asleep', 'Connecting', ''];
  if (s.waking) return ['thinking', 'Waking the PC', 'This takes up to a minute from sleep.'];
  if ([...working.values()].some(k => ['ask', 'auto'].includes(k))) return ['thinking', 'Thinking', d?.host ? 'The model on the PC is working on an answer.' : ''];
  if (working.size) return ['working', `Working on ${working.size > 1 ? working.size + ' jobs' : 'a job'}`, ''];
  if (!d) return ['asleep', 'The PC is asleep', s.can_wake ? 'It wakes when a job needs it. If the PC is on, start "CadForge worker" in its Task Scheduler.' : 'Add its MAC address (DESKTOP_MAC) to /etc/embron.conf so Embron can wake it.'];
  if (d.hold) return ['idle', 'CAD mode is on', d.busy ? 'The PC finishes one job first. Then the whole graphics card is yours.' : `The graphics card is yours. ${s.pending ? `${s.pending} waiting until you bring Embron back.` : 'New jobs wait until you bring Embron back.'}`];
  if (d.busy) return ['working', 'The PC is working', 'On something that was started outside Embron.'];
  if (!d.lmstudio) return ['idle', 'The PC is awake', 'LM Studio is not answering. Start its server on the PC.'];
  return ['idle', hello(), d.idle_s > 600 ? `The PC is ready. Nobody has used it for ${Math.round(d.idle_s / 60)} minutes.` : 'The PC is ready.'];
}
function hello() {
  const t = new Date().getHours(), w = t >= 4 && t < 12 ? 'Good morning' : t >= 12 && t < 18 ? 'Good afternoon' : 'Good evening';
  return w + (store.app.owner ? ', ' + store.app.owner : '');
}
/** The core on a screen: follows the voice, the jobs, the PC and the live readings by itself. */
function coreView(onTap, label) {
  const cv = h('canvas', { 'aria-hidden': 'true' }), el = onTap ? h('button', { class: 'core', 'aria-label': label, onclick: onTap }, cv) : h('div', { class: 'core' }, cv);
  const core = new Core(cv, voice.device.calm);
  const state = () => { const v = voice.voiceState(); core.set(v === 'quiet' ? deskState()[0] : v === 'understanding' ? 'thinking' : v); if (v === 'speaking' || v === 'listening') beat(); };
  const read = () => { const v = store.vitals || {}; core.gauges = [v.cpu, v.memory, v.gpu_memory]; core.again(); };
  let beating = false;
  const beat = () => { if (!beating) { beating = true; requestAnimationFrame(function f() { const s = voice.voiceState(); [core.level, core.wave] = voice.sound(); if (core.dead || !['speaking', 'listening'].includes(s)) { beating = false; core.level = 0; core.wave = null; return; } requestAnimationFrame(f); }); } };
  for (const k of ['voice', 'status', 'job']) on(k, state, el);
  on('vitals', read, el); state(); read();
  el.core = core;
  return el;
}
const GAUGES = [['Laptop load', v => v.cpu, v => Math.round(v.cpu * 100) + ' %'], ['Laptop memory', v => v.memory, v => `${v.memory_gb[0]} of ${v.memory_gb[1]} GB`],
  ['Graphics memory', v => v.gpu_memory, v => `${v.gpu_gb[0]} of ${v.gpu_gb[1]} GB`], ['Graphics load', v => v.gpu_load != null ? v.gpu_load / 100 : null, v => v.gpu_load + ' %' + (v.gpu_c != null ? `, ${v.gpu_c} °C` : '')]];
function readings() {
  const rows = GAUGES.map(([n, val, text]) => { const num = h('b'), bar = h('s'), el = h('div', { class: 'gauge' }, h('span', {}, n), num, h('u', {}, bar));
    return () => { const v = store.vitals, x = v && val(v); num.textContent = x == null ? (v && /Graphics/.test(n) ? 'asleep' : '–') : text(v); bar.style.width = (x || 0) * 100 + '%'; el.classList.toggle('hot', x > .85); return el; }; });
  const el = h('section', { class: 'plate' }, h('h2', {}, 'Readings'), rows.map(r => r()));
  on('vitals', () => rows.forEach(r => r()), el);
  return el;
}

// ---------------------------------------------------------------- menu
function drawNav() {
  const at = location.hash.split('/')[1] || '', sub = location.hash.split('/')[2];
  const link = (hash, ic, label, on, cls = '') => h('a', { href: hash, class: cls, 'aria-current': on ? 'page' : null }, ic, label);
  const n = working.size + (store.waitingCount || 0);
  fill(nav, link('#/', h('span', { class: 'mark' }), 'Embron', false, 'wide brand'),
    link('#/', icon('house'), 'Home', at === ''), (voice.canHear() || voice.canSpeak()) && link('#/talk', icon('mic'), 'Talk', at === 'talk'), link('#/chat', icon('chat'), 'Chat', at === 'chat' || at === 'chats'),
    add(link('#/jobs', icon('jobs'), 'Jobs', at === 'jobs'), n > 0 && h('span', { class: 'count' }, n)),
    link('#/tools', icon('tools'), 'Tools', at === 'tools' || at === 's' || at === 'settings', 'slim'),
    h('div', { class: 'wide group' }, 'Tools'),
    visible().map(s => link('#/s/' + s.id, segIcon(s), s.name, at === 's' && sub === s.id, 'wide')),
    store.app.links.length > 0 && h('div', { class: 'wide group' }, 'Other apps'),
    store.app.links.map(l => h('a', { class: 'wide', href: l.url, target: '_blank', rel: 'noopener' }, icon('out'), l.name)),
    link('#/settings', icon('gear'), 'Settings', at === 'settings', 'wide end'));
}

// ---------------------------------------------------------------- screens
function composer(send, placeholder, auto) {
  const t = h('textarea', { rows: 1, placeholder, 'aria-label': 'Message to Embron', enterKeyHint: 'send' });
  const grow = () => { t.style.height = 'auto'; t.style.height = t.scrollHeight + 'px'; };
  t.oninput = grow;
  // dictate: what you say is put in the box, so you can read it before you send it
  const mic = h('button', { type: 'button', class: 'btn quiet round', 'aria-label': 'Dictate', onclick: act(async () => {
    if (voice.voiceState() === 'listening') return voice.finish();
    mic.disabled = false; mic.setAttribute('aria-pressed', 'true');
    try { const said = await voice.listen(); if (said) { t.value = (t.value.trim() + ' ' + said).trim(); grow(); t.focus(); } else toast('Nothing was heard.'); } finally { mic.setAttribute('aria-pressed', 'false'); }
  }) }, icon('mic'));
  const f = h('form', { class: 'composer', onsubmit: act(async () => {
    const v = t.value.trim();
    if (!v) return;
    t.value = ''; grow();
    try { await send(v); } catch (e) { t.value = v; grow(); throw e; }
  }) }, t, voice.canHear() && mic, h('button', { class: 'btn main round', 'aria-label': 'Send' }, icon('send')));
  t.addEventListener('keydown', e => { if (e.key === 'Enter' && !e.shiftKey && matchMedia('(pointer:fine)').matches && !e.isComposing) { e.preventDefault(); f.requestSubmit(); } });
  f.put = s => { t.value = s; grow(); t.focus(); };
  if (auto && matchMedia('(pointer:fine)').matches) setTimeout(() => t.focus());
  return f;
}
const STARTS = [['Make a part', 'cad '], ['Make a picture', 'image '], ['Remind me', 'remind me at '], ['Save a note', 'remember '], ['Home lab status', 'home']];
const tries = put => h('div', { class: 'tries' }, STARTS.map(([l, s]) => h('button', { class: 'btn', onclick: () => put(s) }, l)));

const screens = {
  async ''() {
    const c = composer(async v => { const chat = await api('chat', { text: v }); go('#/chat/' + chat.id); }, 'Ask, or say what you need');
    const active = h('div', { class: 'joblist' }), activeBox = h('section', { hidden: true }, h('h2', {}, 'Now'), active);
    const cards = h('div', { class: 'cards' }), recent = h('div', { class: 'joblist' });
    const talk = voice.canHear() || voice.canSpeak(), core = coreView(talk && (() => go('#/talk/now')), 'Talk to Embron');
    const text = h('div', { class: 'say', 'aria-live': 'polite' }), part = h('section', { class: 'plate part', hidden: true }), clock = h('span', { class: 'clock' });
    let said = '';
    const draw = () => {
      const [, title, sub] = deskState(), s = store.status, v = voice.voiceState();
      const power = x => act(async () => { await api('power', { do: x }); toast({ wake: 'Waking the PC.', sleep: 'The PC is going to sleep.', free: 'Freeing the graphics card.', 'mode-on': 'CAD mode: Embron leaves the graphics card.', 'mode-off': 'Embron is back.' }[x]); });
      fill(text, h('h1', {}, title), h('p', { class: 'soft' }, v === 'speaking' ? said : sub), h('div', { class: 'row' },
        voice.canSpeak() && (v === 'speaking' ? h('button', { class: 'btn main', onclick: voice.hush }, icon('stop'), 'Stop') : h('button', { class: 'btn main', onclick: act(voice.briefing) }, icon('loud'), 'Briefing')),
        voice.canHear() && h('a', { class: 'btn', href: '#/talk/now' }, icon('mic'), 'Talk'),
        s && !s.desktop && !s.waking && s.can_wake && h('button', { class: 'btn', onclick: power('wake') }, 'Wake the PC'),
        s?.desktop?.hold && h('button', { class: 'btn main', onclick: power('mode-off') }, 'Bring Embron back'),
        s?.desktop?.hold === false && h('button', { class: 'btn', title: 'The whole graphics card for CAD or a game', onclick: power('mode-on') }, 'CAD mode'),
        s?.desktop && !s.desktop.busy && !working.size && h('button', { class: 'btn', onclick: power('sleep') }, 'Put it to sleep'),
        s?.desktop?.model_in && !s.desktop.hold && !s.desktop.busy && !working.size && h('button', { class: 'btn', onclick: power('free') }, 'Free the graphics card')));
    };
    draw(); on('status', draw, text); on('job', draw, text); on('voice', e => { said = e.text || ''; draw(); }, text);
    const tick = () => { clock.textContent = new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }); };
    tick(); const iv = setInterval(() => clock.isConnected ? tick() : clearInterval(iv), 5000);
    fill(view, h('div', { class: 'top' }, h('b', {}, 'Embron'), clock),
      h('div', { class: 'hud' }, h('div', { class: 'stage' }, core, text, c, tries(c.put)), h('div', { class: 'side' }, readings(), cards), part), activeBox,
      h('nav', { class: 'toolbar', 'aria-label': 'Tools' }, visible().map(s => h('a', { href: '#/s/' + s.id }, segIcon(s), s.name))),
      h('section', {}, h('div', { class: 'head' }, h('h2', {}, 'Latest results'), h('a', { href: '#/jobs' }, 'All jobs')), recent));
    const load = async () => {
      const d = await api('home');
      store.status = d.status; store.vitals ||= d.vitals;
      core.core.marks = d.cards.flatMap(c => c.marks || []); core.core.again();
      if (d.part && part.dataset.id !== String(d.part.id)) {
        const i = d.part.files.findIndex(f => /\.stl$/i.test(f));
        part.dataset.id = d.part.id; part.hidden = false; view.querySelector('.hud').classList.add('three');
        fill(part, h('div', { class: 'head' }, h('h2', {}, 'Last part'), h('a', { href: '#/jobs/' + d.part.id }, 'Open')), viewer3d(d.part.file_urls[i], true),
          h('p', { class: 'title' }, d.part.text), d.part.facts.length > 0 && h('dl', { class: 'facts' }, d.part.facts.slice(0, 4).map(([k, v]) => h('div', {}, h('dt', {}, k), h('dd', {}, v)))),
          aloud(() => voice.inWords(d.part)));
      }
      for (const j of d.active) if (j.status === 'running') working.set(j.id, j.kind);
      lib.fire('status', d.status);
      fill(active, d.active.map(jobRow)); activeBox.hidden = !d.active.length;
      fill(cards, d.cards.map(c => h('section', { class: 'plate' }, h('div', { class: 'head' }, h('h2', {}, c.title), h('a', { href: '#/s/' + c.segment }, segment(c.segment)?.name)),
        h('div', { class: 'lines bare' }, c.lines.map(([a, b]) => h('div', {}, h('span', { class: 'key' }, a), h('span', { class: 'grow' }, b)))))));
      cards.hidden = !d.cards.length;
      fill(recent, d.recent.length ? d.recent.map(jobRow) : h('p', { class: 'empty' }, 'Results show up here. Try a part: “L bracket 2 mm, legs 50 and 40, 30 wide”.'));
    };
    await load();
    let shape = '';
    on('job', j => { const k = j.id + (busy(j) ? 'b' : 'd'); if (k !== shape) { shape = k; load().catch(() => {}); } }, active);
  },

  // talking with Embron: tap the core, say it, hear the answer. Results of a job show up below.
  async talk(now) {
    view.classList.add('talking');
    let chat = null, off = null, asked = false, turn = 0;
    const heard = h('p', { class: 'heard' }), line = h('p', { class: 'line', 'aria-live': 'polite' }), result = h('div', { class: 'result' });
    const open = h('a', { class: 'btn quiet', hidden: true }, icon('chat'), 'Open as chat');
    const told = new Set(), took = h('p', { class: 'soft', 'aria-live': 'off' });
    const sec = ms => (ms / 1000).toFixed(1) + ' s';
    voice.ready();
    const hint = () => voice.canHear() ? 'Tap the core and say what you need, in English or Bulgarian.' : 'Type below and hear the answer.';
    const listen = act(async () => {
      const v = voice.voiceState();
      if (v === 'listening') return voice.finish();
      if (v === 'understanding') return;
      off?.(); const mine = ++turn;
      if (!voice.canHear()) return voice.hush();
      fill(heard); fill(took); fill(line, 'Listening'); fill(result);
      let said;
      try { said = await voice.listen(t => fill(heard, t)); } catch (e) { fill(line, hint()); throw e; }
      if (mine !== turn || !line.isConnected) return;
      if (!said) return fill(line, asked ? 'I am here when you need me.' : 'I heard nothing. ' + hint());
      await ask(said);
    });
    const ask = async text => {
      const mine = ++turn; asked = true; off?.(); voice.hush();
      fill(heard, text); fill(line, ''); fill(result);
      const out = await api('chat', { chat, text, voice: voice.canSpeak() }), m = out.messages.at(-1);
      chat = out.id; open.href = '#/chat/' + chat; open.hidden = false;
      if (m.job && !['ask', 'auto'].includes(m.job.kind)) show(m.job);
      if (!m.job) { fill(line, m.text); return voice.say(m.text); }
      const words = on('partial', p => { if (p.id === m.job.id && !voice.speaking()) fill(line, p.text.slice(-220)); }, line);
      const kind = on('job', j => { if (j.id === m.job.id && !['ask', 'auto'].includes(j.kind)) show(j); }, line);
      const quit = voice.follow(m.job, j => { words(); kind(); if (mine === turn && (!voice.canSpeak() || j.status === 'failed')) fill(line, j.result); });
      off = () => { quit(); words(); kind(); };
    };
    const show = j => {
      if (busy(j) && !told.has(j.id)) { told.add(j.id); voice.say(/[\u0400-\u04ff]/.test(j.text) ? (store.status?.desktop ? 'Започвам.' : 'Започвам. Първо ще събудя компютъра.') : store.status?.desktop ? 'I am on it.' : 'I am on it. The PC has to wake up first.'); }
      if (result.dataset.id !== String(j.id) || !result.children.length) { result.dataset.id = j.id; fill(result, jobView(j, { inChat: true })); } };
    on('voice-times', t => voice.device.times && t.end && fill(took, `Understood after ${sec(t.heard - t.end)}, first words after ${sec(t.spoke - t.end)}, voice on the ${t.voice === 'pc' ? 'PC' : 'laptop'}`), took);
    on('voice', e => {
      if (e.state === 'speaking') fill(line, e.text);
      if (e.state === 'quiet' && asked && voice.device.hands && voice.canHear() && !document.hidden && !working.size) { const mine = turn; setTimeout(() => mine === turn && line.isConnected && voice.voiceState() === 'quiet' && location.hash.startsWith('#/talk') && listen(), 450); }
    }, line);
    const stop = h('button', { class: 'btn', onclick: () => { turn++; asked = false; off?.(); voice.hush(); voice.finish(); } }, icon('stop'), 'Stop');
    const see = () => { stop.hidden = voice.voiceState() !== 'speaking'; }; see(); on('voice', see, stop);
    fill(view, h('div', { class: 'stage' }, coreView(listen, 'Talk'), heard, line, took, h('div', { class: 'row' }, stop, open,
        voice.canHear() && h('label', { class: 'field switch' }, h('input', { type: 'checkbox', role: 'switch', checked: voice.device.hands, onchange: e => voice.setDevice({ hands: e.target.checked }) }), h('span', {}, 'Keep listening after an answer')))),
      result, composer(ask, 'Or type it here'));
    fill(line, hint());
    if (now) { history.replaceState(null, '', '#/talk'); if (voice.canHear()) listen(); }
  },

  async chat(id) {
    view.classList.add('chatting');
    const thread = h('div', { class: 'thread' });
    let chat = id && id !== 'all' ? await api('chats/' + id) : null;
    const down = () => { thread.scrollTop = thread.scrollHeight; };
    const near = () => thread.scrollHeight - thread.scrollTop - thread.clientHeight < 160;
    const draw = m => m.role === 'user' ? h('div', { class: 'me' }, m.text)
      : m.job ? jobView(m.job, { inChat: true, onGrow: () => near() && down(), onNew: async jid => { add(thread, jobView(await api('jobs/' + jid), { inChat: true })); down(); } })
      : m.text ? h('div', {}, lib.md(m.text), h('div', { class: 'under' }, aloud(() => m.text))) : null;
    let seen = 0;
    const newChat = () => h('a', { class: 'btn quiet', href: '#/chat' }, icon('plus'), 'New');
    const prefs = { model: chat?.model, think: chat?.think };
    const show = c => { chat = c; add(thread, c.messages.slice(seen).map(draw)); seen = c.messages.length; down(); };
    const c = composer(async v => {
      thread.querySelector('.hello')?.remove();
      const mine = h('div', { class: 'me' }, v); add(thread, mine); down();
      try {
        const fresh = !chat, out = await api('chat', { chat: chat?.id, text: v, ...(chat ? {} : prefs) });
        mine.remove(); show(out);
        if (voice.device.read && voice.canSpeak()) { const m = out.messages.at(-1); voice.hush(); m.job ? voice.follow(m.job) : voice.say(m.text); }
        if (fresh) { history.replaceState(null, '', '#/chat/' + out.id); view.querySelector('.tries')?.remove(); view.querySelector('h1').textContent = out.title; view.querySelector('.head .row').append(newChat()); down(); }
      } catch (e) { mine.remove(); throw e; }
    }, 'Ask, or say what you need', true);
    fill(view, h('div', { class: 'head' }, h('h1', { class: 'longer' }, chat ? chat.title : 'New chat'),
      h('div', { class: 'row' }, h('a', { class: 'btn quiet', href: '#/chats' }, icon('chats'), 'Chats'), chat && newChat())),
      thread, !chat && tries(c.put), modelPicker(prefs, async change => { if (chat) await api('chats/' + chat.id, change); }), c);
    if (chat) show(chat);
    else add(thread, h('div', { class: 'hello md' }, h('p', {}, 'Ask a question, or describe what you want made. Follow up in plain words: after a part you can write “make the holes 8 mm”.')));
    setTimeout(down, 60);
  },

  async chats() {
    const rows = await api('chats');
    fill(view, h('div', { class: 'head' }, h('h1', {}, 'Chats'), h('a', { class: 'btn main', href: '#/chat' }, icon('plus'), 'New chat')),
      h('div', { class: 'lines' }, rows.length ? rows.map(c => { const el = h('div', {}, h('a', { class: 'grow', href: '#/chat/' + c.id }, c.title, h('div', { class: 'soft' }, ago(c.updated))),
        h('button', { class: 'btn quiet', 'aria-label': 'Delete this chat', onclick: act(async () => { await api('chats/' + c.id, {}, 'DELETE'); el.remove(); toast('Chat deleted. Its jobs are still under Jobs.'); }) }, icon('bin'))); return el; })
        : h('p', { class: 'empty' }, 'No chats yet.')));
  },

  async jobs(id) {
    if (!id) return fill(view, h('h1', {}, 'Jobs'), jobList(null, 'No jobs yet. Everything you ask for shows up here.'));
    const j = await api('jobs/' + id);
    fill(view, h('a', { class: 'back', href: segment(j.kind) && !segment(j.kind).hidden ? '#/s/' + j.kind : '#/jobs' }, icon('back'), segment(j.kind) && !segment(j.kind).hidden ? segment(j.kind).name : 'Jobs'), jobView(j));
  },

  async tools() {
    fill(view, h('h1', {}, 'Tools'), problems(),
      h('div', { class: 'lines' }, visible().map(s => h('a', { href: '#/s/' + s.id }, segIcon(s), h('span', { class: 'grow' }, h('b', {}, s.name), h('div', { class: 'soft' }, s.about))))),
      h('section', {}, h('h2', {}, 'Other apps'), linkList()),
      h('a', { class: 'btn', href: '#/settings' }, icon('gear'), 'Settings'));
  },

  async s(id) {
    const s = segment(id);
    if (!s) return fill(view, h('h1', {}, 'That tool is not here'), h('p', {}, 'It may be switched off or have failed to load.'), problems(), h('a', { class: 'btn', href: '#/tools' }, 'See all tools'));
    fill(view, h('header', {}, h('h1', {}, s.name), s.about && h('p', { class: 'soft' }, s.about)),
      s.missing_runner && h('p', { class: 'warn' }, `The desktop doesn't know this kind of work yet (${s.missing_runner}). Run the desktop installer from the newest kit.`));
    const runAction = a => p => api(`s/${id}/run`, { action: a.id, params: p }).then(r => { r.reply ? toast(r.reply) : go('#/jobs/' + r.job); });
    if (s.actions.length) {
      const box = h('div'), open = a => { fill(box, form(a, runAction(a))); };
      if (s.actions.length > 1) add(view, h('div', { class: 'pick', role: 'radiogroup', 'aria-label': 'What to do' }, s.actions.map((a, i) => h('label', {},
        h('input', { type: 'radio', name: 'action', checked: !i, onchange: () => open(a) }), h('span', {}, a.label)))));
      open(s.actions[0]); add(view, box);
    }
    if (s.ui) {
      const box = h('div'); add(view, box);
      const m = await import(`/seg/${id}/ui.js`);
      await m.default(box, { lib, segment: s, api: (path, data, method) => api(`s/${id}/x/${path}`, data, method), run: (action, params) => api(`s/${id}/run`, { action, params }) });
    }
    if (s.runs) add(view, h('section', {}, h('h2', {}, 'Made so far'), jobList(id, 'Nothing yet. Fill in the form above.')));
  },

  async settings() {
    const groups = await api('settings');
    const test = h('div', { class: 'lines' });
    const conn = () => { const s = store.status || {}, d = s.desktop; fill(test,
      line('Desktop worker', d ? 'connected' : s.token_set ? 'no answer (asleep, off or not installed)' : 'no token in /etc/embron.conf', !!d),
      line('LM Studio', d?.lmstudio ? 'answers' : 'no answer', !!d?.lmstudio),
      line('Wake the desktop', s.can_wake ? 'set up' : 'DESKTOP_MAC is empty', s.can_wake),
      line('Voice', !store.app.voice.speak ? 'not installed: run sudo bash /opt/embron/voice-setup.sh on the laptop' : store.app.voice.hear ? 'speaks and listens' : 'speaks', store.app.voice.speak),
      line('Phone messages', store.app.ntfy_topic ? `ntfy topic “${store.app.ntfy_topic}”` : 'off', !!store.app.ntfy_topic)); };
    const line = (k, v, ok) => h('div', {}, h('span', { class: 'key' }, k), h('span', { class: 'grow ' + (ok ? 'ok' : 'no') }, v));
    conn(); on('status', conn, test);
    const own = (key, label, help) => h('label', { class: 'field switch' }, h('input', { type: 'checkbox', role: 'switch', checked: voice.device[key], onchange: e => { voice.setDevice({ [key]: e.target.checked }); toast('Saved on this device'); } }), h('span', {}, label, help && h('span', { class: 'help' }, help)));
    fill(view, h('h1', {}, 'Settings'), h('section', {}, h('h2', {}, 'Connections'), test), problems(),
      h('section', {}, h('h2', {}, 'This device'), h('div', { class: 'form' },
        voice.canSpeak() && [own('read', 'Read chat answers aloud'), own('tell', 'Say it when a job is done or a reminder is due', 'Works while Embron is open here.')],
        voice.canHear() && h('label', { class: 'field' }, h('span', {}, 'Pause before it answers', h('span', { class: 'help' }, 'If it cuts you off, make this longer.')),
          h('select', { onchange: e => { voice.setDevice({ pause: +e.target.value }); toast('Saved on this device'); } }, [[450, 'Short'], [600, 'Normal'], [1100, 'Long']].map(([v, l]) => h('option', { value: v, selected: voice.device.pause === v }, l)))),
        voice.canSpeak() && voice.canHear() && own('times', 'Show how long each answer took', 'Under the core in Talk.'),
        own('calm', 'Less movement', 'Saves battery. The core and the parts stand still.'),
        voice.canSpeak() && h('div', { class: 'row' }, h('button', { class: 'btn', onclick: () => { voice.hush(); voice.say('This is how I sound. А така звуча на български.'); } }, icon('loud'), 'Try the voice')))),
      groups.map(g => h('section', {}, h('h2', {}, g.name), form({ label: 'Save', fields: g.fields.map(f => ({ ...f, name: f.key, default: f.type === 'switch' ? f.value === '1' : f.value })) },
        async p => { await api('settings', p); toast('Saved'); }, { keep: true }))),
      h('section', {}, h('h2', {}, 'Other apps'), linkList()),
      h('p', { class: 'soft' }, `Embron ${store.app.version}. Addresses and the token are in /etc/embron.conf on the laptop.`));
  },
};

function problems() {
  const e = Object.entries(store.app.errors);
  return e.length > 0 && h('div', { class: 'warn' }, h('b', {}, 'Some tools did not load'), e.map(([k, v]) => h('p', {}, `${k}: ${v}`)));
}
function linkList() {
  const el = h('div', { class: 'form' });
  const draw = links => { if (links) { store.app.links = links; drawNav(); }
    fill(el, store.app.links.length > 0 && h('div', { class: 'lines' }, store.app.links.map(l => h('div', {}, h('a', { class: 'grow', href: l.url, target: '_blank', rel: 'noopener' }, h('b', {}, l.name), h('div', { class: 'soft' }, l.url)), icon('out'),
      l.id && h('button', { class: 'btn quiet', 'aria-label': `Remove ${l.name}`, onclick: act(async () => draw(await api('links/' + l.id, {}, 'DELETE'))) }, icon('bin'))))),
      h('details', { class: 'examples' }, h('summary', {}, 'Add an app'), form({ label: 'Add', fields: [{ name: 'name', label: 'Name', required: true, placeholder: 'Open WebUI' }, { name: 'url', label: 'Address', required: true, placeholder: 'http://…' }] }, async p => draw(await api('links', p))))); };
  draw();
  return el;
}

// ---------------------------------------------------------------- start
let turn = 0;
async function route() {
  const old = location.hash.match(/^#job-(\d+)/);
  if (old) return location.replace('#/jobs/' + old[1]);
  if (voice.voiceState() !== 'quiet') { voice.hush(); voice.finish(); }
  const [, name = '', arg] = location.hash.split('/'), mine = ++turn;
  view.className = '';
  drawNav();
  try { await (screens[name] || screens[''])(arg && decodeURIComponent(arg)); }
  catch (e) { if (mine === turn) { if (navigator.onLine === false || !store.online) again = setTimeout(() => mine === turn && start(), 6000); fill(view, h('h1', {}, 'That did not open'), h('p', { class: 'problem' }, e.message), h('button', { class: 'btn main', onclick: start }, 'Try again')); } }
  if (mine === turn && name !== 'chat') scrollTo(0, 0);
}
let again;
async function start() {
  clearTimeout(again);
  try { [store.app, store.status] = await Promise.all([api('app'), api('status')]); } catch (e) {
    drawNav();
    again = setTimeout(start, 8000);
    return fill(view, h('div', { class: 'stage' }, coreView(), h('div', { class: 'say' }, h('h1', {}, "Can't reach Embron"), h('p', { class: 'soft' }, 'Turn on Tailscale on this device and check that the laptop is running.'), h('button', { class: 'btn main', onclick: act(start) }, 'Try again'))));
  }
  connect();
  boot();
  await route();
}
/** The first look of a visit: what is there and how it is. It covers nothing for longer than a second and a half. */
function boot() {
  if (booted || voice.device.calm || matchMedia('(prefers-reduced-motion: reduce)').matches) return;
  booted = true;
  try { if (sessionStorage.getItem('booted')) return; sessionStorage.setItem('booted', '1'); } catch { /* shows it */ }
  const d = store.status.desktop, v = store.app.voice, el = h('div', { id: 'boot', onclick: () => el.remove() }, h('b', {}, 'Embron'),
    [['Laptop', 'ready', 1], ['Connection', location.protocol === 'https:' ? 'encrypted' : 'private network', 1], ['PC', d ? d.busy ? 'working' : 'awake' : 'asleep', !!d],
      ['Voice', v.speak ? 'ready' : 'not installed', v.speak], ['Tools', `${visible().length} loaded`, !Object.keys(store.app.errors).length]]
      .map(([k, s, ok], i) => h('div', { style: `animation-delay:${.1 + i * .14}s` }, h('span', {}, k), h('span', { class: ok ? 'ok' : 'soft' }, s))));
  document.body.append(el);
  setTimeout(() => el.classList.add('off'), 1150); setTimeout(() => el.remove(), 1500);
}
let booted = false;
on('job', j => {
  const before = working.size;
  j.status === 'running' ? working.set(j.id, j.kind) : working.delete(j.id);
  if (before !== working.size) drawNav();
});
on('reminder', r => toast('Reminder: ' + r.text));
on('voice-problem', why => toast(why, true));
let bar;
on('online', async ok => {
  if (!ok) { bar = h('p', { class: 'offline', role: 'alert' }, 'Lost contact with the laptop. Trying again.'); view.prepend(bar); }
  else { bar?.remove(); if (!/^#\/(chat|talk)/.test(location.hash) && !document.activeElement?.closest('form')) route(); }
});
addEventListener('hashchange', route);
addEventListener('online', () => setTimeout(start, 500));
if ('serviceWorker' in navigator && isSecureContext) navigator.serviceWorker.register('/sw.js').catch(() => {});
start();
