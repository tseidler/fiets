// Drijvende wolkenschaduwen: een tegelbare ruistextuur, in wereldruimte over
// het landschap geprojecteerd langs de zonrichting, dempt alleen het directe
// zonlicht (het hemellicht blijft, dus schaduw wordt koel en niet zwart).
// Eén extra textuur-lookup per pixel, voor elk belicht materiaal: de haak
// hieronder is de standaard-onBeforeCompile van alle materialen. Materialen
// met een eigen onBeforeCompile roepen cloudShadowHook(sh) zelf aan.
import * as THREE from 'three';

const N = 256; // texels per tegel
const TILE = 700; // meter per tegel: wolkvlekken van ~150-250 m
const LO = 0.5, HI = 0.68; // ruisdrempel: ~een derde van de grond in de schaduw
const MAX_SLOPE = 4; // lage zon: schaduw niet eindeloos ver wegprojecteren
const WIND = [5, 1.5]; // m/s, zelfde kant op als de wolken-sprites (+x)

// Tegelbare waarde-ruis (4 octaven), deterministisch.
function buildNoise() {
  let s = 0x2f6e2b1;
  const rnd = () => {
    s = (s + 0x6d2b79f5) | 0;
    let t = Math.imul(s ^ (s >>> 15), 1 | s);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
  const f = new Float32Array(N * N);
  for (const [p, amp] of [[4, 0.5], [8, 0.27], [16, 0.15], [32, 0.08]]) {
    const lat = new Float32Array(p * p);
    for (let i = 0; i < lat.length; i++) lat[i] = rnd();
    for (let y = 0; y < N; y++) {
      const fy = (y / N) * p, y0 = Math.floor(fy), ty = fy - y0, sy = ty * ty * (3 - 2 * ty);
      for (let x = 0; x < N; x++) {
        const fx = (x / N) * p, x0 = Math.floor(fx), tx = fx - x0, sx = tx * tx * (3 - 2 * tx);
        const a = lat[y0 * p + x0], b = lat[y0 * p + ((x0 + 1) % p)];
        const c = lat[((y0 + 1) % p) * p + x0], d = lat[((y0 + 1) % p) * p + ((x0 + 1) % p)];
        f[y * N + x] += amp * (a + (b - a) * sx + (c - a) * sy + (a - b - c + d) * sx * sy);
      }
    }
  }
  let lo = Infinity, hi = -Infinity;
  for (const v of f) { lo = Math.min(lo, v); hi = Math.max(hi, v); }
  const data = new Uint8Array(N * N);
  for (let i = 0; i < f.length; i++) data[i] = Math.round(((f[i] - lo) / (hi - lo)) * 255);
  return data;
}

const data = buildNoise();
const map = new THREE.DataTexture(data, N, N, THREE.RedFormat, THREE.UnsignedByteType);
map.wrapS = map.wrapT = THREE.RepeatWrapping;
map.magFilter = THREE.LinearFilter;
map.minFilter = THREE.LinearMipmapLinearFilter;
map.generateMipmaps = true;
map.needsUpdate = true;

// Gedeelde uniforms: xy = verschuiving (wind), z = sterkte, w = schaal.
// wet: 0..1, alles is nat (regen): elk belicht oppervlak glanst meer; het
// wegdek en de veldritgrond doen er zelf plassen bij. crossWind: zijwind
// (−1..1, + = naar +x) voor het gras dat meebuigt (grass.js).
export const wet = { value: 0 };
export const crossWind = { value: 0 };
const uni = {
  uWet: wet,
  uCloudMap: { value: map },
  uCloud: { value: new THREE.Vector4(0, 0, 0, 1 / TILE) },
  uCloudSlope: { value: new THREE.Vector2() },
  uGlowMax: { value: 1e6 },
};

const PARS = /* glsl */`
uniform sampler2D uCloudMap;
uniform vec4 uCloud;
uniform vec2 uCloudSlope;
uniform float uGlowMax;
uniform float uWet;
float cloudShade() {
  // wereldpositie uit de view-positie (geen extra varying nodig)
  vec3 wp = cameraPosition - vViewPosition * mat3(viewMatrix);
  float n = texture2D(uCloudMap, (wp.xz - wp.y * uCloudSlope) * uCloud.w + uCloud.xy).r;
  return 1.0 - uCloud.z * smoothstep(${LO}, ${HI}, n);
}
`;
const DIR_INFO = 'getDirectionalLightInfo( directionalLight, directLight );';
// Puntlichten (gloeilichten bij fakkels en kramen) worden vlak bij de bron
// begrensd op uGlowMax: wie ernaast staat kleurt mee, maar raakt nooit
// overbelicht. De kleur blijft gelijk (schalen, niet per kanaal afkappen).
const POINT_INFO = 'getPointLightInfo( pointLight, geometryPosition, directLight );';
const LIGHTS = THREE.ShaderChunk.lights_fragment_begin
  .replace(DIR_INFO, `${DIR_INFO}\n\t\tdirectLight.color *= cloudShade();`)
  .replace(POINT_INFO, `${POINT_INFO}
		directLight.color *= min(1.0, uGlowMax / max(max(directLight.color.r, directLight.color.g), max(directLight.color.b, 1e-4)));`);

// Voegt de wolkenschaduw toe aan een belicht materiaal (idempotent; doet
// niets bij onbelichte shaders).
export function cloudShadowHook(sh) {
  const fs = sh.fragmentShader;
  if (!fs || fs.includes('uCloudMap') || !fs.includes('#include <lights_fragment_begin>') || !fs.includes('#include <lights_pars_begin>')) return;
  Object.assign(sh.uniforms, uni);
  sh.fragmentShader = fs
    .replace('#include <lights_pars_begin>', `#include <lights_pars_begin>\n${PARS}`)
    .replace('#include <lights_fragment_begin>', LIGHTS)
    // nat: gladder (kleding, huid, lak, blad, gras), maar nooit ruwer dan het was
    .replace('#include <roughnessmap_fragment>', `#include <roughnessmap_fragment>
      roughnessFactor = mix(roughnessFactor, min(roughnessFactor, max(0.2, roughnessFactor * 0.45)), uWet);`);
}
THREE.Material.prototype.onBeforeCompile = cloudShadowHook;

// Sterkte (0 = uit, bv. in de showroom) en zonrichting (genormaliseerd).
// glowMax: bovengrens voor puntlicht op een oppervlak (zie POINT_INFO); in de
// showroom onbegrensd.
export function setCloudShadow(strength, sunDir, glowMax = 1e6) {
  uni.uCloud.value.z = strength;
  uni.uGlowMax.value = glowMax;
  if (sunDir) {
    const k = 1 / Math.max(sunDir.y, 1e-3);
    let sx = sunDir.x * k, sz = sunDir.z * k;
    const len = Math.hypot(sx, sz);
    if (len > MAX_SLOPE) { sx *= MAX_SLOPE / len; sz *= MAX_SLOPE / len; }
    uni.uCloudSlope.value.set(sx, sz);
  }
}

export function tickCloudShadow(dt) {
  const v = uni.uCloud.value;
  v.x = (v.x - (WIND[0] * dt) / TILE) % 1;
  v.y = (v.y - (WIND[1] * dt) / TILE) % 1;
}

// Zelfde berekening op de CPU (bilineair): hoeveel zon valt er op (x, y, z)?
// 1 = volle zon. Voor de belichtingsaanpassing van het 'oog' (environment.js).
export function sunlightAt(x, y, z) {
  const u = uni.uCloud.value, sl = uni.uCloudSlope.value;
  let fx = ((x - y * sl.x) * u.w + u.x) * N - 0.5;
  let fy = ((z - y * sl.y) * u.w + u.y) * N - 0.5;
  const x0 = Math.floor(fx), y0 = Math.floor(fy);
  fx -= x0; fy -= y0;
  const at = (i, j) => data[(((j % N) + N) % N) * N + (((i % N) + N) % N)] / 255;
  const n = (at(x0, y0) * (1 - fx) + at(x0 + 1, y0) * fx) * (1 - fy) + (at(x0, y0 + 1) * (1 - fx) + at(x0 + 1, y0 + 1) * fx) * fy;
  const t = Math.min(1, Math.max(0, (n - LO) / (HI - LO)));
  return 1 - u.z * t * t * (3 - 2 * t);
}
