// node --test tests/ — vermogen, snelheid en stamina (src/physics.js).
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { riderSpec, steadySpeed, RiderEngine, EXHAUST_FRAC, RECOVER_FRAC, V_MAX, draftFactor, powerFor } from '../src/physics.js';
import { CHARACTERS, bikeById } from '../src/data.js';

const char = (id) => CHARACTERS.find((c) => c.id === id);
const kmh = (v) => v * 3.6;
const race = bikeById('jaune');

test('basiswattage rijdt op het vlakke arcadetempo (~50 km/u)', () => {
  for (const c of CHARACTERS) {
    const v = kmh(steadySpeed(riderSpec(c, race), c.ftp, 0));
    assert.ok(v > 45 && v < 56, `${c.id}: ${v.toFixed(1)} km/u`);
  }
});

test('lichte klimmer is bergop sneller, zware renner op het vlakke', () => {
  const pien = riderSpec(char('pien'), race);
  const bram = riderSpec(char('bram'), race);
  assert.ok(steadySpeed(pien, char('pien').ftp, 0.08) > steadySpeed(bram, char('bram').ftp, 0.08) * 1.05);
  assert.ok(steadySpeed(bram, char('bram').ftp, 0) > steadySpeed(pien, char('pien').ftp, 0));
});

test('lichtere renner+fiets heeft bergop minder watt nodig voor dezelfde snelheid', () => {
  const light = riderSpec(char('pien'), bikeById('blanc'));
  const heavy = riderSpec(char('bram'), bikeById('peak'));
  assert.ok(steadySpeed(light, 300, 0.08) > steadySpeed(heavy, 300, 0.08));
});

test('afdalen blijft onder V_MAX', () => {
  const s = riderSpec(char('bram'), race);
  assert.ok(steadySpeed(s, 1000, -0.19) <= V_MAX);
});

test('stamina: gelijk bij basiswattage, leeg erboven, vol eronder', () => {
  const c = char('jef');
  const e = new RiderEngine(riderSpec(c, race));
  e.power = c.ftp;
  e.target = c.ftp;
  for (let i = 0; i < 100; i++) e.step(0.1);
  assert.equal(e.staminaFrac, 1);

  e.target = c.ftp + 200;
  for (let i = 0; i < 100; i++) e.step(0.1);
  assert.ok(e.staminaFrac < 1 && e.staminaFrac > 0);

  const before = e.stamina;
  e.target = 200;
  for (let i = 0; i < 20; i++) e.step(0.1);
  assert.ok(e.stamina > before);
});

test('uitgeput: vermogen zakt naar 2/3 basiswattage tot er weer 30% stamina is', () => {
  const c = char('jef');
  const e = new RiderEngine(riderSpec(c, race));
  e.target = c.sprint;
  let t = 0;
  while (!e.exhausted && t < 300) { e.step(0.05); t += 0.05; }
  assert.ok(e.exhausted, 'moet uitgeput raken bij sprintvermogen');

  e.adjust(1000); // harder willen helpt niet
  for (let i = 0; i < 40; i++) e.step(0.05);
  assert.ok(e.power <= c.ftp * EXHAUST_FRAC + 1);

  let rec = 0;
  while (e.exhausted && rec < 120) { e.step(0.05); rec += 0.05; }
  assert.ok(!e.exhausted && e.staminaFrac >= RECOVER_FRAC);
  assert.ok(rec > 5 && rec < 40, `herstel duurt ${rec.toFixed(1)} s`);
});

test('uit de wind: vlak achter een ander minder luchtweerstand, ernaast niet', () => {
  assert.ok(draftFactor(2, 0) < 0.7);
  assert.ok(draftFactor(5, 0) > draftFactor(2, 0));
  assert.equal(draftFactor(8, 0), 1);
  assert.equal(draftFactor(2, 1.2), 1);
  assert.equal(draftFactor(0.5, 0), 1); // naast elkaar
  const s = riderSpec(char('jef'), race);
  assert.ok(powerFor(s, 14, 0, draftFactor(2, 0)) < powerFor(s, 14, 0, 1) * 0.8);
});
