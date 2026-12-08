// Analytisch hoogteveld voor het parcours: som van sinus-octaven waarbij per
// octaaf een hellingsbudget s_i wordt gebudgetteerd en de amplitude wordt
// afgeleid als a_i = s_i / k_i. Zo is de maximale helling by construction
// begrensd (~19%), onafhankelijk van de golflengte-jitter.
// Daarnaast een horizontaal bochtenveld x(z) met dezelfde budget-aanpak:
// curveAt geeft de laterale offset van de wegas, curveSlopeAt de koers dx/dz.
// Etappe-modus: een vast waypoint-profiel (stages.js) vervangt de octaven;
// er blijft een klein detail-octaaf overheen liggen zodat de weg niet
// spiegelglad tussen de waypoints hangt.
// Wegbreedte: standaard ROAD_W; World koppelt via widthFn het breedteplan van
// de zones (zie zoneWidth/rampWidth hieronder).
// GEEN three-import: deze module is puur wiskundig en in node testbaar.
import { RNG } from './rng.js';

export const ROAD_W = 7; // standaard wegbreedte (m)
export const WIDTH_RAMP = 40; // m overgang naar de breedte van een nieuwe zone

// Breedte van een nieuwe zone. Meestal de standaard; soms een smal weggetje
// of een brede weg. Kasseienstroken zijn vaak smal, sprintstroken vaak breed.
// Nooit breder dan 8 m: het decor langs de weg (publiek, paaltjes, bogen)
// staat vanaf ~4.1 m van de wegas. Publiekszones houden altijd ROAD_W
// (dranghekken op 3.85 m). De eerste WIDTH_FROM meter (start in het
// peloton) is de weg altijd standaard breed.
export const WIDTH_FROM = 1500;
export function zoneWidth(type, rng, start = Infinity) {
  const r = rng.next();
  const v = rng.next(); // altijd twee trekkingen: de reeks blijft gelijk
  const narrow = 5.2 + v * 0.6;
  const wide = 7.6 + v * 0.4;
  if (start < WIDTH_FROM) return ROAD_W;
  if (type === 'etappe') return r < 0.07 ? narrow : r < 0.12 ? wide : ROAD_W;
  if (type === 'kasseien') return r < 0.4 ? narrow : ROAD_W;
  if (type === 'sprint') return r < 0.4 ? wide : ROAD_W;
  return ROAD_W;
}

// Breedte op z in een zone die op `start` begint: vloeiend van de vorige
// breedte w0 naar w1 over WIDTH_RAMP meter.
export function rampWidth(w0, w1, start, z) {
  return w0 + (w1 - w0) * smoothstep(start, start + WIDTH_RAMP, z);
}
import { profileHeight, profileSlope } from './stages.js';

// Hellingsbudget per octaaf (zie ontwerp): Σs_i = 0.195.
// Amplitudes NOOIT hardcoden — altijd afleiden als a = s / k.
const OCTAVES = [
  { lambda: 2600, s: 0.062 }, // col-golf: klimmen van honderden meters (~26 m amplitude)
  { lambda: 900, s: 0.045 }, // hoofdgolf: grote heuvels (~6.5 m amplitude)
  { lambda: 340, s: 0.040 },
  { lambda: 190, s: 0.030 },
  { lambda: 95, s: 0.018 }, // korte octaaf, pas actief via ramp B
];

// Bochtenbudget: s_i = max |dx/dz| per octaaf. Σs = 0.58 → worst-case koers
// ~30°, krapste bochtstraal ~115 m (zeldzaam: octaven moeten uitlijnen).
const CURVE_OCTAVES = [
  { lambda: 830, s: 0.30 },
  { lambda: 410, s: 0.18 },
  { lambda: 175, s: 0.10 },
];

const RAMP_A = [100, 550]; // vlak tot 100 m, volle amplitude al rond 550 m
const RAMP_B = [1200, 2100]; // extra korte octaaf "meer heuvels" na 1.2 km
const RAMP_C = [150, 800]; // bochten faden in na de rechte start

function smoothstep(e0, e1, x) {
  const t = Math.min(1, Math.max(0, (x - e0) / (e1 - e0)));
  return t * t * (3 - 2 * t);
}

// d/dx smoothstep = 6t(1-t) / (e1-e0)
function smoothstepSlope(e0, e1, x) {
  const t = Math.min(1, Math.max(0, (x - e0) / (e1 - e0)));
  return (6 * t * (1 - t)) / (e1 - e0);
}

function makeOctaves(rng, defs) {
  return defs.map(({ lambda, s }) => {
    const l = lambda * (0.9 + rng.next() * 0.25);
    const k = (2 * Math.PI) / l;
    return { k, a: s / k, phi: rng.next() * Math.PI * 2 };
  });
}

// Detail bovenop een etappeprofiel: ~3% extra helling max, puur textuur.
const DETAIL_OCTAVES = [
  { lambda: 47, s: 0.030 },
  { lambda: 23, s: 0.012 },
];
const RAMP_D = [150, 300]; // detail fade-in na de vlakke start

// Heuvels naast de weg (zie groundHeight): hellingsbudget per octaaf.
const HILL_OCTAVES = [
  { lambda: 950, s: 0.12 },
  { lambda: 520, s: 0.1 },
  { lambda: 300, s: 0.08 },
  { lambda: 160, s: 0.06 },
  { lambda: 85, s: 0.035 },
];
const FLAT_IN = 32; // tot hier vlak met de weg (decorzone)
const FLAT_OUT = 140; // vanaf hier volle heuvels

export class Terrain {
  constructor(rng = new RNG((Math.random() * 2 ** 32) >>> 0), profile = null) {
    this.octaves = makeOctaves(rng, OCTAVES);
    this.curveOctaves = makeOctaves(rng, CURVE_OCTAVES);
    this.profile = profile;
    this.detail = profile ? makeOctaves(rng, DETAIL_OCTAVES) : null;
    this.widthFn = null; // (z) => breedte; gezet door World
    // Landschap naast de weg: 2D-golven in willekeurige richtingen. Pas na
    // alle bestaande trekkingen, zodat parcours en bochten per seed gelijk
    // blijven.
    this.hills = HILL_OCTAVES.map(({ lambda, s }) => {
      const l = lambda * (0.85 + rng.next() * 0.3);
      const k = (2 * Math.PI) / l;
      const th = rng.next() * Math.PI * 2;
      return { kx: k * Math.cos(th), kz: k * Math.sin(th), a: s / k, phi: rng.next() * Math.PI * 2 };
    });
  }

  // Maaiveld op wereldpositie (x, z). Tot FLAT_IN m van de wegas ligt het
  // gelijk met de weg (daar staat al het decor); daarbuiten loopt het
  // geleidelijk op in heuvels en dalen, verder weg steeds forser.
  groundHeight(x, z) {
    const base = this.heightAt(z);
    const d = Math.abs(x - this.curveAt(z));
    const w = smoothstep(FLAT_IN, FLAT_OUT, d);
    if (w <= 0) return base;
    let h = 0;
    for (const o of this.hills) h += o.a * Math.sin(o.kx * x + o.kz * z + o.phi);
    // verder weg forsere heuvels; altijd iets omhoog zodat de horizon geen
    // vlakke rand heeft en dalen niet onder de weg wegduiken
    const grow = 0.6 + 1.6 * smoothstep(150, 1400, d);
    return base + w * (h * grow + 8 * grow);
  }

  // Wegbreedte (m) op z.
  roadWidthAt(z) {
    return this.widthFn ? this.widthFn(z) : ROAD_W;
  }

  // Hoogte in meters; exact 0 voor z <= 100 (vlakke start) en alle z < 0.
  // De laatste (kortste) octaaf staat op ramp B: "meer heuvels" na 1.2 km.
  heightAt(z) {
    if (this.profile) {
      let h = profileHeight(this.profile, z);
      const D = smoothstep(RAMP_D[0], RAMP_D[1], z);
      if (D > 0) {
        for (const o of this.detail) h += D * o.a * Math.sin(o.k * z + o.phi);
      }
      return h;
    }
    if (z <= RAMP_A[0]) return 0;
    const A = smoothstep(RAMP_A[0], RAMP_A[1], z);
    const B = smoothstep(RAMP_B[0], RAMP_B[1], z);
    const os = this.octaves;
    const last = os.length - 1;
    let sum = 0;
    for (let i = 0; i <= last; i++) {
      sum += (i === last ? B : 1) * os[i].a * Math.sin(os[i].k * z + os[i].phi);
    }
    return A * sum;
  }

  // Analytische dh/dz (dimensieloos), incl. de ramp-afgeleiden:
  // h' = A'·[Σw·a·sin] + A·[Σw·a·k·cos + B'·a_n·sin_n]
  slopeAt(z) {
    if (this.profile) {
      let s = profileSlope(this.profile, z);
      const D = smoothstep(RAMP_D[0], RAMP_D[1], z);
      const dD = smoothstepSlope(RAMP_D[0], RAMP_D[1], z);
      if (D > 0 || dD > 0) {
        for (const o of this.detail) {
          const sn = Math.sin(o.k * z + o.phi);
          s += D * o.a * o.k * Math.cos(o.k * z + o.phi) + dD * o.a * sn;
        }
      }
      return s;
    }
    if (z <= RAMP_A[0]) return 0;
    const A = smoothstep(RAMP_A[0], RAMP_A[1], z);
    const dA = smoothstepSlope(RAMP_A[0], RAMP_A[1], z);
    const B = smoothstep(RAMP_B[0], RAMP_B[1], z);
    const dB = smoothstepSlope(RAMP_B[0], RAMP_B[1], z);
    const os = this.octaves;
    const last = os.length - 1;
    let sum = 0;
    let dsum = 0;
    for (let i = 0; i <= last; i++) {
      const o = os[i];
      const w = i === last ? B : 1;
      const sn = Math.sin(o.k * z + o.phi);
      sum += w * o.a * sn;
      dsum += w * o.a * o.k * Math.cos(o.k * z + o.phi);
      if (i === last) dsum += dB * o.a * sn;
    }
    return dA * sum + A * dsum;
  }

  // Laterale offset van de wegas in meters; exact 0 voor z <= 150.
  curveAt(z) {
    if (z <= RAMP_C[0]) return 0;
    const C = smoothstep(RAMP_C[0], RAMP_C[1], z);
    let sum = 0;
    for (const o of this.curveOctaves) sum += o.a * Math.sin(o.k * z + o.phi);
    return C * sum;
  }

  // Analytische dx/dz van de wegas (dimensieloos): x' = C'·Σ + C·Σ'.
  curveSlopeAt(z) {
    if (z <= RAMP_C[0]) return 0;
    const C = smoothstep(RAMP_C[0], RAMP_C[1], z);
    const dC = smoothstepSlope(RAMP_C[0], RAMP_C[1], z);
    let sum = 0;
    let dsum = 0;
    for (const o of this.curveOctaves) {
      sum += o.a * Math.sin(o.k * z + o.phi);
      dsum += o.a * o.k * Math.cos(o.k * z + o.phi);
    }
    return dC * sum + C * dsum;
  }
}
