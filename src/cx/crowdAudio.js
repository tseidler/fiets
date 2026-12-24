// Publieksgeluid bij de veldrit, helemaal gesynthetiseerd met WebAudio (geen
// geluidsbestanden):
//   - murmel: een laag gerommel + geroezemoes (gefilterde ruis waarvan de
//     sterkte langzaam golft), altijd aan; luider waar veel publiek staat,
//   - applaus: een stereobuffer met honderden losse klappen (korte gefilterde
//     ruisstootjes), in een lus; sterkte via setLevel/burst,
//   - gejuich: een aanzwellende golf ruis door "stem"-filters (formanten) met
//     wat fluitjes erbovenop,
//   - "oooh": lage, dalende golf (val, voet aan de grond),
//   - toeters: af en toe een fanatieke fan in de drukke zones.
// De race (cxRace.js) zet elk frame het niveau (zone, spanning) en meldt
// gebeurtenissen (cheer/ooh/applause).

const MASTER = 0.6; // t.o.v. sfx.master
const RAMP = 0.6; // s: niveauwissels vloeiend

function noiseBuffer(ctx, seconds, stereo = false) {
  const len = Math.floor(ctx.sampleRate * seconds);
  const buf = ctx.createBuffer(stereo ? 2 : 1, len, ctx.sampleRate);
  for (let c = 0; c < buf.numberOfChannels; c++) {
    const d = buf.getChannelData(c);
    // roze-achtige ruis (Paul Kellet, eenvoudig): voller dan witte ruis
    let b0 = 0, b1 = 0, b2 = 0;
    for (let i = 0; i < len; i++) {
      const w = Math.random() * 2 - 1;
      b0 = 0.99765 * b0 + w * 0.099;
      b1 = 0.963 * b1 + w * 0.2965;
      b2 = 0.57 * b2 + w * 1.0527;
      d[i] = (b0 + b1 + b2 + w * 0.1848) * 0.18;
    }
  }
  return buf;
}

// Applaus: per seconde `rate` klappen, elk 4-12 ms ruis met een snelle
// uitsterving en een eigen "handkleur" (hoogdoorlaat 700-2600 Hz, eenvoudig
// via een eerste-orde filter), willekeurig links/rechts.
function applauseBuffer(ctx, seconds, rate) {
  const sr = ctx.sampleRate;
  const len = Math.floor(sr * seconds);
  const buf = ctx.createBuffer(2, len, sr);
  const L = buf.getChannelData(0), R = buf.getChannelData(1);
  const n = Math.floor(seconds * rate);
  for (let k = 0; k < n; k++) {
    const start = Math.floor(Math.random() * len);
    const dur = Math.floor(sr * (0.004 + Math.random() * 0.008));
    const pan = Math.random();
    const amp = 0.25 + Math.random() * 0.75;
    const a = Math.exp(-2 * Math.PI * (700 + Math.random() * 1900) / sr); // hoogdoorlaat
    let prevIn = 0, prevOut = 0;
    for (let i = 0; i < dur; i++) {
      const j = (start + i) % len; // naadloos in de lus
      const env = Math.exp(-i / (dur * 0.28));
      const w = Math.random() * 2 - 1;
      const hp = a * (prevOut + w - prevIn);
      prevIn = w;
      prevOut = hp;
      const v = hp * env * amp * 0.5;
      L[j] += v * (1 - pan);
      R[j] += v * pan;
    }
  }
  return buf;
}

export class CrowdAudio {
  constructor(sfx) {
    this.sfx = sfx;
    this.ctx = null;
    this.level = 0.4; // 0..1 doelniveau publiek
    this.applause = 0; // 0..1 doelniveau applaus
    this.hornT = 4 + Math.random() * 6;
    this.boost = 0; // extra applaus (burst), aflopend
    this.boostT = 0;
    this.on = false;
  }

  // Bouwt de graaf zodra er een AudioContext is (na de eerste toets/tik).
  start() {
    const sfx = this.sfx;
    sfx.ensure?.();
    if (this.on || !sfx.ctx) return;
    const ctx = (this.ctx = sfx.ctx);
    this.out = ctx.createGain();
    this.out.gain.value = MASTER;
    // Zacht voor de oren: de scherpe hoge tonen (klappen, fluitjes, toeters)
    // gaan door een laagdoorlaat, en een compressor vangt de pieken op als
    // gejuich, applaus en toeters samenvallen.
    const soft = ctx.createBiquadFilter();
    soft.type = 'lowpass';
    soft.frequency.value = 3200;
    soft.Q.value = 0.5;
    const comp = ctx.createDynamicsCompressor();
    comp.threshold.value = -26;
    comp.knee.value = 18;
    comp.ratio.value = 5;
    comp.attack.value = 0.01;
    comp.release.value = 0.3;
    this.out.connect(soft).connect(comp).connect(sfx.master);
    this.tail = comp;
    const t = ctx.currentTime;

    // Murmel: rommel (laagdoorlaat) + geroezemoes (bandpass rond stemmen),
    // met een langzame, onregelmatige golf in de sterkte.
    const nb = noiseBuffer(ctx, 6, true);
    this.murmur = ctx.createBufferSource();
    this.murmur.buffer = nb;
    this.murmur.loop = true;
    const low = ctx.createBiquadFilter();
    low.type = 'lowpass';
    low.frequency.value = 380;
    const babble = ctx.createBiquadFilter();
    babble.type = 'bandpass';
    babble.frequency.value = 900;
    babble.Q.value = 0.8;
    const lowG = ctx.createGain(), babG = ctx.createGain();
    lowG.gain.value = 0.55;
    babG.gain.value = 0.32;
    this.murmurGain = ctx.createGain();
    this.murmurGain.gain.value = 0;
    this.murmur.connect(low).connect(lowG).connect(this.murmurGain);
    this.murmur.connect(babble).connect(babG).connect(this.murmurGain);
    // golf: twee trage LFO's op het geroezemoes
    for (const [f, d] of [[0.13, 0.12], [0.31, 0.08]]) {
      const lfo = ctx.createOscillator();
      const lg = ctx.createGain();
      lfo.frequency.value = f;
      lg.gain.value = d;
      lfo.connect(lg).connect(babG.gain);
      lfo.start(t);
      (this.lfos ||= []).push(lfo);
    }
    this.murmurGain.connect(this.out);
    this.murmur.start(t);

    // Applaus: lus van 5 s klappen.
    this.clap = ctx.createBufferSource();
    this.clap.buffer = applauseBuffer(ctx, 5, 420);
    this.clap.loop = true;
    this.clapGain = ctx.createGain();
    this.clapGain.gain.value = 0;
    this.clap.connect(this.clapGain).connect(this.out);
    this.clap.start(t);

    this.noiseBuf = nb;
    this.on = true;
  }

  // Elk frame: lvl = hoeveel publiek en spanning (0..1), clap = applaus (0..1).
  // muted (pauze): alles zacht.
  update(dt, lvl, clap, muted = false) {
    if (!this.on) this.start();
    if (!this.on) return;
    const t = this.ctx.currentTime;
    const m = muted ? 0 : 1;
    this.murmurGain.gain.setTargetAtTime((0.08 + 0.34 * lvl) * m, t, RAMP);
    this.boostT = Math.max(0, this.boostT - dt);
    const c = Math.max(clap, this.boostT > 0 ? this.boost : 0);
    this.clapGain.gain.setTargetAtTime(Math.min(1, 0.03 + c) * 0.5 * m, t, this.boostT > 0 ? 0.15 : RAMP * 0.7);
    // Toeters in de drukke zones (en wat vaker bij spanning).
    if (!muted && lvl > 0.55) {
      this.hornT -= dt * (0.6 + lvl);
      if (this.hornT <= 0) {
        this.hornT = 14 + Math.random() * 20;
        this.horn();
      }
    }
  }

  // Aanzwellend gejuich: ruis door drie stemformanten met een stijgende
  // toonhoogte, plus fluitjes. size 0..1 (hoe groot de golf).
  cheer(size = 0.6) {
    if (!this.on) return;
    const ctx = this.ctx;
    const t = ctx.currentTime;
    const dur = 1.6 + size * 2.2;
    const src = ctx.createBufferSource();
    src.buffer = this.noiseBuf;
    src.loop = true;
    const g = ctx.createGain();
    g.gain.setValueAtTime(0.0001, t);
    g.gain.exponentialRampToValueAtTime(0.22 * size + 0.05, t + 0.5);
    g.gain.setTargetAtTime(0.0001, t + dur * 0.55, dur * 0.25);
    for (const [f, q, v] of [[600, 1.8, 1], [1100, 2.4, 0.6], [2100, 3, 0.15]]) {
      const bp = ctx.createBiquadFilter();
      bp.type = 'bandpass';
      bp.Q.value = q;
      bp.frequency.setValueAtTime(f * 0.85, t);
      bp.frequency.linearRampToValueAtTime(f * 1.12, t + 0.6);
      bp.frequency.linearRampToValueAtTime(f, t + dur);
      const vg = ctx.createGain();
      vg.gain.value = v;
      src.connect(bp).connect(vg).connect(g);
    }
    g.connect(this.out);
    src.start(t, Math.random() * 4);
    src.stop(t + dur + 1);
    // een paar fluitjes (snelle glijtonen) in de golf
    const whistles = Math.round(size * 2);
    for (let i = 0; i < whistles; i++) this.whistle(t + 0.15 + Math.random() * dur * 0.5);
    // en wat extra applaus erachteraan
    this.burst(0.35 + size * 0.5, dur);
  }

  // "Oooh": lage, dalende golf (een val, voet aan de grond).
  ooh(size = 0.7) {
    if (!this.on) return;
    const ctx = this.ctx;
    const t = ctx.currentTime;
    const src = ctx.createBufferSource();
    src.buffer = this.noiseBuf;
    src.loop = true;
    const g = ctx.createGain();
    g.gain.setValueAtTime(0.0001, t);
    g.gain.exponentialRampToValueAtTime(0.45 * size, t + 0.3);
    g.gain.setTargetAtTime(0.0001, t + 0.9, 0.45);
    for (const [f, q] of [[420, 3.5], [820, 4]]) {
      const bp = ctx.createBiquadFilter();
      bp.type = 'bandpass';
      bp.Q.value = q;
      bp.frequency.setValueAtTime(f * 1.15, t);
      bp.frequency.exponentialRampToValueAtTime(f * 0.75, t + 1.4);
      src.connect(bp).connect(g);
    }
    g.connect(this.out);
    src.start(t, Math.random() * 4);
    src.stop(t + 3);
  }

  // Applaus even harder: amount 0..1 bovenop het niveau, voor `dur` s.
  burst(amount = 0.6, dur = 2.5) {
    this.boost = Math.max(this.boostT > 0 ? this.boost : 0, Math.min(1, amount));
    this.boostT = Math.max(this.boostT, dur);
  }

  // Ovatie bij de finish: los van update() (de race staat dan stil), dus
  // zelf ingepland: hard en daarna in ~8 s naar een zacht nagemurmel.
  finale() {
    if (!this.on) return;
    const t = this.ctx.currentTime;
    for (const [p, hi, lo] of [[this.clapGain.gain, 0.55, 0.04], [this.murmurGain.gain, 0.45, 0.1]]) {
      p.cancelScheduledValues(t);
      p.setTargetAtTime(hi, t, 0.2);
      p.setTargetAtTime(lo, t + 3.5, 2.2);
    }
    this.cheer(1);
  }

  whistle(at) {
    const ctx = this.ctx;
    const o = ctx.createOscillator();
    const g = ctx.createGain();
    o.type = 'sine';
    const f0 = 1100 + Math.random() * 500;
    o.frequency.setValueAtTime(f0, at);
    o.frequency.linearRampToValueAtTime(f0 * (1.25 + Math.random() * 0.3), at + 0.18);
    o.frequency.linearRampToValueAtTime(f0 * 0.9, at + 0.42);
    g.gain.setValueAtTime(0.0001, at);
    g.gain.exponentialRampToValueAtTime(0.012, at + 0.08);
    g.gain.exponentialRampToValueAtTime(0.0001, at + 0.45);
    const pan = ctx.createStereoPanner();
    pan.pan.value = Math.random() * 1.6 - 0.8;
    o.connect(g).connect(pan).connect(this.out);
    o.start(at);
    o.stop(at + 0.5);
  }

  // Toeter: twee korte, schorre stoten (zaagtand door een bandpass).
  horn() {
    const ctx = this.ctx;
    const t = ctx.currentTime;
    const f = 260 + Math.random() * 90;
    const pan = ctx.createStereoPanner();
    pan.pan.value = Math.random() * 1.4 - 0.7;
    pan.connect(this.out);
    for (let i = 0; i < 2; i++) {
      const at = t + i * 0.32;
      const o = ctx.createOscillator();
      o.type = 'sawtooth';
      o.frequency.setValueAtTime(f, at);
      const bp = ctx.createBiquadFilter();
      bp.type = 'bandpass';
      bp.frequency.value = f * 1.7;
      bp.Q.value = 1.2;
      const g = ctx.createGain();
      g.gain.setValueAtTime(0.0001, at);
      g.gain.exponentialRampToValueAtTime(0.02, at + 0.04);
      g.gain.setValueAtTime(0.02, at + 0.2);
      g.gain.exponentialRampToValueAtTime(0.0001, at + 0.27);
      o.connect(bp).connect(g).connect(pan);
      o.start(at);
      o.stop(at + 0.3);
    }
  }

  dispose() {
    if (!this.on) return;
    const t = this.ctx.currentTime;
    for (const n of [this.murmur, this.clap, ...(this.lfos || [])]) {
      try { n.stop(t + 0.05); } catch { /* al gestopt */ }
    }
    this.out.gain.setTargetAtTime(0, t, 0.05);
    const out = this.out, tail = this.tail;
    setTimeout(() => { out.disconnect(); tail.disconnect(); }, 300);
    this.on = false;
  }
}
