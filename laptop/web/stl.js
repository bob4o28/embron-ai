// stl.js - a small WebGL viewer for STL files: drag to turn, pinch or wheel to zoom, two fingers or right button to move.
// It shows a part as a hologram (bright edges, hidden edges faint, sizes measured in place) or as solid steel.
import { h, fill } from '/lib.js';
import { device } from '/voice.js';

function parse(buf) {
  const dv = new DataView(buf), n = buf.byteLength > 84 ? dv.getUint32(80, true) : 0;
  if (n && 84 + n * 50 === buf.byteLength) {
    const p = new Float32Array(n * 9);
    for (let i = 0; i < n; i++) for (let k = 0; k < 9; k++) p[i * 9 + k] = dv.getFloat32(84 + i * 50 + 12 + k * 4, true);
    return p;
  }
  const out = [];
  for (const m of new TextDecoder().decode(buf).matchAll(/vertex\s+(\S+)\s+(\S+)\s+(\S+)/g)) out.push(+m[1], +m[2], +m[3]);
  if (!out.length) throw new Error('the file has no triangles');
  return new Float32Array(out);
}

/** Flat normals, plus the edges a drawing would show (where two faces meet at more than 25 degrees). */
function geometry(p) {
  const nrm = new Float32Array(p.length), edges = new Map(), lines = [];
  const key = i => `${Math.round(p[i] * 500)},${Math.round(p[i + 1] * 500)},${Math.round(p[i + 2] * 500)}`;
  for (let i = 0; i < p.length; i += 9) {
    const ux = p[i + 3] - p[i], uy = p[i + 4] - p[i + 1], uz = p[i + 5] - p[i + 2], vx = p[i + 6] - p[i], vy = p[i + 7] - p[i + 1], vz = p[i + 8] - p[i + 2];
    let nx = uy * vz - uz * vy, ny = uz * vx - ux * vz, nz = ux * vy - uy * vx;
    const l = Math.hypot(nx, ny, nz) || 1; nx /= l; ny /= l; nz /= l;
    for (let k = 0; k < 9; k += 3) { nrm[i + k] = nx; nrm[i + k + 1] = ny; nrm[i + k + 2] = nz; }
    const ks = [key(i), key(i + 3), key(i + 6)];
    for (const [a, b] of [[0, 1], [1, 2], [2, 0]]) {
      const id = ks[a] < ks[b] ? ks[a] + '|' + ks[b] : ks[b] + '|' + ks[a], other = edges.get(id);
      if (!other) edges.set(id, [nx, ny, nz]);
      else if (other[0] * nx + other[1] * ny + other[2] * nz < 0.906) lines.push(...p.subarray(i + a * 3, i + a * 3 + 3), ...p.subarray(i + b * 3, i + b * 3 + 3));
    }
  }
  return { nrm, lines: new Float32Array(lines) };
}

const VS = `attribute vec3 p,n;uniform mat4 m;uniform mat3 r;uniform float push;uniform vec2 off;varying vec3 vn;varying float z;
void main(){vn=r*n;z=p.z;gl_Position=m*vec4(p,1.);gl_Position.z-=push;gl_Position.xy+=off;}`;
const FS = `precision highp float;varying vec3 vn;varying float z;uniform vec4 line;uniform float holo,top,scan,band;
void main(){if(z>top)discard;float near=max(0.,1.-abs(z-scan)/band);if(line.a>0.){gl_FragColor=vec4(mix(line.rgb,vec3(1.,.62,.3),near*holo),1.)*line.a;return;}
vec3 n=normalize(vn);if(n.z<0.)n=-n;
if(holo>.5){float f=pow(1.-n.z,1.6);vec3 g=vec3(.16,.55,.80)*(.06+.27*f)+vec3(1.,.5,.2)*near*.2;gl_FragColor=vec4(g,.05+.2*f);return;}
float d=max(dot(n,normalize(vec3(-.45,.6,.75))),0.),b=max(dot(n,normalize(vec3(.8,-.2,.4))),0.);
float s=pow(max(dot(n,normalize(vec3(-.2,.35,1.))),0.),24.);
vec3 c=vec3(.40,.47,.52)+vec3(.42,.42,.40)*d+vec3(.05,.08,.16)*b+vec3(.18)*s;gl_FragColor=vec4(c,1.);}`;

export async function show(el, url) {
  const r = await fetch(url);
  if (!r.ok) throw new Error('the file is gone');
  const pos = parse(await r.arrayBuffer()), { nrm, lines } = geometry(pos);
  const lo = [1e9, 1e9, 1e9], hi = [-1e9, -1e9, -1e9];
  for (let i = 0; i < pos.length; i++) { const k = i % 3; if (pos[i] < lo[k]) lo[k] = pos[i]; if (pos[i] > hi[k]) hi[k] = pos[i]; }
  const mid = lo.map((v, k) => (v + hi[k]) / 2), size = hi.map((v, k) => v - lo[k]), rad = Math.hypot(...size) / 2 || 1;

  const cv = h('canvas', { tabIndex: 0, role: 'img', 'aria-label': `3D view of the part, ${size.map(v => v.toFixed(1)).join(' by ')} mm. Arrow keys turn it.` });
  // WebGL draws on a hidden canvas and the picture is copied over: a WebGL canvas half under the menu bar showed up cut off
  const back = document.createElement('canvas'), flat = cv.getContext('2d'), small = document.createElement('canvas'), soft = small.getContext('2d');
  const gl = back.getContext('webgl', { antialias: true, alpha: true, preserveDrawingBuffer: true });
  if (!gl) throw new Error('this browser has no WebGL');
  let yaw = -0.7, pitch = 0.5, zoom = 1, pan = [0, 0], holo = true, held = 0, seen = 0, last = 0;
  const calm = device.calm || matchMedia('(prefers-reduced-motion: reduce)').matches, GROW = 1500;
  const touch = () => { held = performance.now(); draw(); };
  const VIEWS = { '3D': [-0.7, 0.5], Front: [0, 0], Top: [0, Math.PI / 2], Right: [-Math.PI / 2, 0] };
  const bar = h('div', { class: 'views' }, Object.entries(VIEWS).map(([n, [y, p]]) => h('button', { type: 'button', onclick: () => { yaw = y; pitch = p; zoom = 1; pan = [0, 0]; held = Infinity; draw(); } }, n)),
    h('button', { type: 'button', 'aria-pressed': 'false', onclick: e => { holo = !holo; e.target.setAttribute('aria-pressed', String(!holo)); draw(); } }, 'Solid'));
  fill(el, cv, bar, h('p', { class: 'dims' }, `${size[0].toFixed(1)} × ${size[1].toFixed(1)} × ${size[2].toFixed(1)} mm`));

  const sh = (t, s) => { const o = gl.createShader(t); gl.shaderSource(o, s); gl.compileShader(o); return o; };
  const pr = gl.createProgram();
  gl.attachShader(pr, sh(gl.VERTEX_SHADER, VS)); gl.attachShader(pr, sh(gl.FRAGMENT_SHADER, FS)); gl.linkProgram(pr); gl.useProgram(pr);
  const buf = d => { const b = gl.createBuffer(); gl.bindBuffer(gl.ARRAY_BUFFER, b); gl.bufferData(gl.ARRAY_BUFFER, d, gl.STATIC_DRAW); return b; };
  const bp = buf(pos), bn = buf(nrm), bl = buf(lines), ap = gl.getAttribLocation(pr, 'p'), an = gl.getAttribLocation(pr, 'n');
  const u = n => gl.getUniformLocation(pr, n), um = u('m'), ur = u('r'), ul = u('line'), up = u('push'), uo = u('off'), uh = u('holo'), ut = u('top'), us = u('scan'), ub = u('band');
  gl.enable(gl.DEPTH_TEST);

  let due = 0;
  const draw = () => { due ||= requestAnimationFrame(now => { due = 0; paint(now); }); };   // once per screen refresh
  let onScreen = true;
  new IntersectionObserver(e => { onScreen = e[0].isIntersecting; if (onScreen) draw(); }).observe(cv);
  function paint(now) {
    const dt = Math.min(.1, (now - last) / 1000); last = now; seen ||= now;
    const grown = calm ? 1 : Math.min(1, (now - seen) / GROW), moving = holo && !calm && onScreen && cv.isConnected && !document.hidden;
    if (moving && held !== Infinity && now - held > 2500 && !pts.size) yaw += dt * .3;
    if (moving || grown < 1 && cv.isConnected) draw();
    const w = cv.clientWidth, H = cv.clientHeight, dpr = Math.min(devicePixelRatio || 1, 2);
    if (!w || !H) return;
    const W = Math.round(w * dpr), T = Math.round(H * dpr);
    if (cv.width !== W || cv.height !== T) { cv.width = back.width = W; cv.height = back.height = T; }
    gl.viewport(0, 0, cv.width, cv.height); gl.clearColor(0, 0, 0, 0); gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
    // Z up, looking along +Y (like SolidWorks "front"); an orthographic view, so sizes can be compared
    const cy = Math.cos(yaw), sy = Math.sin(yaw), cp = Math.cos(pitch), sp = Math.sin(pitch);
    const X = [cy, -sy, 0], Y = [sp * sy, sp * cy, cp], Z = [-cp * sy, -cp * cy, sp];
    const s = zoom / (rad * 1.08), sx = s * Math.min(1, H / w), syy = s * Math.min(1, w / H), sz = -0.45 / rad;
    const dot = a => a[0] * mid[0] + a[1] * mid[1] + a[2] * mid[2];
    gl.uniformMatrix4fv(um, false, [X[0] * sx, Y[0] * syy, Z[0] * sz, 0, X[1] * sx, Y[1] * syy, Z[1] * sz, 0, X[2] * sx, Y[2] * syy, Z[2] * sz, 0,
      -dot(X) * sx + pan[0], -dot(Y) * syy + pan[1], -dot(Z) * sz, 1]);
    gl.uniformMatrix3fv(ur, false, [X[0], Y[0], Z[0], X[1], Y[1], Z[1], X[2], Y[2], Z[2]]);
    const at = (b, loc) => { gl.bindBuffer(gl.ARRAY_BUFFER, b); gl.enableVertexAttribArray(loc); gl.vertexAttribPointer(loc, 3, gl.FLOAT, false, 0, 0); };
    const high = size[2] || 1, top = grown < 1 ? lo[2] + high * grown : hi[2] + 1;
    gl.uniform1f(uh, holo ? 1 : 0); gl.uniform1f(ut, top); gl.uniform1f(ub, high * .05 + .01); gl.uniform2f(uo, 0, 0);
    gl.uniform1f(us, !holo || calm ? 1e9 : grown < 1 ? top : lo[2] + high * (.5 + .5 * Math.sin(now / 1500)));
    const tri = () => { at(bp, ap); at(bn, an); gl.uniform4f(ul, 0, 0, 0, 0); gl.uniform1f(up, 0); gl.drawArrays(gl.TRIANGLES, 0, pos.length / 3); };
    const wire = (r, g, b, a, wide) => {
      if (!lines.length) return;
      at(bl, ap); gl.disableVertexAttribArray(an); gl.vertexAttrib3f(an, 0, 0, 1); gl.uniform4f(ul, r, g, b, a); gl.uniform1f(up, 0.002);
      for (const [x, y] of wide ? [[0, 0], [1, 0], [0, 1], [1, 1]] : [[0, 0]]) { gl.uniform2f(uo, x * 2 / W, y * 2 / T); gl.drawArrays(gl.LINES, 0, lines.length / 3); }
      gl.uniform2f(uo, 0, 0);
    };
    flat.clearRect(0, 0, W, T);
    if (!holo) { tri(); wire(.07, .13, .18, 1); flat.drawImage(back, 0, 0); return; }
    gl.colorMask(false, false, false, false); tri(); gl.colorMask(true, true, true, true);       // only the depth, to know which edges are hidden
    gl.enable(gl.BLEND); gl.blendFunc(gl.ONE, gl.ONE); gl.depthMask(false);
    gl.disable(gl.DEPTH_TEST); tri(); wire(.25, .62, .85, .2); gl.enable(gl.DEPTH_TEST); gl.depthFunc(gl.LEQUAL);
    wire(.56, .88, 1, 1, dpr > 1);
    gl.depthMask(true); gl.disable(gl.BLEND);
    small.width = Math.ceil(W / 6); small.height = Math.ceil(T / 6); soft.drawImage(back, 0, 0, small.width, small.height);
    flat.globalCompositeOperation = 'lighter';
    ground(); flat.globalAlpha = .55; flat.drawImage(small, 0, 0, W, T); flat.globalAlpha = 1; flat.drawImage(back, 0, 0);
    flat.globalCompositeOperation = 'source-over';
    if (grown === 1) sizes();

    function spot(p) { const q = p.map((v, k) => v - mid[k]), d = a => a[0] * q[0] + a[1] * q[1] + a[2] * q[2]; return [(d(X) * sx + pan[0] + 1) / 2 * W, (1 - d(Y) * syy - pan[1]) / 2 * T]; }
    function ground() {                                                                             // two rings under the part
      flat.strokeStyle = 'rgba(70,175,235,.24)'; flat.lineWidth = dpr;
      for (const k of [1.12, 1.4]) { flat.beginPath(); for (let i = 0; i <= 72; i++) { const a = i / 72 * 6.2832, q = spot([mid[0] + Math.cos(a) * rad * k, mid[1] + Math.sin(a) * rad * k, lo[2] - rad * .12]); flat[i ? 'lineTo' : 'moveTo'](q[0], q[1]); } flat.stroke(); }
    }
    function sizes() {
      const o = rad * .16, [x0, y0, z0] = lo, [x1, y1, z1] = hi;
      flat.font = `650 ${15 * dpr}px SofiaC, sans-serif`; flat.textAlign = 'center'; flat.textBaseline = 'middle'; flat.lineWidth = dpr;
      // measured on the sides that face you
      const fy = cy > 0 ? y0 - o : y1 + o, fx = sy > 0 ? x0 - o : x1 + o, cx = sy * cy > 0 ? x1 + o : x0 - o, gy = cy > 0 ? y0 - o : y1 + o;
      for (const [a, b, n] of [[[x0, fy, z0], [x1, fy, z0], size[0]], [[fx, y0, z0], [fx, y1, z0], size[1]], [[cx, gy, z0], [cx, gy, z1], size[2]]]) {
        const A = spot(a), B = spot(b), L = Math.hypot(B[0] - A[0], B[1] - A[1]);
        if (L < 30 * dpr) continue;
        const ux = (B[0] - A[0]) / L * 5 * dpr, uy = (B[1] - A[1]) / L * 5 * dpr, mx = (A[0] + B[0]) / 2, my = (A[1] + B[1]) / 2, t = String(+n.toFixed(1));
        flat.strokeStyle = 'rgba(255,190,130,.9)'; flat.beginPath(); flat.moveTo(...A); flat.lineTo(...B);
        for (const p of [A, B]) { flat.moveTo(p[0] - uy, p[1] + ux); flat.lineTo(p[0] + uy, p[1] - ux); }
        flat.stroke();
        const w = flat.measureText(t).width + 10 * dpr; flat.fillStyle = '#07131d'; flat.fillRect(mx - w / 2, my - 10 * dpr, w, 20 * dpr); flat.fillStyle = 'rgb(255,208,160)'; flat.fillText(t, mx, my + dpr);
      }
    }
  }

  const pts = new Map();
  cv.addEventListener('pointerdown', e => { touch(); cv.setPointerCapture(e.pointerId); pts.set(e.pointerId, [e.clientX, e.clientY]); });
  const up2 = e => { pts.delete(e.pointerId); touch(); };
  cv.addEventListener('pointerup', up2); cv.addEventListener('pointercancel', up2);
  cv.addEventListener('contextmenu', e => e.preventDefault());
  cv.addEventListener('pointermove', e => {
    const a = pts.get(e.pointerId);
    if (!a) return;
    const dx = e.clientX - a[0], dy = e.clientY - a[1], w = cv.clientWidth, H = cv.clientHeight;
    if (pts.size === 2) {
      const o = [...pts.entries()].find(([k]) => k !== e.pointerId)[1];
      zoom *= Math.hypot(e.clientX - o[0], e.clientY - o[1]) / (Math.hypot(a[0] - o[0], a[1] - o[1]) || 1);
      pan[0] += dx / w; pan[1] -= dy / H;
    } else if (e.buttons & 2 || e.shiftKey) { pan[0] += 2 * dx / w; pan[1] -= 2 * dy / H; }
    else { yaw += dx * 0.009; pitch = Math.max(-Math.PI / 2, Math.min(Math.PI / 2, pitch + dy * 0.009)); }
    zoom = Math.max(0.3, Math.min(20, zoom));
    pts.set(e.pointerId, [e.clientX, e.clientY]);
    touch();
  });
  cv.addEventListener('wheel', e => { e.preventDefault(); zoom = Math.max(0.3, Math.min(20, zoom * Math.exp(-e.deltaY * 0.0012))); touch(); }, { passive: false });
  cv.addEventListener('keydown', e => {
    const k = { ArrowLeft: [-.15, 0], ArrowRight: [.15, 0], ArrowUp: [0, -.15], ArrowDown: [0, .15] }[e.key];
    if (k) { e.preventDefault(); yaw += k[0]; pitch += k[1]; touch(); }
  });
  new ResizeObserver(draw).observe(cv);
  draw();
}
