import { test } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import { CxTrack, BRIDGE_CLEAR } from '../src/cx/track.js';

const data = JSON.parse(fs.readFileSync(new URL('../tools/cx/zonhoven_lap.json', import.meta.url), 'utf8'));
const t = new CxTrack(data);

test('ronde van ~2,97 km, gesloten (laatste monster sluit aan op het eerste)', () => {
  assert.ok(t.L > 2900 && t.L < 3050, `L=${t.L}`);
  const gap = Math.hypot(t.X[t.N - 1] - t.X[0], t.Z[t.N - 1] - t.Z[0]);
  assert.ok(gap < 1.6, `sluitstuk ${gap}`);
  for (let k = 1; k < t.N; k++) {
    const d = Math.hypot(t.X[k] - t.X[k - 1], t.Z[k] - t.Z[k - 1]);
    assert.ok(d < 1.6, `sprong ${d} bij ${k}`);
  }
});

test('brug: dek minstens BRIDGE_CLEAR boven de onderdoorgang, opritten fietsbaar', () => {
  const b = t.bridge;
  assert.ok(b);
  assert.ok(t.sample(b.center).h - t.sample(b.under).h >= BRIDGE_CLEAR - 0.01);
  for (let s = b.s0; s <= b.s1; s += 1) assert.ok(Math.abs(t.sample(s).grade) < 0.3, `oprit ${s}`);
  assert.ok(t.onBridge(b.center) && !t.onBridge(b.under));
});

test('hellingen fietsbaar begrensd en zand in de kuil', () => {
  for (let k = 0; k < t.N; k++) assert.ok(Math.abs(t.G[k]) <= 0.3, `helling ${t.G[k]} bij ${k}`);
  const sand = [...t.S].filter((v) => v === 2).length;
  assert.ok(sand > 200 && sand < 1000, `zand ${sand} m`);
});

test('toWorld: zijwaartse offset staat haaks op de koers, +lat = links', () => {
  for (const s of [0, 500, 1400, 2100]) {
    const c = t.toWorld(s, 0, {});
    const l = t.toWorld(s, 2, {});
    const p = t.sample(s, {});
    const dx = l.x - c.x, dz = l.z - c.z;
    assert.ok(Math.abs(Math.hypot(dx, dz) - 2) < 1e-6);
    assert.ok(Math.abs(dx * p.tx + dz * p.tz) < 1e-6, 'haaks');
    // links van een renner die naar (tx, tz) kijkt: kruisproduct omhoog
    assert.ok(p.tz * dx - p.tx * dz > 0);
  }
});

test('naburige banen overlappen niet (breedte past zich aan)', () => {
  const g = t.laneGap();
  for (let k = 0; k < t.N; k++) {
    if (!Number.isFinite(g[k]) || g[k] < 2.5) continue; // GPS-samenvallers: min. breedte
    assert.ok(t.W[k] <= g[k], `breedte ${t.W[k]} > gat ${g[k]} bij ${k}`);
  }
});

test('bochtsnelheid: haarspeld ~18 km/u, ervoor mag je nog remmen, rechtdoor vrij', () => {
  const inCorner = t.cornerSpeed(2073, 2, 6.5);
  const before = t.cornerSpeed(2060, 15, 6.5);
  const straight = t.cornerSpeed(60, 15, 6.5);
  assert.ok(inCorner > 3 && inCorner < 7, `in de haarspeld ${inCorner}`);
  assert.ok(before > inCorner && before < straight, `ervoor ${before}`);
  assert.ok(straight > 20, `rechtdoor ${straight}`);
});

test('breedte verandert geleidelijk (trechter naar de brug, kuil, start)', () => {
  let max = 0;
  for (let k = 0; k < t.N; k++) max = Math.max(max, Math.abs(t.W[(k + 1) % t.N] - t.W[k]));
  // vloeiende vernauwing mag (einde asfaltstrook + trechter vallen samen:
  // ~0,24 m/m); sprongen zoals de oude 2,6 m bij de brug niet
  assert.ok(max <= 0.3, `breedtesprong ${max} m per meter`);
  const b = t.bridge;
  assert.ok(t.sample(b.s0 - 2).width < 4, 'vlak voor de brug al smal');
  assert.ok(t.sample(b.s0 - 40).width > 5.5, 'verder weg weer breed');
});

test('sneeuw: gladder (minder bochtsnelheid) en zwaarder dan zonder sneeuw', () => {
  const snow = new CxTrack(data, { snow: true });
  for (const s of [60, 900, 1500]) {
    const a = t.sample(s, {}).surf, b = snow.sample(s, {}).surf;
    assert.equal(a.id, b.id);
    assert.ok(b.grip < a.grip && b.roll >= a.roll, `ondergrond ${a.id}`);
  }
  assert.ok(snow.cornerSpeed(2073, 2, 6.5) < t.cornerSpeed(2073, 2, 6.5));
});

test('balken: twee planken op recht, vlak gras, weg van brug, kuil en start', () => {
  assert.equal(t.planks.length, 2);
  assert.ok(t.planks[1] - t.planks[0] > 4 && t.planks[1] - t.planks[0] < 9);
  for (const s of t.planks) {
    const k = t.idx(s);
    assert.equal(t.S[k], 1, 'gras');
    assert.ok(!t.onBridge(s) && t.bridgeDist(s) >= 30, 'niet bij de brug');
    assert.ok(Math.abs(t.K[k]) < 0.02, `recht (κ=${t.K[k]})`);
    assert.ok(Math.abs(t.G[k]) < 0.05, `vlak (helling ${t.G[k]})`);
    assert.ok(t.sample(s).width >= 5, 'volle breedte');
  }
});
