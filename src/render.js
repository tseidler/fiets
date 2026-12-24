// Realistische beeldopbouw voor de race: fysische lucht (Preetham-sky) die
// tegelijk de omgevingsbelichting (IBL) en de mistkleur levert, plus een
// post-processing-keten: HDR-render met MSAA → GTAO (ambient occlusion) →
// bloom → tone mapping (OutputPass) → kleurcorrectie + vignet. Staat de zon
// in beeld, dan komen daar lichtbundels en een lensflits bij (SunShaftPass).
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
import { Pass, FullScreenQuad } from 'three/addons/postprocessing/Pass.js';

// Debug: ?res=0.8 zet de dynamische resolutieschaal vast (frametijden meten).
const FIXED_RES = Number(new URLSearchParams(location.search).get('res')) || 0;

export const QUALITY_KEY = 'fiets.quality';
export function getQuality() {
  const q = localStorage.getItem(QUALITY_KEY);
  // telefoon: standaard laag (zonder AO/bloom), tenzij zelf anders gekozen
  if (!q) return IS_MOBILE ? 'laag' : 'hoog';
  return q === 'laag' ? 'laag' : 'hoog';
}

// De lucht: een gigantische kubus rond de camera (Atmosphere zet hem op de
// camerapositie) plus de omgevingsbelichting (PMREM van dezelfde lucht zonder
// zonneschijf). De stand (zon, troebelheid, ...) komt uit dayCycle.js en kan
// tijdens de rit verschuiven: apply() zet de hemel, bake() ververst de
// omgevingsbelichting in dezelfde textuur (dus zonder nieuwe shaders).
// Sky.js is gekalibreerd voor exposure ~0.5; wij renderen de rest van de
// scène op exposure 1, dus de hemel krijgt een eigen helderheidsfactor.
const SKY_GAIN = 0.42;
// alpha: de hemel in beeld schrijft alpha 0 en al het andere alpha 1; dat is
// het masker waarmee SunShaftPass de vrije lucht van het decor onderscheidt.
function makeSky(alpha) {
  const sky = new Sky();
  sky.material.uniforms.skyGain = { value: SKY_GAIN };
  sky.material.fragmentShader = sky.material.fragmentShader
    .replace('void main() {', 'uniform float skyGain;\nvoid main() {')
    .replace('gl_FragColor = vec4( retColor, 1.0 );', `gl_FragColor = vec4( retColor * skyGain, ${alpha} );`);
  return sky;
}

const ENV_SIZE = 256;

export class SkyFx {
  constructor(renderer, scene) {
    this.renderer = renderer;
    this.sky = makeSky('0.0');
    this.sky.scale.setScalar(20000);
    this.sky.frustumCulled = false;
    scene.add(this.sky);
    this.sunDir = new THREE.Vector3(0, 1, 0);
    // Eigen scène zodat de PMREM alleen de hemel ziet; de zonneschijf zelf zou
    // als harde vlek in de reflecties staan en wordt daarom (alleen hier)
    // gedempt via een lagere Mie-coëfficiënt.
    this.envScene = new THREE.Scene();
    this.envSky = makeSky('1.0');
    this.envSky.scale.setScalar(1000);
    this.envScene.add(this.envSky);
    this.cubeRT = new THREE.WebGLCubeRenderTarget(ENV_SIZE, { type: THREE.HalfFloatType });
    this.cubeCam = new THREE.CubeCamera(1, 5000, this.cubeRT);
    this.pmrem = new THREE.PMREMGenerator(renderer);
    this.envRT = null;
  }

  get envTex() { return this.envRT.texture; }

  // Zet de hemel op een stand uit dayState().
  apply(st) {
    this.sunDir.set(...st.sunPos).normalize();
    for (const sky of [this.sky, this.envSky]) {
      const u = sky.material.uniforms;
      u.turbidity.value = st.turbidity;
      u.rayleigh.value = st.rayleigh;
      u.mieCoefficient.value = sky === this.sky ? st.mie : st.mie * 0.25;
      u.mieDirectionalG.value = st.mieG;
      u.skyGain.value = SKY_GAIN * st.gain;
      u.sunPosition.value.copy(this.sunDir).multiplyScalar(1000);
    }
  }

  // Omgevingslicht uit de huidige hemel. De eerste keer maakt de PMREM zijn
  // textuur aan; daarna wordt dezelfde textuur overschreven.
  bake() {
    this.cubeCam.update(this.renderer, this.envScene);
    this.envRT = this.pmrem.fromCubemap(this.cubeRT.texture, this.envRT);
  }

  // Mistkleur = de lucht vlak boven de horizon, loodrecht op de zon (lineaire
  // HDR-waarde uit een float-rendertarget). Mist wordt in de HDR-buffer
  // gemengd en daarna samen met de lucht getonemapt, dus dit sluit naadloos
  // aan. Leest pixels terug (traag): alleen bij het opbouwen gebruiken.
  horizon(st) {
    this.apply(st);
    const renderer = this.renderer;
    const rt = new THREE.WebGLRenderTarget(16, 16, { type: THREE.FloatType });
    const cam = new THREE.PerspectiveCamera(30, 1, 1, 30000);
    const az = Math.atan2(this.sunDir.x, this.sunDir.z) + Math.PI / 2;
    cam.lookAt(Math.sin(az), 0.03, Math.cos(az));
    const prevRT = renderer.getRenderTarget();
    renderer.setRenderTarget(rt);
    renderer.render(this.envScene, cam);
    const px = new Float32Array(16 * 16 * 4);
    renderer.readRenderTargetPixels(rt, 0, 0, 16, 16, px);
    renderer.setRenderTarget(prevRT);
    rt.dispose();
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

  dispose() {
    this.envRT?.dispose();
    this.cubeRT.dispose();
    this.pmrem.dispose();
    this.envSky.geometry.dispose();
    this.envSky.material.dispose();
  }
}

// Lichtbundels: het vrije stuk hemel rond de zon (alpha-masker, zie makeSky)
// wordt op kwartresolutie radiaal naar de zon toe uitgesmeerd. Alles wat voor
// de zon staat (bomen, bergen, wolken) snijdt er donkere banen uit. De
// kleurcorrectie-pass telt het resultaat op; deze pass schrijft het beeld
// zelf niet. Staat de zon buiten beeld, dan staat de pass uit (geen kosten).
const ShaftShader = {
  name: 'SunShaftShader',
  uniforms: { tDiffuse: { value: null }, sunUv: { value: new THREE.Vector2(0.5, 0.5) }, aspect: { value: 1 } },
  vertexShader: /* glsl */`
    varying vec2 vUv;
    void main() { vUv = uv; gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0); }`,
  fragmentShader: /* glsl */`
    uniform sampler2D tDiffuse;
    uniform vec2 sunUv;
    uniform float aspect;
    varying vec2 vUv;
    const int N = 20;
    vec3 src(vec2 uv) {
      vec4 c = texture2D(tDiffuse, uv);
      vec2 d = (uv - sunUv) * vec2(aspect, 1.0);
      vec2 in01 = step(vec2(0.0), uv) * step(uv, vec2(1.0));
      return min(c.rgb, vec3(4.0)) * (1.0 - c.a) * exp(-dot(d, d) * 5.0) * in01.x * in01.y;
    }
    void main() {
      vec2 delta = (sunUv - vUv) * (0.9 / float(N));
      // startpunt per pixel verschoven: geen zichtbare stappen
      float j = fract(52.9829189 * fract(dot(gl_FragCoord.xy, vec2(0.06711056, 0.00583715))));
      vec2 uv = vUv + delta * j;
      vec3 acc = vec3(0.0);
      float w = 1.0;
      for (int i = 0; i < N; i++) {
        acc += src(uv) * w;
        w *= 0.94;
        uv += delta;
      }
      gl_FragColor = vec4(acc / float(N), 1.0);
    }`,
};

class SunShaftPass extends Pass {
  constructor() {
    super();
    this.needsSwap = false;
    this.rt = new THREE.WebGLRenderTarget(4, 4, { type: THREE.HalfFloatType, depthBuffer: false });
    this.material = new THREE.ShaderMaterial({
      uniforms: THREE.UniformsUtils.clone(ShaftShader.uniforms),
      vertexShader: ShaftShader.vertexShader,
      fragmentShader: ShaftShader.fragmentShader,
      depthTest: false, depthWrite: false,
    });
    this.quad = new FullScreenQuad(this.material);
  }

  setSize(w, h) {
    this.rt.setSize(Math.ceil(w / 4), Math.ceil(h / 4));
    this.material.uniforms.aspect.value = w / h;
  }

  render(renderer, writeBuffer, readBuffer) {
    this.material.uniforms.tDiffuse.value = readBuffer.texture;
    renderer.setRenderTarget(this.rt);
    this.quad.render(renderer);
  }

  dispose() {
    this.rt.dispose();
    this.material.dispose();
    this.quad.dispose();
  }
}

// Kleurcorrectie na de tone mapping (in beeldruimte): verzadiging, contrast,
// een lichte kleurtint per ambiance en een zacht vignet. Met sunFx > 0 komen
// de lichtbundels (tShafts) en een lensflits erbij; hoe zichtbaar de zon zelf
// is (vSunVis) wordt één keer per hoekpunt uit tShafts gelezen.
const GradeShader = {
  name: 'GradeShader',
  uniforms: {
    tDiffuse: { value: null },
    sat: { value: 1.0 },
    contrast: { value: 1.0 },
    tint: { value: new THREE.Vector3(1, 1, 1) },
    vignette: { value: 0.22 },
    tShafts: { value: null },
    sunUv: { value: new THREE.Vector2(0.5, 0.5) },
    sunCol: { value: new THREE.Vector3(1, 1, 1) },
    sunFx: { value: 0 },
    aspect: { value: 1 },
  },
  vertexShader: /* glsl */`
    uniform sampler2D tShafts;
    uniform vec2 sunUv;
    uniform float sunFx;
    varying vec2 vUv;
    varying float vSunVis;
    void main() {
      vUv = uv;
      vSunVis = 0.0;
      if (sunFx > 0.0) {
        vec3 s = texture2D(tShafts, sunUv).rgb;
        for (int i = 0; i < 4; i++) {
          float a = 1.5708 * float(i);
          s += texture2D(tShafts, sunUv + vec2(cos(a), sin(a)) * 0.012).rgb;
        }
        vSunVis = smoothstep(0.25, 1.3, dot(s, vec3(0.2)));
      }
      gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0);
    }`,
  fragmentShader: /* glsl */`
    uniform sampler2D tDiffuse, tShafts;
    uniform float sat, contrast, vignette, sunFx, aspect;
    uniform vec3 tint, sunCol;
    uniform vec2 sunUv;
    varying vec2 vUv;
    varying float vSunVis;
    float ghost(vec2 p, vec2 c, float r) { return smoothstep(r, r * 0.55, length(p - c)); }
    void main() {
      vec4 c = texture2D(tDiffuse, vUv);
      vec3 col = c.rgb * tint;
      float l = dot(col, vec3(0.2126, 0.7152, 0.0722));
      col = mix(vec3(l), col, sat);
      col = clamp((col - 0.5) * contrast + 0.5, 0.0, 1.0);
      vec2 d = vUv - 0.5;
      if (sunFx > 0.0) {
        // lichtbundels: als 'screen' over het beeld, zodat wit wit blijft
        vec3 sh = 1.0 - exp(-texture2D(tShafts, vUv).rgb * 0.55 * sunFx);
        col = 1.0 - (1.0 - col) * (1.0 - sh);
        // lensflits: gloed om de zon en een rij ringetjes door het beeldmidden
        vec2 p = d * vec2(aspect, 1.0);
        vec2 s = (sunUv - 0.5) * vec2(aspect, 1.0);
        float halo = exp(-dot(p - s, p - s) * 9.0) * 0.22;
        float g = ghost(p, -s * 0.35, 0.05) * 0.5 + ghost(p, -s * 0.62, 0.11) * 0.22
          + ghost(p, -s * 1.05, 0.035) * 0.6 + ghost(p, s * 0.45, 0.025) * 0.5;
        vec3 fl = sunCol * (halo + g * 0.11 * vec3(1.0, 0.85, 0.7)) * vSunVis * sunFx;
        col = 1.0 - (1.0 - col) * (1.0 - clamp(fl, 0.0, 1.0));
      }
      col *= 1.0 - vignette * smoothstep(0.25, 0.85, dot(d, d) * 2.2);
      gl_FragColor = vec4(col, 1.0);
    }`,
};

export class PostFX {
  constructor(renderer, scene, camera) {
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
    this.shafts = new SunShaftPass();
    this.shafts.enabled = false;
    this.composer.addPass(this.shafts);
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
    // De hemel heeft alpha 0 (masker voor de lichtbundels); de bloom zou de
    // zon daardoor overslaan. De helderheidsdrempel negeert alpha daarom.
    const hp = this.bloom.materialHighPassFilter;
    hp.fragmentShader = hp.fragmentShader.replace('mix( outputColor, texel, alpha )', 'mix( outputColor, vec4( texel.rgb, 1.0 ), alpha )');
    this.composer.addPass(this.bloom);
    this.composer.addPass(new OutputPass());
    this.grade = new ShaderPass(GradeShader);
    this.grade.uniforms.tShafts.value = this.shafts.rt.texture;
    this.composer.addPass(this.grade);
    this.applyQuality();
  }

  // Kleurcorrectie uit een stand van dayState().
  setGrade(st) {
    if (this.direct) return;
    const u = this.grade.uniforms;
    u.sat.value = st.sat;
    u.contrast.value = st.contrast;
    u.tint.value.set(...st.tint);
    u.sunCol.value.set(...st.sun);
  }

  // Zon in beeld? Dan lichtbundels + lensflits (alleen op 'hoog'); anders
  // staat de extra pass uit. sunDir is genormaliseerd.
  setSun(camera, sunDir) {
    if (this.direct) return;
    let amt = 0;
    if (this.quality === 'hoog') {
      const v = this._sun || (this._sun = new THREE.Vector3());
      camera.updateMatrixWorld();
      v.copy(sunDir).transformDirection(camera.matrixWorldInverse);
      if (v.z < -0.05) {
        v.copy(sunDir).multiplyScalar(1000).add(camera.position).project(camera);
        // uitfaden zodra de zon het beeld verlaat
        const edge = Math.max(Math.abs(v.x), Math.abs(v.y));
        amt = 1 - Math.min(1, Math.max(0, (edge - 1.0) / 0.45));
        const uv = this.shafts.material.uniforms.sunUv.value.set(v.x * 0.5 + 0.5, v.y * 0.5 + 0.5);
        this.grade.uniforms.sunUv.value.copy(uv);
      }
    }
    amt *= this.sunFxMax ?? 1; // de veldrit dempt de bundels (publiek vlak langs de baan)
    this.shafts.enabled = amt > 0;
    this.grade.uniforms.sunFx.value = amt;
  }

  applyQuality() {
    if (this.direct) return;
    const high = this.quality === 'hoog';
    this.gtao.enabled = high;
    this.bloom.enabled = high;
    this.scale = FIXED_RES || 1; // dynamische resolutieschaal (zie tick)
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
    this.grade.uniforms.aspect.value = size.x / size.y;
  }

  // Dynamische resolutie: gemiddelde frametijd per seconde; boven ~19 ms
  // (onder ~52 fps) 12% minder pixels, ruim onder 10 ms weer omhoog.
  tick(dt) {
    if (FIXED_RES) return;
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
      this.shafts.dispose();
    }
    // Pixelratio terug voor de showroom.
    this.renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
    this.renderer.setSize(window.innerWidth, window.innerHeight);
  }
}
