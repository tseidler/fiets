// Vermogen ↔ snelheid en stamina van een renner. GEEN three-import: puur
// rekenwerk, in node testbaar, en later ook bruikbaar voor computer-renners
// in een peloton (draftMul < 1 = uit de wind).
//
// Snelheid: m·dv/dt = P/v − helling − rolweerstand − luchtweerstand.
// Arcade-afstelling: halve luchtweerstand en lichtere hellingen dan echt, zodat
// het basiswattage (~300 W) op het vlakke ~50 km/u rijdt en een col van 8%
// nog ~23 km/u. Zware renners lijden bergop (massa telt in de helling), lichte
// renners verliezen op het vlakke (minder basiswattage).
//
// Stamina is een energievoorraad (J) bovenop het basiswattage: wie meer trapt
// dan het basiswattage teert in (verschil × tijd), wie minder trapt vult bij.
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
const RECOVER_GAIN = 2.5; // bijvullen gaat sneller dan leeglopen (arcade)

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
  };
}

// Netto versnelling (m/s²) bij vermogen P (W), snelheid v (m/s) en helling
// slope (dh/dz). dragMul schaalt rol- en luchtweerstand (sprintzone, later
// uit de wind rijden).
export function accel(spec, P, v, slope = 0, dragMul = 1) {
  const cos = 1 / Math.sqrt(1 + slope * slope);
  const grade = spec.mass * G * slope * cos * GRADE_SCALE;
  const roll = spec.mass * G * cos * spec.crr;
  const aero = 0.5 * RHO * spec.cda * AERO_SCALE * v * Math.abs(v);
  return (P / Math.max(v, V_MIN) - grade - (roll + aero) * dragMul) / spec.mass;
}

// Een tijdstap voor de snelheid (nooit negatief, nooit boven V_MAX).
export function stepSpeed(spec, P, v, slope, dt, dragMul = 1) {
  return clamp(v + accel(spec, P, v, slope, dragMul) * dt, 0, V_MAX);
}

// Evenwichtssnelheid bij constant vermogen (bisectie) — voor tests en afstemming.
export function steadySpeed(spec, P, slope = 0) {
  let lo = 0, hi = V_MAX;
  for (let i = 0; i < 60; i++) {
    const mid = (lo + hi) / 2;
    if (accel(spec, P, Math.max(mid, V_MIN), slope) > 0) lo = mid;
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
  }

  get cap() {
    return this.exhausted ? this.spec.ftp * EXHAUST_FRAC : this.spec.maxPower;
  }

  get staminaFrac() {
    return this.stamina / this.spec.staminaJ;
  }

  // dW > 0 harder, < 0 zachter. Uitgeput kun je niet boven het plafond kiezen.
  adjust(dW) {
    this.target = clamp(this.target + dW, 0, this.cap);
  }

  // pedaling=false: freewheelen (remmen, in de lucht, val) — 0 W.
  step(dt, pedaling = true) {
    const want = pedaling ? Math.min(this.target, this.cap) : 0;
    this.power += (want - this.power) * Math.min(1, dt * POWER_RAMP);
    const diff = this.spec.ftp - this.power; // > 0: bijvullen
    this.stamina = clamp(this.stamina + (diff > 0 ? diff * RECOVER_GAIN : diff) * dt, 0, this.spec.staminaJ);
    if (!this.exhausted && this.stamina <= 0) {
      this.exhausted = true;
      this.target = Math.min(this.target, this.cap);
    } else if (this.exhausted && this.staminaFrac >= RECOVER_FRAC) {
      this.exhausted = false;
    }
    return this.power;
  }
}
