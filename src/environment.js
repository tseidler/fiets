// De buitenwereld van een rit: fysische lucht, zon met schaduw, nevel, het
// parcours (World) en de nabewerking. Gedeeld door de race (game.js) en de
// achtergrond van het titelscherm (titleScene.js).
import * as THREE from 'three';
import { World, AMBIANCES } from './world.js';
import { SkyFx, PostFX } from './render.js';
import { dayState } from './dayCycle.js';
import { setCloudShadow, tickCloudShadow, sunlightAt } from './cloudShadow.js';
import { GlowLights } from './glowLights.js';
import { Rainfall, wet } from './rainfall.js';
import { farHaze } from './envModels.js';
import { disposeObject } from './models.js';
import { IS_MOBILE } from './touch.js';

export function pickWeighted(list, rng) {
  let total = 0;
  for (const it of list) total += it.weight;
  let roll = rng.next() * total;
  for (const it of list) {
    roll -= it.weight;
    if (roll <= 0) return it;
  }
  return list[list.length - 1];
}

// Kiest de ambiance: ?amb=avond (debug) of gewogen willekeurig.
export function pickAmbiance(rng) {
  const id = new URLSearchParams(location.search).get('amb');
  return AMBIANCES.find((a) => a.id === id) || pickWeighted(AMBIANCES, rng);
}

// Debug: ?tod=0.8 zet het licht vast op die voortgang van de rit (0..1).
const TOD = new URLSearchParams(location.search).has('tod') ? Number(new URLSearchParams(location.search).get('tod')) : null;

// Lucht, zon met schaduw, nevel en nabewerking: alles behalve het parcours.
// Gedeeld door Environment (de weg) en de veldrit (cx/cxWorld.js).
// Het licht staat niet stil: update() schuift de stand mee met de voortgang
// van de rit (dayCycle.js), laat wolkenschaduwen drijven en past de
// belichting aan zoals een oog dat doet.
// Lage zon: ze schijnt recht op alles wat rechtop staat (publiek, borden, je
// eigen armen) en nauwelijks op de grond, wat felle mensen boven een donkere
// baan geeft. Onder LOW_SUN graden wordt de zon daarom zwakker en het
// hemellicht sterker; opts.lowSun = hoe sterk (veldrit 1: overal publiek en
// borden; weg 0.3: de zonsondergang houdt daar zijn lange schaduwen).
const LOW_SUN = 26, LOW_SUN_FULL = 8;

export class Atmosphere {
  constructor(renderer, scene, camera, ambiance, opts = {}) {
    this.lowSun = opts.lowSun ?? 0.3;
    this.scene = scene;
    this.renderer = renderer;
    this.camera = camera;
    this.amb = ambiance;
    // Fysische lucht: levert de achtergrond, de omgevingsbelichting (IBL) en
    // de mistkleur. Het hemisfeerlicht is alleen nog een zachte bijvulling.
    this.skyFx = new SkyFx(renderer, scene);
    const st0 = dayState(ambiance, 0), st1 = dayState(ambiance, 1);
    // Mistkleur aan begin en eind van de rit; daartussen gemengd.
    this.horizon0 = this.skyFx.horizon(st0);
    this.horizon1 = this.skyFx.horizon(st1);
    this.hemi = new THREE.HemisphereLight();
    scene.add(this.hemi);
    this.sun = new THREE.DirectionalLight();
    this.sun.castShadow = true;
    const sm = IS_MOBILE ? 1024 : 4096; // telefoon: kleinere schaduwkaart
    this.sun.shadow.mapSize.set(sm, sm);
    this.sun.shadow.bias = -0.0002;
    this.sun.shadow.normalBias = 0.04;
    // Groot schaduwfrustum, naar voren geschoven (achter de camera hoeft
    // niets): scherpe schaduwen tot ~90 m vooruit. Lage zon = langere
    // schaduwen, dus nog iets ruimer.
    const half = Math.min(st0.sunPos[1], st1.sunPos[1]) < 30 ? 80 : 68;
    const sc = this.sun.shadow.camera;
    sc.left = -half;
    sc.right = half;
    sc.top = half;
    sc.bottom = -half;
    sc.near = 1;
    sc.far = 400;
    scene.add(this.sun, this.sun.target);
    this.sunOff = [0, 160, 0];
    // Lucht i.p.v. effen achtergrond; atmosferische nevel in de horizonkleur
    // (lineair, HDR — wordt samen met de lucht getonemapt).
    scene.background = null;
    scene.fog = new THREE.FogExp2(0xffffff, st0.haze);
    scene.environmentIntensity = 0.75;
    this.post = new PostFX(renderer, scene, camera);
    this.glow = new GlowLights(scene, this.post.quality === 'hoog');
    this.cloudTint = new THREE.Color(); // voor de wolken-sprites (world.js)
    // Regen (ambiance met rain): strepen rond de camera en een nat wegdek.
    this.rain = ambiance.rain ?? 0; // 0..1, neemt af naar het eind van de rit
    this.rainfall = ambiance.rain ? new Rainfall(scene) : null;
    wet.value = ambiance.rain ? 1 : 0;
    this.time = 0;
    this.exposure = 1;
    this.p = -1;
    this.bakedP = -1;
    this.setProgress(0);
    scene.environment = this.skyFx.envTex;
  }

  // Stand van het licht op voortgang p (0 = start, 1 = finish). Goedkoop
  // (alleen uniforms); de omgevingsbelichting wordt pas opnieuw gebakken na
  // een merkbare verschuiving.
  setProgress(p) {
    p = Math.min(1, Math.max(0, p));
    if (Math.abs(p - this.p) < 0.002) return;
    this.p = p;
    const st = this.state = dayState(this.amb, p);
    this.skyFx.apply(st);
    this.hemi.color.setRGB(...st.hemiSky, THREE.SRGBColorSpace);
    this.hemi.groundColor.setRGB(...st.hemiGnd, THREE.SRGBColorSpace);
    const el = Math.atan2(st.sunPos[1], Math.hypot(st.sunPos[0], st.sunPos[2])) * 57.3;
    const low = Math.min(1, Math.max(0, (LOW_SUN - el) / (LOW_SUN - LOW_SUN_FULL))) * this.lowSun;
    this.hemi.intensity = st.hemiI * 0.35 * (1 + 0.9 * low);
    this.sun.color.setRGB(...st.sun, THREE.SRGBColorSpace);
    this.sun.intensity = st.sunI * 1.15 * (1 - 0.38 * low);
    this.scene.environmentIntensity = 0.75 * (1 + 0.35 * low);
    // Zon ver weg in de richting van de lucht-zon: schaduwen kloppen met de
    // zonneschijf aan de hemel.
    this.skyFx.sunDir.toArray(this.sunOff);
    for (let i = 0; i < 3; i++) this.sunOff[i] *= 160;
    this.scene.fog.color.copy(this.horizon0).lerp(this.horizon1, p);
    this.scene.fog.density = st.haze;
    farHaze.value = st.haze * 0.09; // verre bergen: dunnere luchtperspectief-nevel
    this.post.setGrade(st);
    // gloeilichten hooguit ~70% van het zonlicht: niemand raakt overbelicht
    setCloudShadow(st.cloudShade, this.skyFx.sunDir, st.sunI * 0.8);
    this.cloudTint.setRGB(...st.cloudTint, THREE.SRGBColorSpace);
    if (Math.abs(p - this.bakedP) >= (IS_MOBILE ? 0.25 : 0.08)) {
      this.bakedP = p;
      this.skyFx.bake();
    }
  }

  // Elke frame: voortgang van de rit, drijvende wolkenschaduw en de
  // belichting. Het 'oog' went aan wat de camera ziet: in de wolkenschaduw
  // gaat de belichting iets omhoog, recht tegen de zon in omlaag.
  update(dt, p) {
    this.setProgress(TOD ?? p);
    tickCloudShadow(dt);
    if (this.rainfall) {
      this.time += dt;
      this.rain = this.amb.rain * (1 - 0.55 * this.p); // de bui trekt weg; de weg blijft nat
      this.rainfall.update(this.time, this.camera.position, this.rain);
    }
    const cam = this.camera, e = cam.matrixWorld.elements;
    const sunny = sunlightAt(cam.position.x, cam.position.y, cam.position.z);
    const d = this.skyFx.sunDir;
    const facing = -(e[8] * d.x + e[9] * d.y + e[10] * d.z); // camera kijkt langs -z
    const glare = Math.min(1, Math.max(0, (facing - 0.72) / 0.26));
    const target = (1.07 - 0.09 * sunny) * (1 - 0.1 * glare);
    this.exposure += (target - this.exposure) * (1 - Math.exp(-dt / 1.3));
    this.renderer.toneMappingExposure = this.exposure;
  }

  // Zon-frustum gecentreerd rond (x, h, z): het punt waar de schaduwen scherp
  // moeten zijn (iets vóór de renner).
  centerSun(x, h, z) {
    this.sun.target.position.set(x, h, z);
    this.sun.position.set(x + this.sunOff[0], h + this.sunOff[1], z + this.sunOff[2]);
  }

  // Kwaliteitstoets: de gloeilichten doen alleen op 'hoog' mee.
  qualityChanged() {
    this.glow.setEnabled(this.post.quality === 'hoog');
  }

  render(camera) {
    // Lucht-kubus rond de camera: de hemel staat altijd "oneindig" ver weg.
    this.skyFx.sky.position.copy(camera.position);
    this.post.setSun(camera, this.skyFx.sunDir);
    this.post.render();
  }

  dispose() {
    this.sun.dispose(); // ruimt de shadow-rendertarget deterministisch op
    this.post.dispose();
    this.skyFx.dispose();
    setCloudShadow(0); // de showroom heeft geen wolken
    wet.value = 0;
    this.renderer.toneMappingExposure = 1;
    disposeObject(this.scene);
  }
}

export class Environment {
  constructor(renderer, scene, camera, rng, ambiance, terrain, stage) {
    this.scene = scene;
    this.terrain = terrain;
    this.atmo = new Atmosphere(renderer, scene, camera, ambiance);
    this.sun = this.atmo.sun;
    this.post = this.atmo.post;
    this.world = new World(scene, rng, ambiance, terrain, stage);
    this.world.grass.setVisible(this.post.quality === 'hoog');
  }

  // Zon-frustum gecentreerd op (x, h) en iets vóór z, meedeinend met de weg.
  followSun(x, h, z) {
    this.atmo.centerSun(x, h, z + 22);
  }

  // Licht van de rit op voortgang p (0..1) + gloeilichten bij de fakkels.
  update(dt, time, p, focus) {
    this.atmo.update(dt, p);
    this.world.setCloudTint(this.atmo.cloudTint);
    this.atmo.glow.update(dt, time, focus, (out) => this.world.glowEmitters(out));
  }

  render(camera) {
    this.atmo.render(camera);
  }

  dispose() {
    this.world.dispose(); // gepoolde obstakels staan buiten de scene
    this.atmo.dispose();
  }
}
