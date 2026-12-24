// Decor-modellen langs de weg: publiek, beplanting, gebouwen en campers.
// Gegenereerd met de Blender-scripts in tools/decor/ (build_*.py) en
// geëxporteerd als één GLB per soort in public/models/decor/. Elk model is
// een wortelnode op de oorsprong met de voorkant naar +x (de weg), voetvlak
// op y = 0. Kleur zit in vertexkleuren; clones delen geometrie en
// materialen met de template en zijn daarom userData.shared (disposeObject
// slaat ze over).
import * as THREE from 'three';
import { cloudShadowHook } from './cloudShadow.js';
import { fabricNormalTexture } from './textures.js';
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';
import { mergeGeometries } from 'three/addons/utils/BufferGeometryUtils.js';

const SETS = {
  spectators: 'models/decor/spectators.glb',
  spectators_lo: 'models/decor/spectators_lo.glb', // zelfde mensen, minder driehoeken (publiekshaag)
  vegetation: 'models/decor/vegetation.glb',
  buildings: 'models/decor/buildings.glb',
  vehicles: 'models/decor/vehicles.glb',
  landscape: 'models/decor/landscape.glb',
  props: 'models/decor/props.glb',
  arches: 'models/decor/arches.glb',
};

// name → template, per set (volgorde zoals in de GLB)
const templates = { spectators: [], spectators_lo: [], vegetation: [], buildings: [], vehicles: [], landscape: [], props: [], arches: [] };

// Detailshader voor vertexkleur-decor (geen UV's nodig): ruis in
// wereldruimte op drie schalen geeft kleur- en ruwheidsvariatie (verweerde
// pleister, steen, stof), een lichte bobbeling via de normaal en vuil onderaan
// muren. Fijne lagen vervagen met de afstand (geen geflikker).
const NOISE_GLSL = /* glsl */`
  float dHash(vec3 p) { p = fract(p * 0.3183099 + 0.1); p *= 17.0; return fract(p.x * p.y * p.z * (p.x + p.y + p.z)); }
  float dNoise(vec3 x) {
    vec3 i = floor(x); vec3 f = fract(x); f = f * f * (3.0 - 2.0 * f);
    return mix(mix(mix(dHash(i), dHash(i + vec3(1,0,0)), f.x), mix(dHash(i + vec3(0,1,0)), dHash(i + vec3(1,1,0)), f.x), f.y),
               mix(mix(dHash(i + vec3(0,0,1)), dHash(i + vec3(1,0,1)), f.x), mix(dHash(i + vec3(0,1,1)), dHash(i + vec3(1,1,1)), f.x), f.y), f.z);
  }`;

const DETAIL = {
  buildings: { amp: 1.0, bump: 0.012, grime: 1.0 },
  vehicles: { amp: 0.45, bump: 0.004, grime: 0.6 },
  // form: randen die van de kijker wegdraaien worden donkerder (ronde armen,
  // benen en hoofden i.p.v. vlakke kleurvlakken); bump: fijne stofstructuur.
  // weave: fijne weefselstructuur dichtbij (een tegelende normal map, uit
  // drie richtingen geprojecteerd omdat de modellen geen UV's hebben).
  spectators: { amp: 0.12, bump: 0.0, grime: 0.0, form: 0.5, weave: 0.55 },
  spectators_lo: { amp: 0.12, bump: 0.0, grime: 0.0, form: 0.5, weave: 0.4 },
  props: { amp: 0.25, bump: 0.002, grime: 0.3 },
  arches: { amp: 0.2, bump: 0.0, grime: 0.2 },
};

function addDetail(mat, cfg) {
  if (mat.userData.detail || mat.alphaTest > 0 || mat.transparent) return;
  // Getextureerde materialen hebben hun eigen structuur: alleen nog wat
  // grootschalige variatie en vuil, geen extra korrel of bobbels.
  if (mat.map) cfg = { amp: cfg.amp * 0.3, bump: 0, grime: cfg.grime * 0.3, form: cfg.form, weave: cfg.weave }; // vuil zit al in de vertexkleur
  mat.userData.detail = true;
  mat.onBeforeCompile = (sh) => {
    cloudShadowHook(sh);
    sh.uniforms.uAmp = { value: cfg.amp };
    sh.uniforms.uBump = { value: cfg.bump };
    sh.uniforms.uGrime = { value: cfg.grime };
    sh.uniforms.uForm = { value: cfg.form ?? 0 };
    sh.uniforms.uWeave = { value: cfg.weave ?? 0 };
    sh.uniforms.tWeave = { value: cfg.weave ? fabricNormalTexture(1, 1) : null };
    sh.vertexShader = sh.vertexShader
      .replace('#include <common>', '#include <common>\nvarying vec3 vDW; varying float vDLY;')
      .replace('#include <begin_vertex>', '#include <begin_vertex>\nvDLY = transformed.y;\nvDW = (modelMatrix * vec4(transformed, 1.0)).xyz;');
    sh.fragmentShader = sh.fragmentShader
      .replace('#include <common>', '#include <common>\nvarying vec3 vDW; varying float vDLY;\nuniform float uAmp, uBump, uGrime, uForm, uWeave;\nuniform sampler2D tWeave;' + NOISE_GLSL)
      .replace('#include <color_fragment>', `#include <color_fragment>
        float dDist = length(vViewPosition);
        float dFade = 1.0 - smoothstep(25.0, 110.0, dDist);
        float dn1 = dNoise(vDW * 17.0);
        float dn2 = dNoise(vDW * 2.1);
        float dn3 = dNoise(vDW * 0.37);
        float dVar = ((dn1 - 0.5) * 0.12 * dFade + (dn2 - 0.5) * 0.14 + (dn3 - 0.5) * 0.12) * uAmp;
        diffuseColor.rgb *= 1.0 + dVar;
        // vormschaduw (zoals bij de renners): warm naar de rand
        float dNv = clamp(dot(normalize(vNormal), normalize(vViewPosition)), 0.0, 1.0);
        diffuseColor.rgb *= mix(vec3(1.0), vec3(0.6, 0.52, 0.5), pow(1.0 - dNv, 1.6) * uForm);
        // vuil en vocht onderaan: tot ~1 m boven de voet donkerder
        diffuseColor.rgb *= mix(1.0 - 0.22 * uGrime * (0.7 + 0.6 * dn2), 1.0, smoothstep(0.35, 1.3, vDLY));`)
      .replace('#include <roughnessmap_fragment>', `#include <roughnessmap_fragment>
        roughnessFactor = clamp(roughnessFactor + (dn2 - 0.5) * 0.2 * uAmp, 0.04, 1.0);`)
      .replace('#include <normal_fragment_maps>', `#include <normal_fragment_maps>
        {
          float dH = (dn1 * 0.6 + dn2 * 0.4) * dFade;
          vec2 dHdxy = vec2(dFdx(dH), dFdy(dH)) * uBump * 40.0;
          vec3 sx = dFdx(-vViewPosition), sy = dFdy(-vViewPosition);
          vec3 r1 = cross(sy, normal), r2 = cross(normal, sx);
          float det = dot(sx, r1);
          vec3 grad = sign(det) * (dHdxy.x * r1 + dHdxy.y * r2);
          normal = normalize(abs(det) * normal - grad);
        }
        if (uWeave > 0.0) {
          // weefsel: alleen dichtbij (verderop zou het flikkeren)
          float wFade = uWeave * (1.0 - smoothstep(5.0, 16.0, dDist));
          if (wFade > 0.001) {
            vec3 wn = normalize(inverseTransformDirection(normal, viewMatrix));
            vec3 wp = vDW * 24.0;
            vec2 tx = texture2D(tWeave, wp.zy).xy * 2.0 - 1.0;
            vec2 ty = texture2D(tWeave, wp.xz).xy * 2.0 - 1.0;
            vec2 tz = texture2D(tWeave, wp.xy).xy * 2.0 - 1.0;
            vec3 bw = pow(abs(wn), vec3(4.0));
            bw /= bw.x + bw.y + bw.z;
            wn = normalize(wn + wFade * (vec3(0.0, tx.y, tx.x) * bw.x + vec3(ty.x, 0.0, ty.y) * bw.y + vec3(tz.x, tz.y, 0.0) * bw.z));
            normal = normalize((viewMatrix * vec4(wn, 0.0)).xyz);
          }
        }`);
  };
  mat.customProgramCacheKey = () => 'decor-detail-' + cfg.amp + '-' + cfg.grime + '-' + (cfg.form ?? 0) + '-' + cfg.bump + '-' + (cfg.weave ?? 0);
}

// Wind voor beplanting: hoe hoger boven de stamvoet en hoe verder van de
// stamas, hoe meer een vertex meebeweegt (stam staat stil, kruin en takken
// wiegen). Fase per boom uit de wereldpositie van zijn oorsprong.
export const windUniforms = { uTime: { value: 0 } };
function addWind(mat) {
  if (mat.userData.wind) return;
  mat.userData.wind = true;
  const prev = mat.onBeforeCompile;
  mat.onBeforeCompile = (sh, r) => {
    if (prev) prev(sh, r);
    sh.uniforms.uTime = windUniforms.uTime;
    sh.vertexShader = sh.vertexShader
      .replace('#include <common>', '#include <common>\nuniform float uTime;')
      .replace('#include <begin_vertex>', `#include <begin_vertex>
        {
          vec3 org = (modelMatrix * vec4(0.0, 0.0, 0.0, 1.0)).xyz;
          float ph = org.x * 0.21 + org.z * 0.13;
          float hgt = max(transformed.y, 0.0);
          float rad = length(transformed.xz);
          float k = hgt * 0.004 + rad * hgt * 0.0025;
          float gust = 0.6 + 0.4 * sin(uTime * 0.7 + ph * 0.5);
          transformed.x += sin(uTime * 1.6 + ph) * k * gust;
          transformed.z += sin(uTime * 1.25 + ph * 1.7) * k * 0.7 * gust;
          // bladtrilling in de buitenste kruin
          transformed.y += sin(uTime * 5.0 + dot(transformed, vec3(3.1, 2.3, 1.7))) * 0.012 * min(rad, 3.0) * step(1.5, hgt);
        }`);
  };
  const key = mat.customProgramCacheKey ? mat.customProgramCacheKey.bind(mat) : () => '';
  mat.customProgramCacheKey = () => key() + '-wind';
}

// Verre bergen: eigen, veel dunnere luchtperspectief-nevel (exponentieel,
// niet kwadratisch) zodat massieven op 2-5 km nog als blauwgrijze silhouetten
// te zien zijn in plaats van op te lossen in de gewone nevel.
export const farHaze = { value: 0.00032 };
function addFarHaze(mat) {
  if (mat.userData.farHaze) return; // gedeeld materiaal: één keer patchen
  mat.userData.farHaze = true;
  const prev = mat.onBeforeCompile;
  mat.onBeforeCompile = (sh, r) => {
    if (prev) prev(sh, r);
    sh.uniforms.uFarHaze = farHaze;
    sh.fragmentShader = sh.fragmentShader
      .replace('#include <common>', '#include <common>\nuniform float uFarHaze;')
      .replace('#include <fog_fragment>', `#ifdef USE_FOG
        gl_FragColor.rgb = mix(gl_FragColor.rgb, fogColor, 1.0 - exp(-vFogDepth * uFarHaze));
      #endif`);
  };
  mat.customProgramCacheKey = () => 'far-haze';
  // massieven zijn groot: niet in de schaduwkaart (die is maar ±70 m)
}

function prepare(root, set) {
  root.updateMatrixWorld(true);
  const box = new THREE.Box3().setFromObject(root);
  root.userData.box = box;
  root.traverse((o) => {
    if (o.isMesh) {
      o.castShadow = set !== 'landscape'; // massieven vallen buiten de schaduwkaart
      o.receiveShadow = true; // zelfschaduw: dakranden, luifels, kruinen
      o.geometry.userData.shared = true;
      o.userData.shared = true;
      for (const m of Array.isArray(o.material) ? o.material : [o.material]) {
        // Blender exporteert doubleSided; de modellen zijn gesloten (vlaggen
        // en doeken hebben echte achterkanten), dus backface culling mag aan.
        m.side = THREE.FrontSide;
        m.userData.shared = true;
        if (DETAIL[set]) addDetail(m, DETAIL[set]);
        if (set === 'vegetation') {
          addWind(m);
          // bladkaarten: alpha-to-coverage geeft met MSAA zachte randen en
          // voorkomt dat kruinen in de verte door mipmapping uitdunnen
          if (m.alphaTest > 0) m.alphaToCoverage = true;
        }
        if (set === 'landscape') addFarHaze(m);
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
        templates[set].push(prepare(root, set));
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
