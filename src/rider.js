// Realistische renner uit public/models/rider.glb (tools/bikes/build_rider.py).
// Het model bestaat uit starre lichaamsdelen met hun oorsprong in het gewricht;
// hier worden ze tot een skelet gezet en in de houding van de gekozen fiets
// gebracht:
//   - bekken op het zadel (anker 'saddle' uit het fietsmodel),
//   - romphoek zó dat de handen het stuur halen met gebogen ellebogen,
//   - armen via 2-bone-IK naar het handanker (met een elleboog-anker in het
//     fietsmodel: ellebogen daarop), hoofd omhoog zodat de renner vooruit
//     kijkt; de hand is een vuist om een dwarse stang (MTB) en wordt op de
//     remkappen een kwartslag gedraaid (duim boven),
//   - benen: hip/knee/foot-groups die buildRig in models.js elke frame via IK
//     op de pedalen zet (voet blijft vlak, enkel achter de pedaalas).
import * as THREE from 'three';
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';
import { cloudShadowHook } from './cloudShadow.js';
import {
  riderJerseyTexture, sleeveTexture, raceNumberTexture, bibTexture, riderSockTexture, fabricNormalTexture, RAINBOW, KIT,
} from './textures.js';

// Maten: moeten gelijk zijn aan tools/bikes/build_rider.py.
const UPPER = 0.29, FORE = 0.30, THIGH = 0.43, SHIN = 0.43;
const SHOULDER = [0.175, 0.465, 0.02];
const NECK = [0.0, 0.53, 0.0];
const HIP_X = 0.095;
const HIP_ABOVE_SADDLE = 0.08; // heupgewricht boven het zadeloppervlak
const ARM_REACH = 0.8; // schouder-hand als fractie van de armlengte (zie solveTorso)
const HEAD_PITCH = 0.12; // absolute hoofdhoek: blik vooruit, iets omlaag
// Enkel t.o.v. het pedaalmidden bij een vlakke voet (bal van de voet op de as).
export const ANKLE_UP = 0.092, ANKLE_BACK = -0.08;
export const FOOT_TILT = 0.08;

// Het handanker van de racefiets ligt bovenop de remkap; de vuist grijpt om
// de kap zelf (lager). Met elleboog-anker (opzetstuur) iets minder.
const HOOD_DROP = 0.04, EXT_DROP = 0.022;

// L = linkerkant van de renner (spel +x); de L-delen zijn in het model al gespiegeld.
const PARTS = ['Torso', 'Head', ...['UpperArm', 'Forearm', 'Hand', 'Thigh', 'Shin', 'Foot'].flatMap((n) => [`${n}L`, `${n}R`])];
const SOCK_ACCENT = { rainbow: 0x0a7fdd, yellow: 0xdca800, polka: 0xe02020, green: 0x1d8a3a };

let parts = null;

export async function preloadRiderModel() {
  try {
    const gltf = await new GLTFLoader().loadAsync(`${import.meta.env.BASE_URL}models/rider.glb`);
    const found = {};
    for (const n of PARTS) {
      const o = gltf.scene.getObjectByName(n);
      if (!o) throw new Error(`deel '${n}' ontbreekt`);
      o.traverse((c) => {
        if (!c.isMesh) return;
        c.userData.shared = true;
        for (const m of Array.isArray(c.material) ? c.material : [c.material]) m.userData.shared = true;
      });
      found[n] = o;
    }
    parts = found;
    return true;
  } catch (e) {
    console.warn(`Rennermodel niet geladen (${e.message}), procedurele renner`);
    return false;
  }
}

export const hasRiderModel = () => parts !== null;

// Lycra: fijne breistructuur (normal map) en een zachte glans onder een
// scherende hoek (sheen). Alle modelmaterialen dragen het kleurattribuut van
// het model (ambient occlusion × kleurvariatie) → vertexColors.
function lycra(opts, repX, repY) {
  return formShade(new THREE.MeshPhysicalMaterial({
    roughness: 0.6, vertexColors: true, sheen: 0.25, sheenRoughness: 0.5, sheenColor: 0xffffff,
    normalMap: fabricNormalTexture(repX, repY), normalScale: new THREE.Vector2(0.25, 0.25), ...opts,
  }), [0.55, 0.55, 0.58], 0.5);
}

// Vormschaduw: waar het oppervlak van de kijker wegdraait (de randen van een
// arm, been of romp) wordt de kleur donkerder. Zo blijven ledematen rond
// ogen, ook in vlak licht (bewolkt, wolkenschaduw) waar de zon geen vorm
// geeft. tint = kleur waarmee de rand vermenigvuldigd wordt (huid: warm
// roodbruin, zoals licht dat door de huid schijnt), k = sterkte.
function formShade(mat, tint, k) {
  mat.onBeforeCompile = (sh) => {
    cloudShadowHook(sh);
    sh.fragmentShader = sh.fragmentShader.replace('#include <color_fragment>', `#include <color_fragment>
      {
        float fsNv = clamp(dot(normalize(vNormal), normalize(vViewPosition)), 0.0, 1.0);
        diffuseColor.rgb *= mix(vec3(1.0), vec3(${tint.map((v) => v.toFixed(3)).join(', ')}), pow(1.0 - fsNv, 1.6) * ${k.toFixed(3)});
      }`);
  };
  mat.customProgramCacheKey = () => `form-${tint.join('-')}-${k}`;
  return mat;
}

// Helm in de ploegkleuren: een band rondom boven de rand en twee smalle
// strepen over de kruin, tussen de ventilatiesleuven (die liggen op x = 0 en
// |x| ≈ 0.034, zie build_rider.py). In de shader op de positie in
// hoofdcoördinaten (y = hoogte boven het nekgewricht), want de helm heeft
// geen UV's. De band volgt de schuine helmrand (achter lager).
function helmetMaterial(color, stripe) {
  const mat = new THREE.MeshPhysicalMaterial({
    color, roughness: 0.28, clearcoat: 1, clearcoatRoughness: 0.12, vertexColors: true,
  });
  const c = new THREE.Color(stripe);
  mat.onBeforeCompile = (sh) => {
    cloudShadowHook(sh);
    sh.uniforms.uStripe = { value: c };
    sh.vertexShader = sh.vertexShader
      .replace('#include <common>', '#include <common>\nvarying vec3 vHelm;')
      .replace('#include <begin_vertex>', '#include <begin_vertex>\nvHelm = position;');
    sh.fragmentShader = sh.fragmentShader
      .replace('#include <common>', '#include <common>\nvarying vec3 vHelm;\nuniform vec3 uStripe;')
      .replace('#include <color_fragment>', `#include <color_fragment>
      {
        float hr = vHelm.y + 0.225 * vHelm.z; // hoogte boven de schuine rand
        float band = smoothstep(0.2135, 0.2155, hr) * (1.0 - smoothstep(0.2335, 0.2355, hr));
        float ax = abs(vHelm.x);
        float top = smoothstep(0.0135, 0.0155, ax) * (1.0 - smoothstep(0.0225, 0.0245, ax))
          * smoothstep(0.244, 0.248, hr) * step(-0.085, vHelm.z);
        // vColor = occlusie × sleuven: de strepen blijven in de sleuven donker
        diffuseColor.rgb = mix(diffuseColor.rgb, uStripe * vColor.rgb, max(band, top));
      }`);
  };
  mat.customProgramCacheKey = () => 'helmet-stripe';
  return mat;
}

// Streepkleur: de steunkleur van het tenue; valt die weg tegen de helm, dan
// de bies, en anders wit of antraciet.
function helmetStripe(char) {
  const helm = new THREE.Color(char.helmet);
  const far = (hex) => {
    const k = new THREE.Color(hex);
    return Math.abs(k.r - helm.r) + Math.abs(k.g - helm.g) + Math.abs(k.b - helm.b) > 0.5;
  };
  const kit = KIT[char.jersey];
  const cands = kit ? [kit.accent, kit.accent2] : [SOCK_ACCENT[char.jersey] ?? 0x17181c];
  for (const k of cands) if (k && far(k)) return k;
  return far(0xffffff) ? 0xffffff : 0x17181c;
}

// Materialen die voor alle renners gelijk zijn (broek): één keer gemaakt.
let sharedMats = null;
function sharedMaterials() {
  if (!sharedMats) {
    sharedMats = {
      Lycra: lycra({ color: 0x15161b, roughness: 0.5, sheen: 0.12 }, 110, 60),
    };
    for (const m of Object.values(sharedMats)) m.userData.shared = true;
  }
  return sharedMats;
}

// Per renner eigen materialen voor huid, trui, mouwen, helm, sokken en
// rugnummer; de rest (schoenen, bril, handschoenen...) blijft gedeeld met het
// template. De huid houdt de kleurvariatie van het model (blos,
// lippen, wenkbrauwen) en wordt alleen getint met de huidskleur van de renner.
function riderMaterials(char, number) {
  const accent = SOCK_ACCENT[char.jersey] ?? 0x17181c;
  const rainbow = char.jersey === 'rainbow';
  const armSleeve = lycra({ map: sleeveTexture(char.jersey, true) }, 64, 40);
  return {
    // alleen op de bovenarm (zie buildRealRider): mouw met boord en elastiek
    arm: {
      Sleeve: armSleeve,
      ...(rainbow ? { LycraBand: new THREE.MeshStandardMaterial({ color: RAINBOW[4], roughness: 0.4, vertexColors: true }) } : {}),
    },
    ...sharedMaterials(),
    Skin: formShade(new THREE.MeshStandardMaterial({ color: char.skin, roughness: 0.5, vertexColors: true }),
      [0.56, 0.38, 0.33], 0.85),
    // broekspijp met de zoom in de ploegkleur
    BibLeg: lycra({ map: bibTexture(char.jersey), roughness: 0.5, sheen: 0.12 }, 100, 60),
    Jersey: lycra({ map: riderJerseyTexture(char.jersey) }, 180, 140),
    Sleeve: lycra({ map: sleeveTexture(char.jersey) }, 64, 40),
    Helmet: helmetMaterial(char.helmet, helmetStripe(char)),
    Sock: new THREE.MeshStandardMaterial({
      map: riderSockTexture(accent, rainbow ? RAINBOW.slice(1) : null), roughness: 0.85, vertexColors: true,
      normalMap: fabricNormalTexture(50, 42), normalScale: new THREE.Vector2(0.3, 0.3),
    }),
    SockAccent: new THREE.MeshStandardMaterial({ color: accent, roughness: 0.7, vertexColors: true }),
    RaceNumber: new THREE.MeshStandardMaterial({
      map: raceNumberTexture(number), roughness: 0.85, vertexColors: true, side: THREE.DoubleSide,
    }),
  };
}

function cloneWith(name, mats) {
  const o = parts[name].clone(true);
  o.position.set(0, 0, 0);
  o.rotation.set(0, 0, 0);
  o.traverse((c) => {
    if (c.isMesh && !Array.isArray(c.material) && mats[c.material.name]) c.material = mats[c.material.name];
  });
  return o;
}

const _m = new THREE.Matrix4();
const _lx = new THREE.Vector3(), _ly = new THREE.Vector3(), _lz = new THREE.Vector3();
// Group op `from`, lokale -y wijst naar `to` (ledematen hangen langs -y),
// lokale +z zo veel mogelijk naar voren/boven (biceps en duim goed gedraaid).
// Zonder allocaties: ook per frame bruikbaar (onderarm volgt het stuur).
export function orientLimb(group, from, to) {
  const y = _ly.subVectors(from, to).normalize();
  const z = _lz.set(0, 0.6, 0.8);
  z.addScaledVector(y, -z.dot(y));
  if (z.lengthSq() < 1e-6) z.set(1, 0, 0).addScaledVector(y, -y.x);
  z.normalize();
  const x = _lx.crossVectors(y, z);
  group.quaternion.setFromRotationMatrix(_m.makeBasis(x, y, z));
  group.position.copy(from);
}

// Elleboog voor schouder S en hand H: 2-bone-IK, elleboog omlaag en flare
// naar buiten (racefiets: ingeklapt langs het lijf, MTB: wijd).
function elbowIK(S, H, side, flare) {
  const d = Math.min(Math.max(S.distanceTo(H), 0.08), UPPER + FORE - 0.002);
  const u = new THREE.Vector3().subVectors(H, S).normalize();
  const cosA = (UPPER * UPPER + d * d - FORE * FORE) / (2 * UPPER * d);
  const a = Math.acos(Math.min(1, Math.max(-1, cosA)));
  const pole = new THREE.Vector3(flare * side, -1, -0.25);
  pole.addScaledVector(u, -pole.dot(u)).normalize();
  return S.clone().addScaledVector(u, UPPER * Math.cos(a)).addScaledVector(pole, UPPER * Math.sin(a));
}

function shoulderAt(hip, theta, side) {
  const c = Math.cos(theta), s = Math.sin(theta);
  return new THREE.Vector3(
    SHOULDER[0] * side,
    hip.y + SHOULDER[1] * c - SHOULDER[2] * s,
    hip.z + SHOULDER[1] * s + SHOULDER[2] * c,
  );
}

// Romphoek (rad voorover vanaf verticaal) waarbij de armen gebogen het stuur
// halen. reach = afstand schouder-hand als fractie van de armlengte: lager =
// meer gebogen ellebogen en een plattere rug, hoger = rechterop. Met
// elleboog-anker: bovenarm tot de armsteun.
function solveTorso(hip, hand, elbow, reach) {
  let best = 0.9, err = Infinity;
  const target = elbow ? UPPER * 0.97 : (UPPER + FORE) * reach;
  const goal = elbow ?? hand;
  for (let t = 0.4; t <= 1.45; t += 0.01) {
    const e = Math.abs(shoulderAt(hip, t, 1).distanceTo(goal) - target);
    if (e < err) { err = e; best = t; }
  }
  return best;
}

// anchors: uit het fietsmodel (saddle / hands / elbows, rig-coördinaten,
// x = afstand tot het midden). Zonder anchors: houding van de procedurele fiets.
export function buildRealRider(char, bike, anchors, number) {
  const isMtb = bike?.type === 'mtb';
  const mats = riderMaterials(char, number);
  const g = new THREE.Group();
  const sad = anchors?.saddle;
  const hip = new THREE.Vector3(0, (sad ? sad[1] : 1.0) + HIP_ABOVE_SADDLE, sad ? sad[2] : -0.27);
  const H = [...(anchors?.hands ?? (isMtb ? [0.25, 1.1, 0.45] : [0.2, 1.0, 0.54]))];
  const E = anchors?.elbows ?? null;
  // Greep: dwarse stang (MTB) of duim-boven op remkap/opzetstuur.
  const neutral = !isMtb;
  if (neutral && anchors?.hands) H[1] -= E ? EXT_DROP : HOOD_DROP;
  const handL = new THREE.Vector3(H[0], H[1], H[2]);
  const elbowL = E ? new THREE.Vector3(E[0], E[1], E[2]) : null;

  // Koershouding naar foto's van renners op de remkappen (Van der Poel):
  // romp ~30° (heup-schouder), elleboog ~107° gebogen, bovenarm net voor de
  // verticaal, onderarm licht dalend naar de kappen.
  const theta = solveTorso(hip, handL, elbowL, ARM_REACH);
  const torso = new THREE.Group();
  torso.position.copy(hip);
  torso.rotation.x = theta;
  torso.add(cloneWith('Torso', mats));
  g.add(torso);

  const head = new THREE.Group();
  head.position.set(NECK[0], NECK[1], NECK[2]);
  head.rotation.x = HEAD_PITCH - theta;
  head.add(cloneWith('Head', mats));
  torso.add(head);

  // Armen in rig-ruimte (side +1 = +x = linkerkant van de renner).
  const uppers = [];
  const arms = []; // onderarm + elleboog + handgreep, voor het sturen (models.js)
  for (const side of [1, -1]) {
    const S = shoulderAt(hip, theta, side);
    const hand = new THREE.Vector3(H[0] * side, H[1], H[2]);
    let el;
    if (E) {
      const target = new THREE.Vector3(E[0] * side, E[1], E[2]);
      el = S.clone().add(target.sub(S).normalize().multiplyScalar(UPPER));
    } else {
      el = elbowIK(S, hand, side, isMtb ? 0.55 : 0.2);
    }
    const sfx = side > 0 ? 'L' : 'R';
    const upper = new THREE.Group();
    orientLimb(upper, S, el);
    upper.add(cloneWith(`UpperArm${sfx}`, { ...mats, ...mats.arm }));
    uppers.push(upper);
    const fore = new THREE.Group();
    const end = el.clone().add(hand.clone().sub(el).normalize().multiplyScalar(FORE));
    orientLimb(fore, el, end);
    const fist = cloneWith(`Hand${sfx}`, mats);
    if (neutral) fist.rotation.y = side * Math.PI / 2;
    fore.add(cloneWith(`Forearm${sfx}`, mats), fist);
    g.add(upper, fore);
    arms.push({ fore, elbow: el, grip: hand });
  }

  const mkLeg = (side) => {
    const sfx = side > 0 ? 'L' : 'R';
    const hipG = new THREE.Group();
    hipG.position.set(HIP_X * side, hip.y, hip.z);
    hipG.add(cloneWith(`Thigh${sfx}`, mats));
    const knee = new THREE.Group();
    knee.position.y = -THIGH;
    knee.add(cloneWith(`Shin${sfx}`, mats));
    const foot = new THREE.Group();
    foot.position.y = -SHIN;
    foot.add(cloneWith(`Foot${sfx}`, mats));
    knee.add(foot);
    hipG.add(knee);
    g.add(hipG);
    return { hip: hipG, knee, foot };
  };
  g.userData = {
    legR: mkLeg(1),
    legL: mkLeg(-1),
    ik: { hipY: hip.y, hipZ: hip.z, L1: THIGH, L2: SHIN, footY: ANKLE_UP, footZ: ANKLE_BACK, tilt: FOOT_TILT },
    // Ik-camera (game.js): hoofd-group, de ogen in hoofdcoördinaten
    // (build_rider.py: oogbol op ~0.19 boven het nekgewricht, ~0.1 naar voren)
    // en wat de ik-camera niet toont (romp met hoofd en bovenarmen: die zitten
    // vlak onder de camera; onderarmen en handen blijven).
    head,
    fpHide: [torso, ...uppers],
    arms,
    eye: [0, 0.19, 0.1],
  };
  return g;
}
