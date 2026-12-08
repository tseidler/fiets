// PBR-materialen voor maaiveld, grindberm en kasseien uit public/textures/
// (gegenereerd door tools/textures/build_textures.py). Het maaiveld mengt in
// de shader vers gras, droog gras en rots (steile hellingen), met een grote
// ruistextuur die de herhaling van de tegels breekt.
import * as THREE from 'three';

const loader = new THREE.TextureLoader();
const cache = new Map();

function tex(name, srgb, repeat = 1, ry = repeat) {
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

// Grindberm (1.2 m elke kant): makeChunk-UV's zijn u = 0..1 over de breedte
// en v = wereld/8 m; grind-tegels beslaan 2 m.
export function shoulderMaterial(width) {
  const mk = (n, srgb) => tex(n, srgb, width / 2, 4);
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

// Detail voor het asfalt: de canvas-textuur (met de wegmarkering) blijft de
// kleur; normal- en ruwheidskaart van de PBR-set geven de korrel. Weg-UV's:
// u = 0..1 over 7 m, v = wereld/8 m; asfalt-tegel = 4 m.
export function asphaltDetail(mat) {
  mat.normalMap = tex('asfalt_normal.png', false, 1.75, 2);
  mat.normalScale = new THREE.Vector2(0.9, 0.9);
  mat.roughnessMap = tex('asfalt_rough.jpg', false, 1.75, 2);
  mat.roughness = 1;
  mat.needsUpdate = true;
  return mat;
}
