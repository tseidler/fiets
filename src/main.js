// FIETS! — opstartpunt: renderer, menuflow en de game-loop.
import * as THREE from 'three';
import { CHARACTERS, BIKES, BIKE_MODELS, bikeById } from './data.js';
import { STAGES, drawProfile } from './stages.js';
import { buildRig } from './models.js';
import { preloadBikeModels } from './bikeModels.js';
import { preloadRiderModel } from './rider.js';
import { preloadEnvModels } from './envModels.js';
import { Showroom } from './menus.js';
import { Race } from './game.js';
import { CxRace, CX_TRACK_DATA, fmtLap } from './cx/cxRace.js';
import { TitleScene } from './titleScene.js';
import { sfx } from './audio.js';
import { touch, IS_MOBILE } from './touch.js';

// Parcours-opties: eerst de veldrit (cx/), dan de vaste etappes en als
// laatste het oneindig gegenereerde parcours (null).
const CX_OPTION = { cx: true, name: 'Zonhoven', sub: 'Cyclocross · De Kuil' };
const CX_SNOW = { cx: true, snow: true, name: 'Zonhoven ❄', sub: 'Cyclocross · snow' };
const STAGE_OPTIONS = [CX_OPTION, CX_SNOW, ...STAGES, null];
const TYPE_LABELS = { vlak: 'FLAT', heuvel: 'HILLS', berg: 'MOUNTAINS' };

const renderer = new THREE.WebGLRenderer({ antialias: true });
renderer.setSize(window.innerWidth, window.innerHeight);
renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
renderer.shadowMap.enabled = true;
// telefoon: eenvoudiger schaduwfilter (PCFSoft neemt veel meer monsters)
renderer.shadowMap.type = IS_MOBILE ? THREE.PCFShadowMap : THREE.PCFSoftShadowMap;
renderer.toneMapping = THREE.ACESFilmicToneMapping;
document.body.prepend(renderer.domElement);

// ── Telefoon: touch-besturing (touch.js), knoppen en tikken ──
// Knoppen met data-key sturen dezelfde toets als het toetsenbord, zodat
// menu's en race maar één invoerpad hebben.
let mobileReady = false;
let wakeLock = null;
async function keepAwake() {
  try { wakeLock = await navigator.wakeLock?.request('screen'); } catch { /* niet ondersteund */ }
}
// Gestart vanaf het beginscherm (als app): dan is er al geen adresbalk.
const STANDALONE = navigator.standalone === true ||
  matchMedia('(display-mode: standalone)').matches || matchMedia('(display-mode: fullscreen)').matches;
const IS_IOS = /iPad|iPhone|iPod/.test(navigator.userAgent) || (navigator.platform === 'MacIntel' && navigator.maxTouchPoints > 1);
// Volledig scherm (Android): bij elke tik in de menu's opnieuw proberen, dus
// ook als je het onderweg verlaat. Een iPhone kent dit niet (zie ios-tip).
function goFullscreen() {
  if (!IS_MOBILE || STANDALONE || document.fullscreenElement) return;
  document.documentElement.requestFullscreen?.({ navigationUI: 'hide' })?.catch(() => {});
}
// Eerste tik: geluid, schudden (iOS vraagt toestemming) en scherm aan laten.
// Moet binnen een tik gebeuren.
function unlockMobile() {
  goFullscreen();
  if (mobileReady) return;
  mobileReady = true;
  sfx.ensure();
  touch.enableMotion();
  keepAwake();
}
if (IS_MOBILE) {
  document.body.classList.add('mobile');
  // iPhone in de browser: uitleg hoe je zonder adresbalk speelt
  if (IS_IOS && !STANDALONE) document.getElementById('ios-tip').classList.remove('hidden');
  touch.attach(renderer.domElement);
  document.getElementById('hud-jump-hint').textContent = 'drag ↔ steer · drag ↕ power · tap or shake = jump';
  document.getElementById('item-hint').textContent = 'tap = power-up';
  document.addEventListener('visibilitychange', () => {
    if (document.visibilityState === 'visible' && mobileReady) keepAwake();
  });
}
// Titelscherm: overal tikken/klikken = starten. Op het titelscherm zelf
// luisteren: die laag ligt over het hele canvas en vangt de tik op (het
// canvas krijgt hem dus niet). 'click' telt op iOS als gebaar voor
// volledig scherm en de bewegingssensor.
document.getElementById('screen-title').addEventListener('click', () => {
  if (state !== 'title') return;
  unlockMobile();
  window.dispatchEvent(new KeyboardEvent('keydown', { code: 'Enter' }));
});
document.addEventListener('click', (e) => {
  const b = e.target.closest?.('[data-key]');
  if (!b) return;
  e.preventDefault();
  unlockMobile();
  window.dispatchEvent(new KeyboardEvent('keydown', { code: b.dataset.key }));
});

const showroom = new Showroom(renderer);
let race = null;
let state = 'title'; // title | char | bike | stage | race | over

let charIdx = Math.min(CHARACTERS.length - 1, Number(localStorage.getItem('fiets.char') || 0));
let bikeIdx = Math.min(BIKES.length - 1, Number(localStorage.getItem('fiets.bike') || 0));
let stageIdx = Math.min(STAGE_OPTIONS.length - 1, Number(localStorage.getItem('fiets.stage') || 0));

const el = (id) => document.getElementById(id);
const screens = ['screen-title', 'screen-select', 'screen-gameover'];

function setScreen(id) {
  for (const s of screens) el(s).classList.toggle('hidden', s !== id);
}

function statBars(stats) {
  return Object.entries(stats)
    .map(([label, v]) =>
      `<div class="stat"><span class="stat-label">${label}</span><span class="dots">` +
      '<i class="on"></i>'.repeat(v) + '<i></i>'.repeat(5 - v) +
      '</span></div>'
    )
    .join('');
}

function jerseySwatch(kind) {
  return `<div class="swatch swatch-${kind}"></div>`;
}

function colorSwatch(color, type) {
  const hex = '#' + color.toString(16).padStart(6, '0');
  return `<div class="swatch" style="background:${hex}"><span class="type-badge ${type}">${{ race: 'RACE', cx: 'CX', mtb: 'MTB' }[type] ?? type.toUpperCase()}</span></div>`;
}

// Bovenaanzicht van de veldritronde voor het kaartje.
function drawLapOutline(canvas, pts, color = '#ffd600') {
  const g = canvas.getContext('2d');
  const W = canvas.width, H = canvas.height;
  let x0 = Infinity, x1 = -Infinity, y0 = Infinity, y1 = -Infinity;
  for (const p of pts) {
    x0 = Math.min(x0, p.x); x1 = Math.max(x1, p.x);
    y0 = Math.min(y0, p.y); y1 = Math.max(y1, p.y);
  }
  const k = Math.min((W - 8) / (x1 - x0), (H - 8) / (y1 - y0));
  const ox = (W - (x1 - x0) * k) / 2, oy = (H - (y1 - y0) * k) / 2;
  g.clearRect(0, 0, W, H);
  g.beginPath();
  pts.forEach((p, i) => {
    const X = ox + (p.x - x0) * k, Y = H - oy - (p.y - y0) * k;
    if (i) g.lineTo(X, Y); else g.moveTo(X, Y);
  });
  g.closePath();
  g.strokeStyle = color;
  g.lineWidth = 2;
  g.stroke();
}

function currentList() {
  return state === 'char' ? CHARACTERS : state === 'bike' ? BIKES : STAGE_OPTIONS;
}

function currentIdx() {
  return state === 'char' ? charIdx : state === 'bike' ? bikeIdx : stageIdx;
}

function setCurrentIdx(i) {
  if (state === 'char') charIdx = i;
  else if (state === 'bike') bikeIdx = i;
  else stageIdx = i;
}

function renderCards() {
  const cards = el('select-cards');
  cards.innerHTML = '';
  cards.classList.toggle('bikes', state === 'bike');
  cards.classList.toggle('stages', state === 'stage');
  const list = currentList();
  const selected = currentIdx();
  list.forEach((item, i) => {
    const card = document.createElement('div');
    card.className = 'card' + (i === selected ? ' selected' : '');
    if (state === 'char') {
      card.innerHTML = `${jerseySwatch(item.jersey)}<h3>${item.name}</h3><div class="card-title">${item.title}</div><p>${item.desc}</p>` +
        `<p class="stage-meta">${item.mass} kg · base ${item.ftp} W · sprint ${item.sprint} W</p>${statBars(item.stats)}`;
    } else if (state === 'bike') {
      card.innerHTML = `${colorSwatch(item.color, item.type)}<h3>${item.name}</h3><div class="card-title">${BIKE_MODELS[item.model] ?? ''} · ${item.mass} kg</div>${statBars(item.stats)}`;
    } else if (item?.cx) {
      // Veldrit: de ronde als bovenaanzicht (noord boven).
      card.innerHTML =
        `<div class="stage-profile"><canvas width="196" height="60"></canvas></div>` +
        `<h3>${item.name}</h3><div class="card-title">${item.sub}</div>` +
        `<p class="stage-meta">${(CX_TRACK_DATA.lap_m / 1000).toFixed(2)} km per lap · ${item.snow ? 'slippery, snow' : 'sand pit · bridge'} · <b class="stage-type cx">CYCLOCROSS</b></p>`;
      drawLapOutline(card.querySelector('canvas'), CX_TRACK_DATA.points, item.snow ? '#e6f2ff' : '#ffd600');
    } else if (item === null) {
      // Willekeurig gegenereerd parcours (dobbelsteen).
      card.innerHTML = `<div class="stage-profile dice">🎲</div><h3>Random</h3><div class="card-title">Endless course</div><p class="stage-meta">Every ride a unique course — how far can you get?</p>`;
    } else {
      card.innerHTML =
        `<div class="stage-profile"><canvas width="196" height="60"></canvas></div>` +
        `<h3>${item.name}</h3><div class="card-title">${item.sub}</div>` +
        `<p class="stage-meta">${item.km} km · D+ ${item.dplus} m · <b class="stage-type ${item.type}">${TYPE_LABELS[item.type]}</b></p>`;
      drawProfile(card.querySelector('canvas'), item.profile);
    }
    card.addEventListener('click', () => {
      if (currentIdx() === i) { confirmSelect(); return; }
      setCurrentIdx(i);
      sfx.ensure();
      sfx.select();
      renderCards();
      updateShowroom();
    });
    cards.appendChild(card);
  });
  const sel = cards.children[selected];
  if (sel && sel.scrollIntoView) sel.scrollIntoView({ block: 'nearest', inline: 'nearest' });
}

// Pas tonen als de GLB-modellen binnen zijn (of mislukt): anders flitst op
// het titelscherm heel even de oude procedurele renner voorbij.
let modelsReady = false;
function updateShowroom() {
  if (!modelsReady) return;
  const char = CHARACTERS[charIdx];
  const bike = state === 'bike' || state === 'stage' ? BIKES[bikeIdx] : bikeById(char.previewBike);
  showroom.show(buildRig(char, bike));
}

// Titelscherm-achtergrond: een willekeurig stuk parcours (titleScene.js).
// Pas als renner, fietsen én decor geladen zijn; tot dan de showroom.
let envReady = false;
let titleScene = null;
function ensureTitleScene() {
  if (titleScene || !modelsReady || !envReady) return;
  titleScene = new TitleScene(renderer, CHARACTERS[charIdx]);
}

function disposeTitleScene() {
  if (!titleScene) return;
  titleScene.dispose();
  titleScene = null;
}

function showTitle() {
  state = 'title';
  setScreen('screen-title');
  ensureTitleScene();
  updateShowroom();
}

function showSelect(kind) {
  state = kind;
  setScreen('screen-select');
  el('select-title').textContent =
    kind === 'char' ? 'CHOOSE YOUR RIDER' : kind === 'bike' ? 'CHOOSE YOUR BIKE' : 'CHOOSE YOUR STAGE';
  renderCards();
  updateShowroom();
}

// 1 → '1st', 2 → '2nd', 11 → '11th'.
function ord(n) {
  const t = n % 100;
  return n + (t >= 11 && t <= 13 ? 'th' : ['th', 'st', 'nd', 'rd'][n % 10] || 'th');
}

function fmtTime(t) {
  return `${Math.floor(t / 60)}:${String(Math.floor(t % 60)).padStart(2, '0')}`;
}

function startRace() {
  localStorage.setItem('fiets.char', String(charIdx));
  localStorage.setItem('fiets.bike', String(bikeIdx));
  localStorage.setItem('fiets.stage', String(stageIdx));
  setScreen(null);
  state = 'race';
  disposeTitleScene(); // GPU-geheugen vrij; terug op het titelscherm komt er een nieuw landschap
  const opt = STAGE_OPTIONS[stageIdx];
  const callbacks = {
    onQuit() {
      race.dispose();
      race = null;
      showTitle();
    },
    onGameOver(stats) {
      state = 'over';
      if (stats.cx) { showCxResult(stats); return; }
      const title = el('go-title');
      title.textContent = stats.won ? 'STAGE WON !' : stats.finished ? `${ord(stats.place)} PLACE` : 'CHUTE FINALE !';
      title.classList.toggle('win', !!stats.finished);
      el('go-stats').innerHTML =
        (stats.stageName ? `<div class="go-row"><span>Stage</span><b>${stats.stageName}</b></div>` : '') +
        `<div class="go-row"><span>${stats.finished ? 'Result' : 'Position'}</span><b>${ord(stats.place)} of ${stats.field}</b></div>` +
        `<div class="go-row"><span>Distance</span><b>${stats.distLabel}</b></div>` +
        (stats.stageName ? `<div class="go-row"><span>Time</span><b>${fmtTime(stats.time)}</b></div>` : '') +
        `<div class="go-row"><span>Obstacles survived</span><b>${stats.jumps}</b></div>` +
        `<div class="go-row"><span>Top speed</span><b>${Math.round(stats.maxSpeed)} km/h</b></div>` +
        `<div class="go-row"><span>Avg. power</span><b>${Math.round(stats.avgPower)} W</b></div>` +
        `<div class="go-row"><span>Record</span><b>${(stats.best / 1000).toFixed(2)} km${stats.newBest ? ' — NEW RECORD! 🏆' : ''}</b></div>` +
        `<div class="go-row"><span>Course</span><b>#${stats.seed.toString(36)}</b></div>`;
      setScreen('screen-gameover');
    },
  };
  race = opt?.cx
    ? new CxRace(renderer, CHARACTERS[charIdx], BIKES[bikeIdx], callbacks, { snow: !!opt.snow })
    : new Race(renderer, CHARACTERS[charIdx], BIKES[bikeIdx], opt, callbacks);
  if (DEBUG) window.__race = race;
}

// Uitslag van de veldrit: totaaltijd, rondetijden en records.
function showCxResult(st) {
  const title = el('go-title');
  const where = st.snow ? 'ZONHOVEN ❄' : 'ZONHOVEN';
  title.textContent = st.place === 1 ? `WINNER IN ${where} !` : `${ord(st.place)} IN ${where}`;
  title.classList.toggle('win', st.place <= 3);
  const laps = st.lapTimes.map((t, i) => `<div class="go-row"><span>Lap ${i + 1}</span><b>${fmtLap(t)}${t === st.bestLap ? ' ⭐' : ''}</b></div>`).join('');
  el('go-stats').innerHTML =
    `<div class="go-row"><span>Result</span><b>${ord(st.place)} of ${st.field}</b></div>` +
    `<div class="go-row"><span>Time (${st.laps} ${st.laps === 1 ? 'lap' : 'laps'})</span><b>${fmtLap(st.time)}${st.newBest ? ' — NEW RECORD! 🏆' : ''}</b></div>` +
    laps +
    `<div class="go-row"><span>Best lap ever</span><b>${fmtLap(st.bestLap)}</b></div>` +
    `<div class="go-row"><span>Overall record</span><b>${fmtLap(st.bestTime)}</b></div>` +
    `<div class="go-row"><span>Foot down</span><b>${st.footDowns}×</b></div>` +
    `<div class="go-row"><span>Crashes</span><b>${st.crashes}</b></div>` +
    `<div class="go-row"><span>Top speed</span><b>${Math.round(st.maxSpeed)} km/h</b></div>` +
    `<div class="go-row"><span>Avg. power</span><b>${Math.round(st.avgPower)} W</b></div>`;
  setScreen('screen-gameover');
}

// Debug: ?debug zet de lopende race op window.__race (console/tests).
const DEBUG = new URLSearchParams(location.search).has('debug');

function confirmSelect() {
  sfx.ensure();
  sfx.confirm();
  if (state === 'char') showSelect('bike');
  else if (state === 'bike') showSelect('stage');
  else if (state === 'stage') startRace();
}

window.addEventListener('keydown', (e) => {
  sfx.ensure();
  if (state === 'title') {
    if (e.code === 'Enter' || e.code === 'Space') {
      e.preventDefault();
      sfx.confirm();
      showSelect('char');
    }
  } else if (state === 'char' || state === 'bike' || state === 'stage') {
    const list = currentList();
    let idx = currentIdx();
    if (e.code === 'ArrowRight' || e.code === 'ArrowDown') idx = (idx + 1) % list.length;
    else if (e.code === 'ArrowLeft' || e.code === 'ArrowUp') idx = (idx + list.length - 1) % list.length;
    else if (e.code === 'Enter') { confirmSelect(); return; }
    else if (e.code === 'Escape') {
      if (state === 'stage') showSelect('bike');
      else if (state === 'bike') showSelect('char');
      else showTitle();
      return;
    } else return;
    e.preventDefault();
    setCurrentIdx(idx);
    sfx.select();
    renderCards();
    updateShowroom();
  } else if (state === 'over') {
    if (e.code === 'Enter') {
      race.dispose();
      race = null;
      startRace();
    } else if (e.code === 'Escape') {
      race.dispose();
      race = null;
      showTitle();
    }
  }
});

window.addEventListener('resize', () => {
  renderer.setSize(window.innerWidth, window.innerHeight);
  const aspect = window.innerWidth / window.innerHeight;
  showroom.resize(aspect);
  if (titleScene) titleScene.resize(aspect);
  if (race) race.resize(aspect);
});

const clock = new THREE.Clock();
function loop() {
  requestAnimationFrame(loop);
  const dt = Math.min(clock.getDelta(), 0.05);
  if (race) {
    race.update(dt);
    if (race) race.render(renderer); // race kan in update() zijn beëindigd
  } else if (state === 'title' && titleScene) {
    titleScene.update(dt);
    titleScene.render();
  } else {
    showroom.update(dt);
    showroom.render(renderer);
  }
}

showTitle();
loop();

// GLB-modellen (fietsen, renner, decor) laden op de achtergrond. De showroom
// blijft leeg tot fietsen en renner er zijn; bij mislukken valt hij terug op
// de procedurele modellen.
const envLoaded = preloadEnvModels();
Promise.all([preloadBikeModels(), preloadRiderModel()]).then(() => {
  modelsReady = true;
  if (state !== 'race') updateShowroom();
  return envLoaded;
}).then(() => {
  envReady = true;
  if (state === 'title') ensureTitleScene();
});
