import test from 'node:test';
import assert from 'node:assert/strict';
import { dayState, SKY } from '../src/dayCycle.js';

const AVOND = { id: 'avond', sun: 0xffb26b, sunI: 1.45, sunPos: [-44, 10, -12], hemiSky: 0xffd2a4, hemiGnd: 0x6a5a38, hemiI: 0.70, haze: 0.0011 };
const KEYS = ['sun', 'hemiSky', 'hemiGnd', 'cloudTint', 'sunPos', 'tint', 'sunI', 'hemiI', 'haze', 'turbidity', 'rayleigh', 'mie', 'mieG', 'gain', 'sat', 'contrast', 'cloudShade'];

test('start van de rit = de ambiance zelf', () => {
  const st = dayState(AVOND, 0);
  assert.deepEqual(st.sunPos, AVOND.sunPos);
  assert.equal(st.sunI, AVOND.sunI);
  assert.equal(st.turbidity, SKY.avond.turbidity);
  assert.deepEqual(st.sun, [1, 0xb2 / 255, 0x6b / 255]);
});

test('avond eindigt met een lage zon vóór de renner', () => {
  const st = dayState(AVOND, 1);
  assert.ok(st.sunPos[2] > 0, 'zon in de rijrichting (+z)');
  assert.ok(st.sunPos[1] > 0 && st.sunPos[1] < AVOND.sunPos[1], 'lager, maar boven de horizon');
});

test('halverwege ligt elke waarde tussen begin en eind, en p wordt begrensd', () => {
  const a = dayState(AVOND, 0), m = dayState(AVOND, 0.5), b = dayState(AVOND, 1);
  for (const k of KEYS) {
    for (const [i, v] of [m[k]].flat().entries()) {
      const lo = Math.min([a[k]].flat()[i], [b[k]].flat()[i]), hi = Math.max([a[k]].flat()[i], [b[k]].flat()[i]);
      assert.ok(Number.isFinite(v) && v >= lo - 1e-9 && v <= hi + 1e-9, k);
    }
  }
  assert.deepEqual(dayState(AVOND, 7), b);
  assert.deepEqual(dayState(AVOND, -1), a);
});

test('onbekende ambiance: licht staat stil', () => {
  const amb = { ...AVOND, id: 'vreemd' };
  assert.deepEqual(dayState(amb, 0), dayState(amb, 1));
});

test('regen: donker en heiig, de bui trekt weg (lichter, minder nevel)', () => {
  const REGEN = { id: 'regen', rain: 1, sun: 0xdfe5ec, sunI: 0.62, sunPos: [15, 52, -10], hemiSky: 0xc4ccd6, hemiGnd: 0x4c5f44, hemiI: 1.2, haze: 0.004 };
  const a = dayState(REGEN, 0), b = dayState(REGEN, 1);
  assert.equal(a.turbidity, SKY.regen.turbidity);
  assert.ok(b.sunI > a.sunI && b.haze < a.haze);
  assert.ok(a.cloudShade < 0.15, 'onder een dicht wolkendek nauwelijks wolkenschaduw');
});
