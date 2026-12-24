// Doorlopend rijgeluid van de speler, gesynthetiseerd (geen assets):
//   - rijwind: ruis die met de snelheid aanzwelt en helderder wordt; in het
//     wiel van een ander (uit de wind) duidelijk zachter,
//   - banden: laag geruis van het wegdek, op kasseien een roffel, op een
//     natte weg gesis,
//   - freewheel: het getik van het vrijloopnaafje zodra je niet trapt,
//   - ketting: zacht gezoem onder het trappen,
//   - schakelen: een klik-klak als de snelheid een versnelling opschuift,
//   - regen: gestaag geruis.
// update() zet alleen doelwaarden op gains/filters (geen allocaties); de
// graaf wordt gebouwd zodra er een AudioContext is (na de eerste toets/tik).

const RAMP = 0.12; // s: hoe snel het geluid een verandering volgt
const GEAR_STEP = 2.3; // m/s per versnelling
const GEAR_HYST = 0.35; // m/s: niet heen en weer schakelen op de grens

function noiseLoop(ctx, seconds) {
  const len = Math.floor(ctx.sampleRate * seconds);
  const buf = ctx.createBuffer(1, len, ctx.sampleRate);
  const d = buf.getChannelData(0);
  for (let i = 0; i < len; i++) d[i] = Math.random() * 2 - 1;
  // begin en eind in elkaar laten overlopen: geen tik op de lusnaad
  const fade = Math.floor(ctx.sampleRate * 0.05);
  for (let i = 0; i < fade; i++) {
    const k = i / fade;
    d[i] = d[i] * k + d[len - fade + i] * (1 - k);
  }
  return buf;
}

export class RideAudio {
  constructor(sfx) {
    this.sfx = sfx;
    this.on = false;
    this.gear = -1;
    this.shiftCD = 0;
  }

  start() {
    const sfx = this.sfx;
    sfx.ensure?.();
    if (this.on || !sfx.ctx) return;
    const ctx = (this.ctx = sfx.ctx);
    const t = ctx.currentTime;
    this.out = ctx.createGain();
    this.out.gain.value = 0;
    this.out.connect(sfx.master);
    this.nodes = [];
    const noise = (this.noiseBuf = noiseLoop(ctx, 3));
    const src = (offset) => {
      const s = ctx.createBufferSource();
      s.buffer = noise;
      s.loop = true;
      s.start(t, offset);
      this.nodes.push(s);
      return s;
    };
    const filter = (type, f, q = 0.7) => {
      const b = ctx.createBiquadFilter();
      b.type = type;
      b.frequency.value = f;
      b.Q.value = q;
      return b;
    };
    const gain = (v = 0) => {
      const g = ctx.createGain();
      g.gain.value = v;
      return g;
    };

    // Rijwind: laagdoorlaat (dof geruis) + een smalle band die 'fluit'.
    this.windLP = filter('lowpass', 300);
    this.windBP = filter('bandpass', 700, 1.4);
    this.windG = gain();
    const wind = src(0);
    const wbG = gain(0.35);
    wind.connect(this.windLP).connect(this.windG);
    wind.connect(this.windBP).connect(wbG).connect(this.windG);
    this.windG.connect(this.out);
    // vlagen: trage golf in de sterkte
    this.gust = ctx.createOscillator();
    this.gust.frequency.value = 0.23;
    this.gustG = gain(0);
    this.gust.connect(this.gustG).connect(this.windG.gain);
    this.gust.start(t);
    this.nodes.push(this.gust);

    // Banden op het wegdek.
    this.roadLP = filter('lowpass', 160);
    this.roadG = gain();
    src(1.1).connect(this.roadLP).connect(this.roadG).connect(this.out);
    // kasseien: de roffel is een snelle golf op het bandengeruis
    this.rumble = ctx.createOscillator();
    this.rumble.type = 'square';
    this.rumble.frequency.value = 18;
    this.rumbleG = gain(0);
    this.rumble.connect(this.rumbleG).connect(this.roadG.gain);
    this.rumble.start(t);
    this.nodes.push(this.rumble);
    // natte weg: hoog gesis van opspattend water
    this.wetG = gain();
    src(2.0).connect(filter('highpass', 3200)).connect(this.wetG).connect(this.out);

    // Freewheel: zaagtand op de tikfrequentie, alleen de scherpe flank
    // (hoogdoorlaat) blijft over: een rij tikjes.
    this.fw = ctx.createOscillator();
    this.fw.type = 'sawtooth';
    this.fw.frequency.value = 40;
    this.fwG = gain();
    this.fw.connect(filter('highpass', 2600)).connect(filter('bandpass', 4200, 1.1)).connect(this.fwG).connect(this.out);
    this.fw.start(t);
    this.nodes.push(this.fw);

    // Ketting: smalle band ruis.
    this.chainG = gain();
    src(0.6).connect(filter('bandpass', 1900, 2.5)).connect(this.chainG).connect(this.out);

    // Regen: breed, helder geruis + doffe laag.
    this.rainG = gain();
    const rain = src(1.7);
    rain.connect(filter('bandpass', 5200, 0.5)).connect(this.rainG);
    const rl = gain(0.5);
    rain.connect(filter('lowpass', 500)).connect(rl).connect(this.rainG);
    this.rainG.connect(this.out);

    this.out.gain.setTargetAtTime(1, t, 0.3);
    this.on = true;
  }

  // st: {speed (m/s), pedaling, grounded, draft (1 = vol in de wind),
  // pave, wet (0..1 natte weg), rain (0..1), muted}.
  update(dt, st) {
    if (!this.on) this.start();
    if (!this.on) return;
    const t = this.ctx.currentTime;
    const v = st.muted ? 0 : st.speed;
    const k = Math.min(1.6, v / 14); // 1 = ~50 km/u
    const shelter = 0.45 + 0.55 * Math.min(1, Math.max(0, ((st.draft ?? 1) - 0.55) / 0.45));
    const wind = 0.34 * k * k * shelter;
    this.windG.gain.setTargetAtTime(wind, t, RAMP);
    this.gustG.gain.setTargetAtTime(wind * 0.18, t, RAMP);
    this.windLP.frequency.setTargetAtTime(220 + 520 * k, t, RAMP);
    this.windBP.frequency.setTargetAtTime(500 + 900 * k, t, RAMP);

    const onRoad = st.grounded ? 1 : 0;
    const road = (st.pave ? 0.5 : 0.16) * Math.min(1, v / 9) * onRoad;
    this.roadG.gain.setTargetAtTime(road, t, 0.05);
    this.roadLP.frequency.setTargetAtTime(st.pave ? 420 : 140 + 60 * k, t, RAMP);
    this.rumbleG.gain.setTargetAtTime(st.pave ? road * 0.7 : 0, t, 0.05);
    this.rumble.frequency.setTargetAtTime(8 + v * 1.4, t, RAMP);
    this.wetG.gain.setTargetAtTime((st.wet ?? 0) * 0.1 * Math.min(1, v / 10) * onRoad, t, RAMP);

    const coasting = !st.pedaling && v > 1;
    this.fw.frequency.setTargetAtTime(Math.max(8, v * 9), t, 0.05);
    this.fwG.gain.setTargetAtTime(coasting ? 0.05 : 0, t, coasting ? 0.03 : 0.06);
    this.chainG.gain.setTargetAtTime(st.pedaling && v > 1 ? 0.02 + 0.012 * k : 0, t, RAMP);
    this.rainG.gain.setTargetAtTime(st.muted ? 0 : (st.rain ?? 0) * 0.11, t, 0.4);

    // Schakelen: versnelling uit de snelheid, met hysterese.
    this.shiftCD -= dt;
    if (this.gear < 0) this.gear = Math.floor(v / GEAR_STEP);
    const lo = this.gear * GEAR_STEP - GEAR_HYST, hi = (this.gear + 1) * GEAR_STEP + GEAR_HYST;
    if (v > hi || (v < lo && this.gear > 0)) {
      this.gear += v > hi ? 1 : -1;
      if (this.shiftCD <= 0 && st.pedaling && !st.muted) {
        this.shift();
        this.shiftCD = 0.7;
      }
    }
  }

  // Klik-klak: de ketting springt over (twee droge tikken, een metalige toon).
  shift() {
    const ctx = this.ctx;
    const t = ctx.currentTime;
    for (const [at, f, v] of [[0, 2300, 0.07], [0.07, 1500, 0.1]]) {
      const s = ctx.createBufferSource();
      s.buffer = this.noiseBuf;
      const bp = ctx.createBiquadFilter();
      bp.type = 'bandpass';
      bp.frequency.value = f;
      bp.Q.value = 6;
      const g = ctx.createGain();
      g.gain.setValueAtTime(v, t + at);
      g.gain.exponentialRampToValueAtTime(0.0005, t + at + 0.045);
      s.connect(bp).connect(g).connect(this.out);
      s.start(t + at, Math.random() * 2, 0.06);
    }
  }

  dispose() {
    if (!this.on) return;
    const t = this.ctx.currentTime;
    this.out.gain.setTargetAtTime(0, t, 0.05);
    for (const n of this.nodes) {
      try { n.stop(t + 0.3); } catch { /* al gestopt */ }
    }
    const out = this.out;
    setTimeout(() => out.disconnect(), 400);
    this.on = false;
  }
}
