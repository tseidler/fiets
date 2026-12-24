// Eén veldrijder (speler of computer) op het parcours (track.js): dezelfde
// regels voor iedereen. Vermogen en stamina via RiderEngine (physics.js);
// daarbovenop:
//   - ondergrond: rolweerstand en grip per stuk (SURF), MTB/veldritfiets beter,
//   - bochten: v²κ boven de grip → snelheid zakt naar de grens en je glijdt
//     naar buiten; door het lint = val (CRASH_T stil),
//   - steile stroken: alles is fietsbaar, maar onder STALL_V gaat je voet aan
//     de grond (FOOT_T tijdverlies), daarna kruip je de strook op,
//   - ronden: streep over = ronde klaar (rondetijden).
// De besturing komt van buiten: step(dt, {brake, steer}) met steer −1..1
// (+ = links); het gekozen vermogen zet de besturing op engine.target.
import { buildRig } from '../models.js';
import { riderSpec, RiderEngine, stepSpeed, jumpVy } from '../physics.js';
import { PLANK_H } from './track.js';

export const GRAVITY = 22;
const PEDAL_STROKE = 0.28;
const REF_SPEED = 14;
export const BRAKE_DECEL = 6.5;
const STEER_SPEED = 3.4; // m/s zijwaarts
const EDGE_IN = 0.25; // m: zelf sturen stopt zo ver binnen het lint
const STALL_V = 1.2; // m/s: trager op een steile strook = voet aan de grond
const CRAWL_V = 1.6; // m/s: daarna kruip je de strook op
const PUSH_V = 1.0; // m/s: minimum als je trapt op niet-steil terrein
export const STEEP = 0.06; // helling vanaf waar je kunt stilvallen
const FOOT_T = 1.4; // s tijdverlies bij voet aan de grond
const SLIP_RATE = 2.5; // 1/s: snelheid zakt naar de bochtgrens bij te snel
const DRIFT = 0.4; // zijwaarts wegglijden per m/s² te veel
export const CRASH_T = 1.6;
const clamp = (v, a, b) => Math.min(b, Math.max(a, v));

export class CxRider {
  // events(type, data): 'foot' | 'crash' (why) | 'lap' (tijd) | 'land' | 'brake' | 'plank' (eroverheen)
  constructor(track, char, bike, s, x, events = () => {}) {
    this.track = track;
    this.char = char;
    this.name = char.name;
    this.bike = bike;
    this.events = events;
    this.spec = riderSpec(char, bike);
    this.engine = new RiderEngine(this.spec);
    this.jumpMod = Math.min(1.45, bike.jump * char.jump);
    // MTB's en veldritfietsen rollen beter door zand en gras, met meer grip.
    this.rollBike = 1 + (1 - bike.paveGrip) * 1.5;
    this.gripMul = 0.85 + 0.3 * bike.paveGrip;
    this.s = s;
    this.x = x;
    this.vx = 0;
    this.y = track.sample(s).h;
    this.vy = 0;
    this.grounded = true;
    this.speed = 0;
    this.maxSpeed = 0;
    this.energy = 0;
    this.rideTime = 0;
    this.braking = false;
    this.crashed = false;
    this.crashT = 0;
    this.crashes = 0;
    this.invuln = 0;
    this.footT = 0;
    this.footDowns = 0;
    this.crawl = false;
    this.shake = 0;
    this.steerA = 0;
    this.pedalPhase = 0;
    this.pedalTarget = Math.random() * Math.PI * 2;
    this.surf = null;
    this.lap = 0; // ronde 1 begint bij het overschrijden van de streep
    this.lapStart = 0;
    this.lapTimes = [];
    this.finished = false;
    this.brain = null; // computer-renners: zie cxField.js
    this.rig = buildRig(char, bike);
    this.rig.rotation.order = 'YXZ';
    this._p = {};
    this._w = {};
    this._anim = { phase: 0, speed: 0, steer: 0, stand: 0, cheer: 0 };
    this.cheering = false; // armen omhoog (de winnaar op de streep)
  }

  // Afgelegde weg sinds de start (voor het klassement).
  get progress() {
    return this.lap * this.track.L + this.s;
  }

  jump() {
    if (this.crashed || !this.grounded || this.footT > 0) return false;
    this.grounded = false;
    this.vy = jumpVy(this.speed, this.track.sample(this.s, this._p).grade, this.jumpMod) * 0.8;
    return true;
  }

  crash(why) {
    this.crashed = true;
    this.crashT = 0;
    this.crashes += 1;
    this.speed = 0;
    this.vx = 0;
    this.shake = 1;
    this.crawl = false;
    this.events('crash', why);
  }

  // Een tijdstap tijdens de koers. ctl: {brake, steer (−1..1, + = links)}.
  // time: koerstijd (voor rondetijden).
  step(dt, ctl, time) {
    const t = this.track;
    const p = t.sample(this.s, this._p);
    this.shake = Math.max(0, this.shake - dt * 2.2);
    if (this.invuln > 0) this.invuln -= dt;
    if (this.crashed) {
      this.crashT += dt;
      this.rig.rotation.x -= dt * 6.5;
      this.rig.rotation.z = Math.sin(this.crashT * 9) * 0.3;
      if (this.crashT >= CRASH_T) {
        this.crashed = false;
        this.rig.rotation.set(0, 0, 0);
        this.x = clamp(this.x, -(p.width / 2 - 0.6), p.width / 2 - 0.6);
        this.invuln = 2;
      }
      return p;
    }
    const braking = !!ctl.brake;
    if (braking && !this.braking && this.speed > 3) this.events('brake');
    this.braking = braking;
    const pedalW = this.engine.step(dt, !braking && this.footT <= 0, 1);
    this.energy += pedalW * dt;
    this.rideTime += dt;
    this.surf = p.surf;

    if (this.footT > 0) {
      // Voet aan de grond: even stil, daarna kruipen tot de strook voorbij is.
      this.footT -= dt;
      this.speed = 0;
      if (this.footT <= 0) {
        this.speed = CRAWL_V;
        this.crawl = true;
      }
    } else if (this.grounded) {
      const roll = p.surf.roll * this.rollBike;
      this.speed = stepSpeed(this.spec, pedalW, this.speed, p.grade, dt, 1, 1, roll);
      if (braking) this.speed = Math.max(0, this.speed - BRAKE_DECEL * dt);
      if (p.grade < STEEP * 0.6) this.crawl = false;
      if (this.crawl && pedalW > 40) this.speed = Math.max(this.speed, CRAWL_V);
      // Wie op niet-steil terrein trapt, staat nooit stil (wegrijden in zand).
      if (!braking && pedalW > 60 && p.grade <= STEEP) this.speed = Math.max(this.speed, PUSH_V);
      // Stilvallen op een steile strook.
      if (!this.crawl && p.grade > STEEP && this.speed < STALL_V && pedalW > 20) {
        this.footT = FOOT_T;
        this.footDowns += 1;
        this.speed = 0;
        this.events('foot');
      }
    } else {
      this.speed = stepSpeed(this.spec, 0, this.speed, 0, dt, 1, 1, 1);
    }
    if (!braking && pedalW > 15 && this.speed > 0.4) {
      const cadence = 0.55 + 0.65 * Math.min(1.25, this.speed / REF_SPEED);
      this.pedalTarget += (Math.PI / PEDAL_STROKE) * cadence * dt;
    }

    // Bochten: zijwaartse versnelling v²κ boven de grip → naar buiten glijden
    // (κ > 0 = bocht naar links, buiten = rechts).
    const grip = p.surf.grip * this.gripMul;
    const aLat = this.speed * this.speed * Math.abs(p.kappa);
    let drift = 0;
    if (this.grounded && aLat > grip) {
      const vLim = Math.sqrt(grip / Math.abs(p.kappa));
      this.speed -= (this.speed - vLim) * Math.min(1, dt * SLIP_RATE);
      drift = -Math.sign(p.kappa) * (aLat - grip) * DRIFT;
    }

    // Sturen (+x = links); zelf stuur je niet door het lint, wegglijden wel.
    const half = p.width / 2;
    const vxMax = STEER_SPEED * Math.min(1, 0.35 + this.speed / 8);
    this.vx += (clamp(ctl.steer, -1, 1) * vxMax - this.vx) * Math.min(1, dt * 8);
    let nx = this.x + (this.vx + drift) * dt;
    const lim = half - EDGE_IN;
    if (Math.abs(nx) > lim && Math.sign(nx) === Math.sign(this.vx) && drift === 0) nx = Math.sign(nx) * lim;
    this.x = nx;
    if (Math.abs(this.x) > half + 0.05) {
      if (this.speed > 3.5 && this.invuln <= 0) {
        this.crash('INTO THE TAPE !');
        this.x = Math.sign(this.x) * (half - 0.6);
        return p;
      }
      this.x = Math.sign(this.x) * lim;
      this.speed *= 0.6;
    }
    // Brug/smalle stukken: ook zonder sturen binnen de baan blijven.
    if (Math.abs(this.x) > lim) this.x = Math.sign(this.x) * lim;

    // Vooruit langs de ronde; hoogte volgt de baan, of de sprong.
    const s0 = this.s;
    this.s += this.speed * dt;
    const hNew = t.sample(this.s, this._w).h;
    if (!this.grounded) {
      this.vy -= GRAVITY * dt;
      this.y += this.vy * dt;
      if (this.y <= hNew) {
        this.y = hNew;
        this.vy = 0;
        this.grounded = true;
        this.shake = Math.max(this.shake, 0.25);
        this.events('land');
      }
    } else {
      this.y = hNew;
    }
    this.maxSpeed = Math.max(this.maxSpeed, this.speed);

    // Balken: wie er niet overheen springt, valt (en ligt er daarna voorbij).
    // Elke plank telt één keer per ronde (ook als contact je terugzet).
    for (let i = 0; i < t.planks.length; i++) {
      const ps = t.planks[i];
      if (s0 >= ps || this.s < ps) continue;
      const key = this.lap * 8 + i;
      if (key === this._plank) continue;
      this._plank = key;
      if (this.invuln <= 0 && this.y - hNew < PLANK_H - 0.06) {
        this.y = hNew;
        this.vy = 0;
        this.grounded = true;
        this.crash('HIT THE PLANKS !');
        return p;
      }
      this.events('plank');
    }

    // Streep over: ronde klaar.
    if (this.s >= t.L) {
      this.s -= t.L;
      if (this.lap > 0) {
        this.lapTimes.push(time - this.lapStart);
        this.events('lap', time - this.lapStart);
      }
      this.lapStart = time;
      this.lap += 1;
    }
    return p;
  }

  // Rijhouding: koers + stuurrichting, helling, leunen in de bocht, stuurhoek.
  pose(dt) {
    if (this.crashed) return;
    const p = this.track.sample(this.s, this._p);
    const r = this.rig;
    r.rotation.y = p.yaw + Math.atan(this.vx / Math.max(this.speed, 3));
    const pitch = this.grounded ? -Math.atan(p.grade) : -this.vy * 0.035;
    r.rotation.x += (pitch - r.rotation.x) * Math.min(1, dt * 10);
    const lean = clamp(-Math.atan((this.speed * this.speed * p.kappa) / 9.8) - this.vx * 0.05, -0.45, 0.45);
    r.rotation.z += (lean - r.rotation.z) * Math.min(1, dt * 6);
    const steer = clamp(0.6 * this.vx / Math.max(this.speed, 3) + 1.0 * p.kappa, -0.5, 0.5);
    this.steerA += (steer - this.steerA) * Math.min(1, dt * 12);
  }

  // Rig op zijn plek en de benen/wielen/stuur bewegen.
  place(dt) {
    this.track.toWorld(this.s, this.x, this._w);
    this.rig.position.set(this._w.x, this.y, this._w.z);
    this.pedalPhase += (this.pedalTarget - this.pedalPhase) * Math.min(1, dt * 9);
    const p = this.track.sample(this.s, this._p);
    // Uit het zadel op een steile strook of bij vol vermogen.
    const hard = (p.grade > 0.07 && this.engine.power > this.spec.ftp * 0.8) || this.engine.power > this.spec.ftp * 1.3;
    const a = this._anim;
    a.stand += ((hard && !this.crashed && this.footT <= 0 && this.grounded && this.speed > 1.2 ? 1 : 0) - a.stand) * Math.min(1, dt * 5);
    a.cheer += ((this.cheering && !this.crashed ? 1 : 0) - a.cheer) * Math.min(1, dt * 4);
    a.phase = this.pedalPhase;
    a.speed = this.speed;
    a.steer = this.steerA;
    this.rig.userData.animate(dt, a);
    this.rig.userData.ground(p.h, p.yaw, -Math.atan(p.grade));
  }
}
