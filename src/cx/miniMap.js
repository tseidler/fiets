// Minimap van de veldritronde rechtsonder in beeld: het parcours van boven
// (noorden boven), het zand in zandkleur, de streep als dwarsstreepje, en
// een stip per renner (jij groter, met een witte rand). Het parcours wordt
// één keer getekend; de stippen een paar keer per seconde.
const INTERVAL = 0.1; // s tussen twee keer stippen tekenen

export class MiniMap {
  constructor(track) {
    this.track = track;
    this.box = document.getElementById('hud-map');
    this.canvas = this.box.querySelector('canvas');
    this.t = 0;
    this.box.classList.remove('hidden');
    this.base = null;
  }

  resize() {
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    const w = Math.round(this.canvas.clientWidth * dpr), h = Math.round(this.canvas.clientHeight * dpr);
    if (!w || !h) return;
    this.canvas.width = w;
    this.canvas.height = h;
    this.dpr = dpr;
    const t = this.track;
    let x0 = Infinity, x1 = -Infinity, z0 = Infinity, z1 = -Infinity;
    for (let k = 0; k < t.N; k++) {
      x0 = Math.min(x0, t.X[k]); x1 = Math.max(x1, t.X[k]);
      z0 = Math.min(z0, t.Z[k]); z1 = Math.max(z1, t.Z[k]);
    }
    const pad = 12 * dpr;
    const sc = Math.min((w - 2 * pad) / (x1 - x0), (h - 2 * pad) / (z1 - z0));
    this.ox = (w - (x1 - x0) * sc) / 2 - x0 * sc;
    this.oz = (h - (z1 - z0) * sc) / 2 - z0 * sc;
    this.sc = sc;
    // parcours: donkere rand, lichte lijn, zand in zandkleur
    const c = (this.base = document.createElement('canvas'));
    c.width = w;
    c.height = h;
    const g = c.getContext('2d');
    g.lineJoin = g.lineCap = 'round';
    const path = (filter) => {
      g.beginPath();
      let pen = false;
      for (let k = 0; k <= t.N; k++) {
        const i = k % t.N;
        if (filter && !filter(i)) { pen = false; continue; }
        const x = this.ox + t.X[i] * sc, y = this.oz + t.Z[i] * sc;
        if (pen) g.lineTo(x, y); else g.moveTo(x, y);
        pen = true;
      }
      g.stroke();
    };
    g.strokeStyle = 'rgba(8,10,16,0.9)';
    g.lineWidth = 5.5 * dpr;
    path();
    g.strokeStyle = '#e9ecf2';
    g.lineWidth = 2.6 * dpr;
    path();
    g.strokeStyle = '#e2b866';
    path((i) => t.S[i] === 2);
    // streep: dwars op de baan
    const p = t.sample(0, {});
    const sx = this.ox + p.x * sc, sy = this.oz + p.z * sc;
    g.strokeStyle = '#ffffff';
    g.lineWidth = 2.2 * dpr;
    g.beginPath();
    g.moveTo(sx - p.tz * 6 * dpr, sy + p.tx * 6 * dpr);
    g.lineTo(sx + p.tz * 6 * dpr, sy - p.tx * 6 * dpr);
    g.stroke();
  }

  // riders: [{s, color, me}] (s = afstand in de ronde); de speler als laatste
  // getekend, bovenop.
  update(dt, riders) {
    this.t -= dt;
    if (this.t > 0) return;
    this.t = INTERVAL;
    if (!this.base) {
      this.resize(); // het HUD was nog verborgen toen we begonnen
      if (!this.base) return;
    }
    const g = this.canvas.getContext('2d'), d = this.dpr, t = this.track;
    g.clearRect(0, 0, this.canvas.width, this.canvas.height);
    g.drawImage(this.base, 0, 0);
    const p = this._p ?? (this._p = {});
    for (const pass of [false, true]) {
      for (const r of riders) {
        if (!!r.me !== pass) continue;
        t.sample(r.s, p);
        const x = this.ox + p.x * this.sc, y = this.oz + p.z * this.sc;
        g.beginPath();
        g.arc(x, y, (r.me ? 5.5 : 3.6) * d, 0, Math.PI * 2);
        g.fillStyle = r.me ? '#ffffff' : 'rgba(8,10,16,0.9)';
        g.fill();
        g.beginPath();
        g.arc(x, y, (r.me ? 4 : 2.6) * d, 0, Math.PI * 2);
        g.fillStyle = r.me ? '#ff2a2a' : r.color;
        g.fill();
      }
    }
  }

  dispose() {
    this.box.classList.add('hidden');
  }
}
