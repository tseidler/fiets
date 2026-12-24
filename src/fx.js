// Kleine stofwolkjes: achter het achterwiel op de kasseien en bij een landing.
// Vaste pool sprites (geen allocaties tijdens het rijden); elke puf stijgt
// iets op, dijt uit en vervaagt.
import * as THREE from 'three';

function dustTexture() {
  const c = document.createElement('canvas');
  c.width = c.height = 64;
  const g = c.getContext('2d');
  const grd = g.createRadialGradient(32, 32, 0, 32, 32, 32);
  grd.addColorStop(0, 'rgba(255,255,255,0.9)');
  grd.addColorStop(0.5, 'rgba(255,255,255,0.35)');
  grd.addColorStop(1, 'rgba(255,255,255,0)');
  g.fillStyle = grd;
  g.fillRect(0, 0, 64, 64);
  const t = new THREE.CanvasTexture(c);
  t.colorSpace = THREE.SRGBColorSpace;
  return t;
}

export class DustFX {
  // color/alpha: stof (zandkleur) of opspattend water (lichtgrijs, dunner).
  constructor(scene, n = 40, color = 0xb9a888, alpha = 0.45) {
    this.alpha = alpha;
    this.tex = dustTexture();
    this.pool = [];
    this.next = 0;
    for (let i = 0; i < n; i++) {
      const m = new THREE.SpriteMaterial({ map: this.tex, color, transparent: true, depthWrite: false, opacity: 0 });
      const s = new THREE.Sprite(m);
      s.visible = false;
      scene.add(s);
      this.pool.push({ s, m, age: 1, life: 1, vx: 0, vy: 0, vz: 0, size: 1 });
    }
    this.acc = 0;
  }

  puff(x, y, z, size = 0.6, life = 0.9, spread = 0.6) {
    const p = this.pool[this.next];
    this.next = (this.next + 1) % this.pool.length;
    p.s.position.set(x + (Math.random() - 0.5) * 0.3, y + 0.1, z);
    p.vx = (Math.random() - 0.5) * spread;
    p.vy = 0.3 + Math.random() * 0.4;
    p.vz = -0.6 - Math.random() * 0.6; // blijft achter de renner hangen
    p.age = 0;
    p.life = life;
    p.size = size;
    p.s.visible = true;
  }

  // Continue stofspoor (bijv. op kasseien): rate puffen per seconde.
  trail(dt, rate, x, y, z) {
    this.acc += dt * rate;
    while (this.acc >= 1) {
      this.acc -= 1;
      this.puff(x, y, z, 0.45, 0.8, 0.5);
    }
  }

  // Opspattend water achter een wiel: kans per frame i.p.v. een teller, zodat
  // veel renners tegelijk kunnen spatten.
  spray(dt, rate, x, y, z) {
    if (Math.random() < dt * rate) this.puff(x, y, z, 0.34, 0.45, 0.5);
  }

  // Landing: een kring stof rond de wielen.
  burst(x, y, z) {
    for (let i = 0; i < 7; i++) this.puff(x, y, z + (Math.random() - 0.5) * 1.2, 0.7, 1.0, 1.6);
  }

  update(dt) {
    for (const p of this.pool) {
      if (!p.s.visible) continue;
      p.age += dt;
      const t = p.age / p.life;
      if (t >= 1) { p.s.visible = false; continue; }
      p.s.position.x += p.vx * dt;
      p.s.position.y += p.vy * dt;
      p.s.position.z += p.vz * dt;
      const sc = p.size * (0.6 + t * 2.2);
      p.s.scale.set(sc, sc, 1);
      p.m.opacity = this.alpha * (1 - t) * Math.min(1, t * 6);
    }
  }
}
