// core.js - Embron's core: a spun metal shell made of points, inside rings that show real readings.
// It is cold blue at rest and heats up to ember colours as the machines work. Everything is drawn on one canvas.
const TAU = Math.PI * 2, mix = (a, b, t) => a + (b - a) * t, clamp = (x, a = 0, b = 1) => Math.min(b, Math.max(a, x));
const HEAT = [[44, 160, 240], [110, 215, 255], [255, 205, 96], [255, 140, 50], [255, 84, 30]];     // cold steel to ember
export function heat(t) {
  const x = clamp(t) * (HEAT.length - 1), i = Math.min(HEAT.length - 2, Math.floor(x));
  return HEAT[i].map((c, k) => Math.round(mix(c, HEAT[i + 1][k], x - i)));
}
// each state is a shape (radius along the height), how hot, how fast it turns, how far it leans
const SHAPES = {
  asleep: { r: u => .92 * u, z: u => .05 * u * u, heat: 0, spin: .1, tilt: 1.02, glow: .35 },
  idle: { r: u => .96 * u, z: u => .3 * u ** 3, heat: .1, spin: .22, tilt: .98, glow: .75 },
  listening: { r: u => .3 + .62 * u ** .7, z: u => .95 * u - .35, heat: .2, spin: .5, tilt: .72, glow: 1 },
  thinking: { r: (u, t) => .42 + .3 * Math.sin(u * 5 + t * 1.6) * (1 - .3 * u) + .14 * u, z: u => 1.3 * u - .6, heat: .55, spin: 1.15, tilt: .55, glow: 1 },
  working: { r: u => .2 + .72 * u * u + .07 * Math.sin(u * 9), z: u => 1.15 * u - .55, heat: .95, spin: 1.7, tilt: .62, glow: 1.1 },
  speaking: { r: u => .95 * u, z: (u, t, a) => .1 * u + (.05 + .5 * a) * Math.sin(u * 11 - t * 9) * (1 - .35 * u), heat: .26, spin: .5, tilt: .9, glow: 1.2 },
};
const ROWS = 30, COLS = 56;

export class Core {
  /** gauges: [{ value 0..1 or null }] drawn as rings from the outside in. marks: hours (0..24) of today's reminders. */
  constructor(canvas, calm) {
    this.c = canvas; this.g = canvas.getContext('2d');
    this.state = 'idle'; this.level = 0; this.wave = null; this.gauges = [null, null, null]; this.marks = []; this.shown = [0, 0, 0];
    this.p = { heat: 0, spin: .2, tilt: 1, glow: 0 }; this.turn = 0; this.born = performance.now(); this.last = 0; this.amp = 0;
    this.prof = Array.from({ length: ROWS }, (_, i) => [i / ROWS, 0]);
    this.calm = calm || matchMedia('(prefers-reduced-motion: reduce)').matches;
    this.ro = new ResizeObserver(() => this.size()); this.ro.observe(canvas); this.size();
    this.tick = this.tick.bind(this); requestAnimationFrame(this.tick);
  }
  set(state) { this.state = SHAPES[state] ? state : 'idle'; this.again(); }
  /** With calm on, the core is drawn only when something changed. */
  again() { if (this.calm) requestAnimationFrame(this.tick); }
  stop() { this.dead = true; this.ro.disconnect(); }
  size() {
    const d = Math.min(devicePixelRatio || 1, 2), w = this.c.clientWidth || 300;
    this.c.width = this.c.height = Math.round(w * d); this.d = d;
  }
  tick(now) {
    if (this.dead) return;
    if (this.c.isConnected) this.seen = true; else if (this.seen) return this.stop();
    if (!this.calm) requestAnimationFrame(this.tick);
    if (document.hidden) return;
    const quiet = this.state === 'idle' || this.state === 'asleep';
    if (!this.calm && quiet && now - this.born > 4000 && now - this.last < 30) return;     // half the frames at rest: saves the battery
    const dt = Math.min(.1, (now - (this.last || now)) / 1000); this.last = now;
    this.draw(now / 1000, this.calm ? 1 : dt, this.calm ? 9 : (now - this.born) / 1000);
  }
  draw(t, dt, age) {
    const g = this.g, W = this.c.width, R = W / 2, s = SHAPES[this.state], k = 1 - Math.exp(-dt * 3.2), px = this.d;
    for (const n of ['heat', 'spin', 'tilt', 'glow']) this.p[n] = mix(this.p[n], s[n], k);
    this.amp = mix(this.amp, this.level, 1 - Math.exp(-dt * 16));
    this.turn += dt * this.p.spin;
    const hot = heat(this.p.heat), rgb = hot.join(), cold = '104,196,238', open = clamp((age - .15) / 1.3), ease = 1 - (1 - open) ** 3;
    g.clearRect(0, 0, W, W); g.save(); g.translate(R, R); g.lineCap = 'butt';

    // light behind the core
    const lit = this.p.glow * (.75 + .25 * Math.sin(t * 1.4)) + this.amp * .7, gl = g.createRadialGradient(0, 0, 0, 0, 0, R * .74);
    gl.addColorStop(0, `rgba(${rgb},${.34 * lit})`); gl.addColorStop(.45, `rgba(${rgb},${.1 * lit})`); gl.addColorStop(1, `rgba(${rgb},0)`);
    g.fillStyle = gl; g.fillRect(-R, -R, W, W);

    // the day: 24 hours around the edge, midnight at the bottom, noon at the top
    const day = h => (h / 24) * TAU + Math.PI / 2, D = new Date(), hour = D.getHours() + D.getMinutes() / 60;
    for (let i = 0; i < 96 * ease; i++) {
      const a = day(i / 4), big = i % 24 === 0, mid = i % 4 === 0, r1 = R * .975, r0 = r1 - R * (big ? .05 : mid ? .03 : .014), past = i / 4 <= hour;
      g.strokeStyle = `rgba(${cold},${past ? (mid ? .95 : .55) : (mid ? .38 : .2)})`; g.lineWidth = px * (big ? 2 : 1);
      g.beginPath(); g.moveTo(Math.cos(a) * r0, Math.sin(a) * r0); g.lineTo(Math.cos(a) * r1, Math.sin(a) * r1); g.stroke();
    }
    g.fillStyle = 'rgb(255,139,61)';
    for (const m of this.marks) { const a = day(m); g.beginPath(); g.arc(Math.cos(a) * R * .905, Math.sin(a) * R * .905, px * 3 * ease, 0, TAU); g.fill(); }
    { const a = day(hour); g.fillStyle = '#eafaff'; g.beginPath(); g.moveTo(Math.cos(a) * R * .925, Math.sin(a) * R * .925);
      for (const o of [-.022, .022]) g.lineTo(Math.cos(a + o) * R * .885, Math.sin(a + o) * R * .885); g.fill(); }

    // readings: three open rings that fill up and turn from blue to ember when they get high
    this.gauges.forEach((v, i) => {
      const to = v == null ? 0 : clamp(v); this.shown[i] = mix(this.shown[i], to, k);
      const r = R * (.835 - i * .062), from = Math.PI * .75, span = Math.PI * 1.5 * ease, x = this.shown[i], c = heat(x < .7 ? .12 : .12 + (x - .7) * 2.8).join();
      g.lineWidth = R * .026; g.setLineDash([R * .012, R * .007]);
      g.strokeStyle = `rgba(${cold},${v == null ? .08 : .17})`; g.beginPath(); g.arc(0, 0, r, from, from + span); g.stroke();
      if (x > .004) { g.strokeStyle = `rgba(${c},.92)`; g.beginPath(); g.arc(0, 0, r, from, from + span * x); g.stroke(); }
      g.setLineDash([]);
    });

    // two loose arcs that turn against each other: only movement, faster when there is work
    [[.645, 1, .9, 2.2], [.62, -1.35, .35, 1.2], [.645, 1, .5, 2.2]].forEach(([r, v, len, w], i) => {
      const a = this.turn * v * 1.3 + i * 2.6; g.strokeStyle = `rgba(${rgb},${.85 * ease})`; g.lineWidth = px * w;
      g.beginPath(); g.arc(0, 0, R * r, a, a + len * ease); g.stroke();
    });

    // the voice: a ring that carries the sound
    const lift = this.state === 'speaking' || this.state === 'listening' ? 1 : 0; this.lift = mix(this.lift || 0, lift, k);
    if (this.lift > .02) {
      g.strokeStyle = `rgba(${rgb},${.9 * this.lift})`; g.lineWidth = px * 1.6; g.beginPath();
      for (let i = 0; i <= 180; i++) {
        const a = i / 180 * TAU, w = this.wave ? this.wave[Math.floor(Math.abs((i + 90) % 90 - 45) / 45 * this.wave.length * .6)] / 255 : (.5 + .5 * Math.sin(i * 1.7 + t * 11) * Math.sin(i * .37 - t * 5)) * this.amp;
        const r = R * (.565 + .07 * w * this.lift); g[i ? 'lineTo' : 'moveTo'](Math.cos(a - Math.PI / 2) * r, Math.sin(a - Math.PI / 2) * r);
      }
      g.stroke();
    }

    // a slow sweep, like a dial indicator going round
    { const a = this.turn * .9; g.lineWidth = R * .1; for (let i = 0; i < 26; i++) { g.strokeStyle = `rgba(${rgb},${.15 * (1 - i / 26) * ease * this.p.glow})`; g.beginPath(); g.arc(0, 0, R * .575, a - (i + 1) * .035, a - i * .035); g.stroke(); } }

    // the shell: a profile turned about its axis, like a part on the spinning lathe
    const ct = Math.cos(this.p.tilt), st = Math.sin(this.p.tilt), S = R * .535 * mix(.25, 1, ease), dot = Math.max(1.4, R / 150);
    for (let i = 0; i < ROWS; i++) {
      const u = (i + 1) / ROWS, q = this.prof[i]; q[0] = mix(q[0], s.r(u, t, this.amp), k * 1.4 > 1 ? 1 : k * 1.4); q[1] = mix(q[1], s.z(u, t, this.amp), this.state === 'speaking' ? .5 : Math.min(1, k * 1.4));
      const tone = heat(clamp(this.p.heat * (1.25 - .7 * Math.abs(u - .55) * 2) + this.amp * .25));
      const near = new Path2D(), far = new Path2D();
      for (let j = 0; j < COLS; j++) {
        const a = j / COLS * TAU + this.turn + i * .035, x = Math.cos(a) * q[0], y0 = Math.sin(a) * q[0], y = y0 * ct - q[1] * st, z = y0 * st + q[1] * ct;
        const f = 1 / (1.9 - z * .28) * 1.9, d = dot * f; (z > 0 ? near : far).rect(x * S * f - d / 2, y * S * f - d / 2, d, d);
      }
      g.globalCompositeOperation = 'lighter';
      g.fillStyle = `rgba(${tone},${.42 * ease * Math.min(1, this.p.glow + .2)})`; g.fill(far);
      g.fillStyle = `rgba(${tone},${.95 * ease * Math.min(1, this.p.glow + .15)})`; g.fill(near);
    }
    g.restore();
  }
}
