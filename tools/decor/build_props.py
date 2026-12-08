"""Bouwt de wegprops en obstakels (hooibalen, boomstam, pionnen, wegafzetting,
dranghekken, balises, kilometerpaal, vangrail, hekken, stenen muur, ronde
balen, vlaggenmast) en exporteert ze als één GLB.

Draaien (Blender 4.2+ / 5.x):
    blender -b -P tools/decor/build_props.py                         # bouwen + exporteren
    blender -b -P tools/decor/build_props.py -- --render DIR         # + previews (oog 4 m / 12 m)
    blender -b -P tools/decor/build_props.py -- --render DIR --only P_boomstam,P_pionnen
Met --only wordt niet geëxporteerd (de GLB moet altijd alle modellen bevatten).

Output: public/models/decor/props.glb met één root-object (één mesh) per model.

Afspraken (contract met de spelcode): Blender-coördinaten, meters, Z omhoog,
grond op Z = 0, oorsprong = midden van de voetafdruk op de grond.
  * Obstakels liggen DWARS over de weg: de dwarsrichting van de weg is X, de
    rijrichting is Y (hooibalen, boomstam, wegafzetting).
  * Props langs de weg: +X = de kant van de weg, de lange as loopt langs Y.

Anders dan de andere decor-scripts gebruikt dit script ook TEXTUREN (stro,
schors, jaarringen, hout, steen, strepen, kilometerpaal). Die worden hier met
numpy gegenereerd (≤ 512 px), in de GLB ingebed (JPEG) en met de vertexkleur
VERMENIGVULDIGD (texture × COLOR_0, zoals three.js dat doet zodra een mesh
vertexkleuren heeft). Texturloze vlakken gebruiken de gewone lib-materialen.
Elke mesh heeft daarom een UV-laag (ook als die op sommige vlakken 0 is).
"""
import sys, os; sys.path.insert(0, os.path.dirname(os.path.abspath(__file__))); from lib import *  # noqa: E401,E702,F403

import math
import random
import tempfile

import bpy
import numpy as np
from mathutils import Matrix, Vector, noise

OUT_PATH = os.path.join(OUT_DIR, 'props.glb')

# ------------------------------------------------------------------ kleuren
WIT = 0xffffff
ZINK = 0xc3c7c9          # thermisch verzinkt staal
ZINK_DONKER = 0xa2a7aa
RUBBER = 0x1d1d1f
ROOD = 0xc8201e
ORANJE = 0xff5a14         # fluorescerend pionnenoranje
GRAS = (0x5f8a3a, 0x6f9a42, 0x4f7a30, 0x86a352, 0x7a8f3c)


# ================================================================== texturen
def _vn(h, w, gx, gy, rng):
    """Naadloos herhalende value noise (h×w pixels, gx×gy cellen)."""
    grid = rng.random((gy, gx))

    def ax(n, g):
        t = (np.arange(n) + 0.5) * g / n
        i0 = np.floor(t).astype(int) % g
        f = t - np.floor(t)
        f = f * f * (3 - 2 * f)
        return i0, (i0 + 1) % g, f
    y0, y1, fy = ax(h, gy)
    x0, x1, fx = ax(w, gx)
    a = grid[np.ix_(y0, x0)]
    b = grid[np.ix_(y0, x1)]
    c = grid[np.ix_(y1, x0)]
    d = grid[np.ix_(y1, x1)]
    fx = fx[None, :]
    fy = fy[:, None]
    return (a * (1 - fx) + b * fx) * (1 - fy) + (c * (1 - fx) + d * fx) * fy


def fbm(h, w, gx, gy, rng, octs=4, gain=0.5):
    """Fractale noise, genormaliseerd naar 0..1 (herhaalt naadloos)."""
    s = np.zeros((h, w))
    amp, tot = 1.0, 0.0
    for o in range(octs):
        s += amp * _vn(h, w, gx * 2 ** o, gy * 2 ** o, rng)
        tot += amp
        amp *= gain
    s /= tot
    return (s - s.min()) / max(s.max() - s.min(), 1e-9)


def sm(e0, e1, x):
    t = np.clip((x - e0) / (e1 - e0), 0, 1)
    return t * t * (3 - 2 * t)


def blur(a, n=1):
    for _ in range(n):
        a = (a * 2 + np.roll(a, 1, 0) + np.roll(a, -1, 0) + np.roll(a, 1, 1) + np.roll(a, -1, 1)) / 6
    return a


def normal_map(hgt, strength):
    """Hoogteveld (0..1) → tangent-space normal map (OpenGL, +Y = +v)."""
    dx = (np.roll(hgt, -1, 1) - np.roll(hgt, 1, 1)) * 0.5 * strength
    dy = (np.roll(hgt, -1, 0) - np.roll(hgt, 1, 0)) * 0.5 * strength
    n = np.dstack([-dx, -dy, np.ones_like(hgt)])
    n /= np.linalg.norm(n, axis=2, keepdims=True)
    return n * 0.5 + 0.5


def srgb(c):
    return np.array([((c >> 16) & 255) / 255, ((c >> 8) & 255) / 255, (c & 255) / 255])


def mk_image(name, rgb, noncolor=False):
    """numpy (h, w, 3) in 0..1 (rij 0 = onderkant, v = 0) → ingepakte Blender-afbeelding."""
    h, w = rgb.shape[:2]
    img = bpy.data.images.new(name, w, h, alpha=False)
    if noncolor:   # eerst: een gegenereerd beeld wordt bij deze wijziging opnieuw gevuld
        img.colorspace_settings.name = 'Non-Color'
    px = np.ones((h, w, 4), np.float32)
    px[..., :3] = np.clip(rgb, 0, 1)
    img.pixels.foreach_set(px.ravel())
    img.pack()
    return img


def tex_straw(n=512, seed=3):
    """Geperst stro: dichte laag halmen (overwegend langs u), donkere kieren
    ertussen en vage naden tussen de 'pakjes' (flakes) van de pers."""
    rng = np.random.default_rng(seed)
    col = np.zeros((n, n, 3))
    col[:] = srgb(0x7a5c2c)
    col *= (0.6 + 0.6 * fbm(n, n, 8, 8, rng))[..., None]
    hgt = np.zeros((n, n))
    pal = np.array([srgb(c) for c in (0xe6cc80, 0xdcbb6a, 0xcda657, 0xf0dc9c, 0xc2b066, 0xb8984e,
                                      0xe3c374, 0xd2ae5e)])
    N = 4600
    for i in range(N):
        x0, y0 = rng.random(2) * n
        ang = rng.normal(0, 0.22) + (math.pi / 2 if rng.random() < 0.1 else 0)
        L = rng.uniform(22, 120)
        w = int(rng.choice([1, 2, 2, 2, 3]))
        c = pal[rng.integers(len(pal))] * rng.uniform(0.82, 1.12)
        bend = rng.normal(0, 0.003)
        t = np.arange(0, L, 0.7)
        ca, sa = math.cos(ang), math.sin(ang)
        xs = x0 + ca * t - sa * bend * t * t
        ys = y0 + sa * t + ca * bend * t * t
        along = (0.82 + 0.18 * np.sin(t * rng.uniform(0.1, 0.4) + rng.random() * 6))[:, None]
        lvl = 0.45 + 0.55 * rng.random()
        for k in range(w):
            off = k - (w - 1) / 2
            xx = (xs - sa * off).astype(int) % n
            yy = (ys + ca * off).astype(int) % n
            sh = 1.0 - 0.3 * abs(off) / max(w / 2, 1)
            col[yy, xx] = c * sh * along
            hgt[yy, xx] = lvl * (1 - 0.4 * abs(off) / max(w / 2, 1))
    # naden tussen de flakes (dwars op de lengte van de baal)
    rows = np.arange(n)
    for k in range(6):
        xk = k * n / 6 + rng.uniform(-12, 12)
        wob = 5 * np.sin(rows / n * 2 * math.pi * 2 + rng.random() * 6) + 3 * np.sin(rows / n * 2 * math.pi * 5)
        for d in (-1, 0, 1):
            xx = (xk + wob + d).astype(int) % n
            col[rows, xx] *= 0.8 if d == 0 else 0.9
            hgt[rows, xx] *= 0.5
    hgt = blur(hgt, 1)
    return mk_image('T_straw', col), mk_image('T_straw_n', normal_map(hgt, 3.5), True)


def tex_spiral(n=512, seed=4):
    """Kopse kant van een ronde baal: opgerolde laag stro als spiraal."""
    rng = np.random.default_rng(seed)
    yy, xx = np.mgrid[0:n, 0:n]
    x = (xx + 0.5) / n * 2 - 1
    y = (yy + 0.5) / n * 2 - 1
    r = np.sqrt(x * x + y * y)
    a = np.arctan2(y, x)
    nz = fbm(n, n, 10, 10, rng, 4)
    turns = 16
    s = (r * turns - a / (2 * math.pi) + 0.25 * nz) % 1.0
    gap = sm(0.0, 0.12, s) * sm(1.0, 0.85, s)          # donkere kier tussen de windingen
    fine = fbm(n, n, 64, 64, rng, 3)
    strands = 0.5 + 0.5 * np.sin(a * 220 + nz * 30) * (fine - 0.5) * 2
    base = srgb(0xcfae62) * (0.75 + 0.3 * fine)[..., None]
    base = base * (0.75 + 0.25 * strands)[..., None]
    base = base * (0.45 + 0.55 * gap)[..., None]
    centre = sm(0.12, 0.0, r)
    base = base * (1 - 0.35 * centre)[..., None]
    hgt = gap * (0.6 + 0.4 * fine)
    return mk_image('T_spiral', base), mk_image('T_spiral_n', normal_map(hgt, 4.0), True)


def tex_bark(n=512, seed=5):
    """Schors met lange groeven langs u (= langs de stam) en platen die af
    en toe dwars breken; groefbreedte varieert zodat platen samenvloeien."""
    rng = np.random.default_rng(seed)
    yy, xx = np.mgrid[0:n, 0:n]
    u = (xx + 0.5) / n
    v = (yy + 0.5) / n
    K = 18
    warp = fbm(n, n, 2, 5, rng, 3)
    warp2 = fbm(n, n, 6, 12, rng, 3)
    q = v * K + warp * 2.5 + warp2 * 0.6
    g = q % 1.0
    dist = np.minimum(g, 1 - g) * 2               # 0 = midden groef, 1 = midden plaat
    wid = 0.15 + 0.3 * fbm(n, n, 6, 18, rng, 3)
    plate = sm(wid * 0.5, wid * 0.5 + 0.28, dist)
    gu = (u * 7 + fbm(n, n, 3, K, rng, 2) * 2 + np.floor(q) * 7 / K) % 1.0
    cross = sm(0.0, 0.06, np.minimum(gu, 1 - gu))
    plate = plate * (0.3 + 0.7 * cross)
    fine = fbm(n, n, 24, 64, rng, 3)
    hgt = plate * (0.7 + 0.3 * fine)
    base = srgb(0x7a6c5d) * (0.72 + 0.45 * fine)[..., None]
    groove = srgb(0x2a2019)
    col = groove + (base - groove) * plate[..., None]
    lich = sm(0.72, 0.8, fbm(n, n, 5, 7, rng, 4)) * plate
    col = col * (1 - 0.5 * lich[..., None]) + srgb(0xa3a690) * 0.5 * lich[..., None]
    moss = sm(0.64, 0.78, fbm(n, n, 4, 6, rng, 4)) * (1 - 0.6 * plate)
    col = col * (1 - 0.6 * moss[..., None]) + srgb(0x4f6428) * 0.6 * moss[..., None]
    return mk_image('T_bark', col), mk_image('T_bark_n', normal_map(blur(hgt), 7.0), True)


def tex_endgrain(n=256, seed=6):
    """Zaagsnede met jaarringen; rand ρ > 0.9 = schors (ρ = 1 op de buitenrand)."""
    rng = np.random.default_rng(seed)
    yy, xx = np.mgrid[0:n, 0:n]
    x = ((xx + 0.5) / n - 0.5) / 0.48
    y = ((yy + 0.5) / n - 0.5) / 0.48
    r = np.sqrt(x * x + y * y)
    a = np.arctan2(y, x)
    nz = fbm(n, n, 6, 6, rng, 4)
    rr = r * (1 + 0.05 * (nz - 0.5)) + 0.015 * np.sin(a * 3 + 1)
    ring = (rr * 26) % 1.0
    late = sm(0.7, 0.9, ring) * sm(1.0, 0.92, ring)
    heart = sm(0.75, 0.6, r)
    col = srgb(0xc9a274) * (1 - 0.12 * heart)[..., None]
    col = col * (1 - 0.28 * late)[..., None]
    col = col * (1 - 0.18 * heart[..., None] * srgb(0x00203a))       # kern iets roder/donkerder
    saw = 0.96 + 0.04 * np.sin((x * 0.8 + y * 0.6) * 90 + nz * 4)
    col = col * saw[..., None]
    # radiale krimpscheuren
    for k in range(7):
        ak = rng.uniform(-math.pi, math.pi)
        da = np.abs((a - ak + math.pi) % (2 * math.pi) - math.pi)
        crack = (da * r < 0.006 + 0.004 * r) & (r < rng.uniform(0.45, 0.85)) & (r > 0.05)
        col[crack] *= 0.35
    # verweerd: lichtgrijze waas
    col = col * 0.8 + srgb(0x8f877c) * 0.2
    bark = sm(0.89, 0.91, r)
    bcol = srgb(0x3a2e24) * (0.7 + 0.5 * nz)[..., None]
    col = col * (1 - bark[..., None]) + bcol * bark[..., None]
    cam = sm(0.86, 0.9, r) * sm(0.92, 0.9, r)              # cambium: lichte rand
    col = col * (1 - 0.3 * cam[..., None]) + srgb(0xe0c49a) * 0.3 * cam[..., None]
    hgt = 0.5 + 0.2 * late + 0.3 * bark
    return mk_image('T_endgrain', col), None


def tex_wood(n=512, seed=7):
    """Verweerd vurenhout (weidehek): zilvergrijs met fijne, rechte nerf langs u."""
    rng = np.random.default_rng(seed)
    warp = fbm(n, n, 2, 4, rng, 3)
    yy, xx = np.mgrid[0:n, 0:n]
    v = (yy + 0.5) / n
    lines = 0.5 + 0.5 * np.sin(v * 2 * math.pi * 70 + warp * 3.0)
    grain = fbm(n, n, 4, 128, rng, 3)
    col = srgb(0x948c7f) * (0.84 + 0.12 * lines + 0.22 * (grain - 0.5))[..., None]
    brown = sm(0.6, 0.85, fbm(n, n, 3, 3, rng, 3))
    col = col * (1 - 0.35 * brown[..., None]) + srgb(0x6e5a44) * 0.35 * brown[..., None]
    cr = np.abs(fbm(n, n, 2, 48, rng, 3) - 0.5) < 0.007
    col[cr] *= 0.45
    lich = sm(0.76, 0.84, fbm(n, n, 6, 6, rng, 4))
    col = col * (1 - 0.35 * lich[..., None]) + srgb(0xa3a67c) * 0.35 * lich[..., None]
    hgt = 0.35 * lines + 0.45 * grain
    hgt[cr] = 0
    return mk_image('T_wood', col), mk_image('T_wood_n', normal_map(blur(hgt), 4.0), True)


def tex_stone(n=512, seed=8):
    """Kalk-/zandsteen, neutraal licht (de vertexkleur tint per steen)."""
    rng = np.random.default_rng(seed)
    f = fbm(n, n, 6, 6, rng, 6)
    g = fbm(n, n, 24, 24, rng, 3)
    col = srgb(0xbcb6aa) * (0.72 + 0.4 * f + 0.15 * (g - 0.5))[..., None]
    speck = rng.random((n, n))
    col[speck > 0.985] *= 0.55
    col[speck < 0.01] *= 1.15
    lich = sm(0.66, 0.74, fbm(n, n, 5, 5, rng, 4))
    col = col * (1 - 0.55 * lich[..., None]) + srgb(0xd8d6b8) * 0.55 * lich[..., None]
    ochre = sm(0.75, 0.82, fbm(n, n, 7, 7, rng, 3))
    col = col * (1 - 0.5 * ochre[..., None]) + srgb(0xc99a3e) * 0.5 * ochre[..., None]
    hgt = f * 0.7 + g * 0.3
    hgt[speck > 0.985] -= 0.15
    return mk_image('T_stone', col), mk_image('T_stone_n', normal_map(blur(hgt), 5.0), True)


def tex_stripes(w=512, h=256, tile_u=1.0, H=0.66, seed=9):
    """Rood-wit schuin gestreept paneel (1 m breed per tegel, H m hoog) met
    vuil onderaan, krassen en afgebladderde verf."""
    rng = np.random.default_rng(seed)
    yy, xx = np.mgrid[0:h, 0:w]
    u = (xx + 0.5) / w * tile_u
    vv = (yy + 0.5) / h * H
    s = ((u + vv) / 0.25) % 1.0
    red = sm(0.48, 0.5, s) * sm(1.0, 0.98, s)
    col = srgb(0xeeeee8)[None, None] * (1 - red[..., None]) + srgb(0xc41a17) * red[..., None]
    grime = fbm(h, w, 8, 4, rng, 4)
    col = col * (0.9 + 0.1 * grime)[..., None]
    dirt = sm(0.18, 0.0, vv) * (0.5 + 0.5 * grime)
    col = col * (1 - 0.45 * dirt[..., None]) + srgb(0x6b5a44) * 0.45 * dirt[..., None]
    # afgebladderde plekken (kaal metaal) en krassen
    for _ in range(22):
        cx, cy = rng.random() * w, rng.random() * h
        rx, ry = rng.uniform(1.2, 4), rng.uniform(0.8, 2.5)
        m = (((xx - cx + w / 2) % w - w / 2) / rx) ** 2 + ((yy - cy) / ry) ** 2 < 1
        col[m] = srgb(0x8d9194) * rng.uniform(0.8, 1.1)
    for _ in range(40):
        x0, y0 = rng.random() * w, rng.random() * h
        ang = rng.normal(0, 0.3)
        t = np.arange(0, rng.uniform(10, 50), 0.7)
        xs = (x0 + np.cos(ang) * t).astype(int) % w
        ys = np.clip((y0 + np.sin(ang) * t).astype(int), 0, h - 1)
        col[ys, xs] = col[ys, xs] * 0.6 + srgb(0x9a9a98) * 0.4
    return mk_image('T_stripes', col), None


# 5×7-pixelfont voor de kilometerpaal (rij 0 = boven)
GLYPHS = {
    'D': ('11110', '10001', '10001', '10001', '10001', '10001', '11110'),
    '1': ('00100', '01100', '00100', '00100', '00100', '00100', '01110'),
    '2': ('01110', '10001', '00001', '00010', '00100', '01000', '11111'),
    '6': ('00110', '01000', '10000', '11110', '10001', '10001', '01110'),
    'K': ('10001', '10010', '10100', '11000', '10100', '10010', '10001'),
    'M': ('10001', '11011', '10101', '10101', '10001', '10001', '10001'),
}


def _text(img, s, cx, cy, sx, sy, colr, gap=1):
    """Tekent tekst gecentreerd op pixel (cx, cy); sx×sy pixels per font-cel."""
    gw = 5 * sx + gap * sx
    total = len(s) * gw - gap * sx
    x0 = int(cx - total / 2)
    top = int(cy + 7 * sy / 2)
    for i, ch in enumerate(s):
        g = GLYPHS.get(ch)
        if g is None:
            continue
        for r, row in enumerate(g):
            for cc, bit in enumerate(row):
                if bit == '1':
                    xa = x0 + i * gw + cc * sx
                    ya = top - (r + 1) * sy
                    img[ya:ya + sy, xa:xa + sx] = colr


def tex_borne(n=256, seed=10):
    """Voorkant van de kilometerpaal: wit lijf (zwart '12'), rode kap ('D16').
    u = 0..1 over 0.4 m breedte, v = 0..1 over 0.78 m hoogte."""
    rng = np.random.default_rng(seed)
    col = np.zeros((n, n, 3))
    col[:] = srgb(0xeeede6)
    yy, xx = np.mgrid[0:n, 0:n]
    u = (xx + 0.5) / n
    v = (yy + 0.5) / n
    zc = 0.58 / 0.78
    cap = v > zc - 0.002
    col[cap] = srgb(ROOD)
    for txt, cy, sx, sy, cc in (('D16', 0.83, 6, 3, 0xf4f2ea), ('12', 0.47, 14, 7, 0x17181a)):
        m = np.zeros((n, n))
        _text(m, txt, n * 0.5, n * cy, sx, sy, 1.0)
        m = blur(m, 1)[..., None]
        col = col * (1 - m) + srgb(cc) * m
    # scheidingslijntje en vuil/algen
    col[(v > zc - 0.012) & (v < zc - 0.004)] *= 0.85
    gr = fbm(n, n, 8, 8, rng, 4)
    col = col * (0.92 + 0.08 * gr)[..., None]
    dirt = sm(0.16, 0.0, v) * (0.4 + 0.6 * gr)
    col = col * (1 - 0.5 * dirt[..., None]) + srgb(0x5d5340) * 0.5 * dirt[..., None]
    alg = sm(0.72, 0.85, fbm(n, n, 4, 12, rng, 3)) * (v < zc)
    col = col * (1 - 0.25 * alg[..., None]) + srgb(0x6f7a4a) * 0.25 * alg[..., None]
    return mk_image('T_borne', col), None


TEX = {}       # naam → (kleur, normal, ruwheid, normal-sterkte)
_TMATS = {}


def make_textures():
    TEX.clear()
    _TMATS.clear()
    for name, fn, rough, ns in (('straw', tex_straw, 0.95, 1.0), ('spiral', tex_spiral, 0.95, 1.0),
                                ('bark', tex_bark, 0.95, 1.0), ('endgrain', tex_endgrain, 0.85, 1.0),
                                ('wood', tex_wood, 0.9, 0.8), ('stone', tex_stone, 0.92, 1.0),
                                ('stripes', tex_stripes, 0.55, 1.0), ('borne', tex_borne, 0.7, 1.0)):
        img, nrm = fn()
        TEX[name] = (img, nrm, rough, ns)


def tex_mat(k):
    """Materiaal 'T:<naam>': textuur × vertexkleur 'Col' (+ optionele normal map)."""
    if k in _TMATS:
        return _TMATS[k]
    img, nrm, rough, ns = TEX[k[2:]]
    m = bpy.data.materials.new('Prop_' + k[2:])
    m.use_nodes = True
    nt = m.node_tree
    b = next(n for n in nt.nodes if n.type == 'BSDF_PRINCIPLED')
    ti = nt.nodes.new('ShaderNodeTexImage')
    ti.image = img
    vc = nt.nodes.new('ShaderNodeVertexColor')
    vc.layer_name = 'Col'
    mx = nt.nodes.new('ShaderNodeMix')
    mx.data_type = 'RGBA'
    mx.blend_type = 'MULTIPLY'
    mx.inputs[0].default_value = 1.0
    nt.links.new(ti.outputs['Color'], mx.inputs[6])
    nt.links.new(vc.outputs['Color'], mx.inputs[7])
    nt.links.new(mx.outputs[2], b.inputs['Base Color'])
    b.inputs['Roughness'].default_value = rough
    b.inputs['Metallic'].default_value = 0.0
    if nrm is not None:
        tn = nt.nodes.new('ShaderNodeTexImage')
        tn.image = nrm
        nm = nt.nodes.new('ShaderNodeNormalMap')
        nm.inputs['Strength'].default_value = ns
        nt.links.new(tn.outputs['Color'], nm.inputs['Color'])
        nt.links.new(nm.outputs['Normal'], b.inputs['Normal'])
    _TMATS[k] = m
    return m


# ================================================================== builder
class TB(MB):
    """MB met UV-laag en textuurmaterialen (soort 'T:<naam>')."""

    def __init__(self, name):
        super().__init__(name)
        self.uvl = self.bm.loops.layers.uv.new('UVMap')
        self.allf = []

    def face(self, verts, c, k='mat', smooth=False):
        f = super().face(verts, c, k, smooth)
        if f is not None:
            self.allf.append(f)
        return f

    def mark(self):
        return len(self.allf)

    def since(self, m):
        return self.allf[m:]

    def fc(self, verts, centre, c, k='mat', smooth=False, uvs=None):
        """Vlak met normaal van `centre` af (voor convexe stukken)."""
        P = [vv.co for vv in verts]
        n = Vector()
        for i in range(len(P)):
            a, b = P[i], P[(i + 1) % len(P)]
            n += Vector(((a.y - b.y) * (a.z + b.z), (a.z - b.z) * (a.x + b.x), (a.x - b.x) * (a.y + b.y)))
        cen = sum(P, Vector()) / len(P)
        flip = n.dot(cen - Vector(centre)) < 0
        if flip:
            verts = verts[::-1]
            if uvs is not None:
                uvs = uvs[::-1]
        f = self.face(verts, c, k, smooth)
        if f is not None and uvs is not None:
            for lp, uv in zip(f.loops, uvs):
                lp[self.uvl].uv = uv
        return f

    def fn(self, verts, nrm, c, k='mat', smooth=False, uvs=None):
        """Vlak met normaal in de richting `nrm`."""
        cen = sum((vv.co for vv in verts), Vector()) / len(verts)
        return self.fc(verts, cen - Vector(nrm), c, k, smooth, uvs)

    def uv_box(self, faces, grain=0, scale=1.0, off=(0.0, 0.0)):
        """Box-projectie per vlak; de nerf/halmrichting (u) volgt as `grain`."""
        for f in faces:
            f.normal_update()
            n = f.normal
            a = max(range(3), key=lambda i: abs(n[i]))
            oth = [i for i in range(3) if i != a]
            if grain in oth:
                ui = grain
                vi = oth[0] if oth[1] == grain else oth[1]
            else:
                ui, vi = oth
            for lp in f.loops:
                co = lp.vert.co
                lp[self.uvl].uv = (co[ui] / scale + off[0], co[vi] / scale + off[1])

    def uv_fn(self, faces, fn):
        for f in faces:
            for lp in f.loops:
                lp[self.uvl].uv = fn(lp.vert.co)

    def to_object(self, coll, parent=None, loc=None):
        bm = self.bm
        bm.faces.ensure_lookup_table()
        lay = bm.loops.layers.float_color.new('Col')
        for f in bm.faces:
            c = self.cols.get(f, (1, 1, 1))
            for lp in f.loops:
                lp[lay] = (*c, 1.0)
        me = bpy.data.meshes.new(self.name)
        bm.to_mesh(me)
        bm.free()
        for k in self.kinds:
            me.materials.append(tex_mat(k) if k.startswith('T:') else kind_mat(k))
        me.color_attributes.active_color = me.color_attributes['Col']
        me.color_attributes.default_color_name = 'Col'
        me.uv_layers.active = me.uv_layers['UVMap']
        o = bpy.data.objects.new(self.name, me)
        coll.objects.link(o)
        if parent is not None:
            o.parent = parent
        if loc is not None:
            o.location = loc
        return o


def frame_of(d):
    d = d.normalized()
    ref = Vector((0, 0, 1)) if abs(d.z) < 0.95 else Vector((1, 0, 0))
    u = d.cross(ref).normalized()
    return u, d.cross(u).normalized()


def grass_tuft(mb, centre, rng, n=9, h=0.22, spread=0.06):
    """Pol gras: dunne driehoekige sprieten, beide kanten (back-face culling)."""
    cx, cy, cz = centre
    for _ in range(n):
        a = rng.uniform(0, 2 * math.pi)
        r = rng.uniform(0, spread)
        bx, by = cx + r * math.cos(a), cy + r * math.sin(a)
        hh = h * rng.uniform(0.55, 1.1)
        lean = rng.uniform(0.15, 0.5) * hh
        la = a + rng.uniform(-0.6, 0.6)
        tip = (bx + lean * math.cos(la), by + lean * math.sin(la), cz + hh)
        wa = la + math.pi / 2
        w = rng.uniform(0.006, 0.011)
        p0 = (bx - w * math.cos(wa), by - w * math.sin(wa), cz)
        p1 = (bx + w * math.cos(wa), by + w * math.sin(wa), cz)
        col = rng.choice(GRAS)
        A = [mb.v(p0), mb.v(p1), mb.v(tip)]
        B = [mb.v(p0), mb.v(p1), mb.v(tip)]
        mb.face(A, col, 'mat')
        mb.face(B[::-1], shade(col, 0.85), 'mat')


# ================================================================== 1. hooibalen
def bale(mb, cx, seed, rng):
    """Rechthoekige baal 2.1 × 1.0 × 0.8 (X × Y × Z) rond (cx, 0), met
    afgeronde, rafelige randen, twee touwen langs X en losse plukjes."""
    hx, hy, hz, r = 1.04, 0.49, 0.39, 0.07
    zc = 0.4
    yt = 0.21                       # touwen op y = ±yt
    X = [-hx, -hx + 0.3 * r, -hx + r, 0.0, hx - r, hx - 0.3 * r, hx]
    Y = [-hy, -hy + 0.3 * r, -hy + r, -yt, yt, hy - r, hy - 0.3 * r, hy]
    Z = [-hz, -hz + 0.3 * r, -hz + r, 0.0, hz - r, hz - 0.3 * r, hz]
    off = Vector((seed * 13.1, seed * 7.7, seed * 3.3))

    def surf(p):
        """Box-oppervlakpunt → (afgerond + verstoord punt, normaal)."""
        lim = (hx - r, hy - r, hz - r)
        q = Vector([max(-l, min(l, p[i])) for i, l in enumerate(lim)])
        d = p - q
        n = d.normalized()
        edge = sum(1 for i in range(3) if abs(p[i]) > lim[i] + 1e-6) >= 2
        amt = (0.013 * noise.noise(p * 2.2 + off) + 0.007 * noise.noise(p * 7.0 + off)
               + 0.004 * noise.noise(p * 19.0 + off))
        if edge:
            amt = amt * 1.8 - 0.006
        if abs(abs(p.y) - yt) < 1e-6:
            amt -= 0.012           # het touw snoert het stro in
        pp = q + n * (r + amt)
        pp.x = max(-1.05, min(1.05, pp.x))
        pp.y = max(-0.5, min(0.5, pp.y))
        pp.z = max(-0.398, min(0.4, pp.z))
        return pp + Vector((cx, 0, zc)), n

    cache = {}

    def V(p):
        key = (round(p[0], 5), round(p[1], 5), round(p[2], 5))
        if key not in cache:
            cache[key] = mb.v(surf(Vector(p))[0])
        return cache[key]

    tint = mix(0xffffff, rng.choice([0xf3e6c8, 0xfff6dc, 0xe8dcc0]), 0.6)
    uo = (rng.random(), rng.random())
    coords = (X, Y, Z)
    centre = Vector((cx, 0, zc))
    for a in range(3):
        b, c = (a + 1) % 3, (a + 2) % 3
        for s in (-1, 1):
            B, C = coords[b], coords[c]
            # halmen langs X: zijvlakken u = x, kopse kanten u = y
            for i in range(len(B) - 1):
                for j in range(len(C) - 1):
                    pts = []
                    for (ii, jj) in ((i, j), (i + 1, j), (i + 1, j + 1), (i, j + 1)):
                        p = [0, 0, 0]
                        p[a] = s * (hx, hy, hz)[a]
                        p[b] = B[ii]
                        p[c] = C[jj]
                        pts.append(p)
                    vs = [V(p) for p in pts]
                    if a == 0:
                        uvs = [(p[1] / 0.6 + uo[0], p[2] / 0.6 + uo[1]) for p in pts]
                    elif a == 1:
                        uvs = [(p[0] / 0.6 + uo[0], p[2] / 0.6 + uo[1]) for p in pts]
                    else:
                        uvs = [(p[0] / 0.6 + uo[0], p[1] / 0.6 + uo[1]) for p in pts]
                    mb.fc(vs, centre, tint, 'T:straw', True, uvs)
    # touwen: volgen exact het rooster rond de baal (over boven- en kopse kanten)
    ring = ([(x, hz) for x in X] + [(hx, z) for z in Z[::-1][1:]] + [(x, -hz) for x in X[::-1][1:]]
            + [(-hx, z) for z in Z[1:]])
    for ys in (-yt, yt):
        pts = []
        for (x, z) in ring:
            pp, n = surf(Vector((x, ys, z)))
            pts.append(pp + n * 0.005)
        tube(mb, pts, 0.004, ORANJE if seed % 2 else 0xd9692c, 'satin', segs=4, caps=(False, False),
             ex=3.0, ry=0.007, twist_ref=(0, 1, 0))
    # losse plukjes stro langs de bovenranden en zijkanten
    for _ in range(7):
        side = rng.choice([-1, 1])
        x = rng.uniform(-0.95, 0.95)
        if rng.random() < 0.6:
            p = Vector((x, side * hy, hz))           # bovenrand
        else:
            p = Vector((x, side * hy, rng.uniform(-0.25, 0.3)))
        base, n = surf(p)
        base = base - n * 0.01
        for _k in range(4):
            tng = Vector((rng.uniform(-1, 1), rng.uniform(-0.3, 0.3), rng.uniform(-0.6, 0.6)))
            d = (n * 0.7 + tng * 0.7 + Vector((0, 0, -0.25 * rng.random()))).normalized()
            L = rng.uniform(0.07, 0.19)
            perp = d.cross(Vector((rng.uniform(-1, 1), rng.uniform(-1, 1), 1))).normalized()
            w = 0.009
            tip = base + d * L + Vector((0, 0, -0.02 * L / 0.1))
            p0, p1 = base - perp * w, base + perp * w
            u0 = rng.random()
            uvs = [(u0, 0.1), (u0 + 0.03, 0.1), (u0 + 0.3, 0.115)]
            A = [mb.v(p0), mb.v(p1), mb.v(tip)]
            f = mb.face(A, 0xfff2d0, 'T:straw')
            for lp, uv in zip(f.loops, uvs):
                lp[mb.uvl].uv = uv
            Bv = [mb.v(tip), mb.v(p1), mb.v(p0)]
            f = mb.face(Bv, 0xf0e0b8, 'T:straw')
            for lp, uv in zip(f.loops, uvs[::-1]):
                lp[mb.uvl].uv = uv


def build_hooibalen(coll):
    mb = TB('P_hooibalen')
    rng = random.Random(11)
    for i, cx in enumerate((-2.2, 0.0, 2.2)):
        bale(mb, cx, i + 1, rng)
    # losse halmen op het asfalt rond de balen (plat, alleen bovenkant)
    for _ in range(36):
        x = rng.uniform(-3.4, 3.4)
        y = rng.choice([-1, 1]) * rng.uniform(0.5, 1.15)
        a = rng.uniform(0, math.pi) + (0 if rng.random() < 0.5 else 0.2)
        L = rng.uniform(0.08, 0.22)
        d = Vector((math.cos(a), math.sin(a), 0))
        p = Vector((x, y, 0.004))
        perp = Vector((-d.y, d.x, 0)) * 0.006
        vs = [mb.v(p - perp), mb.v(p + perp), mb.v(p + d * L)]
        u0 = rng.random()
        mb.fn(vs, (0, 0, 1), 0xfff0c8, 'T:straw', uvs=[(u0, 0.3), (u0 + 0.02, 0.3), (u0 + 0.3, 0.31)])
    return mb.to_object(coll)


# ================================================================== 2. boomstam
def build_boomstam(coll):
    mb = TB('P_boomstam')
    rng = random.Random(21)
    segs, nring = 20, 26
    X0, X1 = -3.7, 3.7
    xs = [X0 + (X1 - X0) * i / (nring - 1) for i in range(nring)]
    off = Vector((3.3, 1.1, 7.7))

    def R(x, a):
        base = 0.335 - 0.035 * (x - X0) / (X1 - X0)
        p = Vector((math.cos(a) * 1.3, math.sin(a) * 1.3, x * 0.55)) + off
        q = Vector((math.cos(a) * 3.0, math.sin(a) * 3.0, x * 2.1)) + off
        return base * (1 + 0.045 * noise.noise(p) + 0.02 * noise.noise(q))

    def yc(x):
        return 0.05 * math.sin(x * 0.45 + 0.3)

    def zc(x):
        return R(x, -math.pi / 2) - 0.015

    def xend(x, zrel, ix):
        # rechte zaagsnede links, iets schuine snede rechts
        if ix == nring - 1:
            return x + 0.18 * zrel
        return x

    grid = []
    for i, x in enumerate(xs):
        ring = []
        for j in range(segs):
            a = 2 * math.pi * j / segs
            r = R(x, a)
            zr = r * math.sin(a)
            ring.append(mb.v((xend(x, zr, i), yc(x) + r * math.cos(a), zc(x) + zr)))
        grid.append(ring)

    def bark_col(cen):
        z0 = zc(cen.x)
        m = noise.noise(cen * 1.4 + off)
        if cen.z > z0 + 0.12 and m > 0.05:
            return mix(0xffffff, 0xa9bb78, min(1, (m - 0.05) * 3) * 0.6)
        if cen.z < z0 - 0.15:
            return 0xb8b0a6               # onderkant: vochtig/donker
        return 0xf2ede6

    circ = 2 * math.pi * 0.32
    for i in range(nring - 1):
        for j in range(segs):
            jn = (j + 1) % segs
            vs = [grid[i][j], grid[i + 1][j], grid[i + 1][jn], grid[i][jn]]
            ax_pt = (xs[i] + xs[i + 1]) / 2
            uvs = [(xs[i] / 1.0, j / segs * circ), (xs[i + 1] / 1.0, j / segs * circ),
                   (xs[i + 1] / 1.0, (j + 1) / segs * circ), (xs[i] / 1.0, (j + 1) / segs * circ)]
            mb.fc(vs, (ax_pt, yc(ax_pt), zc(ax_pt)), bark_col, 'T:bark', True, uvs)
    # zaagsneden met jaarringen: buitenrand (schors) → binnenring → middelpunt
    for i, sgn in ((0, -1), (nring - 1, 1)):
        x = xs[i]
        inner, uvo, uvi = [], [], []
        for j in range(segs):
            a = 2 * math.pi * j / segs
            r = R(x, a) * 0.9
            zr = r * math.sin(a)
            inner.append(mb.v((xend(x, zr, i) - sgn * 0.006, yc(x) + r * math.cos(a), zc(x) + zr)))
            uvo.append((0.5 + 0.48 * math.cos(a), 0.5 + 0.48 * math.sin(a)))
            uvi.append((0.5 + 0.48 * 0.9 * math.cos(a), 0.5 + 0.48 * 0.9 * math.sin(a)))
        cv = mb.v((xend(x, 0, i) - sgn * 0.006, yc(x), zc(x)))
        nrm = (sgn, 0, 0)
        for j in range(segs):
            jn = (j + 1) % segs
            mb.fn([grid[i][j], grid[i][jn], inner[jn], inner[j]], nrm, 0xffffff, 'T:endgrain',
                  uvs=[uvo[j], uvo[jn], uvi[jn], uvi[j]])
            mb.fn([inner[j], inner[jn], cv], nrm, 0xffffff, 'T:endgrain', uvs=[uvi[j], uvi[jn], (0.5, 0.5)])
    # afgebroken takstompen
    for (x0, a0, tilt, L, rr) in ((-1.55, 62, 0.5, 0.2, 0.075), (0.75, 18, -0.3, 0.2, 0.06),
                                   (2.45, 140, 0.45, 0.42, 0.07), (-2.6, 200, -0.2, 0.12, 0.05)):
        a = math.radians(a0)
        d = Vector((tilt, math.cos(a), math.sin(a))).normalized()
        base = Vector((x0, yc(x0), zc(x0)))
        u, w = frame_of(d)
        Rt = R(x0, a)
        sseg = 8
        ts = [0.5 * Rt, Rt - 0.01, Rt + 0.07, Rt + L]
        rads = [rr * 1.3, rr * 1.25, rr, rr * 0.82]
        rings = []
        for k, (t, rad) in enumerate(zip(ts, rads)):
            ring = []
            for j in range(sseg):
                b = 2 * math.pi * j / sseg
                rj = rad * (1 + 0.12 * noise.noise(Vector((x0, j * 0.7, k)) + off))
                tj = t + (rng.uniform(-0.02, 0.06) if k == len(ts) - 1 else 0)
                ring.append(mb.v(base + d * tj + (u * math.cos(b) + w * math.sin(b)) * rj))
            rings.append(ring)
        for k in range(len(rings) - 1):
            for j in range(sseg):
                jn = (j + 1) % sseg
                mid = base + d * ((ts[k] + ts[k + 1]) / 2)
                uvs = [(ts[k], j / sseg * 0.4), (ts[k + 1], j / sseg * 0.4),
                       (ts[k + 1], (j + 1) / sseg * 0.4), (ts[k], (j + 1) / sseg * 0.4)]
                mb.fc([rings[k][j], rings[k + 1][j], rings[k + 1][jn], rings[k][jn]], mid, 0xe8e2da,
                      'T:bark', True, uvs)
        tip = mb.v(base + d * (ts[-1] + 0.035))
        mid = base + d * (ts[-1] - 0.05)
        for j in range(sseg):
            jn = (j + 1) % sseg
            b0, b1 = 2 * math.pi * j / sseg, 2 * math.pi * (j + 1) / sseg
            mb.fc([rings[-1][j], rings[-1][jn], tip], mid, 0xfff4e4, 'T:endgrain',
                  uvs=[(0.5 + 0.3 * math.cos(b0), 0.5 + 0.3 * math.sin(b0)),
                       (0.5 + 0.3 * math.cos(b1), 0.5 + 0.3 * math.sin(b1)), (0.5, 0.5)])
    return mb.to_object(coll)


# ================================================================== 3. pion
def build_pion(coll):
    mb = TB('P_pionnen')
    # zwarte vierkante voet met afgeronde hoeken
    h, rc = 0.19, 0.045
    poly = []
    for cx, cy, a0 in ((h - rc, h - rc, 0), (-h + rc, h - rc, 90), (-h + rc, -h + rc, 180), (h - rc, -h + rc, 270)):
        for k in range(4):
            a = math.radians(a0 + 30 * k)
            poly.append((cx + rc * math.cos(a), cy + rc * math.sin(a)))
    extrude(mb, poly, 0.0, 0.03, RUBBER, 'mat', axis='z')
    # verhoogde rand rond de kegel
    lathe(mb, [(0.2, 0.03), (0.19, 0.042), (0.172, 0.045)], RUBBER, 'mat', segs=24, close=False)

    def r_at(z):
        return 0.158 - (0.158 - 0.032) * (z - 0.045) / (0.5 - 0.045)
    zs = [0.045, 0.08, 0.13, 0.2, 0.235, 0.29, 0.335, 0.425, 0.47, 0.5]
    prof = [(0.172, 0.045)] + [(r_at(z), z) for z in zs[1:]] + [(0.024, 0.5), (0.021, 0.47)]

    def col(cen):
        z = cen.z
        if 0.235 < z < 0.29 or 0.335 < z < 0.425:
            return 0xf1f2ee
        if z < 0.1:
            return mix(ORANJE, 0x7a4a2a, 0.35 * (1 - (z - 0.045) / 0.055))
        return ORANJE
    lathe(mb, prof, col, 'satin', segs=28, close=False)
    return mb.to_object(coll)


# ================================================================== 4. wegafzetting
def build_wegafzetting(coll):
    """Drie rood-witte hekken (2 m) op schragen naast elkaar: samen 6.6 m."""
    mb = TB('P_wegafzetting')
    rng = random.Random(41)
    z0, z1 = 0.17, 0.83
    for ui, c in enumerate((-2.2, 0.0, 2.2)):
        x0, x1 = c - 1.0, c + 1.0
        uo = rng.random()
        m = mb.mark()
        box(mb, (x0, -0.012, z0), (x1, 0.012, z1), WIT, 'T:stripes')
        for f in mb.since(m):
            f.normal_update()
            if abs(f.normal.y) > 0.9:
                mb.uv_fn([f], lambda co, x0=x0: (co.x - x0 + uo, (co.z - z0) / (z1 - z0)))
            else:
                mb.cols[f] = lin(0xd8d8d4)
                mb.uv_fn([f], lambda co: (0.02, 0.98))      # wit stuk van de textuur
        # randprofiel
        for (pa, pb) in (((x0, 0, z0), (x1, 0, z0)), ((x0, 0, z1), (x1, 0, z1)),
                         ((x0, 0, z0), (x0, 0, z1)), ((x1, 0, z0), (x1, 0, z1))):
            cyl(mb, pa, pb, 0.017, c=ZINK, k='metal', segs=6, caps=(True, True))
        # schragen (A-bok) aan beide uiteinden, buiten het paneel
        for xl in (x0 - 0.045, x1 + 0.045):
            apex = Vector((xl, 0, 0.85))
            feet = [Vector((xl, s * 0.34, 0.012)) for s in (-1, 1)]
            for f_ in feet:
                cyl(mb, apex, f_, 0.016, c=ZINK_DONKER, k='metal', segs=6)
                cbox(mb, (xl, f_.y, 0.012), (0.07, 0.1, 0.024), RUBBER, 'mat')
            zb = 0.3
            t = (0.85 - zb) / 0.85
            cyl(mb, (xl, -0.34 * t, zb), (xl, 0.34 * t, zb), 0.011, c=ZINK_DONKER, k='metal', segs=5)
            cbox(mb, (xl, 0, 0.855), (0.05, 0.06, 0.05), ZINK_DONKER, 'metal')
            # klem tussen paneel en bok
            xm = (xl + (x0 if xl < x0 else x1)) / 2
            for zz in (0.8, 0.22):
                if zz < 0.5:
                    continue
                cbox(mb, (xm, 0, zz), (abs(xl - (x0 if xl < x0 else x1)) + 0.03, 0.045, 0.05), ZINK, 'metal')
    return mb.to_object(coll)


# ================================================================== 5. dranghek
def build_dranghek(coll, banner=False):
    mb = TB('P_dranghek_banner' if banner else 'P_dranghek')
    yp, zt, rb, rt = 1.19, 1.08, 0.07, 0.019
    zbot = 0.2
    path = [(0, -yp, 0.03), (0, -yp, zt - rb)]
    for k in (1, 2):
        a = math.radians(90 * k / 3)
        path.append((0, -yp + rb - rb * math.cos(a), zt - rb + rb * math.sin(a)))
    path += [(0, -yp + rb, zt), (0, yp - rb, zt)]
    for k in (1, 2):
        a = math.radians(90 * k / 3)
        path.append((0, yp - rb + rb * math.sin(a), zt - rb + rb * math.cos(a)))
    path += [(0, yp, zt - rb), (0, yp, 0.03)]
    tube(mb, path, rt, ZINK, 'metal', segs=8, caps=(False, False))
    cyl(mb, (0, -yp, zbot), (0, yp, zbot), 0.016, c=ZINK, k='metal', segs=6, caps=(False, False))
    nb = 19
    for i in range(nb):
        y = -yp + (i + 1) * 2 * yp / (nb + 1)
        cyl(mb, (0, y, zbot), (0, y, zt), 0.0095, c=mix(ZINK, 0xa4a9ac, (i % 3) / 3), k='metal', segs=6,
            caps=(False, False))
    # platte voeten (naar beide kanten) met steekbus
    for s in (-1, 1):
        y = s * yp
        extrude(mb, [(-0.36, 0), (0.36, 0), (0.36, 0.006), (0.3, 0.012), (-0.3, 0.012), (-0.36, 0.006)],
                y - 0.03, y + 0.03, ZINK_DONKER, 'metal', axis='y')
        cyl(mb, (0, y, 0.012), (0, y, 0.13), 0.026, c=ZINK_DONKER, k='metal', segs=8)
        cbox(mb, (0, y, 0.04), (0.16, 0.008, 0.05), ZINK_DONKER, 'metal')
    # haken aan +Y, ogen aan -Y (koppeling met het volgende hek)
    for z in (0.95, 0.38):
        tube(mb, [(0, yp - 0.01, z), (0, yp + 0.04, z), (0, yp + 0.062, z - 0.018), (0, yp + 0.062, z - 0.055)],
             0.0075, ZINK, 'metal', segs=5, caps=(False, True))
        pts = [(0.022 * math.sin(2 * math.pi * k / 8), -yp - 0.03 - 0.022 * math.cos(2 * math.pi * k / 8), z - 0.03)
               for k in range(9)]
        tube(mb, pts, 0.006, ZINK, 'metal', segs=4, caps=(False, False))
        cyl(mb, (0, -yp, z - 0.03), (0, -yp - 0.01, z - 0.03), 0.009, c=ZINK, k='metal', segs=5)
    if banner:
        # reclamedoek (zonder merk): geel, groene band onderaan, twee blokken
        x = rt + 0.004
        y0, y1, b0, b1 = -1.12, 1.12, zbot - 0.01, zt + 0.01
        box(mb, (x, y0, b0), (x + 0.003, y1, b1), 0xf2f0ea, 'satin')         # achterkant = wit
        quad(mb, (x + 0.0032, y0, b0), (x + 0.0032, y1, b0), (x + 0.0032, y1, 0.42), (x + 0.0032, y0, 0.42),
             0x1d8a3e, 'satin', both=False)
        quad(mb, (x + 0.0032, y0, 0.42), (x + 0.0032, y1, 0.42), (x + 0.0032, y1, 0.455), (x + 0.0032, y0, 0.455),
             0xf4f4ee, 'satin', both=False)
        quad(mb, (x + 0.0032, y0, 0.455), (x + 0.0032, y1, 0.455), (x + 0.0032, y1, b1), (x + 0.0032, y0, b1),
             0xf6cf12, 'satin', both=False)
        for yc_ in (-0.55, 0.55):
            quad(mb, (x + 0.0036, yc_ - 0.36, 0.56), (x + 0.0036, yc_ + 0.36, 0.56), (x + 0.0036, yc_ + 0.36, 0.94),
                 (x + 0.0036, yc_ - 0.36, 0.94), 0xffffff, 'satin', both=False)
            for (ya, yb, za, zb, cc) in ((-0.3, -0.1, 0.63, 0.87, 0x1d8a3e), (-0.24, -0.16, 0.69, 0.81, 0xf6cf12),
                                         (-0.04, 0.3, 0.77, 0.85, 0x1d8a3e), (-0.04, 0.2, 0.65, 0.71, 0x1d8a3e)):
                xo = x + (0.0044 if cc == 0xf6cf12 else 0.004)
                quad(mb, (xo, yc_ + ya, za), (xo, yc_ + yb, za), (xo, yc_ + yb, zb), (xo, yc_ + ya, zb), cc, 'satin',
                     both=False)
        # tiewraps om boven- en onderbuis
        for y in (-1.05, -0.35, 0.35, 1.05):
            for z in (zt, zbot):
                cbox(mb, (rt * 0.2, y, z), (0.05, 0.012, 0.05), 0x151515, 'gloss')
    return mb.to_object(coll)


# ================================================================== 6. balise J6
def build_balise(coll):
    mb = TB('P_balise')
    rng = random.Random(61)
    sec = []
    for k in range(16):
        a = 2 * math.pi * k / 16
        ca, sa = math.cos(a), math.sin(a)
        x = 0.045 * math.copysign(abs(ca) ** (2 / 3.0), ca)
        y = 0.055 * math.copysign(abs(sa) ** (2 / 3.0), sa)
        if x < -0.02:
            x = -0.02 - (x + 0.02) * 0.4          # platte achterkant
        sec.append((x, y))
    zs = [0.0, 0.08, 0.66, 0.66, 0.86, 0.86]
    cols = [0xb9b6ad, 0xf3f3ef, 0xf3f3ef, 0x141414, 0x141414]

    def ztop(x):
        return 1.0 - 0.045 * (x + 0.02) / 0.065
    rings = []
    for z in zs:
        rings.append([mb.v((x, y, z)) for x, y in sec])
    rings.append([mb.v((x, y, ztop(x))) for x, y in sec])
    cols.append(0xf3f3ef)
    for i in range(len(rings) - 1):
        if zs[i] == (zs[i + 1] if i + 1 < len(zs) else -1):
            continue
        c = cols[i] if i < 5 else 0xf3f3ef
        for j in range(16):
            jn = (j + 1) % 16
            mb.fc([rings[i][j], rings[i][jn], rings[i + 1][jn], rings[i + 1][j]], (0, 0, 0.5), c,
                  'satin', True)
    mb.fn(rings[-1], (0.5, 0, 1), 0xf3f3ef, 'satin')
    # reflectoren op de zijden die naar het verkeer kijken (−Y rood, +Y wit)
    for s, c in ((-1, 0xd0201a), (1, 0xe9e9e4)):
        y = s * 0.0555
        box(mb, (-0.017, min(y, y + s * 0.006), 0.69), (0.017, max(y, y + s * 0.006), 0.83), c, 'gloss')
    grass_tuft(mb, (0, 0, 0), rng, n=10, h=0.2, spread=0.08)
    return mb.to_object(coll)


# ================================================================== 7. kilometerpaal
def build_kmpaal(coll):
    mb = TB('P_kmpaal')
    rng = random.Random(71)
    W, D, Hb, Rc = 0.2, 0.11, 0.58, 0.2
    poly = [(-W, 0.0), (W, 0.0), (W, Hb)]
    for k in range(1, 12):
        a = math.pi * k / 12
        poly.append((W * math.cos(a), Hb + Rc * math.sin(a)))
    poly.append((-W, Hb))
    H = Hb + Rc
    for s in (-1, 1):
        vs = [mb.v((x, s * D, z)) for x, z in poly]
        uvs = [(((x + W) if s < 0 else (W - x)) / (2 * W), z / H) for x, z in poly]
        mb.fn(vs, (0, s, 0), WIT, 'T:borne', uvs=uvs)
    n = len(poly)
    for i in range(n):
        a, b = poly[i], poly[(i + 1) % n]
        if a[1] == 0 and b[1] == 0:
            continue
        c = ROOD if min(a[1], b[1]) >= Hb - 1e-6 else 0xeeede6
        vs = [mb.v((a[0], -D, a[1])), mb.v((b[0], -D, b[1])), mb.v((b[0], D, b[1])), mb.v((a[0], D, a[1]))]
        mb.fc(vs, (0, 0, Hb * 0.6), c, 'satin', smooth=min(a[1], b[1]) >= Hb - 1e-6)
    # betonnen voetstuk
    box(mb, (-0.25, -0.15, -0.02), (0.25, 0.15, 0.035), 0x9b988f, 'mat')
    for p in ((0.24, 0.12), (-0.22, -0.14), (0.2, -0.16)):
        grass_tuft(mb, (p[0], p[1], 0), rng, n=7, h=0.18, spread=0.05)
    return mb.to_object(coll)


# ================================================================== 8. vangrail
def build_vangrail(coll):
    mb = TB('P_vangrail')
    L = 2.0
    zc, a, t = 0.595, 0.04, 0.003
    xr = 0.08                      # middenlijn van de planken
    mid = []
    N = 25
    for k in range(N):
        zz = -0.155 + 0.31 * k / (N - 1)
        mid.append((xr - a * math.cos(2 * math.pi * zz / 0.155), zc + zz))
    # omgezette lipjes aan boven- en onderrand
    mid = [(mid[0][0] - 0.012, mid[0][1] + 0.004)] + mid + [(mid[-1][0] - 0.012, mid[-1][1] - 0.004)]
    # dikte: offset langs de normaal
    front, back = [], []
    for k in range(len(mid)):
        p0 = Vector(mid[max(k - 1, 0)])
        p1 = Vector(mid[min(k + 1, len(mid) - 1)])
        d = (p1 - p0).normalized()
        nx, nz = d.y, -d.x
        front.append((mid[k][0] + nx * t / 2, mid[k][1] + nz * t / 2))
        back.append((mid[k][0] - nx * t / 2, mid[k][1] - nz * t / 2))
    if sum(f[0] - b[0] for f, b in zip(front, back)) < 0:
        front, back = back, front
    rnd = random.Random(81)

    def rail_col(cen):
        n = noise.noise(Vector((cen.y * 0.8, cen.z * 3, 1.7)))
        return mix(ZINK, 0x8d9396, max(0, min(1, 0.5 + n)))

    for side, prof in ((1, front), (-1, back)):
        for k in range(len(prof) - 1):
            vs = [mb.v((prof[k][0], -L + 0.002, prof[k][1])), mb.v((prof[k + 1][0], -L + 0.002, prof[k + 1][1])),
                  mb.v((prof[k + 1][0], L - 0.002, prof[k + 1][1])), mb.v((prof[k][0], L - 0.002, prof[k][1]))]
            mid_x = (prof[k][0] + prof[k + 1][0]) / 2
            mb.fc(vs, (mid_x - side, 0, (prof[k][1] + prof[k + 1][1]) / 2), rail_col, 'metal', True)
    for k in (0, len(front) - 1):
        vs = [mb.v((front[k][0], -L + 0.002, front[k][1])), mb.v((back[k][0], -L + 0.002, back[k][1])),
              mb.v((back[k][0], L - 0.002, back[k][1])), mb.v((front[k][0], L - 0.002, front[k][1]))]
        mb.fn(vs, (0, 0, 1 if k else -1), ZINK, 'metal')
    for y in (-L + 0.002, L - 0.002):
        for k in range(len(front) - 1):
            vs = [mb.v((front[k][0], y, front[k][1])), mb.v((front[k + 1][0], y, front[k + 1][1])),
                  mb.v((back[k + 1][0], y, back[k + 1][1])), mb.v((back[k][0], y, back[k][1]))]
            mb.fn(vs, (0, 1 if y > 0 else -1, 0), ZINK, 'metal')
    # palen (C-profiel) met afstandhouder en bouten; voegen liggen op een paal
    for yp in (-L + 0.06, 0.0):
        px = -0.16
        cprof = [(px - 0.05, -0.05), (px + 0.05, -0.05), (px + 0.05, -0.044), (px - 0.044, -0.044),
                 (px - 0.044, 0.044), (px + 0.05, 0.044), (px + 0.05, 0.05), (px - 0.05, 0.05)]
        extrude(mb, [(x, y + yp) for x, y in cprof], 0.0, 0.72, ZINK_DONKER, 'metal', axis='z')
        box(mb, (px + 0.05, yp - 0.035, 0.5), (xr - a - 0.002, yp + 0.035, 0.69), ZINK_DONKER, 'metal')
        for dz in (-0.012, 0.012):
            cyl(mb, (xr - a, yp + dz * 2.5, zc), (xr - a + 0.012, yp + dz * 2.5, zc), 0.011, c=0x9a9fa2,
                k='metal', segs=6)
    # reflector op de rail
    box(mb, (xr + a + 0.002, -1.02, zc + 0.03), (xr + a + 0.006, -0.98, zc + 0.09), 0xe08a1a, 'gloss')
    for yp in (-L + 0.06, 0.0):
        grass_tuft(mb, (-0.16, yp, 0), rnd, n=9, h=0.22, spread=0.07)
    return mb.to_object(coll)


# ================================================================== 9. houten hek
def build_hek_hout(coll):
    mb = TB('P_hek_hout')
    rng = random.Random(91)
    L = 2.0
    for yp in (-L + 0.07, 0.0):
        m = mb.mark()
        lean = rng.uniform(-0.03, 0.03)
        tube(mb, [(-0.02, yp, 0.0), (-0.02 + lean * 0.5, yp, 0.6), (-0.02 + lean, yp + lean * 0.3, 1.12)],
             [0.068, 0.065, 0.06], 0xffffff, 'T:wood', segs=8, caps=(False, True), smooth=True)
        f = mb.since(m)
        mb.uv_fn(f, lambda co, yp=yp: (co.z, math.atan2(co.y - yp, co.x + 0.02) * 0.065 + 0.3 * yp))
        grass_tuft(mb, (-0.02, yp, 0), rng, n=11, h=0.28, spread=0.09)
    for zr in (0.35, 0.65, 0.95):
        m = mb.mark()
        dz0, dz1 = rng.uniform(-0.015, 0.015), rng.uniform(-0.015, 0.015)
        x0 = 0.05
        pts = [(x0, -L + 0.003, zr + dz0), (x0, L - 0.003, zr + dz1)]
        # plank 0.12 × 0.025 met licht verloop
        h2, t = 0.06, 0.0125
        P = [mb.v((x0 - t, pts[0][1], pts[0][2] - h2)), mb.v((x0 + t, pts[0][1], pts[0][2] - h2)),
             mb.v((x0 + t, pts[0][1], pts[0][2] + h2)), mb.v((x0 - t, pts[0][1], pts[0][2] + h2)),
             mb.v((x0 - t, pts[1][1], pts[1][2] - h2)), mb.v((x0 + t, pts[1][1], pts[1][2] - h2)),
             mb.v((x0 + t, pts[1][1], pts[1][2] + h2)), mb.v((x0 - t, pts[1][1], pts[1][2] + h2))]
        cen = (x0, 0, zr)
        tint = rng.choice([0xffffff, 0xf0ece4, 0xe6e2da])
        for idx in ((0, 1, 2, 3), (4, 5, 6, 7), (0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)):
            mb.fc([P[i] for i in idx], cen, tint, 'T:wood')
        mb.uv_box(mb.since(m), grain=1, scale=1.0, off=(rng.random(), rng.random()))
        # spijkerkoppen
        for yp in (-L + 0.07, 0.0):
            cbox(mb, (x0 + t + 0.002, yp, zr + (dz0 + dz1) / 2), (0.004, 0.012, 0.012), 0x3a3633, 'metal')
    return mb.to_object(coll)


# ================================================================== 10. stenen muur
def jbox(mb, c0, c1, rng, jit, centre_bulge=None, col=0xffffff, k='T:stone', skip=(), top_jit=0.0):
    """Verstoord blok (8 hoeken); centre_bulge = (as, teken, uitstulping) maakt
    van dat vlak een piramide (bolle steen). skip = vlakken die weg mogen."""
    x0, y0, z0 = c0
    x1, y1, z1 = c1
    P = []
    for (x, y, z) in ((x0, y0, z0), (x1, y0, z0), (x1, y1, z0), (x0, y1, z0),
                      (x0, y0, z1), (x1, y0, z1), (x1, y1, z1), (x0, y1, z1)):
        P.append(mb.v((x + rng.uniform(-jit, jit), y + rng.uniform(-jit, jit),
                       z + rng.uniform(-jit, jit) + (rng.uniform(-top_jit, top_jit) if z == z1 else 0))))
    cen = Vector(((x0 + x1) / 2, (y0 + y1) / 2, (z0 + z1) / 2))
    faces = {'-z': (0, 3, 2, 1), '-y': (0, 1, 5, 4), '+x': (1, 2, 6, 5), '+y': (2, 3, 7, 6), '-x': (3, 0, 4, 7),
             '+z': (4, 5, 6, 7)}
    for key, idx in faces.items():
        if key in skip:
            continue
        vs = [P[i] for i in idx]
        if centre_bulge and centre_bulge[0] == key:
            fc = sum((vv.co for vv in vs), Vector()) / 4
            ax = {'x': Vector((1, 0, 0)), 'y': Vector((0, 1, 0)), 'z': Vector((0, 0, 1))}[key[1]]
            sgn = 1 if key[0] == '+' else -1
            cv = mb.v(fc + ax * sgn * centre_bulge[1])
            for i in range(4):
                mb.fc([vs[i], vs[(i + 1) % 4], cv], cen, col, k)
        else:
            mb.fc(vs, cen, col, k)


def build_stenen_muur(coll):
    mb = TB('P_stenen_muur')
    rng = random.Random(101)
    L, Hs = 2.0, 0.72

    def xf(z):
        return 0.30 - 0.05 * z / Hs     # licht taps (batter)
    tints = (0xe2dccd, 0xd2c8b4, 0xbdb6a8, 0xd9c7a2, 0xaeaaa2, 0xcfc4b0, 0xc4b59a, 0xe6dfd2)
    # donkere kern zodat de voegen schaduw tonen
    extrude(mb, [(-xf(0) + 0.04, 0), (xf(0) - 0.04, 0), (xf(Hs) - 0.03, Hs + 0.02), (-xf(Hs) + 0.03, Hs + 0.02)],
            -L + 0.004, L - 0.004, 0x2b2823, 'mat', axis='y')
    m_all = mb.mark()
    for s in (-1, 1):
        z = 0.0
        while z < Hs - 0.02:
            h = rng.uniform(0.12, 0.2) if z < 0.25 else rng.uniform(0.09, 0.17)
            if Hs - (z + h) < 0.08:
                h = Hs - z
            y = -L
            while y < L - 1e-6:
                w = rng.uniform(0.18, 0.44) * (h / 0.14) ** 0.4
                if L - (y + w) < 0.13:
                    w = L - y
                g0 = 0.004 if y <= -L + 1e-6 else 0.009
                g1 = 0.004 if y + w >= L - 1e-6 else 0.009
                zm = z + h / 2
                xfront = xf(zm) + rng.uniform(-0.012, 0.018)
                tint = rng.choice(tints)
                if zm < 0.15:
                    tint = mix(tint, 0x6f6a55, 0.35)
                xa, xb = (0.02, xfront) if s > 0 else (-xfront, -0.02)
                m = mb.mark()
                jbox(mb, (xa, y + g0, z + 0.008), (xb, y + w - g1, z + h - 0.008), rng, 0.008,
                     centre_bulge=('+x' if s > 0 else '-x', rng.uniform(0.012, 0.03)), col=tint,
                     skip=('-x',) if s > 0 else ('+x',))
                mb.uv_box(mb.since(m), grain=1, scale=0.6, off=(rng.random(), rng.random()))
                y += w
            z += h
    # deklaag: rechtop gezette platte stenen, licht scheef, bemost
    y = -L
    while y < L - 1e-6:
        th = rng.uniform(0.05, 0.11)
        if L - (y + th) < 0.04:
            th = L - y
        hh = rng.uniform(0.13, 0.19)
        ww = xf(Hs) + rng.uniform(-0.02, 0.02)
        lean = rng.uniform(-7, 7)
        tint = rng.choice(tints)
        m = mb.mark()
        mb.at((0, y + th / 2, Hs), rx=lean)
        jbox(mb, (-ww, -th / 2 + 0.004, 0.0), (ww, th / 2 - 0.004, hh), rng, 0.007, col=tint, skip=('-z',),
             top_jit=0.025)
        mb.pop()
        fs = mb.since(m)
        mb.uv_box(fs, grain=0, scale=0.6, off=(rng.random(), rng.random()))
        for f in fs:
            f.normal_update()
            if f.normal.z > 0.5:
                mb.cols[f] = lin(mix(tint, rng.choice([0x7d9448, 0x8ea456, 0x6e8a3e]), rng.uniform(0.55, 0.9)))
            elif rng.random() < 0.3:
                mb.cols[f] = lin(mix(tint, 0x8ea456, 0.3))
        y += th
    # mospollen tussen de dekstenen en onderaan
    for _ in range(6):
        yy = rng.uniform(-1.8, 1.8)
        blob(mb, (rng.uniform(-0.15, 0.15), yy, Hs + 0.03), 0.07, rng.choice([0x5f7a2e, 0x6f8a36, 0x56702a]),
             'mat', subdiv=1, amp=0.3, squash=0.45, seed=rng.randint(0, 99))
    for _ in range(5):
        s = rng.choice([-1, 1])
        grass_tuft(mb, (s * (xf(0) + 0.03), rng.uniform(-1.9, 1.9), 0), rng, n=8, h=0.24, spread=0.08)
    return mb.to_object(coll)


# ================================================================== 11. ronde baal
def build_rondebaal(coll, wrapped=False):
    mb = TB('P_rondebaal_wit' if wrapped else 'P_rondebaal')
    rng = random.Random(111 + wrapped)
    R = 0.76 if wrapped else 0.75
    hw = 0.61 if wrapped else 0.6
    zc = R - 0.025
    segs = 32
    prof = [(R - 0.2, -hw), (R - 0.09, -hw + 0.005), (R - 0.035, -hw + 0.025), (R - 0.008, -hw + 0.07),
            (R, -hw + 0.2), (R + 0.006, 0.0), (R, hw - 0.2), (R - 0.008, hw - 0.07), (R - 0.035, hw - 0.025),
            (R - 0.09, hw - 0.005), (R - 0.2, hw)]
    off = Vector((5.1, 2.2, 9.3))

    def pos(r, ax, a):
        p = Vector((ax, math.cos(a), math.sin(a)))
        if wrapped:
            dr = 0.006 * noise.noise(p * 3 + off) + (0.003 * math.sin(a * 14) if abs(ax) > hw - 0.03 else 0)
        else:
            dr = 0.014 * noise.noise(p * 2.5 + off) + 0.006 * noise.noise(p * 9 + off)
        rr = r + dr
        z = zc + rr * math.sin(a)
        if z < 0.03:
            z = 0.03 - (0.03 - z) * 0.3     # afgeplat waar hij op de grond rust
        return Vector((ax, rr * math.cos(a), z))
    rings = [[mb.v(pos(r, ax, 2 * math.pi * j / segs)) for j in range(segs)] for r, ax in prof]
    if wrapped:
        col, kind = 0xe2e3dd, 'gloss'
    else:
        col, kind = 0xffffff, 'T:straw'
    circ = 2 * math.pi * R
    for i in range(len(prof) - 1):
        for j in range(segs):
            jn = (j + 1) % segs
            vs = [rings[i][j], rings[i + 1][j], rings[i + 1][jn], rings[i][jn]]
            uvs = [(j / segs * circ / 0.6, prof[i][1] / 0.6), (j / segs * circ / 0.6, prof[i + 1][1] / 0.6),
                   ((j + 1) / segs * circ / 0.6, prof[i + 1][1] / 0.6), ((j + 1) / segs * circ / 0.6, prof[i][1] / 0.6)]
            mb.fc(vs, (0, 0, zc), col, kind, True, uvs)
    for i, s in ((0, -1), (len(prof) - 1, 1)):
        ax = prof[i][1]
        # kopse kant: tussenring + middelpunt; folie bolt iets op, stro zakt iets in
        d1, d2 = (0.012, 0.02) if wrapped else (-0.004, -0.01)
        rm = (R - 0.2) * 0.5
        mid = [mb.v((ax + s * (d1 + (0.003 * math.sin(9 * 2 * math.pi * j / segs) if wrapped else 0)),
                     rm * math.cos(2 * math.pi * j / segs), zc + rm * math.sin(2 * math.pi * j / segs)))
               for j in range(segs)]
        cv = mb.v((ax + s * d2, 0, zc))
        kk = 'gloss' if wrapped else 'T:spiral'

        def euv(vv):
            return (0.5 + vv.co.y / (2 * R * 1.02), 0.5 + (vv.co.z - zc) / (2 * R * 1.02))
        for j in range(segs):
            jn = (j + 1) % segs
            for vs in ([rings[i][j], rings[i][jn], mid[jn], mid[j]], [mid[j], mid[jn], cv]):
                mb.fn(vs, (s, 0, 0), col, kk, True, [euv(vv) for vv in vs])
    if wrapped:
        # naad van de folie
        tube(mb, [pos(R + 0.002, -hw + 0.07, a) for a in np.linspace(0.3, 2.6, 8)] , 0.004, 0xd8d8d2, 'gloss',
             segs=4, caps=(False, False))
    else:
        # netwikkel-randje en losse plukjes
        for _ in range(10):
            a = rng.uniform(0.2, math.pi - 0.2)
            ax = rng.uniform(-hw + 0.05, hw - 0.05)
            base = pos(R - 0.01, ax, a)
            n = (base - Vector((ax, 0, zc))).normalized()
            for _k in range(3):
                d = (n * 0.5 + Vector((rng.uniform(-0.3, 0.3), rng.uniform(-1, 1), rng.uniform(-1, 1))) * 0.6).normalized()
                L = rng.uniform(0.05, 0.1)
                perp = d.cross(n).normalized() * 0.008
                tip = base + d * L
                u0 = rng.random()
                for flip in (False, True):
                    vs = [mb.v(base - perp), mb.v(base + perp), mb.v(tip)]
                    uvs = [(u0, 0.2), (u0 + 0.03, 0.2), (u0 + 0.3, 0.21)]
                    if flip:
                        vs, uvs = vs[::-1], uvs[::-1]
                    f = mb.face(vs, 0xfff0cc, 'T:straw')
                    for lp, uv in zip(f.loops, uvs):
                        lp[mb.uvl].uv = uv
    return mb.to_object(coll)


# ================================================================== 12. vlaggenmast
def build_tricolore(coll):
    mb = TB('P_tricolore_mast')
    rng = random.Random(121)
    box(mb, (-0.25, -0.25, -0.02), (0.25, 0.25, 0.06), 0xa29e95, 'mat')
    cyl(mb, (0, 0, 0.06), (0, 0, 0.1), 0.09, c=0x9ea3a6, k='metal', segs=12)
    lathe(mb, [(0.048, 0.1), (0.046, 2.0), (0.04, 4.0), (0.032, 6.0), (0.0, 6.0)], 0xd2d5d8, 'metal', segs=12)
    sphere(mb, (0, 0, 6.06), 0.055, 0xd9dcdf, 'metal', segs=12, rings=8)
    cyl(mb, (0, 0, 5.97), (0, 0, 6.01), 0.05, c=0xbfc3c6, k='metal', segs=10)
    # vallijn
    tube(mb, [(0.0, 0.045, 5.98), (0.0, 0.045, 5.86), (0.0, 0.05, 4.84), (0.0, 0.045, 1.3)], 0.003, 0xf2f2ee,
         'satin', segs=3, caps=(False, False))
    cbox(mb, (0.0, 0.04, 1.28), (0.02, 0.02, 0.1), 0x8c9194, 'metal')
    # vlag 1.5 × 1.0 (blauw aan de mast), wapperend naar +Y, met echte dikte
    nu, nv = 18, 8
    ztop, th = 5.85, 0.0035

    def S(s, t):
        y = 0.055 + s * 1.43
        x = (0.12 * s ** 0.85 * math.sin(2 * math.pi * 1.25 * s - 0.6 + 0.8 * t)
             + 0.025 * s * math.sin(2 * math.pi * 3.1 * s + 1.7 * t))
        z = ztop - t * 1.0 - 0.09 * s ** 1.6 * (0.5 + 0.5 * t) + 0.015 * s * math.sin(2 * math.pi * 2 * s + 1.0)
        return Vector((x, y, z))
    P = [[S(i / nu, j / nv) for j in range(nv + 1)] for i in range(nu + 1)]
    N = [[None] * (nv + 1) for _ in range(nu + 1)]
    for i in range(nu + 1):
        for j in range(nv + 1):
            du = P[min(i + 1, nu)][j] - P[max(i - 1, 0)][j]
            dv = P[i][min(j + 1, nv)] - P[i][max(j - 1, 0)]
            N[i][j] = du.cross(dv).normalized()
    F =[[mb.v(P[i][j] + N[i][j] * th) for j in range(nv + 1)] for i in range(nu + 1)]
    B = [[mb.v(P[i][j] - N[i][j] * th) for j in range(nv + 1)] for i in range(nu + 1)]

    def fcol(i):
        s = (i + 0.5) / nu
        return 0x1d3f9a if s < 1 / 3 else (0xf4f4f2 if s < 2 / 3 else 0xe0303a)
    for i in range(nu):
        for j in range(nv):
            nn = (N[i][j] + N[i + 1][j + 1])
            mb.fn([F[i][j], F[i + 1][j], F[i + 1][j + 1], F[i][j + 1]], nn, fcol(i), 'mat', True)
            mb.fn([B[i][j], B[i + 1][j], B[i + 1][j + 1], B[i][j + 1]], -nn, fcol(i), 'mat', True)
    # randen dichtnaaien
    for i in range(nu):
        for j, d in ((0, Vector((0, 0, 1))), (nv, Vector((0, 0, -1)))):
            mb.fn([F[i][j], F[i + 1][j], B[i + 1][j], B[i][j]], d, fcol(i), 'mat')
    for j in range(nv):
        for i, d in ((0, Vector((0, -1, 0))), (nu, Vector((0, 1, 0)))):
            mb.fn([F[i][j], F[i][j + 1], B[i][j + 1], B[i][j]], d, fcol(min(i, nu - 1)), 'mat')
    # klemmen aan de mast
    for z in (ztop - 0.02, ztop - 0.98):
        cyl(mb, (0, 0.03, z), (0, 0.06, z), 0.008, c=0x9aa0a4, k='metal', segs=5)
    return mb.to_object(coll)


BUILDERS = [
    ('P_hooibalen', build_hooibalen),
    ('P_boomstam', build_boomstam),
    ('P_pionnen', build_pion),
    ('P_wegafzetting', build_wegafzetting),
    ('P_dranghek', lambda c: build_dranghek(c, False)),
    ('P_dranghek_banner', lambda c: build_dranghek(c, True)),
    ('P_balise', build_balise),
    ('P_kmpaal', build_kmpaal),
    ('P_vangrail', build_vangrail),
    ('P_hek_hout', build_hek_hout),
    ('P_stenen_muur', build_stenen_muur),
    ('P_rondebaal', lambda c: build_rondebaal(c, False)),
    ('P_rondebaal_wit', lambda c: build_rondebaal(c, True)),
    ('P_tricolore_mast', build_tricolore),
]
OBSTACLES = {'P_hooibalen', 'P_boomstam', 'P_pionnen', 'P_wegafzetting'}
# doelhoogte (m) per model voor de preview-camera
TARGET_Z = {'P_tricolore_mast': 3.2, 'P_pionnen': 0.25, 'P_balise': 0.5, 'P_kmpaal': 0.4}


# ================================================================== export / preview
def export_props(objs, path):
    """Als lib.export_glb, maar mét UV's en ingebedde JPEG-texturen."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    sel = set()

    def add(o):
        sel.add(o)
        for ch in o.children:
            add(ch)
    for o in objs:
        add(o)
    bpy.context.view_layer.update()
    for o in bpy.context.view_layer.objects:
        o.select_set(o in sel)
    kw = dict(filepath=path, export_format='GLB', use_selection=True, export_apply=True, export_yup=True,
              export_extras=True, export_cameras=False, export_lights=False, export_texcoords=True,
              export_normals=True, export_vertex_color='ACTIVE', export_animations=False,
              export_materials='EXPORT', export_image_format='JPEG')
    try:
        bpy.ops.export_scene.gltf(**kw, export_jpeg_quality=82)
    except TypeError:
        bpy.ops.export_scene.gltf(**kw)
    return os.path.getsize(path)


def extents(o):
    xs = [v.co for v in o.data.vertices]
    return [(min(c[i] for c in xs), max(c[i] for c in xs)) for i in range(3)]


def preview_grounds(coll):
    g = MB('PrevGrass')
    box(g, (-40, -40, -0.05), (40, 40, -0.002), 0x6e9a4a)
    road = MB('PrevRoadMid')
    box(road, (-3.6, -40, -0.04), (3.6, 40, 0.0), 0x55575c)
    side = MB('PrevRoadSide')
    box(side, (0.9, -40, -0.04), (8.1, 40, 0.0), 0x55575c)
    return g.to_object(coll), road.to_object(coll), side.to_object(coll)


def parse_args():
    argv = sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else []
    opts = {'render': None, 'only': None, 'export': True}
    i = 0
    while i < len(argv):
        a = argv[i]
        if a == '--render':
            nxt = argv[i + 1] if i + 1 < len(argv) and not argv[i + 1].startswith('--') else None
            opts['render'] = nxt or os.path.join(tempfile.gettempdir(), 'props')
            i += 1 if nxt else 0
        elif a == '--only':
            opts['only'] = argv[i + 1].split(',')
            i += 1
        elif a == '--no-export':
            opts['export'] = False
        i += 1
    if opts['only']:
        opts['export'] = False
    return opts


def combine(paths, out):
    """Plakt previews naast elkaar tot één PNG."""
    imgs = [bpy.data.images.load(p) for p in paths]
    arrs = []
    for im in imgs:
        w, h = im.size
        a = np.empty(w * h * 4, np.float32)
        im.pixels.foreach_get(a)
        arrs.append(a.reshape(h, w, 4))
    big = np.concatenate(arrs, axis=1)
    h, w = big.shape[:2]
    out_img = bpy.data.images.new('combo', w, h, alpha=False)
    out_img.pixels.foreach_set(big.ravel())
    out_img.filepath_raw = out
    out_img.file_format = 'PNG'
    out_img.save()
    for im in imgs + [out_img]:
        bpy.data.images.remove(im)
    for p in paths:
        os.remove(p)


def main():
    opts = parse_args()
    coll = reset()
    make_textures()
    roots = []
    for name, fn in BUILDERS:
        if opts['only'] and name not in opts['only']:
            continue
        o = fn(coll)
        assert o.name == name, o.name
        roots.append(o)
    total = 0
    for o in roots:
        (x0, x1), (y0, y1), (z0, z1) = extents(o)
        t = stats([o])
        total += t
        print(f'{o.name:18s} x {x0:6.2f}..{x1:5.2f}  y {y0:6.2f}..{y1:5.2f}  z {z0:5.2f}..{z1:5.2f}  '
              f'{t:5d} tris  mats {[m.name for m in o.data.materials]}')
    print(f'totaal {total} tris')
    if opts['export']:
        size = export_props(roots, OUT_PATH)
        print(f'GLB: {OUT_PATH} ({size / 1024:.0f} kB)')
    if opts['render']:
        os.makedirs(opts['render'], exist_ok=True)
        for m in bpy.data.materials:
            m.use_backface_culling = True
        grass, road_mid, road_side = preview_grounds(coll)
        for o in roots:
            for p in roots:
                p.hide_render = p is not o
            obst = o.name in OBSTACLES
            road_mid.hide_render = not obst
            road_side.hide_render = obst
            tz = TARGET_Z.get(o.name, 0.45)
            if obst:
                views = [((0.9, -4.0, 1.5), (0, 0, tz), 40), ((1.4, -12.0, 1.5), (0, 0, tz), 40)]
            elif o.name == 'P_tricolore_mast':
                views = [((4.5, -6.5, 1.5), (0, 0.6, tz), 28), ((7.0, -13.0, 1.5), (0, 0.6, tz), 35)]
            else:
                views = [((3.2, -2.4, 1.5), (0, 0, tz), 40), ((5.0, -11.0, 1.5), (0, 0, tz), 40)]
            if o.name == 'P_boomstam':      # detail: zaagsnede met jaarringen
                views.append(((5.2, -1.6, 1.0), (3.6, 0, 0.3), 40))
            parts = []
            for k, (loc, tgt, lens) in enumerate(views):
                p = os.path.join(opts['render'], f'_{o.name}_{k}.png')
                render(p, loc=loc, target=tgt, lens=lens, res=(800, 560))
                parts.append(p)
            combine(parts, os.path.join(opts['render'], f'{o.name}.png'))


main()
