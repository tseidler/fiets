// Het peloton: computer-renners die met de speler van start gaan. Elke renner
// rijdt met dezelfde natuurkunde (physics.js) en stamina als de speler; het
// koersgedrag zit in botBrain.js. Hier: opstelling, beweging, sprongen,
// valpartijen, uit-de-wind-rijden, duwen bij contact en het klassement.
import { CHARACTERS, BOTS, BIKES, TEAMS } from './data.js';
import { IS_MOBILE } from './touch.js';
import { buildRig, setDetail } from './models.js';
import { kitColor, KIT_FAMILY } from './textures.js';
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

// Houding van een renner (rider.js pose) vloeiend naar het doel: uit het
// zadel (stand), omkijken (look, −1..1), drinken, juichen. Geeft het object
// terug dat animate() erbij krijgt. want: {stand, cheer} als 0/1; omkijken en
// drinken lopen op eigen klokjes (r.lookT, r.drinkT; zie Peloton.place).
const LOOK_T = 1.7, DRINK_T = 2.8;
export function riderAnim(r, dt, want) {
  const a = r.anim ?? (r.anim = { phase: 0, speed: 0, steer: 0, stand: 0, look: 0, drink: 0, cheer: 0 });
  a.stand += ((want.stand ? 1 : 0) - a.stand) * Math.min(1, dt * 5);
  a.cheer += ((want.cheer ? 1 : 0) - a.cheer) * Math.min(1, dt * 4);
  if (r.lookT > 0) {
    r.lookT -= dt;
    a.look = (r.lookSide ?? 1) * Math.sin(Math.PI * Math.min(1, Math.max(0, 1 - r.lookT / LOOK_T))) ** 0.6;
  } else a.look = 0;
  if (r.drinkT > 0) {
    r.drinkT -= dt;
    const t = DRINK_T - r.drinkT;
    a.drink = Math.max(0, Math.min(1, t * 2.5, r.drinkT * 2.5));
  } else a.drink = 0;
  return a;
}

// Contactschaduw van een rig op het wegdek bij z (zie models.js).
export function groundRider(rig, terrain, z) {
  rig.userData.ground(terrain.heightAt(z), Math.atan(terrain.curveSlopeAt(z)), -Math.atan(terrain.slopeAt(z)));
}

class Bot {
  constructor(char, bike, rng, z, x) {
    this.char = char;
    this.name = char.name;
    this.team = char.team ?? null;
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
    // Ploegtenue van deze koers: per ploeg het tenue (en de helm) van één
    // van haar renners, geloot.
    const kitRng = rng.fork(55);
    this.teamColor = {};
    const kitOf = {};
    const used = new Set();
    for (const t of Object.keys(TEAMS)) {
      // niet twee ploegen in dezelfde kleurfamilie (rood en roze, blauw en marine)
      const mates = BOTS.filter((c) => c.team === t);
      const fresh = mates.filter((c) => !used.has(KIT_FAMILY[c.jersey]));
      const owner = kitRng.pick(fresh.length ? fresh : mates);
      used.add(KIT_FAMILY[owner.jersey]);
      kitOf[t] = owner;
      this.teamColor[t] = kitColor(owner.jersey);
    }
    const chars = [
      ...CHARACTERS.filter((c) => c.id !== playerChar.id),
      ...BOTS.map((c) => ({ ...c, jersey: kitOf[c.team].jersey, helmet: kitOf[c.team].helmet })),
    ];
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
    // Ploegen: knechten krijgen hun kopman zodra de speler bekend is (update).
    this.teamsSet = false;
    // Vroege vlucht (alleen in een etappe): een knecht uit twee ploegen gaat
    // er na een paar honderd meter vandoor.
    this.rng = rng.fork(77);
    this.breakAt = stage ? startZ + this.rng.range(380, 720) : Infinity;
    this.info = { n: 0, gap: 0, gapS: 0, playerIn: false, chase: 0, ease: 0, names: [], teams: new Set() };
    this.letGoT = 0;
    this.news = []; // meldingen voor het HUD (game.js leest en leegt)
    this.groupT = 0;
  }

  // Kopman per ploeg (de speler of een bot); de eerste knecht van elke ploeg
  // is degene die wacht als de kopman achterop raakt.
  setTeams(player) {
    this.teamsSet = true;
    const all = [...this.bots, player];
    const seen = new Set();
    for (const b of this.bots) {
      const lead = all.find((r) => r.char.id === TEAMS[b.team]?.leader);
      if (!lead || lead === b) continue;
      b.brain.role = 'helper';
      b.brain.leader = lead;
      b.brain.waiter = !seen.has(b.team);
      seen.add(b.team);
    }
  }

  // Vlucht en peloton. De kop van het peloton is de derde renner die niet
  // in de geplande vlucht zit (één of twee losse aanvallers maken nog geen
  // peloton); wie daar meer dan SPLIT m vóór rijdt, zit in de vlucht (ook de
  // speler of een aanvaller die de sprong maakte). Zet r.inBreak en this.info.
  updateGroups(player, dt = 0.5) {
    const SPLIT = 18, LEASH = 8;
    const act = this.riders.filter((r) => !r.finished);
    act.sort((a, b) => b.z - a.z);
    const bunch = act.filter((r) => !(r.brain && r.brain.escape));
    const front = bunch[Math.min(2, bunch.length - 1)] ?? act[0];
    const info = this.info;
    const toFinish = this.stage && front ? this.stage.length - front.z : Infinity;
    if (this.letGoT > 0) this.letGoT -= dt;
    info.names.length = 0;
    info.teams.clear();
    let n = 0;
    for (const r of act) {
      r.inBreak = !!front && r.z > front.z + SPLIT;
      if (r.inBreak) n++;
    }
    // Meer dan vijf vooruit is geen vlucht meer (het veld is gebroken), en in
    // de laatste 500 m is het ieder voor zich.
    if (n > 5 || toFinish < 500) {
      n = 0;
      for (const r of act) r.inBreak = false;
    }
    for (const r of act) {
      if (!r.inBreak) continue;
      info.names.push(r === player ? 'YOU' : r.name);
      info.teams.add(r.team);
    }
    info.n = n;
    info.playerIn = !!player.inBreak;
    info.gap = n > 0 ? act[0].z - front.z : 0;
    info.gapS = info.gap / Math.max(5, front ? front.speed : 10);
    // De jacht begint in de finale. Tot dan houdt het peloton de vlucht aan
    // de lijn: inhouden tot het gat LEASH s is, daarna het tempo erop.
    // chase = hoe hard de knechten van de ploegen zonder vluchter op kop
    // werken (× basiswattage): 0 = niet, controleren, of voluit jagen.
    info.chase = n === 0 ? 0 : toFinish < 1900 ? 1.3 : info.gapS > LEASH ? (info.gapS > LEASH * 1.6 ? 1.25 : 1.15) : 0;
    info.ease = info.chase || toFinish <= 1900 ? 0 : n > 0 || this.letGoT > 0 ? 0.82 : 0;
    // Ingelopen vluchters rijden weer gewoon mee.
    for (const b of this.bots) {
      if (b.brain.escape && b.brain.escapeT > 100 && !b.inBreak) b.brain.escape = false;
    }
    // De geplande vlucht: 'weg' zodra een vluchter 30 m heeft, 'gegrepen'
    // als geen van hen meer vooruit is (één melding).
    const out = this.bots.some((b) => b.brain.escape && b.inBreak);
    if (out && info.gap > 30) this.breakGone = true;
    this.outT = out ? 0 : (this.outT ?? 0) + dt;
    if (this.breakGone && this.outT > 4 && toFinish >= 500) { this.breakGone = false; this.news.push('BREAK CAUGHT !'); }
    // Start van de vlucht.
    if (act.length && act[0].z > this.breakAt) {
      this.breakAt = Infinity;
      // twee van de vrije knechten (één per ploeg), bij voorkeur de sterkste
      // en wie vooraan rijdt: zo blijven er twee ploegen over die moeten jagen
      const free = this.bots.filter((b) => b.brain.role === 'helper' && !b.brain.waiter && !b.crashed)
        .map((b) => [b, b.spec.ftp + this.rng.next() * 35 + (b.z - act[0].z) * 2]) // sterk en vooraan
        .sort((a, b) => b[1] - a[1]).slice(0, 2).map((e) => e[0]);
      const names = [];
      for (const b of free) {
        b.brain.escape = true;
        b.brain.escapeT = 0;
        b.brain.pullMax = this.rng.range(6, 9);
        names.push(b.name);
      }
      if (names.length) {
        this.news.push(`BREAKAWAY ! ${names.join(', ')}`);
        this.letGoT = 45;
      }
    }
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
    if (!this.teamsSet) this.setTeams(player);
    if (riding) {
      this.groupT -= dt;
      if (this.groupT <= 0) {
        this.groupT = 0.5;
        this.updateGroups(player);
      }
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
        // jagen: alleen ploegen zonder renner in de vlucht
        chase: !b.inBreak && !this.info.teams.has(b.team) ? this.info.chase : 0,
        ease: b.inBreak ? 0 : this.info.ease, // tempofactor van het peloton (0 = geen)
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
        !b.finished && b.invuln <= 0 && Math.abs(dz) < o.d / 2 + 0.45 && b.y - o.oy < o.h - 0.06 &&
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
    // Houding: uit het zadel in de sprint, bij een aanval en op een steile
    // klim; omkijken wie er weg is of aflost; af en toe een slok; de winnaar
    // juicht.
    const m = b.brain.mode;
    const steep = t.slopeAt(b.z) > 0.07;
    const stand = !b.crashed && !b.finished && b.speed > 2 && (m === 'sprint' || m === 'aanval' || (steep && b.engine.power > b.spec.ftp * 0.9));
    b.lookCD = (b.lookCD ?? 3 + Math.random() * 5) - dt;
    if (b.lookCD <= 0 && !(b.lookT > 0) && (m === 'aanval' || m === 'ontsnapping' || m === 'aflossen')) {
      b.lookT = LOOK_T;
      b.lookSide = m === 'aflossen' ? -b.brain.swingSide : (Math.random() < 0.5 ? 1 : -1);
      b.lookCD = 5 + Math.random() * 7;
    }
    b.drinkCD = (b.drinkCD ?? 15 + Math.random() * 60) - dt;
    if (b.drinkCD <= 0 && (m === 'volgen' || m === 'tempo') && !stand && !steep && b.speed > 6 && b.grounded && !b.crashed) {
      b.drinkT = DRINK_T;
      b.drinkCD = 45 + Math.random() * 60;
    }
    if (b.finished && b.cheerT === undefined) b.cheerT = this.finishOrder[0] === b.name ? 4 : 0;
    if (b.cheerT > 0) b.cheerT -= dt;
    const a = riderAnim(b, dt, { stand, cheer: b.cheerT > 0 });
    a.phase = b.pedalPhase;
    a.speed = b.speed;
    a.steer = b.steerA ?? 0;
    b.rig.userData.animate(dt, a);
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
    const rows = this.riders.map((r) => ({
      name: r === player ? 'YOU' : r.name, z: r.z, isPlayer: r === player,
      color: this.teamColor[r.team] ?? '#888', mate: r !== player && r.team === player.team,
    }));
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
