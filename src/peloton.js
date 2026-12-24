// Het peloton: computer-renners die met de speler van start gaan. Elke renner
// rijdt met dezelfde natuurkunde (physics.js) en stamina als de speler; het
// koersgedrag zit in botBrain.js. Hier: opstelling, beweging, sprongen,
// valpartijen, uit-de-wind-rijden, duwen bij contact en het klassement.
import { CHARACTERS, BOTS, BIKES } from './data.js';
import { IS_MOBILE } from './touch.js';
import { buildRig, setDetail } from './models.js';
import { riderSpec, RiderEngine, stepSpeed, jumpVy, packDraft, powerFor } from './physics.js';
import { newBrain, decide, BOT_STEER, HOME_T } from './botBrain.js';

const GRAVITY = 22; // zelfde als game.js
const CRASH_T = 1.6;
const PEDAL_STROKE = 0.28;
const REF_SPEED = 14;
const CONTACT_DZ = 1.8; // m hart-op-hart: fietsen overlappen
const CONTACT_DX = 0.55; // m zijwaarts: sturen (≈ 0.45 m breed) en ellebogen raken elkaar
const CONTACT_SIDE_DZ = 1.2; // m: alleen zo ver naast elkaar duwen ze elkaar opzij
const RIDER_HW = 0.3;
// Rollende start: tijdens het aftellen rijdt het hele peloton al in
// formatie met deze snelheid (m/s, ~32 km/u); bij ALLEZ gaat de koers los.
export const ROLL_SPEED = 9;

// Rijhouding van een rig: yaw door de bocht + stuurrichting, pitch met de
// helling (in de lucht met de verticale snelheid) en leunen in de bocht.
// r: {z, vx, speed, grounded, vy}. Gedeeld met de speler (game.js).
// Zet ook r.steerA: de stuurhoek voor animate() (+ = links). Uit het sturen
// (vx/v) en een beetje uit de bocht van de weg; zichtbaar aangezet, want de
// echte hoek op snelheid is maar een paar graden.
export function poseRider(rig, terrain, r, dt) {
  rig.rotation.y = Math.atan(terrain.curveSlopeAt(r.z) + r.vx / Math.max(r.speed, 3));
  const pitch = r.grounded ? -Math.atan(terrain.slopeAt(r.z)) : -r.vy * 0.035;
  rig.rotation.x += (pitch - rig.rotation.x) * Math.min(1, dt * 10);
  // Rolhoek uit centripetale versnelling v²·κ (κ als eindige differentie van
  // de koers) plus wat leunen naar de stuurkant. Negatief = naar +x (links).
  const kappa = (terrain.curveSlopeAt(r.z + 3) - terrain.curveSlopeAt(r.z - 3)) / 6;
  const lean = Math.max(-0.32, Math.min(0.32, -Math.atan((r.speed * r.speed * kappa) / 9.8) - r.vx * 0.05));
  rig.rotation.z += (lean - rig.rotation.z) * Math.min(1, dt * 6);
  const steer = Math.max(-0.3, Math.min(0.3, 0.6 * r.vx / Math.max(r.speed, 3) + 3 * kappa));
  r.steerA = (r.steerA ?? 0) + (steer - (r.steerA ?? 0)) * Math.min(1, dt * 12);
}

// Contactschaduw van een rig op het wegdek bij z (zie models.js).
export function groundRider(rig, terrain, z) {
  rig.userData.ground(terrain.heightAt(z), Math.atan(terrain.curveSlopeAt(z)), -Math.atan(terrain.slopeAt(z)));
}

class Bot {
  constructor(char, bike, rng, z, x) {
    this.char = char;
    this.name = char.name;
    this.spec = riderSpec(char, bike);
    this.engine = new RiderEngine(this.spec);
    this.brain = newBrain(char.style, rng);
    // Na de start eerst in de eigen startbaan blijven (botBrain.js).
    this.brain.home = x;
    this.brain.homeT = HOME_T;
    this.jumpMod = Math.min(1.45, bike.jump * char.jump);
    this.z = z;
    this.x = x;
    this.vx = 0;
    this.y = 0;
    this.vy = 0;
    this.grounded = true;
    this.speed = ROLL_SPEED;
    this.engine.power = powerFor(this.spec, ROLL_SPEED);
    this.draft = 1;
    this.crashed = false;
    this.crashT = 0;
    this.invuln = 0;
    this.finished = false;
    this.pedalPhase = 0;
    this.pedalTarget = rng.next() * Math.PI * 2;
    this.rig = buildRig(char, bike);
    this.rig.rotation.order = 'YXZ';
  }
}

export class Peloton {
  // playerChar: de gekozen renner (doet niet mee als bot); startZ: z van de
  // speler op de startlijn.
  constructor(scene, terrain, world, rng, stage, playerChar, startZ) {
    this.scene = scene;
    this.terrain = terrain;
    this.world = world;
    this.stage = stage;
    this.finishOrder = []; // namen in volgorde van binnenkomst
    this.crashLog = []; // valpartijen van bots (debug, ?debug)
    // De twee renners die de speler niet koos + de vaste computer-renners:
    // elf tegenstanders, met de speler een peloton van twaalf.
    const chars = [...CHARACTERS.filter((c) => c.id !== playerChar.id), ...BOTS];
    const raceBikes = BIKES.filter((b) => b.type === 'race');
    // Opstelling [m vóór de speler, x]: vier rijen van drie, de speler
    // middenin de derde rij (twee rijen vóór hem, één erachter).
    const grid = [
      [4.8, -1.5], [4.8, 0], [4.8, 1.5], [2.4, -1.5], [2.4, 0], [2.4, 1.5],
      [0, -1.5], [0, 1.5], [-2.4, -1.5], [-2.4, 0], [-2.4, 1.5],
    ];
    this.bots = chars.slice(0, grid.length).map((c, i) => {
      const bike = c.previewBike ? BIKES.find((b) => b.id === c.previewBike) : rng.pick(raceBikes);
      const bot = new Bot(c, bike, rng.fork(10 + i), startZ + grid[i][0], grid[i][1]);
      bot.y = terrain.heightAt(bot.z);
      if (IS_MOBILE) bot.rig.traverse((o) => { o.castShadow = false; }); // telefoon: zie cxField.js
      scene.add(bot.rig);
      this.place(bot, 0);
      return bot;
    });
    this.riders = [...this.bots]; // + speler, zie update()
  }

  // Luchtweerstandsfactor voor een renner (speler of bot) achter de anderen.
  // cross: zijwind op die plek (zone.cross), zie physics.js.
  draftFor(r, player, cross = 0) {
    const others = this._others ?? (this._others = []);
    others.length = 0;
    for (const b of this.bots) if (b !== r && !b.crashed) others.push(b);
    if (player && player !== r && !player.crashed) others.push(player);
    return packDraft(r.z, r.x, others, cross);
  }

  update(dt, player, riding) {
    const all = this.riders;
    all.length = 0;
    for (const b of this.bots) all.push(b);
    all.push(player);
    if (riding) {
      for (const b of this.bots) this.step(b, dt, player);
      this.contacts(player, dt);
    } else {
      // Aftellen = rollende start: in formatie mee, nog niet koersen.
      for (const b of this.bots) {
        b.z += ROLL_SPEED * dt;
        b.y = this.terrain.heightAt(b.z);
        b.pedalTarget += (Math.PI / PEDAL_STROKE) * (0.55 + 0.65 * ROLL_SPEED / REF_SPEED) * dt;
      }
    }
    for (const b of this.bots) this.place(b, dt);
  }

  step(b, dt, player) {
    if (b.crashed) {
      b.crashT += dt;
      b.speed = Math.max(0, b.speed - 6 * dt);
      b.z += b.speed * dt;
      if (b.crashT >= CRASH_T) {
        b.crashed = false;
        b.invuln = 2; // net als de speler: even onkwetsbaar, anders valt hij
        b.rig.rotation.set(0, 0, 0); // meteen weer over hetzelfde obstakel
      }
      return;
    }
    const t = this.terrain;
    const slope = t.slopeAt(b.z);
    const toFinish = this.stage ? this.stage.length - b.z : Infinity;
    const zn = this.world.course.zoneAt(b.z);
    b.draft = this.draftFor(b, player, zn.cross);
    let act;
    if (b.finished) {
      // Na de streep uitbollen.
      b.engine.setTarget(b.spec.ftp * 0.4);
      act = { tx: b.x, jump: false, brake: 0 };
    } else {
      act = decide(b, b.brain, {
        slope, toFinish, riders: this.riders, obstacles: this.world.obstacles.active,
        roadHalf: t.roadWidthAt(b.z) / 2, rollMul: b.onPave ? b.spec.paveRoll : 1, cross: zn.cross, drag: zn.fx.drag || 1,
      }, dt);
    }
    const P = b.engine.step(dt, true, b.draft);
    // Kasseien (vorige frame bepaald): hogere rolweerstand.
    b.speed = b.grounded
      ? stepSpeed(b.spec, P, b.speed, slope, dt, zn.fx.drag || 1, b.draft, b.onPave ? b.spec.paveRoll : 1)
      : stepSpeed(b.spec, 0, b.speed, 0, dt, zn.fx.drag || 1, b.draft);
    if (act.brake > 0) b.speed = Math.max(0, b.speed - act.brake * dt);
    if (P > 15 && b.speed > 0.5) {
      b.pedalTarget += (Math.PI / PEDAL_STROKE) * (0.55 + 0.65 * Math.min(1.25, b.speed / REF_SPEED)) * dt;
    }

    // Sturen naar het doel, net zo wendbaar als de speler.
    const vxMax = BOT_STEER * Math.min(1, 0.35 + b.speed / 10);
    const want = Math.max(-vxMax, Math.min(vxMax, (act.tx - b.x) * 4));
    b.vx += (want - b.vx) * Math.min(1, dt * 8);
    const lim = t.roadWidthAt(b.z) / 2 - 0.2;
    b.x = Math.max(-lim, Math.min(lim, b.x + b.vx * dt));

    if (act.jump && b.grounded) {
      b.grounded = false;
      b.vy = jumpVy(b.speed, slope, b.jumpMod);
    }
    b.z += b.speed * dt;
    if (!b.grounded) {
      b.vy -= GRAVITY * dt;
      b.y += b.vy * dt;
      const h = t.heightAt(b.z);
      if (b.y <= h) {
        b.y = h;
        b.vy = 0;
        b.grounded = true;
      }
    } else {
      b.y = t.heightAt(b.z);
    }

    // Kasseien onthouden (rolweerstand hierboven); botsingen = vallen.
    if (b.invuln > 0) b.invuln -= dt;
    b.onPave = false;
    for (const o of this.world.obstacles.active) {
      const dz = b.z - o.z;
      if (o.pave) {
        if (Math.abs(dz) < o.d / 2 && b.grounded) b.onPave = true;
      } else if (
        b.invuln <= 0 && Math.abs(dz) < o.d / 2 + 0.45 && b.y - o.oy < o.h - 0.06 &&
        b.x + RIDER_HW > o.xa && b.x - RIDER_HW < o.xb
      ) {
        this.crashLog.push({
          name: b.name, ob: o.id, lat: o.lat, x: +b.x.toFixed(2), xa: o.xa, xb: o.xb, lift: +(b.y - o.oy).toFixed(2),
          h: o.h, v: +b.speed.toFixed(1), miss: b.brain.miss.get(o), mode: b.brain.mode, dz: +dz.toFixed(2),
        });
        b.crashed = true;
        b.crashT = 0;
        b.vx = 0;
        b.speed *= 0.35;
        break;
      }
    }

    if (this.stage && !b.finished && b.z >= this.stage.length) {
      b.finished = true;
      this.finishOrder.push(b.name);
    }
  }

  // Contact tussen renners: schouder aan schouder duwen ze elkaar opzij (geen
  // val, wel even uit balans). Ook tussen speler en bots.
  contacts(player, dt) {
    const all = this.riders;
    for (let i = 0; i < all.length; i++) {
      for (let j = i + 1; j < all.length; j++) {
        const a = all[i], c = all[j];
        if (a.crashed || c.crashed || !a.grounded || !c.grounded) continue;
        const dz = a.z - c.z, dx = a.x - c.x;
        if (Math.abs(dz) >= CONTACT_DZ || Math.abs(dx) >= CONTACT_DX) continue;
        // Echt naast elkaar: zacht uit elkaar. De overlap verdwijnt in een
        // paar frames i.p.v. in één schok, en wie naar de ander toe stuurde,
        // stopt daarmee. Overlappen alleen de wielen, dan remt de achterste.
        if (Math.abs(dz) < CONTACT_SIDE_DZ) {
          const push = (CONTACT_DX - Math.abs(dx)) * Math.min(0.5, dt * 6);
          const s = dx !== 0 ? Math.sign(dx) : (a === player ? 1 : -1);
          a.x += s * push;
          c.x -= s * push;
          if (a !== player && a.vx * s < 0) a.vx = 0;
          if (c !== player && c.vx * s > 0) c.vx = 0;
        }
        // De achterste remt mee zodat hij niet door de ander heen rijdt.
        const rear = dz < 0 ? a : c, front = rear === a ? c : a;
        if (rear.speed > front.speed) rear.speed += (front.speed - rear.speed) * 0.5;
      }
    }
    const lim = this.terrain.roadWidthAt(player.z) / 2 + 0.2; // zelfde als game.js
    player.x = Math.max(-lim, Math.min(lim, player.x));
  }

  place(b, dt) {
    const t = this.terrain;
    b.pedalPhase += (b.pedalTarget - b.pedalPhase) * Math.min(1, dt * 9);
    b.rig.position.set(t.curveAt(b.z) + b.x, b.y, b.z);
    if (b.crashed) {
      b.rig.rotation.x -= dt * 6.5;
      b.rig.rotation.z = Math.sin(b.crashT * 9) * 0.3;
      b.rig.position.y += Math.abs(Math.sin(b.crashT * 7)) * 0.35 * Math.max(0, 1 - b.crashT / CRASH_T);
    } else {
      poseRider(b.rig, t, b, dt);
    }
    b.rig.userData.animate(dt, { phase: b.pedalPhase, speed: b.speed, steer: b.steerA ?? 0 });
    groundRider(b.rig, t, b.z);
  }

  // Renners die vlak bij de camera rijden verbergen: anders vult een helm
  // van de achterste rij het hele beeld.
  hideNearCamera(cam, radius = 2.2) {
    for (const b of this.bots) {
      const p = b.rig.position;
      const dx = p.x - cam.x, dy = p.y + 1.1 - cam.y, dz = p.z - cam.z;
      b.rig.visible = dx * dx + dy * dy + dz * dz > radius * radius;
      if (IS_MOBILE) setDetail(b.rig, cam); // telefoon: kleine onderdelen alleen dichtbij
    }
  }

  // Klassement: binnengekomen renners in volgorde, daarna op afstand.
  // Geeft [{name, z, isPlayer}], de speler heet 'YOU'.
  standings(player) {
    const rows = this.riders.map((r) => ({ name: r === player ? 'YOU' : r.name, z: r.z, isPlayer: r === player }));
    const rank = (r) => {
      const i = this.finishOrder.indexOf(r.isPlayer ? 'YOU' : r.name);
      return i < 0 ? Infinity : i;
    };
    rows.sort((a, b) => rank(a) - rank(b) || b.z - a.z);
    return rows;
  }

  // De speler komt binnen: plek = aantal eerder binnengekomen + 1.
  finishPlayer() {
    this.finishOrder.push('YOU');
    return this.finishOrder.length;
  }
}
