// Veldrit in Zonhoven: rondjes rijden op het echte parcours (track.js) in de
// wereld van cxWorld.js, tegen elf computer-renners (cxField.js). Iedereen
// rijdt met dezelfde regels (cxRider.js: ondergrond, bochten, stilvallen,
// ronden); hier zitten de besturing van de speler, de camera's, de HUD en de
// uitslag. LAPS ronden (debug: ?laps=1).
import * as THREE from 'three';
import lapData from '../../tools/cx/zonhoven_lap.json';
import { CxTrack } from './track.js';
import { CxWorld } from './cxWorld.js';
import { CxRider } from './cxRider.js';
import { CxField } from './cxField.js';
import { Atmosphere, pickAmbiance } from '../environment.js';
import { RNG } from '../rng.js';
import { TARGET_RATE, TARGET_RATE_DOWN, TARGET_TAP } from '../physics.js';
import { DustFX } from '../fx.js';
import { FirstPersonCam, FP_FOV } from '../fpCam.js';
import { sfx } from '../audio.js';
import { Snowfall } from './snowfall.js';
import { touch, IS_MOBILE, fitFov, standingsWindow } from '../touch.js';
import { CrowdAudio } from './crowdAudio.js';
import { RideAudio } from '../rideAudio.js';
import { MiniMap } from './miniMap.js';
import { kitColor } from '../textures.js';

const LAPS = Math.max(1, Math.min(9, Number(new URLSearchParams(location.search).get('laps')) || 2));
const REF_SPEED = 14;
const FP_ROUGH = 0.2; // ik-camera: trillen op gras/zand, gedempt (prettiger spelen)
const CAM_NAMES = ['Camera: SHOULDER', 'Camera: REAR', 'Camera: FIRST-PERSON'];
const KEYMAP = {
  KeyW: 'up', KeyI: 'up', KeyS: 'down', KeyK: 'down',
  KeyA: 'left', KeyJ: 'left', KeyD: 'right', KeyL: 'right',
};
const BEST_LAP_KEY = 'fiets.cx.bestLap';
const BEST_TIME_KEY = 'fiets.cx.bestTime';
// Sneeuwversie: lage winterzon, koel licht, de sneeuw kaatst blauwig-wit terug.
const SNOW_AMBIANCE = {
  id: 'winter', sky: 0xc9d6e3, fog: 0xd8e0ea, fogNear: 50, fogFar: 360, sun: 0xffe9d2, sunI: 1.15,
  sunPos: [-36, 13, -22], hemiSky: 0xdfe8f2, hemiGnd: 0xe6ecf2, hemiI: 1.15, haze: 0.0026,
};

const el = (id) => document.getElementById(id);
export const fmtLap = (t) => `${Math.floor(t / 60)}:${(t % 60).toFixed(1).padStart(4, '0')}`;

// Gedeeld met het etappekaartje (main.js): de ronde als lijn.
export const CX_TRACK_DATA = lapData;

export class CxRace {
  // opts.snow: sneeuwversie (glad, witte wereld, sneeuwval, eigen records).
  constructor(renderer, char, bike, cb, opts = {}) {
    this.renderer = renderer;
    this.snow = !!opts.snow;
    const rng = new RNG((Date.now() ^ 0x5bd1e995) >>> 0);
    this.ambiance = this.snow ? SNOW_AMBIANCE : pickAmbiance(rng.fork(0));
    this.wet = !this.snow && !!this.ambiance.rain; // regen: modder, eigen records
    this.recKey = this.snow ? '.snow' : this.wet ? '.wet' : '';
    this.char = char;
    this.bike = bike;
    this.cb = cb;

    this.scene = new THREE.Scene();
    this.camera = new THREE.PerspectiveCamera(62, window.innerWidth / window.innerHeight, 0.3, 4000);
    this.track = new CxTrack(lapData, { snow: this.snow, wet: this.wet });
    this.atmo = new Atmosphere(renderer, this.scene, this.camera, this.ambiance, { lowSun: 1 });
    // Lichtbundels gedempt: tegen de zon in spoelen ze anders het publiek uit.
    this.atmo.post.sunFxMax = 0.45;
    this.post = this.atmo.post;
    this.world = new CxWorld(this.scene, this.track, { snow: this.snow, lite: IS_MOBILE });
    this.snowfall = this.snow ? new Snowfall(this.scene) : null;
    // Geluid: publiek (gesynthetiseerd, zie crowdAudio.js).
    this.crowd = new CrowdAudio(sfx);
    this.rideAudio = new RideAudio(sfx);
    // Minimap van de ronde met alle renners (niet op de telefoon).
    this.miniMap = IS_MOBILE ? null : new MiniMap(this.track);
    this._dots = [];
    this._place = 0;
    this._wasSand = false;
    this.dust = new DustFX(this.scene);
    this.field = new CxField(this.scene, this.track, char, rng.fork(4), LAPS);
    const st = this.field.playerStart;
    this.player = new CxRider(this.track, char, bike, st.s, st.x, (type, data) => this.onRiderEvent(type, data));
    // Telefoon: alleen je eigen renner werpt schaduw (de schaduwpass tekent
    // anders alle linten, hekken, kramen en de brug nog een keer).
    if (IS_MOBILE) this.scene.traverse((o) => { if (o.isMesh || o.isInstancedMesh) o.castShadow = false; });
    this.scene.add(this.player.rig);
    this.fpCam = new FirstPersonCam(this.camera, this.player.rig, this.atmo.sun);

    this.phase = 'countdown';
    this.countdownT = 3.999;
    this.frozen = false;
    this.paused = false;
    this.time = 0;
    this.raceStart = 0;
    this.keys = new Set();
    this.camMode = Math.min(2, Math.max(0, Number(localStorage.getItem('fiets.cam2')) || 0));
    if (IS_MOBILE) this.camMode = 2; // telefoon: altijd de ik-camera
    this.bestLap = Number(localStorage.getItem(BEST_LAP_KEY + this.recKey) || 0);
    this._lastLap = 0;

    this._w = {};
    this._cs = {};
    this.camPos = new THREE.Vector3();
    this._camTarget = new THREE.Vector3();
    this._look = new THREE.Vector3();
    this.player.pose(0);
    this.player.place(0);
    this.track.toWorld(st.s - 4, 2.5, this._w);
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
    this.hud.best.textContent = this.bestLap ? `Best lap: ${fmtLap(this.bestLap)}` : '';
    this._hudPw = this._hudSt = -1;
    this.toast(`CYCLOCROSS ZONHOVEN${this.snow ? ' ❄ SNOW' : this.wet ? ' ☔ MUD' : ''} — ${LAPS} ${LAPS === 1 ? 'lap' : 'laps'}`, 2400);

    this._onKey = (e) => this.onKey(e);
    this._onKeyUp = (e) => this.keys.delete(e.code);
    this._onBlur = () => this.keys.clear();
    window.addEventListener('keydown', this._onKey);
    window.addEventListener('keyup', this._onKeyUp);
    window.addEventListener('blur', this._onBlur);
  }

  // Gebeurtenissen van de speler (cxRider.js): geluid, toasts, flits.
  onRiderEvent(type, data) {
    if (type === 'foot') {
      this.toast('FOOT DOWN !', 1200);
      sfx.land();
      this.crowd.ooh(0.5);
    } else if (type === 'crash') {
      sfx.crash();
      this.crowd.ooh(0.95);
      this.toast(data, 1600);
      this.hud.flash.classList.add('on');
      setTimeout(() => this.hud.flash.classList.remove('on'), 350);
    } else if (type === 'plank') {
      this.crowd.burst(0.35, 1.2);
    } else if (type === 'land') {
      sfx.land();
    } else if (type === 'brake') {
      sfx.brake();
    } else if (type === 'lap') {
      if (!this.bestLap || data < this.bestLap) {
        this.bestLap = data;
        localStorage.setItem(BEST_LAP_KEY + this.recKey, String(data));
        this.hud.best.textContent = `Best lap: ${fmtLap(data)}`;
      }
    }
  }

  onKey(e) {
    if (this.frozen) return;
    if (e.code === 'Space') e.preventDefault();
    if (e.repeat) return;
    if (e.code === 'Escape') { this.cb.onQuit(); return; }
    if (e.code === 'KeyP') {
      this.paused = !this.paused;
      this.crowd.update(0, 0, 0, this.paused);
      if (this.paused) this.rideAudio.update(0, { speed: 0, muted: true });
      this.toast(this.paused ? 'PAUSED' : 'Resume!', 900);
      return;
    }
    if (e.code === 'KeyQ') {
      const q = this.post.toggleQuality();
      this.atmo.qualityChanged();
      this.toast(q === 'hoog' ? 'Graphics: HIGH' : 'Graphics: LOW', 900);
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
        if (act === 'up') this.player.engine.adjust(TARGET_TAP);
        else if (act === 'down') this.player.engine.adjust(-TARGET_TAP);
      }
      return;
    }
    if (e.code === 'Space' && this.phase === 'riding' && !this.paused && this.player.jump()) sfx.jump();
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

  update(dt) {
    if (this.frozen || this.paused) return;
    this.time += dt;
    const pl = this.player;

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
        this.raceStart = this.time;
        this.crowd.cheer(0.85);
      }
    }
    const riding = this.phase === 'riding';
    // Telefoon (touch.js): slepen = sturen/vermogen, tikken of schudden = springen.
    const ti = touch.consume();

    if (riding) {
      // Besturing: W/S verstellen het vermogen; op 0 W is S remmen.
      const down = this.held('down');
      if (this.held('up')) pl.engine.adjust(TARGET_RATE * dt);
      if (down) pl.engine.adjust(-TARGET_RATE_DOWN * dt);
      if (ti.dW) pl.engine.adjust(ti.dW);
      if (ti.jump && pl.jump()) sfx.jump();
      const steer = Math.max(-1, Math.min(1, (this.held('left') ? 1 : 0) - (this.held('right') ? 1 : 0) + ti.steer));
      pl.step(dt, { brake: (down || ti.brakeHold) && pl.engine.target <= 0, steer }, this.time);
      // Stof in het zand (in de sneeuw stuift er niets).
      // In de regen stuift er niets, maar spat de modder op (gras en zand).
      const flies = this.wet ? pl.surf?.rough : pl.surf?.id === 'sand';
      if (!this.snow && flies && pl.grounded && pl.speed > 2 && !pl.crashed) {
        this.track.toWorld(pl.s - 0.6, pl.x, this._w);
        this.dust.trail(dt, 2 + pl.speed * 0.6, this._w.x, this._w.y, this._w.z);
      }
    }
    // Eerste keer bij de balken: uitleggen dat je eroverheen springt.
    if (riding && !this._plankHint && this.track.planks.length) {
      const d = this.track.planks[0] - pl.s;
      if (d > 0 && d < 28) {
        this._plankHint = true;
        this.toast(IS_MOBILE ? 'PLANKS — tap to jump !' : 'PLANKS — jump ! (space)', 2200);
      }
    }
    this.field.update(dt, pl, this.time, riding || this.phase === 'finished');
    if (pl.lap !== this._lastLap) {
      this._lastLap = pl.lap;
      if (pl.lap > LAPS) {
        // Over de streep: nog even uitbollen (de winnaar juicht), dan de uitslag.
        if (this.phase === 'riding') {
          this.field.finishOrder.push(pl);
          this.finalPlace = this.field.finishOrder.length;
          this.phase = 'finished';
          this.finishT = 3.2;
          pl.cheering = this.finalPlace === 1;
          pl.engine.setTarget(0);
          this.crowd.finale();
          sfx.fanfare();
          this.toast(this.finalPlace === 1 ? '🏆 VICTOIRE !' : `FINISH — P${this.finalPlace}`, 3000);
        }
      } else {
        if (pl.lap > 1) sfx.fanfare();
        this.toast(pl.lap === LAPS ? 'LAST LAP ! 🔔' : `LAP ${pl.lap}`, 1600);
        if (pl.lap === LAPS && LAPS > 1) this.crowd.cheer(0.9);
        else if (pl.lap > 1) this.crowd.burst(0.5, 3);
      }
    }
    if (this.phase === 'finished') {
      this.finishT -= dt;
      pl.step(dt, { brake: false, steer: 0 }, this.time);
      if (this.finishT <= 0) { this.finish(); return; }
    }
    pl.pose(dt);
    pl.place(dt);

    const p = this.track.sample(pl.s, {});
    this.updateCamera(dt, p);
    this.atmo.centerSun(p.x + p.tx * 22, p.h, p.z + p.tz * 22);
    // Licht van de dag schuift mee met de wedstrijd; gloed bij de kramen.
    this.atmo.update(dt, pl.progress / ((LAPS + 1) * this.track.L));
    this.atmo.glow.update(dt, this.time, pl.rig.position, (out) => this.world.glowEmitters(out));
    this.world.update(this.camera.position, this.time, dt);
    this.snowfall?.update(this.time, this.camera.position);
    this.post.tick(dt);
    this.dust.update(dt);
    this.updateHud();
    if (this.miniMap) {
      const dots = this._dots;
      dots.length = 0;
      for (const b of this.field.bots) dots.push({ s: b.s, color: kitColor(b.char.jersey) });
      dots.push({ s: pl.s, me: true });
      this.miniMap.update(dt, dots);
    }
    this.updateSound(dt, p);
  }

  // Publieksgeluid: niveau uit de plek (kuil, start/finish, brug: druk;
  // bos: rustiger) en de spanning; gebeurtenissen geven een golf.
  updateSound(dt, p) {
    const pl = this.player;
    const t = this.track;
    const k = t.idx(pl.s);
    const zone = this.world.isCrowdZone(k);
    const sand = t.S[k] === 2;
    let lvl = sand ? 1 : zone ? 0.8 : 0.42;
    let clap = zone ? 0.08 : 0.02;
    const lastLap = pl.lap === LAPS;
    if (lastLap) lvl += 0.1;
    if (this._place === 1) lvl += 0.05;
    // sprint naar de streep in de laatste ronde: applaus zwelt aan
    if (lastLap && pl.s > t.L - 250) clap = Math.max(clap, 0.3 + 0.6 * (1 - (t.L - pl.s) / 250));
    if (this.snow) lvl *= 0.9;
    this.crowd.update(dt, Math.min(1, lvl), clap, this.paused);
    // Rijgeluid: wind, freewheel, ketting, schakelen (rideAudio.js).
    this.rideAudio.update(dt, {
      speed: pl.speed, pedaling: !pl.braking && pl.engine.power > 15 && pl.footT <= 0, grounded: pl.grounded, draft: 1,
      pave: false, wet: 0, rain: this.atmo.rain, muted: this.paused || pl.crashed,
    });
    if (this.phase !== 'riding') return;
    // De kuil in: golf van gejuich.
    if (sand && !this._wasSand && p.grade < -0.05) this.crowd.cheer(0.7);
    this._wasSand = sand;
  }

  updateCamera(dt, p) {
    const t = this.track;
    const pl = this.player;
    const fp = this.camMode === 2;
    if (fp !== this.fpCam.on) {
      this.fpCam.setActive(fp);
      if (!fp) this.camPos.copy(this.camera.position);
    }
    if (fp) {
      this.fpCam.update(dt, pl, pl.surf?.rough && pl.speed > 1 ? FP_ROUGH : 0);
    } else {
      const air = pl.y - p.h;
      const w = this._w;
      let rate;
      if (this.camMode === 1) {
        t.toWorld(pl.s - 3.4, pl.x * 0.85, w);
        this._camTarget.set(w.x, w.y + 2.0 + air * 0.5, w.z);
        t.toWorld(pl.s + 6, pl.x * 0.7, w);
        this._look.set(w.x, w.y + 1.15, w.z);
        rate = 7;
      } else {
        // schuin achter de renner, maar binnen de linten (anders sta je in het publiek)
        const hw = t.sample(pl.s - 2.1, this._cs).width / 2 - 0.3;
        t.toWorld(pl.s - 2.1, Math.min(pl.x + 2.5, hw), w);
        this._camTarget.set(w.x, w.y + 1.85 + air * 0.8, w.z);
        t.toWorld(pl.s + 8, pl.x - 0.6, w);
        this._look.set(w.x, w.y + 0.4 + air * 0.6, w.z);
        rate = 16;
      }
      this.camPos.lerp(this._camTarget, 1 - Math.exp(-dt * rate));
      // Niet onder de grond (steile wanden in de kuil).
      this.camPos.y = Math.max(this.camPos.y, this.world.groundAt(this.camPos.x, this.camPos.z) + 0.6);
      this.camera.position.copy(this.camPos);
      // Schok (val, landing): vloeiende ruis, geen willekeurige ruk per frame.
      if (pl.shake > 0) {
        const q = this.time;
        this.camera.position.x += pl.shake * 0.12 * (Math.sin(q * 37) * 0.6 + Math.sin(q * 59 + 1.3) * 0.4);
        this.camera.position.y += pl.shake * 0.12 * (Math.sin(q * 43 + 0.7) * 0.6 + Math.sin(q * 67 + 2.1) * 0.4);
      }
      this.camera.lookAt(this._look);
    }
    this.field.hideNearCamera(this.camera.position, fp ? 1.1 : 1.6);
    this.camera.fov = fitFov(fp ? FP_FOV : 62, this.camera.aspect) + Math.min(1.7, pl.speed / REF_SPEED) * (fp ? 8 : 12);
    this.camera.updateProjectionMatrix();
  }

  updateHud() {
    const pl = this.player;
    this.hud.speed.textContent = String(Math.round(pl.speed * 3.6));
    const lap = Math.max(1, Math.min(LAPS, pl.lap));
    const lapT = this.phase === 'riding' && pl.lap > 0 ? this.time - pl.lapStart : 0;
    const txt = `LAP ${lap}/${LAPS} · ${fmtLap(lapT)}`;
    if (txt !== this._distTxt) { this._distTxt = txt; this.hud.dist.textContent = txt; }
    const e = pl.engine;
    const w = Math.round(e.power);
    if (w !== this._hudPw) {
      this._hudPw = w;
      this.hud.power.textContent = String(w);
      this.hud.powerFill.style.width = `${Math.min(100, (w / pl.spec.maxPower) * 100)}%`;
      this.hud.powerFill.classList.toggle('over', e.power > e.threshold + 5);
    }
    const thr = Math.round(e.threshold / 5) * 5;
    if (thr !== this._hudThr) {
      this._hudThr = thr;
      this.hud.powerFtp.style.left = `${Math.min(100, (thr / pl.spec.maxPower) * 100)}%`;
    }
    const st = Math.round(e.staminaFrac * 200) / 2;
    if (st !== this._hudSt) {
      this._hudSt = st;
      this.hud.staminaFill.style.width = `${st}%`;
    }
    if (e.exhausted !== this._hudEx) {
      this._hudEx = e.exhausted;
      this.hud.stamina.classList.toggle('exhausted', e.exhausted);
      if (e.exhausted && this.phase === 'riding') this.toast('EMPTY ! EASE OFF…', 1800);
    }
    // Bochtwaarschuwing: te snel voor de krapste bocht van de komende meters.
    let warn = '';
    if (this.phase === 'riding' && !pl.crashed && pl.speed > 3) {
      const vOk = this.track.cornerSpeed(pl.s, 10 + pl.speed * 2, 6.5 * 0.8, pl.gripMul);
      if (pl.speed > vOk * 1.03) warn = `BRAKE ! corner ${Math.round(vOk * 3.6)} km/h`;
    }
    if (warn !== this._warn) {
      this._warn = warn;
      this.hud.corner.textContent = warn;
      this.hud.corner.classList.toggle('hidden', !warn);
    }
    // Klassement en het scherm op de finishboog, 4× per seconde.
    this._standT = (this._standT ?? 0) - 1;
    if (this._standT <= 0) {
      this._standT = 15;
      this.updateStandings();
      this.world.setArchScreen({ lap: `LAP ${lap}/${LAPS}`, time: fmtLap(this.phase === 'riding' ? this.time - this.raceStart : 0) });
    }
  }

  updateStandings() {
    const rows = this.field.standings(this.player);
    const pl = this.player;
    if (this.phase === 'riding') {
      const place = rows.indexOf(pl) + 1;
      if (this._place && place < this._place) this.crowd.cheer(place === 1 ? 0.75 : 0.4);
      // een tegenstander wint voor de speler binnenkomt
      const firstIn = this.field.finishOrder[0];
      if (firstIn && firstIn !== pl && !this._winnerCalled) {
        this._winnerCalled = true;
        this.crowd.cheer(1);
      }
      this._place = place;
    }
    let html = '';
    const show = standingsWindow(rows.length, rows.indexOf(pl));
    rows.forEach((r, i) => {
      if (show && !show.includes(i)) return;
      const me = r === pl;
      const gap = me ? '' : `${r.progress >= pl.progress ? '+' : '−'}${Math.round(Math.abs(r.progress - pl.progress))} m`;
      html += `<div class="st-row${me ? ' me' : ''}"><b>${i + 1}</b><span>${me ? 'YOU' : r.name}</span><i>${gap}</i></div>`;
    });
    if (html !== this._standHtml) {
      this._standHtml = html;
      this.hud.standings.innerHTML = html;
    }
  }

  finish() {
    this.frozen = true;
    this.hud.root.classList.add('hidden');
    this.hud.toast.classList.add('hidden');
    this.hud.corner.classList.add('hidden');
    const pl = this.player;
    const place = this.finalPlace;
    this.rideAudio.update(0, { speed: 0, muted: true });
    const total = pl.lapTimes.reduce((a, b) => a + b, 0);
    const bestTime = Number(localStorage.getItem(BEST_TIME_KEY + this.recKey) || 0);
    const newBest = !bestTime || total < bestTime;
    if (newBest) localStorage.setItem(BEST_TIME_KEY + this.recKey, String(total));
    this.cb.onGameOver({
      cx: true,
      snow: this.snow,
      finished: true,
      place,
      field: this.field.bots.length + 1,
      laps: LAPS,
      time: total,
      lapTimes: pl.lapTimes,
      bestLap: this.bestLap,
      bestTime: newBest ? total : bestTime,
      newBest,
      footDowns: pl.footDowns,
      crashes: pl.crashes,
      maxSpeed: pl.maxSpeed * 3.6,
      avgPower: pl.rideTime > 0 ? pl.energy / pl.rideTime : 0,
    });
  }

  render() {
    this.atmo.render(this.camera);
  }

  resize(aspect) {
    this.camera.aspect = aspect;
    this.camera.updateProjectionMatrix();
    this.post.resize();
    this.snowfall?.resize();
    this.atmo.rainfall?.resize();
    this.miniMap?.resize();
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
    this.crowd.dispose();
    this.miniMap?.dispose();
    this.rideAudio.dispose();
    this.atmo.dispose();
  }
}
