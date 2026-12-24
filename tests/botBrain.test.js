// node --test tests/ — koersgedrag van de computer-renners (src/botBrain.js).
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { newBrain, decide, gapTarget, keepClear } from '../src/botBrain.js';
import { riderSpec, RiderEngine, stepSpeed, packDraft } from '../src/physics.js';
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
    me.draft = packDraft(me.z, me.x, [lead]);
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

test('keepClear: stuurt niet tegen een renner aan die naast hem rijdt', () => {
  const me = { z: 0, x: 0 };
  const side = { z: 0.5, x: 1.2 };
  // wil naar x = 1.2 (het wiel van een ander), maar daar rijdt iemand naast hem
  const r = keepClear(me, 1.2, [me, side], 3);
  assert.ok(side.x - r.tx >= 0.8, `afstand ${(side.x - r.tx).toFixed(2)} m`);
  assert.equal(r.yield, false);
  // dezelfde renner ver vooruit hindert niet
  assert.equal(keepClear(me, 1.2, [me, { z: 6, x: 1.2 }], 3).tx, 1.2);
});

test('keepClear: ingesloten tussen twee renners = midden houden en inhouden', () => {
  const me = { z: 0, x: 0 };
  const r = keepClear(me, 0, [me, { z: 0.4, x: 0.7 }, { z: 0.2, x: -0.7 }], 3);
  assert.ok(Math.abs(r.tx) < 1e-9);
  assert.equal(r.yield, true);
});

test('na de start blijft een renner in zijn startbaan i.p.v. naar een wiel te duiken', () => {
  const me = bot('mo', 0, -1.5, 9);
  me.brain.attackCD = 1e9;
  me.brain.home = -1.5;
  me.brain.homeT = 9;
  const lead = { z: 2.4, x: 0, speed: 9, crashed: false };
  const act = decide(me, me.brain, { slope: 0, toFinish: Infinity, riders: [me, lead], obstacles: [] }, 0.05);
  assert.ok(Math.abs(act.tx - -1.5) < 0.2, `tx ${act.tx.toFixed(2)}`);
});

test('zijwind: rijdt schuin achter de voorganger, aan de beschutte kant', () => {
  const me = bot('mo', 0);
  me.brain.attackCD = 1e9;
  const lead = { z: 6, x: 0, speed: 13, crashed: false };
  const dt = 0.05;
  for (let t = 0; t < 30; t += dt) {
    me.draft = packDraft(me.z, me.x, [lead], 1);
    const act = decide(me, me.brain, { slope: 0, toFinish: Infinity, riders: [me, lead], obstacles: [], cross: 1 }, dt);
    me.x += Math.max(-0.2, Math.min(0.2, act.tx - me.x));
    me.speed = Math.max(0, stepSpeed(me.spec, me.engine.step(dt), me.speed, 0, dt, 1, me.draft) - act.brake * dt);
    me.z += me.speed * dt;
    lead.z += lead.speed * dt;
  }
  assert.ok(me.x > 0.7 && me.x < 1.2, `x ${me.x.toFixed(2)}: wind naar +x = beschutting op +x`);
  assert.ok(me.draft < 0.75, `uit de wind (${me.draft.toFixed(2)})`);
  // recht erachter zit je in zijwind (half) in de wind
  assert.ok(packDraft(0, 0, [{ z: 2, x: 0 }], 1) > packDraft(0, 0.9, [{ z: 2, x: 0 }], 1) + 0.15);
});

test('kopwerk: na een lange beurt gaat de kopman opzij en houdt in', () => {
  const me = bot('fleur', 10);
  me.brain.attackCD = 1e9;
  const wheel = { z: 7.8, x: 0, speed: 12, crashed: false };
  const dt = 0.05;
  let swung = 0;
  for (let t = 0; t < 40 && !swung; t += dt) {
    const act = decide(me, me.brain, { slope: 0, toFinish: Infinity, riders: [me, wheel], obstacles: [] }, dt);
    wheel.z = me.z - 2.2; // blijft in het wiel
    if (me.brain.mode === 'aflossen') {
      swung = t;
      assert.ok(Math.abs(act.tx - me.x) > 1.2, 'stuurt opzij');
      assert.ok(me.engine.target < me.spec.ftp * 0.8, 'houdt in');
    }
  }
  assert.ok(swung > 8 && swung < 20, `aflossen na ${swung.toFixed(1)} s`);
  // wie zich laat uitzakken is geen wiel om te volgen
  const other = bot('mo', me.z - 3, me.x);
  other.brain.attackCD = 1e9;
  other.brain.homeT = 0;
  decide(other, other.brain, { slope: 0, toFinish: Infinity, riders: [other, me], obstacles: [] }, dt);
  assert.equal(other.brain.mode, 'tempo');
});

test('sprinttrein: op kop in de laatste 1,5 km boven het basiswattage, sprinters niet', () => {
  const mo = bot('mo', 0);
  mo.brain.attackCD = 1e9;
  decide(mo, mo.brain, { slope: 0, toFinish: 1000, riders: [mo], obstacles: [] }, 0.05);
  assert.equal(mo.brain.mode, 'trein');
  assert.ok(mo.engine.target > mo.spec.ftp * 1.15);
  const sven = bot('sven', 0);
  sven.brain.attackCD = 1e9;
  decide(sven, sven.brain, { slope: 0, toFinish: 1000, riders: [sven], obstacles: [] }, 0.05);
  assert.equal(sven.brain.mode, 'tempo');
});

test('ploeg: knecht wacht op zijn achteropgeraakte kopman en valt niet aan', () => {
  const me = bot('mo', 100);
  const leader = { z: 40, x: 0, speed: 11, crashed: false };
  Object.assign(me.brain, { role: 'helper', leader, waiter: true, attackCD: -1, homeT: 0 });
  decide(me, me.brain, { slope: 0, toFinish: 3000, riders: [me, leader], obstacles: [] }, 0.05);
  assert.equal(me.brain.mode, 'wachten');
  assert.ok(me.engine.target < me.spec.ftp * 0.6, 'houdt in');
  // kopman is er weer: gewoon verder, en ook met een volle tank geen aanval
  leader.z = 98;
  for (let i = 0; i < 400; i++) decide(me, me.brain, { slope: 0.08, toFinish: 3000, riders: [me, leader], obstacles: [] }, 0.05);
  assert.notEqual(me.brain.mode, 'wachten');
  assert.equal(me.brain.attackT <= 0, true);
});

test('ploeg: knecht jaagt op kop als de vlucht terug moet, de vlucht zelf laat hij gaan', () => {
  const me = bot('tibo', 0);
  Object.assign(me.brain, { role: 'helper', attackCD: 1e9, homeT: 0 });
  const esc = bot('lotte', 4);
  esc.brain.escape = true;
  decide(me, me.brain, { slope: 0, toFinish: 3000, riders: [me, esc], obstacles: [] }, 0.05);
  assert.equal(me.brain.mode, 'tempo', 'volgt de vluchter niet');
  decide(me, me.brain, { slope: 0, toFinish: 3000, riders: [me, esc], obstacles: [], chase: true }, 0.05);
  assert.equal(me.brain.mode, 'jagen');
  assert.ok(me.engine.target > me.spec.ftp * 1.2);
  // de vluchter rijdt eerst ver boven zijn basiswattage
  decide(esc, esc.brain, { slope: 0, toFinish: 3000, riders: [me, esc], obstacles: [] }, 0.05);
  assert.equal(esc.brain.mode, 'ontsnapping');
  assert.ok(esc.engine.target > esc.spec.ftp * 1.4);
});
