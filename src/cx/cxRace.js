// Veldrit in Zonhoven: rondjes rijden op het echte parcours (track.js) in de
// wereld van cxWorld.js. Zelfde besturing, vermogen en stamina als de race
// (game.js, physics.js); anders zijn:
//   - ondergrond: gras, aarde en zand geven veel rolweerstand (MTB's beter),
//   - bochten: te snel = je glijdt naar buiten, door het lint = val,
//   - steile stroken: alles is fietsbaar, maar val je onder STALL_V stil,
//     dan gaat je voet aan de grond (tijdverlies) en kruip je verder,
//   - ronden: LAPS ronden (debug: ?laps=1), rondetijden en records.
import * as THREE from 'three';
import lapData from '../../tools/cx/zonhoven_lap.json';
import { CxTrack } from './track.js';
import { CxWorld } from './cxWorld.js';
import { Atmosphere, pickAmbiance } from '../environment.js';
import { RNG } from '../rng.js';
import { buildRig } from '../models.js';
import { riderSpec, RiderEngine, stepSpeed, jumpVy, TARGET_RATE, TARGET_RATE_DOWN, TARGET_TAP } from '../physics.js';
import { DustFX } from '../fx.js';
import { FirstPersonCam, FP_FOV } from '../fpCam.js';
import { sfx } from '../audio.js';

const LAPS = Math.max(1, Math.min(9, Number(new URLSearchParams(location.search).get('laps')) || 2));
const GRAVITY = 22;
const PEDAL_STROKE = 0.28;
const REF_SPEED = 14;
const BRAKE_DECEL = 6.5;
const STEER_SPEED = 3.4; // m/s zijwaarts (smallere baan dan op de weg)
const EDGE_IN = 0.25; // m: zelf sturen stopt zo ver binnen het lint
const STALL_V = 1.2; // m/s: trager op een steile strook = voet aan de grond
const CRAWL_V = 1.6; // m/s: daarna kruip je de strook op
const STEEP = 0.06; // helling vanaf waar je kunt stilvallen
const FOOT_T = 1.4; // s tijdverlies bij voet aan de grond
const PUSH_V = 1.0; // m/s: minimum als je trapt op niet-steil terrein
const SLIP_RATE = 2.5; // 1/s: snelheid zakt naar de bochtgrens bij te snel
const DRIFT = 0.4; // zijwaarts wegglijden per m/s² te veel
const CRASH_T = 1.6;
const FP_ROUGH = 0.2; // ik-camera: trillen op gras/zand, gedempt (prettiger spelen)
const CAM_NAMES = ['Camera: SCHOUDER', 'Camera: ACHTER', 'Camera: IK'];
const KEYMAP = {
  KeyW: 'up', KeyI: 'up', KeyS: 'down', KeyK: 'down',
  KeyA: 'left', KeyJ: 'left', KeyD: 'right', KeyL: 'right',
};
const BEST_LAP_KEY = 'fiets.cx.bestLap';
const BEST_TIME_KEY = 'fiets.cx.bestTime';

const el = (id) => document.getElementById(id);
const clamp = (v, a, b) => Math.min(b, Math.max(a, v));
export const fmtLap = (t) => `${Math.floor(t / 60)}:${(t % 60).toFixed(1).padStart(4, '0')}`;

// Gedeeld met het etappekaartje (main.js): de ronde als lijn.
export const CX_TRACK_DATA = lapData;

export class CxRace {
  constructor(renderer, char, bike, cb) {
    this.renderer = renderer;
    this.char = char;
    this.bike = bike;
    this.cb = cb;
    this.spec = riderSpec(char, bike);
    this.engine = new RiderEngine(this.spec);
    this.jumpMod = Math.min(1.45, bike.jump * char.jump);
    // MTB's rollen beter door zand en gras en hebben meer grip.
    this.rollBike = 1 + (1 - bike.paveGrip) * 1.5;
    this.gripMul = 0.85 + 0.3 * bike.paveGrip;

    this.scene = new THREE.Scene();
    this.camera = new THREE.PerspectiveCamera(62, window.innerWidth / window.innerHeight, 0.3, 4000);
    this.track = new CxTrack(lapData);
    const rng = new RNG((Date.now() ^ 0x5bd1e995) >>> 0);
    this.ambiance = pickAmbiance(rng.fork(0));
    this.atmo = new Atmosphere(renderer, this.scene, this.camera, this.ambiance);
    this.post = this.atmo.post;
    this.world = new CxWorld(this.scene, this.track);
    this.dust = new DustFX(this.scene);
    this.rig = buildRig(char, bike);
    this.rig.rotation.order = 'YXZ';
    this.scene.add(this.rig);
    this.fpCam = new FirstPersonCam(this.camera, this.rig, this.atmo.sun);

    // Toestand
    this.phase = 'countdown';
    this.countdownT = 3.999;
    this.frozen = false;
    this.paused = false;
    this.time = 0;
    this.s = this.track.L - 6; // vlak achter de streep
    this.lap = 0; // ronde 1 begint bij het overschrijden van de streep
    this.lapStart = 0;
    this.lapTimes = [];
    this.x = 0;
    this.vx = 0;
    this.y = this.track.sample(this.s).h;
    this.vy = 0;
    this.grounded = true;
    this.speed = 0;
    this.maxSpeed = 0;
    this.energy = 0;
    this.rideTime = 0;
    this.keys = new Set();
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
    this.pedalTarget = 0;
    this.surf = null;
    this.camMode = Math.min(2, Math.max(0, Number(localStorage.getItem('fiets.cam2')) || 0));
    this.bestLap = Number(localStorage.getItem(BEST_LAP_KEY) || 0);

    this._p = {};
    this._w = {};
    this.camPos = new THREE.Vector3();
    this._camTarget = new THREE.Vector3();
    this._look = new THREE.Vector3();
    this.placeRig();
    this.track.toWorld(this.s - 4, 2.5, this._w);
    this.camPos.set(this._w.x, this._w.y + 2, this._w.z);

    this.hud = {
      root: el('hud'), speed: el('speed-num'), dist: el('hud-dist'),
      hearts: el('hud-hearts'), best: el('hud-best'), standings: el('hud-standings'),
      power: el('power-num'), powerFill: el('power-fill'), powerFtp: el('power-ftp'),
      stamina: el('hud-stamina'), staminaFill: el('stamina-fill'), draft: el('hud-draft'),
      corner: el('hud-corner'), item: el('hud-item'),
      countdown: el('countdown'), toast: el('toast'), flash: el('flash'),
    };
    this.hud.root.classList.remove('hidden');
    this.hud.hearts.style.display = 'none';
    this.hud.item.style.display = 'none';
    this.hud.draft.classList.add('hidden');
    this.hud.best.textContent = this.bestLap ? `Beste ronde: ${fmtLap(this.bestLap)}` : '';
    this._hudPw = this._hudSt = -1;
    this.updateLapHud();
    this.toast(`VELDRIT ZONHOVEN — ${LAPS} ${LAPS === 1 ? 'ronde' : 'ronden'}`, 2400);

    this._onKey = (e) => this.onKey(e);
    this._onKeyUp = (e) => this.keys.delete(e.code);
    this._onBlur = () => this.keys.clear();
    window.addEventListener('keydown', this._onKey);
    window.addEventListener('keyup', this._onKeyUp);
    window.addEventListener('blur', this._onBlur);
  }

  onKey(e) {
    if (this.frozen) return;
    if (e.code === 'Space') e.preventDefault();
    if (e.repeat) return;
    if (e.code === 'Escape') { this.cb.onQuit(); return; }
    if (e.code === 'KeyP') { this.paused = !this.paused; this.toast(this.paused ? 'PAUZE' : 'Verder!', 900); return; }
    if (e.code === 'KeyQ') {
      const q = this.post.toggleQuality();
      this.toast(q === 'hoog' ? 'Beeld: HOOG' : 'Beeld: LAAG', 900);
      return;
    }
    if (e.code === 'KeyV') {
      this.camMode = (this.camMode + 1) % CAM_NAMES.length;
      localStorage.setItem('fiets.cam2', String(this.camMode));
      this.toast(CAM_NAMES[this.camMode], 900);
      return;
    }
    const act = KEYMAP[e.code];
    if (act) {
      this.keys.add(e.code);
      if (this.phase === 'riding' && !this.paused) {
        if (act === 'up') this.engine.adjust(TARGET_TAP);
        else if (act === 'down') this.engine.adjust(-TARGET_TAP);
      }
      return;
    }
    if (e.code === 'Space' && this.phase === 'riding' && !this.paused && !this.crashed && this.grounded && this.footT <= 0) {
      this.grounded = false;
      this.vy = jumpVy(this.speed, this.track.sample(this.s, this._p).grade, this.jumpMod) * 0.8;
      sfx.jump();
    }
  }

  held(act) {
    for (const code of this.keys) if (KEYMAP[code] === act) return true;
    return false;
  }

  toast(text, ms = 1800) {
    const t = this.hud.toast;
    t.textContent = text;
    t.classList.remove('hidden');
    clearTimeout(this._toastTimer);
    this._toastTimer = setTimeout(() => t.classList.add('hidden'), ms);
  }

  crash(why) {
    this.crashed = true;
    this.crashT = 0;
    this.crashes += 1;
    this.speed = 0;
    this.vx = 0;
    this.shake = 1;
    this.crawl = false;
    sfx.crash();
    this.toast(why, 1600);
    this.hud.flash.classList.add('on');
    setTimeout(() => this.hud.flash.classList.remove('on'), 350);
  }

  update(dt) {
    if (this.frozen || this.paused) return;
    this.time += dt;
    const t = this.track;
    const p = t.sample(this.s, this._p);

    if (this.phase === 'countdown') {
      this.countdownT -= dt;
      const c = this.hud.countdown;
      c.classList.remove('hidden');
      if (this.countdownT > 1) {
        const n = Math.ceil(this.countdownT - 1);
        if (c.textContent !== String(n)) { c.textContent = String(n); sfx.count(false); }
      } else if (this.countdownT > 0) {
        if (c.textContent !== 'ALLEZ !') { c.textContent = 'ALLEZ !'; sfx.count(true); }
      } else {
        c.classList.add('hidden');
        this.phase = 'riding';
        this.lapStart = this.time;
      }
    }

    this.shake = Math.max(0, this.shake - dt * 2.2);
    if (this.invuln > 0) this.invuln -= dt;

    if (this.phase === 'riding' && !this.crashed) this.ride(dt, p);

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
    } else {
      this.pose(dt, p);
    }

    this.pedalPhase += (this.pedalTarget - this.pedalPhase) * Math.min(1, dt * 9);
    this.placeRig();
    this.rig.userData.animate(dt, { phase: this.pedalPhase, speed: this.speed, steer: this.steerA });

    this.updateCamera(dt, p);
    this.atmo.centerSun(p.x + p.tx * 22, p.h, p.z + p.tz * 22);
    this.world.update(this.camera.position, this.time);
    this.post.tick(dt);
    this.dust.update(dt);
    this.updateHud();
  }

  // Rijden: vermogen, ondergrond, steile stroken, bochten, sturen, sprong, ronden.
  ride(dt, p) {
    const t = this.track;
    const down = this.held('down');
    if (this.held('up')) this.engine.adjust(TARGET_RATE * dt);
    if (down) this.engine.adjust(-TARGET_RATE_DOWN * dt);
    const braking = down && this.engine.target <= 0;
    if (braking && !this.braking && this.speed > 3) sfx.brake();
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
        this.toast('VOET AAN DE GROND !', 1200);
        sfx.land();
      }
    } else {
      this.speed = stepSpeed(this.spec, 0, this.speed, 0, dt, 1, 1, 1);
    }
    if (!braking && pedalW > 15 && this.speed > 0.4) {
      const cadence = 0.55 + 0.65 * Math.min(1.25, this.speed / REF_SPEED);
      this.pedalTarget += (Math.PI / PEDAL_STROKE) * cadence * dt;
    }

    // Bochten: zijwaartse versnelling v²κ boven de grip → snelheid zakt naar
    // de grens en je glijdt naar buiten (κ > 0 = bocht naar links, buiten = rechts).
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
    const steer = (this.held('left') ? 1 : 0) - (this.held('right') ? 1 : 0);
    const vxMax = STEER_SPEED * Math.min(1, 0.35 + this.speed / 8);
    this.vx += (steer * vxMax - this.vx) * Math.min(1, dt * 8);
    let nx = this.x + (this.vx + drift) * dt;
    const lim = half - EDGE_IN;
    if (Math.abs(nx) > lim && Math.sign(nx) === Math.sign(this.vx) && drift === 0) nx = Math.sign(nx) * lim;
    this.x = nx;
    if (Math.abs(this.x) > half + 0.05) {
      if (this.speed > 3.5 && this.invuln <= 0) {
        this.crash('IN HET LINT !');
        this.x = Math.sign(this.x) * (half - 0.6);
        return;
      }
      this.x = Math.sign(this.x) * lim;
      this.speed *= 0.6;
    }

    // Vooruit langs de ronde; hoogte volgt de baan, of de sprong.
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
        sfx.land();
      }
    } else {
      this.y = hNew;
    }
    this.maxSpeed = Math.max(this.maxSpeed, this.speed);

    // Stof in het zand.
    if (p.surf.id === 'sand' && this.grounded && this.speed > 2) {
      t.toWorld(this.s - 0.6, this.x, this._w);
      this.dust.trail(dt, 2 + this.speed * 0.6, this._w.x, this._w.y, this._w.z);
    }

    // Streep over: ronde klaar.
    if (this.s >= t.L) {
      this.s -= t.L;
      if (this.lap > 0) this.finishLap();
      else this.lapStart = this.time; // start achter de streep: ronde 1 begint hier
      this.lap += 1;
      if (this.lap > LAPS) this.finish();
      else {
        if (this.lap > 1) sfx.fanfare();
        this.toast(this.lap === LAPS ? 'LAATSTE RONDE ! 🔔' : `RONDE ${this.lap}`, 1600);
        this.updateLapHud();
      }
    }
  }

  finishLap() {
    const lt = this.time - this.lapStart;
    this.lapStart = this.time;
    this.lapTimes.push(lt);
    if (!this.bestLap || lt < this.bestLap) {
      this.bestLap = lt;
      localStorage.setItem(BEST_LAP_KEY, String(lt));
      this.hud.best.textContent = `Beste ronde: ${fmtLap(lt)}`;
    }
  }

  // Rijhouding: koers + stuurrichting, helling, leunen in de bocht, stuurhoek.
  pose(dt, p) {
    const r = this.rig;
    r.rotation.y = p.yaw + Math.atan(this.vx / Math.max(this.speed, 3));
    const pitch = this.grounded ? -Math.atan(p.grade) : -this.vy * 0.035;
    r.rotation.x += (pitch - r.rotation.x) * Math.min(1, dt * 10);
    const lean = clamp(-Math.atan((this.speed * this.speed * p.kappa) / 9.8) - this.vx * 0.05, -0.45, 0.45);
    r.rotation.z += (lean - r.rotation.z) * Math.min(1, dt * 6);
    // Stuurhoek: sturen opzij + de bocht zelf (wielbasis × kromming).
    const steer = clamp(0.6 * this.vx / Math.max(this.speed, 3) + 1.0 * p.kappa, -0.5, 0.5);
    this.steerA += (steer - this.steerA) * Math.min(1, dt * 12);
  }

  placeRig() {
    this.track.toWorld(this.s, this.x, this._w);
    this.rig.position.set(this._w.x, this.y, this._w.z);
  }

  updateCamera(dt, p) {
    const t = this.track;
    const fp = this.camMode === 2;
    if (fp !== this.fpCam.on) {
      this.fpCam.setActive(fp);
      if (!fp) this.camPos.copy(this.camera.position);
    }
    if (fp) {
      this.fpCam.update(dt, this, this.surf?.rough && this.speed > 1 ? FP_ROUGH : 0);
    } else {
      const air = this.y - p.h;
      const w = this._w;
      let rate;
      if (this.camMode === 1) {
        t.toWorld(this.s - 3.4, this.x * 0.85, w);
        this._camTarget.set(w.x, w.y + 2.0 + air * 0.5, w.z);
        t.toWorld(this.s + 6, this.x * 0.7, w);
        this._look.set(w.x, w.y + 1.15, w.z);
        rate = 7;
      } else {
        t.toWorld(this.s - 2.1, this.x + 2.5, w);
        this._camTarget.set(w.x, w.y + 1.85 + air * 0.8, w.z);
        t.toWorld(this.s + 8, this.x - 0.6, w);
        this._look.set(w.x, w.y + 0.4 + air * 0.6, w.z);
        rate = 16;
      }
      this.camPos.lerp(this._camTarget, 1 - Math.exp(-dt * rate));
      // Niet onder de grond (steile wanden in de kuil).
      this.camPos.y = Math.max(this.camPos.y, this.world.groundAt(this.camPos.x, this.camPos.z) + 0.6);
      this.camera.position.copy(this.camPos);
      // Schok (val, landing): vloeiende ruis, geen willekeurige ruk per frame.
      if (this.shake > 0) {
        const q = this.time;
        this.camera.position.x += this.shake * 0.12 * (Math.sin(q * 37) * 0.6 + Math.sin(q * 59 + 1.3) * 0.4);
        this.camera.position.y += this.shake * 0.12 * (Math.sin(q * 43 + 0.7) * 0.6 + Math.sin(q * 67 + 2.1) * 0.4);
      }
      this.camera.lookAt(this._look);
    }
    this.camera.fov = (fp ? FP_FOV : 62) + Math.min(1.7, this.speed / REF_SPEED) * (fp ? 8 : 12);
    this.camera.updateProjectionMatrix();
  }

  updateLapHud() {
    const rows = this.lapTimes.map((lt, i) =>
      `<div class="st-row${lt === this.bestLap ? ' me' : ''}"><b>${i + 1}</b><span>Ronde ${i + 1}</span><i>${fmtLap(lt)}</i></div>`);
    this.hud.standings.innerHTML = rows.join('');
  }

  updateHud() {
    this.hud.speed.textContent = String(Math.round(this.speed * 3.6));
    const lap = Math.max(1, Math.min(LAPS, this.lap));
    const lapT = this.phase === 'riding' && this.lap > 0 ? this.time - this.lapStart : 0;
    const txt = `RONDE ${lap}/${LAPS} · ${fmtLap(lapT)}`;
    if (txt !== this._distTxt) { this._distTxt = txt; this.hud.dist.textContent = txt; }
    const w = Math.round(this.engine.power);
    if (w !== this._hudPw) {
      this._hudPw = w;
      this.hud.power.textContent = String(w);
      this.hud.powerFill.style.width = `${Math.min(100, (w / this.spec.maxPower) * 100)}%`;
      this.hud.powerFill.classList.toggle('over', this.engine.power > this.engine.threshold + 5);
    }
    const thr = Math.round(this.engine.threshold / 5) * 5;
    if (thr !== this._hudThr) {
      this._hudThr = thr;
      this.hud.powerFtp.style.left = `${Math.min(100, (thr / this.spec.maxPower) * 100)}%`;
    }
    const st = Math.round(this.engine.staminaFrac * 200) / 2;
    if (st !== this._hudSt) {
      this._hudSt = st;
      this.hud.staminaFill.style.width = `${st}%`;
    }
    const ex = this.engine.exhausted;
    if (ex !== this._hudEx) {
      this._hudEx = ex;
      this.hud.stamina.classList.toggle('exhausted', ex);
      if (ex && this.phase === 'riding') this.toast('LEEG ! RUSTIG TRAPPEN…', 1800);
    }
    // Bochtwaarschuwing: te snel voor de krapste bocht van de komende meters.
    let warn = '';
    if (this.phase === 'riding' && !this.crashed && this.speed > 3) {
      const ahead = 10 + this.speed * 2;
      const vOk = this.track.cornerSpeed(this.s, ahead, BRAKE_DECEL * 0.8, this.gripMul);
      if (this.speed > vOk * 1.03) warn = `REMMEN ! bocht ${Math.round(vOk * 3.6)} km/u`;
    }
    if (warn !== this._warn) {
      this._warn = warn;
      this.hud.corner.textContent = warn;
      this.hud.corner.classList.toggle('hidden', !warn);
    }
  }

  finish() {
    this.frozen = true;
    this.hud.root.classList.add('hidden');
    this.hud.toast.classList.add('hidden');
    this.hud.corner.classList.add('hidden');
    const total = this.lapTimes.reduce((a, b) => a + b, 0);
    const bestTime = Number(localStorage.getItem(BEST_TIME_KEY) || 0);
    const newBest = !bestTime || total < bestTime;
    if (newBest) localStorage.setItem(BEST_TIME_KEY, String(total));
    this.cb.onGameOver({
      cx: true,
      finished: true,
      laps: LAPS,
      time: total,
      lapTimes: this.lapTimes,
      bestLap: this.bestLap,
      bestTime: newBest ? total : bestTime,
      newBest,
      footDowns: this.footDowns,
      crashes: this.crashes,
      maxSpeed: this.maxSpeed * 3.6,
      avgPower: this.rideTime > 0 ? this.energy / this.rideTime : 0,
    });
  }

  render() {
    this.atmo.render(this.camera);
  }

  resize(aspect) {
    this.camera.aspect = aspect;
    this.camera.updateProjectionMatrix();
    this.post.resize();
  }

  dispose() {
    window.removeEventListener('keydown', this._onKey);
    window.removeEventListener('keyup', this._onKeyUp);
    window.removeEventListener('blur', this._onBlur);
    clearTimeout(this._toastTimer);
    this.hud.root.classList.add('hidden');
    this.hud.countdown.classList.add('hidden');
    this.hud.toast.classList.add('hidden');
    this.hud.corner.classList.add('hidden');
    this.hud.hearts.style.display = '';
    this.hud.item.style.display = '';
    this.atmo.dispose();
  }
}
