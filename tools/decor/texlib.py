"""Textuur- en materiaalbibliotheek voor de gebouwen (build_buildings.py).

Wat hier zit:
  1. Generatoren voor naadloos tegelbare PBR-textures (numpy, periodiek per
     constructie: ruis via FFT, metselverbanden met wrap-around). Per oppervlak
     een albedo (sRGB), een normaalkaart (OpenGL, +Y = +v) en een
     metallic-roughness-kaart (G = ruwheid, B = metallic, zoals glTF).
  2. TMB: een MB (lib.py) die per vlak ook een OPPERVLAK onthoudt (pleister,
     steen, pannen …), optioneel expliciete UV's en vuil-factoren per hoekpunt.
  3. to_object_tex: maakt van een TMB een object met
       - grote muur- en dakvlakken opgeknipt in een raster (hoekpunten voor
         vuil en macro-variatie),
       - UV's in WERELDMETERS (box/vlak-projectie; dakpannen langs de helling,
         rijen op gelijke hoogte over alle dakvlakken),
       - vertexkleur = tint (kleur / gemiddelde textuurkleur) × verwering
         (ingebakken occlusie onder overstekken, vuil onderaan, vlekken),
       - één gedeeld materiaal per oppervlak (texture × vertexkleur).

Textures worden gecachet in TEX_DIR (buiten de repo) en bij export in de GLB
ingebed. Versie ophogen (TEX_VERSION) of --retex dwingt opnieuw genereren af.
"""
import json
import math
import os
import random
import tempfile
from contextlib import contextmanager

import bmesh
import bpy
import numpy as np
from mathutils import Vector, noise as mnoise
from mathutils.bvhtree import BVHTree

from lib import MB, lin

TEX_VERSION = 9
TEX_DIR = os.environ.get('BLD_TEX_DIR', os.path.join(tempfile.gettempdir(), 'fiets_bld_tex'))

# meters per textuurtegel (u, v). None = expliciete UV's (0..1 per tegel).
TILE = {
    'plaster': 3.0, 'stone': 3.0, 'ashlar': 3.0, 'brick': 2.1, 'timber': 2.0,
    'tile_flat': 2.0, 'tile_barrel': 1.0, 'slate': 2.0, 'planks': 2.4, 'paint': 1.0,
    'shutter': 1.0, 'concrete': 3.0, 'glass': 1.0,
}
TEXTURED = set(TILE)
# resolutie per set (glas/luiken/verf zijn klein of ver weg)
RES = {'paint': 512, 'shutter': 512, 'glass': 512}
WALLS = {'plaster', 'stone', 'ashlar', 'brick', 'planks', 'concrete'}
ROOFS = {'tile_flat', 'tile_barrel', 'slate'}
# rastercel (m) voor het opknippen: (horizontaal, langs v)
CELL = {s: (1.2, 0.6) for s in WALLS}
CELL.update({s: (1.6, 1.0) for s in ROOFS})
# sterkte normaalkaart (glTF normalTexture.scale)
NSTR = {'plaster': 1.0, 'stone': 1.0, 'ashlar': 0.8, 'brick': 1.0, 'timber': 1.0, 'tile_flat': 1.0,
        'tile_barrel': 1.0, 'slate': 0.9, 'planks': 1.0, 'paint': 0.6, 'shutter': 1.0, 'concrete': 0.8}
# vaste waarden voor oppervlakken zonder textuur (ruwheid, metallic)
PLAIN = {'metal': (0.55, 0.75), 'misc': (0.75, 0.0)}


# ====================================================================== numpy-hulp

def _grid(n):
    j, i = np.mgrid[0:n, 0:n].astype(np.float32)
    return (i + 0.5) / n, (j + 0.5) / n       # X = u, Y = v (rij 0 = ONDER)


def _freqs(n):
    return (np.fft.fftfreq(n) * n).astype(np.float32)[:, None], (np.fft.rfftfreq(n) * n).astype(np.float32)[None, :]


def ruis(rng, n, freq, aniso=(1.0, 1.0), rot=0.0):
    """Periodieke gladde ruis (gem. 0, std 1), schaal `freq` cycli per tegel.
    aniso=(ax, ay): kleiner = gladder in die richting; rot in graden."""
    fy, fx = _freqs(n)
    c, s = math.cos(math.radians(rot)), math.sin(math.radians(rot))
    a = fx * c + fy * s
    b = -fx * s + fy * c
    G = np.exp(-0.5 * ((a / (freq * aniso[0])) ** 2 + (b / (freq * aniso[1])) ** 2))
    w = rng.standard_normal((n, n)).astype(np.float32)
    r = np.fft.irfft2(np.fft.rfft2(w) * G, s=(n, n)).astype(np.float32)
    r -= r.mean()
    sd = r.std()
    return r / sd if sd > 0 else r


def fbm(rng, n, freq, octaves=4, gain=0.5, aniso=(1.0, 1.0), rot=0.0):
    tot = np.zeros((n, n), np.float32)
    amp = 1.0
    for k in range(octaves):
        f = freq * 2 ** k
        if f > n / 2:
            break
        tot += amp * ruis(rng, n, f, aniso, rot)
        amp *= gain
    tot -= tot.mean()
    return tot / max(tot.std(), 1e-6)


def blur(a, sigma):
    if sigma <= 0:
        return a
    n = a.shape[0]
    fy, fx = _freqs(n)
    G = np.exp(-2 * math.pi ** 2 * sigma ** 2 * (fx ** 2 + fy ** 2) / n ** 2)
    if a.ndim == 3:
        return np.stack([blur(a[..., i], sigma) for i in range(a.shape[2])], -1)
    return np.fft.irfft2(np.fft.rfft2(a) * G, s=a.shape).astype(np.float32)


def sstep(a, b, x):
    t = np.clip((x - a) / (b - a), 0.0, 1.0)
    return t * t * (3 - 2 * t)


def pal(*hexes):
    return np.array([lin(h) for h in hexes], np.float32)


def rows_px(rng, n, tile, hmin, hmax):
    """Willekeurige rijhoogtes (m) die samen precies de tegel vullen → px."""
    hs = []
    while sum(hs) < tile:
        hs.append(rng.uniform(hmin, hmax))
    hs = np.array(hs) * tile / sum(hs)
    edges = np.round(np.concatenate([[0], np.cumsum(hs)]) / tile * n).astype(int)
    return [int(e) for e in np.diff(edges) if e > 0]


def courses(rng, n, rows, mean_w, jit=0.4, stagger=False, row_jit=0.0):
    """Metselverband: rijen (px-hoogtes, som n) met blokken van wisselende
    breedte (som n per rij, dus periodiek). Per pixel: blok-id, lokale
    coördinaten lx/ly (px vanaf links/onder), blokmaten bw/bh en rijnummer."""
    bid = np.zeros((n, n), np.int32)
    lx = np.zeros((n, n), np.float32)
    ly = np.zeros((n, n), np.float32)
    bw = np.zeros((n, n), np.float32)
    bh = np.zeros((n, n), np.float32)
    row = np.zeros((n, n), np.int32)
    xs0 = np.arange(n, dtype=np.float32) + 0.5
    y0 = gid = 0
    for r, h in enumerate(rows):
        ws, tot = [], 0.0
        while tot < n - mean_w * 0.5:
            w = mean_w * (1 + jit * (rng.random() * 2 - 1))
            ws.append(w)
            tot += w
        ws = np.array(ws, np.float32) * (n / sum(ws))
        edges = np.concatenate([[0.0], np.cumsum(ws)]).astype(np.float32)
        if stagger:
            shift = (r % 2) * 0.5 * mean_w + rng.normal() * row_jit * mean_w
        else:
            shift = rng.random() * n
        xs = (xs0 - shift) % n
        k = np.clip(np.searchsorted(edges, xs, side='right') - 1, 0, len(ws) - 1)
        sl = slice(y0, y0 + h)
        bid[sl] = gid + k
        lx[sl] = xs - edges[k]
        bw[sl] = ws[k]
        ly[sl] = (np.arange(h, dtype=np.float32) + 0.5)[:, None]
        bh[sl] = h
        row[sl] = r
        gid += len(ws)
        y0 += h
    return dict(bid=bid, lx=lx, ly=ly, bw=bw, bh=bh, row=row, count=gid)


def inside(c, r):
    """Afstand (px) tot de rand van het (afgeronde) blok, positief binnenin."""
    hx, hy = c['bw'] / 2, c['bh'] / 2
    rr = np.minimum(r, np.minimum(hx, hy) * 0.9)
    qx = np.abs(c['lx'] - hx) - (hx - rr)
    qy = np.abs(c['ly'] - hy) - (hy - rr)
    sd = np.hypot(np.maximum(qx, 0), np.maximum(qy, 0)) + np.minimum(np.maximum(qx, qy), 0) - rr
    return -sd


def per_block(rng, c, k=1):
    v = rng.random((c['count'], k)).astype(np.float32)
    return [v[:, i][c['bid']] for i in range(k)]


def normal_map(h, tu, tv=None):
    """Hoogteveld (m) → tangent-space normaal 0..1 (OpenGL, rij 0 = onder)."""
    tv = tu if tv is None else tv
    n = h.shape[0]
    gx = (np.roll(h, -1, 1) - np.roll(h, 1, 1)) / (2 * tu / n)
    gy = (np.roll(h, -1, 0) - np.roll(h, 1, 0)) / (2 * tv / n)
    v = np.stack([-gx, -gy, np.ones_like(gx)], -1)
    v /= np.linalg.norm(v, axis=-1, keepdims=True)
    return v * 0.5 + 0.5


def to_srgb(c):
    c = np.clip(c, 0, 1)
    return np.where(c <= 0.0031308, c * 12.92, 1.055 * np.power(c, 1 / 2.4) - 0.055).astype(np.float32)


def lum(c):
    return c[..., 0] * 0.2126 + c[..., 1] * 0.7152 + c[..., 2] * 0.0722


# ====================================================================== generatoren
# Elke generator geeft (albedo lineair (n,n,3), hoogte in m, ruwheid, (tu, tv)).

def gen_plaster(rng, n):
    T = TILE['plaster']
    low = fbm(rng, n, 2, 3)
    mid = fbm(rng, n, 9, 3)
    tr = 0.5 * ruis(rng, n, 26, (1.0, 0.3), 25) + 0.5 * ruis(rng, n, 22, (1.0, 0.3), -35)
    grain = ruis(rng, n, 220)
    speck = ruis(rng, n, 420)
    # herstelde plekken: iets lichter, gladder, met een dun randje
    pm = fbm(rng, n, 3, 3)
    patch = sstep(1.0, 1.15, pm)
    edge = sstep(0.06, 0.0, np.abs(pm - 1.07))
    # haarscheuren in een paar zones
    cr = ruis(rng, n, 7) * 0.7 + ruis(rng, n, 21) * 0.3
    crack = sstep(0.05, 0.0, np.abs(cr)) * sstep(0.7, 1.2, fbm(rng, n, 2, 2))
    v = 1 + 0.045 * low + 0.025 * mid + 0.02 * tr + 0.025 * grain + 0.03 * np.clip(speck, -1.5, 1.5) * 0.5
    v = v * (1 + 0.03 * patch) * (1 - 0.12 * edge) * (1 - 0.35 * crack)
    base = np.array(lin(0xeae6dd), np.float32)
    dirt = np.array(lin(0xc9bfae), np.float32)
    dm = sstep(0.2, 1.6, fbm(rng, n, 4, 3))[..., None]
    alb = (base * (1 - dm * 0.35) + dirt * dm * 0.35) * v[..., None]
    h = 0.0018 * (0.6 * mid + 0.4 * low) + 0.0007 * tr + 0.00025 * grain + 0.0004 * patch - 0.0012 * crack
    rough = np.clip(0.88 + 0.04 * mid - 0.06 * patch, 0, 1)
    return alb, h, rough, (T, T)


def _masonry(rng, n, T, rows, mean_w, jit, mortar_m, radius_m, outline_m, palette, pw, var, bulge_m,
             mortar_c, stagger=False, row_jit=0.0, tool=1.0):
    ppm = n / T
    c = courses(rng, n, rows, mean_w * ppm, jit, stagger, row_jit)
    on = ruis(rng, n, 30) * 0.6 + ruis(rng, n, 90) * 0.3 + ruis(rng, n, 260) * 0.1
    ins = inside(c, radius_m * ppm) + on * outline_m * ppm
    mw = mortar_m * ppm
    st = sstep(mw * 0.35, mw * 1.3, ins)
    r1, r2, r3, r4 = per_block(rng, c, 4)
    # kleur per steen uit een palet (gewogen)
    cum = np.cumsum(pw) / np.sum(pw)
    idx = np.searchsorted(cum, r1)
    col = palette[np.clip(idx, 0, len(palette) - 1)]
    fine = fbm(rng, n, 40, 4)
    mott = fbm(rng, n, 12, 3)
    col = col * (1 + var * (r2[..., None] * 2 - 1)) * (1 + (0.06 * fine + 0.05 * mott)[..., None] * tool)
    # randen van de steen iets donkerder (vuil in de voeg), voeg zelf zanderig
    shade = 0.82 + 0.18 * sstep(0, mw * 2.5, ins)
    mcol = np.array(lin(mortar_c), np.float32) * (1 + 0.06 * ruis(rng, n, 150))[..., None]
    alb = mcol * (1 - st[..., None]) * 0.92 + col * (st * shade)[..., None]
    pil = np.sqrt(np.clip(ins / (max(radius_m, 0.02) * ppm * 1.6), 0, 1))
    tilt = ((c['lx'] / c['bw'] - 0.5) * (r3 * 2 - 1) + (c['ly'] / c['bh'] - 0.5) * (r4 * 2 - 1)) * bulge_m * 0.5
    h = st * (bulge_m * pil + tilt + 0.0025 * tool * fine + 0.0012 * ruis(rng, n, 200)) + \
        (1 - st) * (0.0006 * ruis(rng, n, 180))
    rough = np.clip(0.95 - 0.08 * st + 0.04 * fine, 0, 1)
    return alb, h, rough, c, st


def gen_stone(rng, n):
    """Breuksteen in onregelmatige lagen (dorpskerk, stadsmuur, plint)."""
    T = TILE['stone']
    rows = rows_px(rng, n, T, 0.15, 0.36)
    P = pal(0xd3c6ab, 0xc4b597, 0xcdb48e, 0xb9b0a2, 0xddd2bb, 0xab9d86, 0xc8a97f)
    alb, h, rough, c, st = _masonry(rng, n, T, rows, 0.42, 0.6, 0.016, 0.05, 0.018, P,
                                    [3, 3, 2, 2, 2, 1.5, 1], 0.09, 0.016, 0xc7bfae)
    # verwering: kalkaanslag/zwarte korst in laagfrequente vlekken
    w = sstep(0.3, 1.5, fbm(rng, n, 3, 3))[..., None]
    alb = alb * (1 - 0.18 * w)
    return alb, h, rough, (T, T)


def gen_ashlar(rng, n):
    """Gezaagde kalksteenblokken met dunne voegen (mairie, omlijstingen)."""
    T = TILE['ashlar']
    rows = [int(e) for e in np.diff(np.round(np.linspace(0, n, 7)).astype(int))]
    P = pal(0xe6dcc6, 0xe0d4bb, 0xebe3d1, 0xd9cdb3, 0xe3d6bd)
    alb, h, rough, c, st = _masonry(rng, n, T, rows, 0.95, 0.3, 0.006, 0.008, 0.0015, P,
                                    [3, 2, 2, 1, 2], 0.035, 0.003, 0xd8d0bf, stagger=True, row_jit=0.25,
                                    tool=0.6)
    w = sstep(0.4, 1.8, fbm(rng, n, 4, 3))[..., None]
    alb = alb * (1 - 0.1 * w)
    return alb, h, rough, (T, T)


def gen_brick(rng, n):
    """Rode baksteen in halfsteens verband, 28 lagen per tegel van 2,1 m."""
    T = TILE['brick']
    rows = [int(e) for e in np.diff(np.round(np.linspace(0, n, 29)).astype(int))]
    P = pal(0xa8492f, 0x9a4029, 0xb5573a, 0x8a3a26, 0xb86848, 0x7a3424, 0xa0503a)
    alb, h, rough, c, st = _masonry(rng, n, T, rows, T / 9, 0.0, 0.011, 0.006, 0.0015, P,
                                    [3, 3, 2, 2, 1, 1, 2], 0.1, 0.004, 0xbab4a8, stagger=True, row_jit=0.06)
    sp = sstep(1.6, 2.4, ruis(rng, n, 300))[..., None]   # donkere spikkels (gebakken)
    alb = alb * (1 - 0.3 * sp)
    return alb, h, rough, (T, T)


def _wood(rng, n, along_v, T, boards=None):
    """Houtnerf; along_v=True: nerf loopt langs v (verticaal)."""
    an = (1.0, 0.035) if along_v else (0.035, 1.0)
    g1 = ruis(rng, n, 70, an)
    g2 = ruis(rng, n, 240, (an[0], an[1] * 1.5) if along_v else (an[0] * 1.5, an[1]))
    g3 = fbm(rng, n, 6, 3, aniso=(1.0, 0.2) if along_v else (0.2, 1.0))
    # jaarringen: strepen over de nerf, verstoord door laagfrequente ruis
    X, Y = _grid(n)
    across = X if along_v else Y
    rings = np.sin(2 * math.pi * (across * n / 9.0 + 2.2 * g3)) * 0.5 + 0.5
    # krimpscheuren
    ck = ruis(rng, n, 40, (1.0, 0.02) if along_v else (0.02, 1.0))
    crack = sstep(0.045, 0.0, np.abs(ck)) * sstep(0.3, 1.0, ruis(rng, n, 5))
    return g1, g2, g3, rings, crack


def gen_timber(rng, n):
    """Donker, verweerd eiken vakwerk; nerf langs u (expliciete UV's per balk)."""
    T = TILE['timber']
    g1, g2, g3, rings, crack = _wood(rng, n, False, T)
    base = np.array(lin(0x5e3d27), np.float32)
    v = 1 + 0.10 * g1 + 0.06 * g2 + 0.12 * g3 + 0.08 * (rings - 0.5)
    grey = sstep(0.2, 1.4, fbm(rng, n, 3, 3))[..., None]       # vergrijsd hout
    alb = base * v[..., None] * (1 - grey * 0.15) + np.array(lin(0x6e6458), np.float32) * grey * 0.15
    alb = alb * (1 - 0.6 * crack)[..., None]
    h = 0.0012 * g1 + 0.0006 * g2 + 0.002 * g3 - 0.004 * crack
    rough = np.clip(0.8 + 0.06 * g3 + 0.1 * crack, 0, 1)
    return alb, h, rough, (T, T)


def gen_planks(rng, n):
    """Verticale planken (chalet, deuren): nerf langs v, donkere naden."""
    T = TILE['planks']
    ppm = n / T
    rows = rows_px(rng, n, T, 0.14, 0.24)
    c = courses(rng, n, rows, n * 0.75, 0.25)   # lange planken, af en toe een stuiknaad
    c = {k: (v.T if isinstance(v, np.ndarray) else v) for k, v in c.items()}
    # na transponeren: 'rij' = plank (kolom), lx/ly omgewisseld
    c['lx'], c['ly'] = c['ly'], c['lx']
    c['bw'], c['bh'] = c['bh'], c['bw']
    ins = inside(c, 0.004 * ppm)
    gap = sstep(0.0035 * ppm, 0.007 * ppm, ins)
    r1, r2 = per_block(rng, c, 2)
    g1, g2, g3, rings, crack = _wood(rng, n, True, T)
    P = pal(0x8e5e34, 0x845530, 0x93633a, 0x7c4f2c, 0x996a3e)
    col = P[np.clip((r1 * len(P)).astype(int), 0, len(P) - 1)]
    v = 1 + 0.08 * g1 + 0.05 * g2 + 0.1 * g3 + 0.07 * (rings - 0.5) + 0.07 * (r2 - 0.5)
    sun = sstep(0.0, 1.5, fbm(rng, n, 2, 2))[..., None]         # verbleekt door zon
    alb = col * v[..., None]
    alb = alb * (1 - sun * 0.2) + np.array(lin(0x8a7f70), np.float32) * sun * 0.2
    alb = alb * (gap * (1 - 0.5 * crack))[..., None] + np.array(lin(0x1e140c), np.float32) * (1 - gap)[..., None]
    h = gap * (0.004 + 0.001 * g1 + 0.0005 * g2 - 0.002 * crack + 0.0015 * (r2 - 0.5))
    rough = np.clip(0.82 + 0.05 * g3, 0, 1)
    return alb, h, rough, (T, T)


def _roof_rows(n, rows, cols, rng, stag=0.5, sjit=0.04):
    X, Y = _grid(n)
    yr = Y * rows
    r = np.floor(yr).astype(np.int32)
    ly = yr - r
    shifts = np.array([(i % 2) * stag + rng.normal() * sjit for i in range(rows)], np.float32)

    def at(rr):
        rr = rr % rows
        xu = X * cols - shifts[rr]
        k = np.floor(xu).astype(np.int32)
        return rr * cols + (k % cols), xu - k
    return r, ly, at


def gen_tile_flat(rng, n):
    """Elzasser bevers taart-pannen (biberschwanz): halfsteens, ronde onderkant."""
    T = TILE['tile_flat']
    rows, cols = 14, 11
    r, ly, at = _roof_rows(n, rows, cols, rng)
    tid, lx = at(r)
    tid2, lx2 = at(r - 1)
    rd = 0.42
    edge = rd * (1 - np.sqrt(np.clip(1 - (2 * lx - 1) ** 2, 0, 1)))
    under = ly < edge                       # in de afgeronde hoek: pan van de rij eronder
    t = np.where(under, tid2, tid)
    lxx = np.where(under, lx2, lx)
    ntile = rows * cols
    rv = rng.random((ntile, 3)).astype(np.float32)
    P = pal(0xa8472a, 0x9a4028, 0xb85634, 0x843822, 0xa95434, 0x8e4430, 0x6e3226, 0xbe6440)
    pw = np.array([3, 3, 2, 2, 2, 2, 1.5, 1], np.float32)
    idx = np.clip(np.searchsorted(np.cumsum(pw) / pw.sum(), rv[:, 0]), 0, len(P) - 1)
    col = P[idx][t] * (0.9 + 0.2 * rv[:, 1][t])[..., None]
    g = 0.018
    gap = 0.25 + 0.75 * sstep(0.0, g, lxx) * sstep(0.0, g, 1 - lxx)
    # schaduw van de bovenliggende pan net onder diens onderrand, en in de hoeken
    sh = (1 - 0.62 * sstep(0.62, 1.0, ly)) * (1.06 - 0.12 * ly)
    sh = np.where(under, 0.35 + 0.25 * sstep(0, 0.4, edge - ly), sh)
    rim = np.abs(ly - edge)
    sh = sh * (1 - 0.35 * sstep(0.035, 0.0, rim) * (~under))
    fine = fbm(rng, n, 50, 3)
    lich_m = sstep(1.0, 1.8, fbm(rng, n, 5, 3)) * sstep(0.5, 1.1, ruis(rng, n, 160))
    lich = pal(0x9a9670)[0]
    alb = col * (sh * gap * (1 + 0.04 * fine))[..., None]
    alb = alb * (1 - lich_m[..., None] * 0.4) + lich * (lich_m * 0.4 * sh)[..., None]
    soot = sstep(0.4, 1.6, fbm(rng, n, 3, 2))[..., None]
    alb = alb * (1 - 0.15 * soot)
    Tt = 0.014
    hh = np.where(under, Tt * 0.3, Tt * (0.5 + 0.5 * (1 - ly)))
    h = (hh + 0.0006 * fine) * (gap - 0.25) / 0.75
    rough = np.clip(0.78 + 0.08 * lich_m + 0.03 * fine, 0, 1)
    return alb, h, rough, (T, T)


def gen_slate(rng, n):
    """Leien: 8 per rij, 20 rijen per tegel, licht schuin liggend."""
    T = TILE['slate']
    rows, cols = 20, 8
    r, ly, at = _roof_rows(n, rows, cols, rng, sjit=0.06)
    tid, lx = at(r)
    tid2, lx2 = at(r - 1)
    rd = 0.12
    edge = rd * (1 - np.sqrt(np.clip(1 - (np.maximum(np.abs(2 * lx - 1) - 0.75, 0) / 0.25) ** 2, 0, 1)))
    under = ly < edge
    t = np.where(under, tid2, tid)
    lxx = np.where(under, lx2, lx)
    rv = rng.random((rows * cols, 3)).astype(np.float32)
    P = pal(0x5b626c, 0x535a64, 0x626973, 0x4b525b, 0x5e6466, 0x666b70)
    col = P[np.clip((rv[:, 0] * len(P)).astype(int), 0, len(P) - 1)][t] * (0.88 + 0.24 * rv[:, 1][t])[..., None]
    gap = sstep(0.0, 0.015, lxx) * sstep(0.0, 0.015, 1 - lxx)
    sh = 1 - 0.45 * sstep(0.8, 1.0, ly)
    sh = np.where(under, 0.55, sh)
    cleave = ruis(rng, n, 60, (0.25, 1.0)) * 0.5 + ruis(rng, n, 200) * 0.5
    alb = col * (sh * gap * (1 + 0.06 * cleave))[..., None]
    lich_m = sstep(0.9, 1.8, fbm(rng, n, 5, 3)) * sstep(0.4, 1.0, ruis(rng, n, 180))
    alb = alb * (1 - lich_m[..., None] * 0.5) + pal(0x9a9c88)[0] * (lich_m * 0.5)[..., None]
    Tt = 0.007
    h = (np.where(under, Tt * 0.3, Tt * (0.45 + 0.55 * (1 - ly))) + 0.0004 * cleave) * gap
    rough = np.clip(0.62 + 0.08 * cleave + 0.2 * lich_m + 0.1 * (rv[:, 2][t] - 0.5), 0, 1)
    return alb, h, rough, (T, T)


def gen_tile_barrel(rng, n):
    """Provençaalse holle pannen. u: 4 kolommen (elk één ribbel, 0,32 m),
    v: 2 m langs de helling. Hoogte = rond profiel min de geometrische V."""
    cols, L = 4, 2.0
    per = 5
    X, Y = _grid(n)
    col = np.floor(X * cols).astype(np.int32)
    lu = X * cols - col
    off = rng.random(cols).astype(np.float32)
    yr = Y * per + off[col]
    r = np.floor(yr).astype(np.int32)
    ly = yr - r
    tid = col * per + (r % per)
    rv = rng.random((cols * per, 3)).astype(np.float32)
    P = pal(0xc4704a, 0xd08a5a, 0xb8603e, 0xd9a070, 0xa85a3c, 0xc97f55, 0xe0ad80, 0x9e5638)
    pw = np.array([3, 3, 2, 2, 2, 2, 1.5, 1], np.float32)
    idx = np.clip(np.searchsorted(np.cumsum(pw) / pw.sum(), rv[:, 0]), 0, len(P) - 1)
    c = P[idx][tid] * (0.88 + 0.24 * rv[:, 1][tid])[..., None]
    fine = fbm(rng, n, 60, 3)
    mott = fbm(rng, n, 14, 3)
    # pan-einde: verdikte rand onderaan, schaduw op de pan eronder
    rim = sstep(0.07, 0.02, ly)
    shadow = sstep(0.82, 1.0, ly)
    val = (1 + 0.06 * fine + 0.07 * mott) * (1 + 0.06 * rim) * (1 - 0.45 * shadow)
    # dal tussen de ribbels: donkerder (vuil, schaduw)
    valley = sstep(0.12, 0.0, np.minimum(lu, 1 - lu))
    val = val * (1 - 0.35 * valley)
    lich_m = sstep(0.4, 1.3, fbm(rng, n, 6, 3)) * sstep(0.2, 0.8, ruis(rng, n, 150))
    lc = np.where((ruis(rng, n, 9) > 0)[..., None], pal(0xc8b060)[0], pal(0xcac6b2)[0])
    alb = c * val[..., None]
    alb = alb * (1 - lich_m[..., None] * 0.55) + lc * (lich_m * 0.55)[..., None]
    bh = 0.075
    prof = bh * (np.sin(math.pi * lu) - (1 - np.abs(2 * lu - 1)))
    h = prof + 0.012 * (1 - ly) + 0.004 * rim + 0.0008 * fine
    rough = np.clip(0.8 + 0.05 * fine + 0.08 * lich_m, 0, 1)
    return alb, h, rough, (cols * 0.32, L)


def gen_paint(rng, n):
    """Geschilderd hout (kozijnen, deuren, luifelpui): lichte nerf, kwaststreken."""
    T = TILE['paint']
    g = ruis(rng, n, 40, (0.06, 1.0)) * 0.6 + ruis(rng, n, 120, (0.05, 1.0)) * 0.4
    brush = ruis(rng, n, 25, (0.15, 1.0))
    chips = sstep(2.7, 3.0, fbm(rng, n, 30, 3))
    base = np.array(lin(0xeeebe4), np.float32)
    alb = base * (1 + 0.03 * g + 0.02 * brush)[..., None]
    alb = alb * (1 - chips[..., None]) + np.array(lin(0x8a8378), np.float32) * chips[..., None]
    h = 0.0003 * g + 0.0002 * brush - 0.0006 * chips
    rough = np.clip(0.5 + 0.06 * brush + 0.3 * chips, 0, 1)
    return alb, h, rough, (T, T)


def gen_shutter(rng, n):
    """Eén luikvleugel (UV 0..1): stijlen, regels en schuine lamellen."""
    X, Y = _grid(n)
    st = 0.11
    stile = (X < st) | (X > 1 - st)
    rail = (Y < 0.06) | (Y > 0.94) | (np.abs(Y - 0.5) < 0.025)
    frame = stile | rail
    k = 21
    yy = (Y - 0.06) / 0.88 * k
    fr = yy - np.floor(yy)
    slat_h = 0.008 * fr                         # zaagtand: lamel loopt schuin naar buiten
    slat_shade = 0.6 + 0.4 * sstep(0.0, 0.35, fr)   # schaduw onder elke lamel
    grain = ruis(rng, n, 60, (0.05, 1.0)) * 0.5 + ruis(rng, n, 30, (1.0, 0.05)) * 0.5
    wear = sstep(2.5, 2.9, fbm(rng, n, 20, 3)) + 0.4 * sstep(0.12, 0.0, Y) * sstep(0.5, 1.5, ruis(rng, n, 40))
    wear = np.clip(wear, 0, 1)
    base = np.array(lin(0xece9e2), np.float32)
    val = np.where(frame, 1.0, slat_shade) * (1 + 0.025 * grain)
    # binnenrand van het frame: smalle schaduw
    d = np.minimum(np.minimum(np.abs(X - st), np.abs(X - (1 - st))), np.minimum(np.abs(Y - 0.06), np.abs(Y - 0.94)))
    val = val * np.where(frame, 1.0, 1 - 0.3 * sstep(0.015, 0.0, d))
    alb = base * val[..., None]
    alb = alb * (1 - wear[..., None]) + np.array(lin(0x8a8070), np.float32) * wear[..., None]
    alb = alb * (1 - 0.15 * sstep(0.35, 0.0, Y))[..., None]      # vuil onderaan
    h = np.where(frame, 0.012, slat_h) + 0.0002 * grain
    rough = np.clip(0.55 + 0.25 * wear, 0, 1)
    return alb, h, rough, (0.55, 1.3)


def gen_concrete(rng, n):
    """Wit geschilderd beton (weerstation): bekistingsnaden, ankergaten, strepen."""
    T = TILE['concrete']
    X, Y = _grid(n)
    pu, pv = 2, 4                       # panelen 1,5 × 0,75 m
    du = np.abs(((X * pu) % 1) - 0.5)
    dv = np.abs(((Y * pv) % 1) - 0.5)
    joint = sstep(0.4985, 0.4997, np.maximum(du, 0)) + sstep(0.497, 0.4995, dv)
    joint = np.clip(joint, 0, 1)
    hx = ((X * pu * 3) % 1) - 0.5
    hy = ((Y * pv) % 1) - 0.5
    hole = sstep(0.006, 0.003, np.hypot(hx / 3 * 1.5, hy / 4 * 0.75) * 1.0)
    low = fbm(rng, n, 3, 3)
    pores = sstep(1.8, 2.5, ruis(rng, n, 380))
    streak = sstep(0.5, 1.8, ruis(rng, n, 40, (1.0, 0.04))) * sstep(-0.2, 1.0, ruis(rng, n, 3))
    base = np.array(lin(0xe9e8e2), np.float32)
    v = (1 + 0.04 * low + 0.02 * ruis(rng, n, 120)) * (1 - 0.25 * joint) * (1 - 0.4 * hole) * (1 - 0.18 * pores)
    alb = base * v[..., None] * (1 - 0.12 * streak[..., None]) + np.array(lin(0xb8b0a0), np.float32) * \
        (0.12 * streak)[..., None] * 0.6
    h = 0.0008 * low + 0.0003 * ruis(rng, n, 200) - 0.002 * joint - 0.006 * hole - 0.0006 * pores
    rough = np.clip(0.86 + 0.05 * low, 0, 1)
    return alb, h, rough, (T, T)


def gen_glass(rng, n):
    """Interieur achter glas, vier varianten (kwadranten van 0,5 × 0,5):
    (0,0) donkere kamer, (1,0) vitrage, (0,1) gordijnen opzij, (1,1) caféstores."""
    X, Y = _grid(n)
    qx = (X >= 0.5).astype(np.int32)
    qy = (Y >= 0.5).astype(np.int32)
    lx = (X - qx * 0.5) / 0.5
    ly = (Y - qy * 0.5) / 0.5
    room = np.array(lin(0x2a3138), np.float32)
    # donkere kamer met vage vormen (meubels, plafond lichter)
    shapes = fbm(rng, n, 6, 3)
    dark = room * (0.75 + 0.25 * ly + 0.12 * shapes)[..., None]
    dark = dark * (1 - 0.35 * sstep(0.35, 0.0, ly))[..., None]
    fold = np.sin(lx * math.pi * 18 + 0.6 * ruis(rng, n, 8)) * 0.5 + 0.5
    lace_p = (np.sin(lx * math.pi * 90) * np.sin(ly * math.pi * 60)) * 0.5 + 0.5
    lace = np.array(lin(0xb9b5aa), np.float32) * (0.8 + 0.12 * fold + 0.1 * lace_p)[..., None]
    lace = lace * 0.75 + dark * 0.25
    curtain = np.array(lin(0x9a6f52), np.float32) * (0.65 + 0.35 * fold)[..., None]
    side = (lx < 0.27) | (lx > 0.73)
    sides = np.where(side[..., None], curtain, dark)
    cafe = np.where((ly < 0.52)[..., None], np.array(lin(0xc8c2b4), np.float32) * (0.75 + 0.25 * fold)[..., None],
                    dark)
    alb = np.where((qx == 0)[..., None] & (qy == 0)[..., None], dark,
                   np.where((qx == 1)[..., None] & (qy == 0)[..., None], lace,
                            np.where((qx == 0)[..., None], sides, cafe)))
    return alb, np.zeros((n, n), np.float32), np.full((n, n), 0.05, np.float32), (1.0, 1.0)


GENS = {
    'plaster': gen_plaster, 'stone': gen_stone, 'ashlar': gen_ashlar, 'brick': gen_brick, 'timber': gen_timber,
    'tile_flat': gen_tile_flat, 'tile_barrel': gen_tile_barrel, 'slate': gen_slate, 'planks': gen_planks,
    'paint': gen_paint, 'shutter': gen_shutter, 'concrete': gen_concrete, 'glass': gen_glass,
}
SEEDS = {k: 1000 + i * 17 for i, k in enumerate(GENS)}


# ====================================================================== wegschrijven / cache

def _save(path, rgb01, srgb, quality):
    n = rgb01.shape[0]
    img = bpy.data.images.new('tmp_tex', n, n, alpha=False)
    img.colorspace_settings.name = 'sRGB' if srgb else 'Non-Color'
    px = np.ones((n, n, 4), np.float32)
    px[..., :3] = np.round(np.clip(rgb01, 0, 1) * 255) / 255
    img.pixels.foreach_set(px.ravel())
    img.file_format = 'JPEG'
    img.save(filepath=path, quality=quality)
    bpy.data.images.remove(img)


def tex_paths(surf):
    b = os.path.join(TEX_DIR, f'{surf}_v{TEX_VERSION}')
    return b + '_albedo.jpg', b + '_normal.jpg', b + '_mr.jpg'


_MEAN = {}


def ensure_textures(force=False, only=None):
    """Genereert (indien nodig) alle sets; vult _MEAN (gemiddelde lineaire albedo)."""
    os.makedirs(TEX_DIR, exist_ok=True)
    meta_p = os.path.join(TEX_DIR, f'meta_v{TEX_VERSION}.json')
    meta = json.load(open(meta_p)) if os.path.exists(meta_p) else {}
    for surf, fn in GENS.items():
        pa, pn, pm = tex_paths(surf)
        if not force and surf in meta and all(os.path.exists(p) for p in (pa, pn, pm)) and \
                (only is None or surf not in only):
            continue
        n = RES.get(surf, 1024)
        rng = np.random.default_rng(SEEDS[surf])
        alb, h, rough, (tu, tv) = fn(rng, n)
        alb = np.clip(alb, 0, 1)
        _save(pa, to_srgb(alb), True, 90)
        _save(pn, normal_map(h, tu, tv), False, 92)
        mr = np.stack([np.ones_like(rough), rough, np.zeros_like(rough)], -1)
        _save(pm, mr, False, 88)
        meta[surf] = [float(v) for v in alb.reshape(-1, 3).mean(0)]
        print(f'TEX {surf}: n={n} mean_lin={np.round(meta[surf], 3)} rough={rough.mean():.2f} '
              f'h=[{h.min() * 1000:.1f},{h.max() * 1000:.1f}] mm')
    json.dump(meta, open(meta_p, 'w'))
    _MEAN.update({k: tuple(v) for k, v in meta.items()})


def tex_sheet(path):
    """Overzicht van alle albedo's (boven) en normaalkaarten (onder), 256 px per stuk."""
    tiles = []
    for surf in GENS:
        row = []
        for p in tex_paths(surf)[:2]:
            im = bpy.data.images.load(p)
            w, h = im.size
            a = np.array(im.pixels[:], np.float32).reshape(h, w, 4)[..., :3]
            step = max(1, w // 256)
            row.append(a[::step, ::step][:256, :256])
            bpy.data.images.remove(im)
        tiles.append(row)
    cols = len(tiles)
    out = np.ones((512, cols * 256, 4), np.float32)
    for i, (a, nm) in enumerate(tiles):
        out[256:512, i * 256:i * 256 + a.shape[1], :3] = a
        out[0:256, i * 256:i * 256 + nm.shape[1], :3] = nm
    img = bpy.data.images.new('texsheet', cols * 256, 512, alpha=True)
    img.pixels = out.ravel()
    img.filepath_raw = path
    img.file_format = 'PNG'
    img.save()


# ====================================================================== materialen

_SMATS = {}


def surf_mat(surf):
    if surf in _SMATS and _SMATS[surf].name in bpy.data.materials:
        return _SMATS[surf]
    m = bpy.data.materials.new('Bld_' + surf)
    m.use_nodes = True
    m.use_backface_culling = True
    nt = m.node_tree
    b = next(nd for nd in nt.nodes if nd.type == 'BSDF_PRINCIPLED')
    vc = nt.nodes.new('ShaderNodeVertexColor')
    vc.layer_name = 'Col'
    if surf in TEXTURED:
        pa, pn, pm = tex_paths(surf)
        ia = nt.nodes.new('ShaderNodeTexImage')
        ia.image = bpy.data.images.load(pa, check_existing=True)
        mx = nt.nodes.new('ShaderNodeMix')
        mx.data_type = 'RGBA'
        mx.blend_type = 'MULTIPLY'
        mx.inputs['Factor'].default_value = 1.0
        ins = [s for s in mx.inputs if s.type == 'RGBA']
        out = [s for s in mx.outputs if s.type == 'RGBA'][0]
        nt.links.new(ia.outputs['Color'], ins[0])
        nt.links.new(vc.outputs['Color'], ins[1])
        nt.links.new(out, b.inputs['Base Color'])
        if surf == 'glass':
            b.inputs['Roughness'].default_value = 0.05
            b.inputs['Metallic'].default_value = 0.0
        else:
            im = nt.nodes.new('ShaderNodeTexImage')
            im.image = bpy.data.images.load(pm, check_existing=True)
            im.image.colorspace_settings.name = 'Non-Color'
            sep = nt.nodes.new('ShaderNodeSeparateColor')
            nt.links.new(im.outputs['Color'], sep.inputs['Color'])
            nt.links.new(sep.outputs['Green'], b.inputs['Roughness'])
            nt.links.new(sep.outputs['Blue'], b.inputs['Metallic'])
            inn = nt.nodes.new('ShaderNodeTexImage')
            inn.image = bpy.data.images.load(pn, check_existing=True)
            inn.image.colorspace_settings.name = 'Non-Color'
            nm = nt.nodes.new('ShaderNodeNormalMap')
            nm.inputs['Strength'].default_value = NSTR.get(surf, 1.0)
            nt.links.new(inn.outputs['Color'], nm.inputs['Color'])
            nt.links.new(nm.outputs['Normal'], b.inputs['Normal'])
    else:
        rough, metal = PLAIN.get(surf, PLAIN['misc'])
        nt.links.new(vc.outputs['Color'], b.inputs['Base Color'])
        b.inputs['Roughness'].default_value = rough
        b.inputs['Metallic'].default_value = metal
    _SMATS[surf] = m
    return m


# ====================================================================== mesh-bouwer met oppervlakken

def _is_wood(c):
    r, g, b = c
    return r < 0.35 and r > g > b * 1.3 and r > 0.04


class TMB(MB):
    """MB met per vlak een oppervlak (surf), expliciete UV's en vuilfactoren.

    Oppervlak van een nieuw vlak:
      kind 'glass' → glas, 'metal' → metaal (altijd);
      anders de bovenste context (S) als kind 'mat' is of de context 'force' heeft;
      zonder context: 'satin' → verf (of planken als de kleur houtbruin is), 'mat' → misc."""

    def __init__(self, name):
        super().__init__(name)
        self.ctx = []          # [(surf, force, kleur)]
        self.fsurf = {}
        self.fuv = {}          # face → {vert: (u, v)} in textuureenheden
        self.fmul = {}         # face → {vert: factor}

    def face(self, verts, c, k='mat', smooth=False):
        f = super().face(verts, c, k, smooth)
        if f is None:
            return None
        if k == 'glass':
            s = 'glass'
        elif k == 'metal':
            s = 'metal'
        elif k == 'glow':
            s = 'misc'
        elif self.ctx and (k == 'mat' or self.ctx[-1][1]):
            s = self.ctx[-1][0]
        elif k == 'satin':
            s = 'planks' if _is_wood(self.cols[f]) else 'paint'
        else:
            s = 'misc'
        self.fsurf[f] = s
        return f

    def wall(self):
        """Huidige muur (oppervlak, kleur, onderkant) voor vuildecals, of None."""
        for e in reversed(self.ctx):
            s, force, c = e[:3]
            if s in WALLS and c is not None:
                return s, c, (e[3] if len(e) > 3 and e[3] is not None else -9.0)
        return None


@contextmanager
def S(mb, surf, c=None, force=False, zmin=None):
    """Oppervlak-context: vlakken die hierbinnen ontstaan krijgen `surf`.
    c = muurkleur (voor regenstrepen onder vensterbanken), zmin = onderkant
    van dit muurvlak (strepen lopen daar niet voorbij, bijv. andere kleur eronder)."""
    mb.ctx.append((surf, force, c, zmin))
    try:
        yield
    finally:
        mb.ctx.pop()


def tpoly(mb, pts, c, k='mat', want=None, uvs=None, muls=None, smooth=False):
    """Eén vlak uit punten; `want` = gewenste normaalrichting (lokaal), het
    vlak wordt zo nodig omgedraaid. uvs/muls: per punt expliciete UV
    (textuureenheden) of vuilfactor; gekoppeld per hoekpunt, dus flip-veilig."""
    V = [mb.v(p) for p in pts]
    f = mb.face(V, c, k, smooth)
    if f is None:
        return None
    if want is not None:
        f.normal_update()
        w = mb.xf.to_3x3() @ Vector(want)
        if f.normal.dot(w) < 0:
            f.normal_flip()
    if uvs is not None:
        mb.fuv[f] = dict(zip(V, uvs))
    if muls is not None:
        mb.fmul[f] = dict(zip(V, muls))
    return f


# ====================================================================== UV-projectie

Z = Vector((0, 0, 1))


def _frame(n):
    if abs(n.z) > 0.999:
        t = Vector((1, 0, 0))
    else:
        t = Z.cross(n).normalized()
    return t, n.cross(t).normalized()


def planar_uv(p, n, surf):
    T = TILE.get(surf, 2.0)
    if surf == 'glass':
        return (0.25, 0.25)
    if surf in ROOFS:
        t, b = _frame(n)
        v = p.z / b.z if b.z > 0.15 else p.dot(b)
        return (p.dot(t) / T, v / T)
    if abs(n.z) > 0.7:
        return (p.x / T, p.y / T)
    t = Z.cross(n).normalized()
    return (p.dot(t) / T, p.z / T)


# ====================================================================== opknippen

def _clip(poly, ax, lo, hi):
    """Sutherland-Hodgman: polygoon (lijst (u, v)) binnen lo <= p[ax] <= hi."""
    for bound, keep in ((lo, lambda x: x >= lo - 1e-9), (hi, lambda x: x <= hi + 1e-9)):
        out = []
        m = len(poly)
        for i in range(m):
            a, b = poly[i], poly[(i + 1) % m]
            ia, ib = keep(a[ax]), keep(b[ax])
            if ia:
                out.append(a)
            if ia != ib:
                t = (bound - a[ax]) / (b[ax] - a[ax])
                out.append((a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t))
        poly = out
        if len(poly) < 3:
            return []
    return poly


def _area(poly):
    return 0.5 * sum(poly[i][0] * poly[(i + 1) % len(poly)][1] - poly[(i + 1) % len(poly)][0] * poly[i][1]
                     for i in range(len(poly)))


def _affine(pts2, vals):
    """Kleinste-kwadraten affiene afbeelding (u, v) → waarde-tupel."""
    A = np.array([[p[0], p[1], 1.0] for p in pts2])
    B = np.array(vals, dtype=float)
    sol, *_ = np.linalg.lstsq(A, B, rcond=None)
    return lambda u, v: tuple(np.array([u, v, 1.0]) @ sol)


def tessellate(mb):
    bm = mb.bm
    for f in list(bm.faces):
        s = mb.fsurf.get(f, 'misc')
        if s not in CELL or f in mb.fmul or f.smooth:
            continue
        cw, ch = CELL[s]
        if f.calc_area() < cw * ch * 1.4:
            continue
        n = f.normal.normalized()
        t, b = _frame(n)
        d = f.verts[0].co.dot(n)
        P = [(v.co.dot(t), v.co.dot(b)) for v in f.verts]
        us = [p[0] for p in P]
        vs = [p[1] for p in P]
        i0, i1 = math.floor(min(us) / cw), math.ceil(max(us) / cw)
        j0, j1 = math.floor(min(vs) / ch), math.ceil(max(vs) / ch)
        if (i1 - i0) * (j1 - j0) <= 1:
            continue
        uvmap = None
        if f in mb.fuv:
            uvmap = _affine(P, [mb.fuv[f][v] for v in f.verts])
        cache = {}
        for v, p in zip(f.verts, P):
            cache[(round(p[0], 5), round(p[1], 5))] = v

        def V(p):
            key = (round(p[0], 5), round(p[1], 5))
            if key not in cache:
                cache[key] = bm.verts.new(t * p[0] + b * p[1] + n * d)
            return cache[key]
        col, smooth, mi = mb.cols.get(f), f.smooth, f.material_index
        new = []
        for i in range(i0, i1):
            strip = _clip(P, 0, i * cw, (i + 1) * cw)
            if not strip:
                continue
            for j in range(j0, j1):
                cell = _clip(strip, 1, j * ch, (j + 1) * ch)
                if len(cell) < 3 or abs(_area(cell)) < 1e-5:
                    continue
                vv = []
                for p in cell:
                    x = V(p)
                    if not vv or vv[-1] is not x:
                        vv.append(x)
                if len(vv) >= 3 and vv[0] is vv[-1]:
                    vv.pop()
                if len(set(vv)) < 3 or len(set(vv)) != len(vv):
                    continue
                try:
                    nf = bm.faces.new(vv)
                except ValueError:
                    continue
                nf.material_index = mi
                nf.smooth = smooth
                mb.cols[nf] = col
                mb.fsurf[nf] = s
                if uvmap is not None:
                    mb.fuv[nf] = {x: uvmap(x.co.dot(t), x.co.dot(b)) for x in vv}
                new.append(nf)
        if new:
            mb.cols.pop(f, None)
            mb.fsurf.pop(f, None)
            mb.fuv.pop(f, None)
            bm.faces.remove(f)


# ====================================================================== occlusie / verwering

def _hemi(k=16):
    dirs = []
    for i in range(k):
        u1 = (i + 0.5) / k
        u2 = ((i * 0.618034) % 1.0)
        r = math.sqrt(u1)
        a = 2 * math.pi * u2
        dirs.append((r * math.cos(a), r * math.sin(a), math.sqrt(max(0.0, 1 - u1))))
    return dirs


HEMI = _hemi(16)
AO_K = {'plaster': 0.55, 'stone': 0.5, 'ashlar': 0.5, 'brick': 0.5, 'planks': 0.5, 'concrete': 0.5,
        'tile_flat': 0.45, 'tile_barrel': 0.45, 'slate': 0.45, 'timber': 0.35, 'paint': 0.35, 'shutter': 0.35,
        'glass': 0.25, 'misc': 0.25, 'metal': 0.3}


def bake_ao(bm, maxd=4.0):
    bvh = BVHTree.FromBMesh(bm)
    cache = {}

    def ao(p, n):
        key = (round(p.x, 3), round(p.y, 3), round(p.z, 3), round(n.x, 2), round(n.y, 2), round(n.z, 2))
        if key in cache:
            return cache[key]
        t, b = _frame(n)
        o = p + n * 0.025
        if o.z < -0.02:
            cache[key] = 1.0
            return 1.0
        occ = 0.0
        for dx, dy, dz in HEMI:
            d = t * dx + b * dy + n * dz
            hit = bvh.ray_cast(o, d, maxd)
            dist = hit[3] if hit[0] is not None else None
            if d.z < -1e-4 and o.z > 0:
                tg = -o.z / d.z
                if tg < maxd and (dist is None or tg < dist):
                    dist = tg
            if dist is not None:
                occ += 1.0 - (max(dist, 0.0) / maxd) ** 0.5
        val = occ / len(HEMI)
        cache[key] = val
        return val
    return ao


def weather(p, n, surf, aov):
    w = 1.0 - AO_K.get(surf, 0.3) * aov
    if surf in WALLS or surf in ('timber', 'paint', 'shutter'):
        nz = mnoise.noise(p * 1.7)
        w *= 1.0 - 0.28 * (1.0 - min(1.0, max(0.0, (p.z + 0.1) / 1.3))) ** 1.5 * (0.8 + 0.4 * nz)
    amp = 0.1 if surf in ROOFS else (0.06 if surf in WALLS else 0.03)
    m = mnoise.noise(p * 0.33 + Vector((3.1, 7.7, 1.3)))
    w *= 1.0 + amp * m
    return w


def _tint(c, surf):
    """Vertexkleur = gewenste kleur / gemiddelde textuurkleur (tint), max 1."""
    if surf not in TEXTURED:
        return c
    if surf == 'glass':
        ref = lin(0x26323d)
    else:
        ref = _MEAN.get(surf, (0.5, 0.5, 0.5))
    v = [c[i] / max(ref[i], 1e-4) for i in range(3)]
    mx = max(v)
    if mx > 1.0:
        v = [x / mx for x in v]
    return tuple(v)


def to_object_tex(mb, coll):
    """TMB → object met UV's, materialen per oppervlak en gebakken verwering."""
    bm = mb.bm
    tessellate(mb)
    loose = [v for v in bm.verts if not v.link_faces]
    if loose:
        bmesh.ops.delete(bm, geom=loose, context='VERTS')
    bm.faces.ensure_lookup_table()
    bm.normal_update()
    ao = bake_ao(bm)
    uvl = bm.loops.layers.uv.new('UVMap')
    col = bm.loops.layers.float_color.new('Col')
    surfs = []
    for f in bm.faces:
        s = mb.fsurf.get(f, 'misc')
        if s not in surfs:
            surfs.append(s)
        f.material_index = surfs.index(s)
        n = f.normal
        c = _tint(mb.cols.get(f, (1, 1, 1)), s)
        ex = mb.fuv.get(f)
        mul = mb.fmul.get(f)
        hue = mnoise.noise(f.calc_center_median() * 0.21 + Vector((9.1, 2.3, 5.7)))
        for lp in f.loops:
            p = lp.vert.co
            if ex is not None and lp.vert in ex:
                lp[uvl].uv = ex[lp.vert]
            else:
                lp[uvl].uv = planar_uv(p, n, s)
            w = weather(p, n, s, ao(p, n))
            if mul is not None:
                w *= mul.get(lp.vert, 1.0)
            k = 0.025 * hue if s in WALLS or s in ROOFS else 0.0
            lp[col] = (min(1.0, c[0] * w * (1 + k)), min(1.0, c[1] * w), min(1.0, c[2] * w * (1 - k)), 1.0)
    me = bpy.data.meshes.new(mb.name)
    bm.to_mesh(me)
    bm.free()
    for s in surfs:
        me.materials.append(surf_mat(s))
    me.color_attributes.active_color = me.color_attributes['Col']
    me.color_attributes.default_color_name = 'Col'
    me.uv_layers.active = me.uv_layers['UVMap']
    o = bpy.data.objects.new(mb.name, me)
    coll.objects.link(o)
    return o


# ====================================================================== export

def export_glb(objs, path):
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
    bpy.ops.export_scene.gltf(
        filepath=path, export_format='GLB', use_selection=True, export_apply=True, export_yup=True,
        export_extras=True, export_cameras=False, export_lights=False, export_texcoords=True,
        export_normals=True, export_tangents=False, export_vertex_color='ACTIVE',
        export_all_vertex_colors=False, export_animations=False, export_materials='EXPORT',
        export_image_format='JPEG', export_jpeg_quality=88)
    return os.path.getsize(path)
