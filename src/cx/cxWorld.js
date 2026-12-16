// De wereld rond het veldritparcours (track.js): terrein dat de baan en de
// zandkuil volgt, de baan zelf als uitgereden strook in de grondshader, linten
// met paaltjes, doekhekken met publiek in de kuil en bij start/finish, een
// dennenbos, de brug en de finishboog.
//
// Terrein: raster van CELL m. Hoogte = inverse-afstandsweging van de
// baanhoogtes (zonder de brugopritten), vlak gelegd onder de baan zelf. Zo
// volgt de grond de GPS-hoogtes van de ronde en wordt de kuil vanzelf een kom.
import * as THREE from 'three';
import { tex } from '../groundMaterial.js';
import { decorTemplates, windUniforms } from '../envModels.js';
import { PIT } from './track.js';

const CELL = 1.5; // m rasterafstand van het terrein
const MARGIN = 80; // m terrein rond de baan
const IDW_R = 45; // m invloedstraal van de baanhoogtes
const TAPE_Y0 = 0.72, TAPE_Y1 = 0.8; // m lint boven de grond
const BANNER_Y0 = 0.05, BANNER_Y1 = 1.0; // m doekhek
const LANE_SKIP = 25; // m: monsters dichterbij langs de ronde zijn dezelfde baan
const TREE_SPACING = 9;
const TREE_TILE = 60; // m tegels voor bomen (zichtbaarheid op afstand)
const TREE_VIEW = 170; // m: verdere tegels uit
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

// Grond: gras zoals het gewone maaiveld (groundMaterial.js), met twee maskers
// als vertex-attributen: aTrack (uitgereden baan: aarde) en aSand (de kuil).
function cxGroundMaterial() {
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
    tMacro: { value: tex('blad_ruis_albedo.jpg', false) },
  };
  mat.onBeforeCompile = (sh) => {
    Object.assign(sh.uniforms, uni);
    sh.vertexShader = sh.vertexShader
      .replace('#include <common>', `#include <common>
        attribute float aTrack; attribute float aSand;
        varying float vTrack; varying float vSand; varying vec3 vGWP;`)
      .replace('#include <worldpos_vertex>', `#include <worldpos_vertex>
        vGWP = (modelMatrix * vec4(transformed, 1.0)).xyz;
        vTrack = aTrack; vSand = aSand;`);
    sh.fragmentShader = sh.fragmentShader
      .replace('#include <common>', `#include <common>
        varying float vTrack; varying float vSand; varying vec3 vGWP;
        uniform sampler2D tDry, tDirt, tMacro;`)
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
        col = mix(col, sand, sd);
        col *= 0.88 + 0.24 * mBig;
        diffuseColor.rgb *= col;`)
      .replace('#include <roughnessmap_fragment>', `#include <roughnessmap_fragment>
        roughnessFactor = mix(roughnessFactor, 0.95, sd);`);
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
function instance(placements, { shadow = true } = {}) {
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
      const im = new THREE.InstancedMesh(o.geometry, o.material, mats.length);
      mats.forEach((pm, i) => im.setMatrixAt(i, m.multiplyMatrices(pm, o.matrixWorld)));
      im.castShadow = shadow;
      im.receiveShadow = true;
      im.computeBoundingSphere();
      g.add(im);
    });
  }
  return g;
}

export class CxWorld {
  constructor(scene, track) {
    this.scene = scene;
    this.track = track;
    this.rand = makeRand(20260104);
    const b = track.bridge;
    const notBridge = (k) => !(b && track.onBridge(k * track.step));
    this.fine = new TrackIndex(track, 6, notBridge); // baan zonder brugopritten
    this.all = new TrackIndex(track, 6); // inclusief brug (voor bomen en linten)
    this.buildTerrain();
    this.buildEdges();
    this.buildCrowd();
    this.buildForest();
    if (b) this.buildBridge();
    this.buildFinish();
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
    geo.setIndex(new THREE.BufferAttribute(idx, 1));
    geo.computeVertexNormals();
    const mesh = new THREE.Mesh(geo, cxGroundMaterial());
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
          if (!this.inOtherLane(p.x, p.z, kk, -0.05)) pt = { x: p.x, z: p.z, y: this.groundAt(p.x, p.z), zone: this.isCrowdZone(kk) };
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
  buildCrowd() {
    const specs = decorTemplates('spectators_lo');
    if (!specs.length) return;
    const t = this.track, R = this.rand;
    const out = [], p = {}, c = {};
    const m = new THREE.Matrix4(), q = new THREE.Quaternion(), e = new THREE.Euler(), sc = new THREE.Vector3();
    for (const side of [1, -1]) {
      for (let k = 0; k < t.N; k += 2) {
        if (!this.isCrowdZone(k) || t.onBridge(k * t.step)) continue;
        const rows = t.S[k] === 2 ? 3 : 2;
        for (let r = 0; r < rows; r++) {
          if (R() < 0.18) continue; // gaten in de haag
          const s = (k + R() * 1.6) * t.step;
          const lat = side * (t.W[k] / 2 + 0.85 + r * 0.95 + R() * 0.3);
          t.toWorld(s, lat, p);
          if (this.inOtherLane(p.x, p.z, k, 0.7)) continue;
          t.toWorld(s, 0, c);
          let tpl = specs[Math.floor(R() * specs.length)];
          if (/duivel|banaan/.test(tpl.name) && R() < 0.75) tpl = specs[Math.floor(R() * specs.length)];
          // model kijkt naar +x: draai die kant naar de baan
          const dx = c.x - p.x, dz = c.z - p.z;
          e.set(0, Math.atan2(-dz, dx) + (R() - 0.5) * 0.7, 0);
          q.setFromEuler(e);
          const s1 = 0.93 + R() * 0.12;
          sc.set(s1, s1, s1);
          m.compose(new THREE.Vector3(p.x, this.groundAt(p.x, p.z), p.z), q, sc);
          out.push({ tpl, matrix: m.clone() });
        }
      }
    }
    this.scene.add(instance(out, { shadow: false }));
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
        if (kmin < 0 || dmin < this.track.W[kmin] / 2 + 4.5 || dmin > 48) continue;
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
        const key = `${Math.floor(px / TREE_TILE)},${Math.floor(pz / TREE_TILE)}`;
        if (!tiles.has(key)) tiles.set(key, []);
        tiles.get(key).push({ tpl, matrix: m.clone() });
      }
    }
    this.treeTiles = [];
    for (const [key, list] of tiles) {
      const [i, j] = key.split(',').map(Number);
      const g = instance(list);
      g.userData.center = new THREE.Vector3((i + 0.5) * TREE_TILE, 0, (j + 0.5) * TREE_TILE);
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
      this.scene.add(instance(out, { shadow: false }));
    }
  }

  // ---------------------------------------------------------------- brug
  // Dek + opritten langs de bovenste baan, met leuning, spandoek opzij en
  // poten tot op de grond.
  buildBridge() {
    const t = this.track, b = t.bridge;
    const pos = [], p = {}, q = {};
    const hw = 1.65, th = 0.35;
    const push = (a, bb, c, d) => pos.push(...a, ...bb, ...c, ...a, ...c, ...d);
    for (let s = b.s0; s < b.s1; s += 1) {
      const s2 = Math.min(b.s1, s + 1);
      const L0 = t.toWorld(s, hw, {}), R0 = t.toWorld(s, -hw, {});
      const L1 = t.toWorld(s2, hw, {}), R1 = t.toWorld(s2, -hw, {});
      const v = (o, dy = 0) => [o.x, o.y + dy, o.z];
      push(v(L0), v(R0), v(R1), v(L1)); // dek boven
      push(v(R0, -th), v(L0, -th), v(L1, -th), v(R1, -th)); // onderkant
      push(v(L0, -th), v(L0), v(L1), v(L1, -th)); // zijkanten
      push(v(R0), v(R0, -th), v(R1, -th), v(R1));
    }
    const geo = new THREE.BufferGeometry();
    geo.setAttribute('position', new THREE.Float32BufferAttribute(pos, 3));
    geo.computeVertexNormals();
    const deckMat = new THREE.MeshStandardMaterial({ color: 0x5b5e63, roughness: 0.75, metalness: 0.35 });
    const deck = new THREE.Mesh(geo, deckMat);
    deck.castShadow = deck.receiveShadow = true;
    this.scene.add(deck);
    // Leuningen (palen + buis) en spandoeken langs het vlakke dek.
    const metal = new THREE.MeshStandardMaterial({ color: 0xb9bec6, roughness: 0.35, metalness: 0.9 });
    const postGeo = new THREE.CylinderGeometry(0.03, 0.03, 1.05, 6);
    postGeo.translate(0, 0.525, 0);
    const postsN = Math.ceil((b.s1 - b.s0) / 1.5) * 2;
    const posts = new THREE.InstancedMesh(postGeo, metal, postsN);
    const mm = new THREE.Matrix4();
    let n = 0;
    const rail = { pos: [] }, banner = { pos: [], uv: [] };
    for (const side of [1, -1]) {
      let prev = null;
      for (let s = b.s0; s <= b.s1; s += 1.5) {
        t.toWorld(s, side * hw, p);
        if (n < postsN) posts.setMatrixAt(n++, mm.makeTranslation(p.x, p.y, p.z));
        if (prev) {
          rail.pos.push(prev.x, prev.y + 1.0, prev.z, p.x, p.y + 1.0, p.z, p.x, p.y + 1.06, p.z,
            prev.x, prev.y + 1.0, prev.z, p.x, p.y + 1.06, p.z, prev.x, prev.y + 1.06, prev.z);
          if (s > b.d0 - 6 && s <= b.d1 + 6) {
            banner.pos.push(prev.x, prev.y - 0.3, prev.z, p.x, p.y - 0.3, p.z, p.x, p.y + 0.55, p.z,
              prev.x, prev.y - 0.3, prev.z, p.x, p.y + 0.55, p.z, prev.x, prev.y + 0.55, prev.z);
            const u = (s - b.d0) / 8;
            banner.uv.push(u - 0.19, 0, u, 0, u, 1, u - 0.19, 0, u, 1, u - 0.19, 1);
          }
        }
        prev = { ...p };
      }
    }
    posts.count = n;
    posts.castShadow = true;
    posts.computeBoundingSphere();
    this.scene.add(posts);
    const rg = new THREE.BufferGeometry();
    rg.setAttribute('position', new THREE.Float32BufferAttribute(rail.pos, 3));
    rg.computeVertexNormals();
    this.scene.add(new THREE.Mesh(rg, new THREE.MeshStandardMaterial({ color: 0xd4202a, roughness: 0.5, side: THREE.DoubleSide })));
    const bg = new THREE.BufferGeometry();
    bg.setAttribute('position', new THREE.Float32BufferAttribute(banner.pos, 3));
    bg.setAttribute('uv', new THREE.Float32BufferAttribute(banner.uv, 2));
    bg.computeVertexNormals();
    this.scene.add(new THREE.Mesh(bg, new THREE.MeshStandardMaterial({ map: bannerTexture(), roughness: 0.85, side: THREE.DoubleSide })));
    // Poten onder het dek tot op de grond.
    const legGeo = new THREE.BoxGeometry(0.25, 1, 0.25);
    legGeo.translate(0, 0.5, 0);
    const legs = new THREE.InstancedMesh(legGeo, deckMat, 8);
    let li = 0;
    for (const s of [b.d0, b.d1, (b.s0 + b.d0) / 2, (b.d1 + b.s1) / 2]) {
      for (const side of [1, -1]) {
        t.toWorld(s, side * (hw - 0.2), q);
        const gy = this.groundAt(q.x, q.z);
        const h = Math.max(0.05, q.y - th - gy);
        legs.setMatrixAt(li++, mm.compose(new THREE.Vector3(q.x, gy, q.z), new THREE.Quaternion(), new THREE.Vector3(1, h, 1)));
      }
    }
    legs.castShadow = true;
    legs.computeBoundingSphere();
    this.scene.add(legs);
  }

  // ------------------------------------------------------- start / finish
  buildFinish() {
    const t = this.track;
    const p = t.sample(0, {});
    // Geblokte finishlijn op de grond.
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
    const tpl = decorTemplates('arches', (a) => a.name === 'A_finish')[0];
    if (tpl) {
      const arch = tpl.clone(true);
      arch.position.set(p.x, p.h, p.z);
      arch.rotation.y = p.yaw + Math.PI;
      arch.scale.setScalar(p.width / 7);
      this.scene.add(arch);
    }
  }

  // Verre boomtegels uit (scheelt honderden bomen per frame).
  update(camPos, time) {
    windUniforms.uTime.value = time;
    this._tileT = (this._tileT ?? 0) - 1;
    if (this._tileT > 0 || !this.treeTiles) return;
    this._tileT = 10;
    for (const g of this.treeTiles) {
      const c = g.userData.center;
      g.visible = Math.hypot(c.x - camPos.x, c.z - camPos.z) < TREE_VIEW;
    }
  }
}
