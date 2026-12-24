// Hoogteprofiel van de etappe (of de veldritronde) onderaan in beeld: het
// profiel als gevuld silhouet, het gereden deel in een andere kleur, en een
// verticale lijn met een rode stip op de plek waar je nu rijdt. De andere
// renners staan er als kleine stippen in hun ploegkleur op.
// Het silhouet wordt één keer getekend (twee kleuren, offscreen); per frame
// alleen opnieuw samengesteld als de stip een pixel is opgeschoven.
const AHEAD = '#ffd600', DONE = '#7f8aa3';
const PAD = 6; // px rond het profiel

export class ProfileHud {
  // sample(f): hoogte (m) op fractie f (0..1) van de afstand.
  constructor(sample, n = 260) {
    this.box = document.getElementById('hud-profile');
    this.canvas = this.box.querySelector('canvas');
    this.h = new Float32Array(n + 1);
    let lo = Infinity, hi = -Infinity;
    for (let i = 0; i <= n; i++) {
      const v = sample(i / n);
      this.h[i] = v;
      if (v < lo) lo = v;
      if (v > hi) hi = v;
    }
    this.lo = lo;
    // een vlakke rit vult niet de hele hoogte: minstens 25 m bereik
    this.range = Math.max(25, hi - lo);
    this.px = -1;
    this.box.classList.remove('hidden');
    document.body.classList.add('has-profile');
    this.resize();
  }

  resize() {
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    const w = Math.round(this.canvas.clientWidth * dpr), h = Math.round(this.canvas.clientHeight * dpr);
    if (!w || !h) return;
    this.canvas.width = w;
    this.canvas.height = h;
    this.dpr = dpr;
    // twee lagen met hetzelfde silhouet: nog te rijden en gereden
    this.layers = [AHEAD, DONE].map((color) => {
      const c = document.createElement('canvas');
      c.width = w;
      c.height = h;
      const g = c.getContext('2d');
      g.fillStyle = color;
      g.beginPath();
      g.moveTo(this.xAt(0), h - PAD * dpr);
      const n = this.h.length - 1;
      for (let i = 0; i <= n; i++) g.lineTo(this.xAt(i / n), this.yAt(this.h[i]));
      g.lineTo(this.xAt(1), h - PAD * dpr);
      g.closePath();
      g.fill();
      return c;
    });
    this.px = -1;
    this.update(this.f ?? 0);
  }

  xAt(f) {
    const p = PAD * this.dpr;
    return p + f * (this.canvas.width - 2 * p);
  }

  // onderaan blijft altijd een strook van 22% staan (ook het laagste punt is zichtbaar)
  yAt(v) {
    const p = PAD * this.dpr, H = this.canvas.height - 2 * p;
    return p + H * (1 - (0.22 + 0.78 * ((v - this.lo) / this.range)));
  }

  heightAt(f) {
    const n = this.h.length - 1, t = Math.min(1, Math.max(0, f)) * n;
    const i = Math.min(n - 1, Math.floor(t));
    return this.h[i] + (this.h[i + 1] - this.h[i]) * (t - i);
  }

  // f: gereden fractie 0..1. others: [{f, color}] = de andere renners, als
  // stip op het profiel (hooguit een paar keer per seconde opnieuw getekend).
  update(f, others = null) {
    this.f = f = Math.min(1, Math.max(0, f));
    if (!this.layers) {
      this.resize(); // het HUD was nog verborgen toen we begonnen
      return;
    }
    const x = Math.round(this.xAt(f));
    this.tick = (this.tick ?? 0) + 1;
    if (x === this.px && !(others && this.tick % 8 === 0)) return;
    this.px = x;
    const c = this.canvas, g = c.getContext('2d'), d = this.dpr;
    g.clearRect(0, 0, c.width, c.height);
    g.drawImage(this.layers[0], 0, 0);
    if (x > 0) g.drawImage(this.layers[1], 0, 0, x, c.height, 0, 0, x, c.height);
    // waar we nu zijn: lijn over de volle hoogte, rode stip op het profiel
    g.fillStyle = 'rgba(255,255,255,0.9)';
    g.fillRect(x - d, PAD * d * 0.5, 2 * d, c.height - PAD * d);
    if (others) {
      for (const o of others) {
        const ox = this.xAt(Math.min(1, Math.max(0, o.f))), oy = this.yAt(this.heightAt(o.f));
        g.beginPath();
        g.arc(ox, oy, 3.6 * d, 0, Math.PI * 2);
        g.fillStyle = 'rgba(8,10,16,0.9)';
        g.fill();
        g.beginPath();
        g.arc(ox, oy, 2.6 * d, 0, Math.PI * 2);
        g.fillStyle = o.color;
        g.fill();
      }
    }
    const y = this.yAt(this.heightAt(f));
    g.beginPath();
    g.arc(x, y, 5.5 * d, 0, Math.PI * 2);
    g.fillStyle = '#ffffff';
    g.fill();
    g.beginPath();
    g.arc(x, y, 4 * d, 0, Math.PI * 2);
    g.fillStyle = '#ff2a2a';
    g.fill();
  }

  dispose() {
    this.box.classList.add('hidden');
    document.body.classList.remove('has-profile');
  }
}
