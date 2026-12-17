// De buitenwereld van een rit: fysische lucht, zon met schaduw, nevel, het
// parcours (World) en de nabewerking. Gedeeld door de race (game.js) en de
// achtergrond van het titelscherm (titleScene.js).
import * as THREE from 'three';
import { World, AMBIANCES } from './world.js';
import { buildSky, PostFX } from './render.js';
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

// Lucht, zon met schaduw, nevel en nabewerking: alles behalve het parcours.
// Gedeeld door Environment (de weg) en de veldrit (cx/cxWorld.js).
export class Atmosphere {
  constructor(renderer, scene, camera, ambiance) {
    this.scene = scene;
    const amb = ambiance;
    // Fysische lucht: levert de achtergrond, de omgevingsbelichting (IBL) en
    // de mistkleur. Het hemisfeerlicht is nu alleen nog een zachte bijvulling.
    this.skyFx = buildSky(renderer, scene, amb);
    scene.environment = this.skyFx.envTex;
    scene.environmentIntensity = 0.75;
    scene.add(new THREE.HemisphereLight(amb.hemiSky, amb.hemiGnd, amb.hemiI * 0.35));
    this.sun = new THREE.DirectionalLight(amb.sun, amb.sunI * 1.15);
    this.sun.castShadow = true;
    const sm = IS_MOBILE ? 1024 : 4096; // telefoon: kleinere schaduwkaart
    this.sun.shadow.mapSize.set(sm, sm);
    this.sun.shadow.bias = -0.0002;
    this.sun.shadow.normalBias = 0.04;
    // Groot schaduwfrustum, naar voren geschoven (achter de camera hoeft
    // niets): scherpe schaduwen tot ~90 m vooruit. Lage zon = langere
    // schaduwen, dus nog iets ruimer.
    const half = amb.sunPos[1] < 30 ? 80 : 68;
    const sc = this.sun.shadow.camera;
    sc.left = -half;
    sc.right = half;
    sc.top = half;
    sc.bottom = -half;
    sc.near = 1;
    sc.far = 400;
    scene.add(this.sun, this.sun.target);
    // Zon ver weg in de richting van de lucht-zon: schaduwen kloppen met de
    // zonneschijf aan de hemel.
    this.sunOff = this.skyFx.sunDir.clone().multiplyScalar(160).toArray();
    // Lucht i.p.v. effen achtergrond; atmosferische nevel in de horizonkleur
    // (lineair, HDR — wordt samen met de lucht getonemapt).
    scene.background = null;
    scene.fog = new THREE.FogExp2(this.skyFx.horizon, amb.haze);
    farHaze.value = amb.haze * 0.09; // verre bergen: dunnere luchtperspectief-nevel
    this.post = new PostFX(renderer, scene, camera, this.skyFx.grade);
  }

  // Zon-frustum gecentreerd rond (x, h, z): het punt waar de schaduwen scherp
  // moeten zijn (iets vóór de renner).
  centerSun(x, h, z) {
    this.sun.target.position.set(x, h, z);
    this.sun.position.set(x + this.sunOff[0], h + this.sunOff[1], z + this.sunOff[2]);
  }

  render(camera) {
    // Lucht-kubus rond de camera: de hemel staat altijd "oneindig" ver weg.
    this.skyFx.sky.position.copy(camera.position);
    this.post.render();
  }

  dispose() {
    this.sun.dispose(); // ruimt de shadow-rendertarget deterministisch op
    this.post.dispose();
    this.skyFx.envTex.dispose();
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

  render(camera) {
    this.atmo.render(camera);
  }

  dispose() {
    this.world.dispose(); // gepoolde obstakels staan buiten de scene
    this.atmo.dispose();
  }
}
