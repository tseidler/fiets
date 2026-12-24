// Vermogen ↔ snelheid en stamina van een renner. GEEN three-import: puur
// rekenwerk, in node testbaar; speler en computer-renners (peloton.js)
// gebruiken dezelfde regels.
//
// Snelheid: m·dv/dt = P/v − helling − rolweerstand − luchtweerstand.
// Arcade-afstelling: halve luchtweerstand en lichtere hellingen dan echt, zodat
// het basiswattage (~300 W) op het vlakke ~50 km/u rijdt en een col van 8%
// nog ~23 km/u. Zware renners lijden bergop (massa telt in de helling), lichte
// renners verliezen op het vlakke (minder basiswattage).
//
// Stamina is een energievoorraad (J) bovenop het basiswattage: wie meer trapt
// dan het basiswattage teert in (70% van verschil × tijd), wie minder trapt
// vult bij. Uit de wind ligt die drempel hoger (DRAFT_RELIEF).
// Leeg = uitgeput: het vermogen zakt naar 2/3 van het basiswattage (~200 W)
// tot de voorraad weer op 30% staat.

export const G = 9.81;
export const RHO = 1.225;
export const AERO_SCALE = 0.5;
export const GRADE_SCALE = 0.65;
export const V_MAX = 25; // m/s (90 km/u): afdalingen blijven speelbaar
const V_MIN = 2.5; // P/v blijft eindig bij wegrijden

export const TARGET_RATE = 160; // W/s bij W vasthouden
export const TARGET_RATE_DOWN = 320; // W/s bij S vasthouden: snel naar 0 W en remmen
export const TARGET_TAP = 20; // W per losse tik
const POWER_RAMP = 4; // 1/s: benen volgen het gekozen vermogen in ~¼ s
export const EXHAUST_FRAC = 2 / 3;
export const RECOVER_FRAC = 0.3;
const DRAIN_GAIN = 0.7; // leeglopen: 70% van het verschil boven het basiswattage
// Uit de wind ligt de staminadrempel hoger: in het wiel kost hetzelfde
// vermogen minder moeite. Drempel = basiswattage × (1 + DRAFT_RELIEF ×
// (1 − draft)); vol in het wiel (draft 0.65) ≈ +45%.
export const DRAFT_RELIEF = 1.3;
const RECOVER_GAIN = 2.5; // bijvullen gaat sneller dan leeglopen (arcade)

// Uit de wind rijden (draften). Achter elke renner ligt een beschutte
// driehoek (fuik) met de punt bij die renner: halve breedte WEDGE_W0 +
// WEDGE_SLOPE × afstand (op 2 m erachter ~1 m naar elke kant, op 6 m ~2 m).
// Midden in de fuik de meeste beschutting, naar de randen zacht minder; in
// de lengte vol tot DRAFT_FULL m (hart-op-hart, een fiets is ~1.7 m) en dan
// aflopend tot 0 op DRAFT_LEN m. Eén renner geeft tot DRAFT_MAX minder
// luchtweerstand; meerdere renners vóór je (in het peloton) tellen op tot
// DRAFT_PACK_MAX.
export const DRAFT_MAX = 0.35;
export const DRAFT_PACK_MAX = 0.45;
const DRAFT_FULL = 2.4;
const DRAFT_LEN = 8;
const WEDGE_W0 = 0.45;
const WEDGE_SLOPE = 0.28;
// Zijwind (waaier): de beschutting ligt niet recht achter een renner maar
// schuin, aan de kant waar de wind heen waait: CROSS_SHIFT m opzij per m
// erachter. cross = −1..1, + = de wind waait naar +x (links), dus zit je
// links-achter iemand uit de wind.
export const CROSS_SHIFT = 0.45;

// Kasseien: hogere rolweerstand, des te meer naarmate de fiets er slechter
// op rijdt (paveGrip): racefiets (0.45) ~×6, MTB (0.85) ~×2.4. Op 300 W zakt
// een racefiets op het vlakke van ~52 naar ~38 km/u.
const PAVE_ROLL = 9;

const clamp = (v, a, b) => Math.min(b, Math.max(a, v));

// Combineert renner (data.js CHARACTERS) en fiets (BIKES) tot één profiel.
export function riderSpec(char, bike) {
  return {
    mass: char.mass + bike.mass,
    ftp: char.ftp,
    maxPower: char.sprint,
    staminaJ: char.stamina * 1000,
    cda: char.cda * bike.aero,
    crr: bike.crr,
    paveRoll: 1 + (1 - bike.paveGrip) * PAVE_ROLL, // rolweerstandsfactor op kasseien
  };
}

// Netto versnelling (m/s²) bij vermogen P (W), snelheid v (m/s) en helling
// slope (dh/dz). dragMul schaalt rol- en luchtweerstand (sprintzone),
// aeroMul alleen de luchtweerstand (uit de wind, zie packDraft), rollMul
// alleen de rolweerstand (kasseien: spec.paveRoll).
export function accel(spec, P, v, slope = 0, dragMul = 1, aeroMul = 1, rollMul = 1) {
  const cos = 1 / Math.sqrt(1 + slope * slope);
  const grade = spec.mass * G * slope * cos * GRADE_SCALE;
  const roll = spec.mass * G * cos * spec.crr * rollMul;
  const aero = 0.5 * RHO * spec.cda * AERO_SCALE * v * Math.abs(v) * aeroMul;
  return (P / Math.max(v, V_MIN) - grade - (roll + aero) * dragMul) / spec.mass;
}

// Verticale startsnelheid van een sprong: harder rijden = iets hoger, bergop
// werkt als schans. jumpMod = sprongkracht van renner × fiets.
export function jumpVy(speed, slope, jumpMod) {
  return (6.6 + Math.min(speed, 16) * 0.07) * jumpMod + Math.max(0, slope) * speed;
}

// Een tijdstap voor de snelheid (nooit negatief, nooit boven V_MAX).
export function stepSpeed(spec, P, v, slope, dt, dragMul = 1, aeroMul = 1, rollMul = 1) {
  return clamp(v + accel(spec, P, v, slope, dragMul, aeroMul, rollMul) * dt, 0, V_MAX);
}

// Vermogen dat nodig is om snelheid v vast te houden (computer-renners).
export function powerFor(spec, v, slope = 0, aeroMul = 1, rollMul = 1) {
  const cos = 1 / Math.sqrt(1 + slope * slope);
  const F = spec.mass * G * (slope * cos * GRADE_SCALE + cos * spec.crr * rollMul) +
    0.5 * RHO * spec.cda * AERO_SCALE * v * v * aeroMul;
  return Math.max(0, F * v);
}

// Beschutting (0..1) voor een renner die dz meter achter en dx meter naast
// een ander rijdt: binnen de fuik, midden vol, randen en verte zacht minder.
// dx = x van de voorganger − eigen x; cross: zijwind (zie CROSS_SHIFT).
export function draftShelter(dz, dx, cross = 0) {
  if (dz <= 1 || dz >= DRAFT_LEN) return 0; // naast elkaar: geen beschutting
  const w = WEDGE_W0 + WEDGE_SLOPE * dz;
  const u = Math.abs(dx + cross * CROSS_SHIFT * dz) / w;
  if (u >= 1) return 0;
  const fz = dz <= DRAFT_FULL ? 1 : 1 - (dz - DRAFT_FULL) / (DRAFT_LEN - DRAFT_FULL);
  return fz * (1 - u * u);
}

// Luchtweerstandsfactor (1 = vol in de wind) achter één andere renner.
export function draftFactor(dz, dx) {
  return 1 - DRAFT_MAX * draftShelter(dz, dx);
}

// Luchtweerstandsfactor achter de anderen samen (others: [{z, x}]): elke
// renner vóór je neemt een deel van de wind weg, tot DRAFT_PACK_MAX.
export function packDraft(z, x, others, cross = 0) {
  let f = 1;
  for (const o of others) f *= 1 - DRAFT_MAX * draftShelter(o.z - z, o.x - x, cross);
  return Math.max(1 - DRAFT_PACK_MAX, f);
}

// Evenwichtssnelheid bij constant vermogen (bisectie) — voor tests en afstemming.
export function steadySpeed(spec, P, slope = 0, rollMul = 1) {
  let lo = 0, hi = V_MAX;
  for (let i = 0; i < 60; i++) {
    const mid = (lo + hi) / 2;
    if (accel(spec, P, Math.max(mid, V_MIN), slope, 1, 1, rollMul) > 0) lo = mid;
    else hi = mid;
  }
  return lo;
}

// Benen + longen van één renner: het gekozen vermogen (target, niet zichtbaar
// voor de speler), het werkelijk getrapte vermogen en de stamina.
export class RiderEngine {
  constructor(spec) {
    this.spec = spec;
    this.target = spec.ftp;
    this.power = 0;
    this.stamina = spec.staminaJ;
    this.exhausted = false;
    this.threshold = spec.ftp; // huidige staminadrempel (hoger uit de wind)
  }

  get cap() {
    return this.exhausted ? this.spec.ftp * EXHAUST_FRAC : this.spec.maxPower;
  }

  get staminaFrac() {
    return this.stamina / this.spec.staminaJ;
  }

  // dW > 0 harder, < 0 zachter. Uitgeput kun je niet boven het plafond kiezen.
  adjust(dW) {
    this.setTarget(this.target + dW);
  }

  setTarget(W) {
    this.target = clamp(W, 0, this.cap);
  }

  // pedaling=false: freewheelen (remmen, in de lucht, val) — 0 W.
  // draft: luchtweerstandsfactor (draftFactor); < 1 = uit de wind.
  step(dt, pedaling = true, draft = 1) {
    const want = pedaling ? Math.min(this.target, this.cap) : 0;
    this.power += (want - this.power) * Math.min(1, dt * POWER_RAMP);
    this.threshold = this.spec.ftp * (1 + DRAFT_RELIEF * (1 - draft));
    const diff = this.threshold - this.power; // > 0: bijvullen
    this.stamina = clamp(this.stamina + diff * (diff > 0 ? RECOVER_GAIN : DRAIN_GAIN) * dt, 0, this.spec.staminaJ);
    if (!this.exhausted && this.stamina <= 0) {
      this.exhausted = true;
      this.target = Math.min(this.target, this.cap);
    } else if (this.exhausted && this.staminaFrac >= RECOVER_FRAC) {
      this.exhausted = false;
    }
    return this.power;
  }
}

// Uit het zadel (staand trappen, de fiets wiegt mee) alleen in een echte
// sprint: vanaf STAND_ON van het maximale vermogen; wie al staat blijft
// staan tot STAND_OFF (geen geflikker rond de grens).
export const STAND_ON = 0.9, STAND_OFF = 0.82;
export function outOfSaddle(engine, spec, standing) {
  return engine.power >= spec.maxPower * (standing ? STAND_OFF : STAND_ON);
}
