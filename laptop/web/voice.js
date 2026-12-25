// voice.js - speaking and listening in the browser. The sound is made and understood on your laptop or PC (voice.py):
// the browser only plays it and records it. The browser's own speech service is never used, because it sends sound away.
import { api, fire, on, store, busy } from '/lib.js';

/** Choices that belong to this phone or PC, not to Embron. read: answers aloud, tell: finished jobs and reminders aloud,
 *  hands: keep listening after an answer, pause: how long you are quiet before it answers (ms), times: show how long it took,
 *  calm: less movement. */
export const device = { read: false, tell: false, hands: false, pause: 600, times: false, calm: false };
try { Object.assign(device, JSON.parse(localStorage.getItem('embron-device') || '{}')); } catch { /* private window */ }
export const setDevice = change => { Object.assign(device, change); try { localStorage.setItem('embron-device', JSON.stringify(device)); } catch { /* not kept */ } };
export const canSpeak = () => !!store.app.voice?.speak;
export const canHear = () => !!store.app.voice?.hear;

/** The last question, for "how long it took": when you stopped, when it was understood, when the first sound came, and where. */
export const times = {};
/** Talk was opened: the laptop loads the voice, wakes the PC and loads the chat model meanwhile. */
let asked = 0;
export function ready() {
  if (!(canSpeak() || canHear()) || Date.now() - asked < 45000) return;
  asked = Date.now(); api('voice/ready', {}).catch(() => { asked = 0; });
}

let ac, an, bins;
function audio() {
  ac ??= new AudioContext();
  if (!an) { an = ac.createAnalyser(); an.fftSize = 128; an.smoothingTimeConstant = .7; bins = new Uint8Array(an.frequencyBinCount); an.connect(ac.destination); }
  return ac;
}
// browsers allow sound only after a tap: use the first one, so a reminder can speak later
addEventListener('pointerdown', () => { if (canSpeak()) audio().resume().catch(() => {}); }, { passive: true });

/** Two short notes, made here: up when it starts to listen, down when it stops. */
function chime(up) {
  const c = audio(), t = c.currentTime;
  (up ? [660, 990] : [880, 587]).forEach((f, i) => {
    const o = c.createOscillator(), g = c.createGain(), at = t + i * .075;
    o.type = 'triangle'; o.frequency.value = f; g.gain.setValueAtTime(0, at); g.gain.linearRampToValueAtTime(.12, at + .012); g.gain.exponentialRampToValueAtTime(.0008, at + .2);
    o.connect(g).connect(c.destination); o.start(at); o.stop(at + .22);
  });
}

// ---------------------------------------------------------------- speaking
let todo = [], nodes = [], timers = [], end = 0, ctl = null, state = 'quiet';
const tell = (s, text) => { state = s; fire('voice', { state: s, text }); };
export const speaking = () => state === 'speaking';
export const voiceState = () => state;

export function hush() {
  todo = []; ctl?.abort(); ctl = null;
  for (const n of nodes) { n.onended = null; try { n.stop(); } catch { /* not started */ } }
  timers.forEach(clearTimeout); nodes = []; timers = []; end = 0;
  if (state === 'speaking') tell('quiet');
}
/** Say it after what is being said now. Returns at once. */
export function say(text) {
  if (!canSpeak() || !text?.trim()) return;
  todo.push(text);
  if (!ctl) pump().catch(e => { ctl = null; todo = []; if (e.name !== 'AbortError') { fire('voice-problem', e.message); if (!nodes.length) tell('quiet'); } });
}
async function pump() {
  const me = ctl = new AbortController(), c = audio();
  await c.resume();
  while (todo.length) {
    const r = await fetch('/api/voice/say', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ text: todo.shift() }), signal: me.signal });
    if (!r.ok) throw new Error((await r.json().catch(() => ({}))).error || 'The voice did not answer.');
    const rd = r.body.getReader();
    let have = new Uint8Array(0);
    const take = async n => {
      while (have.length < n) {
        const { done, value } = await rd.read();
        if (done) return null;
        const b = new Uint8Array(have.length + value.length); b.set(have); b.set(value, have.length); have = b;
      }
      const out = have.slice(0, n); have = have.slice(n);
      return out;
    };
    const block = async () => { const l = await take(4); return l && take(new DataView(l.buffer).getUint32(0)); };
    for (;;) {
      const text = await block(), wav = text && await block();
      if (!wav) break;
      const buf = await c.decodeAudioData(wav.buffer);
      if (ctl !== me) return;
      if (times.heard && !times.spoke) { times.spoke = performance.now(); times.voice = r.headers.get('X-Voice'); fire('voice-times', times); }
      const n = c.createBufferSource(), at = Math.max(c.currentTime + .02, end), line = new TextDecoder().decode(text);
      n.buffer = buf; n.connect(an); n.start(at); end = at + buf.duration + .06; nodes.push(n);
      timers.push(setTimeout(() => tell('speaking', line), Math.max(0, (at - c.currentTime) * 1000)));
      n.onended = () => { nodes = nodes.filter(x => x !== n); if (!nodes.length && !ctl) { timers = []; tell('quiet'); } };
    }
  }
  if (ctl === me) { ctl = null; if (!nodes.length) tell('quiet'); }
}

/** How loud it is now: [0..1, the spectrum]. For the core. */
export function sound() {
  if (state === 'listening' && mic) return mic.read();
  if (state !== 'speaking' || !an) return [0, null];
  an.getByteFrequencyData(bins);
  let s = 0; for (let i = 1; i < 24; i++) s += bins[i];
  return [Math.min(1, s / 23 / 170), bins];
}

// where the first words may end: at a comma, or before a word where people take a breath as well
const EARLY = /[^\d\s][,;:](?=\s)|[^\s,;:](?= (?:because|while|whereas|which|but|since|although|unless|until|когато|защото|докато|понеже|въпреки|но) )/gi;
/** Read a chat answer aloud while the model is still writing it. done() runs when the job has ended. */
export function follow(job, done) {
  let at = 0, over = false;
  const feed = (text, last) => {
    const rest = (text || '').slice(at);
    let cut = last ? rest.length : 0;
    if (!last) for (const m of rest.matchAll(/[^\d\s][.!?…](?=\s)|\n/g)) cut = m.index + m[0].length;
    if (!last && !cut && !at) for (const m of rest.matchAll(EARLY)) if (m.index > 14) { cut = m.index + m[0].length; break; }     // the first words need not wait for a whole sentence
    if (!last && (rest.slice(0, cut).split('```').length % 2) === 0) return;            // inside a block of code
    if (cut) { const part = rest.slice(0, cut); say(last || /[^\p{L}\d]\s*$/u.test(part) ? part : part + ','); at += cut; }     // a comma: the voice goes on
  };
  const step = j => {
    if (over || j.id !== job.id || busy(j)) return;
    over = true; offs.forEach(f => f());
    if (j.status !== 'cancelled') j.kind === 'ask' && j.status === 'done' ? feed(j.result, true) : settled(j).then(x => say(inWords(x, true)));
    done?.(j);
  };
  const offs = [on('partial', p => { if (p.id === job.id && !over) feed(p.text); }), on('job', step)];
  mine.add(job.id);
  step(job);
  return () => { over = true; offs.forEach(f => f()); };
}
const mine = new Set();
// a segment may add its numbers just after the job is done: wait a moment for them
const settled = j => new Promise(r => setTimeout(r, 700)).then(() => api('jobs/' + j.id)).catch(() => j);
const BG = { Size: 'Размер', Holes: 'Отвори' };
/** A finished job in one or two spoken sentences. short: you asked for it just now, so its name is left out. */
export function inWords(j, short) {
  const bg = /[\u0400-\u04ff]/.test(j.text), what = j.text.split('\n')[0].slice(0, 90).replace(/[.\s]+$/, '');
  if (j.status === 'failed') return (bg ? 'Не се получи. ' : 'That did not work. ') + (j.result || '').slice(0, 300);
  if (j.kind === 'ask') return j.result;
  const head = j.status === 'partial' ? (bg ? 'Готово е, но го провери. ' : 'It is done, but check it. ') : bg ? 'Готово. ' : 'Done. ';
  if (j.kind === 'power') return bg ? head : j.result;
  const facts = (bg ? j.facts.filter(([k]) => BG[k]).map(([k, v]) => [BG[k], v]) : j.facts.slice(0, 3)).map(([k, v]) => `${k}: ${v}.`).join(' ');
  return head + (short && facts ? '' : `${what}. `) + facts;
}
// finished jobs and reminders, aloud, on devices where that is switched on
const waiting = new Set();
on('job', j => {
  if (busy(j)) return void waiting.add(j.id);
  if (waiting.delete(j.id) && device.tell && !mine.has(j.id) && !['cancelled'].includes(j.status) && j.kind !== 'ask') settled(j).then(x => say(inWords(x)));
});
on('reminder', r => { if (device.tell) { chime(true); say(r.text); } });

// ---------------------------------------------------------------- listening
let mic = null;
export const finish = () => mic?.stop();
const RATE = 16000;
// after one of these the sentence is not over: wait longer
const GOES_ON = /(?:^|\s)(?:and|or|but|the|an?|to|of|with|from|my|because|if|um+|uh+|и|или|но|на|за|със?|във?|от|до|по|да|че|ако|като|защото|ъъ+)[\s.,…]*$|,$/i;

/** The sound between two moments as 16 kHz, 16 bit, turned into text on the laptop or the PC. */
async function understand(parts, rate, from, to) {
  const x = new Float32Array(Math.max(1, to - from));
  let at = 0;
  for (const p of parts) { const a = Math.max(from - at, 0), b = Math.min(to - at, p.length); if (b > a) x.set(p.subarray(a, b), at + a - from); at += p.length; }
  const off = new OfflineAudioContext(1, Math.ceil(x.length * RATE / rate), RATE), s = off.createBufferSource(), buf = off.createBuffer(1, x.length, rate);
  buf.copyToChannel(x, 0); s.buffer = buf; s.connect(off.destination); s.start();
  const y = (await off.startRendering()).getChannelData(0), pcm = Int16Array.from(y, v => Math.max(-1, Math.min(1, v)) * 32767);
  const r = await fetch('/api/voice/hear', { method: 'POST', headers: { 'X-Embron': '1', 'Content-Type': 'application/octet-stream' }, body: pcm }), out = await r.json();
  if (!r.ok) throw new Error(out.error);
  return out.text;
}

/** Listens until you stop talking, and returns the text ('' when nothing was said). At every short pause it already works
 *  out what you said so far, so the text is there when the pause turns out to be the end. words(text) gets it as you speak. */
export async function listen(words) {
  if (!navigator.mediaDevices) throw new Error('Talking only works on the https address of Embron (or on the laptop itself).');
  hush(); ready();
  for (const k in times) delete times[k];
  const c = audio(); await c.resume();
  let stream;
  try { [stream] = await Promise.all([navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true, channelCount: 1 } }),
    c.micReady ??= c.audioWorklet.addModule('/mic.js').catch(e => { c.micReady = null; throw e; })]); }
  catch (e) { throw new Error(e.name === 'NotAllowedError' ? 'The browser may not use the microphone. Allow it for this page: tap the icon left of the address.' : e.name === 'NotFoundError' ? 'No microphone was found.' : `The microphone did not start: ${e.message}`); }
  const src = c.createMediaStreamSource(stream), a = c.createAnalyser(), wave = new Float32Array(1024), freq = new Uint8Array(64);
  const rec = new AudioWorkletNode(c, 'mic'), mute = c.createGain(), parts = [], rate = c.sampleRate;
  let frames = 0;
  rec.port.onmessage = e => { parts.push(e.data); frames += e.data.length; };
  mute.gain.value = 0; a.fftSize = 1024; src.connect(a); src.connect(rec).connect(mute).connect(c.destination);
  const loud = () => { a.getFloatTimeDomainData(wave); let s = 0; for (const v of wave) s += v * v; return Math.sqrt(s / wave.length); };
  const t0 = performance.now(), said = [];                   // said: what is understood for good, in a long message
  let floor = .01, spoke = 0, last = 0, lastFrame = 0, idle = t0, from = 0, guess = null, stopped, byHand = false;
  const over = new Promise(r => { stopped = r; });
  const text = () => [...said, guess?.text].filter(Boolean).join(' ');
  const think = () => {
    const g = guess = { at: last, to: Math.min(frames, lastFrame + Math.round(rate * .25)) };
    g.done = understand(parts, rate, from, g.to).then(t => { g.text = t; if (g === guess && t) words?.(text()); }, e => { g.error = e; });
  };
  mic = { stop: () => { byHand = true; stopped(); }, read: () => { a.getByteFrequencyData(freq); return [Math.min(1, loud() * 9), freq]; } };
  chime(true); tell('listening');
  const iv = setInterval(() => {
    const now = performance.now(), v = loud();
    if (now - t0 < 350) { from = frames; return; }                                      // our own chime
    if (v > Math.max(.012, floor * 2.6)) {
      if (!spoke) from = Math.max(from, frames - Math.round(rate * .5));
      if (guess) { if (guess.text && guess.to - from > rate * 8) { said.push(guess.text); from = guess.to; } guess = null; }
      spoke++; last = now; lastFrame = frames;
    } else floor = floor * .95 + v * .05;
    const quiet = now - last;
    if (now - t0 > 55000) return stopped();
    if (spoke < 3) { if (now - idle > 7000) stopped(); return; }
    if (quiet > 220 && !guess) think();
    if (!guess || quiet < device.pause) return;
    if (guess.error) return stopped();
    if (guess.text === '' && !said.length) { spoke = 0; guess = null; idle = now; return; }                      // a noise, not words
    if (guess.text != null ? !GOES_ON.test(guess.text) || quiet > Math.max(1500, device.pause * 1.6) : quiet > Math.max(1500, device.pause)) stopped();
  }, 40);
  await over;
  clearInterval(iv); stream.getTracks().forEach(t => t.stop()); src.disconnect(); rec.disconnect(); rec.port.onmessage = null; mic = null;
  if (spoke < 3 && !(byHand && spoke)) { tell('quiet'); return ''; }
  tell('understanding'); chime(false);
  try {
    if (!guess || guess.at !== last) think();
    await guess.done;
    if (guess.error) throw guess.error;
    times.end = last; times.heard = performance.now();
    return text();
  } finally { tell('quiet'); }
}
export const briefing = async () => { const { text } = await api('briefing'); hush(); say(text); return text; };
