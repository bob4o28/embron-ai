// mic.js - hands the microphone's sound to voice.js in small pieces, while you speak.
registerProcessor('mic', class extends AudioWorkletProcessor {
  constructor() { super(); this.buf = new Float32Array(1024); this.n = 0; }
  process([input]) {
    const x = input[0];
    if (x) { this.buf.set(x, this.n); this.n += x.length; if (this.n >= 1024) { this.port.postMessage(this.buf); this.buf = new Float32Array(1024); this.n = 0; } }
    return true;
  }
});
