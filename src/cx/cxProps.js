// Veldrit-decor (procedureel): foodtrailers, opblaasfiguur, LED-boog voor
// start/finish, materiaalpost-tent, beachvlag, fietsenrek en hogedrukspuit.
// Conventies: y omhoog, meters, object staat op y=0 rond zijn oorsprong, de
// "voorkant" (kant van parcours/publiek) wijst naar +z. Alleen fictieve merken.
// Elke aanroep maakt eigen materialen/geometrie/texturen (disposeObject ruimt
// ze op); er wordt niets gecachet, dus disposeCxPropsCache is een no-op.
import * as THREE from 'three';
import { mergeGeometries } from 'three/addons/utils/BufferGeometryUtils.js';

const FONT = 'Arial Black, Arial, sans-serif';

// ---------------------------------------------------------------- helpers

function canvasTex(w, h, draw, { aniso = 4 } = {}) {
  const c = document.createElement('canvas');
  c.width = w;
  c.height = h;
  const g = c.getContext('2d');
  draw(g, w, h);
  const t = new THREE.CanvasTexture(c);
  t.colorSpace = THREE.SRGBColorSpace;
  t.anisotropy = aniso;
  return t;
}

// Tekst die in maxW past (lettergrootte schaalt mee omlaag).
function fitText(g, text, x, y, size, maxW, font = FONT) {
  g.font = `bold ${size}px ${font}`;
  const tw = g.measureText(text).width;
  if (tw > maxW) g.font = `bold ${Math.floor((size * maxW) / tw)}px ${font}`;
  g.fillText(text, x, y);
}

function std(color, o = {}) {
  return new THREE.MeshStandardMaterial({ color, roughness: 0.7, metalness: 0, ...o });
}

// Verzamelt geometrie per materiaal en voegt ze samen tot 1 mesh per materiaal.
function builder() {
  const map = new Map();
  const m4 = new THREE.Matrix4();
  const q = new THREE.Quaternion();
  const e = new THREE.Euler();
  const add = (mat, geo, x = 0, y = 0, z = 0, rx = 0, ry = 0, rz = 0, sx = 1, sy = 1, sz = 1) => {
    e.set(rx, ry, rz);
    q.setFromEuler(e);
    m4.compose(new THREE.Vector3(x, y, z), q, new THREE.Vector3(sx, sy, sz));
    geo.applyMatrix4(m4);
    if (!map.has(mat)) map.set(mat, []);
    map.get(mat).push(geo);
  };
  return {
    add,
    box(mat, w, h, d, x, y, z, rx, ry, rz) {
      add(mat, new THREE.BoxGeometry(w, h, d), x, y, z, rx, ry, rz);
    },
    // cilinder (as langs y), rt/rb straal boven/onder
    cyl(mat, rt, rb, h, x, y, z, rx, ry, rz, seg = 10) {
      add(mat, new THREE.CylinderGeometry(rt, rb, h, seg), x, y, z, rx, ry, rz);
    },
    sph(mat, r, x, y, z, sx = 1, sy = 1, sz = 1, seg = 10) {
      add(mat, new THREE.SphereGeometry(r, seg, seg - 2), x, y, z, 0, 0, 0, sx, sy, sz);
    },
    // balk tussen twee punten (dunne poot/buis)
    rod(mat, a, b, r, seg = 6) {
      const d = new THREE.Vector3().subVectors(b, a);
      const len = d.length();
      const quat = new THREE.Quaternion().setFromUnitVectors(new THREE.Vector3(0, 1, 0), d.normalize());
      const eu = new THREE.Euler().setFromQuaternion(quat);
      add(mat, new THREE.CylinderGeometry(r, r, len, seg), (a.x + b.x) / 2, (a.y + b.y) / 2, (a.z + b.z) / 2, eu.x, eu.y, eu.z);
    },
    flush(group, { shadow = true } = {}) {
      for (const [mat, geos] of map) {
        const merged = geos.length === 1 ? geos[0] : mergeGeometries(geos, false);
        const mesh = new THREE.Mesh(merged, mat);
        mesh.castShadow = shadow;
        mesh.receiveShadow = true;
        group.add(mesh);
        if (geos.length > 1) geos.forEach((g) => g.dispose());
      }
    },
  };
}

function mesh(geo, mat, x = 0, y = 0, z = 0, { cast = true } = {}) {
  const m = new THREE.Mesh(geo, mat);
  m.position.set(x, y, z);
  m.castShadow = cast;
  m.receiveShadow = true;
  return m;
}

// ------------------------------------------------------------ foodtrailers

const TRAILERS = {
  frituur: { body: '#f2c01e', accent: '#d6202a', dark: '#7a1015', title: 'FRITUUR JOS', sub: 'VERSE FRIETEN · BICKY · KROKET' },
  burger: { body: '#1c2a52', accent: '#d6202a', dark: '#0e1530', title: 'BURGER BAZ', sub: 'SMASH BURGERS · SINDS 2012' },
  bar: { body: '#c4161f', accent: '#ffd23a', dark: '#6d0b11', title: 'BAR DE KUIL', sub: 'BIER · GLUHWEIN · WARME CHOCO' },
  wafels: { body: '#f1e3c4', accent: '#1d9aa8', dark: '#0f5f69', title: 'WAFELS & KOFFIE', sub: 'LUIKSE WAFEL · KOFFIE · CHOCO' },
};

const MENUS = {
  frituur: [['Klein pakje', '3,50'], ['Groot pakje', '4,50'], ['Bicky', '4,00'], ['Kroket', '3,00'], ['Mayo / curry', '0,50']],
  burger: [['Baz burger', '8,50'], ['Dubbel baz', '11,00'], ['Kipburger', '8,00'], ['Frietjes', '3,50'], ['Milkshake', '5,00']],
  bar: [['Pils', '3,00'], ['Tripel', '4,50'], ['Glühwein', '4,00'], ['Warme choco', '3,00'], ['Cola-achtig', '2,50']],
  wafels: [['Luikse wafel', '3,00'], ['Brusselse', '4,00'], ['Koffie', '2,50'], ['Choco warm', '3,00'], ['Slagroom', '0,50']],
};

function drawIcon(g, kind, cx, cy, s) {
  g.save();
  g.translate(cx, cy);
  if (kind === 'frituur') {
    g.fillStyle = '#ffd84a';
    for (let i = -3; i <= 3; i++) {
      g.save();
      g.rotate(i * 0.12);
      g.fillRect(-s * 0.05 + i * s * 0.1, -s * 0.5, s * 0.1, s * 0.6);
      g.restore();
    }
    g.fillStyle = '#d6202a';
    g.beginPath();
    g.moveTo(-s * 0.4, -s * 0.05);
    g.lineTo(s * 0.4, -s * 0.05);
    g.lineTo(s * 0.28, s * 0.5);
    g.lineTo(-s * 0.28, s * 0.5);
    g.fill();
    g.fillStyle = '#fff';
    g.font = `bold ${s * 0.22}px ${FONT}`;
    g.textAlign = 'center';
    g.fillText('JOS', 0, s * 0.3);
  } else if (kind === 'burger') {
    const layer = (y, h, c, r) => {
      g.fillStyle = c;
      g.beginPath();
      g.roundRect(-s * 0.45, y, s * 0.9, h, r);
      g.fill();
    };
    layer(-s * 0.45, s * 0.28, '#e0902c', s * 0.14);
    layer(-s * 0.15, s * 0.08, '#6fbf3a', s * 0.04);
    layer(-s * 0.07, s * 0.1, '#ffd23a', s * 0.03);
    layer(0.03 * s, s * 0.16, '#5a2a14', s * 0.06);
    layer(s * 0.2, s * 0.22, '#e0902c', s * 0.1);
  } else if (kind === 'bar') {
    g.fillStyle = '#f2b61f';
    g.beginPath();
    g.roundRect(-s * 0.3, -s * 0.4, s * 0.6, s * 0.85, s * 0.05);
    g.fill();
    g.fillStyle = '#fff';
    for (let i = -2; i <= 2; i++) {
      g.beginPath();
      g.arc(i * s * 0.12, -s * 0.42, s * 0.12, 0, Math.PI * 2);
      g.fill();
    }
    g.strokeStyle = '#f2b61f';
    g.lineWidth = s * 0.08;
    g.beginPath();
    g.arc(s * 0.35, 0, s * 0.2, -Math.PI / 2, Math.PI / 2);
    g.stroke();
  } else {
    g.fillStyle = '#d9a14a';
    g.beginPath();
    g.ellipse(0, 0, s * 0.5, s * 0.4, 0, 0, Math.PI * 2);
    g.fill();
    g.strokeStyle = '#a8742a';
    g.lineWidth = s * 0.03;
    for (let i = -3; i <= 3; i++) {
      g.beginPath();
      g.moveTo(i * s * 0.14, -s * 0.38);
      g.lineTo(i * s * 0.14, s * 0.38);
      g.moveTo(-s * 0.48, i * s * 0.11);
      g.lineTo(s * 0.48, i * s * 0.11);
      g.stroke();
    }
    g.fillStyle = '#d6202a';
    g.beginPath();
    g.arc(s * 0.1, -s * 0.05, s * 0.13, 0, Math.PI * 2);
    g.fill();
  }
  g.restore();
}

// Voor-/achterwand 6 x 2.3 m. hatch = [x0,x1,y0,y1] (in canvas-px) wordt uitgesneden.
function drawWall(g, w, h, cfg, kind, hatch) {
  g.fillStyle = cfg.body;
  g.fillRect(0, 0, w, h);
  if (kind === 'burger') {
    // sterren-en-strepen-achtig: strepen onderaan, blauw vlak met sterren links
    for (let i = 0; i < 8; i++) {
      g.fillStyle = i % 2 ? '#f4f4f4' : '#d6202a';
      g.fillRect(0, h * 0.55 + (i * h * 0.45) / 8, w, h * 0.45 / 8 + 1);
    }
    g.fillStyle = '#1c2a52';
    g.fillRect(0, h * 0.55, w * 0.24, h * 0.45);
    g.fillStyle = '#fff';
    for (let r = 0; r < 4; r++) {
      for (let c = 0; c < 7; c++) {
        g.beginPath();
        g.arc(w * 0.02 + c * w * 0.033 + (r % 2) * w * 0.016, h * 0.6 + r * h * 0.1, 7, 0, Math.PI * 2);
        g.fill();
      }
    }
  } else if (kind === 'frituur') {
    g.fillStyle = cfg.accent;
    for (let i = 0; i < 12; i++) g.fillRect(i * (w / 6), h * 0.78, w / 12, h * 0.22);
  } else if (kind === 'bar') {
    g.fillStyle = cfg.dark;
    g.fillRect(0, h * 0.82, w, h * 0.18);
    g.fillStyle = cfg.accent;
    g.fillRect(0, h * 0.8, w, h * 0.025);
  } else {
    g.fillStyle = cfg.accent;
    g.fillRect(0, 0, w, h * 0.04);
    g.fillRect(0, h * 0.9, w, h * 0.1);
  }
  // titelband bovenaan
  g.fillStyle = kind === 'wafels' ? cfg.dark : cfg.accent;
  if (kind === 'frituur') g.fillStyle = cfg.accent;
  g.fillRect(0, h * 0.06, w, h * 0.27);
  g.textAlign = 'center';
  g.textBaseline = 'middle';
  g.fillStyle = kind === 'bar' ? '#ffe9a0' : '#fff';
  fitText(g, cfg.title, w / 2, h * 0.2, h * 0.2, w * 0.7);
  g.fillStyle = cfg.dark;
  g.fillStyle = kind === 'burger' || kind === 'bar' ? '#ffffffcc' : cfg.dark;
  g.fillRect(0, h * 0.33, w, 0);
  fitText(g, cfg.sub, w / 2, h * 0.395, h * 0.065, w * 0.6);
  drawIcon(g, kind, w * 0.1, h * 0.3, h * 0.2);
  drawIcon(g, kind, w * 0.9, h * 0.3, h * 0.2);
  if (hatch) {
    const [x0, x1, y0, y1] = hatch;
    g.clearRect(x0, y0, x1 - x0, y1 - y0);
  }
}

function drawEnd(g, w, h, cfg, kind) {
  g.fillStyle = cfg.body;
  g.fillRect(0, 0, w, h);
  g.fillStyle = cfg.accent;
  g.fillRect(0, h * 0.78, w, h * 0.22);
  g.fillRect(0, 0, w, h * 0.06);
  g.textAlign = 'center';
  g.textBaseline = 'middle';
  drawIcon(g, kind, w / 2, h * 0.34, h * 0.42);
  g.fillStyle = kind === 'wafels' ? cfg.dark : kind === 'frituur' ? cfg.dark : '#fff';
  fitText(g, cfg.title, w / 2, h * 0.67, h * 0.1, w * 0.86);
}

function drawInterior(g, w, h) {
  const gr = g.createLinearGradient(0, 0, 0, h);
  gr.addColorStop(0, '#fff2c8');
  gr.addColorStop(1, '#8a6a3a');
  g.fillStyle = gr;
  g.fillRect(0, 0, w, h);
  g.fillStyle = '#5a4a38';
  g.fillRect(0, h * 0.32, w, h * 0.05);
  g.fillStyle = '#c9ccd0';
  for (let i = 0; i < 6; i++) g.fillRect(w * (0.06 + i * 0.16), h * 0.5, w * 0.1, h * 0.42);
  g.fillStyle = '#e8c35a';
  for (let i = 0; i < 9; i++) g.fillRect(w * (0.05 + i * 0.105), h * 0.1, w * 0.04, h * 0.2);
}

export function makeFoodTrailer(kind = 'frituur') {
  const cfg = TRAILERS[kind] || TRAILERS.frituur;
  if (!TRAILERS[kind]) kind = 'frituur';
  const group = new THREE.Group();
  group.name = `cx-trailer-${kind}`;
  const W = 6, D = 2.5, Y0 = 0.5, Y1 = 2.8, H = Y1 - Y0;
  const hx0 = -0.9, hx1 = 2.1, hy0 = 1.15, hy1 = 2.2; // opening in de voorwand

  const bodyMat = std(cfg.body, { roughness: 0.5 });
  const trimMat = std(cfg.dark, { roughness: 0.6 });
  const metal = std('#8c9298', { metalness: 0.7, roughness: 0.4 });
  const rubber = std('#1a1a1a', { roughness: 0.9 });
  const bulbMat = new THREE.MeshStandardMaterial({ color: '#fff3c4', emissive: '#ffd27a', emissiveIntensity: 2.2 });
  const b = builder();

  // romp: massieve achterkant + voorwand in stukken rond de luikopening
  b.box(bodyMat, W, H, D - 0.2, 0, (Y0 + Y1) / 2, -0.1);
  const fz = D / 2 - 0.1; // midden voorwand
  b.box(bodyMat, hx0 + W / 2, H, 0.2, (-W / 2 + hx0) / 2, (Y0 + Y1) / 2, fz);
  b.box(bodyMat, W / 2 - hx1, H, 0.2, (hx1 + W / 2) / 2, (Y0 + Y1) / 2, fz);
  b.box(bodyMat, hx1 - hx0, hy0 - Y0, 0.2, (hx0 + hx1) / 2, (Y0 + hy0) / 2, fz);
  b.box(bodyMat, hx1 - hx0, Y1 - hy1, 0.2, (hx0 + hx1) / 2, (hy1 + Y1) / 2, fz);
  // dak, airco, schoorsteen
  b.box(trimMat, W + 0.1, 0.1, D + 0.1, 0, Y1 + 0.05, 0);
  b.box(metal, 0.9, 0.3, 0.7, -1.8, Y1 + 0.25, -0.4);
  if (kind === 'frituur') b.cyl(metal, 0.12, 0.12, 0.8, 1.6, Y1 + 0.5, -0.5);
  // onderstel, wielen, steunpoten, dissel
  b.box(trimMat, W - 0.4, 0.12, D - 0.4, 0, Y0 - 0.06, 0);
  for (const sx of [-1, 1]) {
    for (const sz of [-1, 1]) {
      b.cyl(rubber, 0.36, 0.36, 0.26, sx * 1.9, 0.36, sz * 1.0, Math.PI / 2, 0, 0, 14);
      b.cyl(metal, 0.18, 0.18, 0.3, sx * 1.9, 0.36, sz * 1.0, Math.PI / 2, 0, 0, 8);
    }
  }
  for (const sx of [-1, 1]) for (const sz of [-1, 1]) {
    b.box(metal, 0.06, 0.5, 0.06, sx * (W / 2 - 0.15), 0.25, sz * (D / 2 - 0.1));
    b.box(metal, 0.25, 0.04, 0.25, sx * (W / 2 - 0.15), 0.02, sz * (D / 2 - 0.1));
  }
  b.box(metal, 1.3, 0.08, 0.1, -W / 2 - 0.65, 0.55, 0);
  b.box(trimMat, 0.14, 0.14, 0.14, -W / 2 - 1.3, 0.55, 0);

  // balie, flapsteunen, lampjes
  b.box(metal, hx1 - hx0 + 0.3, 0.06, 0.5, (hx0 + hx1) / 2, hy0, D / 2 + 0.15);
  const flapLen = 1.1, ang = 42 * Math.PI / 180;
  const edgeZ = D / 2 + flapLen * Math.cos(ang);
  const edgeY = hy1 + 0.1 + flapLen * Math.sin(ang);
  for (const px of [hx0 - 0.1, hx1 + 0.1]) b.rod(metal, new THREE.Vector3(px, 0, edgeZ - 0.05), new THREE.Vector3(px, edgeY, edgeZ - 0.05), 0.025);
  const nb = 9;
  for (let i = 0; i < nb; i++) {
    const x = hx0 - 0.1 + ((hx1 - hx0 + 0.2) * i) / (nb - 1);
    b.sph(bulbMat, 0.055, x, edgeY - 0.1, edgeZ - 0.05, 1, 1, 1, 8);
  }
  b.rod(metal, new THREE.Vector3(hx0 - 0.1, edgeY - 0.1, edgeZ - 0.05), new THREE.Vector3(hx1 + 0.1, edgeY - 0.1, edgeZ - 0.05), 0.01, 4);
  b.flush(group);

  // klep (luifel) met strepen, schuin omhoog
  const awnTex = canvasTex(256, 64, (g, w, h) => {
    const n = 8;
    for (let i = 0; i < n; i++) {
      g.fillStyle = i % 2 ? '#ffffff' : cfg.accent;
      g.fillRect((i * w) / n, 0, w / n, h);
    }
  });
  awnTex.wrapS = THREE.RepeatWrapping;
  const flap = mesh(new THREE.BoxGeometry(hx1 - hx0 + 0.5, 0.05, flapLen), std('#ffffff', { map: awnTex, roughness: 0.8 }), (hx0 + hx1) / 2, hy1 + 0.1 + (flapLen / 2) * Math.sin(ang), D / 2 + (flapLen / 2) * Math.cos(ang));
  flap.rotation.x = -ang;
  group.add(flap);

  // wanden met graphics (alpha-gat op de luikopening)
  const fw = 2048, fh = Math.round((2048 * H) / W);
  const hatchPx = [((hx0 + W / 2) / W) * fw, ((hx1 + W / 2) / W) * fw, ((Y1 - hy1) / H) * fh, ((Y1 - hy0) / H) * fh];
  const frontTex = canvasTex(fw, fh, (g, w, h) => drawWall(g, w, h, cfg, kind, hatchPx), { aniso: 8 });
  const backTex = canvasTex(fw, fh, (g, w, h) => drawWall(g, w, h, cfg, kind, null), { aniso: 8 });
  const endTex = canvasTex(512, Math.round((512 * H) / D), (g, w, h) => drawEnd(g, w, h, cfg, kind));
  const front = mesh(new THREE.PlaneGeometry(W, H), new THREE.MeshStandardMaterial({ map: frontTex, alphaTest: 0.5, roughness: 0.5 }), 0, (Y0 + Y1) / 2, D / 2 + 0.003, { cast: false });
  group.add(front);
  const back = mesh(new THREE.PlaneGeometry(W, H), new THREE.MeshStandardMaterial({ map: backTex, roughness: 0.5 }), 0, (Y0 + Y1) / 2, -D / 2 - 0.003, { cast: false });
  back.rotation.y = Math.PI;
  group.add(back);
  for (const s of [-1, 1]) {
    const e = mesh(new THREE.PlaneGeometry(D, H), new THREE.MeshStandardMaterial({ map: endTex, roughness: 0.5 }), s * (W / 2 + 0.003), (Y0 + Y1) / 2, 0, { cast: false });
    e.rotation.y = s * Math.PI / 2;
    group.add(e);
  }
  // warm verlicht interieur achter het luik
  const inTex = canvasTex(256, 128, drawInterior);
  const interior = mesh(new THREE.PlaneGeometry(hx1 - hx0, hy1 - hy0), new THREE.MeshStandardMaterial({ map: inTex, emissiveMap: inTex, emissive: '#ffffff', emissiveIntensity: 0.7 }), (hx0 + hx1) / 2, (hy0 + hy1) / 2, D / 2 - 0.19, { cast: false });
  group.add(interior);

  // menubord (A-frame) naast het luik
  const menu = MENUS[kind];
  const menuTex = canvasTex(256, 384, (g, w, h) => {
    g.fillStyle = '#23282a';
    g.fillRect(0, 0, w, h);
    g.strokeStyle = cfg.accent;
    g.lineWidth = 8;
    g.strokeRect(6, 6, w - 12, h - 12);
    g.fillStyle = '#fff';
    g.textBaseline = 'middle';
    g.textAlign = 'center';
    fitText(g, 'MENU', w / 2, 50, 44, w * 0.7);
    g.font = `bold 24px ${FONT}`;
    menu.forEach(([n, p], i) => {
      const y = 110 + i * 48;
      g.textAlign = 'left';
      g.fillStyle = '#fff';
      fitText(g, n, 16, y, 22, 150);
      g.textAlign = 'right';
      g.fillStyle = '#ffd23a';
      g.font = `bold 20px ${FONT}`;
      g.fillText(p, w - 18, y);
    });
  });
  const board = mesh(new THREE.BoxGeometry(0.8, 1.15, 0.04), std('#ffffff', { map: menuTex }), -2.1, 0.62, D / 2 + 0.9);
  board.rotation.x = -0.12;
  group.add(board);
  const legs = builder();
  legs.box(metal, 0.04, 1.0, 0.04, -2.1 - 0.3, 0.5, D / 2 + 1.0, 0.15, 0, 0);
  legs.box(metal, 0.04, 1.0, 0.04, -2.1 + 0.3, 0.5, D / 2 + 1.0, 0.15, 0, 0);
  legs.flush(group);

  group.userData.size = { w: W + 1.3, d: D + 1.4, h: 3.2 };
  return group;
}

// --------------------------------------------------------- opblaasfiguur

export function makeInflatable(kind = 'fles') {
  const group = new THREE.Group();
  group.name = `cx-inflatable-${kind}`;
  const green = new THREE.MeshPhysicalMaterial({ color: '#2fb23f', roughness: 0.35, clearcoat: 0.6, clearcoatRoughness: 0.25 });
  const capMat = new THREE.MeshPhysicalMaterial({ color: '#e8262d', roughness: 0.4, clearcoat: 0.5 });
  const glove = new THREE.MeshPhysicalMaterial({ color: '#ffffff', roughness: 0.5, clearcoat: 0.3 });
  const baseMat = std('#2a2d30', { roughness: 0.8 });

  // flesprofiel (r, y) van onder naar boven, 7 m totaal met dop
  const R = 1.5;
  const pts = [
    [0.001, 0.3], [R * 0.82, 0.3], [R * 0.96, 0.5], [R, 0.9], [R, 3.6],
    [R * 0.96, 4.2], [R * 0.82, 4.8], [R * 0.55, 5.4], [R * 0.4, 5.8], [R * 0.36, 6.1], [R * 0.36, 6.25], [0.001, 6.25],
  ].map(([r, y]) => new THREE.Vector2(r, y));
  const bottle = mesh(new THREE.LatheGeometry(pts, 28), green, 0, 0, 0);
  group.add(bottle);
  // dop met ribbels (7e m)
  const cap = mesh(new THREE.CylinderGeometry(R * 0.4, R * 0.4, 0.7, 24), capMat, 0, 6.6, 0);
  group.add(cap);
  const capTop = mesh(new THREE.SphereGeometry(R * 0.4, 20, 6, 0, Math.PI * 2, 0, Math.PI / 2), capMat, 0, 6.95, 0);
  capTop.scale.y = 0.25;
  group.add(capTop);
  const ring = mesh(new THREE.TorusGeometry(R * 0.37, 0.05, 6, 24), glove, 0, 6.28, 0, { cast: false });
  ring.rotation.x = Math.PI / 2;
  group.add(ring);

  // voet
  group.add(mesh(new THREE.CylinderGeometry(2.0, 2.1, 0.3, 24), baseMat, 0, 0.15, 0));

  // etiket met gezicht en merknaam (boog van 150 graden naar +z)
  const arc = (150 * Math.PI) / 180;
  const labelTex = canvasTex(1024, 512, (g, w, h) => {
    g.fillStyle = '#fff6d8';
    g.fillRect(0, 0, w, h);
    g.fillStyle = '#2fb23f';
    g.fillRect(0, 0, w, h * 0.06);
    g.fillRect(0, h * 0.94, w, h * 0.06);
    // ogen
    for (const ex of [0.36, 0.64]) {
      g.fillStyle = '#fff';
      g.strokeStyle = '#1a1a1a';
      g.lineWidth = 8;
      g.beginPath();
      g.ellipse(w * ex, h * 0.3, 52, 70, 0, 0, Math.PI * 2);
      g.fill();
      g.stroke();
      g.fillStyle = '#1a1a1a';
      g.beginPath();
      g.arc(w * ex + (ex < 0.5 ? 12 : -12), h * 0.32, 24, 0, Math.PI * 2);
      g.fill();
      g.fillStyle = '#fff';
      g.beginPath();
      g.arc(w * ex + (ex < 0.5 ? 4 : -20), h * 0.28, 8, 0, Math.PI * 2);
      g.fill();
    }
    // wenkbrauwen
    g.strokeStyle = '#1a1a1a';
    g.lineWidth = 12;
    g.lineCap = 'round';
    g.beginPath();
    g.moveTo(w * 0.29, h * 0.12);
    g.quadraticCurveTo(w * 0.36, h * 0.06, w * 0.43, h * 0.1);
    g.moveTo(w * 0.57, h * 0.1);
    g.quadraticCurveTo(w * 0.64, h * 0.06, w * 0.71, h * 0.12);
    g.stroke();
    // grote lach
    g.fillStyle = '#7a1c14';
    g.beginPath();
    g.moveTo(w * 0.36, h * 0.48);
    g.quadraticCurveTo(w * 0.5, h * 0.72, w * 0.64, h * 0.48);
    g.quadraticCurveTo(w * 0.5, h * 0.52, w * 0.36, h * 0.48);
    g.fill();
    g.stroke();
    g.fillStyle = '#ff8a8a';
    g.beginPath();
    g.ellipse(w * 0.5, h * 0.575, 38, 18, 0, 0, Math.PI);
    g.fill();
    // merknaam
    g.fillStyle = '#e8262d';
    g.textAlign = 'center';
    g.textBaseline = 'middle';
    fitText(g, 'FRIS!', w / 2, h * 0.82, h * 0.22, w * 0.7);
  });
  const label = mesh(new THREE.CylinderGeometry(R + 0.015, R + 0.015, 2.4, 40, 1, true, -arc / 2, arc), new THREE.MeshPhysicalMaterial({ map: labelTex, roughness: 0.35, clearcoat: 0.5 }), 0, 2.4, 0, { cast: false });
  group.add(label);

  // armen: buizen die omhoog zwaaien, met witte handschoenen
  for (const s of [-1, 1]) {
    const curve = new THREE.CatmullRomCurve3([
      new THREE.Vector3(s * 1.4, 3.2, 0.2),
      new THREE.Vector3(s * 2.3, 3.5, 0.5),
      new THREE.Vector3(s * 3.0, 4.4, 0.5),
      new THREE.Vector3(s * 3.1, 5.3, 0.4),
    ]);
    const tube = mesh(new THREE.TubeGeometry(curve, 16, 0.27, 8, false), green, 0, 0, 0);
    group.add(tube);
    const end = curve.getPoint(1);
    const hand = mesh(new THREE.SphereGeometry(0.52, 14, 12), glove, end.x, end.y + 0.35, end.z);
    group.add(hand);
    for (let i = 0; i < 3; i++) {
      group.add(mesh(new THREE.SphereGeometry(0.17, 8, 6), glove, end.x + (i - 1) * 0.28, end.y + 0.85, end.z, { cast: false }));
    }
    group.add(mesh(new THREE.SphereGeometry(0.19, 8, 6), glove, end.x - s * 0.5, end.y + 0.4, end.z + 0.1, { cast: false }));
    const cuff = mesh(new THREE.TorusGeometry(0.3, 0.07, 6, 14), glove, end.x, end.y - 0.05, end.z, { cast: false });
    cuff.rotation.x = Math.PI / 2;
    group.add(cuff);
  }
  return group;
}

// -------------------------------------------------------------- LED-boog

function sponsorTiles(w, h, names, palette) {
  return canvasTex(w, h, (g, W, H) => {
    const n = names.length;
    const th = H / n;
    names.forEach((nm, i) => {
      const p = palette[i % palette.length];
      g.fillStyle = p[0];
      g.fillRect(0, i * th, W, th);
      g.fillStyle = p[1];
      g.fillRect(0, i * th, W, 6);
      g.textAlign = 'center';
      g.textBaseline = 'middle';
      g.fillStyle = p[1];
      fitText(g, nm, W / 2, i * th + th / 2 + 4, 70, W * 0.9);
    });
  });
}

function ledMat(tex) {
  return new THREE.MeshStandardMaterial({ map: tex, emissiveMap: tex, emissive: '#ffffff', emissiveIntensity: 0.85, roughness: 0.5 });
}

export function makeLedArch(width = 9) {
  const group = new THREE.Group();
  group.name = 'cx-led-arch';
  const PW = 1.1, PD = 0.8, PH = 4.6, BH = 2.2;
  const span = width + 2 * PW;
  const dark = std('#15171a', { roughness: 0.6, metalness: 0.3 });

  const names = ['VELOMAX', 'BRASSERIE KUIL', 'FRIS!', 'KETTINGKRACHT', 'ZANDBAK BANK', 'MODDER & CO'];
  const palette = [['#d6202a', '#ffffff'], ['#ffd23a', '#15171a'], ['#2fb23f', '#ffffff'], ['#1c4fd0', '#ffffff'], ['#f26a1b', '#ffffff'], ['#15171a', '#ffd23a']];
  const pillarTex = sponsorTiles(256, 1024, names, palette);
  const pillarTexB = sponsorTiles(256, 1024, [...names].reverse(), palette);
  const pMatF = ledMat(pillarTex);
  const pMatB = ledMat(pillarTexB);
  for (const s of [-1, 1]) {
    // volgorde boxvlakken: +x, -x, +y, -y, +z, -z
    const p = mesh(new THREE.BoxGeometry(PW, PH, PD), [dark, dark, dark, dark, pMatF, pMatB], s * (width / 2 + PW / 2), PH / 2, 0);
    group.add(p);
    const foot = mesh(new THREE.BoxGeometry(PW + 0.2, 0.15, PD + 0.2), dark, s * (width / 2 + PW / 2), 0.075, 0);
    group.add(foot);
  }

  // scherm: canvas ~1280x256 (verhouding van span x BH)
  const cw = 1280, ch = Math.round(cw * BH / span);
  const canvas = document.createElement('canvas');
  canvas.width = cw;
  canvas.height = ch;
  const g = canvas.getContext('2d');
  const tex = new THREE.CanvasTexture(canvas);
  tex.colorSpace = THREE.SRGBColorSpace;
  tex.anisotropy = 8;
  const state = { title: 'ZONHOVEN', lap: '', time: '' };
  const draw = () => {
    const w = cw, h = ch;
    const bg = g.createLinearGradient(0, 0, 0, h);
    bg.addColorStop(0, '#0b2a6b');
    bg.addColorStop(1, '#06143a');
    g.fillStyle = bg;
    g.fillRect(0, 0, w, h);
    // geblokt motief langs boven-/onderrand en zijkanten
    const s = h / 10;
    g.fillStyle = '#ffffff';
    for (let x = 0; x < w / s; x++) {
      for (let r = 0; r < 2; r++) {
        if ((x + r) % 2 === 0) {
          g.fillRect(x * s, r * s, s, s);
          g.fillRect(x * s, h - (r + 1) * s, s, s);
        }
      }
    }
    // titel
    g.textBaseline = 'middle';
    g.textAlign = 'left';
    g.fillStyle = '#ffd23a';
    fitText(g, state.title, w * 0.06 + w * 0.01, h * 0.45, h * 0.46, w * 0.52);
    g.fillStyle = '#ffffffcc';
    g.font = `bold ${h * 0.11}px ${FONT}`;
    g.fillText('CYCLOCROSS · START / FINISH', w * 0.07, h * 0.76);
    // scorebord
    const bx = w * 0.64, bw = w * 0.31, by = h * 0.2, bh = h * 0.6;
    g.fillStyle = '#000';
    g.fillRect(bx, by, bw, bh);
    g.strokeStyle = '#ffd23a';
    g.lineWidth = 4;
    g.strokeRect(bx, by, bw, bh);
    g.textAlign = 'center';
    g.fillStyle = '#ff7a2a';
    fitText(g, state.lap || 'RONDE -/-', bx + bw / 2, by + bh * 0.28, h * 0.2, bw * 0.86);
    g.fillStyle = '#5dff7a';
    fitText(g, state.time || '0:00.0', bx + bw / 2, by + bh * 0.7, h * 0.3, bw * 0.86, 'Courier New, monospace');
    tex.needsUpdate = true;
  };
  draw();
  const screenMat = ledMat(tex);
  const beam = mesh(new THREE.BoxGeometry(span, BH, PD), [dark, dark, dark, dark, screenMat, screenMat], 0, PH + BH / 2, 0);
  group.add(beam);
  // lijst boven en onder het scherm
  group.add(mesh(new THREE.BoxGeometry(span + 0.1, 0.1, PD + 0.1), dark, 0, PH + 0.05, 0));
  group.add(mesh(new THREE.BoxGeometry(span + 0.1, 0.1, PD + 0.1), dark, 0, PH + BH + 0.05, 0));

  group.userData.setScreen = ({ title, lap, time } = {}) => {
    if (title !== undefined) state.title = title;
    if (lap !== undefined) state.lap = lap;
    if (time !== undefined) state.time = time;
    draw();
  };
  group.userData.screenTexture = tex;
  group.userData.clearHeight = PH;
  return group;
}

// -------------------------------------------------------------- tent

export function makeGazebo(color = '#d6202a', label = 'TEAM', { backWall = true } = {}) {
  const group = new THREE.Group();
  group.name = 'cx-gazebo';
  const S = 3, VY0 = 2.3, VY1 = 2.6, PEAK = 3.2;
  const fabric = std(color, { roughness: 0.75, side: THREE.DoubleSide });
  const metal = std('#d8dadc', { metalness: 0.6, roughness: 0.4 });
  const b = builder();
  const h = S / 2;
  for (const sx of [-1, 1]) for (const sz of [-1, 1]) {
    b.box(metal, 0.06, VY1, 0.06, sx * h, VY1 / 2, sz * h);
    b.box(metal, 0.2, 0.03, 0.2, sx * h, 0.015, sz * h);
  }
  // dakspanten + nok
  for (const sx of [-1, 1]) for (const sz of [-1, 1]) {
    b.rod(metal, new THREE.Vector3(sx * h, VY1, sz * h), new THREE.Vector3(0, PEAK, 0), 0.02, 4);
  }
  b.flush(group);

  // piramidedak (iets overhangend)
  const ov = 1.08;
  const roofGeo = new THREE.ConeGeometry((h * ov) * Math.SQRT2, PEAK - VY1, 4, 1, true);
  roofGeo.rotateY(Math.PI / 4);
  group.add(mesh(roofGeo, fabric, 0, (PEAK + VY1) / 2, 0));

  // valance met de naam op alle vier de zijden
  const tex = canvasTex(1024, 128, (g, w, hh) => {
    g.fillStyle = '#ffffff';
    g.fillRect(0, 0, w, hh);
    g.fillStyle = color;
    g.fillRect(0, hh - 14, w, 14);
    g.fillRect(0, 0, w, 10);
    g.fillStyle = '#15171a';
    g.textAlign = 'center';
    g.textBaseline = 'middle';
    fitText(g, label, w / 2, hh / 2 + 2, 80, w * 0.9);
  });
  const vMat = new THREE.MeshStandardMaterial({ map: tex, roughness: 0.75, side: THREE.DoubleSide });
  const vw = S * ov, vh = VY1 - VY0;
  const sides = [[0, h * ov, 0], [Math.PI / 2, h * ov, 0], [Math.PI, h * ov, 0], [-Math.PI / 2, h * ov, 0]];
  for (const [ry] of sides) {
    const p = mesh(new THREE.PlaneGeometry(vw, vh), vMat, 0, (VY0 + VY1) / 2, 0, { cast: false });
    p.position.set(Math.sin(ry) * h * ov, (VY0 + VY1) / 2, Math.cos(ry) * h * ov);
    p.rotation.y = ry;
    group.add(p);
  }
  if (backWall) {
    group.add(mesh(new THREE.BoxGeometry(S, VY0 - 0.1, 0.03), std('#f2f2f2', { roughness: 0.85 }), 0, (VY0 - 0.1) / 2 + 0.05, -h + 0.02));
  }
  return group;
}

// --------------------------------------------------------- beachvlag

export function makeFeatherFlag(color = '#d6202a', text = 'KUIL') {
  const group = new THREE.Group();
  group.name = 'cx-feather-flag';
  const metal = std('#2a2d30', { metalness: 0.6, roughness: 0.4 });
  const b = builder();
  const H = 3.8;
  b.cyl(metal, 0.012, 0.022, H, 0, H / 2, 0, 0, 0, 0, 6);
  // kruisvoet
  b.box(metal, 0.9, 0.03, 0.05, 0, 0.02, 0);
  b.box(metal, 0.05, 0.03, 0.9, 0, 0.02, 0);
  b.flush(group);

  const tex = canvasTex(256, 1024, (g, w, h) => {
    g.fillStyle = color;
    g.fillRect(0, 0, w, h);
    g.fillStyle = '#ffffff';
    g.fillRect(0, h * 0.9, w, h * 0.1);
    g.save();
    g.translate(w / 2, h * 0.45);
    g.rotate(-Math.PI / 2);
    g.textAlign = 'center';
    g.textBaseline = 'middle';
    g.fillStyle = '#ffffff';
    fitText(g, text, 0, 0, 170, h * 0.7);
    g.restore();
  });
  // gebogen vlagstrook: rand aan de paal (x=0.03), buikt naar buiten, wappert licht
  const segU = 4, segV = 24;
  const geo = new THREE.PlaneGeometry(1, 1, segU, segV);
  const pos = geo.attributes.position;
  const fh = 3.2, y0 = H - fh - 0.15;
  for (let i = 0; i < pos.count; i++) {
    const u = pos.getX(i) + 0.5; // 0 aan paal
    const v = pos.getY(i) + 0.5; // 0 onder, 1 boven
    const prof = 0.78 * (0.55 + 0.45 * Math.sin(Math.min(1, v * 1.15 + 0.05) * Math.PI * 0.5 + 0.35)) * (v > 0.92 ? 1 - (v - 0.92) * 4 : 1);
    pos.setXYZ(i, 0.03 + u * prof, y0 + v * fh, Math.sin(u * Math.PI) * 0.14 * (1 - v * 0.4) + Math.sin(v * 9) * 0.02 * u);
  }
  geo.computeVertexNormals();
  const flag = mesh(geo, new THREE.MeshStandardMaterial({ map: tex, roughness: 0.8, side: THREE.DoubleSide }), 0, 0, 0);
  group.add(flag);
  return group;
}

// ------------------------------------------------------ fietsenrek

export function makeBikeStand() {
  const group = new THREE.Group();
  group.name = 'cx-bike-stand';
  const metal = std('#9aa0a6', { metalness: 0.75, roughness: 0.35 });
  const accent = std('#d6202a', { metalness: 0.4, roughness: 0.5 });
  const b = builder();
  const L = 2.5, H = 0.6;
  for (const sx of [-1, 1]) {
    const x = sx * (L / 2 - 0.1);
    // A-frame: twee schuine poten + dwarsbalk, voeten
    for (const sz of [-1, 1]) {
      b.rod(metal, new THREE.Vector3(x, 0.02, sz * 0.3), new THREE.Vector3(x, H, sz * 0.04), 0.022, 6);
      b.box(metal, 0.06, 0.03, 0.12, x, 0.015, sz * 0.3);
    }
    b.box(metal, 0.04, 0.04, 0.2, x, 0.3, 0);
  }
  // bovenste draagrail + lage rail + haken
  b.cyl(metal, 0.022, 0.022, L, 0, H, 0, 0, 0, Math.PI / 2, 8);
  b.cyl(metal, 0.018, 0.018, L - 0.2, 0, 0.3, 0.0, 0, 0, Math.PI / 2, 8);
  for (let i = 0; i < 5; i++) {
    const x = -L / 2 + 0.35 + i * 0.45;
    b.add(accent, new THREE.TorusGeometry(0.06, 0.012, 6, 12, Math.PI * 1.3), x, H + 0.05, 0, 0, Math.PI / 2, Math.PI / 2 + 0.3);
  }
  b.flush(group);
  return group;
}

// ------------------------------------------------------- hogedrukspuit

export function makeWasher() {
  const group = new THREE.Group();
  group.name = 'cx-washer';
  const body = std('#f2c01e', { roughness: 0.5 });
  const dark = std('#1f2326', { roughness: 0.7 });
  const metal = std('#9aa0a6', { metalness: 0.7, roughness: 0.4 });
  const hose = std('#2a62d0', { roughness: 0.6 });
  const b = builder();
  b.box(body, 0.7, 0.55, 0.5, 0, 0.5, 0);
  b.box(dark, 0.72, 0.08, 0.52, 0, 0.8, 0);
  b.box(dark, 0.3, 0.12, 0.02, 0.05, 0.58, 0.26);
  // wielen
  for (const sz of [-1, 1]) {
    b.cyl(dark, 0.17, 0.17, 0.08, -0.2, 0.17, sz * 0.29, Math.PI / 2, 0, 0, 12);
  }
  b.box(dark, 0.08, 0.1, 0.45, 0.3, 0.1, 0);
  // duwbeugel
  b.rod(metal, new THREE.Vector3(-0.35, 0.5, -0.2), new THREE.Vector3(-0.55, 1.05, -0.2), 0.016);
  b.rod(metal, new THREE.Vector3(-0.35, 0.5, 0.2), new THREE.Vector3(-0.55, 1.05, 0.2), 0.016);
  b.cyl(dark, 0.025, 0.025, 0.44, -0.55, 1.05, 0, Math.PI / 2, 0, 0, 8);
  // slanghaspel aan de zijkant
  for (let i = 0; i < 3; i++) {
    b.add(hose, new THREE.TorusGeometry(0.2 - i * 0.003, 0.028, 6, 20), 0, 0.5 + (i - 1) * 0.06, 0.28 + i * 0.0 + 0.04, 0, 0, 0);
  }
  b.cyl(dark, 0.17, 0.17, 0.03, 0, 0.5, 0.26, Math.PI / 2, 0, 0, 14);
  // spuitlans
  b.rod(metal, new THREE.Vector3(0.25, 0.9, 0.2), new THREE.Vector3(0.55, 0.9, 0.2), 0.012);
  b.box(dark, 0.1, 0.12, 0.04, 0.22, 0.86, 0.2);
  b.flush(group);
  return group;
}

// Niets gecachet: elke aanroep maakt eigen materialen/texturen.
export function disposeCxPropsCache() {}
