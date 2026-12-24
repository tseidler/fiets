// node --test tests/ — vermogen, snelheid en stamina (src/physics.js).
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { riderSpec, steadySpeed, RiderEngine, EXHAUST_FRAC, RECOVER_FRAC, V_MAX, draftFactor, powerFor, packDraft, outOfSaddle } from '../src/physics.js';
import { zoneWidth, rampWidth, ROAD_W } from '../src/terrain.js';
import { RNG } from '../src/rng.js';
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

test('uit de wind ligt de staminadrempel hoger: 300 W in het wiel vult bij', () => {
  const c = char('jef');
  const e = new RiderEngine(riderSpec(c, race));
  e.stamina = e.spec.staminaJ / 2;
  e.power = e.target = c.ftp;
  const before = e.stamina;
  for (let i = 0; i < 20; i++) e.step(0.05, true, draftFactor(2, 0));
  assert.ok(e.threshold > c.ftp * 1.35, `drempel ${e.threshold.toFixed(0)} W`);
  assert.ok(e.stamina > before);
});

test('wegbreedte: meestal standaard, soms smal of breed, nooit breder dan 8 m', () => {
  const rng = new RNG(3);
  const ws = Array.from({ length: 2000 }, () => zoneWidth('etappe', rng));
  const std = ws.filter((w) => w === ROAD_W).length / ws.length;
  assert.ok(std > 0.82 && std < 0.94, `standaard ${std}`);
  assert.equal(zoneWidth('kasseien', rng, 600), ROAD_W); // start: altijd standaard
  assert.ok(Math.min(...ws) >= 5.2 && Math.max(...ws) <= 8);
  assert.equal(zoneWidth('publiek', rng), ROAD_W);
  assert.equal(rampWidth(7, 5.5, 100, 90), 7);
  assert.equal(rampWidth(7, 5.5, 100, 140), 5.5);
  const mid = rampWidth(7, 5.5, 100, 120);
  assert.ok(mid < 7 && mid > 5.5);
});

test('uit de wind is een fuik: verder achter de voorste renner ook schuin erachter beschut', () => {
  assert.equal(draftFactor(2, 1.2), 1); // vlak erachter: smal
  assert.ok(draftFactor(5, 1.2) < 0.95); // verder erachter: breder
  assert.ok(draftFactor(2, 0.5) < 0.8); // halve meter naast de as nog flink beschut
  assert.ok(draftFactor(2, 0) < draftFactor(2, 0.5)); // midden het meest
});

test('midden in het peloton meer beschutting dan achter één renner, begrensd', () => {
  const one = packDraft(0, 0, [{ z: 2, x: 0 }]);
  const bunch = packDraft(0, 0, [{ z: 2, x: 0 }, { z: 2.5, x: -0.8 }, { z: 4.5, x: 0.6 }, { z: 4.8, x: -0.4 }]);
  assert.ok(bunch < one);
  assert.ok(bunch >= 0.55 - 1e-9);
});

test('kasseien remmen af maar niemand staat stil', () => {
  for (const id of ['jaune', 'peak']) {
    const s = riderSpec(char('jef'), bikeById(id));
    const flat = kmh(steadySpeed(s, 300, 0));
    const pave = kmh(steadySpeed(s, 300, 0, s.paveRoll));
    assert.ok(pave < flat && pave > 30, `${id}: ${flat.toFixed(0)} → ${pave.toFixed(0)} km/u`);
  }
  const race = riderSpec(char('jef'), bikeById('jaune'));
  const mtb = riderSpec(char('jef'), bikeById('peak'));
  // De MTB verliest relatief minder op de kasseien.
  assert.ok(steadySpeed(mtb, 300, 0, mtb.paveRoll) / steadySpeed(mtb, 300, 0) > steadySpeed(race, 300, 0, race.paveRoll) / steadySpeed(race, 300, 0));
});

test('uit het zadel alleen in de sprint: vanaf 90% van het maximale vermogen', () => {
  const s = riderSpec(CHARACTERS[0], bikeById('jaune'));
  const e = new RiderEngine(s);
  e.power = s.maxPower * 0.5;
  assert.equal(outOfSaddle(e, s, false), false);
  e.power = s.maxPower * 0.92;
  assert.equal(outOfSaddle(e, s, false), true);
  e.power = s.maxPower * 0.85; // wie al staat blijft even staan
  assert.equal(outOfSaddle(e, s, true), true);
  assert.equal(outOfSaddle(e, s, false), false);
});
