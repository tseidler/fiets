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

// Romphoek zonder allocaties (voor pose(), elke frame bruikbaar): zelfde
// zoektocht als solveTorso, schouder van de linkerkant naar (gx, gy, gz).
function solveTheta(hipY, hipZ, gx, gy, gz, target) {
  let best = 0.9, err = Infinity;
  const dx = SHOULDER[0] - gx;
  for (let t = 0.4; t <= 1.45; t += 0.01) {
    const c = Math.cos(t), s = Math.sin(t);
    const y = hipY + SHOULDER[1] * c - SHOULDER[2] * s - gy;
    const z = hipZ + SHOULDER[1] * s + SHOULDER[2] * c - gz;
    const e = Math.abs(Math.sqrt(dx * dx + y * y + z * z) - target);
    if (e < err) { err = e; best = t; }
  }
  return best;
}

const _S = new THREE.Vector3(), _H = new THREE.Vector3(), _E = new THREE.Vector3(), _u = new THREE.Vector3();
const _pole = new THREE.Vector3(), _end = new THREE.Vector3();
const _qa = new THREE.Quaternion(), _qb = new THREE.Quaternion();
const AX = new THREE.Vector3(1, 0, 0), AY = new THREE.Vector3(0, 1, 0);

// anchors: uit het fietsmodel (saddle / hands / elbows, rig-coördinaten,
// x = afstand tot het midden). Zonder anchors: houding van de procedurele fiets.
//
// userData.pose({stand, look, drink, cheer}) zet de houding (alles 0..1, look
// −1..1 = over de linker/rechterschouder):
//   stand  uit het zadel (sprint, steile klim): heup naar voren en omhoog
//          tot het been onderin gestrekt is, armen iets gestrekter,
//   look   omkijken: hoofd draait, de romp een beetje mee,
//   drink  linkerhand met de bidon naar de mond,
//   cheer  armen in de lucht, romp rechtop (de winnaar op de streep).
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
  const flare = isMtb ? 0.55 : 0.2;

  // Koershouding naar foto's van renners op de remkappen (Van der Poel):
  // romp ~30° (heup-schouder), elleboog ~107° gebogen, bovenarm net voor de
  // verticaal, onderarm licht dalend naar de kappen.
  const theta0 = solveTorso(hip, handL, elbowL, ARM_REACH);
  const torso = new THREE.Group();
  torso.rotation.order = 'YXZ';
  torso.add(cloneWith('Torso', mats));
  g.add(torso);

  const head = new THREE.Group();
  head.position.set(NECK[0], NECK[1], NECK[2]);
  head.add(cloneWith('Head', mats));
  torso.add(head);

  // Armen in rig-ruimte (side +1 = +x = linkerkant van de renner).
  const uppers = [];
  const arms = []; // onderarm + elleboog + handgreep, voor het sturen (models.js)
  for (const side of [1, -1]) {
    const sfx = side > 0 ? 'L' : 'R';
    const upper = new THREE.Group();
    upper.add(cloneWith(`UpperArm${sfx}`, { ...mats, ...mats.arm }));
    uppers.push(upper);
    const fore = new THREE.Group();
    const fist = cloneWith(`Hand${sfx}`, mats);
    if (neutral) fist.rotation.y = side * Math.PI / 2;
    fore.add(cloneWith(`Forearm${sfx}`, mats), fist);
    g.add(upper, fore);
    arms.push({ side, upper, fore, elbow: new THREE.Vector3(), grip: new THREE.Vector3(H[0] * side, H[1], H[2]), free: false });
  }
  // Bidon in de linkerhand, alleen zichtbaar tijdens het drinken.
  const bottle = new THREE.Mesh(new THREE.CylinderGeometry(0.034, 0.034, 0.17, 10),
    new THREE.MeshStandardMaterial({ color: 0xf2f2f2, roughness: 0.5 }));
  bottle.position.set(0, -FORE - 0.02, 0.05);
  bottle.rotation.x = 0.5;
  bottle.visible = false;
  arms[0].fore.add(bottle);

  const legs = [];
  const mkLeg = (side) => {
    const sfx = side > 0 ? 'L' : 'R';
    const hipG = new THREE.Group();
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
    legs.push({ side, hipG });
    return { hip: hipG, knee, foot };
  };
  const ik = { hipY: hip.y, hipZ: hip.z, L1: THIGH, L2: SHIN, footY: ANKLE_UP, footZ: ANKLE_BACK, tilt: FOOT_TILT };
  const legR = mkLeg(1), legL = mkLeg(-1);

  // Hoe hoog de heup mag komen als hij `fwd` naar voren schuift: het been
  // moet onderin de trap nog net gestrekt het pedaal halen.
  const bbY = anchors?.bbY ?? 0.42, bbZ = anchors?.bbZ ?? 0.02, pedR = anchors?.pedR ?? 0.17;
  const reach = THIGH + SHIN - 0.03;
  const hipTop = (hz) => {
    const dz = hz - (bbZ + ANKLE_BACK);
    return bbY - pedR + ANKLE_UP + Math.sqrt(Math.max(0.01, reach * reach - dz * dz));
  };

  const pose = ({ stand = 0, look = 0, drink = 0, cheer = 0 } = {}) => {
    // heup: uit het zadel naar voren en omhoog
    const hz = hip.z + 0.13 * stand;
    const hy = hip.y + stand * Math.max(0, Math.min(0.1, hipTop(hz) - hip.y));
    ik.hipY = hy;
    ik.hipZ = hz;
    for (const l of legs) l.hipG.position.set(HIP_X * l.side, hy, hz);
    // romp: staand iets gestrekter armen, juichend rechtop
    let theta = theta0;
    if (!E && stand > 0.001) theta = solveTheta(hy, hz, H[0], H[1], H[2], (UPPER + FORE) * (ARM_REACH + 0.1 * stand));
    theta *= 1 - 0.5 * cheer;
    torso.position.set(0, hy, hz);
    torso.rotation.set(theta, look * 0.22, 0);
    // hoofd: blik vooruit (absolute hoek), omkijken rond de verticale as
    _qa.setFromAxisAngle(AX, -theta);
    _qb.setFromAxisAngle(AY, look * 1.25);
    head.quaternion.copy(_qa).multiply(_qb).multiply(_qa.setFromAxisAngle(AX, HEAD_PITCH - 0.2 * cheer));
    const c = Math.cos(theta), s = Math.sin(theta);
    bottle.visible = drink > 0.3;
    for (const a of arms) {
      const side = a.side;
      _S.set(SHOULDER[0] * side, hy + SHOULDER[1] * c - SHOULDER[2] * s, hz + SHOULDER[1] * s + SHOULDER[2] * c);
      if (E) {
        _E.set(E[0] * side, E[1], E[2]).sub(_S).normalize().multiplyScalar(UPPER).add(_S);
        _H.copy(a.grip);
      } else {
        _H.copy(a.grip);
        _pole.set(flare * side, -1, -0.25);
        let k = cheer;
        if (cheer > 0) {
          _u.set(_S.x + side * 0.3, _S.y + 0.48, _S.z + 0.1);
          _H.lerp(_u, cheer);
          _u.set(side, -0.15, -0.4);
          _pole.lerp(_u, cheer);
        }
        if (side > 0 && drink > 0) {
          // mond: voor en boven het nekgewricht
          _u.set(0.05, hy + NECK[1] * c + 0.07, hz + NECK[1] * s + 0.2);
          _H.lerp(_u, drink);
          _u.set(0.35, -1, 0.15); // elleboog omlaag, iets naar buiten
          _pole.lerp(_u, drink);
          k = Math.max(k, drink);
        }
        a.free = k > 0.05;
        // 2-bone-IK: elleboog in het vlak van schouder, hand en pole
        const d = Math.min(Math.max(_S.distanceTo(_H), 0.08), UPPER + FORE - 0.002);
        _u.subVectors(_H, _S).normalize();
        const cosA = (UPPER * UPPER + d * d - FORE * FORE) / (2 * UPPER * d);
        const ang = Math.acos(Math.min(1, Math.max(-1, cosA)));
        _pole.addScaledVector(_u, -_pole.dot(_u)).normalize();
        _E.copy(_S).addScaledVector(_u, UPPER * Math.cos(ang)).addScaledVector(_pole, UPPER * Math.sin(ang));
      }
      orientLimb(a.upper, _S, _E);
      _end.subVectors(_H, _E).normalize().multiplyScalar(FORE).add(_E);
      orientLimb(a.fore, _E, _end);
      a.elbow.copy(_E);
    }
  };
  pose();

  g.userData = {
    legR,
    legL,
    ik,
    pose,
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
