// Tijdsverloop tijdens een rit: elke ambiance heeft een begin- en een
// eindstand (zon, hemel, nevel, kleurcorrectie, wolken) en dayState() mengt
// die op de voortgang p (0 = start, 1 = finish). De ochtend begint met een
// lage zon recht vooruit en wordt middag; de middag loopt naar de late
// namiddag; de avond eindigt met de zonsondergang vóór je. Een lage zon
// geeft weinig licht: die standen krijgen een helderder hemel (gain) en meer
// bijvulling (hemiI), zodat het parcours leesbaar blijft.
// GEEN three-import: puur data + wiskunde, node-testbaar.

// Lucht per ambiance: troebelheid (heiig ↔ helder), Rayleigh (blauw), Mie
// (zon-halo), plus kleurcorrectie na tone mapping.
export const SKY = {
  middag: { turbidity: 3.2, rayleigh: 1.2, mie: 0.004, mieG: 0.82, gain: 1.0, sat: 1.06, contrast: 1.06, tint: [1.0, 1.0, 1.0] },
  ochtend: { turbidity: 6.5, rayleigh: 1.6, mie: 0.006, mieG: 0.86, gain: 1.0, sat: 1.0, contrast: 1.04, tint: [1.03, 1.0, 0.95] },
  avond: { turbidity: 7.5, rayleigh: 2.4, mie: 0.008, mieG: 0.9, gain: 1.0, sat: 1.08, contrast: 1.06, tint: [1.06, 0.99, 0.9] },
  grijs: { turbidity: 18, rayleigh: 0.6, mie: 0.02, mieG: 0.7, gain: 0.9, sat: 0.85, contrast: 1.0, tint: [0.98, 1.0, 1.02] },
  regen: { turbidity: 20, rayleigh: 0.45, mie: 0.03, mieG: 0.7, gain: 0.82, sat: 0.8, contrast: 1.02, tint: [0.96, 1.0, 1.04] },
  // Veldrit in de sneeuw (cx/): lage winterzon door een dunne nevel, koel.
  winter: { turbidity: 9, rayleigh: 1.1, mie: 0.011, mieG: 0.84, gain: 0.95, sat: 0.92, contrast: 1.04, tint: [0.97, 1.0, 1.05] },
};

// Wolkentint (sprites) en sterkte van de wolkenschaduw per ambiance.
const CLOUDS = {
  middag: { cloudTint: 0xffffff, cloudShade: 0.55 },
  ochtend: { cloudTint: 0xfff1df, cloudShade: 0.45 },
  avond: { cloudTint: 0xffd2b0, cloudShade: 0.4 },
  grijs: { cloudTint: 0xd5dbe2, cloudShade: 0.12 },
  winter: { cloudTint: 0xf2f4f8, cloudShade: 0.3 },
  regen: { cloudTint: 0xaab2bc, cloudShade: 0.08 },
};

// Afwijkingen van de ambiance aan het begin (start) en aan het eind (end)
// van de rit. Wat hier niet staat blijft de hele rit gelijk. De rijrichting
// is +z: een zon met positieve z staat vóór de renner.
const DRIFT = {
  ochtend: {
    start: { sunPos: [34, 9, 36], sun: 0xffd08c, sunI: 1.5, hemiI: 0.95, gain: 1.3, haze: 0.0017, turbidity: 8, rayleigh: 2.2, tint: [1.05, 1.0, 0.92] },
    end: {
      sunPos: [38, 40, -12], sun: 0xfff3d6, sunI: 1.7, hemiSky: 0xcfe4ff, hemiGnd: 0x4f7a3f, hemiI: 0.85, haze: 0.0009,
      ...SKY.middag, ...CLOUDS.middag,
    },
  },
  middag: {
    end: {
      sunPos: [-34, 24, 8], sun: 0xffe2b0, sunI: 1.6, hemiSky: 0xe6dcc8, hemiI: 0.8, haze: 0.001,
      turbidity: 5, rayleigh: 1.8, mie: 0.006, mieG: 0.86, tint: [1.03, 1.0, 0.95], cloudTint: 0xffeeda, cloudShade: 0.48,
    },
  },
  avond: {
    end: {
      sunPos: [-30, 6.5, 40], sun: 0xff9a55, sunI: 1.3, hemiSky: 0xffc08a, hemiI: 0.8, gain: 1.25, haze: 0.0013,
      turbidity: 9, rayleigh: 3.2, mie: 0.01, tint: [1.08, 0.98, 0.87], cloudTint: 0xffb488, cloudShade: 0.3,
    },
  },
  // Bewolkt: het klaart een beetje op.
  grijs: {
    end: { sunPos: [8, 44, 6], sunI: 1.25, turbidity: 11, rayleigh: 0.9, gain: 0.95, sat: 0.95, cloudTint: 0xe4e8ee, cloudShade: 0.3 },
  },
  // Regen: de bui trekt langzaam weg, het wordt iets lichter.
  regen: {
    end: { sunI: 0.9, haze: 0.003, gain: 0.9, sat: 0.88, cloudTint: 0xc2c9d2, cloudShade: 0.15 },
  },
  // Winterse veldrit: de zon zakt en kleurt warmer.
  winter: {
    end: { sunPos: [-38, 8, -10], sun: 0xffd2a4, sunI: 1.05, gain: 1.08, turbidity: 10, rayleigh: 1.6, tint: [1.02, 1.0, 1.0], cloudTint: 0xffe6d2 },
  },
};

const COLORS = ['sun', 'hemiSky', 'hemiGnd', 'cloudTint'];
const NUMBERS = ['sunI', 'hemiI', 'haze', 'turbidity', 'rayleigh', 'mie', 'mieG', 'gain', 'sat', 'contrast', 'cloudShade'];
const VECTORS = ['sunPos', 'tint'];

const rgb = (hex) => [((hex >> 16) & 255) / 255, ((hex >> 8) & 255) / 255, (hex & 255) / 255];
const mix = (a, b, t) => a + (b - a) * t;

// Volledige stand (kleuren als [r, g, b] in sRGB 0-1) uit ambiance + afwijking.
function keyframe(amb, over) {
  const src = { ...(SKY[amb.id] || SKY.middag), ...(CLOUDS[amb.id] || CLOUDS.middag), ...amb, ...over };
  const out = {};
  for (const k of COLORS) out[k] = rgb(src[k]);
  for (const k of NUMBERS) out[k] = src[k];
  for (const k of VECTORS) out[k] = [...src[k]];
  return out;
}

// De stand van licht en lucht op voortgang p (0..1) voor deze ambiance.
export function dayState(amb, p) {
  const d = DRIFT[amb.id] || {};
  const a = keyframe(amb, d.start), b = keyframe(amb, d.end);
  const t = Math.min(1, Math.max(0, p));
  const out = {};
  for (const k of NUMBERS) out[k] = mix(a[k], b[k], t);
  for (const k of [...COLORS, ...VECTORS]) out[k] = a[k].map((v, i) => mix(v, b[k][i], t));
  return out;
}
