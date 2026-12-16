// Veldritparcours als gesloten kromme, uit tools/cx/zonhoven_lap.json (een
// gemiddelde ronde van een verkenningsrit, punten per 2 m). Herbemonsterd per
// ~1 m met Catmull-Rom; per monster: positie, koers, helling, kromming,
// breedte en ondergrond. GEEN three-import: puur rekenwerk, in node testbaar.
//
// Wereldassen zoals in de rest van het spel: y omhoog, een renner die naar +z
// kijkt heeft +x links. Kaart → wereld: X = oost, Z = −noord.
// s = afstand langs de ronde vanaf de start/finish (0..L).
//
// De brug: in de GPS-data ligt het bovenste deel maar ~2.4 m boven de
// onderdoorgang. Hier krijgt hij een vlak dek BRIDGE_CLEAR boven de onderste
// baan, met korte, steile opritten (zoals een echte veldritbrug).

export const SURF = {
  // roll: rolweerstand × bike.crr (bovenop de fietsfactor, zie rollMul);
  // grip: maximale zijwaartse versnelling in een bocht (m/s²).
  // Afgesteld op ~300 W: aarde ~30, gras ~24, diep zand ~11 km/u.
  dirt: { id: 'dirt', roll: 3.5, grip: 8.5, rough: true },
  grass: { id: 'grass', roll: 5.5, grip: 7, rough: true },
  sand: { id: 'sand', roll: 15, grip: 4.5, rough: true },
};
const SURF_LIST = [SURF.dirt, SURF.grass, SURF.sand];

export const BRIDGE_CLEAR = 3.3; // m dek boven de onderste baan
const BRIDGE_RAMP = 28; // m oprit aan elke kant (begint vóór de GPS-bult van de brug)
const BRIDGE_DECK = 5; // m half dek
const W_DEFAULT = 4.6; // baanbreedte (m)
const W_START = 7.5; // start/finishstrook
const W_BRIDGE = 3.2;
const W_MIN = 2.2; // smalste baan (naast een andere baan)
const LANE_GAP = 0.3; // m tussen twee naburige banen (het lint)
const LANE_SKIP = 25; // m langs de ronde: dichterbij is dezelfde baan
// Zandkuil (kaart-x/y in m): alles binnen PIT_R van het midden is zand.
const PIT_C = [-50, 135];
const PIT_R = 64;
// Dezelfde kuil in wereldcoördinaten (voor het zand in het terrein).
export const PIT = { x: PIT_C[0], z: -PIT_C[1], r: PIT_R };

// Oprit: lineair met korte, afgeronde overgangen (EASE van de lengte aan
// elke kant), zodat de steilste helling maar ~1.25× de gemiddelde is.
const EASE = 0.2;
function ramp(t) {
  const c = 1 / (1 - EASE); // helling in het middenstuk: ramp(1) = 1
  if (t <= 0) return 0;
  if (t >= 1) return 1;
  if (t < EASE) return c * t * t / (2 * EASE);
  if (t > 1 - EASE) return 1 - c * (1 - t) * (1 - t) / (2 * EASE);
  return c * (EASE / 2 + (t - EASE));
}

const smoothstep = (a, b, x) => {
  const t = Math.min(1, Math.max(0, (x - a) / (b - a)));
  return t * t * (3 - 2 * t);
};
const wrapAngle = (a) => Math.atan2(Math.sin(a), Math.cos(a));

function catmull(p0, p1, p2, p3, t) {
  const t2 = t * t, t3 = t2 * t;
  return 0.5 * (2 * p1 + (-p0 + p2) * t + (2 * p0 - 5 * p1 + 4 * p2 - p3) * t2 + (-p0 + 3 * p1 - 3 * p2 + p3) * t3);
}

export class CxTrack {
  constructor(data) {
    const P = data.points;
    const n = P.length;
    const L0 = data.lap_m;
    const N = Math.round(L0); // monsters, ~1 m uit elkaar
    this.N = N;
    this.step = L0 / N;
    this.L = L0;
    const seg = (i) => (i < n - 1 ? P[i + 1].s - P[i].s : L0 - P[n - 1].s);
    const X = new Float32Array(N), Z = new Float32Array(N), H = new Float32Array(N);
    let i = 0;
    for (let k = 0; k < N; k++) {
      const s = k * this.step;
      while (i < n - 1 && P[i + 1].s <= s) i++;
      const t = (s - P[i].s) / seg(i);
      const a = P[(i - 1 + n) % n], b = P[i], c = P[(i + 1) % n], d = P[(i + 2) % n];
      X[k] = catmull(a.x, b.x, c.x, d.x, t);
      Z[k] = -catmull(a.y, b.y, c.y, d.y, t);
      H[k] = b.h + (c.h - b.h) * t;
    }
    this.X = X;
    this.Z = Z;

    // Brug: dek op de hoogte van de onderste baan + BRIDGE_CLEAR.
    const br = data.features?.bridge;
    this.bridge = null;
    if (br) {
      // zelfde lineaire interpolatie als sample(), zodat het dek precies klopt
      const fu = this.wrap(br.under_s) / this.step, ku = Math.floor(fu) % N;
      const under = H[ku] + (H[(ku + 1) % N] - H[ku]) * (fu - Math.floor(fu));
      const deckH = under + BRIDGE_CLEAR;
      const c = br.over_s;
      const b = { center: c, under: br.under_s, deckH, underH: under,
        s0: c - BRIDGE_DECK - BRIDGE_RAMP, d0: c - BRIDGE_DECK, d1: c + BRIDGE_DECK, s1: c + BRIDGE_DECK + BRIDGE_RAMP };
      const h0 = H[this.idx(b.s0)], h1 = H[this.idx(b.s1)];
      b.h0 = h0;
      b.h1 = h1;
      for (let k = 0; k < N; k++) {
        const s = k * this.step;
        if (s < b.s0 || s > b.s1) continue;
        if (s < b.d0) H[k] = h0 + (deckH - h0) * ramp((s - b.s0) / (b.d0 - b.s0));
        else if (s <= b.d1) H[k] = deckH;
        else H[k] = deckH + (h1 - deckH) * ramp((s - b.d1) / (b.s1 - b.d1));
      }
      this.bridge = b;
    }
    this.H = H;

    // Koers (eenheidsraaklijn), helling, kromming (+ = bocht naar links).
    const TX = new Float32Array(N), TZ = new Float32Array(N), YAW = new Float32Array(N);
    const G = new Float32Array(N), K = new Float32Array(N), W = new Float32Array(N);
    const S = new Uint8Array(N);
    const at = (k) => ((k % N) + N) % N;
    for (let k = 0; k < N; k++) {
      const a = at(k - 2), b = at(k + 2);
      const dx = X[b] - X[a], dz = Z[b] - Z[a];
      const l = Math.hypot(dx, dz) || 1;
      TX[k] = dx / l;
      TZ[k] = dz / l;
      YAW[k] = Math.atan2(TX[k], TZ[k]);
      G[k] = (H[at(k + 3)] - H[at(k - 3)]) / (6 * this.step);
    }
    for (let k = 0; k < N; k++) {
      K[k] = wrapAngle(YAW[at(k + 3)] - YAW[at(k - 3)]) / (6 * this.step);
    }
    // Kromming wat uitmiddelen (GPS-ruis geeft anders schijnbochten).
    const K2 = new Float32Array(N);
    for (let k = 0; k < N; k++) {
      let sum = 0;
      for (let j = -4; j <= 4; j++) sum += K[at(k + j)];
      K2[k] = sum / 9;
    }
    // Naburige banen (zigzag, heen-en-terug): de breedte past zich aan de
    // afstand tot de dichtstbijzijnde andere baan aan, met het lint ertussen.
    // De kruising bij de brug telt niet (die banen liggen boven elkaar).
    const near = this.laneGap();
    for (let k = 0; k < N; k++) {
      const s = k * this.step;
      // Start/finish: brede strook rond s=0 (rechte stuk), vloeiend.
      const dStart = Math.min(s, L0 - s);
      let w = W_DEFAULT + (W_START - W_DEFAULT) * (1 - smoothstep(110, 150, dStart));
      const kx = X[k] - PIT_C[0], ky = -Z[k] - PIT_C[1];
      const inPit = Math.hypot(kx, ky) < PIT_R;
      if (inPit) w = Math.max(w, 5);
      if (this.onBridge(s)) w = W_BRIDGE;
      else w = Math.min(w, Math.max(W_MIN, near[k] - LANE_GAP));
      W[k] = w;
      S[k] = inPit ? 2 : dStart < 150 ? 0 : 1;
    }
    Object.assign(this, { TX, TZ, YAW, G, K: K2, W, S });
  }

  // Per monster: afstand (m) tot de dichtstbijzijnde andere baan (Infinity als
  // er geen binnen 12 m ligt). Ruimtelijk raster van 8 m.
  laneGap() {
    const { N, X, Z } = this;
    const C = 8;
    const grid = new Map();
    const key = (i, j) => i * 100003 + j;
    for (let k = 0; k < N; k++) {
      const kk = key(Math.floor(X[k] / C), Math.floor(Z[k] / C));
      if (!grid.has(kk)) grid.set(kk, []);
      grid.get(kk).push(k);
    }
    const skip = Math.round(LANE_SKIP / this.step);
    const out = new Float32Array(N).fill(Infinity);
    const b = this.bridge;
    const nearBridge = (s, c, r) => Math.abs(this.wrap(s - c + this.L / 2) - this.L / 2) < r;
    for (let k = 0; k < N; k++) {
      const ci = Math.floor(X[k] / C), cj = Math.floor(Z[k] / C);
      const sk = k * this.step;
      for (let di = -1; di <= 1; di++) {
        for (let dj = -1; dj <= 1; dj++) {
          for (const m of grid.get(key(ci + di, cj + dj)) ?? []) {
            const dk = Math.abs(m - k);
            if (Math.min(dk, N - dk) < skip) continue;
            const sm = m * this.step;
            // brugkruising: boven- en onderbaan zijn geen buren
            if (b && ((nearBridge(sk, b.center, 30) && nearBridge(sm, b.under, 30)) ||
              (nearBridge(sm, b.center, 30) && nearBridge(sk, b.under, 30)))) continue;
            const d = Math.hypot(X[m] - X[k], Z[m] - Z[k]);
            if (d < out[k]) out[k] = d;
          }
        }
      }
    }
    return out;
  }

  wrap(s) {
    return ((s % this.L) + this.L) % this.L;
  }

  idx(s) {
    return Math.round(this.wrap(s) / this.step) % this.N;
  }

  onBridge(s) {
    const b = this.bridge;
    if (!b) return false;
    const w = this.wrap(s);
    return w >= b.s0 && w <= b.s1;
  }

  // Alles op afstand s, lineair tussen twee monsters. out wordt hergebruikt.
  sample(s, out = {}) {
    const f = this.wrap(s) / this.step;
    const k0 = Math.floor(f) % this.N, k1 = (k0 + 1) % this.N, t = f - Math.floor(f);
    const l = (A) => A[k0] + (A[k1] - A[k0]) * t;
    out.x = l(this.X);
    out.z = l(this.Z);
    out.h = l(this.H);
    out.yaw = this.YAW[k0] + wrapAngle(this.YAW[k1] - this.YAW[k0]) * t;
    out.tx = Math.sin(out.yaw);
    out.tz = Math.cos(out.yaw);
    out.grade = l(this.G);
    out.kappa = l(this.K);
    out.width = l(this.W);
    out.surf = SURF_LIST[this.S[t < 0.5 ? k0 : k1]];
    return out;
  }

  // Wereldpunt op afstand s, lat meter naar links (+x-kant van de renner).
  // Links = up × voorwaarts = (tz, 0, −tx).
  toWorld(s, lat, out = {}) {
    const p = this.sample(s, this._tmp || (this._tmp = {}));
    out.x = p.x + p.tz * lat;
    out.z = p.z - p.tx * lat;
    out.y = p.h;
    return out;
  }

  // Bochtsnelheid: hoogste snelheid (m/s) waarmee je nu nog op tijd bent voor
  // de krapste bocht in de komende `ahead` meter, met remvertraging decel.
  cornerSpeed(s, ahead, decel, gripMul = 1) {
    let best = Infinity;
    for (let d = 0; d <= ahead; d += 2) {
      const k = this.idx(s + d);
      const kap = Math.abs(this.K[k]);
      if (kap < 1e-3) continue;
      const grip = SURF_LIST[this.S[k]].grip * gripMul;
      const v = Math.sqrt(grip / kap);
      best = Math.min(best, Math.sqrt(v * v + 2 * decel * d));
    }
    return best;
  }
}
