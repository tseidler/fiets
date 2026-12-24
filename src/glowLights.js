// Gloeilichten: een klein vast aantal puntlichten (zonder schaduw) dat
// meereist met de dichtstbijzijnde lichtbronnen in beeld: de rode fakkels in
// het publiek, de lampjes van een frietkraam. Het aantal lichten in de scène
// blijft gelijk (anders compileert three alle shaders opnieuw); een licht
// dooft eerst uit voordat het naar een andere bron verhuist.
// Niet op de telefoon: elk puntlicht kost rekenwerk in elke belichte pixel.
import * as THREE from 'three';
import { IS_MOBILE } from './touch.js';

const SLOTS = 2;
const NEAR = 30, FAR = 46; // m van het focuspunt: volle sterkte ↔ uit
const FADE = 4; // per seconde
const RESCAN = 0.2; // s tussen twee keer bronnen kiezen

export class GlowLights {
  constructor(scene, on) {
    this.slots = [];
    this.t = 0;
    this.best = [];
    if (IS_MOBILE) return;
    for (let i = 0; i < SLOTS; i++) {
      const light = new THREE.PointLight(0xffffff, 0, 15, 2);
      light.visible = on;
      scene.add(light);
      this.slots.push({ light, em: null, k: 0 });
    }
  }

  // Aan/uit met de kwaliteitstoets (verandert het aantal lichten in de shaders).
  setEnabled(on) {
    for (const s of this.slots) s.light.visible = on;
  }

  // emitters: [{ pos: Vector3, color, power, seed }] rond het focuspunt
  // (wereldcoördinaten); fill(out) wordt alleen bij een rescan aangeroepen.
  update(dt, time, focus, fill) {
    if (!this.slots.length || !this.slots[0].light.visible) return;
    this.t -= dt;
    if (this.t <= 0) {
      this.t = RESCAN;
      const list = [];
      fill(list);
      for (const e of list) e.d = e.pos.distanceTo(focus);
      this.best = list.filter((e) => e.d < FAR).sort((a, b) => a.d - b.d).slice(0, SLOTS);
      // Een bezette bron houdt zijn licht (herkend aan de sleutel).
      for (const s of this.slots) {
        if (!s.em) continue;
        const same = this.best.find((e) => e.key === s.em.key);
        if (same) s.em = same; else s.gone = true;
      }
    }
    for (const s of this.slots) {
      if (s.gone || !s.em) {
        s.k = Math.max(0, s.k - dt * FADE);
        if (s.k === 0) {
          s.gone = false;
          s.em = this.best.find((e) => !this.slots.some((o) => o.em && o.em.key === e.key)) || null;
        }
      } else {
        s.k = Math.min(1, s.k + dt * FADE);
      }
      const e = s.em;
      if (!e || s.k === 0) { s.light.intensity = 0; continue; }
      const d = e.pos.distanceTo(focus);
      const reach = 1 - Math.min(1, Math.max(0, (d - NEAR) / (FAR - NEAR)));
      const flicker = e.flicker ? 1 + Math.sin(time * 27 + e.seed) * 0.22 + Math.sin(time * 61 + e.seed * 3) * 0.1 : 1;
      s.light.position.copy(e.pos);
      s.light.color.set(e.color);
      s.light.intensity = e.power * s.k * reach * flicker;
    }
  }
}
