// De race zelf. Besturing met WASD of IJKL: W/I harder trappen, S/K zachter
// (op 0 W vasthouden = remmen), A/J en D/L sturen over de weg. Spatie =
// springen. Vermogen en stamina: zie physics.js.
import * as THREE from 'three';
import { ZONES } from './world.js';
import { Environment, pickAmbiance } from './environment.js';
import { riderSpec, RiderEngine, stepSpeed, jumpVy, powerFor, TARGET_RATE, TARGET_RATE_DOWN, TARGET_TAP } from './physics.js';
import { Terrain } from './terrain.js';
import { RNG } from './rng.js';
import { buildRig } from './models.js';
import { PU_DEFS } from './powerups.js';
import { DustFX } from './fx.js';
import { Peloton, poseRider, ROLL_SPEED } from './peloton.js';
import { sfx } from './audio.js';

const GRAVITY = 22;
const PEDAL_STROKE = 0.28; // s per halve crankomwenteling bij referentiesnelheid
const REF_SPEED = 14; // m/s (~50 km/u): referentie voor cadans en FOV
const JUMP_BUFFER = 0.18; // s dat een te vroege spatie onthouden wordt
const BRAKE_DECEL = 6.5; // m/s² — stevig, maar geen salto over het stuur
// Sturen: zijwaartse snelheid naar ±STEER_SPEED, bij lage snelheid minder.
// De renner mag net de berm in (tot halve wegbreedte + LANE_OUT; paaltjes
// staan op + 1.2); vanaf halve breedte − 0.1 remt de berm flink af. De
// wegbreedte varieert per zone (terrain.roadWidthAt).
const STEER_SPEED = 4.2;
const LANE_OUT = 0.2;
const VERGE_DRAG = 0.6; // 1/s snelheidsverlies in de berm
const RIDER_HW = 0.3; // halve breedte renner + fiets voor botsingen
const PU_REACH = 0.9; // zijwaartse marge om een power-up te pakken
// Toetsen → acties; WASD en IJKL zijn gelijkwaardig (links- of rechtshandig).
const KEYMAP = {
  KeyW: 'up', KeyI: 'up', KeyS: 'down', KeyK: 'down',
  KeyA: 'left', KeyJ: 'left', KeyD: 'right', KeyL: 'right',
};
const CAM_NAMES = ['Camera: SCHOUDER', 'Camera: ACHTER', 'Camera: IK'];
// Ik-camera (camMode 2). In koershouding hangen de ogen bijna recht boven de
// handen, dus vanuit het echte oog vallen stuur en voorwiel uit beeld. Daarom
// zit de camera FP_BACK achter en FP_UP boven het oog (rig-assen) en zijn romp
// en hoofd voor de camera onzichtbaar (eigen laag; de zon ziet die laag wel,
// dus de schaduw op de weg blijft heel). Armen, handen, stuur en voorwiel staan
// onderin beeld, de weg vooruit erboven (bovenarmen zitten vlak onder de
// camera en zijn ook weg). Kleiner near-vlak: de onderarmen zijn dichtbij.
const HIDE_LAYER = 1;
const FP_BACK = 0.5, FP_UP = 0.25; // m t.o.v. het oog
const FP_TILT = 0.45; // rad blik omlaag
const FP_FOV = 78;
const FP_NEAR = 0.05, NEAR = 0.3;
// Vloeiend: de blik draait naar de rijhouding toe (1/s), de positie volgt de
// renner gedempt (offset t.o.v. de rig, dus vooruit loopt hij niet achter) en
// het hoofd houdt de horizon half recht (FP_ROLL van het leunen).
const FP_ROT_RATE = 7, FP_POS_RATE = 14, FP_POS_RATE_CRASH = 4, FP_ROLL = 0.5;
// Power-ups (zie powerups.js). BOOST: 5 s lang BOOST_W extra vermogen zonder
// dat het stamina kost. FEATHER: 1.5×
// spronghoogte (hoogte ~ vy², dus vy × √1.5) gedurende 10 s, met vy-cap zodat
// je niet uit beeld springt. STAR: 10 s onkwetsbaar met aura. Activeren: F.
const BOOST_DUR = 5;
const BOOST_W = 400;
const FEATHER_DUR = 10;
const STAR_DUR = 10;
const MAX_HEARTS = 5;
const MILESTONE_PHRASES = ['Allez allez!', 'Chapeau!', 'Formidable!', 'Het peloton is gelost!', 'Vive le vélo!', 'Tête de la course!'];

const el = (id) => document.getElementById(id);

export class Race {
  constructor(renderer, char, bike, stage, cb) {
    this.renderer = renderer;
    this.char = char;
    this.bike = bike;
    this.stage = stage || null; // null = oneindig gegenereerd parcours
    this.kmFactor = stage ? stage.km / stage.length : 0;
    this.cb = cb;

    this.spec = riderSpec(char, bike);
    this.engine = new RiderEngine(this.spec);
    this.jumpMod = Math.min(1.45, bike.jump * char.jump);

    this.scene = new THREE.Scene();
    this.camera = new THREE.PerspectiveCamera(62, window.innerWidth / window.innerHeight, 0.3, 12000);

    // Seed + gescheiden RNG-streams: 0=ambiance, 1=decor, 2=course, 3=terrein.
    // runCounter-xor voorkomt identieke seeds bij snelle herstart; ?seed= geeft
    // een reproduceerbaar parcours.
    const params = new URLSearchParams(location.search);
    const q = Number(params.get('seed'));
    this.seed = (q || (Date.now() ^ ((Race.runCounter = (Race.runCounter | 0) + 1) * 0x9E3779B9))) >>> 0;
    // Debug: ?start=3000 begint de rit verderop in het parcours.
    this.startZ = Math.max(0, Number(params.get('start')) || 0);
    const rng = new RNG(this.seed);
    // Debug: ?amb=avond kiest een vaste ambiance (middag/ochtend/avond/grijs).
    this.ambiance = pickAmbiance(rng.fork(0));
    this.terrain = new Terrain(rng.fork(3), this.stage ? this.stage.profile : null);
    // Lucht, zon, nevel, parcours en nabewerking (environment.js).
    this.env = new Environment(renderer, this.scene, this.camera, rng, this.ambiance, this.terrain, this.stage);
    this.world = this.env.world;
    this.env.sun.shadow.camera.layers.enable(HIDE_LAYER);
    this.post = this.env.post;
    this.dust = new DustFX(this.scene);
    this.world.grass.setVisible(this.post.quality === 'hoog');
    this.rig = buildRig(char, bike);
    // Voertuig-conventie: eerst yaw (bocht), dan pitch (helling), dan roll
    // (leunen in de bocht) — elk in het frame van de vorige.
    this.rig.rotation.order = 'YXZ';
    this.scene.add(this.rig);
    // Eigen romp en hoofd op HIDE_LAYER: de ik-camera laat die laag weg, de
    // andere camera's en de zonneschaduw tonen ze gewoon.
    for (const part of this.rig.userData.fpHide ?? []) part.traverse((o) => o.layers.set(HIDE_LAYER));
    this.camera.layers.enable(HIDE_LAYER);
    // Computer-renners op de startlijn rond de speler (eigen RNG-stream 4).
    this.peloton = new Peloton(this.scene, this.terrain, this.world, rng.fork(4), this.stage, char, this.startZ);
    this.draft = 1;
    this.place = 0; // finishplek (0 = nog niet binnen)

    // Toestand
    this.phase = 'countdown';
    this.countdownT = 3.999;
    this.frozen = false;
    this.paused = false;
    this.time = 0;
    this.z = this.startZ;
    this.y = this.terrain.heightAt(this.z);
    this.vy = 0;
    this.grounded = true;
    // Rollende start: tijdens het aftellen rijdt iedereen al ~32 km/u.
    this.speed = ROLL_SPEED;
    this.engine.power = powerFor(this.spec, ROLL_SPEED);
    this.maxSpeed = 0;
    this.x = 0; // zijwaartse positie t.o.v. de wegas (+x = links)
    this.vx = 0;
    this.keys = new Set(); // ingedrukte besturingstoetsen (KEYMAP)
    this.braking = false;
    this.energy = 0; // J getrapt, voor het gemiddelde vermogen
    this.hearts = 3;
    this.jumpsCleared = 0;
    this.jumpBuf = 0;
    this.rideTime = 0;
    this.pedalPhase = 0;
    this.pedalTarget = 0;
    this.crashed = false;
    this.crashT = 0;
    this.invuln = 0;
    this.item = null; // opgeslagen power-up (id), activeren met ENTER
    this.boostT = 0;
    this.featherT = 0;
    this.starT = 0;
    this.aura = null; // lazy gebouwd bij eerste ster
    this._fxStr = '';
    this.onPave = false;
    this.shake = 0;
    this.nextMilestone = (Math.floor(this.z / 1000) + 1) * 1000;
    this.nextColCheck = this.z + 250; // eerstvolgende z waarop we op een col checken
    this.curZone = null;
    // Camerastandpunt (V): 0 = over de schouder, 1 = vlak achter/boven, 2 = ik.
    this.camMode = Math.min(2, Math.max(0, Number(localStorage.getItem('fiets.cam2')) || 0));
    this.best = Number(localStorage.getItem('fiets.best') || 0);

    this.camPos = new THREE.Vector3(
      2.4 + this.terrain.curveAt(this.z - 7.5),
      3.1 + this.terrain.heightAt(this.z - 7.5),
      this.z - 7.5
    );
    // Gehoiste vectors: geen per-frame allocaties in de hot loop.
    this._camTarget = new THREE.Vector3();
    this._look = new THREE.Vector3();
    this._eye = new THREE.Vector3();
    this._fpEuler = new THREE.Euler(0, 0, 0, 'YXZ');
    this._fpQ = new THREE.Quaternion();
    this._fpOff = new THREE.Vector3(); // gedempte camera-offset t.o.v. de rig
    this._fpSnap = true;
    this._vibT = 0;

    this.hud = {
      root: el('hud'), speed: el('speed-num'), dist: el('hud-dist'),
      hearts: el('hud-hearts'), best: el('hud-best'),
      draft: el('hud-draft'), standings: el('hud-standings'),
      power: el('power-num'), powerFill: el('power-fill'), powerFtp: el('power-ftp'),
      stamina: el('hud-stamina'), staminaFill: el('stamina-fill'),
      countdown: el('countdown'), toast: el('toast'), flash: el('flash'),
      item: el('hud-item'), itemIcon: el('item-icon'), itemFx: el('item-fx'),
    };
    this.hud.root.classList.remove('hidden');
    this.hud.best.textContent = this.best > 0 ? `Record: ${(this.best / 1000).toFixed(2)} km` : '';
    this.updateHearts();
    this.updateItemSlot();
    this.hud.itemFx.textContent = '';
    this._hudPw = this._hudSt = -1;
    this.toast('DÉPART LANCÉ — rollende start', 2400);

    this._onKey = (e) => this.onKey(e);
    window.addEventListener('keydown', this._onKey);
    // Vastgehouden toetsen bijhouden; blur als vangnet (keyup mist bij tab-wissel).
    this._onKeyUp = (e) => this.keys.delete(e.code);
    this._onBlur = () => this.keys.clear();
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
      this.world.grass.setVisible(q === 'hoog');
      this.toast(q === 'hoog' ? 'Beeld: HOOG' : 'Beeld: LAAG', 900);
      return;
    }
    if (e.code === 'KeyV') {
      this.camMode = (this.camMode + 1) % CAM_NAMES.length;
      localStorage.setItem('fiets.cam2', String(this.camMode));
      this.toast(CAM_NAMES[this.camMode], 900);
      return;
    }
    // Besturing: vasthouden telt in update(); een losse tik op harder/zachter
    // verzet het vermogen meteen een stapje. Mag óók tijdens countdown/pauze
    // al ingedrukt worden — de update-loop bewaakt wanneer het telt.
    const act = KEYMAP[e.code];
    if (act) {
      this.keys.add(e.code);
      if (this.phase === 'riding' && !this.paused) {
        if (act === 'up') this.engine.adjust(TARGET_TAP);
        else if (act === 'down') this.engine.adjust(-TARGET_TAP);
      }
      return;
    }
    // Spatie onthouden we kort (JUMP_BUFFER): wie net vóór de landing of het
    // einde van een val drukt, springt alsnog zodra het kan — anders voelt
    // springen traag omdat de druk stilletjes wegvalt.
    if (e.code === 'Space' && !this.paused && this.phase === 'riding' && (this.crashed || !this.grounded)) {
      this.jumpBuf = JUMP_BUFFER;
      return;
    }
    if (this.phase !== 'riding' || this.crashed || this.paused) return;

    if (e.code === 'KeyF') { this.useItem(); return; }
    if (e.code === 'Space') this.jump();
  }

  jump() {
    this.jumpBuf = 0;
    this.grounded = false;
    // Bergop werkt als schans; bergaf geen aftrek (obstakels blijven haalbaar).
    let vy = jumpVy(this.speed, this.terrain.slopeAt(this.z), this.jumpMod);
    // Veertje: 1.5× spronghoogte ⇒ vy × √1.5; cap houdt de renner in beeld.
    if (this.featherT > 0) vy = Math.min(13, vy * Math.sqrt(1.5));
    this.vy = vy;
    sfx.jump();
  }

  held(act) {
    for (const code of this.keys) if (KEYMAP[code] === act) return true;
    return false;
  }

  updateHearts() {
    // Hartjes-power-up kan boven de start-3 uitkomen (tot MAX_HEARTS).
    this.hud.hearts.textContent = '❤'.repeat(this.hearts) + '♡'.repeat(Math.max(0, 3 - this.hearts));
  }

  updateItemSlot() {
    const def = this.item ? PU_DEFS[this.item] : null;
    this.hud.itemIcon.textContent = def ? def.icon : '';
    this.hud.item.classList.toggle('full', !!def);
  }

  useItem() {
    if (!this.item) return;
    if (this.item === 'heart' && this.hearts >= MAX_HEARTS) {
      this.toast('LEVENS VOL !', 1100); // item niet verspillen
      return;
    }
    const id = this.item;
    this.item = null;
    this.updateItemSlot();
    if (id === 'mushroom') {
      this.boostT = BOOST_DUR;
      this.toast(`🍄 TURBO +${BOOST_W} W !`, 1300);
    } else if (id === 'feather') {
      this.featherT = FEATHER_DUR;
      this.toast('🪶 VEDERLICHT !', 1300);
    } else if (id === 'star') {
      this.starT = STAR_DUR;
      if (!this.aura) this.buildAura();
      this.aura.visible = true;
      this.toast('⭐ SUPERKRACHT !', 1300);
    } else if (id === 'heart') {
      this.hearts += 1;
      this.updateHearts();
      this.toast('❤️ +1 LEVEN !', 1300);
    }
    sfx.powerup();
  }

  // Ster-aura: twee additieve schillen (geel binnen, blauw buiten) om renner
  // en fiets; pulseert in update() als blauw/gele vlam.
  buildAura() {
    this.aura = new THREE.Group();
    const mk = (color, opacity, sx, sy, sz, side) => {
      const m = new THREE.Mesh(
        new THREE.SphereGeometry(1, 20, 14),
        new THREE.MeshBasicMaterial({ color, transparent: true, opacity, blending: THREE.AdditiveBlending, depthWrite: false, side })
      );
      m.scale.set(sx, sy, sz);
      this.aura.add(m);
      return m;
    };
    this.auraIn = mk(0xffd600, 0.3, 0.85, 1.05, 1.5, THREE.FrontSide);
    this.auraOut = mk(0x3d8bff, 0.24, 1.0, 1.22, 1.72, THREE.BackSide);
    this.aura.position.y = 0.95;
    this.rig.add(this.aura);
  }

  toast(text, ms = 1800) {
    const t = this.hud.toast;
    t.textContent = text;
    t.classList.remove('hidden');
    clearTimeout(this._toastTimer);
    this._toastTimer = setTimeout(() => t.classList.add('hidden'), ms);
  }

  crash() {
    this.crashed = true;
    this.crashT = 0;
    this.hearts -= 1;
    this.updateHearts();
    this.slide = this.speed * 0.35;
    this.speed = 0;
    this.vx = 0;
    this.shake = 1;
    sfx.crash();
    this.hud.flash.classList.add('on');
    setTimeout(() => this.hud.flash.classList.remove('on'), 350);
    this.toast(this.hearts > 0 ? 'CHUTE !' : 'CHUTE FINALE !', 1500);
  }

  update(dt) {
    if (this.frozen || this.paused) return;
    this.time += dt;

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
        if (this.stage) this.toast(`ÉTAPE : ${this.stage.name}`, 2600);
      }
      // Rollende start: in formatie mee met het peloton (peloton.js), de
      // koers gaat pas bij ALLEZ los. Na de overgang rijdt het blok hieronder.
      if (this.phase === 'countdown') {
        this.z += ROLL_SPEED * dt;
        this.y = this.terrain.heightAt(this.z);
        this.pedalTarget += (Math.PI / PEDAL_STROKE) * (0.55 + 0.65 * ROLL_SPEED / REF_SPEED) * dt;
      }
    }
    if (this.phase === 'riding') this.rideTime += dt; // incl. crash-tijd: straf telt mee

    // Power-up-timers lopen in echte rijtijd door (ook tijdens een crash).
    if (this.boostT > 0) this.boostT -= dt;
    if (this.featherT > 0) this.featherT -= dt;
    if (this.starT > 0) {
      this.starT -= dt;
      // Blauw/gele vlam: schillen pulseren in tegenfase, licht flakkerend.
      const p = this.time * 10;
      this.aura.scale.set(1 + Math.sin(p) * 0.07, 1 + Math.sin(p * 1.35) * 0.09, 1 + Math.cos(p * 0.9) * 0.07);
      this.auraIn.material.opacity = 0.3 + Math.sin(p) * 0.14;
      this.auraOut.material.opacity = 0.24 + Math.cos(p) * 0.12;
      // Laatste 1.5 s: knipperen als waarschuwing dat de superkracht afloopt.
      this.aura.visible = this.starT > 1.5 || Math.floor(this.time * 8) % 2 === 0;
      if (this.starT <= 0) this.aura.visible = false;
    }

    // Peloton eerst: dan klopt de finishvolgorde als de speler deze frame binnenkomt.
    this.peloton.update(dt, this, this.phase === 'riding');

    if (this.phase === 'riding' && !this.crashed) {
      // Vermogen: W/S verstellen het gekozen vermogen (de speler ziet alleen
      // wat er werkelijk getrapt wordt). Op 0 W nog steeds S = remmen; dan
      // freewheelt de renner en staan de benen stil.
      const down = this.held('down');
      if (this.held('up')) this.engine.adjust(TARGET_RATE * dt);
      if (down) this.engine.adjust(-TARGET_RATE_DOWN * dt);
      const braking = down && this.engine.target <= 0;
      if (braking && !this.braking && this.speed > 3) sfx.brake();
      this.braking = braking;
      // Uit de wind (draft van vorige frame): hogere staminadrempel.
      const pedalW = this.engine.step(dt, !braking, this.draft);
      this.energy += pedalW * dt;
      const P = pedalW + (this.boostT > 0 ? BOOST_W : 0);

      const zn = this.world.course.zoneAt(this.z);
      const slope = this.terrain.slopeAt(this.z);
      // In de lucht geen aandrijving en geen helling, alleen weerstand.
      // Achter een andere renner: minder luchtweerstand.
      this.draft = this.peloton.draftFor(this, this);
      // Kasseien (vorige frame bepaald): hogere rolweerstand, zie physics.js.
      this.speed = this.grounded
        ? stepSpeed(this.spec, P, this.speed, slope, dt, zn.fx.drag || 1, this.draft, this.onPave ? this.spec.paveRoll : 1)
        : stepSpeed(this.spec, 0, this.speed, 0, dt, zn.fx.drag || 1, this.draft);
      if (braking) this.speed = Math.max(0, this.speed - BRAKE_DECEL * dt);
      if (!braking && pedalW > 15 && this.speed > 0.5) {
        const cadence = 0.55 + 0.65 * Math.min(1.25, this.speed / REF_SPEED);
        this.pedalTarget += (Math.PI / PEDAL_STROKE) * cadence * dt;
      }

      // Sturen (+x = links). Bij lage snelheid stuur je minder snel opzij.
      const steer = (this.held('left') ? 1 : 0) - (this.held('right') ? 1 : 0);
      const vxMax = STEER_SPEED * Math.min(1, 0.35 + this.speed / 10);
      this.vx += (steer * vxMax - this.vx) * Math.min(1, dt * 8);
      this.x += this.vx * dt;
      const half = this.terrain.roadWidthAt(this.z) / 2;
      if (Math.abs(this.x) > half + LANE_OUT) {
        this.x = Math.sign(this.x) * (half + LANE_OUT);
        this.vx = 0;
      }
      if (Math.abs(this.x) > half - 0.1 && this.grounded) {
        this.speed -= this.speed * VERGE_DRAG * dt;
        this.shake = Math.max(this.shake, Math.min(0.15, this.speed * 0.012));
      }

      // Zone-check: toast bij binnenrijden van een speciale zone
      if (zn !== this.curZone) {
        this.curZone = zn;
        const zd = ZONES[zn.type];
        if (zd.toast) {
          this.toast(zd.toast);
          sfx.fanfare();
        }
      }
      // Kasseien: schudden en stof (de vertraging zit in de rolweerstand).
      if (this.onPave && this.grounded) {
        this.shake = Math.max(this.shake, Math.min(0.25, this.speed * 0.02));
        // stofspoor achter het achterwiel, meer naarmate je harder gaat
        const cx = this.terrain.curveAt(this.z - 0.5) + this.x;
        this.dust.trail(dt, 4 + this.speed * 0.8, cx, this.terrain.heightAt(this.z - 0.5), this.z - 0.5);
      }
      this.z += this.speed * dt;
      this.maxSpeed = Math.max(this.maxSpeed, this.speed);

      // Finishlijn van een etappe gehaald: plek in de uitslag.
      if (this.stage && this.z >= this.stage.length) {
        this.place = this.peloton.finishPlayer();
        sfx.fanfare();
        this.finish(true);
        return;
      }

      if (this.jumpBuf > 0) {
        this.jumpBuf -= dt;
        if (this.grounded) this.jump();
      }
      if (!this.grounded) {
        this.vy -= GRAVITY * dt;
        this.y += this.vy * dt;
        const h = this.terrain.heightAt(this.z);
        if (this.y <= h) {
          this.y = h;
          this.vy = 0;
          this.grounded = true;
          this.shake = Math.max(this.shake, 0.25);
          this.dust.burst(this.terrain.curveAt(this.z) + this.x, h, this.z);
          sfx.land();
        }
      } else {
        // Kleven aan de weg is correct: crest-launch kan fysisch niet (zie ontwerp)
        this.y = this.terrain.heightAt(this.z);
      }

      // Botsingen en kasseien
      this.onPave = false;
      for (const o of this.world.obstacles.active) {
        const dz = this.z - o.z;
        if (o.pave) {
          if (Math.abs(dz) < o.d / 2 && this.grounded) this.onPave = true;
        } else if (
          Math.abs(dz) < o.d / 2 + 0.45 && this.y - o.oy < o.h - 0.06 &&
          this.x + RIDER_HW > o.xa && this.x - RIDER_HW < o.xb &&
          this.invuln <= 0 && this.starT <= 0
        ) {
          this.crash();
          break;
        }
        if (!o.pave && !o.counted && dz > o.d / 2 + 0.6) {
          o.counted = true;
          this.jumpsCleared += 1;
        }
      }

      // Spring-hint bij de eerste power-up die je nadert: leg één keer per
      // rit uit hoe je hem pakt.
      if (!this._puHint) {
        for (const p of this.world.powerups.active) {
          if (p.z > this.z && p.z - this.z < 45) {
            this._puHint = true;
            this.toast('SPRING (spatie) om de power-up te pakken!', 2200);
            break;
          }
        }
      }
      // Power-up pakken: alleen al springend (drempel 0.65 m boven het wegdek,
      // de bubbel hangt op FLOAT_H=2.3) en met een leeg slot — anders blijft
      // de bubbel gewoon hangen.
      if (!this.item) {
        for (const p of this.world.powerups.active) {
          if (Math.abs(this.z - p.z) < 1.35 && Math.abs(this.x - p.x) < PU_REACH && this.y - p.oy > 0.65) {
            this.world.powerups.collect(p);
            this.item = p.id;
            this.updateItemSlot();
            const def = PU_DEFS[p.id];
            this.toast(`${def.icon} ${def.name} — druk F`, 1600);
            sfx.pickup();
            break;
          }
        }
      }

      // Mijlpalen (in etappe-modus in "echte" kilometers)
      if (this.z >= this.nextMilestone) {
        const km = Math.round(this.nextMilestone / 1000);
        const label = this.stage ? Math.round(this.nextMilestone * this.kmFactor) : km;
        this.toast(`${label} km — ${MILESTONE_PHRASES[km % MILESTONE_PHRASES.length]}`);
        sfx.fanfare();
        this.nextMilestone += 1000;
      }
      // Col-detectie: gemiddelde stijging over de komende 100 m. Cooldown
      // van 600 m zodat één lange klim niet blijft toasten.
      if (this.z >= this.nextColCheck) {
        const rise = (this.terrain.heightAt(this.z + 100) - this.terrain.heightAt(this.z)) / 100;
        if (rise > 0.045) {
          this.toast(`COL ! ${Math.round(rise * 100)}% — ALLEZ !`);
          sfx.fanfare();
          this.nextColCheck = this.z + 600;
        } else {
          this.nextColCheck = this.z + 40;
        }
      }
    }

    if (this.crashed) {
      this.crashT += dt;
      this.slide = Math.max(0, this.slide - 6 * dt);
      this.z += this.slide * dt;
      this.rig.rotation.x -= dt * 6.5;
      this.rig.rotation.z = Math.sin(this.crashT * 9) * 0.3;
      // Bounce relatief aan het wegdek
      this.y = this.terrain.heightAt(this.z) + Math.abs(Math.sin(this.crashT * 7)) * 0.35 * Math.max(0, 1 - this.crashT / 1.6);
      if (this.crashT >= 1.6) {
        this.rig.rotation.set(0, 0, 0);
        this.y = this.terrain.heightAt(this.z);
        this.vy = 0;
        this.grounded = true;
        this.crashed = false;
        if (this.hearts <= 0) {
          this.finish();
          return;
        }
        this.invuln = 2;
      }
    } else {
      // Rijhouding (yaw/pitch/leunen); grijpt bewust NIET tijdens de crash-tuimel.
      poseRider(this.rig, this.terrain, this, dt);
    }

    if (this.invuln > 0) {
      this.invuln -= dt;
      // Ster-aura overstemt de invuln-knipper: renner blijft zichtbaar.
      this.rig.visible = this.starT > 0 || Math.floor(this.time * 12) % 2 === 0;
      if (this.invuln <= 0) this.rig.visible = true;
    }

    // Animatie van benen, cranks en wielen
    this.pedalPhase += (this.pedalTarget - this.pedalPhase) * Math.min(1, dt * 9);
    const curveHere = this.terrain.curveAt(this.z);
    this.rig.position.set(curveHere + this.x, this.y, this.z);
    this.rig.userData.animate(dt, { phase: this.pedalPhase, speed: this.speed, steer: this.steerA ?? 0 });

    // Camera volgt met lichte vertraging en snelheids-FOV; volgt h(z) én de
    // bochtige wegas x(z) zodat je over toppen en door bochten blijft kijken.
    // Gehoiste vectors: geen allocaties.
    this.shake = Math.max(0, this.shake - dt * 2.2);
    const hHere = this.terrain.heightAt(this.z);
    const airLift = this.y - hHere;
    let lerpRate;
    const fp = this.camMode === 2;
    if (fp !== this._fpOn) this.setFirstPerson(fp);
    if (fp) {
      this.updateFirstPersonCam(dt);
    } else if (this.camMode === 1) {
      // Vlak achter en iets boven de renner; schuift grotendeels mee opzij.
      const zc = this.z - 3.4, zl = this.z + 6;
      this._camTarget.set(this.terrain.curveAt(zc) + this.x * 0.85, 2.0 + this.terrain.heightAt(zc) + airLift * 0.5, zc);
      this._look.set(this.terrain.curveAt(zl) + this.x * 0.7, 1.15 + this.terrain.heightAt(zl), zl);
      lerpRate = 7;
    } else {
      // Over de schouder: schuin achter de renner (links, iets boven
      // schouderhoogte), kijkt langs hem de weg op. Renner + fiets staan groot
      // rechts in beeld, de weg vooruit links/midden. Strak meebewegen: op deze
      // afstand valt elke achterstand meteen op.
      const zc = this.z - 2.1, zl = this.z + 8;
      this._camTarget.set(this.terrain.curveAt(zc) + this.x + 2.5, 1.85 + this.terrain.heightAt(zc) + airLift * 0.8, zc);
      this._look.set(this.terrain.curveAt(zl) + this.x - 0.6, 0.4 + this.terrain.heightAt(zl) + airLift * 0.6, zl);
      lerpRate = 16;
    }
    if (!fp) {
      this.camPos.lerp(this._camTarget, 1 - Math.exp(-dt * lerpRate));
      this.camera.position.copy(this.camPos);
      if (this.shake > 0) {
        this.camera.position.x += (Math.random() - 0.5) * this.shake * 0.35;
        this.camera.position.y += (Math.random() - 0.5) * this.shake * 0.35;
      }
      this.camera.lookAt(this._look);
    }
    // Ik-camera zit tussen de renners: alleen wie echt door je hoofd rijdt verdwijnt.
    this.peloton.hideNearCamera(this.camera.position, fp ? 1.1 : 2.2);
    // Ratio-cap: tijdens de turbo-boost mag de FOV extra open (snelheidsgevoel),
    // maar niet onbeperkt.
    this.camera.fov = (fp ? FP_FOV : 62) + Math.min(1.7, this.speed / REF_SPEED) * (fp ? 8 : 12);
    this.camera.updateProjectionMatrix();

    // Zon-frustum blijft gecentreerd op de speler, meedeinend met h(z) en x(z)
    this.env.followSun(curveHere, hHere, this.z);

    this.world.update(this.z, dt, this.time);
    this.post.tick(this.rawDt ?? dt);
    this.dust.update(dt);

    // HUD — in etappe-modus telt de teller in "echte" kilometers naar de finish
    this.hud.speed.textContent = String(Math.round(this.speed * 3.6));
    this.updatePowerHud();
    this._standT = (this._standT ?? 0) - dt;
    if (this._standT <= 0) {
      this._standT = 0.25;
      this.updateStandings();
    }
    this.hud.dist.textContent = this.stage
      ? `${(this.z * this.kmFactor).toFixed(1)} / ${this.stage.km} km`
      : this.z < 1000 ? `${Math.floor(this.z)} m` : `${(this.z / 1000).toFixed(2)} km`;
    // Actieve effecten met aftellende seconden naast het item-slot.
    let fx = '';
    if (this.boostT > 0) fx += `🍄 ${Math.ceil(this.boostT)}  `;
    if (this.featherT > 0) fx += `🪶 ${Math.ceil(this.featherT)}  `;
    if (this.starT > 0) fx += `⭐ ${Math.ceil(this.starT)}`;
    if (fx !== this._fxStr) {
      this._fxStr = fx;
      this.hud.itemFx.textContent = fx;
    }
  }

  // Ik-camera aan/uit: romp en hoofd weg uit beeld en een kleiner near-vlak. Bij
  // terugschakelen begint de volgcamera waar de ik-camera was (glijdt terug).
  setFirstPerson(on) {
    this._fpOn = on;
    this._fpSnap = true; // eerste frame: meteen op zijn plek, niet aanglijden
    if (on) this.camera.layers.disable(HIDE_LAYER);
    else {
      this.camera.layers.enable(HIDE_LAYER);
      this.camPos.copy(this.camera.position);
    }
    this.camera.near = on ? FP_NEAR : NEAR;
  }

  // Camera bij de ogen van de renner (zie FP_BACK). Richting = de rijhouding van de rig
  // (yaw door de bocht en het sturen, pitch met de helling, leunen in de
  // bocht) plus FP_TILT omlaag, vloeiend benaderd (FP_*_RATE). Op de kasseien
  // trilt het beeld, en tijdens een val tuimelt de blik mee maar gedempt (de
  // rig maakt hele salto's).
  updateFirstPersonCam(dt) {
    const rig = this.rig;
    const e = this._fpEuler;
    if (this.crashed) {
      const k = Math.min(1, this.crashT / 0.5);
      e.set(FP_TILT + 0.6 * k + Math.sin(this.crashT * 9) * 0.25, rig.rotation.y, rig.rotation.z * 1.5);
      // Ogen zakken naar het asfalt.
      this._eye.set(rig.position.x, rig.position.y + 1.45 - 1.1 * k, rig.position.z);
    } else {
      rig.updateMatrixWorld(true);
      const [ex, ey, ez] = rig.userData.eye;
      this._eye.set(ex, ey, ez);
      rig.userData.head.localToWorld(this._eye);
      // Oog → rig-ruimte, daar achteruit/omhoog, terug naar de wereld.
      rig.worldToLocal(this._eye);
      this._eye.y += FP_UP;
      this._eye.z -= FP_BACK;
      rig.localToWorld(this._eye);
      e.set(rig.rotation.x + FP_TILT, rig.rotation.y, rig.rotation.z * FP_ROLL);
    }
    // In rig-termen (kijkt naar +z, +x-rotatie = omlaag). Een camera kijkt
    // naar -z: q·Ry(π) = Ry(yaw+π)·Rx(−pitch)·Rz(−roll).
    e.y += Math.PI;
    e.x = -e.x;
    e.z = -e.z;
    this._fpQ.setFromEuler(e);
    this._eye.sub(rig.position);
    if (this._fpSnap) {
      this._fpSnap = false;
      this.camera.quaternion.copy(this._fpQ);
      this._fpOff.copy(this._eye);
    } else {
      this.camera.quaternion.slerp(this._fpQ, 1 - Math.exp(-dt * FP_ROT_RATE));
      // Tijdens een val en de eerste 0.6 s erna (invuln start op 2) trager:
      // zakken naar het asfalt en weer opstaan zonder ruk.
      const rate = this.crashed || this.invuln > 1.4 ? FP_POS_RATE_CRASH : FP_POS_RATE;
      this._fpOff.lerp(this._eye, 1 - Math.exp(-dt * rate));
    }
    this.camera.position.copy(rig.position).add(this._fpOff);
    // Trillen (kasseien, landing, val): vloeiende ruis uit een paar sinussen
    // in plaats van elk frame een willekeurige ruk.
    let amp = this.shake * 0.05;
    if (this.onPave && this.grounded) amp += 0.004 + this.speed * 0.0005;
    if (amp > 0) {
      const t = (this._vibT += dt);
      this.camera.position.x += amp * (Math.sin(t * 71) * 0.6 + Math.sin(t * 113 + 1.7) * 0.4);
      this.camera.position.y += amp * (Math.sin(t * 89 + 0.4) * 0.6 + Math.sin(t * 137 + 2.9) * 0.4);
    }
  }

  // Watts (werkelijk getrapt, incl. turbo) en stamina; alleen bij verandering
  // de DOM aanraken.
  updatePowerHud() {
    const w = Math.round(this.engine.power + (this.boostT > 0 ? BOOST_W : 0));
    if (w !== this._hudPw) {
      this._hudPw = w;
      this.hud.power.textContent = String(w);
      this.hud.powerFill.style.width = `${Math.min(100, (w / this.spec.maxPower) * 100)}%`;
      this.hud.powerFill.classList.toggle('over', this.engine.power > this.engine.threshold + 5);
    }
    // Het drempelstreepje schuift op uit de wind.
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
    const inDraft = this.draft < 0.92 && !this.crashed;
    if (inDraft !== this._hudDraft) {
      this._hudDraft = inDraft;
      this.hud.draft.classList.toggle('hidden', !inDraft);
    }
    const ex = this.engine.exhausted;
    if (ex !== this._hudEx) {
      this._hudEx = ex;
      this.hud.stamina.classList.toggle('exhausted', ex);
      if (ex && this.phase === 'riding') this.toast('LEEG ! RUSTIG TRAPPEN…', 1800);
    }
  }

  // Klassement rechtsboven: plek, naam en afstand tot de speler.
  updateStandings() {
    const rows = this.peloton.standings(this);
    let html = '';
    rows.forEach((r, i) => {
      const gap = r.isPlayer ? '' : `${r.z >= this.z ? '+' : '−'}${Math.round(Math.abs(r.z - this.z))} m`;
      html += `<div class="st-row${r.isPlayer ? ' me' : ''}"><b>${i + 1}</b><span>${r.name}</span><i>${gap}</i></div>`;
    });
    if (html !== this._standHtml) {
      this._standHtml = html;
      this.hud.standings.innerHTML = html;
    }
  }

  finish(won = false) {
    this.frozen = true;
    this.hud.root.classList.add('hidden');
    this.hud.toast.classList.add('hidden');
    const rows = this.peloton.standings(this);
    const place = won ? this.place : rows.findIndex((r) => r.isPlayer) + 1;
    const newBest = this.z > this.best;
    if (newBest) localStorage.setItem('fiets.best', String(Math.floor(this.z)));
    this.cb.onGameOver({
      dist: this.z,
      distLabel: this.stage
        ? `${(Math.min(this.z, this.stage.length) * this.kmFactor).toFixed(1)} / ${this.stage.km} km`
        : `${(this.z / 1000).toFixed(2)} km`,
      jumps: this.jumpsCleared,
      maxSpeed: this.maxSpeed * 3.6,
      avgPower: this.rideTime > 0 ? this.energy / this.rideTime : 0,
      best: Math.max(this.best, Math.floor(this.z)),
      newBest,
      seed: this.seed,
      won: won && place === 1,
      finished: won,
      place,
      field: rows.length,
      time: this.rideTime,
      stageName: this.stage ? this.stage.name : null,
    });
  }

  render() {
    this.env.render(this.camera);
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
    this.env.dispose();
  }
}
