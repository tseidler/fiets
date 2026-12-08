// Decor-modellen langs de weg: publiek, beplanting, gebouwen en campers.
// Gegenereerd met de Blender-scripts in tools/decor/ (build_*.py) en
// geëxporteerd als één GLB per soort in public/models/decor/. Elk model is
// een wortelnode op de oorsprong met de voorkant naar +x (de weg), voetvlak
// op y = 0. Kleur zit in vertexkleuren; clones delen geometrie en
// materialen met de template en zijn daarom userData.shared (disposeObject
// slaat ze over).
import * as THREE from 'three';
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';
import { mergeGeometries } from 'three/addons/utils/BufferGeometryUtils.js';

const SETS = {
  spectators: 'models/decor/spectators.glb',
  vegetation: 'models/decor/vegetation.glb',
  buildings: 'models/decor/buildings.glb',
  vehicles: 'models/decor/vehicles.glb',
};

// name → template, per set (volgorde zoals in de GLB)
const templates = { spectators: [], vegetation: [], buildings: [], vehicles: [] };

function prepare(root) {
  root.updateMatrixWorld(true);
  const box = new THREE.Box3().setFromObject(root);
  root.userData.box = box;
  root.traverse((o) => {
    if (o.isMesh) {
      o.castShadow = true;
      o.receiveShadow = true; // zelfschaduw: dakranden, luifels, kruinen
      o.geometry.userData.shared = true;
      o.userData.shared = true;
      for (const m of Array.isArray(o.material) ? o.material : [o.material]) {
        // Blender exporteert doubleSided; de modellen zijn gesloten (vlaggen
        // en doeken hebben echte achterkanten), dus backface culling mag aan.
        m.side = THREE.FrontSide;
        m.userData.shared = true;
      }
    }
  });
  return root;
}

// Laadt alle decor-sets; wat faalt valt stil terug op procedureel decor.
export async function preloadEnvModels() {
  const loader = new GLTFLoader();
  const base = import.meta.env.BASE_URL;
  await Promise.all(Object.entries(SETS).map(async ([set, url]) => {
    try {
      const gltf = await loader.loadAsync(base + url);
      // Wortelnodes = directe kinderen van de scène (één per model).
      for (const root of [...gltf.scene.children]) {
        root.position.set(0, 0, 0);
        templates[set].push(prepare(root));
      }
    } catch (e) {
      console.warn(`Decor-set '${url}' niet geladen (${e.message})`);
    }
  }));
  return Object.values(templates).some((t) => t.length > 0);
}

// Alle templates van een set, eventueel gefilterd (bijv. op userData.kind).
export function decorTemplates(set, filter = null) {
  const list = templates[set];
  return filter ? list.filter(filter) : list;
}

// Clone van een template (deelt geometrie en materialen).
export function cloneDecor(tpl) {
  const c = tpl.clone(true);
  c.userData = { ...tpl.userData };
  return c;
}

// Bevriest een groep met (clones van) decor tot één mesh per materiaal:
// voor statische massa's zoals een publiekshaag. Geometrie is eigen (niet
// shared), dus disposeObject ruimt hem op.
export function mergeStatic(group) {
  group.updateMatrixWorld(true);
  const inv = new THREE.Matrix4().copy(group.matrixWorld).invert();
  const byMat = new Map();
  const m = new THREE.Matrix4();
  group.traverse((o) => {
    if (!o.isMesh) return;
    m.multiplyMatrices(inv, o.matrixWorld);
    const g = o.geometry.clone().applyMatrix4(m);
    if (!byMat.has(o.material)) byMat.set(o.material, []);
    byMat.get(o.material).push(g);
  });
  const out = new THREE.Group();
  for (const [mat, geos] of byMat) {
    const merged = mergeGeometries(geos, false);
    for (const g of geos) g.dispose();
    if (!merged) continue;
    const mesh = new THREE.Mesh(merged, mat);
    mesh.castShadow = true;
    out.add(mesh);
  }
  return out;
}
