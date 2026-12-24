// Canvas-texture-generatoren voor de modellen (trui, gezicht, helm, banden,
// frame-decals, remschijf, sokken). Alle textures zijn power-of-two, sRGB,
// anisotropy 4 en worden module-breed gecachet (Map, gekeyed op parameters).
// Elke gecachte texture krijgt userData.shared = true zodat disposeObject in
// models.js ze overslaat: buildRig wordt bij elke menu-toets opnieuw gebouwd
// en zonder cache/vlag zouden de textures na één navigatie kapot zijn.
import * as THREE from 'three';

const cache = new Map();

// 0xff8800 of '#ff8800' → '#ff8800'
function css(hex) {
  return typeof hex === 'number' ? `#${hex.toString(16).padStart(6, '0')}` : String(hex);
}

function luminance(hex) {
  const n = typeof hex === 'number' ? hex : parseInt(String(hex).replace('#', ''), 16);
  return (0.299 * ((n >> 16) & 255) + 0.587 * ((n >> 8) & 255) + 0.114 * (n & 255)) / 255;
}

// Voor decals: bepaalt of een framekleur "licht" is (donkere tekst nodig).
export function isLightColor(hex) {
  return luminance(hex) > 0.6;
}

function makeTex(key, w, h, draw, repeatX = 0) {
  let t = cache.get(key);
  if (t) return t;
  const c = document.createElement('canvas');
  c.width = w;
  c.height = h;
  draw(c.getContext('2d'), w, h);
  t = new THREE.CanvasTexture(c);
  t.colorSpace = THREE.SRGBColorSpace;
  t.anisotropy = 4;
  if (repeatX > 0) {
    t.wrapS = t.wrapT = THREE.RepeatWrapping;
    t.repeat.set(repeatX, 1);
  }
  t.userData.shared = true;
  cache.set(key, t);
  return t;
}

// Klassementstruien van de speelbare renners + teamtruien van het peloton.
// rainbow = wereldkampioenstrui: wit met de vijf regenboogbanden.
export const RAINBOW = ['#0a7fdd', '#e3101f', '#16171c', '#f5e11b', '#2fa335'];
const JERSEY_BASE = {
  rainbow: '#fbfbfb', yellow: '#ffd600', polka: '#ffffff', green: '#27b04b',
  rood: '#d62828', blauw: '#1e50c8', oranje: '#f77f00', zwart: '#23252c', turkoois: '#14b8c4',
  paars: '#7b2cbf', roze: '#e83e8c', lime: '#8ac926', marine: '#12284c',
};
const JERSEY_SIDE = {
  rainbow: '#e7e9ee', yellow: '#d9b000', polka: '#e2e2e6', green: '#1d8a3a',
  rood: '#a81e1e', blauw: '#163b94', oranje: '#c56500', zwart: '#3a3d46', turkoois: '#0e8a93',
  paars: '#5a1f8f', roze: '#b82a6c', lime: '#6a9f17', marine: '#24457c',
};
// Op donkere truien witte opdruk.
const LIGHT_PRINT = new Set(['green', 'rood', 'blauw', 'zwart', 'paars', 'roze', 'marine']);

// Trui voor de capsule-torso (r178 CapsuleGeometry: u=0.25 = borst,
// u=0.75 = rug, cilinderdeel v≈0.30–0.70; canvas-y = (1-v)*512).
export function jerseyTexture(kind, number = 1) {
  return makeTex(`jersey:${kind}:${number}`, 512, 512, (g) => {
    g.fillStyle = JERSEY_BASE[kind] ?? '#ffffff';
    g.fillRect(0, 0, 512, 512);

    // Donkere zijpanelen rond u=0 en u=0.5 (zijkanten, naad onder de arm).
    g.fillStyle = JERSEY_SIDE[kind] ?? '#e0e0e0';
    g.fillRect(0, 0, 36, 512);
    g.fillRect(476, 0, 36, 512);
    g.fillRect(228, 0, 56, 512);

    // Stof-weave: fijn breiraster over het hele shirt (heel subtiel).
    g.fillStyle = 'rgba(0,0,0,0.05)';
    for (let y = 0; y < 512; y += 3) g.fillRect(0, y, 512, 1);
    g.fillStyle = 'rgba(0,0,0,0.03)';
    for (let x = 0; x < 512; x += 3) g.fillRect(x, 0, 1, 512);

    // Bolletjes over het hele vlak (geïntegreerd, geen aparte repeat-texture).
    if (kind === 'polka') {
      g.fillStyle = '#e02020';
      for (let y = 0; y < 10; y++) {
        for (let x = 0; x < 10; x++) {
          g.beginPath();
          g.arc(x * 54 + 27 + (y % 2 ? 27 : 0), y * 54 + 27, 12, 0, Math.PI * 2);
          g.fill();
        }
      }
    }

    if (kind === 'rainbow') {
      RAINBOW.forEach((c, i) => { g.fillStyle = c; g.fillRect(0, 268 + i * 12, 512, 12); });
    }

    // Kraag op v≈0.72–0.78 (nét in de bovenkap) en onderzoom op v≈0.28.
    g.fillStyle = 'rgba(20,22,28,0.85)';
    g.fillRect(0, 112, 512, 30);
    g.fillRect(0, 358, 512, 18);

    // Ritslijn op de borst (u=0.25 → x=128) met trekkertje bij de kraag.
    g.fillStyle = 'rgba(20,22,28,0.45)';
    g.fillRect(126, 142, 4, 190);
    g.fillStyle = 'rgba(20,22,28,0.8)';
    g.fillRect(124, 146, 8, 11);

    // Drie rugzakjes (klassiek wielershirt) op de onderrug (u≈0.75 → x≈384).
    g.fillStyle = 'rgba(0,0,0,0.14)';
    g.fillRect(322, 300, 124, 52);
    g.strokeStyle = 'rgba(0,0,0,0.35)';
    g.lineWidth = 2.5;
    g.strokeRect(322, 300, 124, 52);
    g.beginPath();
    g.moveTo(363, 300); g.lineTo(363, 352);
    g.moveTo(405, 300); g.lineTo(405, 352);
    g.stroke();

    // Sponsortekst op de borst, binnen u=0.25±0.12 en v 0.30–0.68.
    g.textAlign = 'center';
    g.textBaseline = 'middle';
    g.fillStyle = LIGHT_PRINT.has(kind) ? '#ffffff' : '#14161c';
    g.font = '900 44px "Arial Black", Arial, sans-serif';
    g.fillText('FIETS!', 128, 218, 116);
    g.font = '700 19px Arial, sans-serif';
    g.fillText('TEAM TERRY', 128, 256, 112);

    // Wit dossard-vlak met rugnummer (u≈0.75 → x≈384).
    g.fillStyle = '#f7f7f2';
    g.fillRect(340, 172, 88, 100);
    g.strokeStyle = 'rgba(0,0,0,0.35)';
    g.lineWidth = 3;
    g.strokeRect(340, 172, 88, 100);
    g.fillStyle = '#111111';
    g.font = '900 64px "Arial Black", Arial, sans-serif';
    g.fillText(String(number), 384, 224, 74);
  });
}

// Trui voor de renner uit public/models/rider.glb (zie tools/bikes/build_rider.py):
// u rond de romp (0 = linkerzij, 0.25 = rug, 0.5 = rechterzij, 0.75 = borst),
// v = (h + 0.105) / 0.70 met h de hoogte boven de heupen (zitvlak → kraag).
// glTF-UV's met flipY = false: canvas-y = (1 - v) * hoogte. Rond de borst is
// één pixel breder dan hoog (omtrek ≈ 0.9 m op 1024 px tegen 0.70 m hoogte):
// tekst en bolletjes worden met factor SY verticaal uitgerekt.
const RJ = 1024;
const RJ_SY = 1.29;
const rjY = (h) => (1 - (h + 0.105) / 0.7) * RJ;

export function riderJerseyTexture(kind) {
  const t = makeTex(`rjersey4:${kind}`, RJ, RJ, (g) => {
    const dark = LIGHT_PRINT.has(kind) ? '#ffffff' : '#14161c';
    g.fillStyle = JERSEY_BASE[kind] ?? '#ffffff';
    g.fillRect(0, 0, RJ, RJ);
    // zijpanelen onder de armen, met platte naden
    g.fillStyle = JERSEY_SIDE[kind] ?? '#e0e0e0';
    for (const x of [0, 512, 1024]) g.fillRect(x - 44, rjY(0.3), 88, RJ);
    if (kind === 'polka') {
      g.fillStyle = '#e02020';
      for (let y = 0; y < 14; y++) {
        for (let x = 0; x < 13; x++) {
          g.beginPath();
          g.ellipse(x * 80 + (y % 2 ? 40 : 0), y * 78 + 20, 19, 19 * RJ_SY, 0, 0, Math.PI * 2);
          g.fill();
        }
      }
    }
    g.strokeStyle = 'rgba(0,0,0,0.22)';
    g.lineWidth = 2;
    for (const x of [44, 468, 556, 980]) {
      g.beginPath();
      g.moveTo(x, rjY(0.3));
      g.lineTo(x, RJ);
      g.stroke();
    }
    // regenboogbanden rondom borst en rug (onder de oksels, boven het rugnummer)
    const bands = kind === 'rainbow';
    if (bands) {
      RAINBOW.forEach((c, i) => {
        g.fillStyle = c;
        const y0 = rjY(0.37 - i * 0.022);
        g.fillRect(0, y0, RJ, rjY(0.37 - (i + 1) * 0.022) - y0 + 1);
      });
    }
    // kraag en rits-beleg op de borst (wereldkampioen: regenboogkraag)
    g.fillStyle = JERSEY_SIDE[kind] ?? '#e0e0e0';
    g.fillRect(0, 0, RJ, rjY(0.566));
    if (bands) {
      const k0 = rjY(0.566);
      RAINBOW.forEach((c, i) => { g.fillStyle = c; g.fillRect(0, (k0 * i) / 5, RJ, k0 / 5 + 1); });
    }
    g.fillStyle = 'rgba(0,0,0,0.25)';
    g.fillRect(0, rjY(0.566), RJ, 3);
    g.fillStyle = 'rgba(0,0,0,0.16)';
    g.fillRect(768 - 9, 0, 18, RJ);
    // borst: logo
    const text = (str, x, h, px, maxW, font = 'italic 900') => {
      g.save();
      g.translate(x, rjY(h));
      g.scale(1, RJ_SY);
      g.font = `${font} ${px}px "Arial Black", Arial, sans-serif`;
      g.fillText(str, 0, 0, maxW);
      g.restore();
    };
    g.textAlign = 'center';
    g.textBaseline = 'middle';
    g.fillStyle = dark;
    if (bands) {
      // logo boven de banden, links op de borst; rug: boven de banden
      text('FIETS!', 700, 0.43, 44, 150);
      text('FIETS!', 256, 0.425, 56, 230);
    } else {
      text('FIETS!', 768, 0.37, 62, 210);
      text('TEAM TERRY', 768, 0.325, 24, 190, '700');
      // rug: logo over de schouders
      text('FIETS!', 256, 0.4, 70, 260);
      text('TEAM TERRY', 256, 0.345, 26, 220, '700');
    }
    // drie rugzakken: bovenrand met elastiek, stiksels ertussen
    const py = rjY(0.128);
    g.fillStyle = 'rgba(0,0,0,0.1)';
    g.fillRect(112, py, 288, RJ - py);
    g.fillStyle = 'rgba(0,0,0,0.3)';
    g.fillRect(112, py, 288, 7);
    g.strokeStyle = 'rgba(0,0,0,0.32)';
    g.lineWidth = 2.5;
    g.beginPath();
    for (const x of [112, 208, 304, 400]) {
      g.moveTo(x, py);
      g.lineTo(x, RJ);
    }
    g.stroke();
  });
  t.flipY = false;
  return t;
}

// Mouwstof (raglan-schouderstuk + bovenarm; 1 UV-eenheid = 0.30 m × 0.20 m):
// truikleur, bolletjes bij de bergtrui. cuff: alleen voor de mouw zelf (v van
// zoom (canvas-onderkant) naar schouder over 0.20 m): regenboogboord vlak
// boven het elastiek (dat rider.js groen kleurt), niet op het schouderstuk.
export function sleeveTexture(kind, cuff = false) {
  const withCuff = cuff && kind === 'rainbow';
  const t = makeTex(`rsleeve2:${kind}:${withCuff}`, 256, 256, (g) => {
    g.fillStyle = JERSEY_BASE[kind] ?? '#ffffff';
    g.fillRect(0, 0, 256, 256);
    if (kind === 'polka') {
      g.fillStyle = '#e02020';
      // zelfde maat als op de romp: de mouw is 0.30 m rond en 0.20 m lang
      for (let y = 0; y < 5; y++) {
        for (let x = 0; x < 5; x++) {
          g.beginPath();
          g.ellipse(x * 64 + (y % 2 ? 32 : 0), y * 64 + 24, 14, 21, 0, 0, Math.PI * 2);
          g.fill();
        }
      }
    }
    if (withCuff) {
      // elastiek = onderste 3 cm (y > 218); daarboven geel, zwart, rood, blauw (elk 1 cm)
      RAINBOW.slice(0, 4).reverse().forEach((c, i) => {
        g.fillStyle = c;
        g.fillRect(0, 218 - (i + 1) * 12.8, 256, 13.3);
      });
    }
  });
  // het schouderstuk van de trui gebruikt deze textuur herhalend (UV's op ware grootte)
  t.wrapS = t.wrapT = THREE.RepeatWrapping;
  t.flipY = false;
  return t;
}

// Rugnummer: papier met het nummer, op de vier hoeken vastgespeld.
export function raceNumberTexture(number = 1) {
  const t = makeTex(`rnumber:${number}`, 256, 176, (g) => {
    g.fillStyle = '#f6f5ef';
    g.fillRect(0, 0, 256, 176);
    // lichte kreukels
    for (let i = 0; i < 5; i++) {
      const x = 30 + i * 47;
      const gr = g.createLinearGradient(x - 14, 0, x + 14, 0);
      gr.addColorStop(0, 'rgba(0,0,0,0)');
      gr.addColorStop(0.5, 'rgba(0,0,0,0.06)');
      gr.addColorStop(1, 'rgba(0,0,0,0)');
      g.fillStyle = gr;
      g.fillRect(x - 14, 0, 28, 176);
    }
    g.fillStyle = '#d81e1e';
    g.fillRect(0, 0, 256, 30);
    g.textAlign = 'center';
    g.textBaseline = 'middle';
    g.fillStyle = '#ffffff';
    g.font = 'italic 900 20px "Arial Black", Arial, sans-serif';
    g.fillText('RONDE VAN TERRY', 128, 16, 220);
    g.fillStyle = '#101114';
    g.font = '900 120px "Arial Black", Arial, sans-serif';
    g.fillText(String(number), 128, 108, 200);
    // veiligheidsspelden
    for (const [x, y] of [[14, 14], [242, 14], [14, 162], [242, 162]]) {
      g.strokeStyle = '#8d9096';
      g.lineWidth = 2.5;
      g.beginPath();
      g.moveTo(x - 7, y);
      g.lineTo(x + 7, y);
      g.stroke();
      g.fillStyle = '#c9ccd2';
      g.beginPath();
      g.arc(x + 7, y, 2.6, 0, Math.PI * 2);
      g.fill();
    }
  });
  t.flipY = false;
  return t;
}

// Broekspijp (u rond de dij: 0.25 = rechts, 0.75 = links van de renner, v van
// heup naar zoom): zwart lycra met paneelnaden en het teamlogo op de zijkant.
export function bibTexture() {
  const t = makeTex('rbib', 512, 512, (g) => {
    g.fillStyle = '#16171c';
    g.fillRect(0, 0, 512, 512);
    g.strokeStyle = 'rgba(255,255,255,0.09)';
    g.lineWidth = 2;
    for (const x of [58, 198, 314, 454]) {
      g.beginPath();
      g.moveTo(x, 0);
      g.lineTo(x, 512);
      g.stroke();
    }
    g.fillStyle = '#f2f2f2';
    g.textAlign = 'center';
    g.textBaseline = 'middle';
    g.font = 'italic 900 50px "Arial Black", Arial, sans-serif';
    // leesrichting van heup naar knie op het rechterbeen (u = 0.25) en van
    // knie naar heup op het linker: op het vooruit wijzende dijbeen staat
    // de tekst dan aan beide kanten rechtop.
    for (const [x, rot] of [[128, 1], [384, -1]]) {
      g.save();
      g.translate(x, 290);
      g.rotate(rot * Math.PI / 2);
      g.scale(1.65, 1);
      g.fillText('FIETS!', 0, 0, 150);
      g.restore();
    }
  });
  t.flipY = false;
  return t;
}

// Hoge koerssok (u rond de kuit, v van boord naar enkel): fijne ribbels,
// twee accentstreepjes onder de boord.
export function riderSockTexture(accentHex, stripes = null) {
  const acc = css(accentHex);
  const t = makeTex(`rsock:${acc}:${stripes ?? ''}`, 256, 256, (g) => {
    g.fillStyle = '#f3f3f1';
    g.fillRect(0, 0, 256, 256);
    g.fillStyle = 'rgba(0,0,0,0.085)';
    for (let x = 0; x < 256; x += 4) g.fillRect(x, 0, 1.5, 256);
    if (stripes) {
      stripes.forEach((c, i) => { g.fillStyle = c; g.fillRect(0, 40 + i * 6, 256, 6); });
    } else {
      g.fillStyle = acc;
      g.fillRect(0, 44, 256, 7);
      g.fillRect(0, 57, 256, 4);
    }
    g.fillStyle = 'rgba(0,0,0,0.05)';
    g.fillRect(0, 226, 256, 30);
  });
  t.flipY = false;
  return t;
}

// Fijne breistructuur als tegelende normal map (lycra, sokken). repX/repY =
// aantal herhalingen over de UV's van het materiaal.
export function fabricNormalTexture(repX, repY) {
  const key = `fabricN:${repX}:${repY}`;
  let t = cache.get(key);
  if (t) return t;
  const n = 32;
  const c = document.createElement('canvas');
  c.width = c.height = n;
  const g = c.getContext('2d');
  const img = g.createImageData(n, n);
  const hgt = (x, y) => {
    // breisel: steken in kolommen van 4 px, per kolom een halve steek verschoven
    const col = Math.floor(x / 4);
    const u = ((x % 4) + 0.5) / 4, v = (((y + (col % 2) * 2) % 4) + 0.5) / 4;
    return 0.5 * Math.sin(u * Math.PI) * (0.5 + 0.5 * Math.sin(v * Math.PI));
  };
  for (let y = 0; y < n; y++) {
    for (let x = 0; x < n; x++) {
      const dx = hgt((x + 1) % n, y) - hgt((x + n - 1) % n, y);
      const dy = hgt(x, (y + 1) % n) - hgt(x, (y + n - 1) % n);
      const l = Math.hypot(dx, dy, 1);
      const i = (y * n + x) * 4;
      img.data[i] = (-dx / l * 0.5 + 0.5) * 255;
      img.data[i + 1] = (-dy / l * 0.5 + 0.5) * 255;
      img.data[i + 2] = (1 / l * 0.5 + 0.5) * 255;
      img.data[i + 3] = 255;
    }
  }
  g.putImageData(img, 0, 0);
  t = new THREE.CanvasTexture(c);
  t.colorSpace = THREE.NoColorSpace;
  t.wrapS = t.wrapT = THREE.RepeatWrapping;
  t.repeat.set(repX, repY);
  t.anisotropy = 4;
  t.userData.shared = true;
  cache.set(key, t);
  return t;
}

// Gezicht op equirect-bol (u=0.25 kijkt +z → x=64). De features staan iets
// onder de evenaar zodat ze onder de helmrand uitkomen.
export function faceTexture(skinHex) {
  const skin = css(skinHex);
  return makeTex(`face:${skin}`, 256, 256, (g) => {
    g.fillStyle = skin;
    g.fillRect(0, 0, 256, 256);

    // Haarlijn in de nek (achterkant, u=0.75 → x=192), piept onder de helm uit.
    g.fillStyle = 'rgba(47,32,19,0.9)';
    g.beginPath();
    g.ellipse(192, 148, 70, 38, 0, 0, Math.PI * 2);
    g.fill();

    // Zachte schaduw richting hals/kin.
    const sh = g.createLinearGradient(0, 190, 0, 256);
    sh.addColorStop(0, 'rgba(0,0,0,0)');
    sh.addColorStop(1, 'rgba(0,0,0,0.22)');
    g.fillStyle = sh;
    g.fillRect(0, 190, 256, 66);

    for (const s of [-1, 1]) {
      const ex = 64 + 16 * s;
      // Oogwit + pupil + glimlichtje.
      g.fillStyle = '#ffffff';
      g.beginPath();
      g.ellipse(ex, 142, 7, 9, 0, 0, Math.PI * 2);
      g.fill();
      g.fillStyle = '#1d1207';
      g.beginPath();
      g.arc(ex, 144, 3.6, 0, Math.PI * 2);
      g.fill();
      g.fillStyle = '#ffffff';
      g.beginPath();
      g.arc(ex - 1.5, 140.5, 1.4, 0, Math.PI * 2);
      g.fill();
      // Wenkbrauw.
      g.strokeStyle = 'rgba(40,24,8,0.9)';
      g.lineWidth = 3;
      g.lineCap = 'round';
      g.beginPath();
      g.arc(ex, 136, 8, Math.PI * 1.15, Math.PI * 1.85);
      g.stroke();
    }

    // Mond.
    g.strokeStyle = '#79352b';
    g.lineWidth = 3.5;
    g.beginPath();
    g.arc(64, 166, 9, Math.PI * 0.15, Math.PI * 0.85);
    g.stroke();

    // Blosjes.
    g.fillStyle = 'rgba(226,104,84,0.25)';
    for (const s of [-1, 1]) {
      g.beginPath();
      g.arc(64 + 26 * s, 158, 7, 0, Math.PI * 2);
      g.fill();
    }
  });
}

// Helm: basiskleur, spec-gradient op de kruin, racing-stripes op voor- en
// achtermeridiaan en langwerpige ventilatiegaten (canvas-verticaal = van
// voor naar achter over de helm).
export function helmetTexture(colorHex) {
  const col = css(colorHex);
  const light = luminance(colorHex) > 0.55;
  return makeTex(`helmet:${col}`, 256, 256, (g) => {
    g.fillStyle = col;
    g.fillRect(0, 0, 256, 256);

    const grad = g.createLinearGradient(0, 0, 0, 140);
    grad.addColorStop(0, 'rgba(255,255,255,0.30)');
    grad.addColorStop(1, 'rgba(255,255,255,0)');
    g.fillStyle = grad;
    g.fillRect(0, 0, 256, 140);

    g.fillStyle = light ? '#e02020' : 'rgba(255,255,255,0.85)';
    g.fillRect(60, 0, 8, 256);
    g.fillRect(188, 0, 8, 256);
    // Dunne pinstripes naast de hoofdstrepen.
    g.fillStyle = light ? 'rgba(224,32,32,0.5)' : 'rgba(255,255,255,0.45)';
    g.fillRect(52, 0, 3, 256);
    g.fillRect(73, 0, 3, 256);
    g.fillRect(180, 0, 3, 256);
    g.fillRect(201, 0, 3, 256);

    // Schaduw naar de helmrand toe geeft de bol meer volume.
    const bot = g.createLinearGradient(0, 190, 0, 256);
    bot.addColorStop(0, 'rgba(0,0,0,0)');
    bot.addColorStop(1, 'rgba(0,0,0,0.25)');
    g.fillStyle = bot;
    g.fillRect(0, 190, 256, 66);

    g.fillStyle = 'rgba(12,13,16,0.88)';
    const vents = [
      [34, 96], [54, 78], [74, 78], [94, 96], [44, 136], [84, 136], // voor
      [162, 96], [182, 80], [202, 80], [222, 96],                   // achter
    ];
    for (const [x, y] of vents) {
      g.beginPath();
      g.ellipse(x, y, 6, 20, 0, 0, Math.PI * 2);
      g.fill();
    }
  });
}

// Band-loopvlak voor de torus (u = om het wiel, herhaalt 30×; v = om de
// banddoorsnede: v≈0/1 = midden loopvlak, v≈0.25/0.75 = zijwanden).
export function tireTexture(type) {
  const mtb = type === 'mtb';
  return makeTex(`tire:${type}`, 128, 128, (g) => {
    g.fillStyle = mtb ? '#1c1d20' : '#232326';
    g.fillRect(0, 0, 128, 128);

    // Zijwandstroken + gumwall-lijntjes.
    g.fillStyle = mtb ? '#2b2d31' : '#3c3e42';
    g.fillRect(0, 24, 128, 16);
    g.fillRect(0, 88, 128, 16);
    g.fillStyle = 'rgba(150,116,82,0.55)';
    g.fillRect(0, 40, 128, 3);
    g.fillRect(0, 85, 128, 3);

    if (mtb) {
      // Versprongen noppenblokjes met licht randje op het loopvlak.
      for (const [y, off] of [[2, 0], [15, 16], [113, 16], [126, 0]]) {
        for (let x = 0; x < 128; x += 32) {
          g.fillStyle = '#2e3034';
          g.fillRect(x + off, y - 5, 14, 10);
          g.fillStyle = '#45484e';
          g.fillRect(x + off, y - 5, 14, 2.5);
        }
      }
    } else {
      // Fijn diagonaal file-profiel op de slick.
      g.strokeStyle = 'rgba(255,255,255,0.15)';
      g.lineWidth = 1.5;
      for (let x = -16; x < 136; x += 8) {
        g.beginPath();
        g.moveTo(x, 0);
        g.lineTo(x + 16, 18);
        g.stroke();
        g.beginPath();
        g.moveTo(x, 128);
        g.lineTo(x + 16, 110);
        g.stroke();
      }
    }
  }, 30);
}

// Transparante tekst-decal voor de open cilinder-shells op de framebuizen.
// Tekst wordt 90° gedraaid getekend zodat hij langs de buis-as (v) loopt.
// flip=false: rotate(-π/2), leest van a naar b — voor de linkerkant.
// flip=true:  rotate(+π/2), leest van b naar a — voor de rechterkant.
// (Op de buitenkant van een cilinder spiegelt een texture nooit; alleen de
// leesrichting/glyf-oriëntatie verschilt per kant, vandaar twee varianten.)
export function frameDecalTexture(text, light, flip = false) {
  return makeTex(`decal:${text}:${light ? 1 : 0}:${flip ? 1 : 0}`, 256, 128, (g) => {
    g.clearRect(0, 0, 256, 128);
    g.translate(128, 64);
    g.rotate(flip ? Math.PI / 2 : -Math.PI / 2);
    g.textAlign = 'center';
    g.textBaseline = 'middle';
    // Groot font = glyf-hoogte om de buis; leesrichting wordt anamorf
    // gecomprimeerd tot een gestrekt "bike-brand" lettertype dat past.
    g.font = 'italic 900 110px "Arial Black", Arial, sans-serif';
    const w = g.measureText(text).width || 1;
    g.scale(Math.min(118 / w, 0.18), 1);
    g.lineJoin = 'round';
    g.lineWidth = 10;
    g.strokeStyle = light ? '#ffffff' : '#14161c';
    g.fillStyle = light ? '#14161c' : '#ffffff';
    g.strokeText(text, 0, 0);
    g.fillText(text, 0, 0);
  });
}

// Remschijf voor de cilinder-caps (cap-UV is planair-circulair).
export function discTexture() {
  return makeTex('disc', 128, 128, (g) => {
    const grad = g.createRadialGradient(64, 64, 8, 64, 64, 64);
    grad.addColorStop(0, '#7d838c');
    grad.addColorStop(0.75, '#a7adb6');
    grad.addColorStop(1, '#5d626a');
    g.fillStyle = grad;
    g.fillRect(0, 0, 128, 128);

    // 8 radiaal-sleuven in de spider.
    g.strokeStyle = 'rgba(28,30,34,0.75)';
    g.lineWidth = 4;
    g.lineCap = 'round';
    for (let i = 0; i < 8; i++) {
      const a = (i / 8) * Math.PI * 2;
      g.beginPath();
      g.moveTo(64 + Math.cos(a) * 22, 64 + Math.sin(a) * 22);
      g.lineTo(64 + Math.cos(a + 0.5) * 38, 64 + Math.sin(a + 0.5) * 38);
      g.stroke();
    }
    // Ring van 12 koelgaatjes in het remvlak.
    g.fillStyle = 'rgba(24,26,30,0.9)';
    for (let i = 0; i < 12; i++) {
      const a = (i / 12) * Math.PI * 2;
      g.beginPath();
      g.arc(64 + Math.cos(a) * 46, 64 + Math.sin(a) * 46, 4, 0, Math.PI * 2);
      g.fill();
    }
    // Naaf.
    g.fillStyle = '#4a4e55';
    g.beginPath();
    g.arc(64, 64, 14, 0, Math.PI * 2);
    g.fill();
  });
}

// Witte sok met twee accentstrepen; wikkelt één keer om het sok-cilindertje.
export function sockTexture(accentHex) {
  const acc = css(accentHex);
  return makeTex(`sock:${acc}`, 64, 64, (g) => {
    g.fillStyle = '#f4f4f4';
    g.fillRect(0, 0, 64, 64);
    g.fillStyle = acc;
    g.fillRect(0, 18, 64, 8);
    g.fillRect(0, 34, 64, 8);
  });
}
