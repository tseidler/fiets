// Koersgedrag van een computer-renner. GEEN three-import: puur rekenwerk, in
// node testbaar. Per frame beslist decide() hoeveel watt hij trapt (via zijn
// RiderEngine, dus met dezelfde stamina-regels als de speler), waar hij op
// de weg wil rijden en of hij springt.
//
// Gedrag, in volgorde van voorrang:
//   sprint  — binnen sprintAt m van de finish: alles eruit tot hij leeg is;
//   aanval  — af en toe een versnelling (klimmers bergop, rouleurs op het
//             vlakke), alleen met een volle tank;
//   volgen  — rijdt er iemand binnen LOOK m vóór hem, dan sluit hij aan in
//             het wiel (uit de wind) zolang hij dat tempo kan houden; rijdt
//             die voorganger te traag, dan gaat hij erlangs;
//   tempo   — anders z'n eigen tempo rond het basiswattage.
// Ploegen: een knecht valt niet aan, wacht op zijn kopman als die achterop
// raakt, jaagt op kop als de vlucht terug moet (ctx.chase) en trekt de
// sprint aan; een kopman kiest bij voorkeur het wiel van een ploeggenoot.
// De vroege vlucht (escape) laat de rest gaan.
// Daarbij: wie lang op kop van een groepje rijdt, lost af (opzij, inhouden,
// achteraan weer aansluiten); in zijwind rijdt hij schuin achter zijn
// voorganger (waaier); in de laatste 1,5 km trekt de kop het tempo op voor
// de sprinters (trein).
// Ruimte: hij stuurt nooit een renner in die naast hem rijdt (keepClear);
// past hij nergens meer tussen, dan houdt hij in en schuift erachter aan.
// De eerste seconden na de start blijft iedereen in zijn eigen baan.
// Obstakels: sturen naar het gat als dat op tijd lukt, anders springen. Een
// klein deel ziet hij te laat (MISS) en dan valt hij, net als de speler.
import { powerFor, jumpVy, CROSS_SHIFT } from './physics.js';

const LOOK = 30; // m vooruit kijken naar een voorganger
const FOLLOW_GAP = 2.2; // m hart-op-hart achter de voorganger (fiets ≈ 1.7 m)
const ALONG = 1.8; // m langs de weg: dichterbij rijdt een ander 'naast' je (fietsen overlappen)
const INLINE = 0.45; // m zijwaarts: dichterbij rijdt hij in dezelfde baan (voor/achter, niet naast)
const NEAR = 1.2; // m langs de weg: dichterbij rijdt hij echt schouder aan schouder
const SIDE_GAP = 0.85; // m hart-op-hart zijwaarts die hij van een buurman houdt (stuur ≈ 0.45 m)
export const HOME_T = 9; // s na de start waarin hij van zijn startbaan naar zijn voorkeursbaan schuift
const EDGE = 0.2; // zoveel blijft hij van de wegrand (ctx.roadHalf = halve wegbreedte)
export const BOT_STEER = 4.2; // m/s zijwaarts, zoals de speler
const MISS = 0.035;
// Kopwerk: wie zo lang op kop van een groepje rijdt, gaat opzij en laat zich
// SWING_T s uitzakken; de volgende neemt over. Rouleurs doen langere beurten.
const PULL_T = { rouleur: [16, 26], allround: [11, 18], klimmer: [9, 15], sprinter: [6, 10] };
const SWING_T = 4.5;
const SWING_SIDE = 1.5; // m opzij tijdens het uitzakken
// Sprinttrein: in de laatste TRAIN_AT m trekt wie op kop rijdt (geen
// sprinter) het tempo op; de sprinters blijven in het wiel tot hun sprint.
const TRAIN_AT = 1500;
const WIND_GAP = 2.0; // m achter de voorganger in de waaier (hij rijdt er schuin achter)
const GRAVITY = 22; // zelfde als game.js
// Aanvalskans per seconde, per stijl; klimmers vooral bergop.
const ATTACK_RATE = { klimmer: 0.004, rouleur: 0.012, allround: 0.008, sprinter: 0.002 };
const ATTACK_RATE_HILL = { klimmer: 0.06, rouleur: 0.01, allround: 0.02, sprinter: 0.002 };

const clamp = (v, a, b) => Math.min(b, Math.max(a, v));

// Zijwaartse ruimte. Renners die naast me rijden begrenzen waar ik heen mag
// sturen. Schouder aan schouder (binnen NEAR langs de weg) blijf ik SIDE_GAP
// van ze af, aan mijn eigen kant; overlappen alleen de wielen (tot ALONG),
// dan kom ik niet dichterbij dan ik al ben, maar hoef ik ook niet weg. Past dat niet meer (ingesloten tussen twee renners of tussen
// een renner en de wegrand), dan krijg ik het midden van wat er is en
// yield = true als ik er (half) achter zit: dan houd ik in.
// pos(r) = positie langs de weg (z op de weg, progress in de veldrit).
export function keepClear(me, tx, riders, lim, pos = (r) => r.z) {
  let lo = -lim, hi = lim; // waar ik heen mag sturen
  let slotLo = -lim, slotHi = lim; // de plek tussen de renners naast/voor me, met volle SIDE_GAP
  let behind = false; // rijdt een van hen duidelijk vóór mij?
  let creep = false;
  const p = pos(me);
  for (const o of riders) {
    if (o === me || o.crashed) continue;
    const d = pos(o) - p;
    if (Math.abs(d) > ALONG) continue;
    // Recht voor of achter me (zelfde baan) is geen buurman: daar los je
    // het met afstand houden op, niet met uitwijken.
    if (Math.abs(o.x - me.x) < INLINE) continue;
    const gap = Math.abs(d) < NEAR ? SIDE_GAP : Math.min(SIDE_GAP, Math.abs(o.x - me.x));
    if (o.x > me.x) hi = Math.min(hi, o.x - gap);
    else lo = Math.max(lo, o.x + gap);
    if (d > -0.3) {
      if (o.x > me.x) slotHi = Math.min(slotHi, o.x - SIDE_GAP);
      else slotLo = Math.max(slotLo, o.x + SIDE_GAP);
      if (d > 0.3) behind = true;
      // Half achter iemand met te weinig zijruimte om ernaast te komen:
      // niet verder opschuiven (anders eindigt hij schouder aan schouder).
      if (d > 0.3 && Math.abs(o.x - me.x) < SIDE_GAP - 0.05) creep = true;
    }
  }
  // Geen volwaardige plek tussen de renners naast/voor me en ik zit er (half)
  // achter: niet ertussen wringen maar inhouden en erachter blijven.
  const tight = (slotLo > slotHi && behind) || creep;
  if (lo > hi) return { tx: clamp((lo + hi) / 2, -lim, lim), yield: tight };
  return { tx: clamp(tx, lo, hi), yield: tight };
}

// Waar hij langs een voorganger gaat: aan de kant waar hij al rijdt (anders
// duikt een hele rij dezelfde kant op), en rijdt hij er al ruim naast, dan
// houdt hij gewoon zijn eigen lijn (tx).
function passX(me, lead, tx) {
  const dx = me.x - lead.x;
  if (Math.abs(dx) >= 1.1) return tx;
  const side = Math.abs(dx) > 0.25 ? Math.sign(dx) : (lead.x > 0 ? -1 : 1);
  return lead.x + side * 1.3;
}

// Baan om een trage voorganger in te halen, of null als er geen vrije is:
// eerst de kant waar hij al rijdt, dan de andere. Vrij = binnen de weg en
// geen renner in die baan tussen hemzelf en net voorbij de voorganger. Zo
// blijft hij in het wiel tot er echt plek is, i.p.v. half naast iemand te
// gaan hangen.
function passLane(me, lead, tx, riders, lim) {
  const dx = me.x - lead.x;
  if (Math.abs(dx) >= 1.1) return tx; // rijdt er al naast
  const first = Math.abs(dx) > 0.25 ? Math.sign(dx) : (lead.x > 0 ? -1 : 1);
  for (const side of [first, -first]) {
    const x = lead.x + side * 1.3;
    if (Math.abs(x) > lim) continue;
    let free = true;
    for (const o of riders) {
      if (o === me || o === lead || o.crashed) continue;
      if (o.z > me.z - ALONG && o.z < lead.z + ALONG + 0.4 && Math.abs(o.x - x) < SIDE_GAP) { free = false; break; }
    }
    if (free) return x;
  }
  return null;
}

export function newBrain(style, rng) {
  return {
    style,
    rng,
    mode: 'tempo',
    attackT: 0,
    attackCD: rng.range(15, 35),
    tempo: rng.range(0.93, 1.0),
    lane: rng.range(-1.6, 1.6),
    home: null, // startbaan (x); peloton.js zet hem
    homeT: 0, // s dat hij die nog aanhoudt
    sprintAt: (style === 'sprinter' ? 380 : 260) + rng.range(-60, 60),
    pullT: 0, // s op kop met iemand in het wiel
    pullMax: rng.range(...(PULL_T[style] ?? PULL_T.allround)),
    swingT: 0, // s dat hij zich nog laat uitzakken
    swingSide: 1,
    swingX: 0, // waar hij dan heen stuurt
    // Ploeg (peloton.js zet dit): kopman of knecht, wie zijn kopman is, of hij
    // degene is die wacht als de kopman achterop raakt, en of hij in de
    // vroege vlucht meegaat.
    role: 'leader',
    leader: null,
    waiter: false,
    waiting: false,
    escape: false,
    escapeT: 0,
    miss: new WeakMap(), // obstakel → ziet hij te laat?
  };
}

// me: {z, x, speed, draft, jumpMod, spec, engine}; ctx: {slope, toFinish, riders,
// obstacles, roadHalf, rollMul (kasseien), cross (zijwind −1..1), drag (zone)}. Riders zijn alle renners (incl. speler en me zelf) met
// {z, x, speed, crashed}. Geeft {tx, jump, brake} terug en zet de doelwattage.
export function decide(me, b, ctx, dt) {
  const { spec, engine } = me;
  const tank = engine.staminaFrac;
  const hill = ctx.slope > 0.035;
  const lim = (ctx.roadHalf ?? 3.5) - EDGE; // verder opzij wil hij niet

  // Voorganger: de renner vóór hem die het meest in zijn eigen baan rijdt
  // (1 m opzij telt als 3 m verder weg), niet zomaar de dichtstbijzijnde:
  // anders duikt een hele rij naar hetzelfde wiel.
  let lead = null, leadCost = Infinity;
  for (const o of ctx.riders) {
    if (o === me || o.crashed) continue;
    const dz = o.z - me.z;
    if (dz <= 1 || dz >= LOOK) continue;
    if (o.brain && o.brain.swingT > 0) continue; // laat zich uitzakken: geen wiel om te volgen
    if (o.brain && o.brain.escape && !b.escape) continue; // de vlucht laat hij gaan
    // het wiel van een ploeggenoot heeft de voorkeur
    const cost = dz + 3 * Math.abs(o.x - me.x) - (me.team && o.team === me.team ? 2.5 : 0);
    if (cost < leadCost) { lead = o; leadCost = cost; }
  }

  b.attackCD -= dt;
  if (b.attackT > 0) b.attackT -= dt;
  // ease: er is een vlucht weg en niemand jaagt: het peloton houdt in.
  // (ctx.ease = tempofactor: < 1 inhouden, > 1 de vlucht aan de lijn houden)
  const ease = b.escape ? 0 : ctx.ease || 0;
  const tempoBase = spec.ftp * b.tempo * (b.style === 'klimmer' && hill ? 1.08 : 1) * (tank < 0.4 ? 0.88 : 1);
  const tempoW = tempoBase * (ease || 1);

  let P;
  // Eigen baan: vlak na de start nog de startbaan, daarna geleidelijk de
  // voorkeursbaan.
  let lane = b.lane;
  if (b.homeT > 0 && b.home !== null) {
    b.homeT -= dt;
    const k = clamp(b.homeT / HOME_T, 0, 1);
    lane = b.lane + (b.home - b.lane) * k * k * (3 - 2 * k);
  }
  const settling = b.homeT > HOME_T * 0.5; // eerste helft: nog niet van baan wisselen om te volgen
  let tx = Math.max(-lim + 0.4, Math.min(lim - 0.4, lane));
  let brake = 0; // m/s² extra vertraging (alleen bij aansluiten)
  const cross = ctx.cross ?? 0;
  const finale = ctx.toFinish < TRAIN_AT;
  // Kopwerk tellen: op kop (niemand binnen 5 m vóór hem) met iemand in het wiel.
  if (b.swingT > 0) b.swingT -= dt;
  const onFront = !lead || lead.z - me.z > 5;
  let wheel = false;
  if (onFront) {
    for (const o of ctx.riders) {
      if (o === me || o.crashed) continue;
      const d = me.z - o.z;
      if (d > 1 && d < 4.5 && Math.abs(o.x - me.x) < 1.6) { wheel = true; break; }
    }
  }
  b.pullT = onFront && wheel ? b.pullT + dt : Math.max(0, b.pullT - dt * 3);
  if (b.pullT > b.pullMax && !finale && !(b.homeT > 0)) {
    b.pullT = 0;
    b.pullMax = b.rng.range(...(PULL_T[b.style] ?? PULL_T.allround));
    b.swingT = SWING_T;
    // opzij waar ruimte is; in zijwind de wind in (de waaier schuift op)
    b.swingSide = cross ? -cross : (me.x > 0 ? -1 : 1);
    if (Math.abs(me.x + b.swingSide * SWING_SIDE) > lim) b.swingSide = -b.swingSide;
    b.swingX = clamp(me.x + b.swingSide * SWING_SIDE, -lim, lim);
  }
  // Knecht: wacht op zijn kopman als die achterop raakt (val, gelost) en
  // brengt hem terug; werkt op kop als de vlucht teruggehaald moet worden
  // of de sprint eraan komt.
  const L = b.leader;
  const back = L && !L.finished ? me.z - L.z : 0;
  if (b.role === 'helper' && b.waiter && !b.escape && ctx.toFinish > 1000) {
    if (back > 30 && back < 220) b.waiting = true;
    else if (back < 4 || back >= 220) b.waiting = false;
  } else b.waiting = false;
  const work = b.role === 'helper' && !b.escape && tank > 0.3 && (!!ctx.chase || finale);
  if (b.escape) b.escapeT += dt;
  const escLead = lead && lead.brain && lead.brain.escape && lead.z - me.z < 6;
  if (ctx.toFinish < b.sprintAt && !engine.exhausted) {
    b.mode = 'sprint';
    b.swingT = 0;
    P = spec.maxPower;
    if (lead) tx = passX(me, lead, tx); // uit het wiel komen
  } else if (b.swingT > 0) {
    // Beurt gedaan: opzij en inhouden tot de rest voorbij is.
    b.mode = 'aflossen';
    P = b.escape ? spec.ftp * 0.92 : tempoW * 0.7; // in de vlucht kort en vlot
    tx = b.swingX;
  } else if (b.waiting) {
    b.mode = 'wachten';
    // uitbollen tot de kopman er bijna is, dan op zijn tempo voor hem uit
    P = back > 10 ? spec.ftp * 0.45 : powerFor(spec, Math.max(L.speed - 0.4, 4), ctx.slope, 1, ctx.rollMul ?? 1);
    if (back > 10 && me.speed > 6) brake = 1.5;
  } else if (b.escape && tank > 0.12 && !escLead) {
    // Vroege vlucht: hard weg, daarna een tempo dat hij volhoudt.
    b.mode = 'ontsnapping';
    // Medevluchters vóór hem (nog naartoe rijden) en achter hem (op wachten).
    let ahead = false, behind = false;
    for (const o of ctx.riders) {
      if (o === me || o.crashed || !(o.brain && o.brain.escape)) continue;
      const d = o.z - me.z;
      if (d > 6 && d < 90) ahead = true;
      else if (d < -3 && d > -70) behind = true;
    }
    if (!onFront) {
      // nog in het peloton: langs de kant naar voren, vol gas
      P = spec.ftp * 1.5;
      tx = (me.x >= 0 ? 1 : -1) * (lim - 0.25);
    } else if (ahead) {
      P = spec.ftp * (tank > 0.25 ? 1.45 : 1.12); // de sprong naar de kopgroep
    } else if (b.escapeT < 12) {
      P = spec.ftp * 1.45; // het gat slaan
    } else if (behind && b.escapeT < 80) {
      P = spec.ftp * 0.9; // even wachten: samen kom je verder
    } else {
      // in de finale is de koek op: het tempo zakt, het peloton komt terug
      P = spec.ftp * (ctx.toFinish < 1900 ? 1.04 : 1.14);
    }
  } else if (b.attackT > 0 && tank > 0.3) {
    b.mode = 'aanval';
    P = spec.ftp * 1.35;
    if (lead) tx = passX(me, lead, tx);
  } else {
    const rate = b.role === 'helper' || ease ? 0 : (hill ? ATTACK_RATE_HILL : ATTACK_RATE)[b.style] ?? 0.008;
    if (b.attackCD <= 0 && tank > 0.7 && ctx.toFinish > 1200 && b.rng.chance(rate * dt)) {
      b.attackT = b.rng.range(8, 15);
      b.attackCD = b.rng.range(30, 60);
    }
    if (work && onFront) {
      // Knecht op kop: jagen op de vlucht of de sprint aantrekken.
      b.mode = finale ? 'trein' : 'jagen';
      P = spec.ftp * Math.max(finale ? 1.24 : 0, ctx.chase || 0);
    } else if (lead) {
      // Snelheid die het gat op FOLLOW_GAP brengt, en het vermogen daarvoor
      // (uit de wind) plus een versnellingsterm. Aansluiten met een
      // remprofiel (√(2·a·gat)), anders schiet hij voorbij; te hard = licht
      // in de remmen.
      const dz = lead.z - me.z;
      const err = dz - (cross ? WIND_GAP : FOLLOW_GAP);
      const vWant = Math.max(0, lead.speed + (err > 0 ? Math.min(3, Math.sqrt(2 * 0.6 * err)) : err * 0.8));
      brake = me.speed > vWant + 0.4 ? Math.min(3, (me.speed - vWant) * 2) : 0;
      const vRef = Math.max(me.speed, 3);
      P = powerFor(spec, vWant, ctx.slope, me.draft, ctx.rollMul ?? 1) + (vWant - me.speed) * spec.mass * 1.2 * vRef;
      // Voorganger rijdt duidelijk trager dan zijn eigen tempo (zelfs in de
      // wind zou hij dat met 60% van zijn tempowattage halen): erlangs, als
      // er een vrije baan is. Niet in de eerste seconden na de start: dan
      // komt het hele peloton nog samen op snelheid.
      const slow = !(b.homeT > 0) && dz < 6 && powerFor(spec, lead.speed, ctx.slope, 1) * (ctx.drag ?? 1) < tempoBase * 0.6;
      // Knecht die moet werken: opschuiven naar de kop, langs wie niet werkt.
      const moveUp = work && dz < 6 && !(lead.brain && (lead.brain.mode === 'jagen' || lead.brain.mode === 'trein'));
      const px = slow || moveUp ? passLane(me, lead, tx, ctx.riders, lim) : null;
      if (px !== null) {
        b.mode = 'passeren';
        P = moveUp ? spec.ftp * 1.28 : tempoW;
        brake = 0;
        tx = px;
      } else {
        b.mode = 'volgen';
        // Niet tot het gaatje: hoe leger de tank, hoe eerder hij lost.
        P = Math.min(P, spec.ftp * (tank > 0.5 ? 1.6 : tank > 0.25 ? 1.2 : 1.0));
        // In het wiel; in zijwind schuin erachter, aan de beschutte kant
        // (waaier). Past dat niet meer op de weg, dan zit hij 'op de kant'.
        if (!settling) tx = lead.x + cross * CROSS_SHIFT * WIND_GAP;
      }
    } else if (finale && b.style !== 'sprinter' && tank > 0.35) {
      // Sprinttrein: op kop het tempo opvoeren voor de finale.
      b.mode = 'trein';
      P = spec.ftp * 1.22;
    } else {
      b.mode = 'tempo';
      P = tempoW;
    }
  }
  // Niet tegen een buurman aan sturen; ingesloten = inhouden.
  const clear = keepClear(me, tx, ctx.riders, lim);
  tx = clear.tx;
  if (clear.yield && b.mode !== 'sprint' && b.mode !== 'ontsnapping') {
    P *= 0.7; // niet te hard: remmen plant zich door het hele peloton voort
    brake = Math.max(brake, 0.5);
  }
  engine.setTarget(P);

  // Obstakels: het eerstvolgende binnen ~1.8 s, tot hij de botszone
  // (d/2 + 0.45 m voorbij het midden) helemaal uit is.
  let jump = false;
  const ahead = me.speed * 1.8 + 6;
  let ob = null;
  for (const o of ctx.obstacles) {
    if (o.pave) continue;
    const dz = o.z - me.z;
    if (dz > -(o.d / 2 + 0.5) && dz < ahead && (!ob || dz < ob.z - me.z)) ob = o;
  }
  if (ob) {
    if (!b.miss.has(ob)) b.miss.set(ob, b.rng.chance(MISS));
    if (!b.miss.get(ob)) {
      const dz = ob.z - me.z;
      const tHit = dz / Math.max(me.speed, 1);
      const gx = ob.lat === 'gap' || ob.lat === 'free' ? gapTarget(ob, me.x, lim) : null;
      // Rijdt hij al (bijna) in het gat, dan blijft hij daar; anders alleen
      // erheen als dat op tijd lukt.
      const need = gx === null ? Infinity : Math.abs(gx - me.x) / BOT_STEER;
      if (need < 0.1 || need < tHit - 0.15) {
        tx = gx;
      } else if (ob.lat === 'move' || (me.x + 0.35 > ob.xa && me.x - 0.35 < ob.xb)) {
        // Springen zó dat hij op het hoogste punt (t = vy/g) boven het
        // midden van het obstakel hangt.
        const tApex = jumpVy(me.speed, ctx.slope, me.jumpMod ?? 1) / GRAVITY;
        jump = dz <= me.speed * tApex + 0.1;
      }
    }
  }
  return { tx: clamp(tx, -lim, lim), jump, brake };
}

// Dichtstbijzijnde vrije x naast een obstakel, of null. Marge 0.7 m: halve
// renner (0.3) plus speling voor duwen en naderend sturen.
// lim: hoe ver hij opzij wil (halve wegbreedte − EDGE).
export function gapTarget(ob, x, lim) {
  let best = null;
  for (const [lo, hi] of [[ob.xb + 0.7, lim], [-lim, ob.xa - 0.7]]) {
    if (hi <= lo) continue;
    const p = clamp(x, lo, hi);
    if (best === null || Math.abs(p - x) < Math.abs(best - x)) best = p;
  }
  return best;
}
