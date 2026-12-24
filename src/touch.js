// Spelen op de telefoon: touch-besturing en schudden.
//   - Slepen: elke vinger kiest na AXIS_LOCK_PX een as. Horizontaal = sturen
//     (analoog, STEER_PX = vol uitslag, loslaten = rechtdoor), verticaal =
//     vermogen (omhoog harder, omlaag zachter; verder omlaag op 0 W = remmen).
//     Werkt met één duim (portrait) en met twee duimen tegelijk (landscape).
//   - Tikken (kort, zonder slepen) = springen.
//   - Schudden = springen (devicemotion; iOS vraagt eerst toestemming, zie
//     enableMotion, alleen via https).
// De races lezen het met touch.consume() één keer per frame.

// Telefoon/tablet (of ?mobile om op een computer te testen).
export const IS_MOBILE = new URLSearchParams(location.search).has('mobile') ||
  (typeof matchMedia === 'function' && matchMedia('(pointer: coarse)').matches);

const AXIS_LOCK_PX = 12;
const STEER_PX = 70; // px zijwaarts voor vol sturen
const POWER_W_PER_PX = 2.2; // W per px verticaal slepen
const BRAKE_PX = 24; // px onder het hoogste punt van de vinger: remmen (op 0 W)
const TAP_MS = 260, TAP_PX = 10;
const SHAKE = 14; // m/s² (zonder zwaartekracht) voor een schud-sprong
const SHAKE_COOLDOWN = 700; // ms: één schudbeweging is één sprong

class TouchInput {
  constructor() {
    this.pointers = new Map();
    this.dW = 0;
    this.jump = false;
    this.lastShake = 0;
    this.motionOn = false;
    this._prevG = null;
  }

  // Luistert op het element (het rendercanvas) naar aanraking.
  attach(el) {
    const opts = { passive: false };
    el.addEventListener('pointerdown', (e) => this.down(e), opts);
    el.addEventListener('pointermove', (e) => this.move(e), opts);
    el.addEventListener('pointerup', (e) => this.up(e, true), opts);
    el.addEventListener('pointercancel', (e) => this.up(e, false), opts);
  }

  down(e) {
    if (e.pointerType === 'mouse') return;
    e.preventDefault();
    this.pointers.set(e.pointerId, { x0: e.clientX, y0: e.clientY, y: e.clientY, top: e.clientY, t0: performance.now(), axis: null, steer: 0 });
  }

  move(e) {
    const p = this.pointers.get(e.pointerId);
    if (!p) return;
    e.preventDefault();
    const dx = e.clientX - p.x0, dy = e.clientY - p.y0;
    if (!p.axis && Math.hypot(dx, dy) > AXIS_LOCK_PX) {
      p.axis = Math.abs(dx) > Math.abs(dy) ? 'x' : 'y';
      p.y = e.clientY;
      p.top = e.clientY;
    }
    if (p.axis === 'x') {
      p.steer = Math.max(-1, Math.min(1, -dx / STEER_PX)); // naar links slepen = links (+)
    } else if (p.axis === 'y') {
      this.dW += -(e.clientY - p.y) * POWER_W_PER_PX;
      p.y = e.clientY;
      p.top = Math.min(p.top, e.clientY);
    }
  }

  up(e, normal) {
    const p = this.pointers.get(e.pointerId);
    if (!p) return;
    this.pointers.delete(e.pointerId);
    if (!normal) return;
    const moved = Math.hypot(e.clientX - p.x0, e.clientY - p.y0);
    if (!p.axis && moved < TAP_PX && performance.now() - p.t0 < TAP_MS) this.jump = true;
  }

  // Schudden: vraagt op iOS toestemming (moet vanuit een tik gebeuren).
  async enableMotion() {
    if (this.motionOn || typeof DeviceMotionEvent === 'undefined') return;
    try {
      if (typeof DeviceMotionEvent.requestPermission === 'function') {
        const r = await DeviceMotionEvent.requestPermission();
        if (r !== 'granted') return;
      }
    } catch {
      return;
    }
    this.motionOn = true;
    window.addEventListener('devicemotion', (e) => this.onMotion(e));
  }

  onMotion(e) {
    let mag;
    const a = e.acceleration;
    if (a && a.x != null) {
      mag = Math.hypot(a.x, a.y, a.z);
    } else {
      // Alleen met zwaartekracht: de verandering tussen twee metingen.
      const g = e.accelerationIncludingGravity;
      if (!g || g.x == null) return;
      const prev = this._prevG;
      this._prevG = { x: g.x, y: g.y, z: g.z };
      if (!prev) return;
      mag = Math.hypot(g.x - prev.x, g.y - prev.y, g.z - prev.z);
    }
    const now = performance.now();
    if (mag > SHAKE && now - this.lastShake > SHAKE_COOLDOWN) {
      this.lastShake = now;
      this.jump = true;
    }
  }

  // Eén keer per frame: {steer (−1..1, + = links), dW (W sinds vorige keer),
  // brakeHold (vinger omlaag gesleept), jump}.
  consume() {
    let steer = 0, brakeHold = false;
    for (const p of this.pointers.values()) {
      if (p.axis === 'x') steer += p.steer;
      else if (p.axis === 'y' && p.y - p.top > BRAKE_PX) brakeHold = true;
    }
    const out = { steer: Math.max(-1, Math.min(1, steer)), dW: this.dW, brakeHold, jump: this.jump };
    this.dW = 0;
    this.jump = false;
    return out;
  }
}

export const touch = new TouchInput();

// Portrait: de camera houdt een horizontale kijkhoek van ~H_PORTRAIT graden
// (anders zie je in een smal, staand scherm maar een reepje baan). Geeft de
// verticale FOV voor three.js.
const H_PORTRAIT = 70;
// Liggend op een (breed) telefoonscherm: horizontaal hooguit H_MAX graden,
// anders kijk je bijna als door een visoog en moet er veel meer getekend
// worden (publiek, bomen, renners).
const H_MAX = 100;
export function fitFov(vfov, aspect) {
  if (aspect >= 1) {
    if (!IS_MOBILE) return vfov;
    const vMax = (2 * Math.atan(Math.tan((H_MAX * Math.PI) / 360) / aspect) * 180) / Math.PI;
    return Math.min(vfov, vMax);
  }
  const v = (2 * Math.atan(Math.tan((H_PORTRAIT * Math.PI) / 360) / aspect) * 180) / Math.PI;
  return Math.min(108, Math.max(vfov, v));
}

// Klassement op een klein scherm: alleen de koploper en de renners rond de
// speler (max rijen), anders bedekt een veld van twaalf het halve beeld.
// me = index van de speler in de gesorteerde lijst; geeft de indices terug.
export function standingsWindow(n, me, max = 5) {
  if (!IS_MOBILE || n <= max) return null;
  let a = Math.max(1, Math.min(n - (max - 1), me - Math.floor((max - 1) / 2)));
  const out = [0];
  for (let i = a; out.length < max; i++) out.push(i);
  return out;
}
