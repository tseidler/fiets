// 3D-gras langs de weg: duizenden polletjes sprieten als InstancedMesh, in
// rijen van ROW m die met de speler mee naar voren schuiven (zoals een
// Scroller). Elke rij heeft een vaste willekeurige indeling; bij verplaatsen
// worden alleen de matrices opnieuw berekend (hoogte uit terrain). Wind zit in
// de vertex shader: de toppen zwiepen, de voet staat stil.
import * as THREE from 'three';
import { cloudShadowHook, crossWind } from './cloudShadow.js';

const ROW = 8; // m per rij
const ROWS = 18; // ~145 m vooruit
const PER_ROW = 1300; // polletjes per rij (beide kanten samen)
const INNER = 4.3; // vanaf hier gras (wegberm met grind ervoor)
const OUTER = 26;

// Eén polletje: BLADES sprieten, elk een smalle strip van 2 segmenten +
// punt; kleur van donker (voet) naar licht (top), normalen omhoog zodat
// beide zijden gelijk belicht worden (zoals gras in het echt oogt).
function clumpGeometry(rand) {
  const BLADES = 6;
  const pos = [], col = [], nor = [], idx = [];
  const base = new THREE.Color(0x2c4319), tip = new THREE.Color(0x8f9c4e);
  for (let b = 0; b < BLADES; b++) {
    const a = rand() * Math.PI * 2;
    const r = rand() * 0.12;
    const ox = Math.cos(a) * r, oz = Math.sin(a) * r;
    const h = 0.22 + rand() * 0.3;
    const w = 0.022 + rand() * 0.018;
    const lean = (rand() - 0.5) * 0.35;
    const dir = rand() * Math.PI * 2;
    const dx = Math.cos(dir), dz = Math.sin(dir); // breedte-richting
    const bx = -dz * lean, bz = dx * lean; // overhelling loodrecht daarop
    const start = pos.length / 3;
    const segs = [0, 0.45, 0.8, 1.0];
    for (let i = 0; i < segs.length; i++) {
      const t = segs[i];
      const ww = w * (1 - t * 0.9);
      const y = h * t;
      const cx = ox + bx * t * t * h, cz = oz + bz * t * t * h;
      const c = base.clone().lerp(tip, Math.pow(t, 0.8));
      if (i < segs.length - 1) {
        pos.push(cx - dx * ww, y, cz - dz * ww, cx + dx * ww, y, cz + dz * ww);
        col.push(c.r, c.g, c.b, c.r, c.g, c.b);
        nor.push(0, 1, 0, 0, 1, 0);
      } else {
        pos.push(cx, y, cz);
        col.push(c.r, c.g, c.b);
        nor.push(0, 1, 0);
      }
    }
    // strips: (0,1,2,3) (2,3,4,5) dan punt (4,5,6)
    idx.push(start, start + 1, start + 2, start + 1, start + 3, start + 2);
    idx.push(start + 2, start + 3, start + 4, start + 3, start + 5, start + 4);
    idx.push(start + 4, start + 5, start + 6);
  }
  const g = new THREE.BufferGeometry();
  g.setAttribute('position', new THREE.Float32BufferAttribute(pos, 3));
  g.setAttribute('normal', new THREE.Float32BufferAttribute(nor, 3));
  g.setAttribute('color', new THREE.Float32BufferAttribute(col, 3));
  g.setIndex(idx);
  return g;
}

export class GrassField {
  constructor(scene, terrain, rand) {
    this.terrain = terrain;
    this.uniforms = { uTime: { value: 0 } };
    const rnd = () => rand(0, 1);
    this.geo = clumpGeometry(rnd);
    this.mat = new THREE.MeshStandardMaterial({ vertexColors: true, side: THREE.DoubleSide, roughness: 0.9 });
    this.mat.onBeforeCompile = (sh) => {
      cloudShadowHook(sh);
      sh.uniforms.uTime = this.uniforms.uTime;
      sh.uniforms.uCross = crossWind;
      sh.vertexShader = sh.vertexShader
        .replace('#include <common>', '#include <common>\nuniform float uTime;\nuniform float uCross;')
        .replace('#include <begin_vertex>', `#include <begin_vertex>
          // wind: golvende vlagen over het veld, kwadratisch naar de top
          vec3 ip = vec3(instanceMatrix[3][0], 0.0, instanceMatrix[3][2]);
          float bend = pow(clamp(position.y / 0.6, 0.0, 1.0), 2.0);
          float gust = sin(uTime * 1.3 + ip.x * 0.11 + ip.z * 0.07) * 0.5 + 0.5;
          float w = sin(uTime * 3.1 + ip.x * 0.9 + ip.z * 0.6) * (0.05 + 0.09 * gust);
          // zijwind: het hele veld buigt met de wind mee
          transformed.x += w * bend + uCross * (0.2 + 0.14 * gust) * bend;
          transformed.z += w * 0.6 * bend;`);
    };
    this.rows = [];
    const m = new THREE.Matrix4(), q = new THREE.Quaternion(), e = new THREE.Euler();
    const col = new THREE.Color();
    for (let r = 0; r < ROWS; r++) {
      const mesh = new THREE.InstancedMesh(this.geo, this.mat, PER_ROW);
      mesh.castShadow = false;
      mesh.receiveShadow = true;
      mesh.frustumCulled = false; // matrices zitten wereldwijd verspreid
      // vaste indeling: zijde, afstand tot de wegas (dichter bij de weg
      // dichter gras), positie in de rij, draaiing, schaal en kleurtint
      const layout = [];
      for (let i = 0; i < PER_ROW; i++) {
        const side = i % 2 === 0 ? -1 : 1;
        const t = Math.pow(rnd(), 1.6);
        layout.push({
          dx: side * (INNER + t * (OUTER - INNER)),
          dz: rnd() * ROW,
          rot: rnd() * Math.PI * 2,
          s: (0.7 + rnd() * 0.7) * (1 - 0.45 * t), // verder van de weg korter (gemaaid → weiland)
        });
        const dry = rnd();
        col.setRGB(0.85 + dry * 0.25, 0.92 + dry * 0.08, 0.75 + rnd() * 0.2);
        mesh.setColorAt(i, col);
      }
      mesh.userData.layout = layout;
      scene.add(mesh);
      this.rows.push({ mesh, z: r * ROW - 16 });
    }
    this._m = m; this._q = q; this._e = e;
    for (const row of this.rows) this.place(row);
  }

  place(row) {
    const { mesh } = row;
    const { _m: m, _q: q, _e: e } = this;
    const v = new THREE.Vector3(), sc = new THREE.Vector3();
    const layout = mesh.userData.layout;
    for (let i = 0; i < layout.length; i++) {
      const L = layout[i];
      const z = row.z + L.dz;
      // Bij een smallere/bredere weg schuift het gras mee met de berm.
      const x = this.terrain.curveAt(z) + L.dx + Math.sign(L.dx) * (this.terrain.roadWidthAt(z) / 2 - 3.5);
      v.set(x, this.terrain.groundHeight(x, z) - 0.02, z);
      e.set(0, L.rot, 0);
      q.setFromEuler(e);
      sc.set(L.s, L.s * (0.8 + 0.4 * ((i * 7) % 5) / 4), L.s);
      m.compose(v, q, sc);
      mesh.setMatrixAt(i, m);
    }
    mesh.instanceMatrix.needsUpdate = true;
    if (mesh.instanceColor) mesh.instanceColor.needsUpdate = true;
  }

  update(playerZ, time) {
    this.uniforms.uTime.value = time;
    const total = ROWS * ROW;
    for (const row of this.rows) {
      if (row.z + ROW < playerZ - 16) {
        row.z += total;
        this.place(row);
      }
    }
  }

  setVisible(v) {
    for (const row of this.rows) row.mesh.visible = v;
  }

  dispose() {
    for (const row of this.rows) row.mesh.dispose();
    this.geo.dispose();
    this.mat.dispose();
  }
}
