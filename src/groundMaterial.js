// PBR-materialen voor maaiveld, grindberm en kasseien uit public/textures/
// (gegenereerd door tools/textures/build_textures.py). Het maaiveld mengt in
// de shader vers gras, droog gras en rots (steile hellingen), met een grote
// ruistextuur die de herhaling van de tegels breekt.
import * as THREE from 'three';
import { cloudShadowHook } from './cloudShadow.js';
import { wet } from './rainfall.js';

const loader = new THREE.TextureLoader();
const cache = new Map();

// Gecachete grondtextuur (ook gebruikt door de veldrit, cx/cxWorld.js).
export function tex(name, srgb, repeat = 1, ry = repeat) {
  const key = `${name}|${repeat}|${ry}`;
  if (cache.has(key)) return cache.get(key);
  const t = loader.load(import.meta.env.BASE_URL + 'textures/' + name);
  t.wrapS = t.wrapT = THREE.RepeatWrapping;
  t.anisotropy = 8;
  t.repeat.set(repeat, ry);
  if (srgb) t.colorSpace = THREE.SRGBColorSpace;
  t.userData.shared = true; // gecachet over races heen
  cache.set(key, t);
  return t;
}

// Maaiveld. UV's van het grondraster zijn wereld/8 m; gras-tegels beslaan
// 4 m, dus repeat 2.
export function groundMaterial() {
  const mat = new THREE.MeshStandardMaterial({
    map: tex('gras_albedo.jpg', true, 2),
    normalMap: tex('gras_normal.png', false, 2),
    roughnessMap: tex('gras_rough.jpg', false, 2),
    normalScale: new THREE.Vector2(0.8, 0.8),
    roughness: 1,
  });
  const uni = {
    tDry: { value: tex('gras_droog_albedo.jpg', true) },
    tRock: { value: tex('rots_albedo.jpg', true) },
    tDirt: { value: tex('aarde_albedo.jpg', true) },
    tMacro: { value: tex('blad_ruis_albedo.jpg', false) },
  };
  mat.onBeforeCompile = (sh) => {
    cloudShadowHook(sh);
    Object.assign(sh.uniforms, uni);
    sh.vertexShader = sh.vertexShader
      .replace('#include <common>', '#include <common>\nvarying vec3 vGWP; varying vec3 vGWN;')
      .replace('#include <worldpos_vertex>', `#include <worldpos_vertex>
        vGWP = (modelMatrix * vec4(transformed, 1.0)).xyz;
        vGWN = normalize(mat3(modelMatrix) * objectNormal);`);
    sh.fragmentShader = sh.fragmentShader
      .replace('#include <common>', `#include <common>
        varying vec3 vGWP; varying vec3 vGWN;
        uniform sampler2D tDry, tRock, tDirt, tMacro;`)
      .replace('#include <map_fragment>', `
        vec4 gA = texture2D(map, vMapUv);
        vec4 gB = texture2D(tDry, vGWP.xz / 4.6);
        vec4 rk = texture2D(tRock, vGWP.xz / 6.0 + vGWP.y / 9.0);
        vec4 dt = texture2D(tDirt, vGWP.xz / 4.0);
        float mBig = texture2D(tMacro, vGWP.xz / 260.0).r;
        float mMid = texture2D(tMacro, vGWP.xz / 47.0 + 0.37).r;
        float dry = smoothstep(0.42, 0.78, mBig * 0.75 + mMid * 0.35);
        vec3 col = mix(gA.rgb, gB.rgb, dry * 0.85);
        // kale aarde in vlekken waar het gras dun is
        col = mix(col, dt.rgb, smoothstep(0.72, 0.9, mMid) * 0.55);
        // rots op steile hellingen
        float steep = smoothstep(0.32, 0.55, 1.0 - vGWN.y + (mMid - 0.5) * 0.18);
        col = mix(col, rk.rgb, steep);
        // grootschalige helderheidsvariatie tegen tegelherhaling
        col *= 0.86 + 0.28 * mBig;
        diffuseColor.rgb *= col;`);
  };
  mat.customProgramCacheKey = () => 'ground-splat';
  return mat;
}

// Grindberm (1.2 m elke kant): makeChunk-UV's zijn u = meters over de
// breedte en v = wereld/8 m; grind-tegels beslaan 2 m.
export function shoulderMaterial() {
  const mk = (n, srgb) => tex(n, srgb, 0.5, 4);
  return new THREE.MeshStandardMaterial({
    map: mk('grind_albedo.jpg', true),
    normalMap: mk('grind_normal.png', false),
    roughnessMap: mk('grind_rough.jpg', false),
    roughness: 1,
  });
}

// Kasseienstrook: BoxGeometry-UV's op het bovenvlak zijn 0..1 over 7 × 10 m;
// kassei-tegels beslaan 2 m.
export function cobbleMaterial() {
  const mk = (n, srgb) => tex(n, srgb, 3.5, 5);
  return new THREE.MeshStandardMaterial({
    map: mk('kasseien_albedo.jpg', true),
    normalMap: mk('kasseien_normal.png', false),
    normalScale: new THREE.Vector2(1.4, 1.4),
    roughnessMap: mk('kasseien_rough.jpg', false),
    roughness: 1,
  });
}

// Wegdek: PBR-asfalt (tegel 4 m) met de markering in de shader: doorgetrokken
// randlijnen op 0.2 m van de rand en een middenstreep van 3 m per 13 m
// (Franse departementale weg), licht versleten verf, donkere bandensporen en
// grootschalige kleurvariatie. Weg-UV's: u = meters over de breedte (0 links),
// v = wereld/8 m; attribuut aRoadW = wegbreedte op die hoogte van de chunk
// (de breedte varieert per zone, zie terrain.roadWidthAt).
export function roadMaterial() {
  const mat = new THREE.MeshStandardMaterial({
    map: tex('asfalt_albedo.jpg', true, 0.25, 2),
    normalMap: tex('asfalt_normal.png', false, 0.25, 2),
    roughnessMap: tex('asfalt_rough.jpg', false, 0.25, 2),
    normalScale: new THREE.Vector2(0.9, 0.9),
    roughness: 1,
  });
  const uni = { tMacro: { value: tex('blad_ruis_albedo.jpg', false) }, uWet: wet };
  mat.onBeforeCompile = (sh) => {
    cloudShadowHook(sh);
    Object.assign(sh.uniforms, uni);
    sh.vertexShader = sh.vertexShader
      .replace('#include <common>', '#include <common>\nvarying vec2 vRoadUv;\nattribute float aRoadW;\nvarying float vRoadW;')
      .replace('#include <uv_vertex>', '#include <uv_vertex>\nvRoadUv = uv;\nvRoadW = aRoadW;');
    sh.fragmentShader = sh.fragmentShader
      .replace('#include <common>', `#include <common>
        varying vec2 vRoadUv;
        uniform sampler2D tMacro;
        uniform float uWet;
        varying float vRoadW;
        float paintMask(float d, float halfW) { float aa = fwidth(d) * 1.2; return 1.0 - smoothstep(halfW - aa, halfW + aa, d); }`)
      .replace('#include <map_fragment>', `#include <map_fragment>
        float uRoadW = vRoadW;
        float xm = vRoadUv.x;                     // meters over de breedte
        float zm = vRoadUv.y * 8.0;               // meters langs de weg
        float wear = texture2D(tMacro, vec2(xm * 0.9, zm * 0.11)).r;
        float big = texture2D(tMacro, vec2(xm * 0.02, zm * 0.004)).r;
        // bandensporen: twee donkere, glanzender banen per rijstrook
        float track = 0.0;
        for (int i = 0; i < 4; i++) {
          float c = (float(i) + 0.5) * uRoadW / 4.0;
          track += exp(-pow((xm - c) / 0.35, 2.0));
        }
        diffuseColor.rgb *= (1.0 - 0.10 * track) * (0.9 + 0.2 * big);
        float edge = paintMask(abs(xm - 0.2), 0.06) + paintMask(abs(xm - (uRoadW - 0.2)), 0.06);
        // middenstreep alleen op wegen van 6 m en breder (smalle weggetjes niet)
        float dash = paintMask(abs(xm - uRoadW * 0.5), 0.08) * step(mod(zm, 13.0), 3.0) * step(6.0, uRoadW);
        float paint = clamp(edge + dash, 0.0, 1.0) * smoothstep(0.18, 0.42, wear);
        diffuseColor.rgb = mix(diffuseColor.rgb, vec3(0.86, 0.86, 0.82), paint);
        // Natte weg: donkerder asfalt, en plassen waar het wegdek laag ligt
        // (grove ruis, het meest in de bandensporen en langs de rand).
        float pud = uWet * smoothstep(0.5, 0.66, texture2D(tMacro, vec2(xm * 0.07 + 0.3, zm * 0.035)).g
          + 0.07 * track + 0.1 * smoothstep(1.2, 0.3, min(xm, uRoadW - xm)));
        diffuseColor.rgb *= 1.0 - uWet * (0.36 + 0.2 * pud);`)
      .replace('#include <roughnessmap_fragment>', `#include <roughnessmap_fragment>
        roughnessFactor = mix(roughnessFactor, 0.55, paint * 0.8);
        roughnessFactor *= 1.0 - 0.12 * track;
        roughnessFactor = mix(roughnessFactor, mix(0.3, 0.04, pud), uWet * (0.75 + 0.25 * pud));`)
      .replace('#include <normal_fragment_maps>', `#include <normal_fragment_maps>
        normal = normalize(mix(normal, nonPerturbedNormal, pud * 0.92)); // plas = spiegelglad`);
  };
  mat.customProgramCacheKey = () => 'road-asfalt-w';
  return mat;
}
