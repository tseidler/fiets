// Fietsmodellen (GLB) uit tools/bikes/build_bikes.py: vijf modellen, op ware
// grootte gebouwd in spelcoördinaten (rijrichting +z, y-up, grond op y=0,
// wielstraal WHEEL_R, rechts van de renner = -x). Aandrijving zit rechts,
// remschijven links. Elke fietsvariant uit data.js kiest een model via
// def.model en tint het kader in def.color.
// Bewegende onderdelen (wielen, crank, pedalen) hangen in wereld-gerichte
// pivot-groups zodat animate() ze simpelweg om de x-as draait. Vork, stuur
// (Fork/Front) en voorwiel hangen bovendien in steerPivot, waarvan de lokale
// y-as de stuuras is: rotation.y = stuurhoek.
import * as THREE from 'three';
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';

export const WHEEL_R = 0.34; // moet gelijk zijn aan models.js

// Lakafwerking per model (het kadermateriaal wordt in de variantkleur getint).
// iridescence geeft de kleurverschuivende lak van de foto's (Giant, Canyon).
const CONFIG = {
  cinelli: { paint: { roughness: 0.2, metalness: 0.35, clearcoat: 1, clearcoatRoughness: 0.08 } },
  giant: {
    paint: {
      roughness: 0.25, metalness: 0.55, clearcoat: 1, clearcoatRoughness: 0.1,
      iridescence: 0.8, iridescenceIOR: 1.5, iridescenceThicknessRange: [250, 520],
    },
  },
  cx: { paint: { roughness: 0.24, metalness: 0.35, clearcoat: 1, clearcoatRoughness: 0.1 } },
  tt: { paint: { roughness: 0.45, metalness: 0.15, clearcoat: 0.5, clearcoatRoughness: 0.35 } },
  hardtail: {
    paint: {
      roughness: 0.2, metalness: 0.45, clearcoat: 1, clearcoatRoughness: 0.08,
      iridescence: 0.7, iridescenceIOR: 1.6, iridescenceThicknessRange: [300, 600],
    },
  },
  fullsus: { paint: { roughness: 0.62, metalness: 0.0 } },
};

const templates = {}; // model-id → { root, anchors }

function worldCenter(obj) {
  return new THREE.Box3().setFromObject(obj).getCenter(new THREE.Vector3());
}

// Wereld-gerichte pivot op worldPos, als kind van parent (parent-keten heeft
// alleen translatie/uniforme schaal, dus rotation.x is een zuivere draai om de
// game-x-as). De nodes worden ge-attach'd met behoud van transform.
function gamePivot(parent, worldPos, name, nodes) {
  const pivot = new THREE.Group();
  pivot.name = name;
  pivot.position.copy(parent.worldToLocal(worldPos.clone()));
  parent.add(pivot);
  pivot.updateMatrixWorld(true);
  for (const n of nodes) pivot.attach(n);
  return pivot;
}

// Ankerpunt uit de extras van het kader (glTF-coördinaten) naar rig-ruimte.
function anchorPoint(scene, frame, key) {
  const a = frame?.userData?.[key];
  if (!Array.isArray(a) || a.length !== 3) return null;
  const p = scene.localToWorld(new THREE.Vector3(Math.abs(a[0]), a[1], a[2]));
  return [Math.abs(p.x), p.y, p.z];
}

function makeTemplate(scene) {
  const root = new THREE.Group(); // schaal + positie, bewust geen rotatie
  root.add(scene);
  root.updateMatrixWorld(true);

  const front = scene.getObjectByName('WheelF');
  const back = scene.getObjectByName('WheelB');
  if (!front || !back) return null;

  // Het model is al op schaal gebouwd; normaliseer toch op de voorband zodat
  // wielen en wielrotatie (speed / WHEEL_R) altijd exact kloppen.
  const fBox = new THREE.Box3().setFromObject(front);
  const rModel = (fBox.max.y - fBox.min.y) / 2;
  if (!(rModel > 0)) return null;
  root.scale.setScalar(WHEEL_R / rModel);
  root.updateMatrixWorld(true);
  const fc = worldCenter(front);
  const bc = worldCenter(back);
  root.position.set(0, WHEEL_R - (fc.y + bc.y) / 2, -(fc.z + bc.z) / 2);
  root.updateMatrixWorld(true);

  const wheelF = gamePivot(root, worldCenter(front), 'pivotWheelF', [front]);
  gamePivot(root, worldCenter(back), 'pivotWheelB', [back]);

  const anchors = {};
  const frame = scene.getObjectByName('Frame');
  // Stuuras uit de extras van het kader: [punt, richting] in glTF-coördinaten.
  // De pivot kantelt alleen om x (de as ligt in het yz-vlak), dus het voorwiel
  // erin blijft om zijn eigen x-as draaien.
  const st = frame?.userData?.steer;
  const steerNodes = ['Fork', 'Front'].map((n) => scene.getObjectByName(n)).filter(Boolean);
  if (Array.isArray(st) && st.length === 6 && steerNodes.length) {
    const p = scene.localToWorld(new THREE.Vector3(st[0], st[1], st[2]));
    const d = new THREE.Vector3(st[3], st[4], st[5]).normalize(); // root draait niet
    const pivot = new THREE.Group();
    pivot.name = 'steerPivot';
    pivot.position.copy(root.worldToLocal(p.clone()));
    pivot.quaternion.setFromUnitVectors(new THREE.Vector3(0, 1, 0), d);
    root.add(pivot);
    pivot.updateMatrixWorld(true);
    for (const n of [...steerNodes, wheelF]) pivot.attach(n);
    // In rig-ruimte, voor de handen van de renner (models.js).
    anchors.steer = { p: p.toArray(), d: d.toArray() };
  }
  const gear = scene.getObjectByName('Crank');
  const pedalNodes = ['PedalL', 'PedalR'].map((n) => scene.getObjectByName(n)).filter(Boolean);
  if (gear && pedalNodes.length === 2) {
    const bb = worldCenter(gear);
    const pc = worldCenter(pedalNodes[0]);
    const crank = gamePivot(root, bb, 'crankPivot', [gear]);
    pedalNodes.forEach((p, i) => gamePivot(crank, worldCenter(p), `pedalPivot${i}`, [p]));
    // IK-ankers voor de benen: trapas + cranklengte in het yz-vlak.
    anchors.bbY = bb.y;
    anchors.bbZ = bb.z;
    anchors.pedR = Math.hypot(pc.y - bb.y, pc.z - bb.z);
  }
  // Handen (en bij de tijdritfiets ellebogen op de armsteunen) en het zadel
  // (bovenkant, midden) voor de houding van de renner.
  anchors.hands = anchorPoint(scene, frame, 'hands');
  anchors.elbows = anchorPoint(scene, frame, 'elbows');
  anchors.saddle = anchorPoint(scene, frame, 'saddle');

  // Gedeeld over alle clones: geometrie en ongetinte materialen nooit
  // disposen met een rig mee (zie disposeObject in models.js).
  root.traverse((o) => {
    if (!o.isMesh) return;
    o.userData.shared = true;
    for (const m of Array.isArray(o.material) ? o.material : [o.material]) {
      m.userData.shared = true;
      // Decals liggen 0.8 mm boven het kader: polygonOffset tegen z-fighting.
      if (m.name.startsWith('Decal')) {
        m.polygonOffset = true;
        m.polygonOffsetFactor = -2;
        m.polygonOffsetUnits = -2;
      }
    }
  });
  return { root, anchors };
}

// Laadt alle modellen; faalt stil per model (fallback = procedurele fiets).
// Resolvet true zodra er minstens één model beschikbaar is.
export async function preloadBikeModels() {
  const loader = new GLTFLoader();
  const base = import.meta.env.BASE_URL;
  const jobs = Object.keys(CONFIG).map(async (id) => {
    try {
      const gltf = await loader.loadAsync(`${base}models/bikes/${id}.glb`);
      const t = makeTemplate(gltf.scene);
      if (t) templates[id] = t;
      else console.warn(`Fietsmodel '${id}': wielen niet gevonden, procedurele fallback`);
    } catch (e) {
      console.warn(`Fietsmodel '${id}' niet geladen (${e.message}), procedurele fallback`);
    }
  });
  await Promise.all(jobs);
  return Object.keys(templates).length > 0;
}

// Kadermateriaal in de variantkleur, met de lak van het model. Eigen instantie
// per rig (niet shared), zodat hij met de rig mee-disposet.
function paintMaterial(src, color, paint, shade) {
  const m = new THREE.MeshPhysicalMaterial({ ...paint, envMapIntensity: 1.2 });
  m.name = src.name;
  m.color.set(color);
  if (shade) m.color.multiplyScalar(0.55);
  m.vertexColors = src.vertexColors; // kleurverloop (Giant): tint × verloop
  return m;
}

// Clone voor één fietsvariant. Retourneert null als het model ontbreekt
// (→ procedurele fiets in models.js).
export function buildModelBike(def) {
  const t = templates[def.model];
  if (!t) return null;
  const g = t.root.clone(true);
  const { paint } = CONFIG[def.model];
  const cache = new Map();
  g.traverse((o) => {
    if (!o.isMesh || Array.isArray(o.material)) return;
    const name = o.material.name;
    if (!name.startsWith('Frame')) return;
    const key = `${name}|${o.material.vertexColors}`;
    if (!cache.has(key)) cache.set(key, paintMaterial(o.material, def.color, paint, name.startsWith('FrameShade')));
    o.material = cache.get(key);
  });

  const find = (n) => g.getObjectByName(n) || null;
  const pedals = [find('pedalPivot0'), find('pedalPivot1')].filter(Boolean);
  g.userData = {
    wheelF: find('pivotWheelF'),
    wheelB: find('pivotWheelB'),
    steer: find('steerPivot'),
    crank: find('crankPivot') || new THREE.Group(),
    pedals: pedals.length === 2 ? pedals : [new THREE.Group(), new THREE.Group()],
    anchors: t.anchors.pedR ? t.anchors : null,
  };
  return g;
}
