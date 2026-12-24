// De oneindige wereld: heuvelige weg- en graschunks, Tour de France-decor,
// zones ("parcours van de dag") en obstakels. Alles wordt hergebruikt
// (object pooling + Scrollers) zodat het parcours eindeloos is.
import * as THREE from 'three';
import { Powerups } from './powerups.js';
import { buildRig, disposeObject } from './models.js';
import { hasRiderModel } from './rider.js';
import { BIKES, CHARACTERS } from './data.js';
import { cloneDecor, decorTemplates, mergeStatic, windUniforms } from './envModels.js';
import { GrassField } from './grass.js';
import { cobbleMaterial, groundMaterial, roadMaterial, shoulderMaterial } from './groundMaterial.js';

import { ROAD_W, zoneWidth, rampWidth } from './terrain.js';
import { RNG } from './rng.js';
import { IS_MOBILE } from './touch.js';
export { ROAD_W };

function canvasTexture(w, h, draw) {
  const c = document.createElement('canvas');
  c.width = w;
  c.height = h;
  draw(c.getContext('2d'), w, h);
  const t = new THREE.CanvasTexture(c);
  t.colorSpace = THREE.SRGBColorSpace;
  t.anisotropy = 4;
  return t;
}

function bannerTexture(text, style) {
  return canvasTexture(1024, 140, (g, w, h) => {
    if (style === 'flamme') {
      g.fillStyle = '#d81e05';
    } else if (style === 'polka' || style === 'arrivee') {
      g.fillStyle = '#ffffff';
    } else if (style === 'sprint') {
      g.fillStyle = '#27b04b';
    } else {
      g.fillStyle = '#ffd600';
    }
    g.fillRect(0, 0, w, h);
    if (style === 'arrivee') {
      // Geblokte finish-randen boven en onder.
      const s = 20;
      g.fillStyle = '#111111';
      for (let row = 0; row < 2; row++) {
        for (let x = 0; x < w / s; x++) {
          if ((x + row) % 2 === 0) {
            g.fillRect(x * s, row * s, s, s);
            g.fillRect(x * s, h - s * (row + 1), s, s);
          }
        }
      }
    }
    if (style === 'polka') {
      g.fillStyle = '#e02020';
      for (let y = 0; y < 3; y++) {
        for (let x = 0; x < 22; x++) {
          g.beginPath();
          g.arc(x * 48 + 24 + (y % 2 ? 24 : 0), y * 48 + 24, 9, 0, Math.PI * 2);
          g.fill();
        }
      }
      g.fillStyle = 'rgba(255,255,255,0.85)';
      g.fillRect(60, 20, w - 120, h - 40);
      g.fillStyle = '#c01818';
    } else {
      g.fillStyle = style === 'flamme' || style === 'sprint' ? '#ffffff' : '#111111';
    }
    if (style === 'arrivee') g.fillStyle = '#111111';
    g.font = 'bold 86px "Arial Black", Arial, sans-serif';
    g.textAlign = 'center';
    g.textBaseline = 'middle';
    g.fillText(text, w / 2, h / 2 + 4);
  });
}

function tricolorTexture() {
  return canvasTexture(96, 64, (g) => {
    g.fillStyle = '#0055a4'; g.fillRect(0, 0, 32, 64);
    g.fillStyle = '#ffffff'; g.fillRect(32, 0, 32, 64);
    g.fillStyle = '#ef4135'; g.fillRect(64, 0, 32, 64);
  });
}


// Kartonnen supportersborden — hoe schever en huiseliker, hoe beter.
const SIGN_TEXTS = [
  'ALLEZ\nOPI & OMI', 'GO TERRY\nGO !', 'CHAPEAU !', 'VENGA\nVENGA !',
  'PLUS VITE\nPAPA !', 'TERRY Nº 1',
];

function signTexture(lines) {
  return canvasTexture(256, 128, (g, w, h) => {
    g.fillStyle = '#e8d9b0'; // karton
    g.fillRect(0, 0, w, h);
    g.strokeStyle = 'rgba(120,95,55,0.8)';
    g.lineWidth = 6;
    g.strokeRect(3, 3, w - 6, h - 6);
    g.fillStyle = '#232018';
    g.textAlign = 'center';
    g.textBaseline = 'middle';
    const ls = lines.split('\n');
    g.font = `bold ${ls.length > 1 ? 34 : 40}px "Comic Sans MS", "Chalkboard SE", Arial, sans-serif`;
    ls.forEach((l, i) => g.fillText(l, w / 2, h / 2 + (i - (ls.length - 1) / 2) * 42, w - 24));
  });
}

// Rode rookpluim voor de fakkels (sprite, zachte radial falloff).
function smokeTexture() {
  const t = canvasTexture(64, 64, (g) => {
    const grad = g.createRadialGradient(32, 32, 4, 32, 32, 30);
    grad.addColorStop(0, 'rgba(242,64,48,0.9)');
    grad.addColorStop(0.55, 'rgba(220,52,44,0.45)');
    grad.addColorStop(1, 'rgba(200,40,40,0)');
    g.fillStyle = grad;
    g.fillRect(0, 0, 64, 64);
  });
  return t;
}

// Gevel voor de dorpshuisjes: pleisterwerk, twee ramen met luiken en
// geraniums, en een deur tot aan de plint. Box-UV herhaalt de gevel op elke
// zijde — prima op bermafstand.
function houseTexture(wall, shutter) {
  return canvasTexture(256, 192, (g, w, h) => {
    g.fillStyle = wall;
    g.fillRect(0, 0, w, h);
    g.globalAlpha = 0.07;
    g.fillStyle = '#8a7a60';
    for (let i = 0; i < 40; i++) {
      g.beginPath();
      g.arc(Math.random() * w, Math.random() * h, 4 + Math.random() * 10, 0, Math.PI * 2);
      g.fill();
    }
    g.globalAlpha = 1;
    g.fillStyle = 'rgba(90,80,66,0.5)'; // plint
    g.fillRect(0, h - 18, w, 18);
    for (const cx of [64, 192]) {
      g.fillStyle = '#1d2430';
      g.fillRect(cx - 18, 46, 36, 46);
      g.strokeStyle = '#f5f2ea';
      g.lineWidth = 3;
      g.strokeRect(cx - 18, 46, 36, 46);
      g.beginPath();
      g.moveTo(cx, 46); g.lineTo(cx, 92);
      g.moveTo(cx - 18, 69); g.lineTo(cx + 18, 69);
      g.stroke();
      g.fillStyle = shutter;
      g.fillRect(cx - 30, 46, 11, 46);
      g.fillRect(cx + 19, 46, 11, 46);
      // Geraniums in de vensterbank.
      for (let i = 0; i < 5; i++) {
        g.fillStyle = i % 2 ? '#d8322a' : '#e85a52';
        g.beginPath();
        g.arc(cx - 14 + i * 7, 94, 3, 0, Math.PI * 2);
        g.fill();
      }
    }
    g.fillStyle = shutter;
    g.fillRect(112, h - 64, 32, 46);
    g.fillStyle = '#e8d9b0';
    g.beginPath();
    g.arc(138, h - 42, 2.5, 0, Math.PI * 2); // deurknop
    g.fill();
  });
}

// Uithangbord van de frietkraam.
function foodSignTexture() {
  return canvasTexture(256, 80, (g, w, h) => {
    g.fillStyle = '#d81e05';
    g.fillRect(0, 0, w, h);
    g.strokeStyle = '#ffd600';
    g.lineWidth = 6;
    g.strokeRect(4, 4, w - 8, h - 8);
    g.fillStyle = '#ffd600';
    g.font = '900 46px "Arial Black", Arial, sans-serif';
    g.textAlign = 'center';
    g.textBaseline = 'middle';
    g.fillText('FRITES', w / 2, h / 2 + 2);
  });
}

// Luifel van de camper: vrolijke oranje-witte strepen.
function awningTexture() {
  return canvasTexture(128, 64, (g, w, h) => {
    for (let x = 0; x < w; x += 32) {
      g.fillStyle = '#f0813c';
      g.fillRect(x, 0, 16, h);
      g.fillStyle = '#f6efe2';
      g.fillRect(x + 16, 0, 16, h);
    }
  });
}

function barrierTexture() {
  return canvasTexture(512, 96, (g, w, h) => {
    g.fillStyle = '#e02020';
    g.fillRect(0, 0, w, h);
    g.fillStyle = '#ffffff';
    for (let x = -h; x < w; x += 64) {
      g.beginPath();
      g.moveTo(x, h);
      g.lineTo(x + 32, 0);
      g.lineTo(x + 64, 0);
      g.lineTo(x + 32, h);
      g.fill();
    }
    g.fillStyle = '#111';
    g.font = 'bold 56px "Arial Black", Arial, sans-serif';
    g.textAlign = 'center';
    g.textBaseline = 'middle';
    g.fillText('ALLEZ !', w / 2, h / 2 + 2);
  });
}

// Wolkenpluim: zachte fbm-klonten in een ovaal, boven helder en onder
// grijsblauw (zon van boven), randen met alpha weggezacht.
function cloudTexture() {
  const W = 256, H = 128;
  const c = document.createElement('canvas');
  c.width = W; c.height = H;
  const g = c.getContext('2d');
  for (let i = 0; i < 70; i++) {
    const x = W * (0.18 + Math.random() * 0.64);
    const y = H * (0.3 + Math.random() * 0.45);
    const r = 14 + Math.random() * 34;
    const shade = 200 + Math.round(55 * (1 - y / H)); // onder donkerder
    const grd = g.createRadialGradient(x, y - r * 0.2, 0, x, y, r);
    grd.addColorStop(0, `rgba(${shade + 5},${shade + 5},${shade + 10},0.5)`);
    grd.addColorStop(1, `rgba(${shade},${shade},${shade + 12},0)`);
    g.fillStyle = grd;
    g.beginPath();
    g.arc(x, y, r, 0, Math.PI * 2);
    g.fill();
  }
  const t = new THREE.CanvasTexture(c);
  t.colorSpace = THREE.SRGBColorSpace;
  return t;
}


// Fans kalken namen en aanmoedigingen op het asfalt van de cols.
const ROAD_TEXTS = ['ALLEZ JEF', 'PIEN !!', 'BRAM', 'ALLEZ ALLEZ', 'VAS-Y !', 'TERRY', 'CHAPEAU', 'FORZA', 'GO GO GO', 'TOUR ♥'];
function roadTextTexture(text) {
  const c = document.createElement('canvas');
  c.width = 1024;
  c.height = 256;
  const g = c.getContext('2d');
  g.clearRect(0, 0, c.width, c.height);
  const col = Math.random() < 0.7 ? '#f4f1e6' : Math.random() < 0.5 ? '#ffd83a' : '#e8473c';
  g.fillStyle = col;
  g.font = 'bold 170px "Arial Black", Impact, sans-serif';
  g.textAlign = 'center';
  g.textBaseline = 'middle';
  g.save();
  g.translate(512, 132);
  g.rotate((Math.random() - 0.5) * 0.08);
  g.fillText(text, 0, 0);
  g.restore();
  // verfstructuur: uitgesleten plekken (gaatjes in de alpha)
  g.globalCompositeOperation = 'destination-out';
  for (let i = 0; i < 900; i++) {
    g.globalAlpha = Math.random() * 0.6;
    g.beginPath();
    g.arc(Math.random() * 1024, Math.random() * 256, Math.random() * 5, 0, Math.PI * 2);
    g.fill();
  }
  const t = new THREE.CanvasTexture(c);
  t.colorSpace = THREE.SRGBColorSpace;
  t.anisotropy = 8;
  return t;
}

// Verplaatst een vaste set objecten steeds vooruit zodra de speler ze passeert.
class Scroller {
  constructor(scene, count, spacing, makeFn, placeFn, startZ = 0) {
    this.spacing = spacing;
    this.total = count * spacing;
    this.placeFn = placeFn;
    this.items = [];
    for (let i = 0; i < count; i++) {
      const obj = makeFn(i);
      scene.add(obj);
      const z = startZ + i * spacing;
      placeFn(obj, z, i);
      this.items.push({ obj, z, vis: obj.visible });
    }
  }

  // ahead: verder vooruit dan dit (m) niet tekenen. placeFn zet zelf
  // `visible` (uitdunnen per zone); dat bewaren we in it.vis.
  update(playerZ, behind = 35, ahead = Infinity) {
    for (const it of this.items) {
      if (it.z < playerZ - behind) {
        it.z += this.total;
        this.placeFn(it.obj, it.z);
        it.vis = it.obj.visible;
      }
      if (ahead !== Infinity) it.obj.visible = it.vis && it.z - playerZ < ahead;
    }
  }
}

const ARCH_TEXTS = [
  ['TOUR DE FRANCE', 'tdf'],
  ['FLAMME ROUGE — 1 KM', 'flamme'],
  ['VIVE LE VÉLO', 'tdf'],
  ['ALLEZ ALLEZ ALLEZ', 'flamme'],
  ['SOUVENIR HENRI DESGRANGE', 'tdf'],
  ['CHAPEAU !', 'polka'],
];

const BERG_TEXTS = ['COL DU TERRY — 9%', 'MONT VENTOUX 12 KM', "ALPE D'HUEZ — 21 BENDS", 'CÔTE DE BASISBEELD — 7%'];

// ─── Ambiance: gekozen bij runstart, middag = huidige look ───
export const AMBIANCES = [
  { id: 'middag', weight: 3, sky: 0x8ec9f0, fog: 0xbcd8ee, fogNear: 70, fogFar: 460, sun: 0xfff3d6, sunI: 1.7, sunPos: [25, 45, -15], hemiSky: 0xcfe4ff, hemiGnd: 0x4f7a3f, hemiI: 0.85, haze: 0.00085 },
  { id: 'ochtend', weight: 2, sky: 0x9cc8e6, fog: 0xe3d3ae, fogNear: 60, fogFar: 420, sun: 0xffe2a8, sunI: 1.55, sunPos: [45, 14, -15], hemiSky: 0xf0e2c4, hemiGnd: 0x5a7a40, hemiI: 0.75, haze: 0.0014 },
  { id: 'avond', weight: 2, sky: 0xf0a868, fog: 0xecb98e, fogNear: 65, fogFar: 400, sun: 0xffb26b, sunI: 1.45, sunPos: [-44, 10, -12], hemiSky: 0xffd2a4, hemiGnd: 0x6a5a38, hemiI: 0.70, haze: 0.0011 },
  { id: 'grijs', weight: 1, sky: 0xb6c3cf, fog: 0xc4ced8, fogNear: 55, fogFar: 380, sun: 0xe9edf3, sunI: 0.95, sunPos: [20, 50, -10], hemiSky: 0xd2dae2, hemiGnd: 0x59704a, hemiI: 1.05, haze: 0.0024 },
  // Regen: laaghangend wolkendek, weinig licht, zware nevel; rain = hoe hard
  // het regent (rainfall.js, natte weg, opspattend water, geluid).
  { id: 'regen', weight: 1, rain: 1, sky: 0x9aa6b2, fog: 0xaab4be, fogNear: 45, fogFar: 320, sun: 0xdfe5ec, sunI: 0.62, sunPos: [15, 52, -10], hemiSky: 0xc4ccd6, hemiGnd: 0x4c5f44, hemiI: 1.2, haze: 0.004 },
];

// ─── Zones: het parcours als lazy plan {type, start, end, fx} ───
export const ZONES = {
  etappe: { len: [500, 900], minDist: 0, weight: 5, fx: { w: {}, spacing: 1.0, cluster: 0.18 } },
  publiek: { len: [280, 460], minDist: 400, weight: 3, fx: { w: { barrier: 3, cones: 2, pave: 0 }, spacing: 0.9, cluster: 0.25 }, toast: 'WALL OF FANS !' },
  kasseien: { len: [180, 280], minDist: 800, weight: 2, fx: { w: { pave: 8, hay: 0.3, log: 0, barrier: 0, ducks: 0, banana: 0, pileup: 0, bear: 0 }, spacing: 0.3, cluster: 0 }, toast: 'SECTEUR PAVÉ !', banner: ['SECTEUR PAVÉ', 'polka'] },
  // Zijwind: de beschutting ligt schuin achter je voorganger (waaier), in de
  // wind kost het meer. De richting (zone.cross = ±1) wisselt per zone.
  wind: { len: [380, 600], minDist: 900, weight: 1.6, fx: { w: { barrier: 0, pileup: 0, pave: 0 }, spacing: 1.7, cluster: 0, drag: 1.1 } },
  sprint: { len: [300, 450], minDist: 1200, weight: 1.5, fx: { w: { cones: 1.5, barrier: 0.5, log: 0, pave: 0 }, spacing: 1.6, cluster: 0, drag: 0.8 }, toast: 'SPRINT INTERMÉDIAIRE !', banner: ['SPRINT', 'sprint'] },
};
const SPECIALS = ['publiek', 'kasseien', 'sprint', 'wind'];

// Alleen de course-stream schrijft (extend); iedereen leest via zoneAt.
// Elke zone heeft een wegbreedte w (aparte rng-stream, zodat de zonereeks
// per seed gelijk blijft) en de breedte van de vorige zone w0 voor de overgang.
class Course {
  // dense (etappes): kortere tussenstukken en na elk tussenstuk een speciale
  // zone, met voorrang voor soorten die nog niet geweest zijn. Zo komt in een
  // etappe van een paar kilometer alles voorbij (zijwind, sprint, kasseien,
  // publiek); het oneindige parcours houdt zijn rustiger opbouw.
  constructor(rng, widthRng = new RNG(1), dense = false) {
    this.dense = dense;
    this.seen = new Set();
    this.rng = rng;
    this.widthRng = widthRng;
    this.zones = [{ type: 'etappe', start: 0, end: 600, fx: ZONES.etappe.fx, bannered: false, cross: 0, w0: ROAD_W, w: ROAD_W }];
    this.cursor = 0;
    this.lastSpecial = null;
  }

  last() { return this.zones[this.zones.length - 1]; }

  extend() {
    const prev = this.last();
    let type = 'etappe';
    let len;
    if (prev.type !== 'etappe') {
      // Verplichte etappe-buffer na elke speciale zone.
      len = this.dense ? this.rng.range(170, 280) : this.rng.range(250, 450);
    } else {
      // Gewogen keuze; etappe-gewicht daalt na verloop, nooit 2× dezelfde
      // speciale zone achtereen, minDist als introductie-trap.
      const dense = this.dense;
      const etW = dense ? 0 : 5 - Math.min(1.5, (prev.end / 5000) * 1.5);
      const ok = (t) => ZONES[t].minDist * (dense ? 0.4 : 1) <= prev.end && t !== this.lastSpecial;
      const wOf = (t) => ZONES[t].weight * (dense && !this.seen.has(t) ? 4 : 1);
      let total = etW;
      for (const t of SPECIALS) if (ok(t)) total += wOf(t);
      let roll = this.rng.next() * total - etW;
      if (roll > 0) {
        for (const t of SPECIALS) {
          if (!ok(t)) continue;
          roll -= wOf(t);
          if (roll <= 0) { type = t; break; }
        }
      }
      this.seen.add(type);
      len = this.rng.range(ZONES[type].len[0], ZONES[type].len[1]);
      if (type !== 'etappe') this.lastSpecial = type;
    }
    this.zones.push({
      type, start: prev.end, end: prev.end + len, fx: ZONES[type].fx, bannered: false,
      cross: type === 'wind' ? (Math.floor(prev.end) % 2 ? 1 : -1) : 0,
      w0: prev.w, w: zoneWidth(type, this.widthRng, prev.end),
    });
  }

  // Wegbreedte op z. Zoekt zonder te prunen of de cursor te verzetten: de
  // wegchunks vragen tot ~850 m vooruit, verder dan zoneAt aankan.
  widthAt(z) {
    while (z >= this.last().end) this.extend();
    const zs = this.zones;
    if (z < zs[0].start) return zs[0].w0;
    for (let i = zs.length - 1; i >= 0; i--) {
      if (zs[i].start <= z) return rampWidth(zs[i].w0, zs[i].w, zs[i].start, z);
    }
    return ROAD_W;
  }

  // Meerdere lezers op verschillende z: cursor mag kort terugzoeken.
  zoneAt(z) {
    while (z >= this.last().end) this.extend();
    // Prune ver gepasseerde zones (readers spreiden max ~500 m rond de speler,
    // dus 800 m marge is veilig); houdt array en nextSpecialIn-scan O(1).
    while (this.zones.length > 2 && this.cursor > 0 && this.zones[1].end < z - 800) {
      this.zones.shift();
      this.cursor--;
    }
    let c = Math.min(this.cursor, this.zones.length - 1);
    while (c > 0 && this.zones[c].start > z) c--;
    while (this.zones[c].end <= z) c++;
    this.cursor = c;
    return this.zones[c];
  }

  // Eerste speciale zone met start in [a, b], anders null.
  nextSpecialIn(a, b) {
    while (this.last().end < b) this.extend();
    for (let i = 0; i < this.zones.length; i++) {
      const zn = this.zones[i];
      if (zn.start > b) break;
      if (zn.type !== 'etappe' && zn.start >= a) return zn;
    }
    return null;
  }
}

// lat = hoe het obstakel dwars op de weg ligt (de speler kan sturen):
//   full: over de hele breedte — springen;
//   gap:  laat aan één kant een gat van 2.1-2.9 m — springen of eromheen;
//   free: smal, ergens op de weg;
//   move: loopt over de weg, de game leest xa/xb per frame (anim*).
// span = [links, rechts] in lokale x (m), de breedte van het model.
const OB_DEFS = {
  hay: { h: 0.8, d: 1.0, weight: 3, minDist: 0, lat: 'gap', span: [-2.75, 2.9] },
  cones: { h: 0.5, d: 0.6, weight: 2, minDist: 0, lat: 'gap', span: [-1.7, 1.7] },
  log: { h: 0.64, d: 0.7, weight: 2, minDist: 350, lat: 'full' },
  barrier: { h: 0.85, d: 0.3, weight: 1.5, minDist: 700, lat: 'full' },
  pave: { h: 0.05, d: 10, weight: 1.7, minDist: 500, pave: true, lat: 'full' },
  // De pretobstakels: overstekende eendjes, een bananenpak dat oversteekt en
  // valt, een valpartij van 3-5 renners en (heel af en toe) een beer.
  ducks: { h: 0.45, d: 0.9, weight: 1.6, minDist: 250, lat: 'move' },
  banana: { h: 0.7, d: 0.6, weight: 1.2, minDist: 500, lat: 'move' },
  pileup: { h: 0.75, d: 2.4, weight: 1.2, minDist: 700, lat: 'gap', span: [-2.3, 2.3] },
  bear: { h: 0.88, d: 0.9, weight: 1.0, minDist: 900, lat: 'free', span: [-0.55, 0.55] },
};

class Obstacles {
  constructor(scene, rng, course, terrain) {
    this.scene = scene;
    this.rng = rng;
    this.course = course;
    this.terrain = terrain;
    this.active = [];
    this.pool = {};
    this.nextZ = 120;
    this.justClustered = false;
    this.mats = {
      hay: new THREE.MeshStandardMaterial({ color: 0xd9b45b, roughness: 1 }),
      hayEnd: new THREE.MeshStandardMaterial({ color: 0xc29a3f, roughness: 1 }),
      log: new THREE.MeshStandardMaterial({ color: 0x6b4a2f, roughness: 0.9 }),
      logEnd: new THREE.MeshStandardMaterial({ color: 0xa8845c, roughness: 0.9 }),
      cone: new THREE.MeshStandardMaterial({ color: 0xff6a00, roughness: 0.7 }),
      barrier: new THREE.MeshStandardMaterial({ map: barrierTexture(), roughness: 0.8 }),
      pave: cobbleMaterial(),
      post: new THREE.MeshStandardMaterial({ color: 0xdddddd, roughness: 0.8 }),
      // Pretobstakels (gedeeld, zodat gepoolde objecten niets lekken)
      fur: new THREE.MeshStandardMaterial({ color: 0x7a4a26, roughness: 1 }),
      furDark: new THREE.MeshStandardMaterial({ color: 0x5b3319, roughness: 1 }),
      snout: new THREE.MeshStandardMaterial({ color: 0xcfa06a, roughness: 0.9 }),
      duckY: new THREE.MeshStandardMaterial({ color: 0xf7d354, roughness: 0.8 }),
      duckW: new THREE.MeshStandardMaterial({ color: 0xfdf6da, roughness: 0.8 }),
      beak: new THREE.MeshStandardMaterial({ color: 0xf07818, roughness: 0.7 }),
      banana: new THREE.MeshStandardMaterial({ color: 0xffd93b, roughness: 0.65 }),
      suit: new THREE.MeshStandardMaterial({ color: 0x2b2417, roughness: 0.9 }),
      lycra: new THREE.MeshStandardMaterial({ color: 0x17181c, roughness: 0.8 }),
      jerseys: [0xd62828, 0x1e50c8, 0x27b04b, 0xeceff4, 0xf77f00].map(
        (c) => new THREE.MeshStandardMaterial({ color: c, roughness: 0.7 })
      ),
    };
  }

  build(id) {
    const g = new THREE.Group();
    g.rotation.order = 'YXZ'; // eerst yaw (bocht), dan pitch (kasseienstrip op helling)
    // Realistische modellen uit props.glb (zelfde afmetingen als de
    // botsingsmaten in OB_DEFS); anders de primitieven hieronder.
    const prop = (name) => decorTemplates('props', (t) => t.name === name)[0];
    const MODEL = { hay: 'P_hooibalen', log: 'P_boomstam', barrier: 'P_wegafzetting' };
    // Hooibalen iets smaller dan de weg, zodat er naast een gat overblijft.
    if (id === 'hay') g.scale.x = 0.85;
    if (MODEL[id] && prop(MODEL[id])) {
      g.add(cloneDecor(prop(MODEL[id])));
      return g;
    }
    // Pionnen: rij van 4 over 3 m (span ±1.7 incl. voet).
    if (id === 'cones' && prop('P_pionnen')) {
      for (let i = 0; i < 4; i++) {
        const cone = cloneDecor(prop('P_pionnen'));
        cone.position.set(-1.5 + i, 0, (i % 2) * 0.3);
        cone.rotation.y = i * 1.3;
        g.add(cone);
      }
      return g;
    }
    if (id === 'hay') {
      for (const x of [-2.2, 0, 2.2]) {
        const b = new THREE.Mesh(new THREE.BoxGeometry(2.1, 0.8, 1.0), this.mats.hay);
        b.position.set(x, 0.4, 0);
        g.add(b);
        const band = new THREE.Mesh(new THREE.BoxGeometry(2.12, 0.82, 0.2), this.mats.hayEnd);
        band.position.set(x, 0.4, 0);
        g.add(band);
      }
    } else if (id === 'log') {
      const log = new THREE.Mesh(new THREE.CylinderGeometry(0.32, 0.32, ROAD_W + 0.4, 12), this.mats.log);
      log.rotation.z = Math.PI / 2;
      log.position.y = 0.32;
      g.add(log);
      for (const s of [-1, 1]) {
        const end = new THREE.Mesh(new THREE.CylinderGeometry(0.33, 0.33, 0.06, 12), this.mats.logEnd);
        end.rotation.z = Math.PI / 2;
        end.position.set(s * (ROAD_W / 2 + 0.2), 0.32, 0);
        g.add(end);
      }
    } else if (id === 'cones') {
      for (let i = 0; i < 4; i++) {
        const cone = new THREE.Mesh(new THREE.ConeGeometry(0.19, 0.5, 10), this.mats.cone);
        cone.position.set(-1.5 + i, 0.25, (i % 2) * 0.3);
        g.add(cone);
      }
    } else if (id === 'barrier') {
      const panel = new THREE.Mesh(new THREE.BoxGeometry(ROAD_W - 0.4, 0.7, 0.12), this.mats.barrier);
      panel.position.y = 0.6;
      g.add(panel);
      for (const x of [-2.8, 0, 2.8]) {
        const post = new THREE.Mesh(new THREE.BoxGeometry(0.08, 0.95, 0.08), this.mats.post);
        post.position.set(x, 0.48, 0);
        g.add(post);
      }
    } else if (id === 'pave') {
      // Dikke strip (0.24, top op +0.08): max sagitta over ±5 m is ~0.05 en de
      // weg ligt 0.02 hoger — marge 0.06 houdt de strip overal boven het asfalt.
      const strip = new THREE.Mesh(new THREE.BoxGeometry(ROAD_W, 0.24, 10), this.mats.pave);
      strip.position.y = -0.04;
      g.add(strip);
    } else if (id === 'ducks') {
      // Moeder eend + vier kuikens, gebouwd kijkend naar +x; de actor-groep
      // waggelt in update() heen en weer over de weg.
      const actor = new THREE.Group();
      g.userData.actor = actor;
      g.userData.ducks = [];
      for (let i = 0; i < 5; i++) {
        const duck = new THREE.Group();
        const big = i === 0;
        const bodyMat = big ? this.mats.duckW : this.mats.duckY;
        const s = big ? 1 : 0.55;
        const body = new THREE.Mesh(new THREE.SphereGeometry(0.16 * s, 9, 7), bodyMat);
        body.scale.set(1.35, 1, 1);
        body.position.y = 0.17 * s;
        duck.add(body);
        const head = new THREE.Mesh(new THREE.SphereGeometry(0.09 * s, 8, 6), bodyMat);
        head.position.set(0.16 * s, 0.36 * s, 0);
        duck.add(head);
        const beak = new THREE.Mesh(new THREE.ConeGeometry(0.035 * s, 0.09 * s, 6), this.mats.beak);
        beak.rotation.z = -Math.PI / 2;
        beak.position.set(0.27 * s, 0.35 * s, 0);
        duck.add(beak);
        duck.position.x = -i * 0.42; // kuikens dribbelen achter mama aan
        actor.add(duck);
        g.userData.ducks.push(duck);
      }
      g.add(actor);
    } else if (id === 'banana') {
      // Persoon in bananenpak, pivot bij de voeten (valt om rond de origin).
      const actor = new THREE.Group();
      g.userData.actor = actor;
      // Liefst de echte bananenfan uit het publiek; hij kijkt naar +x, de
      // looprichting over de weg, en valt dus voorover (animBanana).
      const fan = decorTemplates('spectators', (t) => /banaan/.test(t.name))[0];
      if (fan) {
        actor.add(cloneDecor(fan));
        g.add(actor);
        return g;
      }
      const suit = new THREE.Mesh(new THREE.CapsuleGeometry(0.24, 0.7, 4, 10), this.mats.banana);
      suit.scale.set(0.8, 1, 0.62);
      suit.position.y = 0.72;
      suit.rotation.z = 0.16; // kenmerkende bananenkromming
      actor.add(suit);
      // Gezichtsgat + armen + benen in het zwart.
      const face = new THREE.Mesh(new THREE.SphereGeometry(0.085, 8, 6), this.mats.suit);
      face.scale.set(1, 1.25, 0.5);
      face.position.set(0.03, 0.95, -0.13); // gezicht naar de naderende renner
      actor.add(face);
      for (const s of [-1, 1]) {
        const arm = new THREE.Mesh(new THREE.CapsuleGeometry(0.035, 0.24, 3, 6), this.mats.suit);
        arm.position.set(s * 0.24, 0.78, 0);
        arm.rotation.z = -s * 1.9; // armen wijd — rennen!
        actor.add(arm);
        const leg = new THREE.Mesh(new THREE.CapsuleGeometry(0.045, 0.24, 3, 6), this.mats.suit);
        leg.position.set(s * 0.08, 0.17, 0);
        actor.add(leg);
      }
      g.add(actor);
    } else if (id === 'pileup') {
      // Valpartij: 3-5 gevallen renners met fietsen plat op het asfalt —
      // de echte renner- en fietsmodellen (buildRig), op hun zij, nog in de
      // pedalen, met willekeurige trui en fiets.
      const n = 3 + Math.floor(this.rng.next() * 3);
      if (hasRiderModel()) {
        for (let i = 0; i < n; i++) {
          const ch = CHARACTERS[Math.floor(this.rng.next() * CHARACTERS.length)];
          const bk = BIKES[Math.floor(this.rng.next() * BIKES.length)];
          const rig = buildRig(ch, bk);
          rig.userData.animate(0, { phase: this.rng.next() * Math.PI * 2, speed: 0 });
          rig.rotation.z = (this.rng.next() < 0.5 ? 1 : -1) * Math.PI * 0.47;
          rig.position.y = 0.22;
          const u = new THREE.Group();
          u.add(rig);
          u.position.set(-1.3 + (i * 2.6) / Math.max(1, n - 1) + this.rng.range(-0.2, 0.2), 0, this.rng.range(-0.9, 0.9));
          u.rotation.y = this.rng.next() * Math.PI * 2;
          g.add(u);
        }
        return g;
      }
      for (let i = 0; i < n; i++) {
        const u = new THREE.Group();
        const jer = this.mats.jerseys[Math.floor(this.rng.next() * this.mats.jerseys.length)];
        // Fiets op zijn kant: twee platte wielen + framebuis.
        for (const [wx, wz] of [[0.34, 0], [-0.34, 0.14]]) {
          const wheel = new THREE.Mesh(new THREE.TorusGeometry(0.28, 0.025, 8, 20), this.mats.lycra);
          wheel.rotation.x = Math.PI / 2;
          wheel.position.set(wx, 0.05, wz);
          u.add(wheel);
        }
        const frame = new THREE.Mesh(new THREE.BoxGeometry(0.62, 0.035, 0.07), jer);
        frame.position.set(0, 0.08, 0.06);
        frame.rotation.y = 0.25;
        u.add(frame);
        // Renner plat naast de fiets, benen gebogen.
        const body = new THREE.Mesh(new THREE.CapsuleGeometry(0.12, 0.36, 3, 8), jer);
        body.rotation.z = Math.PI / 2;
        body.rotation.y = this.rng.range(-0.5, 0.5);
        body.position.set(0.1, 0.13, 0.5);
        u.add(body);
        const helmet = new THREE.Mesh(new THREE.SphereGeometry(0.09, 8, 6), this.mats.jerseys[(i + 2) % this.mats.jerseys.length]);
        helmet.position.set(0.42, 0.11, 0.55);
        u.add(helmet);
        const leg = new THREE.Mesh(new THREE.CapsuleGeometry(0.05, 0.3, 3, 6), this.mats.lycra);
        leg.rotation.z = Math.PI / 2 - 0.5;
        leg.position.set(-0.25, 0.16, 0.55);
        u.add(leg);
        u.position.set(-1.3 + (i * 2.6) / Math.max(1, n - 1) + this.rng.range(-0.2, 0.2), 0, this.rng.range(-0.9, 0.9));
        u.rotation.y = this.rng.next() * Math.PI * 2;
        g.add(u);
      }
    } else if (id === 'bear') {
      // Beer op vier poten, licht schuin naar de naderende renner gedraaid.
      const bear = new THREE.Group();
      bear.rotation.y = -0.5;
      const body = new THREE.Mesh(new THREE.SphereGeometry(0.42, 12, 10), this.mats.fur);
      body.scale.set(0.8, 0.65, 1.15);
      body.position.y = 0.52;
      bear.add(body);
      const head = new THREE.Mesh(new THREE.SphereGeometry(0.23, 10, 8), this.mats.fur);
      head.position.set(0, 0.76, -0.52); // kop naar -z: kijkt de renner aan
      bear.add(head);
      const snout = new THREE.Mesh(new THREE.SphereGeometry(0.11, 8, 6), this.mats.snout);
      snout.scale.set(1, 0.8, 1.1);
      snout.position.set(0, 0.7, -0.7);
      bear.add(snout);
      for (const s of [-1, 1]) {
        const ear = new THREE.Mesh(new THREE.SphereGeometry(0.075, 6, 5), this.mats.furDark);
        ear.position.set(s * 0.16, 0.95, -0.47);
        bear.add(ear);
        for (const zz of [-0.34, 0.36]) {
          const leg = new THREE.Mesh(new THREE.CylinderGeometry(0.09, 0.11, 0.42, 8), this.mats.furDark);
          leg.position.set(s * 0.24, 0.21, zz);
          bear.add(leg);
        }
      }
      g.add(bear);
    }
    g.traverse((o) => {
      if (o.isMesh) {
        o.castShadow = true;
        o.receiveShadow = true;
      }
    });
    return g;
  }

  spawn(z, dist, fx, time) {
    const ids = Object.keys(OB_DEFS).filter((id) =>
      OB_DEFS[id].minDist <= dist &&
      (fx.w[id] ?? 1) > 0 &&
      !(this.justClustered && id === 'barrier') // hek nooit als cluster-tweede
    );
    if (!ids.length) ids.push('cones');
    const totalW = ids.reduce((s, id) => s + OB_DEFS[id].weight * (fx.w[id] ?? 1), 0);
    let roll = this.rng.next() * totalW;
    let id = ids[0];
    for (const cand of ids) {
      roll -= OB_DEFS[cand].weight * (fx.w[cand] ?? 1);
      if (roll <= 0) { id = cand; break; }
    }
    const def = OB_DEFS[id];
    this.pool[id] = this.pool[id] || [];
    const obj = this.pool[id].pop() ?? this.build(id);
    const oy = this.terrain.heightAt(z);
    // Dwarspositie: gat links of rechts, of vrij ergens op de weg. xa/xb is
    // de bezette strook t.o.v. de wegas (+x = links), voor de botsing. Op een
    // smalle weg is het gat iets kleiner; volle obstakels rekken mee.
    const rw = this.terrain.roadWidthAt(z);
    const half = rw / 2;
    let off = 0;
    if (def.lat === 'gap') {
      const gap = this.rng.range(2.1, 2.9) * Math.min(1, Math.max(0.75, half / 3.5));
      off = this.rng.chance(0.5) ? -half + gap - def.span[0] : half - gap - def.span[1];
    } else if (def.lat === 'free') {
      off = this.rng.range(-(half - 0.9), half - 0.9);
    } else if (def.lat === 'full') {
      obj.scale.x = rw / ROAD_W;
    }
    const xa = def.span ? def.span[0] + off : -Infinity;
    const xb = def.span ? def.span[1] + off : Infinity;
    obj.position.set(this.terrain.curveAt(z) + off, oy, z);
    // Dwars op de bochtige wegas; volledige reset omdat objecten gepoold zijn.
    obj.rotation.set(
      def.pave ? -Math.atan(this.terrain.slopeAt(z)) : 0,
      Math.atan(this.terrain.curveSlopeAt(z)),
      0
    );
    this.scene.add(obj);
    // t0: spawn-tijd voor de geanimeerde obstakels (eendjes, bananenpak);
    // pooled hergebruik herstart zo vanzelf hun act.
    this.active.push({ id, obj, z, xa, xb, lat: def.lat, h: def.h, d: def.d, pave: !!def.pave, counted: false, oy, t0: time });
    return def;
  }

  // Eendjes waggelen heen en weer over de weg, kuikens achter mama aan.
  animDucks(o, time) {
    const tt = time - o.t0;
    const per = 12;
    const ph = (tt % per) / per;
    const fwd = ph < 0.5;
    const lin = fwd ? ph * 2 : (1 - ph) * 2;
    const a = o.obj.userData.actor;
    a.position.x = -2.8 + lin * 5.6;
    a.rotation.y = fwd ? 0 : Math.PI;
    // Kuikens lopen achter mama: de rij strekt zich uit tegen de looprichting in.
    o.xa = fwd ? a.position.x - 1.9 : a.position.x - 0.35;
    o.xb = fwd ? a.position.x + 0.35 : a.position.x + 1.9;
    const ducks = o.obj.userData.ducks;
    for (let i = 0; i < ducks.length; i++) {
      ducks[i].position.y = Math.abs(Math.sin(time * 7 + i * 1.1)) * 0.06;
      ducks[i].rotation.x = Math.sin(time * 7 + i * 1.1) * 0.12;
    }
  }

  // Bananenpak rent de weg over, struikelt en blijft liggen (pivot bij de
  // voeten, dus de val draait om de origin).
  animBanana(o, time) {
    const a = o.obj.userData.actor;
    const age = time - o.t0;
    const WALK = 2.4;
    const FALL = 0.4;
    if (age < WALK) {
      a.position.x = -4.6 + (age / WALK) * 5.5;
      a.rotation.z = Math.sin(time * 10) * 0.14; // rent waggelend over
      o.xa = a.position.x - 0.35;
      o.xb = a.position.x + 0.35;
    } else {
      const f = Math.min(1, (age - WALK) / FALL);
      a.position.x = 0.9 + f * 0.2;
      // Ligt voorover naar +x: van de voeten tot ~1.8 m verder.
      o.xa = 0.8;
      o.xb = a.position.x + f * 1.8 + 0.3;
      a.rotation.z = -f * (Math.PI / 2 - 0.06) + (f >= 1 ? Math.sin(time * 2.2) * 0.015 : 0);
    }
  }

  update(playerZ, time) {
    while (this.nextZ < playerZ + 320) {
      const zone = this.course.zoneAt(this.nextZ);
      const def = this.spawn(this.nextZ, playerZ, zone.fx, time);
      const base = 110 - Math.min(62, (playerZ / 5000) * 62); // de enige dichtheidsbron
      if (!def.pave && !this.justClustered && this.rng.chance(zone.fx.cluster * Math.min(1, playerZ / 3000))) {
        this.nextZ += def.d + this.rng.range(15, 22); // cluster: 2e obstakel kort erna
        this.justClustered = true;
      } else {
        this.nextZ += def.d + base * zone.fx.spacing * this.rng.range(0.7, 1.3);
        this.justClustered = false;
      }
    }
    for (let i = this.active.length - 1; i >= 0; i--) {
      const o = this.active[i];
      if (o.z < playerZ - 25) {
        this.scene.remove(o.obj);
        this.pool[o.id].push(o.obj);
        this.active.splice(i, 1);
      }
    }
    // Levende obstakels animeren (na spawn/despawn, dus alleen actieve).
    for (const o of this.active) {
      if (o.id === 'ducks') this.animDucks(o, time);
      else if (o.id === 'banana') this.animBanana(o, time);
    }
  }

  // Gepoolde obstakels staan buiten de scene en ontsnappen aan
  // disposeObject(scene); hier expliciet opruimen (materialen incl. maps).
  dispose() {
    for (const list of Object.values(this.pool)) {
      for (const obj of list) {
        disposeObject(obj); // respecteert gedeelde templates (fietsen, decor)
      }
    }
    for (const m of Object.values(this.mats)) {
      for (const mm of Array.isArray(m) ? m : [m]) {
        if (mm.map && !mm.map.userData.shared) mm.map.dispose();
        if (mm.bumpMap) mm.bumpMap.dispose();
        mm.dispose();
      }
    }
  }
}

export class World {
  constructor(scene, rng, ambiance, terrain, stage = null) {
    this.scene = scene;
    this.terrain = terrain;
    this.wavers = [];
    this.flares = []; // rode-rook-fakkels in het publiek, geanimeerd in update()
    this.smokeTex = smokeTexture();
    this.signTexes = SIGN_TEXTS.map((t) => signTexture(t));

    // Gescheiden streams: decor mag op wrap-momenten trekken zonder de
    // gameplay-reeks (course/obstakels) te verstoren.
    const decorRng = rng.fork(1);
    this.rand = (a, b) => decorRng.range(a, b);
    this.pick = (arr) => decorRng.pick(arr);
    const rand = this.rand;
    const pick = this.pick;
    const courseRng = rng.fork(2);
    this.course = new Course(courseRng.fork(101), courseRng.fork(104), !!stage);
    // Wegbreedte per zone voor iedereen die terrain.roadWidthAt vraagt.
    terrain.widthFn = (z) => this.course.widthAt(z);

    scene.background = new THREE.Color(ambiance.sky);
    // Telefoon: mist iets dichterbij, en decor voorbij de mistgrens wordt
    // niet getekend (het is daar toch al volledig in de mist opgelost).
    const fogFar = IS_MOBILE ? ambiance.fogNear + (ambiance.fogFar - ambiance.fogNear) * 0.7 : ambiance.fogFar;
    this.viewAhead = IS_MOBILE ? fogFar : Infinity;
    scene.fog = new THREE.Fog(ambiance.fog, ambiance.fogNear, fogFar);
    this.cloudColor = ambiance.id === 'grijs' || ambiance.rain ? 0xe8ecf0 : 0xffffff;
    this.ambianceId = ambiance.id;

    // ── Wereld-statische weg- en graschunks die het hoogteveld volgen ──
    // De weg volgt óók de bochtige wegas x(z) (curved-vlag); het gras is
    // 500 m breed rond x=0 en hoeft dus niet mee te buigen (max offset ±55 m).
    const roadMat = roadMaterial();
    const grassMat = groundMaterial();
    const placeChunk = (mesh, z) => {
      mesh.position.z = z + 30;
      this.refillChunk(mesh);
    };
    // Weg en berm volgen de wegbreedte per z (edge = extra breedte per kant).
    this.roadChunks = new Scroller(scene, 16, 60, () => this.makeChunk(ROAD_W, 60, roadMat, 0.02, false, true, 0), placeChunk, -120);
    // Grindberm: 1.2 m aan weerszijden, net onder het asfalt (dat ligt erop).
    this.shoulderMat = shoulderMaterial();
    this.shoulders = new Scroller(scene, 16, 60, () => this.makeChunk(ROAD_W + 2.4, 60, this.shoulderMat, 0.012, false, true, 1.2), placeChunk, -120);

    // Op het asfalt gekalkte teksten: op klimmen en in publiekszones.
    this.roadTexts = new Scroller(scene, 6, 70,
      () => {
        const mat = new THREE.MeshStandardMaterial({
          transparent: true, depthWrite: false, roughness: 0.8,
          polygonOffset: true, polygonOffsetFactor: -2, polygonOffsetUnits: -2,
        });
        const plane = new THREE.Mesh(new THREE.PlaneGeometry(4.6, 1.15).rotateX(-Math.PI / 2).rotateY(Math.PI), mat);
        plane.receiveShadow = true;
        const g = new THREE.Group();
        g.rotation.order = 'YXZ';
        g.add(plane);
        g.userData.mat = mat;
        return g;
      },
      (obj, z) => {
        const zf = z + rand(-20, 20);
        const climb = this.terrain.slopeAt(zf) > 0.035;
        obj.visible = climb || this.course.zoneAt(zf).type === 'publiek';
        if (obj.visible) {
          const m = obj.userData.mat;
          if (m.map) m.map.dispose();
          m.map = roadTextTexture(pick(ROAD_TEXTS));
          m.needsUpdate = true;
        }
        const lane = rand(-1.4, 1.4);
        obj.position.set(this.terrain.curveAt(zf) + lane, this.terrain.heightAt(zf) + 0.024, zf);
        obj.rotation.y = Math.atan(this.terrain.curveSlopeAt(zf)) + rand(-0.08, 0.08);
        obj.rotation.x = -Math.atan(this.terrain.slopeAt(zf));
      },
      40
    );
    // Maaiveld: 6 km breed raster dat de bochten volgt en buiten de decorzone
    // oploopt in heuvels (terrain.groundHeight). Zonder dat zag je met de
    // verre nevel de rand van de wereld, of een biljartlaken tot de horizon.
    this.grassChunks = new Scroller(scene, 27, 60, () => this.makeGroundChunk(grassMat), placeChunk, -120);
    // Horizonrok: één grote vlakte ver onder het raster, voor alles voorbij
    // het laatste grondstuk (zit daar al grotendeels in de nevel).
    this.skirt = new THREE.Mesh(new THREE.PlaneGeometry(24000, 24000).rotateX(-Math.PI / 2), grassMat);
    this.skirt.receiveShadow = false;
    scene.add(this.skirt);

    // Bergmassieven en beboste heuvels uit landscape.glb (wereld-verankerd,
    // 0.4-5 km van de weg); zonder dat bestand de oude kegelbergen.
    const massifs = decorTemplates('landscape', (t) => /^M\d/.test(t.name));
    const hills = decorTemplates('landscape', (t) => /^H\d/.test(t.name));
    if (massifs.length) {
      this.mountains = null;
      const placeFar = (min, max, sink, smin, smax) => (obj, z) => {
        const side = rand(0, 1) < 0.5 ? -1 : 1;
        const zf = z + rand(-200, 200);
        const box = obj.userData.model.userData.box;
        const sc = rand(smin, smax);
        obj.scale.setScalar(sc);
        // voorkant (box.max.x) op min..max m van de wegas
        const d = rand(min, max) + box.max.x * sc;
        obj.position.set(side * d + this.terrain.curveAt(zf), this.terrain.heightAt(zf) - sink, zf);
        obj.rotation.y = (side > 0 ? Math.PI : 0) + rand(-0.35, 0.35);
      };
      const mkFar = (list, k) => (i) => {
        const g = new THREE.Group();
        g.userData.model = cloneDecor(list[(i + k) % list.length]);
        g.add(g.userData.model);
        return g;
      };
      this.massifs = new Scroller(scene, 10, 1300, mkFar(massifs, 0), placeFar(1400, 4000, 25, 0.9, 1.5), -2000);
      this.foothills = hills.length
        ? new Scroller(scene, 8, 700, mkFar(hills, 1), placeFar(420, 1400, 12, 0.8, 1.5), -1500)
        : null;
    } else {
      this.buildMountains();
    }
    this.buildClouds();

    // Bomen en struiken langs de route. Niet als losse exemplaren maar in
    // groepen: mini-bosjes in de berm en bomenrijen (Franse allée) langs de
    // weg. Lege stukken berm mogen, maar wáár bomen staan, staan er meerdere.
    // Elke boom is een "slot" (Group) waarin bij elke plaatsing een soort uit
    // vegetation.glb wordt gehangen die bij de plek past: platanen en
    // populieren in rijen, naaldbomen op de cols, loofbomen in de bosjes.
    // Zonder geladen modellen: procedureel groen (makeProcTree).
    const veg = (kinds) => decorTemplates('vegetation', (t) => kinds.includes(t.userData.kind));
    this.veg = {
      rij: veg(['rij']),
      bos: veg(['bos']),
      berg: veg(['berg']),
      struik: veg(['struik']),
      veld: veg(['veld']),
    };
    this.procTreeMats = {
      trunk: new THREE.MeshStandardMaterial({ color: 0x6b4a2f, roughness: 1 }),
      pine: new THREE.MeshStandardMaterial({ color: 0x2d6a34, roughness: 1 }),
      leaf: new THREE.MeshStandardMaterial({ color: 0x4f9a3f, roughness: 1 }),
      bush: new THREE.MeshStandardMaterial({ color: 0x3d7a33, roughness: 1 }),
    };
    const makeTree = () => this.makeTreeSlot();
    // Rijen: vooral platanen (de klassieke Route Nationale), soms populieren
    // of een rij cipressen.
    const rowPick = () => {
      const r = this.veg.rij;
      if (!r.length) return null;
      const roll = rand(0, 1);
      const by = (re) => r.filter((t) => re.test(t.name));
      const list = roll < 0.6 ? by(/plataan/) : roll < 0.85 ? by(/populier/) : by(/cipres/);
      return pick(list.length ? list : r);
    };
    this.trees = new Scroller(scene, 14, 48,
      () => {
        const g = new THREE.Group();
        const row = rand(0, 1) < 0.45; // bomenrij langs de weg vs. mini-bos
        const n = row ? 5 + Math.floor(rand(0, 3)) : 3 + Math.floor(rand(0, 4));
        const step = rand(7.5, 9.5);
        for (let i = 0; i < n; i++) {
          const t = makeTree();
          if (row) {
            t.userData.dx = rand(-0.4, 0.4);
            t.userData.dz = (i - (n - 1) / 2) * step + rand(-0.6, 0.6);
          } else {
            t.userData.dx = rand(-6, 6);
            t.userData.dz = rand(-9, 9);
          }
          g.add(t);
        }
        g.userData.row = row;
        return g;
      },
      (obj, z) => {
        const side = rand(0, 1) < 0.5 ? -1 : 1;
        const zf = z + rand(-10, 10);
        obj.visible = rand(0, 1) < 0.85; // af en toe een kaal stuk berm mag
        const climb = this.terrain.slopeAt(zf) > 0.035;
        // Soort(en) kiezen: één soort per rij, gemengd in een bosje.
        const rowTpl = obj.userData.row ? rowPick() : null;
        for (const t of obj.children) {
          let tpl;
          if (obj.userData.row) tpl = rowTpl;
          else {
            const roll = rand(0, 1);
            const pool = climb
              ? (roll < 0.7 ? this.veg.berg : roll < 0.9 ? this.veg.bos : this.veg.struik)
              : (roll < 0.6 ? this.veg.bos : roll < 0.75 ? this.veg.berg : this.veg.struik);
            tpl = pool.length ? pick(pool) : null;
          }
          this.fillTreeSlot(t, tpl, obj.userData.row ? rand(0.85, 1.05) : rand(0.7, 1.2));
        }
        // Rijen langs de weg (stam ≥ 6.5 m van de as: achter het publiek),
        // bosjes verder de berm in.
        const dist = side * (obj.userData.row ? rand(7.2, 9.0) : rand(15, 28));
        const hz = this.terrain.heightAt(zf);
        obj.position.set(dist + this.terrain.curveAt(zf), hz - 0.05, zf);
        // Hoogte en bocht per boom op de eigen z, anders zweeft een bosje op
        // een helling en prikt een rij in een bocht de weg in.
        for (const t of obj.children) {
          const tz = zf + t.userData.dz;
          t.position.set(
            t.userData.dx + this.terrain.curveAt(tz) - this.terrain.curveAt(zf),
            this.terrain.heightAt(tz) - hz,
            t.userData.dz
          );
        }
      }
    );

    // Bosranden (impostor-strips van 40 m) op de heuvels verderop, zodat de
    // hellingen bebost ogen zonder duizenden echte bomen.
    const bosrand = decorTemplates('vegetation', (t) => t.userData.kind === 'bosrand');
    if (bosrand.length) {
      this.forests = new Scroller(scene, 26, 55,
        () => {
          const g = new THREE.Group();
          for (let i = 0; i < 2; i++) {
            const c = cloneDecor(bosrand[i % bosrand.length]);
            c.userData.dz = i * 38;
            g.add(c);
          }
          return g;
        },
        (obj, z) => {
          const side = rand(0, 1) < 0.5 ? -1 : 1;
          obj.visible = rand(0, 1) < 0.75;
          const dx = side * rand(48, 260);
          for (const c of obj.children) {
            const cz = z + c.userData.dz + rand(-8, 8);
            const cx = this.terrain.curveAt(cz) + dx + rand(-10, 10);
            c.position.set(cx, this.terrain.groundHeight(cx, cz) - 1.0, cz);
            c.rotation.y = Math.atan(this.terrain.curveSlopeAt(cz)) + (side > 0 ? Math.PI : 0) + rand(-0.3, 0.3);
            c.scale.setScalar(rand(0.8, 1.25));
          }
        },
        -100
      );
    }

    // Bermbeplanting: struiken, bloeiende heesters, wilde bloemen en af en toe
    // een lavendelveldje, los tussen de bomen door.
    this.shrubs = new Scroller(scene, 14, 26,
      () => makeTree(),
      (obj, z) => {
        const zf = z + rand(-9, 9);
        const side = rand(0, 1) < 0.5 ? -1 : 1;
        const roll = rand(0, 1);
        const pool = roll < 0.75 ? this.veg.struik : this.veg.veld;
        this.fillTreeSlot(obj, pool.length ? pick(pool) : null, rand(0.8, 1.2));
        obj.visible = rand(0, 1) < 0.8;
        obj.position.set(side * rand(7.2, 12) + this.terrain.curveAt(zf), this.terrain.heightAt(zf) - 0.05, zf);
      }
    );

    // 3D-gras met wind langs de weg (grass.js); vervangt de oude kegelpollen.
    this.grass = new GrassField(scene, terrain, rand);

    // Gebouwen: tien types uit buildings.glb (vakwerkhuizen, kerk, mairie,
    // hoekpand met café, stadsmuur, chalet, mas, weerstation...). Ook hier
    // een slot per plaatsing: wat er komt hangt af van de plek (chalet en
    // weerstation op de cols, het dorp bij publiekszones). Zonder modellen
    // het procedurele huisje.
    const buildings = decorTemplates('buildings');
    this.buildingPrev = null;
    this.houses = new Scroller(scene, 7, 140,
      () => {
        const h = new THREE.Group();
        h.userData.gardenTrees = [];
        for (let k = 0; k < 3; k++) {
          const t = makeTree();
          h.add(t);
          h.userData.gardenTrees.push(t);
        }
        if (!buildings.length) {
          h.userData.building = this.makeHouse();
          h.userData.building.userData.box = new THREE.Box3().setFromObject(h.userData.building);
          h.add(h.userData.building);
        }
        return h;
      },
      (obj, z) => {
        const zf = z + rand(-35, 35);
        const side = rand(0, 1) < 0.5 ? -1 : 1;
        const climb = this.terrain.slopeAt(zf) > 0.035;
        const zone = this.course.zoneAt(zf).type;
        if (buildings.length) {
          if (obj.userData.building) obj.remove(obj.userData.building);
          const tpl = this.pickBuilding(buildings, climb, zone);
          obj.userData.building = cloneDecor(tpl);
          obj.add(obj.userData.building);
        }
        const b = obj.userData.building;
        const box = b.userData.box;
        obj.visible = rand(0, 1) < 0.78;
        // Voorgevel (box.max.x) op 8.5-14 m van de wegas: achter publiek en
        // campers. De fundering steekt 0.6 m de grond in (scheef terrein).
        const gap = rand(8.5, 14) + box.max.x;
        obj.position.set(side * gap + this.terrain.curveAt(zf), this.terrain.heightAt(zf) - 0.45, zf);
        obj.rotation.y = Math.atan(this.terrain.curveSlopeAt(zf)) + rand(-0.12, 0.12) + (side > 0 ? Math.PI : 0);
        // Erfbomen naast/achter het gebouw: buiten de voetafdruk (±z), iets
        // naar achteren (-x) zodat ze nooit voor de gevel of op de weg staan.
        const nTrees = /stadsmuur|weerstation/.test(b.name) ? 0 : Math.floor(rand(0, 4));
        obj.userData.gardenTrees.forEach((t, k) => {
          t.visible = k < nTrees;
          if (!t.visible) return;
          const pool = climb ? this.veg.berg : (rand(0, 1) < 0.7 ? this.veg.bos : this.veg.struik);
          this.fillTreeSlot(t, pool.length ? pick(pool) : null, rand(0.65, 1.0));
          const s = k % 2 === 0 ? 1 : -1;
          t.position.set(
            rand(box.min.x, box.min.x * 0.2),
            0.45,
            s > 0 ? box.max.z + rand(2, 4.5) : box.min.z - rand(2, 4.5)
          );
        });
      },
      120
    );

    // Campers, busjes, caravans en een frietkraam van fans, geparkeerd in de
    // berm met luifel, vlaggen en stoeltjes naar de weg — vooral op de
    // klimmen en bij publiekszones, zoals het hoort bij de Tour.
    const vehicles = decorTemplates('vehicles');
    this.vehiclePrev = null;
    this.vehicles = new Scroller(scene, 6, 200,
      (i) => {
        const v = new THREE.Group();
        v.rotation.order = 'YXZ';
        if (!vehicles.length) {
          v.userData.model = i % 2 === 0 ? this.makeCamper() : this.makeFoodTruck();
          v.userData.model.rotation.set(0, 0, 0);
          v.userData.model.userData.box = new THREE.Box3().setFromObject(v.userData.model);
          v.add(v.userData.model);
        }
        return v;
      },
      (obj, z) => {
        const zf = z + rand(-50, 50);
        const side = rand(0, 1) < 0.5 ? -1 : 1;
        if (vehicles.length) {
          if (obj.userData.model) obj.remove(obj.userData.model);
          let tpl = pick(vehicles);
          if (tpl === this.vehiclePrev && vehicles.length > 1) tpl = pick(vehicles.filter((t) => t !== tpl));
          this.vehiclePrev = tpl;
          obj.userData.model = cloneDecor(tpl);
          obj.add(obj.userData.model);
        }
        obj.visible = this.terrain.slopeAt(zf) > 0.03 ||
          this.course.zoneAt(zf).type === 'publiek' || rand(0, 1) < 0.45;
        // Kampeerspullen (box.max.x) op ≥ 6.6 m van de wegas: achter het publiek.
        const box = obj.userData.model.userData.box;
        obj.position.set(side * (rand(6.6, 8.2) + box.max.x) + this.terrain.curveAt(zf), this.terrain.heightAt(zf) - 0.05, zf);
        // Luifel/kamp staat op +x; draai hem naar de weg toe.
        obj.rotation.y = Math.atan(this.terrain.curveSlopeAt(zf)) + rand(-0.12, 0.12) + (side > 0 ? Math.PI : 0);
        obj.rotation.x = -Math.atan(this.terrain.slopeAt(zf));
      },
      200
    );

    // Zonnebloemvelden (gecentreerd gebouwd zodat de tilt rond het midden draait)
    this.sunflowers = new Scroller(scene, 4, 170,
      () => this.makeSunflowerPatch(),
      (obj, z) => {
        const side = rand(0, 1) < 0.5 ? -1 : 1;
        // Patch is gecentreerd gebouwd (±3.6 m breed): centrum ≥ 8 m houdt de
        // dichtstbijzijnde bloem ruim van de wegrand (3.5 m).
        obj.position.set(side * rand(8, 14) + this.terrain.curveAt(z), this.terrain.heightAt(z) - 0.05, z);
        obj.rotation.x = -Math.atan(this.terrain.slopeAt(z));
      }
    );

    // Juichend publiek met Franse vlaggen. Veel dichter op elkaar dan vroeger;
    // op klimmen (Tour-traditie) staat iederéén langs de weg, op vlakke
    // stukken dunt de haag uit via de visible-vlag.
    this.flagTex = tricolorTexture();
    this.spectators = new Scroller(scene, 10, 45,
      () => this.makeCrowd(),
      (obj, z) => {
        const side = rand(0, 1) < 0.5 ? -1 : 1;
        const zf = z + rand(-8, 8);
        const climb = this.terrain.slopeAt(zf) > 0.035;
        const inPubliek = this.course.zoneAt(zf).type === 'publiek';
        obj.visible = climb || inPubliek || rand(0, 1) < 0.55;
        // Fakkels: bijna altijd in publiekszones, op klimmen de helft.
        if (obj.userData.flare) {
          obj.userData.flare.visible = inPubliek ? rand(0, 1) < 0.85 : climb && rand(0, 1) < 0.5;
        }
        const hz = this.terrain.heightAt(zf);
        obj.position.set(
          side * (climb ? rand(4.2, 5.0) : rand(4.4, 6.2)) + this.terrain.curveAt(zf),
          hz - 0.05,
          zf
        );
        // Voorkant (+x) naar de weg: rechts van de weg een halve slag. Elke
        // toeschouwer kijkt daarbij iets naar de naderende renner (-z) en
        // staat rechtop op zijn eigen stukje helling (baseY).
        obj.rotation.y = side > 0 ? Math.PI : 0;
        for (const p of obj.children) {
          if (p.userData.face === undefined) continue;
          p.rotation.y = side < 0 ? p.userData.face : -p.userData.face;
          const wz = zf + (side > 0 ? -p.position.z : p.position.z);
          p.userData.baseY = this.terrain.heightAt(wz) - hz;
          p.position.y = p.userData.baseY;
        }
      },
      40
    );

    // Publiekshaag: dichte rijen die alleen zichtbaar zijn in publiekszones.
    // Bij een haag hoort bijna altijd rode fakkelrook.
    this.hedges = new Scroller(scene, 12, 12,
      () => this.makeHedgeRow(),
      (obj, z) => {
        obj.visible = this.course.zoneAt(z).type === 'publiek';
        for (const fl of obj.userData.flares) fl.visible = rand(0, 1) < 0.85;
        obj.position.set(this.terrain.curveAt(z), this.terrain.heightAt(z) - 0.05, z);
        obj.rotation.y = Math.atan(this.terrain.curveSlopeAt(z));
        obj.rotation.x = -Math.atan(this.terrain.slopeAt(z));
      }
    );

    // Wegmeubilair en erfafscheidingen uit props.glb, als rijen langs de weg.
    this.propRows = [];
    const propList = (re) => decorTemplates('props', (t) => re.test(t.name));
    const addRow = (opts) => {
      const list = propList(opts.re);
      if (!list.length) return;
      this.propRows.push(new Scroller(scene, opts.count, opts.spacing,
        () => {
          const g = new THREE.Group();
          for (let i = 0; i < opts.n; i++) {
            const c = cloneDecor(list[i % list.length]);
            c.userData.dz = (i - (opts.n - 1) / 2) * opts.step;
            g.add(c);
          }
          return g;
        },
        (obj, z) => {
          const zf = z + rand(-opts.spacing * 0.3, opts.spacing * 0.3);
          obj.visible = opts.visible ? opts.visible(zf) : true;
          const side = opts.side ? opts.side() : (rand(0, 1) < 0.5 ? -1 : 1);
          const dx = side * rand(opts.dx[0], opts.dx[1]);
          obj.position.set(0, 0, 0);
          for (const c of obj.children) {
            const cz = zf + c.userData.dz;
            const cx = this.terrain.curveAt(cz) + dx + (opts.jitter ? rand(-opts.jitter, opts.jitter) : 0);
            c.position.set(cx, this.terrain.groundHeight(cx, cz) - (opts.sink ?? 0.02), cz);
            c.rotation.y = Math.atan(this.terrain.curveSlopeAt(cz)) + (side > 0 ? Math.PI : 0) + (opts.yaw ? rand(-opts.yaw, opts.yaw) : 0);
          }
        },
        opts.behind ?? 40
      ));
    };
    // Witte bermpaaltjes (balises): om de ~50 m, links en rechts om en om.
    let baliseSide = 1;
    addRow({ re: /^P_balise$/, count: 20, spacing: 25, n: 1, step: 0, dx: [4.7, 4.9], side: () => (baliseSide = -baliseSide) });
    // Vangrail langs steile stukken (afdalingen en cols).
    addRow({ re: /^P_vangrail$/, count: 5, spacing: 140, n: 10, step: 4, dx: [5.0, 5.2],
      visible: (zf) => Math.abs(this.terrain.slopeAt(zf)) > 0.045, behind: 60 });
    // Houten weidehek of droge stenen muur langs de velden.
    addRow({ re: /^P_hek_hout$/, count: 4, spacing: 160, n: 8, step: 4, dx: [10, 16],
      visible: () => rand(0, 1) < 0.6, behind: 60 });
    addRow({ re: /^P_stenen_muur$/, count: 4, spacing: 190, n: 7, step: 4, dx: [9, 15],
      visible: () => rand(0, 1) < 0.55, behind: 60 });
    // Ronde balen in het veld.
    addRow({ re: /^P_rondebaal/, count: 5, spacing: 150, n: 4, step: 6, dx: [18, 30], jitter: 4, yaw: 3,
      visible: (zf) => this.terrain.slopeAt(zf) < 0.03 && rand(0, 1) < 0.6, behind: 60 });
    // Vlaggenmast met tricolore in de dorpen (publiekszones).
    addRow({ re: /^P_tricolore_mast$/, count: 3, spacing: 120, n: 1, step: 0, dx: [6.5, 8],
      visible: (zf) => this.course.zoneAt(zf).type === 'publiek' });

    // Spandoek-bogen over de weg; snappen (alleen vooruit) naar zonestarts.
    this.arches = new Scroller(scene, 3, 420,
      (i) => this.makeArch(i),
      (obj, z) => {
        let zf = z;
        const zs = this.course.nextSpecialIn(z, z + 180);
        const banner = zs && !zs.bannered ? ZONES[zs.type].banner : null;
        if (banner && zs.start - 4 > z) {
          zs.bannered = true; // maximaal één boog per zone
          zf = zs.start - 4;
          this.applyBanner(obj, banner[0], banner[1]);
        } else {
          obj.userData.textIndex = (obj.userData.textIndex + 3) % ARCH_TEXTS.length;
          this.setArchText(obj, obj.userData.textIndex);
        }
        obj.position.set(this.terrain.curveAt(zf), this.terrain.heightAt(zf) - 0.05, zf);
        obj.rotation.y = Math.atan(this.terrain.curveSlopeAt(zf));
      },
      45
    );
    // Eerste boog is altijd het Grand Départ
    this.setArchText(this.arches.items[0].obj, -1);

    // Kilometerborden (in etappe-modus in "echte" etappe-kilometers)
    this.kmSigns = new Scroller(scene, 2, 500,
      () => {
        const sign = this.makeSign(1.3, 0.7);
        const stone = decorTemplates('props', (t) => t.name === 'P_kmpaal')[0];
        if (stone) {
          const k = cloneDecor(stone);
          k.position.set(-0.2, 0, 1.6);
          k.rotation.y = Math.PI; // naar de weg (-x vanaf de rechterberm)
          sign.add(k);
        }
        return sign;
      },
      (obj, z) => {
        obj.position.set(this.terrain.roadWidthAt(z) / 2 + 1.2 + this.terrain.curveAt(z), this.terrain.heightAt(z) - 0.05, z);
        obj.rotation.y = Math.atan(this.terrain.curveSlopeAt(z));
        const label = stage ? `${Math.round(z * (stage.km / stage.length))} KM` : `${(z / 1000).toFixed(1)} KM`;
        this.drawSign(obj, label, '#ffffff', '#111111');
      },
      500
    );

    // Bergborden (bolletjes-stijl)
    this.bergSigns = new Scroller(scene, 2, 1300,
      () => this.makeSign(2.0, 0.8),
      (obj, z) => {
        obj.position.set(-(this.terrain.roadWidthAt(z) / 2 + 1.4) + this.terrain.curveAt(z), this.terrain.heightAt(z) - 0.05, z);
        obj.rotation.y = Math.atan(this.terrain.curveSlopeAt(z));
        this.drawSign(obj, pick(BERG_TEXTS), '#ffffff', '#c01818');
      },
      900
    );

    // Finish-boog voor etappes: vast op stage.length, met geblokte banner.
    if (stage) {
      const gz = stage.length;
      const gate = this.makeFinishGate();
      gate.position.set(this.terrain.curveAt(gz), this.terrain.heightAt(gz) - 0.05, gz);
      gate.rotation.y = Math.atan(this.terrain.curveSlopeAt(gz));
      scene.add(gate);
    }

    this.obstacles = new Obstacles(scene, courseRng.fork(102), this.course, terrain);
    this.powerups = new Powerups(scene, courseRng.fork(103), terrain);
  }

  // edge (m): zet de chunk in breedte-modus — elke rand ligt dan op
  // roadWidthAt(z)/2 + edge van de wegas, met u in meters vanaf links.
  makeChunk(width, segsZ, mat, lift, tileU, curved, edge = null) {
    const geo = new THREE.PlaneGeometry(width, 60, 1, segsZ);
    geo.rotateX(-Math.PI / 2); // éénmalig gebakken: lokaal xz-vlak, +y omhoog
    const pos = geo.attributes.position;
    if (edge !== null) geo.setAttribute('aRoadW', new THREE.BufferAttribute(new Float32Array(pos.count), 1));
    if (tileU) {
      // Gras: u-as wereld-verankerd op dezelfde 8 m-tile als de v-as.
      const uv = geo.attributes.uv;
      for (let i = 0; i < pos.count; i++) uv.setX(i, pos.getX(i) / 8);
    }
    const mesh = new THREE.Mesh(geo, mat);
    mesh.userData.lift = lift; // weg 2 cm boven gras: geen z-fighting, geen doorzak
    mesh.userData.curved = curved;
    mesh.userData.edge = edge;
    // Originele lokale x bewaren: refillChunk sheart de weg lateraal langs
    // x(z) en mag niet cumulatief op eerdere offsets stapelen.
    mesh.userData.baseX = Float32Array.from({ length: pos.count }, (_, i) => pos.getX(i));
    mesh.receiveShadow = true;
    mesh.castShadow = false;
    return mesh;
  }

  // Grondraster: kolommen op vaste afstand van de wegas (dicht bij de weg
  // fijn, verder weg grof), 31 rijen over 60 m.
  makeGroundChunk(mat) {
    const near = [];
    for (let x = -44; x <= 44; x += 4) near.push(x);
    const far = [58, 76, 100, 132, 175, 230, 300, 390, 510, 660, 860, 1120, 1450, 1900, 2500, 3000];
    const cols = [...far.map((x) => -x).reverse(), ...near, ...far];
    const rows = 31;
    const nc = cols.length;
    const pos = new Float32Array(nc * rows * 3);
    const uv = new Float32Array(nc * rows * 2);
    const idx = [];
    for (let r = 0; r < rows - 1; r++) {
      for (let c = 0; c < nc - 1; c++) {
        const a = r * nc + c, b = a + 1, d = a + nc, e = d + 1;
        idx.push(a, d, b, b, d, e);
      }
    }
    const geo = new THREE.BufferGeometry();
    geo.setAttribute('position', new THREE.BufferAttribute(pos, 3));
    geo.setAttribute('normal', new THREE.BufferAttribute(new Float32Array(nc * rows * 3), 3));
    geo.setAttribute('uv', new THREE.BufferAttribute(uv, 2));
    geo.setIndex(idx);
    const mesh = new THREE.Mesh(geo, mat);
    mesh.userData.ground = { cols, rows };
    mesh.receiveShadow = true;
    return mesh;
  }

  refillGround(mesh) {
    const { cols, rows } = mesh.userData.ground;
    const g = mesh.geometry;
    const pos = g.attributes.position;
    const uv = g.attributes.uv;
    const nc = cols.length;
    for (let r = 0; r < rows; r++) {
      const lz = -30 + (60 * r) / (rows - 1);
      const wz = mesh.position.z + lz;
      const cx = this.terrain.curveAt(wz);
      for (let c = 0; c < nc; c++) {
        const wx = cols[c] + cx;
        const i = r * nc + c;
        pos.setXYZ(i, wx, this.terrain.groundHeight(wx, wz), lz);
        uv.setXY(i, wx / 8, wz / 8); // wereld-verankerd: 1 tile = 8 m
      }
    }
    // Analytische normalen (centrale differenties op groundHeight): naadloos
    // over chunkgrenzen heen, anders zie je elke 60 m een lichtrand.
    const nor = g.attributes.normal;
    const e = 1.0;
    const tg = this.terrain;
    for (let i = 0; i < pos.count; i++) {
      const x = pos.getX(i), z = mesh.position.z + pos.getZ(i);
      const hx = tg.groundHeight(x + e, z) - tg.groundHeight(x - e, z);
      const hz = tg.groundHeight(x, z + e) - tg.groundHeight(x, z - e);
      const inv = 1 / Math.hypot(hx, 2 * e, hz);
      nor.setXYZ(i, -hx * inv, 2 * e * inv, -hz * inv);
    }
    pos.needsUpdate = uv.needsUpdate = nor.needsUpdate = true;
    g.computeBoundingSphere();
  }

  // Alleen bij (her)plaatsing van een chunk — geen hot-loop werk.
  refillChunk(mesh) {
    if (mesh.userData.ground) { this.refillGround(mesh); return; }
    const g = mesh.geometry;
    const pos = g.attributes.position;
    const nor = g.attributes.normal;
    const uv = g.attributes.uv;
    const lift = mesh.userData.lift;
    const curved = mesh.userData.curved;
    const baseX = mesh.userData.baseX;
    const edge = mesh.userData.edge;
    const aw = g.attributes.aRoadW;
    for (let i = 0; i < pos.count; i++) {
      const wz = mesh.position.z + pos.getZ(i);
      const s = this.terrain.slopeAt(wz);
      const inv = 1 / Math.hypot(1, s);
      if (edge !== null) {
        const w = this.terrain.roadWidthAt(wz);
        const half = w / 2 + edge;
        pos.setX(i, (baseX[i] < 0 ? -half : half) + this.terrain.curveAt(wz));
        uv.setX(i, baseX[i] < 0 ? 0 : 2 * half);
        if (aw) aw.setX(i, w);
      } else if (curved) pos.setX(i, baseX[i] + this.terrain.curveAt(wz));
      pos.setY(i, this.terrain.heightAt(wz) + lift);
      // Analytische normaal: naadloos over chunkgrenzen. Laterale shear laat
      // de normaal ongemoeid (∂P/∂u blijft puur x̂), dus curve-term ontbreekt
      // hier bewust.
      nor.setXYZ(i, 0, inv, -s * inv);
      uv.setY(i, wz / 8); // wereld-verankerd: 1 tile = 8 m
    }
    pos.needsUpdate = nor.needsUpdate = uv.needsUpdate = true;
    if (aw) aw.needsUpdate = true;
    g.computeBoundingSphere(); // anders cullt three.js verplaatste chunks
  }

  makeSunflowerPatch() {
    const n = 48;
    const g = new THREE.Group();
    const stemMat = new THREE.MeshStandardMaterial({ color: 0x3e7a2e, roughness: 1 });
    const headMat = new THREE.MeshStandardMaterial({ color: 0xffc400, roughness: 0.8 });
    const stems = new THREE.InstancedMesh(new THREE.CylinderGeometry(0.02, 0.03, 0.7, 5), stemMat, n);
    const heads = new THREE.InstancedMesh(new THREE.SphereGeometry(0.16, 8, 6), headMat, n);
    const m = new THREE.Matrix4();
    const q = new THREE.Quaternion();
    for (let i = 0; i < n; i++) {
      const x = (i % 8) * 0.95 - 3.33 + this.rand(-0.25, 0.25);
      const z = Math.floor(i / 8) * 0.95 - 3.33 + this.rand(-0.25, 0.25);
      const h = this.rand(0.55, 0.95);
      m.compose(new THREE.Vector3(x, h / 2, z), q, new THREE.Vector3(1, h / 0.7, 1));
      stems.setMatrixAt(i, m);
      m.compose(new THREE.Vector3(x, h + 0.08, z), q, new THREE.Vector3(0.55, 1, 1));
      heads.setMatrixAt(i, m);
    }
    stems.instanceMatrix.needsUpdate = true;
    heads.instanceMatrix.needsUpdate = true;
    g.add(stems, heads);
    return g;
  }

  // Eén toeschouwer: benen, heup, romp, hoofd met haar of pet, en armen die
  // aan de schouder scharnieren zodat ze in update() echt kunnen juichen.
  makePerson() {
    const p = new THREE.Group();
    const shirt = new THREE.MeshStandardMaterial({ color: new THREE.Color().setHSL(this.rand(0, 1), 0.7, 0.55), roughness: 0.8 });
    const pants = new THREE.MeshStandardMaterial({ color: this.pick([0x2b3a55, 0x3a3f47, 0x5b4632, 0x223327, 0x6e7681]), roughness: 0.9 });
    const skin = new THREE.MeshStandardMaterial({ color: this.pick([0xe0ac69, 0xc68642, 0x8d5524, 0xf1c27d]), roughness: 0.8 });
    for (const s of [-1, 1]) {
      const leg = new THREE.Mesh(new THREE.CapsuleGeometry(0.05, 0.22, 3, 6), pants);
      leg.position.set(s * 0.075, 0.19, 0);
      p.add(leg);
    }
    const hips = new THREE.Mesh(new THREE.SphereGeometry(0.13, 8, 6), pants);
    hips.scale.set(1.15, 0.7, 0.9);
    hips.position.y = 0.37;
    p.add(hips);
    const torso = new THREE.Mesh(new THREE.CapsuleGeometry(0.13, 0.3, 3, 8), shirt);
    torso.position.y = 0.6;
    torso.castShadow = true;
    p.add(torso);
    const head = new THREE.Mesh(new THREE.SphereGeometry(0.095, 10, 8), skin);
    head.position.y = 0.95;
    p.add(head);
    // Haar (halve bol) of supporterspet (halve bol + klepje).
    const isCap = this.rand(0, 1) < 0.4;
    const hairMat = new THREE.MeshStandardMaterial({
      color: isCap
        ? new THREE.Color().setHSL(this.rand(0, 1), 0.75, 0.5)
        : this.pick([0x2f2013, 0x151210, 0x6b4a26, 0xb8b4ac, 0xc7952d]),
      roughness: 0.85,
    });
    const hair = new THREE.Mesh(new THREE.SphereGeometry(0.1, 9, 6, 0, Math.PI * 2, 0, Math.PI / 2), hairMat);
    hair.position.y = 0.97;
    p.add(hair);
    if (isCap) {
      const visor = new THREE.Mesh(new THREE.BoxGeometry(0.12, 0.015, 0.08), hairMat);
      visor.position.set(0, 0.99, -0.11); // klepje naar de weg (renner nadert uit -z)
      p.add(visor);
    }
    // Armen: pivot bij de schouder, mesh langs +y — rotation.z beweegt ze.
    // Juichers (70%) hebben de armen omhoog en zwaaien in update(); de rest
    // laat ze rustig hangen.
    const cheering = this.rand(0, 1) < 0.7;
    const arms = [];
    for (const s of [-1, 1]) {
      const shoulder = new THREE.Group();
      shoulder.position.set(s * 0.16, 0.76, 0);
      const arm = new THREE.Mesh(new THREE.CapsuleGeometry(0.035, 0.22, 3, 6), shirt);
      arm.position.y = 0.13;
      shoulder.add(arm);
      const hand = new THREE.Mesh(new THREE.SphereGeometry(0.038, 6, 5), skin);
      hand.position.y = 0.27;
      shoulder.add(hand);
      shoulder.rotation.z = cheering ? -s * this.rand(0.25, 0.7) : -s * this.rand(2.5, 2.9);
      shoulder.userData = { base: shoulder.rotation.z, amp: cheering ? 0.3 : 0.05, o: s > 0 ? 0 : 1.7 };
      p.add(shoulder);
      arms.push(shoulder);
    }
    return { p, arms };
  }

  makeCrowdProcedural() {
    const g = new THREE.Group();
    const n = Math.floor(this.rand(4, 8));
    let flareBuilt = false;
    for (let i = 0; i < n; i++) {
      const { p: person, arms } = this.makePerson();
      // Attribuut: tricolore (35%) of kartonnen bord (23%).
      const roll = this.rand(0, 1);
      if (roll < 0.35) {
        const pole = new THREE.Mesh(
          new THREE.CylinderGeometry(0.015, 0.015, 0.9, 5),
          new THREE.MeshStandardMaterial({ color: 0xb8bec8, roughness: 0.6 })
        );
        pole.position.set(0.16, 1.0, 0);
        person.add(pole);
        const flag = new THREE.Mesh(
          new THREE.PlaneGeometry(0.44, 0.28),
          new THREE.MeshStandardMaterial({ map: this.flagTex, side: THREE.DoubleSide, roughness: 0.9 })
        );
        flag.position.set(0.4, 1.32, 0);
        flag.rotation.y = Math.PI; // voorkant naar de naderende renner (-z)
        person.add(flag);
      } else if (roll < 0.58) {
        const sign = new THREE.Mesh(
          new THREE.PlaneGeometry(0.56, 0.28),
          new THREE.MeshStandardMaterial({ map: this.pick(this.signTexes), side: THREE.DoubleSide, roughness: 0.95 })
        );
        sign.position.set(0, 1.3, 0);
        // Tekstzijde naar de naderende renner (-z), zoals de spandoeken —
        // anders lees je de achterkant gespiegeld.
        sign.rotation.y = Math.PI;
        sign.rotation.z = this.rand(-0.15, 0.15);
        person.add(sign);
        const stick = new THREE.Mesh(
          new THREE.CylinderGeometry(0.012, 0.012, 0.34, 5),
          new THREE.MeshStandardMaterial({ color: 0x8a6a42, roughness: 0.9 })
        );
        stick.position.set(0, 1.08, 0);
        person.add(stick);
      }
      // Hooguit één fakkelman per groep; zichtbaarheid regelt de placeFn.
      if (!flareBuilt && this.rand(0, 1) < 0.25) {
        flareBuilt = true;
        g.userData.flare = this.makeFlare(person);
      }
      person.scale.setScalar(this.rand(1.4, 1.9)); // procedureel poppetje → mensenmaat
      person.rotation.y = -Math.PI / 2 + this.rand(-0.2, 0.2); // gebouwd naar -z, slot kijkt naar +x
      const slot = new THREE.Group();
      slot.add(person);
      slot.position.set(this.rand(-0.9, 0.3), 0, this.rand(-1.8, 1.8));
      slot.userData.face = this.rand(0.1, 0.6);
      g.add(slot);
      this.wavers.push({ g: slot, phase: this.rand(0, Math.PI * 2), arms });
    }
    return g;
  }

  // Publieksgroepje van 4-8 toeschouwers uit spectators.glb (zonder geladen
  // modellen: makeCrowdProcedural). Iedereen kijkt naar +x (de weg); de
  // placeFn draait de groep en elke toeschouwer naar de naderende renner.
  makeCrowd() {
    const specs = decorTemplates('spectators');
    if (!specs.length) return this.makeCrowdProcedural();
    const g = new THREE.Group();
    const n = Math.floor(this.rand(4, 9));
    // Geschud trekken: geen dubbelgangers binnen één groepje.
    const bag = [...specs].sort(() => this.rand(-1, 1));
    let flareBuilt = false;
    for (let i = 0; i < n; i++) {
      const p = cloneDecor(bag[i % bag.length]);
      const arms = p.children.filter((c) => /_Arm[LR]$/.test(c.name));
      // Kartonnen bord voor wie het met twee handen omhoog houdt.
      if (p.userData.sign) {
        const sign = new THREE.Mesh(
          new THREE.PlaneGeometry(0.9, 0.45),
          new THREE.MeshStandardMaterial({ map: this.pick(this.signTexes), side: THREE.DoubleSide, roughness: 0.95 })
        );
        sign.position.fromArray(p.userData.sign);
        sign.rotation.y = Math.PI / 2; // tekstzijde naar +x (de weg)
        sign.rotation.x = this.rand(-0.12, 0.12);
        p.add(sign);
      }
      // Hooguit één fakkel per groep, in een vrije opgeheven hand.
      const free = arms.find((a) => a.userData.free);
      if (!flareBuilt && free && this.rand(0, 1) < 0.3) {
        flareBuilt = true;
        const fl = this.makeFlare(free);
        // makeFlare bouwt de greep rond (0.24, 1.02, 0): schuif die in de hand.
        const [hx, hy, hz] = free.userData.hand;
        fl.position.set(hx - 0.24, hy - 1.0, hz);
        g.userData.flare = fl;
      }
      p.scale.setScalar(this.rand(0.93, 1.05));
      // Voorste rij tot 0.3 m richting de weg, de rest erachter.
      p.position.set(this.rand(-0.9, 0.3), 0, (i - (n - 1) / 2) * 0.72 + this.rand(-0.15, 0.15));
      p.userData.face = this.rand(0.15, 0.75);
      g.add(p);
      this.wavers.push({ g: p, phase: this.rand(0, Math.PI * 2), arms, bounce: p.userData.kid ? 0.16 : 0.1 });
    }
    return g;
  }

  // Rode vuurfakkel in een opgeheven hand: gloeiende tip + drie rook-sprites
  // die in update() cyclisch opstijgen en vervagen.
  makeFlare(person) {
    const fl = new THREE.Group();
    const stick = new THREE.Mesh(
      new THREE.CylinderGeometry(0.016, 0.016, 0.3, 5),
      new THREE.MeshStandardMaterial({ color: 0x2a2c31, roughness: 0.8 })
    );
    stick.position.set(0.24, 1.02, 0);
    stick.rotation.z = -0.35;
    fl.add(stick);
    const tipMat = new THREE.MeshStandardMaterial({
      color: 0xff2a1a, emissive: 0xff3020, emissiveIntensity: 2.4, roughness: 0.4,
    });
    const tip = new THREE.Mesh(new THREE.CylinderGeometry(0.02, 0.018, 0.1, 6), tipMat);
    tip.position.set(0.29, 1.16, 0);
    tip.rotation.z = -0.35;
    fl.add(tip);
    const sprites = [];
    const mats = [];
    const offsets = [];
    for (let i = 0; i < 4; i++) {
      const m = new THREE.SpriteMaterial({ map: this.smokeTex, transparent: true, depthWrite: false, opacity: 0 });
      const s = new THREE.Sprite(m);
      s.position.set(0.31, 1.25, 0);
      fl.add(s);
      sprites.push(s);
      mats.push(m);
      offsets.push(i / 4);
    }
    person.add(fl);
    this.flares.push({ node: fl, tipMat, sprites, mats, offsets, seed: this.rand(0, 10) });
    return fl;
  }

  // Dichte publieksrij links+rechts (x ±4.4) over 12 m, als instanced meshes.
  makeHedgeRow() {
    // Lichte versies voor de dichte, samengevoegde haag (als die er zijn).
    const lo = decorTemplates('spectators_lo');
    const specs = lo.length ? lo : decorTemplates('spectators');
    if (!specs.length) return this.makeHedgeRowProcedural();
    // Dichte rij echte toeschouwers aan beide kanten over 12 m, statisch en
    // samengevoegd tot één mesh per materiaal (een paar draw calls per haag).
    const crowd = new THREE.Group();
    const per = 9;
    const hands = [];
    for (const side of [-1, 1]) {
      for (let i = 0; i < per; i++) {
        // verklede fans (duivel, banaan) zijn de uitzondering, niet de regel
        let tpl = this.pick(specs);
        if (/duivel|banaan/.test(tpl.name) && this.rand(0, 1) < 0.75) tpl = this.pick(specs);
        const p = cloneDecor(tpl);
        const x = side * this.rand(4.1, 4.6) + this.rand(0, 0.5) * side * (i % 2);
        const z = -6 + (i + 0.5) * (12 / per) + this.rand(-0.25, 0.25);
        p.position.set(x, 0, z);
        // naar de weg en een beetje naar de naderende renner (-z)
        const face = this.rand(0.1, 0.6);
        p.rotation.y = side < 0 ? face : Math.PI - face;
        p.scale.setScalar(this.rand(0.93, 1.05));
        crowd.add(p);
        const free = p.children.find((c) => /_Arm[LR]$/.test(c.name) && c.userData.free);
        if (free) hands.push(free);
      }
    }
    // Metalen dranghekken vóór de haag, zoals op de Tour-cols.
    const hek = decorTemplates('props', (t) => /^P_dranghek/.test(t.name));
    if (hek.length) {
      for (const side of [-1, 1]) {
        for (let i = 0; i < 5; i++) {
          const h = cloneDecor(hek[(i + (side > 0 ? 2 : 0)) % hek.length]);
          h.position.set(side * 3.85, 0, -6 + 1.25 + i * 2.5);
          h.rotation.y = side < 0 ? 0 : Math.PI; // voorkant (+x) naar de weg
          crowd.add(h);
        }
      }
    }
    // Fakkel-ankers vóór het samenvoegen uitrekenen (polspositie in haag-ruimte).
    crowd.updateMatrixWorld(true);
    const anchors = hands.map((arm) => arm.localToWorld(new THREE.Vector3().fromArray(arm.userData.hand)));
    const g = mergeStatic(crowd);
    g.rotation.order = 'YXZ'; // eerst de bocht in draaien, dan de helling volgen
    g.userData.flares = [];
    const nf = this.rand(0, 1) < 0.4 ? 2 : 1;
    for (let i = 0; i < nf && anchors.length; i++) {
      const h = anchors.splice(Math.floor(this.rand(0, anchors.length)), 1)[0];
      const fl = this.makeFlare(g);
      fl.position.set(h.x - 0.24, h.y - 1.0, h.z);
      g.userData.flares.push(fl);
    }
    return g;
  }

  makeHedgeRowProcedural() {
    const g = new THREE.Group();
    g.rotation.order = 'YXZ'; // eerst de bocht in draaien, dan de helling volgen
    const n = 16;
    const half = n / 2;
    const bodies = new THREE.InstancedMesh(
      new THREE.CapsuleGeometry(0.16, 0.38, 3, 8),
      new THREE.MeshStandardMaterial({ roughness: 0.8 }),
      n
    );
    const heads = new THREE.InstancedMesh(
      new THREE.SphereGeometry(0.1, 8, 7),
      new THREE.MeshStandardMaterial({ roughness: 0.8 }),
      n
    );
    const m = new THREE.Matrix4();
    const col = new THREE.Color();
    for (let i = 0; i < n; i++) {
      const side = i < half ? -1 : 1;
      const x = side * this.rand(4.15, 4.65);
      const z = -6 + ((i % half) + 0.5) * (12 / half) + this.rand(-0.35, 0.35);
      m.makeTranslation(x, 0.47, z);
      bodies.setMatrixAt(i, m);
      bodies.setColorAt(i, col.setHSL(this.rand(0, 1), 0.7, 0.55));
      m.makeTranslation(x, 0.85, z);
      heads.setMatrixAt(i, m);
      heads.setColorAt(i, col.setHex(this.pick([0xe0ac69, 0xc68642, 0x8d5524, 0xf1c27d])));
    }
    bodies.instanceMatrix.needsUpdate = true;
    heads.instanceMatrix.needsUpdate = true;
    if (bodies.instanceColor) bodies.instanceColor.needsUpdate = true;
    if (heads.instanceColor) heads.instanceColor.needsUpdate = true;
    bodies.castShadow = true;
    g.add(bodies, heads);
    // Elke haag heeft 1-2 fakkelmannen; de placeFn zet ze bijna altijd aan.
    g.userData.flares = [];
    const nf = this.rand(0, 1) < 0.4 ? 2 : 1;
    for (let i = 0; i < nf; i++) {
      const fl = this.makeFlare(g);
      fl.position.set(
        (this.rand(0, 1) < 0.5 ? -1 : 1) * this.rand(4.0, 4.5) - 0.29,
        0,
        this.rand(-5.5, 5.5)
      );
      g.userData.flares.push(fl);
    }
    return g;
  }

  // Boom-slot: lege Group waarin fillTreeSlot per plaatsing een soort hangt.
  makeTreeSlot() {
    const slot = new THREE.Group();
    slot.userData.tree = null;
    return slot;
  }

  // Hangt een clone van template tpl in het slot (null = procedurele boom).
  // Clones delen geometrie: wisselen kost alleen een paar Object3D's.
  fillTreeSlot(slot, tpl, scale) {
    const cur = slot.userData.tree;
    if (!tpl) {
      if (!cur || !cur.userData.proc) {
        if (cur) slot.remove(cur);
        slot.userData.tree = this.makeProcTree();
        slot.add(slot.userData.tree);
      }
    } else if (!cur || cur.userData.tpl !== tpl) {
      if (cur) {
        slot.remove(cur);
        // procedurele boom: eigen geometrie opruimen (materialen zijn gedeeld)
        if (cur.userData.proc) cur.traverse((o) => { if (o.isMesh) o.geometry.dispose(); });
      }
      const t = cloneDecor(tpl);
      t.userData.tpl = tpl;
      slot.userData.tree = t;
      slot.add(t);
    }
    slot.userData.tree.rotation.y = this.rand(0, Math.PI * 2);
    slot.scale.setScalar(scale);
  }

  // Procedureel boompje (kegels of bol op een stam, of een struik) — alleen
  // zolang/als de decor-modellen niet geladen zijn.
  makeProcTree() {
    const { trunk: trunkMat, pine: pineMat, leaf: leafMat, bush: bushMat } = this.procTreeMats;
    const rand = this.rand;
    const t = new THREE.Group();
    t.userData.proc = true;
    t.scale.setScalar(2.2); // modellen zijn op ware grootte, dit boompje niet
    const kind = rand(0, 1);
    if (kind < 0.22) {
      for (let i = 0; i < 3; i++) {
        const blob = new THREE.Mesh(new THREE.SphereGeometry(rand(0.35, 0.55), 8, 6), bushMat);
        blob.scale.y = 0.75;
        blob.position.set(rand(-0.35, 0.35), rand(0.2, 0.4), rand(-0.35, 0.35));
        blob.castShadow = true;
        t.add(blob);
      }
      return t;
    }
    const trunk = new THREE.Mesh(new THREE.CylinderGeometry(0.12, 0.16, 1.2, 7), trunkMat);
    trunk.position.y = 0.6;
    trunk.castShadow = true;
    t.add(trunk);
    if (kind < 0.61) {
      for (let i = 0; i < 3; i++) {
        const cone = new THREE.Mesh(new THREE.ConeGeometry(0.9 - i * 0.22, 1.0, 8), pineMat);
        cone.position.y = 1.3 + i * 0.62;
        cone.castShadow = true;
        t.add(cone);
      }
    } else {
      const blob = new THREE.Mesh(new THREE.SphereGeometry(0.95, 9, 7), leafMat);
      blob.position.y = 1.9;
      blob.castShadow = true;
      t.add(blob);
    }
    return t;
  }

  // Gebouwkeuze per plek: op de cols chalets, een mas of kerk en heel af en
  // toe het weerstation; bij publiekszones het dorp (vakwerk, mairie, café,
  // kerk); onderweg alles behalve het weerstation. Nooit 2× hetzelfde achter
  // elkaar.
  pickBuilding(list, climb, zone) {
    const w = (name) => {
      if (/weerstation/.test(name)) return climb ? 0.6 : 0;
      if (/chalet/.test(name)) return climb ? 3 : 0.6;
      if (climb) return /mas|dorpskerk|stadsmuur/.test(name) ? 1 : 0.25;
      if (zone === 'publiek' || zone === 'sprint') {
        return /vakwerk|roze|smal|mairie|hoekpand|dorpskerk/.test(name) ? 2 : 0.5;
      }
      return 1;
    };
    const cands = list.filter((t) => t !== this.buildingPrev);
    const pool = cands.length ? cands : list;
    let total = 0;
    for (const t of pool) total += w(t.name);
    let roll = this.rand(0, total);
    let chosen = pool[pool.length - 1];
    for (const t of pool) {
      roll -= w(t.name);
      if (roll <= 0) { chosen = t; break; }
    }
    this.buildingPrev = chosen;
    return chosen;
  }

  // Frans dorpshuisje: gevel-texture op een box, piramidedak, schoorsteen.
  makeHouse() {
    const g = new THREE.Group();
    const [wall, shutter, roofC] = this.pick([
      ['#f2e6cf', '#3f6d44', 0xb0563c],
      ['#e9d5bd', '#4a6f9e', 0x99503a],
      ['#f6efe2', '#8a4a3a', 0x5a6170],
    ]);
    const w = this.rand(3.2, 4.6);
    const d = this.rand(3.6, 5.2);
    const hh = this.rand(2.5, 3.1);
    const walls = new THREE.Mesh(
      new THREE.BoxGeometry(w, hh, d),
      new THREE.MeshStandardMaterial({ map: houseTexture(wall, shutter), roughness: 0.95 })
    );
    walls.position.y = hh / 2;
    walls.castShadow = true;
    g.add(walls);
    // Piramidedak: 4-zijdige kegel, 45° gedraaid en naar de voetprint geschaald.
    const roofH = this.rand(1.0, 1.5);
    const roof = new THREE.Mesh(
      new THREE.ConeGeometry(Math.SQRT1_2, 1, 4),
      new THREE.MeshStandardMaterial({ color: roofC, roughness: 1, flatShading: true })
    );
    roof.rotation.y = Math.PI / 4;
    roof.scale.set(w * 1.12, roofH, d * 1.12);
    roof.position.y = hh + roofH / 2;
    roof.castShadow = true;
    g.add(roof);
    const chimney = new THREE.Mesh(
      new THREE.BoxGeometry(0.35, 0.7, 0.35),
      new THREE.MeshStandardMaterial({ color: 0x9a8a76, roughness: 1 })
    );
    chimney.position.set(w * 0.28, hh + roofH * 0.75, d * 0.2);
    g.add(chimney);
    return g;
  }

  // Camper van fans: bak + cabine + wielen + uitgeklapte streepjesluifel
  // (gebouwd aan de +x-kant; de placeFn draait hem naar de weg).
  makeCamper() {
    const g = new THREE.Group();
    g.rotation.order = 'YXZ';
    const white = new THREE.MeshStandardMaterial({ color: 0xf4f2ec, roughness: 0.6 });
    const dark = new THREE.MeshStandardMaterial({ color: 0x23252c, roughness: 0.5 });
    const body = new THREE.Mesh(new THREE.BoxGeometry(2.0, 1.7, 4.2), white);
    body.position.y = 1.25;
    body.castShadow = true;
    g.add(body);
    const cab = new THREE.Mesh(new THREE.BoxGeometry(1.9, 1.0, 1.2), white);
    cab.position.set(0, 0.9, 2.6);
    cab.castShadow = true;
    g.add(cab);
    const windshield = new THREE.Mesh(new THREE.BoxGeometry(1.7, 0.5, 0.06), dark);
    windshield.position.set(0, 1.05, 3.18);
    windshield.rotation.x = 0.25;
    g.add(windshield);
    // Vrolijke bies over de flank.
    const stripe = new THREE.Mesh(new THREE.BoxGeometry(2.04, 0.18, 4.1), new THREE.MeshStandardMaterial({ color: 0xf0813c, roughness: 0.6 }));
    stripe.position.y = 1.05;
    g.add(stripe);
    for (const [x, z] of [[-0.85, -1.4], [0.85, -1.4], [-0.85, 1.9], [0.85, 1.9]]) {
      const wheel = new THREE.Mesh(new THREE.CylinderGeometry(0.34, 0.34, 0.24, 12), dark);
      wheel.rotation.z = Math.PI / 2;
      wheel.position.set(x, 0.34, z);
      g.add(wheel);
    }
    // Luifel op palen, naar de wegkant uitgeklapt.
    const awning = new THREE.Mesh(
      new THREE.PlaneGeometry(1.6, 1.3),
      new THREE.MeshStandardMaterial({ map: awningTexture(), side: THREE.DoubleSide, roughness: 0.9 })
    );
    awning.rotation.x = -Math.PI / 2 + 0.18;
    awning.rotation.y = Math.PI / 2;
    awning.position.set(1.75, 1.95, 0);
    g.add(awning);
    for (const z of [-0.7, 0.7]) {
      const pole = new THREE.Mesh(new THREE.CylinderGeometry(0.02, 0.02, 1.85, 5), dark);
      pole.position.set(2.4, 0.93, z);
      g.add(pole);
    }
    return g;
  }

  // Foodtruck: frietkraam met loket, luifelklep, toonbank en een reuzenfriet
  // op het dak (loket aan de +x-kant; de placeFn draait hem naar de weg).
  makeFoodTruck() {
    const g = new THREE.Group();
    g.rotation.order = 'YXZ';
    const bodyMat = new THREE.MeshStandardMaterial({ color: this.pick([0xf2e3c8, 0xe86a4a, 0xf0c440]), roughness: 0.6 });
    const dark = new THREE.MeshStandardMaterial({ color: 0x23252c, roughness: 0.5 });
    const body = new THREE.Mesh(new THREE.BoxGeometry(2.1, 2.0, 3.4), bodyMat);
    body.position.y = 1.35;
    body.castShadow = true;
    g.add(body);
    for (const [x, z] of [[-0.8, -1.1], [0.8, -1.1], [-0.8, 1.1], [0.8, 1.1]]) {
      const wheel = new THREE.Mesh(new THREE.CylinderGeometry(0.3, 0.3, 0.22, 12), dark);
      wheel.rotation.z = Math.PI / 2;
      wheel.position.set(x, 0.3, z);
      g.add(wheel);
    }
    // Loket: donkere opening + opgeklapte streepjesluifel + toonbank.
    const hatch = new THREE.Mesh(new THREE.BoxGeometry(0.06, 0.8, 2.0), dark);
    hatch.position.set(1.06, 1.7, 0);
    g.add(hatch);
    const flap = new THREE.Mesh(
      new THREE.PlaneGeometry(2.1, 0.9),
      new THREE.MeshStandardMaterial({ map: awningTexture(), side: THREE.DoubleSide, roughness: 0.9 })
    );
    flap.rotation.y = Math.PI / 2;
    flap.rotation.x = -0.9;
    flap.position.set(1.35, 2.35, 0);
    g.add(flap);
    const counter = new THREE.Mesh(new THREE.BoxGeometry(0.35, 0.06, 2.1), bodyMat);
    counter.position.set(1.2, 1.28, 0);
    g.add(counter);
    // Reuzenfriet op het dak.
    const cone = new THREE.Mesh(
      new THREE.ConeGeometry(0.26, 0.55, 8),
      new THREE.MeshStandardMaterial({ color: 0xd81e05, roughness: 0.7 })
    );
    cone.rotation.x = Math.PI;
    cone.position.set(0, 2.65, 0.8);
    g.add(cone);
    const friet = new THREE.MeshStandardMaterial({ color: 0xffd93b, roughness: 0.7 });
    for (let i = 0; i < 5; i++) {
      const f = new THREE.Mesh(new THREE.BoxGeometry(0.07, 0.4, 0.07), friet);
      f.position.set(-0.12 + (i % 3) * 0.12, 2.98, 0.72 + Math.floor(i / 3) * 0.14);
      f.rotation.z = (i - 2) * 0.13;
      g.add(f);
    }
    // FRITES-bord op de flank.
    const sign = new THREE.Mesh(
      new THREE.PlaneGeometry(1.7, 0.5),
      new THREE.MeshStandardMaterial({ map: foodSignTexture(), roughness: 0.8 })
    );
    sign.rotation.y = Math.PI / 2;
    sign.position.set(1.07, 2.6, 0);
    g.add(sign);
    return g;
  }

  // Finish-boog voor etappes: rode pilaren, geblokte ARRIVÉE-banner, vlaggen.
  makeFinishGate() {
    const fg = this.makeModelArch(['A_finish']);
    if (fg) {
      this.showArchModel(fg, 'A_finish');
      fg.userData.banner.material.map = bannerTexture('ARRIVÉE', 'arrivee');
      return fg;
    }
    const g = new THREE.Group();
    const pillarMat = new THREE.MeshStandardMaterial({ color: 0xd81e05, roughness: 0.6 });
    for (const s of [-1, 1]) {
      const p = new THREE.Mesh(new THREE.BoxGeometry(0.5, 4.6, 0.5), pillarMat);
      p.position.set(s * (ROAD_W / 2 + 0.8), 2.3, 0);
      p.castShadow = true;
      g.add(p);
      const flag = new THREE.Mesh(
        new THREE.PlaneGeometry(0.6, 0.4),
        new THREE.MeshStandardMaterial({ map: tricolorTexture(), side: THREE.DoubleSide })
      );
      flag.position.set(s * (ROAD_W / 2 + 0.8) + 0.35, 4.9, 0);
      g.add(flag);
    }
    const banner = new THREE.Mesh(
      new THREE.PlaneGeometry(ROAD_W + 2.4, 1.3),
      new THREE.MeshStandardMaterial({ map: bannerTexture('ARRIVÉE', 'arrivee'), roughness: 0.8 })
    );
    banner.rotation.y = Math.PI; // naar de naderende renner gericht
    banner.position.y = 4.0;
    g.add(banner);
    return g;
  }

  // Opblaasbogen en truss-portalen uit arches.glb. Elke boog krijgt alle
  // varianten (gedeelde geometrie) en toont de variant die bij de stijl van
  // het spandoek past; het spandoek zelf blijft een canvas-vlak op het
  // anker uit het model. De modellen kijken in Blender naar -Y = spel +z,
  // dus een halve slag gedraaid zodat de voorkant naar de renner kijkt.
  makeModelArch(names) {
    const g = new THREE.Group();
    const models = {};
    for (const n of names) {
      const tpl = decorTemplates('arches', (t) => t.name === n)[0];
      if (!tpl) continue;
      const m = cloneDecor(tpl);
      m.rotation.y = Math.PI;
      m.visible = false;
      g.add(m);
      models[n] = m;
    }
    if (!Object.keys(models).length) return null;
    const banner = new THREE.Mesh(new THREE.PlaneGeometry(1, 1), new THREE.MeshStandardMaterial({ roughness: 0.8 }));
    banner.rotation.y = Math.PI; // naar de naderende renner gericht
    g.add(banner);
    g.userData = { banner, models };
    return g;
  }

  showArchModel(arch, name) {
    const { models, banner } = arch.userData;
    const m = models[name] || Object.values(models)[0];
    for (const x of Object.values(models)) x.visible = x === m;
    const [bx, by, bz] = m.userData.banner || [0, 4.0, 0];
    const [bw, bh] = m.userData.bannerSize || [ROAD_W + 2, 1.2];
    // halve slag gedraaid: (x, y, z) → (-x, y, -z); iets vóór het doek
    banner.position.set(-bx, by, -bz - 0.08);
    banner.scale.set(bw, bh, 1);
  }

  makeArch(index) {
    const ma = this.makeModelArch(['A_opblaas_rood', 'A_opblaas_geel', 'A_opblaas_bolletjes', 'A_start']);
    if (ma) {
      ma.userData.textIndex = index;
      this.setArchText(ma, index);
      return ma;
    }
    const g = new THREE.Group();
    const pillarMat = new THREE.MeshStandardMaterial({ color: 0x2b2f3a, roughness: 0.7 });
    for (const s of [-1, 1]) {
      const p = new THREE.Mesh(new THREE.BoxGeometry(0.4, 3.6, 0.4), pillarMat);
      p.position.set(s * (ROAD_W / 2 + 0.7), 1.8, 0);
      p.castShadow = true;
      g.add(p);
      const flag = new THREE.Mesh(
        new THREE.PlaneGeometry(0.5, 0.32),
        new THREE.MeshStandardMaterial({ map: tricolorTexture(), side: THREE.DoubleSide })
      );
      flag.position.set(s * (ROAD_W / 2 + 0.7) + 0.3, 3.85, 0);
      g.add(flag);
    }
    const banner = new THREE.Mesh(
      new THREE.PlaneGeometry(ROAD_W + 2.2, 1.15),
      new THREE.MeshStandardMaterial({ roughness: 0.8 })
    );
    banner.rotation.y = Math.PI; // naar de naderende renner gericht
    banner.position.y = 3.6;
    g.add(banner);
    g.userData = { banner, textIndex: index };
    this.setArchText(g, index);
    return g;
  }

  setArchText(arch, index) {
    const [text, style] = index < 0 ? ['GRAND DÉPART', 'tdf'] : ARCH_TEXTS[((index % ARCH_TEXTS.length) + ARCH_TEXTS.length) % ARCH_TEXTS.length];
    this.applyBanner(arch, text, style);
  }

  applyBanner(arch, text, style) {
    if (arch.userData.models) {
      const pickName = text === 'GRAND DÉPART' ? 'A_start'
        : style === 'flamme' ? 'A_opblaas_rood'
          : style === 'polka' ? 'A_opblaas_bolletjes' : 'A_opblaas_geel';
      this.showArchModel(arch, pickName);
    }
    const banner = arch.userData.banner;
    if (banner.material.map) banner.material.map.dispose();
    banner.material.map = bannerTexture(text, style);
    banner.material.needsUpdate = true;
  }

  makeSign(w, h) {
    const g = new THREE.Group();
    const pole = new THREE.Mesh(
      new THREE.CylinderGeometry(0.05, 0.05, 2.0, 6),
      new THREE.MeshStandardMaterial({ color: 0x888c94, roughness: 0.6 })
    );
    pole.position.y = 1.0;
    g.add(pole);
    const c = document.createElement('canvas');
    c.width = 512;
    c.height = Math.round((512 * h) / w);
    const tex = new THREE.CanvasTexture(c);
    tex.colorSpace = THREE.SRGBColorSpace;
    const panel = new THREE.Mesh(
      new THREE.PlaneGeometry(w, h),
      new THREE.MeshStandardMaterial({ map: tex, roughness: 0.7 })
    );
    panel.rotation.y = Math.PI;
    panel.position.y = 2.0 + h / 2 - 0.4;
    g.add(panel);
    g.userData = { canvas: c, tex };
    return g;
  }

  drawSign(sign, text, bg, fg) {
    const { canvas, tex } = sign.userData;
    const g = canvas.getContext('2d');
    g.fillStyle = bg;
    g.fillRect(0, 0, canvas.width, canvas.height);
    g.strokeStyle = fg;
    g.lineWidth = 12;
    g.strokeRect(8, 8, canvas.width - 16, canvas.height - 16);
    g.fillStyle = fg;
    const size = text.length > 12 ? 54 : 76;
    g.font = `bold ${size}px "Arial Black", Arial, sans-serif`;
    g.textAlign = 'center';
    g.textBaseline = 'middle';
    g.fillText(text, canvas.width / 2, canvas.height / 2 + 3);
    tex.needsUpdate = true;
  }

  buildMountains() {
    this.mountains = new THREE.Group();
    // Drie tinten (verre toppen blauwer) tegen het "gestempelde" effect.
    const mats = [0x7d8aa5, 0x8a94ab, 0x6f7d9a].map(
      (c) => new THREE.MeshStandardMaterial({ color: c, roughness: 1, flatShading: true })
    );
    const snow = new THREE.MeshStandardMaterial({ color: 0xf4f7fb, roughness: 1, flatShading: true });
    for (let i = 0; i < 16; i++) {
      const h = this.rand(60, 140);
      const r = this.rand(34, 75);
      const cone = new THREE.Mesh(new THREE.ConeGeometry(r, h, 7), mats[i % mats.length]);
      const side = i % 2 === 0 ? -1 : 1;
      // Basis 45 m diep: het terrein golft nu ±36 m (col-octaaf) en mag de
      // onderrand nooit blootleggen.
      cone.position.set(side * this.rand(100, 260), h / 2 - 45, this.rand(-120, 430));
      this.mountains.add(cone);
      if (h > 100) {
        const cap = new THREE.Mesh(new THREE.ConeGeometry(r * 0.32, h * 0.3, 7), snow);
        cap.position.set(cone.position.x, h - h * 0.15 - 45, cone.position.z);
        this.mountains.add(cap);
      }
    }
    this.scene.add(this.mountains);
  }

  // Stapelwolken: elke wolk is een tros zachte sprites (procedurele
  // textuur: helder boven, grijsblauw onder), hoog en ver weg, met een tint
  // per ambiance. Geen nevel op de wolken zelf (die zouden anders in de
  // horizonkleur oplossen); in update() drijven ze langzaam mee.
  buildClouds() {
    this.clouds = new THREE.Group();
    const tex = cloudTexture();
    const tint = { middag: 0xffffff, ochtend: 0xfff1df, avond: 0xffd2b0, grijs: 0xd5dbe2, regen: 0xaab2bc }[this.ambianceId] ?? 0xffffff;
    const n = { grijs: 26, regen: 34 }[this.ambianceId] ?? 16;
    for (let i = 0; i < n; i++) {
      const cl = new THREE.Group();
      const puffs = 5 + Math.floor(this.rand(0, 6));
      const size = this.rand(150, 330);
      for (let j = 0; j < puffs; j++) {
        const m = new THREE.SpriteMaterial({
          map: tex, color: tint, fog: false, depthWrite: false, transparent: true,
          opacity: this.rand(0.75, 0.95), rotation: this.rand(-0.2, 0.2),
        });
        m.color.multiplyScalar(1.35); // onverlichte sprite: iets boven wit, na tone mapping helder
        const sp = new THREE.Sprite(m);
        const s = size * this.rand(0.55, 1.0);
        sp.scale.set(s * 1.6, s * 0.8, 1);
        sp.position.set((j - puffs / 2) * size * 0.45 + this.rand(-20, 20), this.rand(-12, 18), this.rand(-30, 30));
        cl.add(sp);
      }
      const d = this.rand(900, 3200);
      const a = this.rand(-1.2, 1.2) + (this.rand(0, 1) < 0.5 ? 0 : Math.PI);
      cl.position.set(Math.sin(a) * d * 0.9, this.rand(320, 750), Math.cos(a) * d + 600);
      cl.userData.drift = this.rand(2, 6);
      this.clouds.add(cl);
    }
    this.scene.add(this.clouds);
  }

  // Wolkentint volgt het licht van de rit (environment.js); alleen bij een
  // merkbare verandering lopen we de sprites langs.
  setCloudTint(color) {
    const hex = color.getHex();
    if (hex === this._cloudHex) return;
    this._cloudHex = hex;
    for (const cl of this.clouds.children) {
      for (const sp of cl.children) sp.material.color.copy(color).multiplyScalar(1.35);
    }
  }

  // Brandende fakkels in beeld als lichtbron voor de gloeilichten
  // (glowLights.js): wereldpositie net boven de tip.
  glowEmitters(out) {
    for (const fl of this.flares) {
      let o = fl.node;
      while (o.visible && o.parent) o = o.parent;
      if (!o.isScene) continue; // verborgen of geparkeerd buiten de scène
      out.push({
        key: fl, pos: new THREE.Vector3(0.3, 1.45, 0).applyMatrix4(fl.node.matrixWorld),
        color: 0xff3a1e, power: 9, flicker: true, seed: fl.seed,
      });
    }
  }

  update(playerZ, dt, time) {
    // Achtergrond schuift mee met de speler, ook lateraal door de bochten;
    // wolken deinen mee met de helft van de terreinhoogte zodat ze op cols
    // niet ineens laag hangen.
    const curve = this.terrain.curveAt(playerZ);
    if (this.mountains) this.mountains.position.set(curve, 0, playerZ);
    if (this.massifs) this.massifs.update(playerZ, 2500);
    if (this.foothills) this.foothills.update(playerZ, 1600);
    this.skirt.position.set(curve, this.terrain.heightAt(playerZ) - 45, playerZ);
    this.clouds.position.set(curve, this.terrain.heightAt(playerZ) * 0.5, playerZ);
    for (const cl of this.clouds.children) {
      cl.position.x += cl.userData.drift * dt;
      if (cl.position.x > 3200) cl.position.x = -3200;
    }
    // Publiek juicht: op-en-neer springen + zwaaiende armen (pivot op schouder).
    // Modelarmen (spectators.glb) hebben userData.wave en zwaaien om de
    // kijkas (x); links en rechts in tegenfase, dus symmetrisch juichen.
    for (const w of this.wavers) {
      if (!w.g.parent || !w.g.parent.visible) continue;
      w.g.position.y = (w.g.userData.baseY || 0) + Math.max(0, Math.sin(time * 2.4 + w.phase)) * (w.bounce ?? 0.14);
      if (w.arms) {
        for (const a of w.arms) {
          if (a.userData.wave !== undefined) {
            const o = a.name.endsWith('L') ? 0 : Math.PI;
            a.rotation.x = Math.sin(time * 5.2 + w.phase + o) * a.userData.wave;
          } else {
            a.rotation.z = a.userData.base + Math.sin(time * 5.2 + w.phase + a.userData.o) * a.userData.amp;
          }
        }
      }
    }
    // Fakkels: flikkerende tip + rook-sprites die opstijgen, uitdijen en
    // vervagen — een flinke pluim, zoals op een echte col.
    for (const fl of this.flares) {
      if (!fl.node.visible) continue;
      fl.tipMat.emissiveIntensity = 2.2 + Math.sin(time * 27 + fl.seed) * 1.0;
      for (let i = 0; i < fl.sprites.length; i++) {
        const p = (time * 0.32 + fl.offsets[i]) % 1;
        const s = fl.sprites[i];
        s.position.set(0.31 + Math.sin((p * 3 + fl.seed) * 2) * 0.22, 1.25 + p * 2.6, 0);
        const sc = 0.5 + p * 1.9;
        s.scale.set(sc, sc, 1);
        fl.mats[i].opacity = (1 - p * p) * 0.65;
      }
    }
    this.roadChunks.update(playerZ, 80);
    this.shoulders.update(playerZ, 80);
    this.roadTexts.update(playerZ, 30);
    this.grassChunks.update(playerZ, 80);
    const va = this.viewAhead;
    this.trees.update(playerZ, 45, va);
    this.shrubs.update(playerZ, 40, va);
    if (this.forests) this.forests.update(playerZ, 120, va);
    this.sunflowers.update(playerZ, 60, va);
    this.spectators.update(playerZ, 35, va);
    this.hedges.update(playerZ, 20, va);
    this.grass.update(playerZ, time);
    windUniforms.uTime.value = time;
    this.houses.update(playerZ, 60, va);
    this.vehicles.update(playerZ, 50, va);
    // 200 m: dekt het banner-snap-venster (tot 176 m vóór de raster-z), anders
    // despawnt een vooruit-gesnapte zone-boog zichtbaar vlak voor de speler.
    this.arches.update(playerZ, 200);
    this.kmSigns.update(playerZ);
    for (const r of this.propRows) r.update(playerZ, 60, va);
    this.bergSigns.update(playerZ);
    // Titelscherm: alleen decor, geen obstakels of power-ups op de weg.
    if (this.gameplay !== false) {
      this.obstacles.update(playerZ, time);
      this.powerups.update(playerZ, time);
    }
  }

  dispose() {
    this.obstacles.dispose();
    this.powerups.dispose();
  }
}
