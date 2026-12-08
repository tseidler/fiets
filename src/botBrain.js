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
// Obstakels: sturen naar het gat als dat op tijd lukt, anders springen. Een
// klein deel ziet hij te laat (MISS) en dan valt hij, net als de speler.
import { powerFor, jumpVy } from './physics.js';

const LOOK = 30; // m vooruit kijken naar een voorganger
const FOLLOW_GAP = 2.0; // m hart-op-hart achter de voorganger (fiets ≈ 1.7 m)
const EDGE = 0.2; // zoveel blijft hij van de wegrand (ctx.roadHalf = halve wegbreedte)
export const BOT_STEER = 4.2; // m/s zijwaarts, zoals de speler
const MISS = 0.035;
const GRAVITY = 22; // zelfde als game.js
// Aanvalskans per seconde, per stijl; klimmers vooral bergop.
const ATTACK_RATE = { klimmer: 0.004, rouleur: 0.012, allround: 0.008, sprinter: 0.002 };
const ATTACK_RATE_HILL = { klimmer: 0.06, rouleur: 0.01, allround: 0.02, sprinter: 0.002 };

const clamp = (v, a, b) => Math.min(b, Math.max(a, v));

export function newBrain(style, rng) {
  return {
    style,
    rng,
    mode: 'tempo',
    attackT: 0,
    attackCD: rng.range(15, 35),
    tempo: rng.range(0.93, 1.0),
    lane: rng.range(-1.6, 1.6),
    sprintAt: (style === 'sprinter' ? 380 : 260) + rng.range(-60, 60),
    miss: new WeakMap(), // obstakel → ziet hij te laat?
  };
}

// me: {z, x, speed, draft, jumpMod, spec, engine}; ctx: {slope, toFinish, riders,
// obstacles, roadHalf, rollMul (kasseien)}. Riders zijn alle renners (incl. speler en me zelf) met
// {z, x, speed, crashed}. Geeft {tx, jump, brake} terug en zet de doelwattage.
export function decide(me, b, ctx, dt) {
  const { spec, engine } = me;
  const tank = engine.staminaFrac;
  const hill = ctx.slope > 0.035;
  const lim = (ctx.roadHalf ?? 3.5) - EDGE; // verder opzij wil hij niet

  // Voorganger: dichtstbijzijnde renner vóór hem.
  let lead = null;
  for (const o of ctx.riders) {
    if (o === me || o.crashed) continue;
    const dz = o.z - me.z;
    if (dz > 1 && dz < LOOK && (!lead || dz < lead.z - me.z)) lead = o;
  }

  b.attackCD -= dt;
  if (b.attackT > 0) b.attackT -= dt;
  const tempoW = spec.ftp * b.tempo * (b.style === 'klimmer' && hill ? 1.08 : 1) * (tank < 0.4 ? 0.88 : 1);

  let P;
  let tx = Math.max(-lim + 0.4, Math.min(lim - 0.4, b.lane));
  let brake = 0; // m/s² extra vertraging (alleen bij aansluiten)
  if (ctx.toFinish < b.sprintAt && !engine.exhausted) {
    b.mode = 'sprint';
    P = spec.maxPower;
    if (lead) tx = lead.x + (lead.x > 0 ? -1.2 : 1.2); // uit het wiel komen
  } else if (b.attackT > 0 && tank > 0.3) {
    b.mode = 'aanval';
    P = spec.ftp * 1.35;
    if (lead) tx = lead.x + (lead.x > 0 ? -1.3 : 1.3);
  } else {
    const rate = (hill ? ATTACK_RATE_HILL : ATTACK_RATE)[b.style] ?? 0.008;
    if (b.attackCD <= 0 && tank > 0.7 && ctx.toFinish > 1200 && b.rng.chance(rate * dt)) {
      b.attackT = b.rng.range(8, 15);
      b.attackCD = b.rng.range(30, 60);
    }
    if (lead) {
      // Snelheid die het gat op FOLLOW_GAP brengt, en het vermogen daarvoor
      // (uit de wind) plus een versnellingsterm. Aansluiten met een
      // remprofiel (√(2·a·gat)), anders schiet hij voorbij; te hard = licht
      // in de remmen.
      const dz = lead.z - me.z;
      const err = dz - FOLLOW_GAP;
      const vWant = Math.max(0, lead.speed + (err > 0 ? Math.min(3, Math.sqrt(2 * 0.6 * err)) : err * 0.8));
      brake = me.speed > vWant + 0.4 ? Math.min(3, (me.speed - vWant) * 2) : 0;
      const vRef = Math.max(me.speed, 3);
      P = powerFor(spec, vWant, ctx.slope, me.draft, ctx.rollMul ?? 1) + (vWant - me.speed) * spec.mass * 1.2 * vRef;
      if (powerFor(spec, lead.speed, ctx.slope, 1) < tempoW * 0.6 && dz < 6) {
        // Voorganger rijdt duidelijk trager dan zijn eigen tempo (zelfs in de
        // wind zou hij dat met 60% van zijn tempowattage halen): erlangs.
        b.mode = 'passeren';
        P = tempoW;
        brake = 0;
        tx = lead.x + (lead.x > 0 ? -1.3 : 1.3);
      } else {
        b.mode = 'volgen';
        // Niet tot het gaatje: hoe leger de tank, hoe eerder hij lost.
        P = Math.min(P, spec.ftp * (tank > 0.5 ? 1.6 : tank > 0.25 ? 1.2 : 1.0));
        tx = lead.x;
      }
    } else {
      b.mode = 'tempo';
      P = tempoW;
    }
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
