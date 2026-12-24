// Het veld in de veldrit: elf computer-renners (de twee renners die de
// speler niet koos + negen uit BOTS) op veldritfietsen, met hetzelfde
// rijgedrag als de speler (cxRider.js). Per renner een klein brein:
//   - vermogen: basiswattage × vorm van de dag; vóór een steile strook
//     aanzetten (zolang er stamina is), leeg = rustiger,
//   - bochten: remmen tot de bochtsnelheid (met wat durf-variatie),
//   - lijn: binnenbocht nemen, op rechte stukken een eigen voorkeurspositie,
//   - inhalen: tragere renner vóór je → uitwijken naar de kant met ruimte,
//     anders volgen,
//   - balken: eroverheen springen (alles is fietsbaar),
//   - ruimte: nooit een renner in sturen die naast hem rijdt (keepClear uit
//     botBrain.js); ingesloten = inhouden en erachter aansluiten.
// Contact: wie achterop een ander rijdt, wordt afgeremd (geen val); wie
// schouder aan schouder komt, wordt zacht opzij geduwd.
import { CHARACTERS, BOTS, BIKES } from '../data.js';
import { CxRider, BRAKE_DECEL } from './cxRider.js';
import { IS_MOBILE } from '../touch.js';
import { setDetail } from '../models.js';
import { keepClear } from '../botBrain.js';

// Startvak achter de streep: [meter achter de streep, zijwaarts].
// Drie rijen van vier op de 9 m brede startstrook.
const GRID = [
  [4, 3], [4, 1], [4, -1], [4, -3], [7, 3], [7, 1], [7, -1], [7, -3], [10, 3], [10, 1], [10, -1], [10, -3],
];
const PLAYER_SLOT = 5; // tweede rij, links van het midden
const SIDE_DS = 1.0; // m langs de baan: dichterbij is het contact zijdelings
const CONTACT_DS = 1.7; // m hart-op-hart langs de baan
const CONTACT_DX = 0.55; // m zijwaarts
const PLANK_MISS = 0.02; // kans dat een bot een plank te laat ziet
const clamp = (v, a, b) => Math.min(b, Math.max(a, v));

export class CxField {
  constructor(scene, track, playerChar, rng, laps) {
    this.track = track;
    this.laps = laps;
    this.finishOrder = []; // renners in volgorde van binnenkomst
    const chars = [...CHARACTERS.filter((c) => c.id !== playerChar.id), ...BOTS].slice(0, GRID.length - 1);
    const cxBikes = BIKES.filter((b) => b.type === 'cx');
    const bikes = cxBikes.length ? cxBikes : BIKES.filter((b) => b.type === 'mtb');
    const slots = GRID.filter((_, i) => i !== PLAYER_SLOT);
    this.bots = chars.map((c, i) => {
      const [back, x] = slots[i];
      const bot = new CxRider(track, c, bikes[i % bikes.length], track.L - back, x);
      bot.brain = {
        skill: 0.94 + rng.next() * 0.1, // vorm van de dag
        brave: 0.88 + rng.next() * 0.14, // durf in de bochten
        bias: (rng.next() - 0.5) * 1.6, // voorkeurspositie op rechte stukken
      };
      // telefoon: tegenstanders werpen geen schaduw (elke renner is tientallen
      // onderdelen; met schaduw wordt alles twee keer getekend)
      if (IS_MOBILE) bot.rig.traverse((o) => { o.castShadow = false; });
      scene.add(bot.rig);
      bot.pose(0);
      bot.place(0);
      return bot;
    });
    const [pb, px] = GRID[PLAYER_SLOT];
    this.playerStart = { s: track.L - pb, x: px };
  }

  // Bots sturen en laten rijden, contact tussen iedereen, rigs bijwerken.
  update(dt, player, time, riding) {
    const all = [...this.bots, player];
    for (const b of this.bots) {
      if (riding) {
        const ctl = this.control(b, all);
        if (ctl.jump) b.jump();
        b.step(dt, ctl, time);
      }
      if (!b.finished && b.lap > this.laps) {
        b.finished = true;
        this.finishOrder.push(b);
        if (this.finishOrder.length === 1) b.cheerT = 4; // de winnaar juicht
      }
      if (b.cheerT > 0) b.cheerT -= dt;
      b.cheering = b.cheerT > 0;
    }
    if (riding) this.contacts(all, dt);
    for (const b of this.bots) {
      b.pose(dt);
      b.place(dt);
    }
  }

  // Brein van één bot → {brake, steer}; zet ook het gekozen vermogen.
  control(b, all) {
    const t = this.track;
    const p = t.sample(b.s);
    const half = p.width / 2 - 0.8;
    // Vermogen: vóór een steile strook aanzetten.
    let maxG = 0;
    for (let d = 0; d <= 14; d += 2) maxG = Math.max(maxG, t.sample(b.s + d).grade);
    const st = b.engine.staminaFrac;
    let target = b.spec.ftp * b.brain.skill;
    if (maxG > 0.07 && st > 0.25) target = b.spec.maxPower * 0.8 * b.brain.skill;
    if (st < 0.15) target = b.spec.ftp * 0.9;
    // Bochten: remmen tot de bochtsnelheid.
    const vOk = t.cornerSpeed(b.s, 8 + b.speed * 1.8, BRAKE_DECEL * 0.8, b.gripMul * b.brain.brave);
    let brake = b.speed > vOk;
    // Lijn: binnenbocht (κ > 0 = links = +x), anders de eigen voorkeur.
    let ka = 0;
    for (let d = 6; d <= 16; d += 2) ka += t.sample(b.s + d).kappa;
    ka /= 6;
    const inside = clamp(ka * 30, -1, 1);
    let want = inside * half + b.brain.bias * (1 - Math.abs(inside));
    // Iemand vlak voor je: inhalen als je sneller bent, anders volgen.
    for (const o of all) {
      if (o === b || o.crashed) continue;
      const ds = o.progress - b.progress;
      if (ds <= 0 || ds > 5 || Math.abs(o.x - b.x) > 1.1) continue;
      if (b.speed > o.speed + 0.3) {
        const left = o.x + 1.3, right = o.x - 1.3;
        const okL = left <= half, okR = right >= -half;
        if (okL && okR) want = Math.abs(left - want) < Math.abs(right - want) ? left : right;
        else if (okL) want = left;
        else if (okR) want = right;
        else if (ds < 2.6) brake = true;
      } else if (ds < 2.6) {
        target = Math.min(target, Math.max(o.engine.power, 80));
      }
    }
    want = clamp(want, -half, half);
    // Niet tegen een buurman aan sturen; ingesloten (bv. waar de baan
    // versmalt) = inhouden tot er achter iemand plek is.
    const clear = keepClear(b, want, all, half, (r) => r.progress);
    want = clear.tx;
    if (clear.yield) target *= 0.75;
    b.engine.setTarget(brake ? 0 : target);
    // Balken: afzetten zó dat hij boven de plank op hoogte is (~0.23 s na
    // de afzet); een enkeling ziet hem te laat.
    let jump = false;
    for (let i = 0; i < t.planks.length; i++) {
      const d = t.planks[i] - b.s;
      if (d <= 0 || d > b.speed * 0.23 + 0.12) continue;
      const key = b.lap * 8 + i;
      if (b.brain.plankKey !== key) {
        b.brain.plankKey = key;
        b.brain.plankMiss = Math.random() < PLANK_MISS;
      }
      jump = !b.brain.plankMiss;
    }
    return { brake, jump, steer: clamp((want - b.x) * 1.2, -1, 1) };
  }

  // Wie achterop een ander rijdt (overlap langs en naast de baan), wordt
  // teruggezet en afgeremd tot de snelheid van de voorste.
  contacts(all, dt) {
    for (let i = 0; i < all.length; i++) {
      for (let j = i + 1; j < all.length; j++) {
        const a = all[i], b = all[j];
        if (a.crashed || b.crashed) continue;
        const ds = a.progress - b.progress;
        if (Math.abs(ds) >= CONTACT_DS || Math.abs(a.x - b.x) >= CONTACT_DX) continue;
        if (Math.abs(ds) < SIDE_DS) {
          // Naast elkaar: zacht uit elkaar i.p.v. iemand achteruit zetten.
          const dx = a.x - b.x;
          const s = dx !== 0 ? Math.sign(dx) : 1;
          const push = (CONTACT_DX - Math.abs(dx)) * Math.min(0.5, dt * 6);
          const lim = this.track.sample(a.s).width / 2 - 0.3;
          a.x = clamp(a.x + s * push, -lim, lim);
          b.x = clamp(b.x - s * push, -lim, lim);
          continue;
        }
        const [front, rear] = ds > 0 ? [a, b] : [b, a];
        rear.s -= CONTACT_DS - Math.abs(ds);
        if (rear.s < 0 && rear.lap > 0) { rear.s += this.track.L; rear.lap -= 1; }
        rear.speed = Math.min(rear.speed, front.speed);
      }
    }
  }

  // Klassement: binnengekomen renners in volgorde, daarna op afgelegde weg.
  standings(player) {
    const all = [...this.bots, player];
    const rank = (r) => {
      const i = this.finishOrder.indexOf(r);
      return i < 0 ? Infinity : i;
    };
    return all.sort((a, b) => rank(a) - rank(b) || b.progress - a.progress);
  }

  // Ik-camera: renners die door je hoofd rijden verbergen.
  hideNearCamera(cam, radius) {
    for (const b of this.bots) {
      const p = b.rig.position;
      const dx = p.x - cam.x, dy = p.y + 1.1 - cam.y, dz = p.z - cam.z;
      b.rig.visible = dx * dx + dy * dy + dz * dz > radius * radius;
      if (IS_MOBILE) setDetail(b.rig, cam); // telefoon: kleine onderdelen alleen dichtbij
    }
  }
}
