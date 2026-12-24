// Regen rond de camera: COUNT strepen in een blok van BOX m, helemaal in de
// vertex-shader (vallen, schuin in de wind, rond de camera herhalen met
// mod()), dus geen werk per frame behalve een paar uniforms. Zelfde opzet
// als de sneeuw (cx/snowfall.js). Elke druppel is een punt-sprite waarin de
// fragment-shader een dunne, schuine streep tekent.
// wet = gedeelde uniform (0..1) voor het natte wegdek (groundMaterial.js).
import * as THREE from 'three';
import { IS_MOBILE } from './touch.js';

export const wet = { value: 0 };

const COUNT = IS_MOBILE ? 2500 : 7000;
const BOX = new THREE.Vector3(36, 22, 36);
const FALL = 11; // m/s
const SLANT = 0.22; // m opzij per m vallen (wind)
const LEN = 0.55; // m streeplengte
const MAX_PX = 34;

export class Rainfall {
  constructor(scene) {
    const pos = new Float32Array(COUNT * 3);
    const seed = new Float32Array(COUNT);
    for (let i = 0; i < COUNT; i++) {
      pos[i * 3] = Math.random() * BOX.x;
      pos[i * 3 + 1] = Math.random() * BOX.y;
      pos[i * 3 + 2] = Math.random() * BOX.z;
      seed[i] = Math.random();
    }
    const geo = new THREE.BufferGeometry();
    geo.setAttribute('position', new THREE.BufferAttribute(pos, 3));
    geo.setAttribute('aSeed', new THREE.BufferAttribute(seed, 1));
    this.uniforms = {
      uTime: { value: 0 },
      uCam: { value: new THREE.Vector3() },
      uBox: { value: BOX.clone() },
      uScale: { value: 1 },
      uMaxSize: { value: 1 },
      uAmount: { value: 1 }, // 0..1: deel van de druppels dat valt
      uColor: { value: new THREE.Color(0.55, 0.59, 0.65) },
    };
    this.resize();
    const mat = new THREE.ShaderMaterial({
      uniforms: this.uniforms,
      transparent: true,
      depthWrite: false,
      vertexShader: /* glsl */`
        attribute float aSeed;
        uniform float uTime, uScale, uMaxSize, uAmount;
        uniform vec3 uCam, uBox;
        varying float vFade;
        void main() {
          float fall = uTime * ${FALL.toFixed(1)} * (0.85 + 0.3 * aSeed);
          vec3 p = position + vec3(fall * ${SLANT.toFixed(2)}, -fall, 0.0);
          vec3 rel = mod(p - uCam + uBox * 0.5, uBox) - uBox * 0.5;
          vec4 mv = modelViewMatrix * vec4(uCam + rel, 1.0);
          gl_Position = projectionMatrix * mv;
          gl_PointSize = min(${LEN.toFixed(2)} * uScale / -mv.z, uMaxSize);
          vec3 e = abs(rel) / (uBox * 0.5);
          vFade = (1.0 - smoothstep(0.7, 1.0, max(max(e.x, e.y), e.z))) * step(aSeed, uAmount)
            * smoothstep(1.0, 3.0, -mv.z); // vlak voor de lens geen dikke strepen
        }`,
      fragmentShader: /* glsl */`
        uniform vec3 uColor;
        varying float vFade;
        void main() {
          vec2 d = gl_PointCoord - 0.5;
          // schuine streep: dun over de breedte, uitlopend aan de einden
          float x = d.x + d.y * ${SLANT.toFixed(2)};
          float a = smoothstep(0.03, 0.0, abs(x)) * smoothstep(0.5, 0.2, abs(d.y)) * 0.3 * vFade;
          if (a < 0.01) discard;
          gl_FragColor = vec4(uColor, a);
        }`,
    });
    this.points = new THREE.Points(geo, mat);
    this.points.frustumCulled = false;
    this.points.renderOrder = 5;
    scene.add(this.points);
  }

  update(time, camPos, amount = 1) {
    this.uniforms.uTime.value = time;
    this.uniforms.uCam.value.copy(camPos);
    this.uniforms.uAmount.value = amount;
  }

  resize() {
    const dpr = Math.min(window.devicePixelRatio, 2);
    this.uniforms.uScale.value = window.innerHeight * dpr * 0.7;
    this.uniforms.uMaxSize.value = MAX_PX * dpr;
  }
}
