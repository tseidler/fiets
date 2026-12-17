// Ik-camera, gedeeld door de race (game.js) en de veldrit (cx/cxRace.js).
// In koershouding hangen de ogen bijna recht boven de handen, dus vanuit het
// echte oog vallen stuur en voorwiel uit beeld. Daarom zit de camera FP_BACK
// achter het oog en op de hoogte van de onderkant van de nek (FP_UP onder het
// oog, rig-assen), en zijn romp, hoofd en bovenarmen
// (rig.userData.fpHide) voor de camera onzichtbaar: eigen laag, die de zon wél
// ziet, dus de schaduw blijft heel. Onderarmen, handen, stuur en voorwiel staan
// onderin beeld, de weg vooruit erboven. Kleiner near-vlak: de onderarmen zijn
// dichtbij.
// Vloeiend: de blik draait naar de rijhouding toe (1/s), de positie volgt de
// renner gedempt (offset t.o.v. de rig, dus vooruit loopt hij niet achter) en
// het hoofd houdt de horizon half recht (FP_ROLL van het leunen).
import * as THREE from 'three';

export const HIDE_LAYER = 1;
// Alleen voor de ik-camera: de onderarmen lopen door tot achter de camera,
// anders zie je de stompjes bij de elleboog (de bovenarmen zijn verborgen).
export const FP_LAYER = 2;
const ARM_EXT = 0.7; // m verlengstuk achter de elleboog
const ARM_R0 = 0.039, ARM_R1 = 0.05; // m straal bij de elleboog en aan het eind
const FP_BACK = 0.45, FP_UP = -0.22; // m t.o.v. het oog: onderkant nek
const FP_TILT = 0.22; // rad blik omlaag
export const FP_FOV = 80;
const FP_NEAR = 0.05;
const FP_ROT_RATE = 7, FP_POS_RATE = 14, FP_POS_RATE_CRASH = 4, FP_ROLL = 0.5;

export class FirstPersonCam {
  // sun: DirectionalLight waarvan de schaduwcamera de verborgen laag moet zien.
  constructor(camera, rig, sun) {
    this.camera = camera;
    this.near = camera.near; // near-vlak van de volgcamera's
    this.on = false;
    for (const part of rig.userData.fpHide ?? []) part.traverse((o) => o.layers.set(HIDE_LAYER));
    camera.layers.enable(HIDE_LAYER);
    this.addArmExtensions(rig);
    sun.shadow.camera.layers.enable(HIDE_LAYER);
    this._eye = new THREE.Vector3();
    this._e = new THREE.Euler(0, 0, 0, 'YXZ');
    this._q = new THREE.Quaternion();
    this._off = new THREE.Vector3(); // gedempte camera-offset t.o.v. de rig
    this._snap = true;
    this._vibT = 0;
  }

  // Verlengstuk per onderarm in het verlengde van de onderarm, vanaf de
  // elleboog naar achteren (de onderarm-group wijst met −y naar de hand).
  // Zelfde huidmateriaal; dat gebruikt vertex colors, dus een lichte AO-kleur.
  addArmExtensions(rig) {
    for (const a of rig.userData.arms ?? []) {
      let mat = null;
      a.fore.children[0]?.traverse((o) => { if (!mat && o.isMesh) mat = o.material; });
      if (!mat) continue;
      const geo = new THREE.CylinderGeometry(ARM_R1, ARM_R0, ARM_EXT, 14, 1, true);
      geo.translate(0, ARM_EXT / 2 - 0.02, 0);
      const n = geo.attributes.position.count;
      geo.setAttribute('color', new THREE.BufferAttribute(new Float32Array(n * 3).fill(0.92), 3));
      const ext = new THREE.Mesh(geo, mat);
      ext.layers.set(FP_LAYER);
      a.fore.add(ext);
    }
  }

  // Aan/uit: verborgen laag en near-vlak. Het eerste frame na aanzetten staat
  // de camera meteen op zijn plek (niet aanglijden).
  setActive(on) {
    this.on = on;
    this._snap = true;
    if (on) {
      this.camera.layers.disable(HIDE_LAYER);
      this.camera.layers.enable(FP_LAYER);
    } else {
      this.camera.layers.enable(HIDE_LAYER);
      this.camera.layers.disable(FP_LAYER);
    }
    this.camera.near = on ? FP_NEAR : this.near;
  }

  // r: {rig, crashed, crashT, invuln, shake, grounded, speed}; rough = hoe hard
  // de ondergrond trilt: true/1 = kasseien, 0.2 = veldrit (gras en zand
  // overal; vol trillen is dan niet prettig spelen). Richting = de rijhouding van de rig
  // (yaw door de bocht en het sturen, pitch met de helling, leunen in de bocht)
  // plus FP_TILT omlaag. Tijdens een val tuimelt de blik mee maar gedempt (de
  // rig maakt hele salto's) en zakken de ogen naar de grond.
  update(dt, r, rough = false) {
    const { rig } = r;
    const e = this._e;
    if (r.crashed) {
      const k = Math.min(1, r.crashT / 0.5);
      e.set(FP_TILT + 0.6 * k + Math.sin(r.crashT * 9) * 0.25, rig.rotation.y, rig.rotation.z * 1.5);
      this._eye.set(rig.position.x, rig.position.y + 1.45 - 1.1 * k, rig.position.z);
    } else {
      rig.updateMatrixWorld(true);
      const [ex, ey, ez] = rig.userData.eye;
      this._eye.set(ex, ey, ez);
      rig.userData.head.localToWorld(this._eye);
      // Oog → rig-ruimte, daar achteruit/omhoog, terug naar de wereld.
      rig.worldToLocal(this._eye);
      this._eye.y += FP_UP;
      this._eye.z -= FP_BACK;
      rig.localToWorld(this._eye);
      e.set(rig.rotation.x + FP_TILT, rig.rotation.y, rig.rotation.z * FP_ROLL);
    }
    // In rig-termen (kijkt naar +z, +x-rotatie = omlaag). Een camera kijkt
    // naar -z: q·Ry(π) = Ry(yaw+π)·Rx(−pitch)·Rz(−roll).
    e.y += Math.PI;
    e.x = -e.x;
    e.z = -e.z;
    this._q.setFromEuler(e);
    this._eye.sub(rig.position);
    const cam = this.camera;
    if (this._snap) {
      this._snap = false;
      cam.quaternion.copy(this._q);
      this._off.copy(this._eye);
    } else {
      cam.quaternion.slerp(this._q, 1 - Math.exp(-dt * FP_ROT_RATE));
      // Tijdens een val en de eerste 0.6 s erna (invuln start op 2) trager:
      // zakken naar de grond en weer opstaan zonder ruk.
      const rate = r.crashed || r.invuln > 1.4 ? FP_POS_RATE_CRASH : FP_POS_RATE;
      this._off.lerp(this._eye, 1 - Math.exp(-dt * rate));
    }
    cam.position.copy(rig.position).add(this._off);
    // Trillen (ruwe ondergrond, landing, val): vloeiende ruis uit een paar
    // sinussen in plaats van elk frame een willekeurige ruk.
    let amp = r.shake * 0.05;
    if (rough && r.grounded) amp += (0.004 + r.speed * 0.0005) * Number(rough);
    if (amp > 0) {
      const t = (this._vibT += dt);
      cam.position.x += amp * (Math.sin(t * 71) * 0.6 + Math.sin(t * 113 + 1.7) * 0.4);
      cam.position.y += amp * (Math.sin(t * 89 + 0.4) * 0.6 + Math.sin(t * 137 + 2.9) * 0.4);
    }
  }
}
