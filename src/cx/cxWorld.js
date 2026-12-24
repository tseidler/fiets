// De wereld rond het veldritparcours (track.js): terrein dat de baan en de
// zandkuil volgt, de baan zelf als uitgereden strook in de grondshader, linten
// met paaltjes, doekhekken met publiek in de kuil en bij start/finish, een
// dennenbos, de brug en de finishboog.
//
// Terrein: raster van CELL m. Hoogte = inverse-afstandsweging van de
// baanhoogtes (zonder de brugopritten), vlak gelegd onder de baan zelf. Zo
// volgt de grond de GPS-hoogtes van de ronde en wordt de kuil vanzelf een kom.
import * as THREE from 'three';
import { cloudShadowHook } from '../cloudShadow.js';
import { tex } from '../groundMaterial.js';
import { decorTemplates, windUniforms, mergeStatic } from '../envModels.js';
import { buildModelBike } from '../bikeModels.js';
import { BIKES } from '../data.js';
import { PIT, PLANK_H } from './track.js';
import { makeFoodTrailer, makeInflatable, makeLedArch, makeGazebo, makeFeatherFlag, makeBikeStand, makeWasher } from './cxProps.js';

const CELL = 1.5; // m rasterafstand van het terrein
const MARGIN = 80; // m terrein rond de baan
const IDW_R = 45; // m invloedstraal van de baanhoogtes
const TAPE_Y0 = 0.72, TAPE_Y1 = 0.8; // m lint boven de grond
const BANNER_Y0 = 0.05, BANNER_Y1 = 1.0; // m doekhek
const LANE_SKIP = 25; // m: monsters dichterbij langs de ronde zijn dezelfde baan
const TREE_SPACING = 9;
const TREE_TILE = 60; // m tegels voor bomen (zichtbaarheid op afstand)
const TREE_VIEW = 170; // m: verdere tegels uit
// Publiek: voorste rij echte toeschouwers (tegels, op afstand uit), daarachter
// rijen lichte figuren (één InstancedMesh per onderdeel, ~70 driehoeken).
const FAN_TILE = 50, FAN_VIEW = 95;
const NEAR_VIEW = 45; // m: tegels dichterbij krijgen echte toeschouwers in alle rijen
const FRONT_STEP = 1.0; // m tussen toeschouwers in de voorste rij
const CROWD_STEP = 1.0; // m tussen figuren in de rijen erachter
const ROW_GAP = 0.7; // m tussen rijen
const ROWS = 3, ROWS_ZONE = 7; // rijen achter de voorste rij (zones: kuil, start, brug)
// Jassen in de winter: vooral donker, af en toe fel.
const JACKETS = [0x1f2430, 0x2b2f3a, 0x33363d, 0x1d3557, 0x3a3f4b, 0x4a4e57, 0x5b2a2a, 0x23395d, 0x2f4f3a,
  0x6b6f78, 0xc0392b, 0xe67e22, 0xf1c40f, 0x2e86de, 0x27ae60, 0xffffff, 0x8e44ad, 0xd35400];
const SKINS = [0xf1c27d, 0xe0ac69, 0xc68642, 0x8d5524, 0xffdbac];
// Verzonnen sponsors op de doekhekken (geen echte merken).
const BANNER_TEXTS = ['FIETS!', 'DE KUIL', 'FRITUUR JOS', 'ALLEZ ALLEZ', 'ZONHOVEN', 'VELO-PLUS', 'TOUR DE TERRY', 'BAKKERIJ MIA'];

const smoothstep = (a, b, x) => {
  const t = Math.min(1, Math.max(0, (x - a) / (b - a)));
  return t * t * (3 - 2 * t);
};

// Eenvoudige deterministische ruis (zelfde wereld elke rit).
function makeRand(seed) {
  let a = seed >>> 0;
  return () => {
    a = (a + 0x6d2b79f5) >>> 0;
    let t = a;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

// Ruimtelijk raster over de baanmonsters.
class TrackIndex {
  constructor(track, cell, filter = () => true) {
    this.cell = cell;
    this.map = new Map();
    for (let k = 0; k < track.N; k++) {
      if (!filter(k)) continue;
      const key = this.key(Math.floor(track.X[k] / cell), Math.floor(track.Z[k] / cell));
      let l = this.map.get(key);
      if (!l) this.map.set(key, (l = []));
      l.push(k);
    }
  }

  key(i, j) {
    return i * 100003 + j;
  }

  // Alle monsters in de cellen binnen straal r rond (x, z).
  each(x, z, r, fn) {
    const c = this.cell;
    const i0 = Math.floor((x - r) / c), i1 = Math.floor((x + r) / c);
    const j0 = Math.floor((z - r) / c), j1 = Math.floor((z + r) / c);
    for (let i = i0; i <= i1; i++) {
      for (let j = j0; j <= j1; j++) {
        const l = this.map.get(this.key(i, j));
        if (l) for (const k of l) fn(k);
      }
    }
  }
}

// Grond: gras zoals het gewone maaiveld (groundMaterial.js), met maskers als
// vertex-attributen: aTrack (uitgereden baan: aarde), aSand (de kuil), aAsph
// (asfalt rond start/finish) en aLat (m zijwaarts van de baanas, voor de
// bandensporen). Het zandprofiel (kluiten en sporen) zit alleen in de
// belichting (bump op de normaal): je voelt het niet en de camera blijft rustig.
function cxGroundMaterial(snow = false) {
  const mat = new THREE.MeshStandardMaterial({
    map: tex('gras_albedo.jpg', true, 2),
    normalMap: tex('gras_normal.png', false, 2),
    roughnessMap: tex('gras_rough.jpg', false, 2),
    normalScale: new THREE.Vector2(0.8, 0.8),
    roughness: 1,
  });
  const uni = {
    tDry: { value: tex('gras_droog_albedo.jpg', true) },
    tDirt: { value: tex('aarde_albedo.jpg', true) },
    tAsph: { value: tex('asfalt_albedo.jpg', true) },
    tMacro: { value: tex('blad_ruis_albedo.jpg', false) },
    uSnow: { value: snow ? 1 : 0 },
  };
  mat.onBeforeCompile = (sh) => {
    cloudShadowHook(sh);
    Object.assign(sh.uniforms, uni);
    sh.vertexShader = sh.vertexShader
      .replace('#include <common>', `#include <common>
        attribute float aTrack; attribute float aSand; attribute float aAsph; attribute float aLat;
        varying float vTrack; varying float vSand; varying float vAsph; varying float vLat; varying vec3 vGWP;
        varying float vUpN;`)
      .replace('#include <worldpos_vertex>', `#include <worldpos_vertex>
        vGWP = (modelMatrix * vec4(transformed, 1.0)).xyz;
        vUpN = normalize(objectNormal).y;
        vTrack = aTrack; vSand = aSand; vAsph = aAsph; vLat = aLat;`);
    sh.fragmentShader = sh.fragmentShader
      .replace('#include <common>', `#include <common>
        varying float vTrack; varying float vSand; varying float vAsph; varying float vLat; varying vec3 vGWP;
        varying float vUpN;
        uniform sampler2D tDry, tDirt, tAsph, tMacro;
        uniform float uSnow;
        // zelfde als perturbNormalArb van three (bumpmap), voor een berekende hoogte
        vec3 cxBump(vec3 surf_pos, vec3 surf_norm, vec2 dHdxy, float faceDirection) {
          vec3 vSigmaX = normalize(dFdx(surf_pos.xyz));
          vec3 vSigmaY = normalize(dFdy(surf_pos.xyz));
          vec3 R1 = cross(vSigmaY, surf_norm);
          vec3 R2 = cross(surf_norm, vSigmaX);
          float fDet = dot(vSigmaX, R1) * faceDirection;
          vec3 vGrad = sign(fDet) * (dHdxy.x * R1 + dHdxy.y * R2);
          return normalize(abs(fDet) * surf_norm - vGrad);
        }`)
      .replace('#include <map_fragment>', `
        vec4 gA = texture2D(map, vMapUv);
        vec4 gB = texture2D(tDry, vGWP.xz / 4.6);
        vec3 dirt = texture2D(tDirt, vGWP.xz / 2.6).rgb;
        float mBig = texture2D(tMacro, vGWP.xz / 260.0).r;
        float mMid = texture2D(tMacro, vGWP.xz / 47.0 + 0.37).r;
        float mFine = texture2D(tMacro, vGWP.xz / 6.0 + 0.11).r;
        float dry = smoothstep(0.42, 0.78, mBig * 0.75 + mMid * 0.35);
        vec3 col = mix(gA.rgb, gB.rgb, dry * 0.85);
        // uitgereden baan: modderige aarde, rafelige randen in het gras
        float tr = smoothstep(0.15, 0.85, vTrack + (mFine - 0.5) * 0.6);
        col = mix(col, dirt * vec3(0.78, 0.68, 0.58), tr);
        // zand: lichte aarde met rimpels, op de baan donkerder en vochtiger
        float lum = dot(dirt, vec3(0.333));
        float ripple = 0.92 + 0.08 * sin(vGWP.x * 2.3 + vGWP.z * 1.7 + mMid * 9.0);
        vec3 sand = vec3(0.86, 0.73, 0.52) * (0.62 + 0.75 * lum) * ripple;
        sand = mix(sand, sand * vec3(0.78, 0.74, 0.7), tr * 0.6);
        float sd = smoothstep(0.2, 0.8, vSand + (mMid - 0.5) * 0.5);
        // Zandprofiel: kluiten overal in het zand, op de baan diepe
        // bandensporen langs de rijrichting (licht slingerend).
        float clump = texture2D(tMacro, vGWP.xz / 0.9).r * 0.6 + texture2D(tMacro, vGWP.xz / 0.33 + 0.5).r * 0.4;
        float wob = (texture2D(tMacro, vGWP.xz / 11.0).r - 0.5) * 0.9;
        float ruts = 0.0;
        for (int i = 0; i < 5; i++) {
          float c = -1.6 + float(i) * 0.8 + wob * (0.6 + 0.2 * float(i));
          ruts += exp(-pow((vLat - c) / 0.16, 2.0));
        }
        ruts = min(ruts, 1.0) * tr;
        float cxH = sd * (clump * (1.0 - 0.5 * tr) - ruts * 0.9);
        col = mix(col, sand, sd);
        col *= 1.0 - sd * (ruts * 0.22 + (0.5 - clump) * 0.18);
        // asfalt rond start/finish
        float asp = smoothstep(0.2, 0.8, vAsph);
        vec3 asphCol = texture2D(tAsph, vGWP.xz / 4.0).rgb * (0.85 + 0.25 * mMid);
        col = mix(col, asphCol, asp);
        col *= 0.88 + 0.24 * mBig;
        // Sneeuw: dicht pak naast de baan (dunner op steile wanden), op de
        // baan uitgereden modder met grijze slurrie in de sporen, asfalt nat.
        float snowN = 0.0;
        if (uSnow > 0.5) {
          float level = smoothstep(0.55, 0.85, vUpN); // ('flat' is gereserveerd in GLSL)
          float off = (1.0 - tr) * (1.0 - asp);
          snowN = off * mix(0.55, 1.0, level) * smoothstep(0.15, 0.45, 0.55 * mMid + 0.45 * mFine + 0.35);
          vec3 snowCol = vec3(0.9, 0.93, 0.97) * (0.92 + 0.1 * mFine);
          col = mix(col, snowCol, snowN);
          float slush = tr * (1.0 - asp) * (0.25 + 0.5 * clump) * (0.6 + 0.4 * ruts);
          col = mix(col, vec3(0.5, 0.48, 0.47), slush * 0.7);
          col *= 1.0 - asp * 0.25; // nat asfalt: donkerder
          // sneeuwranden langs de baan
          float edge = smoothstep(0.05, 0.35, tr) * smoothstep(0.95, 0.6, tr) * (1.0 - asp);
          col = mix(col, snowCol * 0.95, edge * 0.55);
        }
        // Regen: alles donkerder, de uitgereden baan wordt glimmende modder
        // met plassen in de laagtes (het zand zuigt het water op).
        float cxPud = 0.0;
        if (uWet > 0.0) {
          float mud = tr * (1.0 - asp) * (1.0 - sd);
          cxPud = uWet * smoothstep(0.5, 0.64, mMid * 0.55 + mFine * 0.5 + 0.1 * tr + 0.08 * asp) * (1.0 - sd) * mix(0.35, 1.0, max(tr, asp));
          col *= 1.0 - uWet * (0.08 + 0.2 * mud + 0.1 * sd + 0.12 * cxPud);
        }
        diffuseColor.rgb *= col;`)
      .replace('#include <normal_fragment_maps>', `#include <normal_fragment_maps>
        normal = cxBump(-vViewPosition, normal, vec2(dFdx(cxH), dFdy(cxH)) * 0.9, faceDirection);
        normal = normalize(mix(normal, nonPerturbedNormal, cxPud * 0.92));`)
      .replace('#include <roughnessmap_fragment>', `#include <roughnessmap_fragment>
        roughnessFactor = mix(roughnessFactor, 0.95, sd);
        roughnessFactor = mix(roughnessFactor, 0.8, smoothstep(0.2, 0.8, vAsph));
        if (uSnow > 0.5) {
          roughnessFactor = mix(roughnessFactor, 0.62, snowN);
          roughnessFactor = mix(roughnessFactor, 0.35, smoothstep(0.2, 0.8, vAsph)); // nat
        }
        roughnessFactor = mix(roughnessFactor, 0.5, uWet * tr * (1.0 - sd) * 0.8); // natte modder
        roughnessFactor = mix(roughnessFactor, 0.05, cxPud);`);
  };
  mat.customProgramCacheKey = () => 'cx-ground';
  return mat;
}

// Canvas-texturen: lint (rood-wit) en doekhek (oranje/rood met sponsors).
function tapeTexture() {
  const c = document.createElement('canvas');
  c.width = 64;
  c.height = 8;
  const g = c.getContext('2d');
  g.fillStyle = '#f4f4f4';
  g.fillRect(0, 0, 64, 8);
  g.fillStyle = '#d4202a';
  g.fillRect(0, 0, 32, 8);
  const t = new THREE.CanvasTexture(c);
  t.wrapS = THREE.RepeatWrapping;
  t.colorSpace = THREE.SRGBColorSpace;
  return t;
}

function bannerTexture() {
  const c = document.createElement('canvas');
  c.width = 2048;
  c.height = 128;
  const g = c.getContext('2d');
  const n = 4;
  for (let i = 0; i < n; i++) {
    g.fillStyle = i % 2 ? '#d81e2c' : '#f26a1b';
    g.fillRect((i * c.width) / n, 0, c.width / n, c.height);
    g.fillStyle = '#ffffff';
    g.textAlign = 'center';
    g.textBaseline = 'middle';
    // tekst passend in zijn vak (lange namen kleiner)
    const text = BANNER_TEXTS[i % BANNER_TEXTS.length];
    let size = 70;
    g.font = `bold ${size}px Arial Black, Arial, sans-serif`;
    const maxW = (c.width / n) * 0.86;
    const tw = g.measureText(text).width;
    if (tw > maxW) {
      size = Math.floor(size * maxW / tw);
      g.font = `bold ${size}px Arial Black, Arial, sans-serif`;
    }
    g.fillText(text, ((i + 0.5) * c.width) / n, c.height / 2 + 4);
  }
  const t = new THREE.CanvasTexture(c);
  t.wrapS = THREE.RepeatWrapping;
  t.colorSpace = THREE.SRGBColorSpace;
  t.anisotropy = 8;
  return t;
}

// Instancing van decor-templates (gedeelde geometrie en materialen): per mesh
// van het template één InstancedMesh. placements: [{tpl, matrix}].
function instance(placements, { shadow = true, mat = (m) => m } = {}) {
  const g = new THREE.Group();
  const byTpl = new Map();
  for (const p of placements) {
    if (!byTpl.has(p.tpl)) byTpl.set(p.tpl, []);
    byTpl.get(p.tpl).push(p.matrix);
  }
  const m = new THREE.Matrix4();
  for (const [tpl, mats] of byTpl) {
    tpl.updateMatrixWorld(true);
    tpl.traverse((o) => {
      if (!o.isMesh) return;
      const im = new THREE.InstancedMesh(o.geometry, mat(o.material), mats.length);
      mats.forEach((pm, i) => im.setMatrixAt(i, m.multiplyMatrices(pm, o.matrixWorld)));
      im.castShadow = shadow;
      im.receiveShadow = true;
      im.computeBoundingSphere();
      g.add(im);
    });
  }
  return g;
}

// Sneeuw op bomen: een kopie van het materiaal die naar boven gerichte
// vlakken wit maakt (de originelen deelt de gewone race). Per origineel één
// kopie; de kopie houdt userData.shared, dus de gedeelde texturen blijven.
const snowyCache = new Map();
function snowy(m) {
  if (Array.isArray(m)) return m.map(snowy);
  if (snowyCache.has(m)) return snowyCache.get(m);
  const c = m.clone();
  const prev = m.onBeforeCompile;
  c.onBeforeCompile = (sh, r) => {
    prev?.call(c, sh, r);
    sh.vertexShader = sh.vertexShader
      .replace('#include <common>', '#include <common>\nvarying float vSnowUp;')
      .replace('#include <beginnormal_vertex>', '#include <beginnormal_vertex>\nvSnowUp = normalize(objectNormal).y;');
    sh.fragmentShader = sh.fragmentShader
      .replace('#include <common>', '#include <common>\nvarying float vSnowUp;')
      .replace('#include <color_fragment>', `#include <color_fragment>
        diffuseColor.rgb = mix(diffuseColor.rgb, vec3(0.9, 0.93, 0.97), smoothstep(0.25, 0.75, vSnowUp) * 0.8);`);
  };
  c.customProgramCacheKey = () => `${m.customProgramCacheKey ? m.customProgramCacheKey() : ''}|snowy`;
  snowyCache.set(m, c);
  return c;
}

export class CxWorld {
  // opts.snow: sneeuwversie (witte grond en bomen, zie cxGroundMaterial/snowy).
  constructor(scene, track, opts = {}) {
    this.scene = scene;
    this.track = track;
    this.snow = !!opts.snow;
    // opts.lite (telefoon): minder rijen publiek, kortere zichtafstand.
    this.lite = !!opts.lite;
    this.rand = makeRand(20260104);
    const b = track.bridge;
    const notBridge = (k) => !(b && track.onBridge(k * track.step));
    this.fine = new TrackIndex(track, 6, notBridge); // baan zonder brugopritten
    this.all = new TrackIndex(track, 6); // inclusief brug (voor bomen en linten)
    this.blockers = []; // {x, z, r}: hier geen publiek of bomen (kraampjes, post)
    this.buildTerrain();
    this.buildEdges();
    this.buildPitArea();
    this.buildFood();
    this.buildInflatables();
    this.buildCrowd();
    this.buildForest();
    if (b) this.buildBridge();
    this.buildFinish();
    this.buildPlanks();
  }

  // Balken (track.planks): een geschilderde plank over de volle breedte, op
  // twee korte palen in het lint.
  buildPlanks() {
    const t = this.track;
    if (!t.planks.length) return;
    const c = document.createElement('canvas');
    c.width = 1024;
    c.height = 64;
    const g = c.getContext('2d');
    g.fillStyle = '#f2f0e8';
    g.fillRect(0, 0, 1024, 64);
    g.fillStyle = '#d8262c';
    for (let x = -64; x < 1024; x += 128) {
      g.beginPath();
      g.moveTo(x, 64);
      g.lineTo(x + 64, 0);
      g.lineTo(x + 128, 0);
      g.lineTo(x + 64, 64);
      g.fill();
    }
    g.fillStyle = '#14161c';
    g.fillRect(392, 6, 240, 52);
    g.fillStyle = '#f2f0e8';
    g.font = 'italic 900 40px "Arial Black", Arial, sans-serif';
    g.textAlign = 'center';
    g.textBaseline = 'middle';
    g.fillText('ZONHOVEN', 512, 34, 220);
    const tx = new THREE.CanvasTexture(c);
    tx.colorSpace = THREE.SRGBColorSpace;
    tx.anisotropy = 4;
    const face = new THREE.MeshStandardMaterial({ map: tx, roughness: 0.75 });
    const wood = new THREE.MeshStandardMaterial({ color: this.snow ? 0xe9edf2 : 0xcdb893, roughness: 0.9 });
    const post = new THREE.MeshStandardMaterial({ color: 0x3a3d44, roughness: 0.8 });
    for (const s of t.planks) {
      const p = t.sample(s, {});
      const w = p.width + 0.3;
      const grp = new THREE.Group();
      // +z en −z dragen de beschildering, de rest is kaal hout
      const board = new THREE.Mesh(new THREE.BoxGeometry(w, PLANK_H, 0.05), [wood, wood, wood, wood, face, face]);
      board.position.y = PLANK_H / 2;
      grp.add(board);
      for (const sx of [-1, 1]) {
        const pm = new THREE.Mesh(new THREE.BoxGeometry(0.09, PLANK_H + 0.12, 0.09), post);
        pm.position.set(sx * (w / 2 + 0.03), (PLANK_H + 0.12) / 2 - 0.04, 0);
        grp.add(pm);
      }
      grp.traverse((o) => { if (o.isMesh) { o.castShadow = true; o.receiveShadow = true; } });
      grp.position.set(p.x, p.h, p.z);
      grp.rotation.y = p.yaw;
      this.scene.add(grp);
    }
  }

  blocked(x, z, m = 0) {
    for (const b of this.blockers) if (Math.hypot(x - b.x, z - b.z) < b.r + m) return true;
    return false;
  }

  // Afstand tot de dichtstbijzijnde baan (incl. brug) en dat monster.
  nearestTrack(x, z, r = 30) {
    const t = this.track;
    let dmin = Infinity, kmin = -1;
    this.all.each(x, z, r, (k) => {
      const d = Math.hypot(t.X[k] - x, t.Z[k] - z);
      if (d < dmin) { dmin = d; kmin = k; }
    });
    return { d: dmin, k: kmin };
  }

  // Vrije plek voor een object met straal r: ver genoeg van elke baan (rand
  // + marge), niet op een ander object en niet te scheef.
  freeSpot(x, z, r, margin = 1.5) {
    const n = this.nearestTrack(x, z, r + 15);
    if (n.k >= 0 && n.d < this.track.W[n.k] / 2 + r + margin) return false;
    if (this.blocked(x, z, r)) return false;
    let lo = Infinity, hi = -Infinity;
    for (const [dx, dz] of [[r, 0], [-r, 0], [0, r], [0, -r]]) {
      const h = this.groundAt(x + dx, z + dz);
      lo = Math.min(lo, h);
      hi = Math.max(hi, h);
    }
    return hi - lo < r * 0.35;
  }

  // Zet een object op de grond, met de voorkant (+z) naar (fx, fz).
  // Lichtbronnen voor de gloeilichten: de kramen.
  glowEmitters(out) {
    if (this.glowSources) out.push(...this.glowSources);
  }

  placeFacing(obj, x, z, fx, fz, sink = 0.05) {
    obj.position.set(x, this.groundAt(x, z) - sink, z);
    obj.rotation.y = Math.atan2(fx - x, fz - z);
    this.scene.add(obj);
  }

  // ---------------------------------------------------------------- terrein
  buildTerrain() {
    const t = this.track;
    let x0 = Infinity, x1 = -Infinity, z0 = Infinity, z1 = -Infinity, hSum = 0;
    for (let k = 0; k < t.N; k++) {
      x0 = Math.min(x0, t.X[k]);
      x1 = Math.max(x1, t.X[k]);
      z0 = Math.min(z0, t.Z[k]);
      z1 = Math.max(z1, t.Z[k]);
      hSum += t.H[k];
    }
    const hMean = hSum / t.N;
    x0 -= MARGIN; x1 += MARGIN; z0 -= MARGIN; z1 += MARGIN;
    const nx = Math.ceil((x1 - x0) / CELL) + 1, nz = Math.ceil((z1 - z0) / CELL) + 1;
    Object.assign(this, { gx0: x0, gz0: z0, gnx: nx, gnz: nz });
    const H = new Float32Array(nx * nz);
    const aTrack = new Float32Array(nx * nz);
    const aSand = new Float32Array(nx * nz);
    const aAsph = new Float32Array(nx * nz);
    const aLat = new Float32Array(nx * nz);
    // Grof raster (elke 3 m) voor de weging, fijn (1 m) voor de baan zelf.
    const coarse = new TrackIndex(t, 15, (k) => k % 3 === 0 && !(t.bridge && t.onBridge(k * t.step)));
    const R2 = IDW_R * IDW_R;
    const w0 = 1 / ((R2 + 25) * (R2 + 25)); // gewicht van het gemiddelde (zachte rand)
    for (let j = 0; j < nz; j++) {
      const z = z0 + j * CELL;
      for (let i = 0; i < nx; i++) {
        const x = x0 + i * CELL;
        let sw = w0, sh = w0 * hMean;
        coarse.each(x, z, IDW_R, (k) => {
          const d2 = (t.X[k] - x) ** 2 + (t.Z[k] - z) ** 2;
          if (d2 > R2) return;
          const w = 1 / ((d2 + 25) * (d2 + 25));
          sw += w;
          sh += w * t.H[k];
        });
        let h = sh / sw;
        let dmin = Infinity, kmin = -1;
        this.fine.each(x, z, 8, (k) => {
          const d2 = (t.X[k] - x) ** 2 + (t.Z[k] - z) ** 2;
          if (d2 < dmin) { dmin = d2; kmin = k; }
        });
        const v = j * nx + i;
        if (kmin >= 0) {
          dmin = Math.sqrt(dmin);
          const hw = t.W[kmin] / 2;
          h += (t.H[kmin] - h) * smoothstep(hw + 2.5, hw + 0.2, dmin);
          aTrack[v] = smoothstep(hw + 0.35, hw - 0.2, dmin);
          if (t.S[kmin] === 0) aAsph[v] = smoothstep(hw + 0.15, hw - 0.15, dmin);
          // links = (tz, −tx): zijwaartse positie t.o.v. de baanas
          aLat[v] = (x - t.X[kmin]) * t.TZ[kmin] - (z - t.Z[kmin]) * t.TX[kmin];
        }
        H[v] = h;
        const dp = Math.hypot(x - PIT.x, z - PIT.z);
        aSand[v] = smoothstep(PIT.r + 10, PIT.r - 14, dp + Math.sin(x * 0.11) * 5 + Math.cos(z * 0.13) * 5);
      }
    }
    this.gH = H;
    const pos = new Float32Array(nx * nz * 3);
    const uv = new Float32Array(nx * nz * 2);
    for (let j = 0; j < nz; j++) {
      for (let i = 0; i < nx; i++) {
        const v = j * nx + i;
        const x = x0 + i * CELL, z = z0 + j * CELL;
        pos.set([x, H[v], z], v * 3);
        uv.set([x / 8, z / 8], v * 2);
      }
    }
    const idx = new Uint32Array((nx - 1) * (nz - 1) * 6);
    let p = 0;
    for (let j = 0; j < nz - 1; j++) {
      for (let i = 0; i < nx - 1; i++) {
        const a = j * nx + i, bb = a + 1, c = a + nx, d = c + 1;
        idx.set([a, c, bb, bb, c, d], p);
        p += 6;
      }
    }
    const geo = new THREE.BufferGeometry();
    geo.setAttribute('position', new THREE.BufferAttribute(pos, 3));
    geo.setAttribute('uv', new THREE.BufferAttribute(uv, 2));
    geo.setAttribute('aTrack', new THREE.BufferAttribute(aTrack, 1));
    geo.setAttribute('aSand', new THREE.BufferAttribute(aSand, 1));
    geo.setAttribute('aAsph', new THREE.BufferAttribute(aAsph, 1));
    geo.setAttribute('aLat', new THREE.BufferAttribute(aLat, 1));
    geo.setIndex(new THREE.BufferAttribute(idx, 1));
    geo.computeVertexNormals();
    const mesh = new THREE.Mesh(geo, cxGroundMaterial(this.snow));
    mesh.receiveShadow = true;
    this.scene.add(mesh);
    this.ground = mesh;
  }

  // Grondhoogte op (x, z): bilineair uit het raster.
  groundAt(x, z) {
    const fx = Math.min(this.gnx - 1.001, Math.max(0, (x - this.gx0) / CELL));
    const fz = Math.min(this.gnz - 1.001, Math.max(0, (z - this.gz0) / CELL));
    const i = Math.floor(fx), j = Math.floor(fz), u = fx - i, v = fz - j;
    const n = this.gnx, H = this.gH;
    const a = H[j * n + i], b = H[j * n + i + 1], c = H[(j + 1) * n + i], d = H[(j + 1) * n + i + 1];
    return (a * (1 - u) + b * u) * (1 - v) + (c * (1 - u) + d * u) * v;
  }

  // Ligt (x, z) op een andere baan dan die rond monster k (binnen marge m)?
  inOtherLane(x, z, k, m = 0) {
    const t = this.track;
    const skip = Math.round(LANE_SKIP / t.step);
    let hit = false;
    this.fine.each(x, z, 6, (q) => {
      if (hit) return;
      const dk = Math.abs(q - k);
      if (Math.min(dk, t.N - dk) < skip) return;
      if (Math.hypot(t.X[q] - x, t.Z[q] - z) < t.W[q] / 2 + m) hit = true;
    });
    return hit;
  }

  // Ligt (x, z) op de baan, op welk stuk dan ook (ook hetzelfde stuk in een
  // haarspeld, en de brug)? margin = extra afstand buiten de rand.
  onTrack(x, z, margin = 0, index = this.all) {
    const t = this.track;
    let hit = false;
    index.each(x, z, 8, (q) => {
      if (!hit && Math.hypot(t.X[q] - x, t.Z[q] - z) < t.W[q] / 2 + margin) hit = true;
    });
    return hit;
  }

  // Druk publiek: in de kuil, bij start/finish en rond de brug.
  isCrowdZone(k) {
    const t = this.track;
    const s = k * t.step;
    const b = t.bridge;
    const nearB = b && (Math.abs(t.wrap(s - b.center + t.L / 2) - t.L / 2) < 45 ||
      Math.abs(t.wrap(s - b.under + t.L / 2) - t.L / 2) < 25);
    return t.S[k] === 2 || t.S[k] === 0 || nearB;
  }

  // ---------------------------------------------------------- linten, hekken
  buildEdges() {
    const t = this.track;
    const tape = { pos: [], uv: [] }, ban = { pos: [], uv: [] };
    const stakes = [], posts = [];
    const p = {};
    for (const side of [1, -1]) {
      let prev = null;
      let run = 0;
      for (let k = 0; k <= t.N; k++) {
        const kk = k % t.N;
        const s = kk * t.step;
        let pt = null;
        if (!t.onBridge(s)) {
          t.toWorld(s, side * (t.W[kk] / 2 + 0.05), p);
          if (!this.onTrack(p.x, p.z, -0.03)) pt = { x: p.x, z: p.z, y: this.groundAt(p.x, p.z), zone: this.isCrowdZone(kk) };
        }
        if (pt && prev && prev.zone === pt.zone) {
          const L = Math.hypot(pt.x - prev.x, pt.z - prev.z);
          if (L < 3) {
            const dst = pt.zone ? ban : tape;
            const [y0, y1, rep] = pt.zone ? [BANNER_Y0, BANNER_Y1, 8] : [TAPE_Y0, TAPE_Y1, 1];
            // rechts kijk je tegen de andere kant van het doek: u omdraaien,
            // anders staat de tekst in spiegelbeeld
            const u0 = side * run / rep, u1 = side * (run + L) / rep;
            dst.pos.push(
              prev.x, prev.y + y0, prev.z, pt.x, pt.y + y0, pt.z, pt.x, pt.y + y1, pt.z,
              prev.x, prev.y + y0, prev.z, pt.x, pt.y + y1, pt.z, prev.x, prev.y + y1, prev.z);
            dst.uv.push(u0, 0, u1, 0, u1, 1, u0, 0, u1, 1, u0, 1);
            run += L;
          }
        }
        if (pt && kk % (pt.zone ? 3 : 5) === 0) (pt.zone ? posts : stakes).push(pt);
        prev = pt;
      }
    }
    const mk = (d, map, rough) => {
      const g = new THREE.BufferGeometry();
      g.setAttribute('position', new THREE.Float32BufferAttribute(d.pos, 3));
      g.setAttribute('uv', new THREE.Float32BufferAttribute(d.uv, 2));
      g.computeVertexNormals();
      const m = new THREE.Mesh(g, new THREE.MeshStandardMaterial({ map, roughness: rough, side: THREE.DoubleSide }));
      m.castShadow = true;
      this.scene.add(m);
    };
    mk(tape, tapeTexture(), 0.6);
    mk(ban, bannerTexture(), 0.85);
    const pole = (list, r, h, color) => {
      const geo = new THREE.CylinderGeometry(r, r, h, 6);
      geo.translate(0, h / 2, 0);
      const im = new THREE.InstancedMesh(geo, new THREE.MeshStandardMaterial({ color, roughness: 0.6 }), list.length);
      const m = new THREE.Matrix4();
      list.forEach((q, i) => im.setMatrixAt(i, m.makeTranslation(q.x, q.y, q.z)));
      im.castShadow = true;
      im.computeBoundingSphere();
      this.scene.add(im);
    };
    pole(stakes, 0.018, 1.0, 0xf2f2f2);
    pole(posts, 0.025, 1.05, 0x9aa0a6);
  }

  // ---------------------------------------------------------------- publiek
  // Langs de hele baan staat het vol: vooraan echte toeschouwers (tegels,
  // update() zet verre tegels uit), daarachter rijen lichte figuren. In de
  // kuil, bij start/finish en rond de brug staan veel meer rijen.
  buildCrowd() {
    const t = this.track, R = this.rand;
    // telefoon: zes modellen i.p.v. twintig (elk model = drie draw calls per tegel)
    // De voorste rij staat op een paar meter van de camera: daar de
    // gedetailleerde modellen (rond i.p.v. hoekig); verre tegels staan toch uit.
    const hi = decorTemplates('spectators');
    const specs = this.lite ? decorTemplates('spectators_lo').filter((_, i) => i % 3 === 0).slice(0, 6)
      : hi.length ? hi : decorTemplates('spectators_lo');
    const front = new Map(); // tegel → plaatsingen
    const back = []; // {x, y, z, rot, scale, jacket, skin, up, hat}
    const p = {}, c = {};
    const m = new THREE.Matrix4(), q = new THREE.Quaternion(), e = new THREE.Euler(), sc = new THREE.Vector3();
    for (const side of [1, -1]) {
      for (let k = 0; k < t.N; k++) {
        if (t.onBridge(k * t.step)) continue;
        const zone = this.isCrowdZone(k);
        const s0 = k * t.step;
        const base = t.W[k] / 2 + 0.85;
        // voorste rij: om de FRONT_STEP m
        if (specs.length && k % (this.lite ? 2 * FRONT_STEP : FRONT_STEP) === 0 && R() > 0.08) {
          const s = s0 + R() * 0.6;
          t.toWorld(s, side * (base + R() * 0.25), p);
          if (!this.onTrack(p.x, p.z, 0.7) && !this.blocked(p.x, p.z)) {
            t.toWorld(s, 0, c);
            let tpl = specs[Math.floor(R() * specs.length)];
            if (/duivel|banaan/.test(tpl.name) && R() < 0.75) tpl = specs[Math.floor(R() * specs.length)];
            e.set(0, Math.atan2(-(c.z - p.z), c.x - p.x) + (R() - 0.5) * 0.7, 0);
            q.setFromEuler(e);
            const s1 = 0.93 + R() * 0.12;
            sc.set(s1, s1, s1);
            m.compose(new THREE.Vector3(p.x, this.groundAt(p.x, p.z), p.z), q, sc);
            const key = `${Math.floor(p.x / FAN_TILE)},${Math.floor(p.z / FAN_TILE)}`;
            if (!front.has(key)) front.set(key, []);
            front.get(key).push({ tpl, matrix: m.clone() });
          }
        }
        // rijen erachter: om de CROWD_STEP m
        const rows = this.lite ? (zone ? 4 : 2) : zone ? ROWS_ZONE : ROWS;
        for (let f = 0; f < 1; f += CROWD_STEP) {
          for (let r = 1; r <= rows; r++) {
            if (R() < 0.12) continue;
            const s = s0 + f + R() * 0.3;
            const lat = side * (base + r * ROW_GAP + (R() - 0.5) * 0.3);
            t.toWorld(s, lat, p);
            if (this.onTrack(p.x, p.z, 0.8) || this.blocked(p.x, p.z)) continue;
            t.toWorld(s, 0, c);
            back.push({
              x: p.x, y: this.groundAt(p.x, p.z), z: p.z,
              rot: Math.atan2(c.x - p.x, c.z - p.z) + (R() - 0.5) * 0.6,
              scale: 0.92 + R() * 0.16,
              jacket: JACKETS[Math.floor(R() * JACKETS.length)],
              skin: SKINS[Math.floor(R() * SKINS.length)],
              up: R() < (zone ? 0.3 : 0.15), // juichen met de armen omhoog
              hat: R() < 0.45,
            });
          }
        }
      }
    }
    this.fanTiles = [];
    for (const [key, list] of front) {
      const [i, j] = key.split(',').map(Number);
      const g = instance(list, { shadow: false });
      g.userData.center = new THREE.Vector3((i + 0.5) * FAN_TILE, 0, (j + 0.5) * FAN_TILE);
      this.scene.add(g);
      this.fanTiles.push(g);
    }
    for (const q2 of this.queues ?? []) back.push(...q2.filter((f) => !this.onTrack(f.x, f.z, 0.8)));
    // Op tegel sorteren: per tegel een aaneengesloten stuk in elke
    // InstancedMesh, zodat een tegel snel te verbergen is (zie setNearTile).
    const tileKey = (f) => `${Math.floor(f.x / FAN_TILE)},${Math.floor(f.z / FAN_TILE)}`;
    for (const f of back) f.tile = tileKey(f);
    back.sort((a, b) => (a.tile < b.tile ? -1 : a.tile > b.tile ? 1 : 0));
    this.addLowCrowd(back);
    // Dichtbij (NEAR_VIEW, niet op de telefoon) worden de achterste rijen
    // echte toeschouwers: per tegel een groep die update() aan/uit zet; de
    // lichte figuren van die tegel gaan dan weg.
    this.nearTiles = [];
    if (!this.lite && specs.length) {
      const pick = specs.filter((tpl) => !/duivel|banaan/.test(tpl.name));
      const byTile = new Map();
      for (const f of back) {
        if (!byTile.has(f.tile)) byTile.set(f.tile, []);
        byTile.get(f.tile).push(f);
      }
      for (const [key, list] of byTile) {
        const out = list.map((f) => {
          // echte toeschouwers kijken naar +x, de lichte figuren naar +z
          e.set(0, f.rot - Math.PI / 2, 0);
          q.setFromEuler(e);
          sc.setScalar(f.scale);
          m.compose(new THREE.Vector3(f.x, f.y, f.z), q, sc);
          return { tpl: pick[Math.floor(R() * pick.length)], matrix: m.clone() };
        });
        const [i, j] = key.split(',').map(Number);
        const g = instance(out, { shadow: false });
        g.visible = false;
        g.userData.center = new THREE.Vector3((i + 0.5) * FAN_TILE, 0, (j + 0.5) * FAN_TILE);
        g.userData.key = key;
        this.scene.add(g);
        this.nearTiles.push(g);
      }
    }
  }

  // Lichte figuren als InstancedMeshes (jas+armen, benen+schoenen, hoofd+
  // handen, muts), ~150 driehoeken per persoon (20.000 man: elke driehoek telt). Silhouet: gedraaide romp met
  // heupen, taille, borst en schouders, ronde armen en benen. De figuur kijkt
  // naar +z (rot in buildCrowd: richting de baan). list is op tegel gesorteerd.
  addLowCrowd(list) {
    if (!list.length) return;
    const merge = (geos, color) => {
      const ng = geos.map((g) => (g.index ? g.toNonIndexed() : g));
      const out = new THREE.BufferGeometry();
      for (const name of ['position', 'normal']) {
        const arrs = ng.map((g) => g.attributes[name].array);
        const buf = new Float32Array(arrs.reduce((a, b) => a + b.length, 0));
        let o = 0;
        for (const a of arrs) { buf.set(a, o); o += a.length; }
        out.setAttribute(name, new THREE.BufferAttribute(buf, 3));
      }
      if (color) {
        // per onderdeel een vaste kleur (benen donker, schoenen zwart)
        const cols = [];
        ng.forEach((g, gi) => {
          const c = new THREE.Color(color[gi]);
          for (let i = 0; i < g.attributes.position.count; i++) cols.push(c.r, c.g, c.b);
        });
        out.setAttribute('color', new THREE.Float32BufferAttribute(cols, 3));
      }
      return out;
    };
    // ledemaat: afgeknotte kegel van a naar b
    const limb = (a, b, r0, r1, seg = 5) => {
      const A = new THREE.Vector3(...a), B = new THREE.Vector3(...b);
      const d = new THREE.Vector3().subVectors(B, A);
      // zonder kapjes: de uiteinden zitten in de romp, de handen of de schoenen
      const g = new THREE.CylinderGeometry(r1, r0, d.length(), seg, 1, true);
      g.translate(0, d.length() / 2, 0);
      g.applyQuaternion(new THREE.Quaternion().setFromUnitVectors(new THREE.Vector3(0, 1, 0), d.normalize()));
      g.translate(A.x, A.y, A.z);
      return g;
    };
    // romp: draaiprofiel (straal, hoogte) van heup tot hals, iets platter van voren
    const prof = [[0.16, 0.86], [0.15, 1.02], [0.2, 1.3], [0.17, 1.42], [0.05, 1.5]]
      .map(([r, y]) => new THREE.Vector2(r, y));
    const torso = new THREE.LatheGeometry(prof, 6);
    torso.scale(1, 1, 0.72);
    const armsDown = [limb([0.2, 1.38, 0], [0.23, 0.86, 0.08], 0.055, 0.042), limb([-0.2, 1.38, 0], [-0.23, 0.86, 0.08], 0.055, 0.042)];
    const armsUp = [limb([0.19, 1.38, 0], [0.3, 1.92, 0.05], 0.055, 0.042), limb([-0.19, 1.38, 0], [-0.3, 1.92, 0.05], 0.055, 0.042)];
    const jacketDown = merge([torso, ...armsDown]);
    const jacketUp = merge([torso.clone(), ...armsUp]);
    const legs = merge([
      limb([0.09, 0.88, 0], [0.1, 0.07, 0.01], 0.072, 0.05), limb([-0.09, 0.88, 0], [-0.1, 0.07, 0.01], 0.072, 0.05),
      new THREE.BoxGeometry(0.11, 0.08, 0.26).translate(0.1, 0.04, 0.04), new THREE.BoxGeometry(0.11, 0.08, 0.26).translate(-0.1, 0.04, 0.04),
    ], [0x262b38, 0x262b38, 0x141518, 0x141518]);
    const headGeo = new THREE.IcosahedronGeometry(0.11, 0).scale(0.92, 1.1, 1).translate(0, 1.61, 0.01);
    const hand = (x, y, z) => new THREE.OctahedronGeometry(0.045, 0).translate(x, y, z);
    const headDown = merge([headGeo, hand(0.23, 0.83, 0.09), hand(-0.23, 0.83, 0.09)]);
    const headUp = merge([headGeo.clone(), hand(0.3, 1.95, 0.05), hand(-0.3, 1.95, 0.05)]);
    const hatGeo = new THREE.SphereGeometry(0.118, 6, 2, 0, Math.PI * 2, 0, Math.PI / 2).translate(0, 1.66, 0.01);
    const hat = merge([hatGeo]);
    const mat = new THREE.MeshStandardMaterial({ roughness: 0.85 });
    const matV = new THREE.MeshStandardMaterial({ roughness: 0.9, vertexColors: true });
    const m = new THREE.Matrix4(), q = new THREE.Quaternion(), e = new THREE.Euler(), sc = new THREE.Vector3(), v = new THREE.Vector3();
    const col = new THREE.Color();
    this.lowParts = [];
    const make = (geo, material, items, colorOf) => {
      if (!items.length) return;
      const im = new THREE.InstancedMesh(geo, material, items.length);
      const ranges = new Map(); // tegel → [begin, eind)
      items.forEach((f, i) => {
        e.set(0, f.rot, 0);
        q.setFromEuler(e);
        sc.setScalar(f.scale);
        v.set(f.x, f.y, f.z);
        im.setMatrixAt(i, m.compose(v, q, sc));
        if (colorOf) im.setColorAt(i, col.set(colorOf(f)));
        const r = ranges.get(f.tile);
        if (r) r[1] = i + 1; else ranges.set(f.tile, [i, i + 1]);
      });
      im.computeBoundingSphere();
      im.castShadow = false;
      im.receiveShadow = true;
      this.scene.add(im);
      this.lowParts.push({ im, ranges, saved: im.instanceMatrix.array.slice() });
    };
    const down = list.filter((f) => !f.up), up = list.filter((f) => f.up);
    make(jacketDown, mat, down, (f) => f.jacket);
    make(jacketUp, mat, up, (f) => f.jacket);
    make(legs, matV, list, null);
    make(headDown, mat, down, (f) => f.skin);
    make(headUp, mat, up, (f) => f.skin);
    make(hat, mat, list.filter((f) => f.hat), (f) => JACKETS[(Math.floor(f.x * 7 + f.z * 3) >>> 0) % JACKETS.length]);
    this.crowdCount = list.length;
  }

  // Tegel dichtbij: lichte figuren van die tegel weg (matrices op nul) of
  // terug; alleen dat stuk van de buffer gaat opnieuw naar de GPU.
  setNearTile(key, near) {
    for (const { im, ranges, saved } of this.lowParts ?? []) {
      const r = ranges.get(key);
      if (!r) continue;
      const a = im.instanceMatrix.array;
      if (near) a.fill(0, r[0] * 16, r[1] * 16);
      else a.set(saved.subarray(r[0] * 16, r[1] * 16), r[0] * 16);
      im.instanceMatrix.addUpdateRange(r[0] * 16, (r[1] - r[0]) * 16);
      im.instanceMatrix.needsUpdate = true;
    }
  }

  // ------------------------------------------------------------------ bos
  // Dennenbos rond de kuil en in het noorden, losse bomen elders. Tegels van
  // TREE_TILE m; update() zet verre tegels uit.
  buildForest() {
    const veg = decorTemplates('vegetation');
    const spar = veg.filter((v) => /spar/.test(v.name));
    const berk = veg.filter((v) => /berk/.test(v.name));
    if (!spar.length) return;
    const R = this.rand;
    const tiles = new Map();
    const m = new THREE.Matrix4(), q = new THREE.Quaternion(), e = new THREE.Euler(), sc = new THREE.Vector3();
    const x0 = this.gx0 + 6, z0 = this.gz0 + 6;
    const x1 = this.gx0 + (this.gnx - 1) * CELL - 6, z1 = this.gz0 + (this.gnz - 1) * CELL - 6;
    for (let z = z0; z < z1; z += TREE_SPACING) {
      for (let x = x0; x < x1; x += TREE_SPACING) {
        const px = x + (R() - 0.5) * TREE_SPACING * 0.8;
        const pz = z + (R() - 0.5) * TREE_SPACING * 0.8;
        let dmin = Infinity, kmin = -1;
        this.all.each(px, pz, 50, (k) => {
          const d = Math.hypot(this.track.X[k] - px, this.track.Z[k] - pz);
          if (d < dmin) { dmin = d; kmin = k; }
        });
        if (kmin < 0 || dmin < this.track.W[kmin] / 2 + 10 || dmin > 55 || this.blocked(px, pz, 3)) continue;
        // bos: noorden en rond de kuil; elders open park met losse bomen
        const north = smoothstep(-20, -70, pz);
        const pit = smoothstep(PIT.r + 45, PIT.r + 5, Math.hypot(px - PIT.x, pz - PIT.z));
        const dens = 0.22 + 0.68 * Math.max(north, pit);
        if (R() > dens) continue;
        const list = R() < 0.8 ? spar : berk.length ? berk : spar;
        const tpl = list[Math.floor(R() * list.length)];
        e.set(0, R() * Math.PI * 2, 0);
        q.setFromEuler(e);
        const s1 = 0.85 + R() * 0.4;
        sc.set(s1, s1 * (0.9 + R() * 0.25), s1);
        m.compose(new THREE.Vector3(px, this.groundAt(px, pz) - 0.1, pz), q, sc);
        const tile = this.lite ? TREE_TILE * 2 : TREE_TILE; // telefoon: grotere tegels, minder draw calls
        const key = `${Math.floor(px / tile)},${Math.floor(pz / tile)}`;
        if (!tiles.has(key)) tiles.set(key, []);
        tiles.get(key).push({ tpl, matrix: m.clone() });
      }
    }
    this.treeTiles = [];
    for (const [key, list] of tiles) {
      const [i, j] = key.split(',').map(Number);
      // telefoon: bomen zonder schaduw (het zwaarste deel van de schaduwpass)
      const g = instance(list, { mat: this.snow ? snowy : (m) => m, shadow: !this.lite });
      const tile = this.lite ? TREE_TILE * 2 : TREE_TILE;
      g.userData.center = new THREE.Vector3((i + 0.5) * tile, 0, (j + 0.5) * tile);
      this.scene.add(g);
      this.treeTiles.push(g);
    }
    // Bosrand-kaarten (impostors) rondom: een bosmuur aan de rand van het terrein.
    const rand = veg.filter((v) => v.userData.kind === 'bosrand');
    if (rand.length) {
      const out = [];
      const ring = [];
      const cx = this.gx0 + (this.gnx - 1) * CELL / 2, cz = this.gz0 + (this.gnz - 1) * CELL / 2;
      const rx = (this.gnx - 1) * CELL / 2 - 10, rz = (this.gnz - 1) * CELL / 2 - 10;
      for (let a = 0; a < Math.PI * 2; a += 0.06) ring.push([cx + Math.cos(a) * rx, cz + Math.sin(a) * rz, a]);
      for (const [px, pz, a] of ring) {
        e.set(0, -a + (R() - 0.5) * 0.3, 0);
        q.setFromEuler(e);
        const s1 = 0.9 + R() * 0.3;
        sc.set(s1, s1, s1);
        m.compose(new THREE.Vector3(px, this.groundAt(px, pz) - 1, pz), q, sc);
        out.push({ tpl: rand[Math.floor(R() * rand.length)], matrix: m.clone() });
      }
      this.scene.add(instance(out, this.snow ? { shadow: false, mat: snowy } : { shadow: false }));
    }
  }

  // ---------------------------------------------------------------- brug
  // Steigerbrug zoals bij een echte veldrit: dek en opritten met een
  // rubbermat, aan beide kanten doekpanelen met sponsors, steigerpalen met
  // kruisverbanden tot op de grond en een buisleuning.
  buildBridge() {
    const t = this.track, b = t.bridge;
    const hw = t.W[t.idx(b.center)] / 2 + 0.15, th = 0.3;
    const deck = [], side = { pos: [], uv: [] };
    const v = (o, dy = 0) => [o.x, o.y + dy, o.z];
    const quad = (arr, a, bb, c, d) => arr.push(...a, ...bb, ...c, ...a, ...c, ...d);
    let u = 0;
    for (let s = b.s0; s < b.s1; s += 1) {
      const s2 = Math.min(b.s1, s + 1);
      const L0 = t.toWorld(s, hw, {}), R0 = t.toWorld(s, -hw, {});
      const L1 = t.toWorld(s2, hw, {}), R1 = t.toWorld(s2, -hw, {});
      quad(deck, v(L0), v(R0), v(R1), v(L1));
      quad(deck, v(R0, -th), v(L0, -th), v(L1, -th), v(R1, -th));
      // doekpanelen (0,35 onder tot 1,05 boven het dek), u langs de brug.
      // Per paneel twee enkelzijdige vlakken (binnen- en buitenkant), elk met
      // leesbare tekst: dubbelzijdig toont de achterkant in spiegelbeeld.
      const du = Math.hypot(L1.x - L0.x, L1.z - L0.z) / 6;
      for (const [A, B] of [[L0, L1], [R0, R1]]) {
        const a0 = v(A, -0.35), b0 = v(B, -0.35), b1 = v(B, 1.05), a1 = v(A, 1.05);
        side.pos.push(...a0, ...b0, ...b1, ...a0, ...b1, ...a1);
        side.uv.push(u, 0, u + du, 0, u + du, 1, u, 0, u + du, 1, u, 1);
        side.pos.push(...b0, ...a0, ...a1, ...b0, ...a1, ...b1);
        side.uv.push(-(u + du), 0, -u, 0, -u, 1, -(u + du), 0, -u, 1, -(u + du), 1);
      }
      u += Math.hypot(L1.x - L0.x, L1.z - L0.z) / 6;
    }
    const mk = (pos, mat, uv, receive = true) => {
      const g = new THREE.BufferGeometry();
      g.setAttribute('position', new THREE.Float32BufferAttribute(pos, 3));
      if (uv) g.setAttribute('uv', new THREE.Float32BufferAttribute(uv, 2));
      g.computeVertexNormals();
      const mesh = new THREE.Mesh(g, mat);
      mesh.castShadow = true;
      mesh.receiveShadow = receive;
      this.scene.add(mesh);
    };
    mk(deck, new THREE.MeshStandardMaterial({ color: this.snow ? 0x8a8d92 : 0x4a4d52, roughness: 0.9, side: THREE.DoubleSide }));
    // doeken vangen zelf geen schaduw (anders vlekkerige schaduw-acne)
    mk(side.pos, new THREE.MeshStandardMaterial({ map: bannerTexture(), roughness: 0.8 }), side.uv, false);
    // Steiger: palen om de 2 m aan beide kanten, kruisverbanden, leuning.
    const metal = new THREE.MeshStandardMaterial({ color: 0xaab0b8, roughness: 0.4, metalness: 0.85 });
    const unit = new THREE.CylinderGeometry(0.035, 0.035, 1, 6);
    unit.translate(0, 0.5, 0);
    const tubes = [];
    const pa = {}, pb = {};
    const tube = (a, bb) => tubes.push([a.clone(), bb.clone()]);
    const A = new THREE.Vector3(), B = new THREE.Vector3();
    // Palen die op de onderste baan zouden landen (de onderdoorgang) laten we
    // weg, met hun kruisverbanden: daar moet je onderdoor kunnen fietsen.
    // Boven het dek loopt de leuning wel gewoon door.
    const freeBelow = (x, z) => !this.onTrack(x, z, 0.6, this.fine);
    let prevL = null, prevR = null;
    for (let s = b.s0 + 1; s <= b.s1 - 1; s += 2) {
      for (const sg of [1, -1]) {
        t.toWorld(s, sg * hw, pa);
        const gy = this.groundAt(pa.x, pa.z);
        const free = freeBelow(pa.x, pa.z);
        A.set(pa.x, gy, pa.z);
        B.set(pa.x, pa.y + 1.05, pa.z);
        const deckP = new THREE.Vector3(pa.x, pa.y - th, pa.z);
        if (free) tube(A, B);
        else tube(deckP, B); // alleen de leuningstijl boven het dek
        const prev = sg > 0 ? prevL : prevR;
        if (prev) {
          tube(prev.top, B); // leuning
          if (free && prev.free && pa.y - th - gy > 0.8) tube(prev.bottom, deckP); // kruisverband
        }
        const cur = { top: B.clone(), bottom: A.clone(), free };
        if (sg > 0) prevL = cur; else prevR = cur;
      }
    }
    // dwarsbalken onder het dek
    for (let s = b.s0 + 3; s < b.s1 - 2; s += 4) {
      t.toWorld(s, hw, pa);
      t.toWorld(s, -hw, pb);
      tube(new THREE.Vector3(pa.x, pa.y - th - 0.05, pa.z), new THREE.Vector3(pb.x, pb.y - th - 0.05, pb.z));
    }
    const im = new THREE.InstancedMesh(unit, metal, tubes.length);
    const m = new THREE.Matrix4(), q = new THREE.Quaternion(), up = new THREE.Vector3(0, 1, 0), d = new THREE.Vector3(), sc = new THREE.Vector3();
    tubes.forEach(([a, bb], i) => {
      d.subVectors(bb, a);
      const len = d.length();
      q.setFromUnitVectors(up, d.normalize());
      sc.set(1, len, 1);
      im.setMatrixAt(i, m.compose(a, q, sc));
    });
    im.castShadow = true;
    im.computeBoundingSphere();
    this.scene.add(im);
  }

  // ------------------------------------------------------- start / finish
  // LED-boog over de asfaltstrook (scherm met klok en ronde, zie
  // setArchScreen), geblokte streep en beachflags langs het rechte stuk.
  buildFinish() {
    const t = this.track;
    const p = t.sample(0, {});
    const c = document.createElement('canvas');
    c.width = 256;
    c.height = 32;
    const g = c.getContext('2d');
    for (let i = 0; i < 16; i++) {
      for (let j = 0; j < 2; j++) {
        g.fillStyle = (i + j) % 2 ? '#111' : '#f4f4f4';
        g.fillRect(i * 16, j * 16, 16, 16);
      }
    }
    const tx = new THREE.CanvasTexture(c);
    tx.colorSpace = THREE.SRGBColorSpace;
    const line = new THREE.Mesh(new THREE.PlaneGeometry(p.width, 0.6),
      new THREE.MeshStandardMaterial({ map: tx, roughness: 0.8, polygonOffset: true, polygonOffsetFactor: -2 }));
    line.rotation.order = 'YXZ';
    line.rotation.set(-Math.PI / 2, p.yaw, 0);
    line.position.set(p.x, this.groundAt(p.x, p.z) + 0.03, p.z);
    line.receiveShadow = true;
    this.scene.add(line);
    this.arch = makeLedArch(p.width + 0.6);
    this.arch.position.set(p.x, p.h, p.z);
    this.arch.rotation.y = p.yaw;
    this.scene.add(this.arch);
    this.arch.userData.setScreen({ title: 'ZONHOVEN', lap: 'START', time: '0:00.0' });
    // beachflags vlak achter de hekken langs het rechte stuk
    const colors = [0xf26a1b, 0xd81e2c, 0x1d5fbf, 0x2aa34a];
    const texts = ['FIETS!', 'ZONHOVEN', 'FRIS!', 'ALLEZ'];
    const w = {}, cc = {};
    let n = 0;
    for (let s = -120; s <= 120; s += 15) {
      if (Math.abs(s) < 10) continue;
      for (const sg of [1, -1]) {
        const k = t.idx(s);
        t.toWorld(s, sg * (t.W[k] / 2 + 0.55), w);
        if (this.onTrack(w.x, w.z, 0.4)) continue;
        t.toWorld(s, 0, cc);
        const f = makeFeatherFlag(colors[n % colors.length], texts[n % texts.length]);
        n++;
        this.placeFacing(f, w.x, w.z, cc.x, cc.z, 0);
      }
    }
  }

  setArchScreen(info) {
    this.arch?.userData.setScreen(info);
  }

  // ------------------------------------------------------- materiaalpost
  // Een aparte pitstrook naast een recht stuk dicht bij start/finish, met
  // teamtenten, fietsrekken met reservefietsen en hogedrukreinigers.
  buildPitArea() {
    const t = this.track;
    const want = 30; // m pitstrook
    let best = null;
    for (let s0 = 160; s0 < t.L - 160; s0 += 5) {
      let ok = true, maxK = 0;
      for (let s = s0; s <= s0 + want; s += 2) {
        const k = t.idx(s);
        maxK = Math.max(maxK, Math.abs(t.K[k]));
        if (t.onBridge(s) || t.S[k] === 2 || maxK > 0.012) { ok = false; break; }
      }
      if (!ok) continue;
      for (const side of [1, -1]) {
        let free = true;
        const w = {};
        for (let s = s0 - 4; s <= s0 + want + 4 && free; s += 3) {
          for (const lat of [5, 8, 11, 14]) {
            const k = t.idx(s);
            t.toWorld(s, side * (t.W[k] / 2 + lat), w);
            if (this.nearestTrack(w.x, w.z, 20).d < lat - 0.5 || this.inOtherLane(w.x, w.z, k, 2)) { free = false; break; }
          }
        }
        if (!free) continue;
        // dichter bij de start (s≈0 of s≈L) is beter, zoals op de kaart
        const score = Math.min(s0, t.L - s0);
        if (!best || score < best.score) best = { s0, side, score };
      }
    }
    if (!best) return;
    const { s0, side } = best;
    this.pitArea = best;
    const R = this.rand;
    const teams = [[0xd81e2c, 'TEAM KUIL'], [0x1d5fbf, 'VELO-PLUS'], [0xf2a71b, 'MODDER & CO'], [0x2aa34a, 'ZANDHAAS'],
      [0x222222, 'FIETS!'], [0x8e44ad, 'KETTINGKRACHT']];
    const cxBikes = BIKES.filter((bk) => bk.type === 'cx');
    const w = {}, cc = {};
    // Reservefietsen: statisch decor, dus samengevoegd tot één mesh per
    // materiaal (een fiets is ~45 losse onderdelen = draw calls).
    const pitBikes = new THREE.Group();
    let i = 0;
    for (let s = s0 + 2; s <= s0 + want - 2; s += 5, i++) {
      const k = t.idx(s);
      const half = t.W[k] / 2;
      // tent achter de pitstrook, met de open kant naar de baan
      t.toWorld(s, side * (half + 8.5), w);
      t.toWorld(s, 0, cc);
      const [color, label] = teams[i % teams.length];
      const tent = makeGazebo(color, label);
      this.placeFacing(tent, w.x, w.z, cc.x, cc.z, 0);
      this.blockers.push({ x: w.x, z: w.z, r: 2.4 });
      // rek met twee reservefietsen tussen tent en pitstrook
      t.toWorld(s, side * (half + 5.4), w);
      const stand = makeBikeStand();
      this.placeFacing(stand, w.x, w.z, cc.x, cc.z, 0);
      this.blockers.push({ x: w.x, z: w.z, r: 1.6 });
      for (const off of [-0.6, 0.6]) {
        const def = cxBikes.length ? cxBikes[(i + (off > 0 ? 1 : 0)) % cxBikes.length] : BIKES[0];
        const bike = buildModelBike(def);
        if (!bike) continue;
        t.toWorld(s + off, side * (half + 5.4), cc);
        bike.position.set(cc.x, this.groundAt(cc.x, cc.z) + 0.02, cc.z);
        bike.rotation.y = t.sample(s, {}).yaw + (R() - 0.5) * 0.1;
        pitBikes.add(bike);
      }
      if (i % 2 === 0) {
        t.toWorld(s + 2, side * (half + 6.8), w);
        t.toWorld(s + 2, 0, cc);
        this.placeFacing(makeWasher(), w.x, w.z, cc.x, cc.z, 0);
      }
    }
    if (pitBikes.children.length) this.scene.add(mergeStatic(pitBikes));
    // de pitstrook zelf: aarde langs de baan, met een lint aan de buitenkant
    const pos = [];
    const a = {}, b = {}, c2 = {}, d = {};
    for (let s = s0 - 6; s < s0 + want + 6; s += 1) {
      const k = t.idx(s), k2 = t.idx(s + 1);
      t.toWorld(s, side * (t.W[k] / 2 + 0.4), a);
      t.toWorld(s, side * (t.W[k] / 2 + 3.6), b);
      t.toWorld(s + 1, side * (t.W[k2] / 2 + 3.6), c2);
      t.toWorld(s + 1, side * (t.W[k2] / 2 + 0.4), d);
      const y = (o) => this.groundAt(o.x, o.z) + 0.04;
      pos.push(a.x, y(a), a.z, b.x, y(b), b.z, c2.x, y(c2), c2.z, a.x, y(a), a.z, c2.x, y(c2), c2.z, d.x, y(d), d.z);
    }
    const geo = new THREE.BufferGeometry();
    geo.setAttribute('position', new THREE.Float32BufferAttribute(pos, 3));
    geo.computeVertexNormals();
    const strip = new THREE.Mesh(geo, new THREE.MeshStandardMaterial({ color: 0x6b5843, roughness: 1, side: THREE.DoubleSide }));
    strip.receiveShadow = true;
    this.scene.add(strip);
    for (let s = s0 - 6; s < s0 + want + 6; s += 3) {
      t.toWorld(s, side * (t.W[t.idx(s)] / 2 + 2), w);
      this.blockers.push({ x: w.x, z: w.z, r: 2.3 });
    }
  }

  // ------------------------------------------------------------ kraampjes
  // Eet- en drankkramen achter het publiek, met een rij wachtende mensen.
  buildFood() {
    const t = this.track, R = this.rand;
    const kinds = ['frituur', 'bar', 'burger', 'wafels', 'bar', 'frituur', 'burger', 'bar', 'wafels'];
    const placed = [];
    this.queues = [];
    const w = {}, cc = {};
    // eerst de drukke zones (kuil, start), dan de rest
    const order = [];
    for (let s = 0; s < t.L; s += 12) order.push(s);
    order.sort((a, b) => Number(this.isCrowdZone(t.idx(b))) - Number(this.isCrowdZone(t.idx(a))) || R() - 0.5);
    for (const s of order) {
      if (placed.length >= kinds.length) break;
      const k = t.idx(s);
      for (const side of [1, -1]) {
        const lat = side * (t.W[k] / 2 + 13);
        t.toWorld(s, lat, w);
        if (!this.freeSpot(w.x, w.z, 4.2, 6.5)) continue;
        if (placed.some((q) => Math.hypot(q.x - w.x, q.z - w.z) < 55)) continue;
        t.toWorld(s, 0, cc);
        const tr = makeFoodTrailer(kinds[placed.length]);
        this.placeFacing(tr, w.x, w.z, cc.x, cc.z, 0.02);
        // warme gloed van de lampjes onder de luifel (glowLights.js)
        tr.updateMatrixWorld();
        (this.glowSources ||= []).push({
          key: tr, pos: tr.localToWorld(new THREE.Vector3(0.6, 2.6, 2.3)), color: 0xffc878, power: 9,
        });
        placed.push({ x: w.x, z: w.z });
        this.blockers.push({ x: w.x, z: w.z, r: 4.6 });
        // rij wachtenden vóór het luik (tussen kraam en publiek)
        const dir = Math.atan2(cc.x - w.x, cc.z - w.z);
        const fx = Math.sin(dir), fz = Math.cos(dir), rx = Math.cos(dir), rz = -Math.sin(dir);
        const q = [];
        for (let n = 0; n < 22; n++) {
          const ahead = 2.6 + Math.floor(n / 6) * 0.75 + R() * 0.3;
          const across = ((n % 6) - 2.5) * 0.75 + (R() - 0.5) * 0.3;
          const x = w.x + fx * ahead + rx * across, z = w.z + fz * ahead + rz * across;
          q.push({
            x, y: this.groundAt(x, z), z, rot: dir + Math.PI + (R() - 0.5) * 0.8, scale: 0.92 + R() * 0.16,
            jacket: JACKETS[Math.floor(R() * JACKETS.length)], skin: SKINS[Math.floor(R() * SKINS.length)], up: false, hat: R() < 0.5,
          });
        }
        this.queues.push(q);
        break;
      }
    }
    this.foodCount = placed.length;
  }

  // Twee opblaasflessen: bij de kuil en bij start/finish.
  buildInflatables() {
    const t = this.track;
    const w = {}, cc = {};
    for (const [from, to] of [[1500, 1700], [2800, 2960]]) {
      for (let s = from; s < to; s += 6) {
        const k = t.idx(s);
        let done = false;
        for (const side of [1, -1]) {
          t.toWorld(s, side * (t.W[k] / 2 + 10.5), w);
          if (!this.freeSpot(w.x, w.z, 1.8, 7.5)) continue;
          t.toWorld(s, 0, cc);
          this.placeFacing(makeInflatable(), w.x, w.z, cc.x, cc.z, 0.05);
          this.blockers.push({ x: w.x, z: w.z, r: 2.2 });
          done = true;
          break;
        }
        if (done) break;
      }
    }
  }

  // Verre boom- en publiekstegels uit (scheelt honderdduizenden driehoeken).
  update(camPos, time) {
    windUniforms.uTime.value = time;
    this._tileT = (this._tileT ?? 0) - 1;
    if (this._tileT > 0) return;
    this._tileT = 10;
    for (const g of this.treeTiles ?? []) {
      const c = g.userData.center;
      g.visible = Math.hypot(c.x - camPos.x, c.z - camPos.z) < (this.lite ? TREE_VIEW * 0.75 : TREE_VIEW);
    }
    for (const g of this.fanTiles ?? []) {
      const c = g.userData.center;
      g.visible = Math.hypot(c.x - camPos.x, c.z - camPos.z) < (this.lite ? FAN_VIEW * 0.65 : FAN_VIEW);
    }
    for (const g of this.nearTiles ?? []) {
      const c = g.userData.center;
      const near = Math.hypot(c.x - camPos.x, c.z - camPos.z) < NEAR_VIEW;
      if (near !== g.visible) {
        g.visible = near;
        this.setNearTile(g.userData.key, near);
      }
    }
  }
}
