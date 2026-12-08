// node --test tests/ — koersgedrag van de computer-renners (src/botBrain.js).
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { newBrain, decide, gapTarget } from '../src/botBrain.js';
import { riderSpec, RiderEngine, stepSpeed, bestDraft } from '../src/physics.js';
import { BOTS, bikeById } from '../src/data.js';
import { RNG } from '../src/rng.js';

function bot(id, z, x = 0, speed = 12) {
  const c = BOTS.find((b) => b.id === id);
  const spec = riderSpec(c, bikeById('jaune'));
  const engine = new RiderEngine(spec);
  engine.power = spec.ftp;
  return { z, x, speed, draft: 1, spec, engine, crashed: false, brain: newBrain(c.style, new RNG(7)) };
}

// Simuleer n seconden vlak; leader rijdt constant op vLead.
function ride(me, lead, secs, ctx = {}) {
  const dt = 0.05;
  for (let t = 0; t < secs; t += dt) {
    me.draft = bestDraft(me.z, me.x, [lead]);
    const act = decide(me, me.brain, { slope: 0, toFinish: Infinity, riders: [me, lead], obstacles: [], ...ctx }, dt);
    me.x = act.tx;
    me.speed = stepSpeed(me.spec, me.engine.step(dt), me.speed, 0, dt, 1, me.draft);
    me.speed = Math.max(0, me.speed - act.brake * dt);
    me.z += me.speed * dt;
    lead.z += lead.speed * dt;
  }
}

test('volgt een voorganger in het wiel en spaart zo stamina', () => {
  const me = bot('mo', 0);
  me.brain.attackCD = 1e9; // geen aanvallen in deze test
  const lead = { z: 8, x: 1, speed: 13, crashed: false };
  ride(me, lead, 40);
  const gap = lead.z - me.z;
  assert.ok(gap > 1.5 && gap < 3.5, `gat ${gap.toFixed(2)} m`);
  assert.ok(Math.abs(me.x - lead.x) < 0.1);
  assert.ok(me.draft < 0.75);
  assert.ok(me.engine.staminaFrac > 0.95, `stamina ${me.engine.staminaFrac.toFixed(2)}`);
});

test('gaat een te trage voorganger voorbij', () => {
  const me = bot('kees', 0);
  me.brain.attackCD = 1e9;
  const lead = { z: 4, x: 0, speed: 5, crashed: false };
  ride(me, lead, 10);
  assert.ok(me.z > lead.z + 5, 'moet erlangs');
});

test('sprint in de finale met maximaal vermogen', () => {
  const me = bot('sven', 0);
  decide(me, me.brain, { slope: 0, toFinish: 100, riders: [me], obstacles: [] }, 0.05);
  assert.equal(me.brain.mode, 'sprint');
  assert.equal(me.engine.target, me.spec.maxPower);
});

test('stuurt naar het gat naast een obstakel, springt over een volle afzetting', () => {
  assert.equal(gapTarget({ xa: -1, xb: 4.5 }, 0, 3.3), -1.7);
  assert.equal(gapTarget({ xa: -1, xb: 4.5 }, 0, 1.5), null); // smalle weg: geen gat
  const me = bot('lotte', 0, 0, 12);
  me.brain.miss = { has: () => true, get: () => false, set() {} }; // ziet alles
  const hay = { z: 20, xa: -1, xb: 4.5, d: 1, lat: 'gap' };
  const a = decide(me, me.brain, { slope: 0, toFinish: Infinity, riders: [me], obstacles: [hay] }, 0.05);
  assert.ok(a.tx <= -1.7 && !a.jump);
  const log = { z: 4, xa: -Infinity, xb: Infinity, d: 0.7, lat: 'full' };
  const b = decide(me, me.brain, { slope: 0, toFinish: Infinity, riders: [me], obstacles: [log] }, 0.05);
  assert.ok(b.jump);
});
