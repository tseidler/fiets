// Sneeuwval rond de camera: COUNT vlokken in een blok van BOX m, helemaal in
// de vertex-shader (vallen, zwiepen en rond de camera herhalen met mod()),
// dus geen werk per frame behalve twee uniforms.
import * as THREE from 'three';

const COUNT = 9000;
const BOX = new THREE.Vector3(70, 34, 70);
const FALL = 1.3; // m/s
const SIZE = 0.09; // m vlok
const MAX_PX = 6; // grootste vlok op het scherm (css-pixels)

export class Snowfall {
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
      uScale: { value: window.innerHeight * Math.min(window.devicePixelRatio, 2) * 0.7 },
      // vlokken vlak voor de camera niet als grote vlekken: maximaal MAX_PX
      uMaxSize: { value: MAX_PX * Math.min(window.devicePixelRatio, 2) },
    };
    const mat = new THREE.ShaderMaterial({
      uniforms: this.uniforms,
      transparent: true,
      depthWrite: false,
      vertexShader: /* glsl */`
        attribute float aSeed;
        uniform float uTime, uScale, uMaxSize;
        uniform vec3 uCam, uBox;
        varying float vFade;
        void main() {
          float t = uTime * (0.75 + 0.5 * aSeed);
          vec3 p = position + vec3(sin(t * 0.9 + aSeed * 40.0) * 0.6, -t * ${FALL.toFixed(2)}, cos(t * 0.7 + aSeed * 25.0) * 0.6);
          // rond de camera herhalen: altijd een vol blok sneeuw om je heen
          vec3 rel = mod(p - uCam + uBox * 0.5, uBox) - uBox * 0.5;
          vec4 mv = modelViewMatrix * vec4(uCam + rel, 1.0);
          gl_Position = projectionMatrix * mv;
          gl_PointSize = min(${SIZE.toFixed(3)} * (0.6 + 0.8 * aSeed) * uScale / -mv.z, uMaxSize);
          // naar de randen van het blok uitfaden (geen zichtbare rand)
          vec3 e = abs(rel) / (uBox * 0.5);
          vFade = 1.0 - smoothstep(0.75, 1.0, max(max(e.x, e.y), e.z));
        }`,
      fragmentShader: /* glsl */`
        varying float vFade;
        void main() {
          vec2 d = gl_PointCoord - 0.5;
          float a = smoothstep(0.5, 0.15, length(d)) * 0.85 * vFade;
          if (a < 0.01) discard;
          gl_FragColor = vec4(vec3(0.96, 0.97, 1.0), a);
        }`,
    });
    this.points = new THREE.Points(geo, mat);
    this.points.frustumCulled = false;
    scene.add(this.points);
  }

  update(time, camPos) {
    this.uniforms.uTime.value = time;
    this.uniforms.uCam.value.copy(camPos);
  }

  resize() {
    this.uniforms.uScale.value = window.innerHeight * Math.min(window.devicePixelRatio, 2) * 0.7;
    this.uniforms.uMaxSize.value = MAX_PX * Math.min(window.devicePixelRatio, 2);
  }
}
