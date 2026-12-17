// Realistische beeldopbouw voor de race: fysische lucht (Preetham-sky) die
// tegelijk de omgevingsbelichting (IBL) en de mistkleur levert, plus een
// post-processing-keten: HDR-render met MSAA → GTAO (ambient occlusion) →
// bloom → tone mapping (OutputPass) → kleurcorrectie + vignet.
// Kwaliteit (toets Q): 'hoog' = alles aan, 'laag' = zonder AO/bloom en met
// lagere pixelratio, voor minder snelle computers.
import * as THREE from 'three';
import { IS_MOBILE } from './touch.js';
import { Sky } from 'three/addons/objects/Sky.js';
import { EffectComposer } from 'three/addons/postprocessing/EffectComposer.js';
import { RenderPass } from 'three/addons/postprocessing/RenderPass.js';
import { GTAOPass } from 'three/addons/postprocessing/GTAOPass.js';
import { UnrealBloomPass } from 'three/addons/postprocessing/UnrealBloomPass.js';
import { OutputPass } from 'three/addons/postprocessing/OutputPass.js';
import { ShaderPass } from 'three/addons/postprocessing/ShaderPass.js';

export const QUALITY_KEY = 'fiets.quality';
export function getQuality() {
  const q = localStorage.getItem(QUALITY_KEY);
  // telefoon: standaard laag (zonder AO/bloom), tenzij zelf anders gekozen
  if (!q) return IS_MOBILE ? 'laag' : 'hoog';
  return q === 'laag' ? 'laag' : 'hoog';
}

// Lucht per ambiance: troebelheid (heiig ↔ helder), Rayleigh (blauw), Mie
// (zon-halo), plus kleurcorrectie na tone mapping.
const SKY = {
  middag: { turbidity: 3.2, rayleigh: 1.2, mie: 0.004, mieG: 0.82, gain: 1.0, sat: 1.06, contrast: 1.06, tint: [1.0, 1.0, 1.0] },
  ochtend: { turbidity: 6.5, rayleigh: 1.6, mie: 0.006, mieG: 0.86, gain: 1.0, sat: 1.0, contrast: 1.04, tint: [1.03, 1.0, 0.95] },
  avond: { turbidity: 7.5, rayleigh: 2.4, mie: 0.008, mieG: 0.9, gain: 1.0, sat: 1.08, contrast: 1.06, tint: [1.06, 0.99, 0.9] },
  grijs: { turbidity: 18, rayleigh: 0.6, mie: 0.02, mieG: 0.7, gain: 0.9, sat: 0.85, contrast: 1.0, tint: [0.98, 1.0, 1.02] },
  // Veldrit in de sneeuw (cx/): lage winterzon door een dunne nevel, koel.
  winter: { turbidity: 9, rayleigh: 1.1, mie: 0.011, mieG: 0.84, gain: 0.95, sat: 0.92, contrast: 1.04, tint: [0.97, 1.0, 1.05] },
};

// Bouwt de lucht in de scène en geeft {sky, sunDir, envTex, horizon, grade}.
// De lucht is een gigantische kubus rond de camera (update() zet hem op de
// camerapositie); envTex is een PMREM van dezelfde lucht zonder zonneschijf.
// Sky.js is gekalibreerd voor exposure ~0.5; wij renderen de rest van de
// scène op exposure 1, dus de hemel krijgt een eigen helderheidsfactor.
const SKY_GAIN = 0.42;
function makeSky(gain) {
  const sky = new Sky();
  sky.material.uniforms.skyGain = { value: gain };
  sky.material.fragmentShader = sky.material.fragmentShader
    .replace('void main() {', 'uniform float skyGain;\nvoid main() {')
    .replace('gl_FragColor = vec4( retColor, 1.0 );', 'gl_FragColor = vec4( retColor * skyGain, 1.0 );');
  return sky;
}

export function buildSky(renderer, scene, amb) {
  const cfg = SKY[amb.id] || SKY.middag;
  const sky = makeSky(SKY_GAIN * cfg.gain);
  sky.scale.setScalar(20000);
  sky.frustumCulled = false;
  const u = sky.material.uniforms;
  u.turbidity.value = cfg.turbidity;
  u.rayleigh.value = cfg.rayleigh;
  u.mieCoefficient.value = cfg.mie;
  u.mieDirectionalG.value = cfg.mieG;
  const sunDir = new THREE.Vector3(...amb.sunPos).normalize();
  u.sunPosition.value.copy(sunDir).multiplyScalar(1000);
  scene.add(sky);

  // Omgevingslicht uit dezelfde lucht. Eigen scène zodat de PMREM alleen de
  // hemel ziet; de zonneschijf zelf zou als harde vlek in de reflecties staan
  // en wordt daarom (alleen hier) gedempt via een lagere Mie-coëfficiënt.
  const envScene = new THREE.Scene();
  const envSky = makeSky(SKY_GAIN * cfg.gain);
  envSky.scale.setScalar(1000);
  for (const k of ['turbidity', 'rayleigh', 'mieDirectionalG', 'sunPosition']) {
    envSky.material.uniforms[k].value = u[k].value;
  }
  envSky.material.uniforms.mieCoefficient.value = cfg.mie * 0.25;
  envScene.add(envSky);
  const pmrem = new THREE.PMREMGenerator(renderer);
  const envTex = pmrem.fromScene(envScene, 0.02).texture;
  pmrem.dispose();
  envSky.geometry.dispose();
  envSky.material.dispose();

  const horizon = sampleHorizon(renderer, sky, sunDir);
  return { sky, sunDir, envTex, horizon, grade: cfg };
}

// Mistkleur = de lucht vlak boven de horizon, loodrecht op de zon (lineaire
// HDR-waarde uit een float-rendertarget). Mist wordt in de HDR-buffer gemengd
// en daarna samen met de lucht getonemapt, dus dit sluit naadloos aan.
function sampleHorizon(renderer, sky, sunDir) {
  const rt = new THREE.WebGLRenderTarget(16, 16, { type: THREE.FloatType });
  const cam = new THREE.PerspectiveCamera(30, 1, 1, 30000);
  const s = new THREE.Scene();
  const parent = sky.parent;
  s.add(sky);
  const az = Math.atan2(sunDir.x, sunDir.z) + Math.PI / 2;
  cam.lookAt(Math.sin(az), 0.03, Math.cos(az));
  const prevRT = renderer.getRenderTarget();
  renderer.setRenderTarget(rt);
  renderer.render(s, cam);
  const px = new Float32Array(16 * 16 * 4);
  renderer.readRenderTargetPixels(rt, 0, 0, 16, 16, px);
  renderer.setRenderTarget(prevRT);
  rt.dispose();
  parent.add(sky);
  const c = new THREE.Color();
  let n = 0;
  for (let i = 0; i < px.length; i += 4) {
    if (!Number.isFinite(px[i])) continue;
    c.r += px[i]; c.g += px[i + 1]; c.b += px[i + 2];
    n++;
  }
  if (n) c.multiplyScalar(1 / n);
  return c;
}

// Kleurcorrectie na de tone mapping (in beeldruimte): verzadiging, contrast,
// een lichte kleurtint per ambiance en een zacht vignet.
const GradeShader = {
  name: 'GradeShader',
  uniforms: {
    tDiffuse: { value: null },
    sat: { value: 1.0 },
    contrast: { value: 1.0 },
    tint: { value: new THREE.Vector3(1, 1, 1) },
    vignette: { value: 0.22 },
  },
  vertexShader: /* glsl */`
    varying vec2 vUv;
    void main() { vUv = uv; gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0); }`,
  fragmentShader: /* glsl */`
    uniform sampler2D tDiffuse;
    uniform float sat, contrast, vignette;
    uniform vec3 tint;
    varying vec2 vUv;
    void main() {
      vec4 c = texture2D(tDiffuse, vUv);
      vec3 col = c.rgb * tint;
      float l = dot(col, vec3(0.2126, 0.7152, 0.0722));
      col = mix(vec3(l), col, sat);
      col = (col - 0.5) * contrast + 0.5;
      vec2 d = vUv - 0.5;
      col *= 1.0 - vignette * smoothstep(0.25, 0.85, dot(d, d) * 2.2);
      gl_FragColor = vec4(clamp(col, 0.0, 1.0), c.a);
    }`,
};

export class PostFX {
  constructor(renderer, scene, camera, grade) {
    this.renderer = renderer;
    this.quality = getQuality();
    // Telefoon: direct naar het scherm, zonder HDR-tussenbuffer (16 bit,
    // 4× MSAA) en zonder de twee extra schermvullende passes (tone mapping,
    // kleurcorrectie): dat kost op een telefoon vooral geheugenbandbreedte.
    // De renderer doet de tone mapping dan zelf in de materialen.
    this.direct = IS_MOBILE;
    this.scene = scene;
    this.camera = camera;
    if (this.direct) {
      this.quality = 'laag'; // o.a. geen 3D-gras in de wegrace
      this.scale = 1;
      this.resize();
      return;
    }
    const size = renderer.getDrawingBufferSize(new THREE.Vector2());
    const rt = new THREE.WebGLRenderTarget(size.x, size.y, { type: THREE.HalfFloatType, samples: 4 });
    this.composer = new EffectComposer(renderer, rt);
    this.composer.addPass(new RenderPass(scene, camera));
    this.gtao = new GTAOPass(scene, camera, size.x, size.y);
    this.gtao.updateGtaoMaterial({ radius: 0.9, distanceExponent: 1.5, thickness: 1.5, scale: 1.0, samples: 16 });
    this.gtao.updatePdMaterial({ lumaPhi: 10, depthPhi: 2, normalPhi: 3, radius: 6, rings: 2, samples: 16 });
    this.gtao.blendIntensity = 0.9;
    // GTAO tekent een normaal/diepte-pass met een vervangend (ondoorzichtig)
    // materiaal: rook-sprites, transparante en alpha-geteste vlakken (bladeren,
    // weg-teksten) en de lucht zouden daarin als massieve vormen verschijnen en
    // zwarte schaduwvlekken geven. Die laten we er dus buiten.
    const gtao = this.gtao;
    gtao._overrideVisibility = function () {
      const cache = this._visibilityCache;
      this.scene.traverse((o) => {
        cache.set(o, o.visible);
        const m = o.material;
        if (o.isPoints || o.isLine || o.isSprite || o.isSky ||
          (m && !Array.isArray(m) && (m.transparent || m.alphaTest > 0 || m.depthWrite === false))) {
          o.visible = false;
        }
      });
    };
    this.composer.addPass(this.gtao);
    this.bloom = new UnrealBloomPass(new THREE.Vector2(size.x, size.y), 0.22, 0.6, 0.92);
    this.composer.addPass(this.bloom);
    this.composer.addPass(new OutputPass());
    this.grade = new ShaderPass(GradeShader);
    this.grade.uniforms.sat.value = grade.sat;
    this.grade.uniforms.contrast.value = grade.contrast;
    this.grade.uniforms.tint.value.set(...grade.tint);
    this.composer.addPass(this.grade);
    this.applyQuality();
  }

  applyQuality() {
    if (this.direct) return;
    const high = this.quality === 'hoog';
    this.gtao.enabled = high;
    this.bloom.enabled = high;
    this.scale = 1; // dynamische resolutieschaal (zie tick)
    this.resize();
  }

  toggleQuality() {
    if (this.direct) return this.quality; // telefoon: altijd de directe, lichte weergave
    this.quality = this.quality === 'hoog' ? 'laag' : 'hoog';
    localStorage.setItem(QUALITY_KEY, this.quality);
    this.applyQuality();
    return this.quality;
  }

  // Pixelbudget: op een Retina-scherm (5-6 MP) kost de volle resolutie met
  // AO en bloom te veel frametijd, en lage fps = trage besturing. We
  // renderen daarom op hooguit MAX_PIXELS en schalen dynamisch verder omlaag
  // als de frametijd het vraagt.
  resize() {
    const w = window.innerWidth, h = window.innerHeight;
    // telefoon: veel minder pixels (klein scherm, zwakkere GPU)
    const budget = IS_MOBILE ? 1.1e6 : this.quality === 'hoog' ? 2.6e6 : 2.0e6;
    const pr = Math.min(window.devicePixelRatio, 2, Math.sqrt(budget / (w * h))) * this.scale;
    this.renderer.setPixelRatio(pr);
    this.renderer.setSize(w, h);
    if (this.direct) return;
    const size = this.renderer.getDrawingBufferSize(new THREE.Vector2());
    this.composer.setPixelRatio(1);
    this.composer.setSize(size.x, size.y);
    // AO op halve resolutie: nauwelijks zichtbaar, scheelt het meeste.
    this.gtao.setSize(Math.ceil(size.x / 2), Math.ceil(size.y / 2));
  }

  // Dynamische resolutie: gemiddelde frametijd per seconde; boven ~19 ms
  // (onder ~52 fps) 12% minder pixels, ruim onder 10 ms weer omhoog.
  tick(dt) {
    this._acc = (this._acc || 0) + dt;
    this._n = (this._n || 0) + 1;
    if (this._acc < 1) return;
    const avg = this._acc / this._n;
    this._acc = 0;
    this._n = 0;
    let sc = this.scale;
    if (avg > 0.019 && sc > 0.55) sc = Math.max(0.55, sc * 0.88);
    else if (avg < 0.0105 && sc < 1) sc = Math.min(1, sc * 1.08);
    if (sc !== this.scale) { this.scale = sc; this.resize(); }
  }

  render() {
    if (this.direct) this.renderer.render(this.scene, this.camera);
    else this.composer.render();
  }

  dispose() {
    if (!this.direct) {
      this.composer.dispose();
      this.gtao.dispose();
      this.bloom.dispose();
    }
    // Pixelratio terug voor de showroom.
    this.renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
    this.renderer.setSize(window.innerWidth, window.innerHeight);
  }
}
