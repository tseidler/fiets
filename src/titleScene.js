// Achtergrond van het titelscherm: een willekeurig stuk parcours uit het spel
// (lucht, landschap, dorp en publiek), met een kopgroepje van vier renners dat
// erdoorheen rijdt. De camera rijdt schuin achter de groep mee en schuift
// langzaam heen en weer. Geen obstakels, geen besturing.
import * as THREE from 'three';
import { Terrain } from './terrain.js';
import { RNG } from './rng.js';
import { Environment, pickAmbiance } from './environment.js';
import { buildRig } from './models.js';
import { poseRider, groundRider } from './peloton.js';
import { CHARACTERS, BOTS, BIKES, bikeById } from './data.js';

const SPEED = 10; // m/s (36 km/u): rustig genoeg om het decor te zien
const PEDAL_STROKE = 0.28;
// Groepje: [dz, dx] t.o.v. de kop; twee naast elkaar, twee erachter.
const FORMATION = [[0, -0.45], [0, 0.45], [-2.1, -0.2], [-4.1, 0.35]];

export class TitleScene {
  constructor(renderer, char) {
    this.scene = new THREE.Scene();
    this.camera = new THREE.PerspectiveCamera(50, window.innerWidth / window.innerHeight, 0.3, 12000);
    const rng = new RNG((Math.random() * 2 ** 32) >>> 0);
    this.terrain = new Terrain(rng.fork(3), null);
    this.env = new Environment(renderer, this.scene, this.camera, rng, pickAmbiance(rng.fork(0)), this.terrain, null);
    this.env.world.gameplay = false;

    // Start net vóór een publiekszone (dorp + toeschouwers langs de weg).
    const course = this.env.world.course;
    this.z = 700;
    for (let z = 700; z < 12000; z += 40) {
      const zn = course.zoneAt(z);
      if (zn.type === 'publiek') { this.z = zn.start - 60; break; }
    }

    // De gekozen renner + drie anderen, elk op een eigen fiets.
    const others = [...CHARACTERS.filter((c) => c.id !== char.id), ...BOTS];
    const crew = [char, ...[...others].sort(() => rng.next() - 0.5).slice(0, 3)];
    const raceBikes = BIKES.filter((b) => b.type === 'race');
    this.riders = crew.map((c, i) => {
      const bike = c.previewBike ? bikeById(c.previewBike) : rng.pick(raceBikes);
      const rig = buildRig(c, bike);
      rig.rotation.order = 'YXZ';
      this.scene.add(rig);
      return {
        rig, dz: FORMATION[i][0], x: FORMATION[i][1], vx: 0, speed: SPEED, grounded: true, vy: 0,
        z: 0, phase: rng.next() * Math.PI * 2, wobble: rng.next() * 10,
      };
    });
    this.time = 0;
    this._look = new THREE.Vector3();
  }

  update(dt) {
    this.time += dt;
    this.z += SPEED * dt;
    const t = this.terrain;
    for (const r of this.riders) {
      // Een beetje leven in de groep: kleine zijwaartse schommeling.
      const x = r.x + Math.sin(this.time * 0.35 + r.wobble) * 0.25;
      r.vx = (x - (r.xNow ?? x)) / Math.max(dt, 1e-3);
      r.xNow = x;
      r.z = this.z + r.dz;
      r.phase += (Math.PI / PEDAL_STROKE) * 0.95 * dt;
      r.rig.position.set(t.curveAt(r.z) + x, t.heightAt(r.z), r.z);
      poseRider(r.rig, t, r, dt);
      r.rig.userData.animate(dt, { phase: r.phase, speed: SPEED });
      groundRider(r.rig, t, r.z);
    }

    // Camera op de linker wegrand, een paar meter achter de groep, kijkt
    // schuin vooruit: de renners rechts op de voorgrond, de weg met dorp en
    // publiek erachter. Schuift langzaam dichterbij en weer terug. Niet
    // achteruit kijken: het decor wordt alleen vóór de groep opgebouwd.
    const drift = Math.sin(this.time * 0.08);
    const zc = this.z - 8 + drift * 1.5;
    // Publiek staat vanaf ~4.2 m van de wegas: camera blijft op het asfalt.
    this.camera.position.set(t.curveAt(zc) + 2.6 - drift * 0.5, t.heightAt(zc) + 2.3 + drift * 0.3, zc);
    // Iets omlaag kijken: de groep staat dan boven het toetsenblok in beeld.
    const zl = this.z + 10;
    this._look.set(t.curveAt(zl) - 0.3, t.heightAt(zl) + 0.1, zl);
    this.camera.lookAt(this._look);

    this.env.followSun(t.curveAt(this.z), t.heightAt(this.z), this.z - 10);
    this.env.update(dt, this.time, 0, this.riders[0].rig.position);
    this.env.world.update(this.z, dt, this.time);
    this.env.post.tick(dt);
  }

  render() {
    this.env.render(this.camera);
  }

  resize(aspect) {
    this.camera.aspect = aspect;
    this.camera.updateProjectionMatrix();
    this.env.post.resize();
  }

  dispose() {
    this.env.dispose();
  }
}
