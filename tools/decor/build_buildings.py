"""Bouwt tien gebouwen langs de weg (Tour de France-sfeer) en exporteert ze
samen naar public/models/decor/buildings.glb.

Draaien:
    blender -b -P tools/decor/build_buildings.py
    blender -b -P tools/decor/build_buildings.py -- --render            (alles + previews)
    blender -b -P tools/decor/build_buildings.py -- --render B03 B07    (alleen deze, geen export)
Opties na '--': --render, --far, --back, --lineup, --export (ook exporteren
bij een selectie). Zelfde via env: BLD_RENDER=1, BLD_ONLY=B01,B02.
Previews gaan naar PREV_DIR (nooit in de repo).

Afspraak (zie lib.py): +X = voorgevel naar de weg, Y langs de weg, Z omhoog,
grond op Z = 0, oorsprong midden in de plattegrond. Muren lopen door tot
Z = -0.6 zodat het spel gebouwen in een helling kan laten zakken.
Elk gebouw is één mesh-object met de naam uit BUILDERS.
"""
import sys, os; sys.path.insert(0, os.path.dirname(os.path.abspath(__file__))); from lib import *  # noqa: E401,F403
from texlib import TMB, S, TILE as TEXTILE, _is_wood, tpoly, to_object_tex, ensure_textures, tex_sheet, export_glb as export_tex  # noqa: E402
import math
import random
from contextlib import contextmanager

import bpy
from mathutils import Vector

OUT_PATH = os.path.join(OUT_DIR, 'buildings.glb')
PREV_DIR = '/private/tmp/claude-501/s/656368451381/scratchpad/gebouwen2/'
ZB = -0.6  # onderkant van muren/plint (wegzakken in het terrein)

# ------------------------------------------------------------------ kleuren
WHITE = 0xf3f0e8
GLASS = 0x26323d
TIMBER = 0x4a2d1c
TILE = 0x9e4a2e
SLATE = 0x4e5560
ZINC = 0x8a8e8f
LEAF = 0x3f7a2f
GERAN = (0xd42a2a, 0xe0384a, 0xc81e1e, 0xf04a5a, 0xe8e0e0)


def rnd(*a):
    """Deterministisch 'toeval' 0..1 uit een paar getallen (positie)."""
    return random.Random(hash(tuple(round(v, 3) for v in a))).random()


def jc(c, a=0.06, seed=0):
    """Kleurfunctie: per vlak ±a helderheidsvariatie (op basis van het vlakcentrum)."""
    def f(p):
        return shade(c, 1 + (rnd(p.x, p.y, p.z, seed) * 2 - 1) * a)
    return f


def jv(c, a, *key):
    """Vaste kleur met variatie op basis van een sleutel (bijv. blokpositie)."""
    return shade(c, 1 + (rnd(*key) * 2 - 1) * a)


# ------------------------------------------------------------------ basis-geometrie

def poly(mb, pts, c, k='mat', want=None, smooth=False, uvs=None, muls=None):
    """Eén vlak uit punten; `want` = gewenste normaalrichting (lokaal), het
    vlak wordt zo nodig omgedraaid. Zo kloppen normalen altijd. uvs = expliciete
    UV's per punt (textuureenheden), muls = vuilfactor per punt (decals)."""
    return tpoly(mb, pts, c, k, want, uvs, muls, smooth)


_BOXF = {'z-': (0, 3, 2, 1), 'y-': (0, 1, 5, 4), 'x+': (1, 2, 6, 5),
         'y+': (2, 3, 7, 6), 'x-': (3, 0, 4, 7), 'z+': (4, 5, 6, 7)}


def bx(mb, c0, c1, c, k='mat', skip=(), top=None):
    """Blok zoals lib.box, maar met weglaatbare (verborgen) zijden."""
    x0, y0, z0 = c0
    x1, y1, z1 = c1
    pts = ((x0, y0, z0), (x1, y0, z0), (x1, y1, z0), (x0, y1, z0),
           (x0, y0, z1), (x1, y0, z1), (x1, y1, z1), (x0, y1, z1))
    P = {}
    for key, idx in _BOXF.items():
        if key in skip:
            continue
        for i in idx:
            if i not in P:
                P[i] = mb.v(pts[i])
        mb.face([P[i] for i in idx], top if (key == 'z+' and top is not None) else c, k)


def octa(mb, cen, r, c, k='mat', sz=None):
    """Achtvlak: goedkope 'bloem' of klein bolletje (8 driehoeken)."""
    x, y, z = cen
    rz = sz if sz is not None else r
    P = [mb.v((x + r, y, z)), mb.v((x, y + r, z)), mb.v((x - r, y, z)), mb.v((x, y - r, z))]
    T = mb.v((x, y, z + rz))
    B = mb.v((x, y, z - rz))
    for i in range(4):
        a, b = P[i], P[(i + 1) % 4]
        mb.face((a, b, T), c, k)
        mb.face((b, a, B), c, k)


# ------------------------------------------------------------------ gevel-assenstelsel
# In een gevelframe is lokaal x = naar buiten (gevelvlak op x = 0), y = u =
# horizontaal naar RECHTS gezien van buitenaf, z = omhoog.
#   gevel 'x'  (X = d): u = wereld-y      gevel '-x' (X = -d): u = -wereld-y
#   gevel 'y'  (Y = d): u = -wereld-x     gevel '-y' (Y = -d): u = wereld-x
ROT = {'x': 0, 'y': 90, '-x': 180, '-y': -90}


@contextmanager
def F(mb, face, d):
    a = math.radians(ROT[face])
    mb.at((math.cos(a) * d, math.sin(a) * d, 0), rz=ROT[face])
    try:
        yield
    finally:
        mb.pop()


@contextmanager
def FA(mb, loc, rz):
    """Gevelframe onder een willekeurige hoek (graden) op punt loc."""
    mb.at(loc, rz=rz)
    try:
        yield
    finally:
        mb.pop()


def fbox(mb, u0, u1, z0, z1, x0, x1, c, k='mat', back=False, bottom=True, top=None, skip=()):
    """Blok in gevelcoördinaten; achterkant (tegen de muur) standaard weg.
    skip: extra weg te laten zijden ('y-', 'y+', 'z-', 'z+')."""
    sk = list(skip) + ([] if back else ['x-'])
    if not bottom:
        sk.append('z-')
    bx(mb, (x0, u0, z0), (x1, u1, z1), c, k, skip=sk, top=top)


def vbar(mb, u, z0, z1, w, d, c, k='satin'):
    """Verticale lat (voorkant + zijkanten, 6 driehoeken)."""
    fbox(mb, u - w / 2, u + w / 2, z0, z1, 0, d, c, k, skip=('z-', 'z+'))


def hbar(mb, u0, u1, z, w, d, c, k='satin'):
    """Horizontale lat (voorkant + boven/onder, 6 driehoeken)."""
    fbox(mb, u0, u1, z - w / 2, z + w / 2, 0, d, c, k, skip=('y-', 'y+'))


def fquad(mb, u0, u1, z0, z1, x, c, k='mat'):
    """Plat vlak evenwijdig aan de gevel (2 driehoeken)."""
    poly(mb, [(x, u0, z0), (x, u1, z0), (x, u1, z1), (x, u0, z1)], c, k, want=(1, 0, 0))


def frame_ring(mb, u0, u1, z0, z1, t, x0, x1, c, k='mat', outer=True, inner=True):
    """Rechthoekige lijst om de opening [u0,u1]×[z0,z1] met breedte t:
    voorkant, binnenneggen en (optioneel) buitenzijden."""
    O = [(u0 - t, z0 - t), (u1 + t, z0 - t), (u1 + t, z1 + t), (u0 - t, z1 + t)]
    I = [(u0, z0), (u1, z0), (u1, z1), (u0, z1)]
    for i in range(4):
        j = (i + 1) % 4
        poly(mb, [(x1, *O[i]), (x1, *O[j]), (x1, *I[j]), (x1, *I[i])], c, k, want=(1, 0, 0))
        eu, ez = I[j][0] - I[i][0], I[j][1] - I[i][1]
        if inner:
            poly(mb, [(x0, *I[i]), (x0, *I[j]), (x1, *I[j]), (x1, *I[i])], c, k, want=(0, -ez, eu))
        if outer:
            fu, fz = O[j][0] - O[i][0], O[j][1] - O[i][1]
            poly(mb, [(x0, *O[i]), (x0, *O[j]), (x1, *O[j]), (x1, *O[i])], c, k, want=(0, fz, -fu))


def prism(mb, pts, x0, x1, c, k='mat', back=False):
    """2D-veelhoek (u, z) uitgezet van x0 tot x1 (gevelframe)."""
    area = sum(pts[i][0] * pts[(i + 1) % len(pts)][1] - pts[(i + 1) % len(pts)][0] * pts[i][1]
               for i in range(len(pts)))
    if area < 0:
        pts = pts[::-1]
    n = len(pts)
    poly(mb, [(x1, u, z) for u, z in pts], c, k, want=(1, 0, 0))
    if back:
        poly(mb, [(x0, u, z) for u, z in pts], c, k, want=(-1, 0, 0))
    for i in range(n):
        (ua, za), (ub, zb) = pts[i], pts[(i + 1) % n]
        if abs(ua - ub) + abs(za - zb) < 1e-6:
            continue
        poly(mb, [(x0, ua, za), (x0, ub, zb), (x1, ub, zb), (x1, ua, za)], c, k, want=(0, zb - za, -(ub - ua)))


def beam(mb, u0, z0, u1, z1, w=0.2, d=0.03, c=TIMBER, ext=0.0, sides=False, surf='timber'):
    """Vakwerkbalk van (u0, z0) naar (u1, z1) op de gevel. Standaard alleen
    de voorkant (een plank die d voor de muur ligt) plus smalle zijkanten.
    De houtnerf loopt via expliciete UV's langs de balk."""
    e = Vector((u1 - u0, z1 - z0))
    L = e.length
    e /= L
    n = Vector((-e.y, e.x)) * (w / 2)
    a = Vector((u0, z0)) - e * ext
    b = Vector((u1, z1)) + e * ext
    pts = [tuple(a - n), tuple(b - n), tuple(b + n), tuple(a + n)]
    T = TEXTILE['timber']
    ou, ov = rnd(u0, z0, 7) * 5.0, rnd(u1, z1, 8) * 0.8   # elke balk een ander stuk hout
    La = L + 2 * ext
    uvs = [(ou, ov), (ou + La / T, ov), (ou + La / T, ov + w / T), (ou, ov + w / T)]
    with S(mb, surf, force=True):
        if sides:
            prism(mb, pts, 0.0, d, c)
        else:
            poly(mb, [(d, u, z) for u, z in pts], c, want=(1, 0, 0), uvs=uvs)
            # zijkanten (dikte d): de balk ligt op de muur, niet erin geschilderd
            for (p, q) in ((pts[0], pts[1]), (pts[2], pts[3])):
                ed = Vector((q[0] - p[0], q[1] - p[1]))
                poly(mb, [(0.0, p[0], p[1]), (0.0, q[0], q[1]), (d, q[0], q[1]), (d, p[0], p[1])], c,
                     want=(0, ed.y, -ed.x) if p is pts[0] else (0, ed.y, -ed.x),
                     uvs=[(ou, ov), (ou + La / T, ov), (ou + La / T, ov + d / T), (ou, ov + d / T)])


def panel(mb, u0, u1, z0, z1, c, k='mat', du=None, dz=None, stagger=False, a=0.0, seed=0, x=0.0):
    """Muurvlak (normaal +x) als één vlak: de textuur levert blokken/stenen en
    to_object_tex knipt het later op voor verwering. du/dz/a worden genegeerd
    (oude blokverdeling met kleurvariatie botst met de textuur)."""
    poly(mb, [(x, u0, z0), (x, u1, z0), (x, u1, z1), (x, u0, z1)], c, k, want=(1, 0, 0))


def gable_panel(mb, u0, u1, z0, h, c, k='mat', dz=None, du=None, stagger=False, a=0.0, x=0.0):
    """Driehoekige topgevel (top midden boven u0..u1) als één vlak."""
    um = (u0 + u1) / 2
    poly(mb, [(x, u0, z0), (x, u1, z0), (x, um, z0 + h)], c, k, want=(1, 0, 0))


def gable_boards(mb, u0, u1, z0, h, c, du=0.25, a=0.08):
    """Topgevel van verticale planken (chalet): planken zitten in de textuur."""
    with S(mb, 'planks', c, force=True):
        gable_panel(mb, u0, u1, z0, h, c)


def shell(mb, x0, x1, y0, y1, z0, z1, c, faces=('x', '-x', 'y', '-y'), **kw):
    """Vier buitenmuren (alleen buitenkant) van een rechthoekig volume."""
    spec = {'x': (x1, y0, y1), '-x': (-x0, -y1, -y0), 'y': (y1, -x1, -x0), '-y': (-y0, x0, x1)}
    for f in faces:
        d, u0, u1 = spec[f]
        with F(mb, f, d):
            panel(mb, u0, u1, z0, z1, c, **kw)


def stones(mb, u0, u1, z0, z1, x0, x1, c, bw=0.8, a=0.08, rows=1, surf='stone'):
    """Plint: één iets uitstekende band in breuksteen (de stenen zitten in de textuur)."""
    with S(mb, surf, c, force=True):
        fbox(mb, u0, u1, z0, z1, x0, x1, c, bottom=False)

def arch_poly(u, z, w, h, n=8):
    hw = w / 2
    zs = z + h - hw
    return [(u - hw, z), (u + hw, z)] + [(u + hw * math.cos(math.pi * i / n), zs + hw * math.sin(math.pi * i / n))
                                         for i in range(n + 1)]


def arc_ring(mb, u, zs, r0, r1, x0, x1, c, k='mat', n=8, outer=True):
    """Halve boog (ring) van straal r0 tot r1 boven kämpferhoogte zs."""
    def p(r, a, x):
        return (x, u + r * math.cos(a), zs + r * math.sin(a))
    for i in range(n):
        a0, a1 = math.pi * i / n, math.pi * (i + 1) / n
        am = (a0 + a1) / 2
        poly(mb, [p(r0, a0, x1), p(r1, a0, x1), p(r1, a1, x1), p(r0, a1, x1)], c, k, want=(1, 0, 0))
        if outer:
            poly(mb, [p(r1, a0, x0), p(r1, a1, x0), p(r1, a1, x1), p(r1, a0, x1)], c, k,
                 want=(0, math.cos(am), math.sin(am)))
        poly(mb, [p(r0, a0, x0), p(r0, a1, x0), p(r0, a1, x1), p(r0, a0, x1)], c, k,
             want=(0, -math.cos(am), -math.sin(am)))


# ------------------------------------------------------------------ ramen en deuren (gevelframe)

# glas: vier interieurvarianten in de glastextuur (kwadranten)
GLASS_Q = {'dark': (0, 0), 'lace': (1, 0), 'sides': (0, 1), 'cafe': (1, 1)}


def glass_uvs(pts, u0, u1, z0, z1, variant):
    """UV's (u, z) → kwadrant van de glastextuur, met een kleine marge."""
    qx, qy = GLASS_Q[variant]
    du, dz = max(u1 - u0, 1e-4), max(z1 - z0, 1e-4)
    return [(qx * 0.5 + 0.02 + (a - u0) / du * 0.46, qy * 0.5 + 0.02 + (b - z0) / dz * 0.46) for a, b in pts]


def wpos(mb, u, z):
    """Wereldpositie van gevelpunt (u, z): sleutel voor 'toeval' per raam."""
    p = mb.xf @ Vector((0.0, u, z))
    return (p.x, p.y, p.z)


def pick_curtain(mb, u, z, glass, curtain=None):
    if curtain is not None:
        return curtain
    if glass != GLASS:
        return 'dark'
    r = rnd(*wpos(mb, u, z), 31)
    return 'dark' if r < 0.3 else 'lace' if r < 0.58 else 'sides' if r < 0.84 else 'cafe'


def glass_pane(mb, u0, u1, z0, z1, x, glass, variant, pts=None):
    """Ruit (rechthoek of veelhoek pts in (u, z)) met interieur-UV's."""
    if pts is None:
        pts = [(u0, z0), (u1, z0), (u1, z1), (u0, z1)]
    poly(mb, [(x, a, b) for a, b in pts], glass, 'glass', want=(1, 0, 0),
         uvs=glass_uvs(pts, u0, u1, z0, z1, variant))


def streaks(mb, u0, u1, ztop):
    """Regenstrepen onder een vensterbank: smalle donkere banen op de muur
    (zelfde materiaal en wereld-UV's als de muur, dus naadloos), vervagend
    naar onder. Alleen als er een muurcontext met kleur is."""
    wl = mb.wall()
    if wl is None:
        return
    surf, c, zmin = wl
    key = wpos(mb, (u0 + u1) / 2, ztop)
    n = 2 + int(rnd(*key, 41) * 3)
    with S(mb, surf, c, force=True):
        for i in range(n):
            r1, r2, r3 = rnd(*key, i, 1), rnd(*key, i, 2), rnd(*key, i, 3)
            t = r1 ** 0.6 if i % 2 else 1 - r1 ** 0.6       # vaker bij de uiteinden
            uu = u0 + 0.05 + (u1 - u0 - 0.1) * t
            wd = 0.04 + 0.1 * r2
            L = min(0.45 + 1.3 * r3, ztop - max(0.15, zmin + 0.05))
            if L < 0.25:
                continue
            x = 0.006 + 0.0015 * i
            zm = ztop - 0.3 * L
            dk = 0.74 + 0.1 * r2
            poly(mb, [(x, uu - wd / 2, zm), (x, uu + wd / 2, zm), (x, uu + wd / 2, ztop), (x, uu - wd / 2, ztop)],
                 c, want=(1, 0, 0), muls=[dk + 0.05, dk + 0.05, dk, dk])
            poly(mb, [(x, uu - wd * 0.35, ztop - L), (x, uu + wd * 0.35, ztop - L), (x, uu + wd / 2, zm),
                      (x, uu - wd / 2, zm)], c, want=(1, 0, 0), muls=[1.0, 1.0, dk + 0.05, dk + 0.05])


def win(mb, u, z, w, h, frame=WHITE, glass=GLASS, surround=None, sd=0.11, st=0.14, fd=0.07, ft=0.06,
        bars=True, shutters=None, sill=None, flowers=None, arch=False, hood=None, lintel=None,
        sash=False, keystone=None, curtain=None):
    """Raam: glas iets terug (met interieur: donker, vitrage, gordijnen of
    caféstores), kozijn, optioneel stenen omlijsting, luiken met lamellen,
    vensterbank met regenstrepen eronder, bloembak met geraniums, boog,
    fronton (hood) of latei."""
    hw = w / 2
    zs = z + h - hw if arch else z + h  # waar de boog begint
    var = pick_curtain(mb, u, z, glass, curtain)
    # glas
    if arch:
        glass_pane(mb, u - hw, u + hw, z, z + h, 0.015, glass, var, pts=arch_poly(u, z, w, h, n=6))
    else:
        glass_pane(mb, u - hw, u + hw, z, zs, 0.015, glass, var)
    # kozijn
    if arch:
        fbox(mb, u - hw - ft, u - hw, z - ft, zs, 0, fd, frame, 'satin', skip=('z+',))
        fbox(mb, u + hw, u + hw + ft, z - ft, zs, 0, fd, frame, 'satin', skip=('z+',))
        fbox(mb, u - hw, u + hw, z - ft, z, 0, fd, frame, 'satin', skip=('y-', 'y+'))
        arc_ring(mb, u, zs, hw, hw + ft, 0, fd, frame, 'satin', n=5, outer=surround is None)
    else:
        frame_ring(mb, u - hw, u + hw, z, zs, ft, 0, fd, frame, 'satin', outer=surround is None)
    # roeden
    if bars:
        top = zs + (hw if arch else 0)
        if sash:
            for uu in (u - w / 6, u + w / 6):
                vbar(mb, uu, z, zs, 0.03, 0.04, frame)
            for zz in (z + h * 0.25, z + h * 0.75):
                hbar(mb, u - hw, u + hw, zz, 0.03, 0.04, frame)
            hbar(mb, u - hw, u + hw, z + h * 0.5, 0.06, 0.05, frame)
        else:
            vbar(mb, u, z, top, 0.036, 0.045, frame)
            hbar(mb, u - hw, u + hw, z + (zs - z) * 0.62, 0.036, 0.045, frame)
    e0 = hw + ft
    with S(mb, 'ashlar'):
        if surround is not None:
            if arch:
                fbox(mb, u - e0 - st, u - e0, z - ft - st, zs, 0, sd, surround, skip=('z+',))
                fbox(mb, u + e0, u + e0 + st, z - ft - st, zs, 0, sd, surround, skip=('z+',))
                fbox(mb, u - e0, u + e0, z - ft - st, z - ft, 0, sd, surround, skip=('y-', 'y+'))
                arc_ring(mb, u, zs, e0, e0 + st, 0, sd, surround, n=5)
            else:
                frame_ring(mb, u - e0, u + e0, z - ft, zs + ft, st, 0, sd, surround)
            e0 += st
        if keystone is not None:
            kz = zs + (hw + ft + (st if surround is not None else 0) if arch else ft + (st if surround is not None else 0))
            fbox(mb, u - 0.12, u + 0.12, kz - 0.25, kz + 0.06, 0, sd + 0.04, keystone)
        if lintel is not None:
            fbox(mb, u - e0 - 0.1, u + e0 + 0.1, zs + ft, zs + ft + 0.22, 0, 0.07, lintel)
        if hood is not None:
            z0 = zs + ft + (st if surround is not None else 0.1)
            fbox(mb, u - e0 - 0.12, u + e0 + 0.12, z0, z0 + 0.1, 0, sd + 0.1, hood)
            prism(mb, [(u - e0 - 0.1, z0 + 0.1), (u + e0 + 0.1, z0 + 0.1), (u, z0 + 0.48)], 0, sd + 0.07, hood)
        if sill is not None:
            sz = z - ft - (st if (surround is not None and arch) else 0) - 0.005
            fbox(mb, u - e0 - 0.05, u + e0 + 0.05, sz - 0.08, sz, 0, sd + 0.06 if surround is not None else 0.16, sill)
    if sill is not None and flowers is None:
        streaks(mb, u - e0, u + e0, sz - 0.08)
    if shutters is not None:
        for s in (-1, 1):
            a0, a1 = u + s * e0, u + s * (e0 + hw + ft * 0.5)
            ua, ub = min(a0, a1), max(a0, a1)
            za, zb = z - ft, zs + ft
            fbox(mb, ua, ub, za, zb, 0.0, 0.04, shutters, 'satin', skip=('x+',))
            uvs = [(0, 0), (1, 0), (1, 1), (0, 1)] if s < 0 else [(1, 0), (0, 0), (0, 1), (1, 1)]
            with S(mb, 'shutter', force=True):
                poly(mb, [(0.04, ua, za), (0.04, ub, za), (0.04, ub, zb), (0.04, ua, zb)], shutters, 'satin',
                     want=(1, 0, 0), uvs=uvs)
    if flowers is not None:
        zt = z - ft - 0.09
        with S(mb, 'planks', force=True):
            fbox(mb, u - hw, u + hw, zt - 0.24, zt, 0.03, 0.25, flowers)
        streaks(mb, u - hw, u + hw, zt - 0.24)
        with S(mb, 'misc', force=True):
            n = max(2, int(w / 0.22))
            pts = [(u - hw - 0.03, zt - 0.02)]
            for i in range(n + 1):
                uu = u - hw + w * i / n
                pts.append((uu, zt + 0.07 + 0.09 * rnd(uu, z, 1)))
            pts.append((u + hw + 0.03, zt - 0.02))
            prism(mb, pts, 0.06, 0.27, jc(LEAF, 0.1))
            for i in range(n):
                uu = u - hw + w * (i + 0.5) / n
                col = GERAN[int(rnd(uu, z, 2) * 4)]
                octa(mb, (0.18 + 0.07 * rnd(uu, z, 3), uu, zt + 0.17 + 0.06 * rnd(uu, z, 4)), 0.09, col)
                if i % 2 == 0:  # hangende ranken
                    octa(mb, (0.28, uu + 0.05, zt - 0.1), 0.07, 0x4c8a34, sz=0.14)


def winl(mb, u, z, w, h, frame=WHITE, glass=GLASS, sill=None, curtain=None):
    """Goedkoop raam (achtergevels): plat kozijn + glas (+ vensterbank)."""
    fquad(mb, u - w / 2 - 0.07, u + w / 2 + 0.07, z - 0.07, z + h + 0.07, 0.01, frame, 'satin')
    glass_pane(mb, u - w / 2, u + w / 2, z, z + h, 0.02, glass, pick_curtain(mb, u, z, glass, curtain))
    if sill is not None:
        with S(mb, 'ashlar'):
            fbox(mb, u - w / 2 - 0.1, u + w / 2 + 0.1, z - 0.15, z - 0.075, 0, 0.12, sill)
        streaks(mb, u - w / 2 - 0.1, u + w / 2 + 0.1, z - 0.15)


def door_(mb, u, w, h, c=0x6b3b24, frame=None, st=0.16, sd=0.1, arch=False, z=0.0, double=False,
          step=None, glass=None):
    """Voordeur (houten planken of geschilderd paneel), omlijsting en stoep."""
    hw = w / 2
    zs = z + h - hw if arch else z + h
    wood = _is_wood(lin(c))
    if arch:
        poly(mb, [(0.04, a, b) for a, b in arch_poly(u, z, w, h, n=6)], c, 'satin', want=(1, 0, 0))
    else:
        fquad(mb, u - hw, u + hw, z, zs, 0.04, c, 'satin')
    dk = shade(c, 0.7)
    if double:
        vbar(mb, u, z, zs, 0.04, 0.055, dk)
        for s in (-1, 1):
            uu = u + s * hw / 2
            fquad(mb, uu - hw / 2 + 0.1, uu + hw / 2 - 0.1, z + 0.2, z + (zs - z) * 0.45, 0.05, dk, 'satin')
            if glass is not None:
                glass_pane(mb, uu - hw / 2 + 0.12, uu + hw / 2 - 0.12, z + (zs - z) * 0.55, zs - 0.15, 0.05, glass,
                           'dark')
            else:
                fquad(mb, uu - hw / 2 + 0.12, uu + hw / 2 - 0.12, z + (zs - z) * 0.55, zs - 0.15, 0.05, dk, 'satin')
    else:
        if not wood:   # geschilderde deur: paneelnaden; houten deur: planken zitten in de textuur
            for i in range(1, 4):
                uu = u - hw + w * i / 4
                fquad(mb, uu - 0.012, uu + 0.012, z + 0.05, zs - 0.05, 0.045, dk, 'satin')
        if glass is not None:
            glass_pane(mb, u - hw + 0.12, u + hw - 0.12, z + h * 0.55, zs - 0.12, 0.05, glass,
                       pick_curtain(mb, u, z + 1.0, glass, None if not wood else 'lace'))
    octa(mb, (0.08, u + hw - 0.14, z + 1.02), 0.04, 0xc9a646, 'metal')
    with S(mb, 'ashlar'):
        if frame is not None:
            fbox(mb, u - hw - st, u - hw, z, zs, 0, sd, frame, skip=('z-', 'z+') if not arch else ('z-',))
            fbox(mb, u + hw, u + hw + st, z, zs, 0, sd, frame, skip=('z-', 'z+') if not arch else ('z-',))
            if arch:
                arc_ring(mb, u, zs, hw, hw + st, 0, sd, frame, n=6)
            else:
                fbox(mb, u - hw - st, u + hw + st, zs, zs + st, 0, sd, frame)
        if step is not None:
            fbox(mb, u - hw - 0.25, u + hw + 0.25, ZB, z + 0.02, 0, 0.4, step, bottom=False)

# ------------------------------------------------------------------ daken

def ridge_roll(mb, xm, zr, T0, T1, r, c, n=5):
    """Nokvorst: halve rol van holle pannen langs T (dakframe), met expliciete
    UV's in de pannentextuur (één kolom), zodat de overlappende vorsten te zien zijn."""
    L = 2.0
    with S(mb, 'tile_barrel', force=True):
        for i in range(n):
            a0, a1 = math.pi * i / n, math.pi * (i + 1) / n
            p = [(xm + r * math.cos(a0), zr + r * math.sin(a0) * 0.8), (xm + r * math.cos(a1), zr + r * math.sin(a1) * 0.8)]
            u0, u1 = i / n * 0.25, (i + 1) / n * 0.25
            am = (a0 + a1) / 2
            poly(mb, [(p[0][0], T0, p[0][1]), (p[0][0], T1, p[0][1]), (p[1][0], T1, p[1][1]), (p[1][0], T0, p[1][1])],
                 c, want=(math.cos(am), 0, math.sin(am)),
                 uvs=[(u0, 0), (u0, (T1 - T0) / L), (u1, (T1 - T0) / L), (u1, 0)])
        for T, sg in ((T0, -1), (T1, 1)):
            pts = [(xm + r * math.cos(math.pi * i / n), T, zr + r * math.sin(math.pi * i / n) * 0.8) for i in range(n + 1)]
            poly(mb, pts, shade(c, 0.8) if isinstance(c, int) else c, want=(0, sg, 0))


def roof_gable(mb, x0, x1, y0, y1, z, h, c, over=0.5, overg=0.4, th=0.14, ridge='y', row=0.42, seg=2.0,
               step=0.0, a=0.07, under=None, fascia=None, ridge_c=None, gutter=None, barrel=False, seed=0,
               ridge_r=0.11, verge=None, surf=None, trim='planks', ridge_roll_=True):
    """Zadeldak: per dakvlak één vlak met pannen-/leientextuur (rijen
    evenwijdig aan de goot), windveren, boeiboord, onderzijde, goot en
    nokvorst. De onderkant van het dak gaat door de muurhoeken (x0|x1, z),
    dus topgevels sluiten precies. barrel=True: Provençaalse holle pannen
    (geometrische ribbels van nok naar goot, met expliciete UV's per kolom).
    surf = oppervlak van het dakvlak (standaard 'tile_flat' of 'tile_barrel'),
    trim = oppervlak van windveer/boeiboord/onderzijde.
    Geeft info terug om dakkapellen/dakramen te plaatsen."""
    surf = surf or ('tile_barrel' if barrel else 'tile_flat')
    if ridge == 'x':
        mb.at((0, 0, 0), rz=90)
        X0, X1, Y0, Y1 = y0, y1, -x1, -x0
    else:
        X0, X1, Y0, Y1 = x0, x1, y0, y1
    M = mb.xf.copy()
    xm = (X0 + X1) / 2
    half = (X1 - X0) / 2
    tn = h / half
    cs = math.cos(math.atan(tn))
    thv = th / cs
    D = half + over
    L = D / cs
    T0, T1 = Y0 - overg, Y1 + overg
    under = under if under is not None else shade(c, 0.5)
    fascia = fascia if fascia is not None else shade(c, 0.62)
    verge = verge if verge is not None else fascia

    def P(s, d, t, o):
        return (xm + s * d, t, z + h - d * tn + o)
    bh = 0.075
    for s in (1, -1):
        if barrel:
            ncol = max(2, round((T1 - T0) / 0.32))
            nch = max(1, round(L / 2.6))
            ds = [D * i / nch for i in range(nch + 1)]
            LV = 2.0     # textuur: 2 m langs de helling

            def V(d):
                return (L - d / cs) / LV
            with S(mb, surf, force=True):
                for j in range(ncol):
                    ta = T0 + (T1 - T0) * j / ncol
                    tb = T0 + (T1 - T0) * (j + 1) / ncol
                    tm = (ta + tb) / 2
                    q = (j % 4) / 4
                    for i in range(nch):
                        da, db = ds[i], ds[i + 1]
                        poly(mb, [P(s, da, ta, thv), P(s, da, tm, thv + bh), P(s, db, tm, thv + bh), P(s, db, ta, thv)],
                             c, want=(0, 0, 1), uvs=[(q, V(da)), (q + 0.125, V(da)), (q + 0.125, V(db)), (q, V(db))])
                        poly(mb, [P(s, da, tm, thv + bh), P(s, da, tb, thv), P(s, db, tb, thv), P(s, db, tm, thv + bh)],
                             c, want=(0, 0, 1),
                             uvs=[(q + 0.125, V(da)), (q + 0.25, V(da)), (q + 0.25, V(db)), (q + 0.125, V(db))])
                    poly(mb, [P(s, D, ta, thv), P(s, D, tb, thv), P(s, D, tm, thv + bh)], shade(c, 0.75) if isinstance(c, int) else c,
                         want=(s, 0, 0))
            top_e = thv
            with S(mb, trim, force=True):
                for T, sg in ((T0, -1), (T1, 1)):
                    poly(mb, [P(s, 0, T, 0), P(s, D, T, 0), P(s, D, T, thv), P(s, 0, T, thv)], verge, want=(0, sg, 0))
        else:
            with S(mb, surf, force=True):
                poly(mb, [P(s, 0, T0, thv), P(s, 0, T1, thv), P(s, D, T1, thv), P(s, D, T0, thv)], c, want=(0, 0, 1))
            top_e = thv + 0.02
            # windveer: één plank over de kopse kant (steekt iets boven de pannen uit)
            with S(mb, trim, force=True):
                for T, sg in ((T0 - 0.004, -1), (T1 + 0.004, 1)):
                    poly(mb, [P(s, 0, T, -0.02), P(s, D, T, -0.02), P(s, D, T, top_e + 0.025), P(s, 0, T, top_e + 0.025)],
                         verge, want=(0, sg, 0))
        with S(mb, trim, force=True):
            # boeiboord (goot-kant) en onderzijde
            poly(mb, [P(s, D, T0, 0), P(s, D, T1, 0), P(s, D, T1, top_e), P(s, D, T0, top_e)], fascia, want=(s, 0, 0))
            poly(mb, [P(s, 0, T0, 0), P(s, 0, T1, 0), P(s, D, T1, 0), P(s, D, T0, 0)], under, want=(0, 0, -1))
        if gutter is not None:
            cyl(mb, P(s, D + 0.07, T0, -0.04), P(s, D + 0.07, T1, -0.04), 0.075, c=gutter, k='metal',
                segs=6, smooth=False)
    rz = z + h + thv + (bh * 0.6 if barrel else 0.0)
    rc = ridge_c if ridge_c is not None else shade(c, 0.85)
    if ridge_roll_:
        ridge_roll(mb, xm, rz - ridge_r * 0.5, T0 - 0.03, T1 + 0.03, ridge_r * 1.25, rc)
    else:
        with S(mb, trim, force=True):
            cyl(mb, (xm, T0 - 0.03, rz), (xm, T1 + 0.03, rz), ridge_r, c=rc, segs=6, smooth=False)
    if ridge == 'x':
        mb.pop()
    return dict(M=M, P=P, xm=xm, z=z, h=h, tn=tn, thv=thv, D=D, T0=T0, T1=T1, step=0.02, half=half)

def downpipe(mb, info, s, t, wall_off, zbot=ZB + 0.3, c=ZINC):
    """Regenpijp van de goot naar de grond (in het dakframe van `info`)."""
    P = info['P']
    D = info['D']
    mb.push(info['M'])
    g = Vector(P(s, D + 0.07, t, -0.08))
    wpt = Vector(P(s, info['half'] + wall_off, t, 0))
    tube(mb, [g, (g.x, g.y, g.z - 0.25), (wpt.x, wpt.y, g.z - 0.6), (wpt.x, wpt.y, zbot)], 0.05, c, 'metal',
         segs=6, smooth=False)
    mb.pop()


def skylight(mb, info, s, d0, d1, t0, t1, frame=0x4f5357, glass=0x34485a):
    """Dakraam plat op het dakvlak."""
    P = info['P']
    o = info['thv'] + info['step']
    mb.push(info['M'])
    hi = o + 0.09
    poly(mb, [P(s, d0, t0, hi), P(s, d0, t1, hi), P(s, d1, t1, hi), P(s, d1, t0, hi)], frame, 'satin', want=(0, 0, 1))
    poly(mb, [P(s, d0 + 0.08, t0 + 0.08, hi + 0.01), P(s, d0 + 0.08, t1 - 0.08, hi + 0.01),
              P(s, d1 - 0.08, t1 - 0.08, hi + 0.01), P(s, d1 - 0.08, t0 + 0.08, hi + 0.01)], glass, 'glass',
         want=(0, 0, 1))
    for (pa, pb, wv) in (((d0, t0), (d0, t1), (-s, 0, 0)), ((d1, t0), (d1, t1), (s, 0, 0)),
                         ((d0, t0), (d1, t0), (0, -1, 0)), ((d0, t1), (d1, t1), (0, 1, 0))):
        poly(mb, [P(s, pa[0], pa[1], 0.0), P(s, pb[0], pb[1], 0.0), P(s, pb[0], pb[1], hi), P(s, pa[0], pa[1], hi)],
             frame, 'satin', want=wv)
    mb.pop()


def dormer(mb, info, t, dfront, w, hw, rh, wall_c, roof_c, wall_surf='plaster', **winkw):
    """Dakkapel op het +X-dakvlak van een dak met nok langs Y."""
    xm, z, h, tn, thv = info['xm'], info['z'], info['h'], info['tn'], info['thv']
    zr = z + h - dfront * tn + thv
    zt = zr + hw
    zr2 = zt + rh
    dback = max(0.15, (z + h + thv - zr2 - 0.12) / tn)
    xf, xb = xm + dfront, xm + dback
    with S(mb, wall_surf, wall_c):
        bx(mb, (xb, t - w / 2, zr - 0.6), (xf, t + w / 2, zt), wall_c, skip=('x-', 'z-', 'z+'))
        with F(mb, 'x', xf):
            poly(mb, [(0, t - w / 2, zt), (0, t + w / 2, zt), (0, t, zr2)], wall_c, want=(1, 0, 0))
            win(mb, t, zr + 0.28, w - 0.55, hw - 0.5, **winkw)
    roof_gable(mb, xb - 0.3, xf, t - w / 2, t + w / 2, zt, rh, roof_c, over=0.16, overg=0.22, th=0.1,
               ridge='x', row=0.3, seg=2.0, ridge_r=0.08)


def chimney(mb, x, y, z0, z1, sw=0.65, c=0x9d5b45, cap=0x6f6a64, surf='brick'):
    with S(mb, surf, c, force=True):
        bx(mb, (x - sw / 2, y - sw / 2, z0), (x + sw / 2, y + sw / 2, z1), c, skip=('z-',))
    with S(mb, 'ashlar', force=True):
        bx(mb, (x - sw / 2 - 0.08, y - sw / 2 - 0.08, z1), (x + sw / 2 + 0.08, y + sw / 2 + 0.08, z1 + 0.14), cap)
    with S(mb, 'misc', force=True):
        bx(mb, (x - 0.12, y - 0.12, z1 + 0.14), (x + 0.12, y + 0.12, z1 + 0.45), 0x5a5550)


def stone_cyl(mb, cx, cy, r, z0, z1, c, segs=18, dz=0.5, a=0.1, stagger=True, top=False, surf='stone'):
    """Ronde (toren)muur: één band vlakken met cilindrische UV's (omtrek =
    geheel aantal textuurtegels, dus geen naad)."""
    T = TEXTILE[surf]
    nt = max(1, round(2 * math.pi * r / T))
    angs = [2 * math.pi * j / segs for j in range(segs + 1)]
    with S(mb, surf, c, force=True):
        for j in range(segs):
            a0, a1 = angs[j], angs[j + 1]
            pts = [(cx + r * math.cos(a0), cy + r * math.sin(a0), z0), (cx + r * math.cos(a1), cy + r * math.sin(a1), z0),
                   (cx + r * math.cos(a1), cy + r * math.sin(a1), z1), (cx + r * math.cos(a0), cy + r * math.sin(a0), z1)]
            u0, u1 = nt * j / segs, nt * (j + 1) / segs
            am = (a0 + a1) / 2
            poly(mb, pts, c, want=(math.cos(am), math.sin(am), 0),
                 uvs=[(u0, z0 / T), (u1, z0 / T), (u1, z1 / T), (u0, z1 / T)])
        if top:
            poly(mb, [(cx + r * math.cos(2 * math.pi * j / segs), cy + r * math.sin(2 * math.pi * j / segs), z1)
                      for j in range(segs)], c, want=(0, 0, 1))


def cone_roof(mb, cx, cy, z0, r0, z1, c, segs=18, rows=9, a=0.08, kick=0.3, finial=0x3a3a3a, surf='tile_flat'):
    """Spitse kegeldak met licht uitlopende voet (pannen of leien in de textuur)."""
    prof = [(r0 + kick, z0), (r0, z0 + kick * 1.2), (0.0, z1)]
    with S(mb, surf, force=True):
        lathe(mb, prof, c, 'mat', segs=segs, smooth=False, center=(cx, cy, 0))
    cyl(mb, (cx, cy, z1 - 0.2), (cx, cy, z1 + 0.7), 0.05, c=finial, k='metal', segs=5, smooth=False)
    octa(mb, (cx, cy, z1 + 0.35), 0.09, finial, 'metal')

def railing(mb, pts, h=1.0, c=0x8d9196, post=1.0, k='metal', r=0.03):
    """Leuning langs een polylijn (staanders + twee regels)."""
    for (p, q) in zip(pts, pts[1:]):
        p, q = Vector(p), Vector(q)
        L = (q - p).length
        n = max(1, round(L / post))
        for i in range(n + 1):
            pp = p + (q - p) * (i / n)
            cyl(mb, pp, pp + Vector((0, 0, h)), r, c=c, k=k, segs=4, smooth=False, caps=(False, True))
        for zz in (h, h * 0.5):
            cyl(mb, p + Vector((0, 0, zz)), q + Vector((0, 0, zz)), r * 0.9, c=c, k=k, segs=4, smooth=False)


def finish(mb, coll):
    """Losse punten weg, plattegrond centreren (x/y van de omhullende op 0),
    object maken (oorsprong 0, geen rotatie)."""
    loose = [v for v in mb.bm.verts if not v.link_faces]
    if loose:
        bmesh.ops.delete(mb.bm, geom=loose, context='VERTS')
    xs = [v.co.x for v in mb.bm.verts]
    ys = [v.co.y for v in mb.bm.verts]
    off = Vector(((min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2, 0))
    for v in mb.bm.verts:
        v.co -= off
    return to_object_tex(mb, coll)


def setbase(mb, surf, c=None, zmin=None):
    """Basis-oppervlak van het gebouw (vervangt de hele contextstapel);
    c = muurkleur voor regenstrepen onder vensterbanken, zmin = onderkant van
    dat muurvlak."""
    mb.ctx[:] = [(surf, False, c, zmin)]


# ================================================================== B01 vakwerkhuis

def b01(coll):
    mb = TMB('B01_vakwerkhuis')
    X, Y, WT = 3.8, 5.5, 5.4
    PL, ST, SH = 0xf0e4c6, 0xa69684, 0x4d6b45
    h = X * math.tan(math.radians(55))
    setbase(mb, 'plaster', PL)
    shell(mb, -X, X, -Y, Y, ZB, WT, PL, du=2.8, dz=2.9, a=0.025)
    for f, u0, u1 in (('y', -X, X), ('-y', -X, X)):
        with F(mb, f, Y):
            gable_panel(mb, u0, u1, WT, h, PL, dz=1.8, a=0.025)
    # plint
    for f, d, hw_ in (('x', X, Y), ('-x', X, Y), ('y', Y, X), ('-y', Y, X)):
        with F(mb, f, d):
            stones(mb, -hw_ - 0.06, hw_ + 0.06, ZB, 0.5, 0, 0.06, ST, bw=2.2, a=0.08)

    def upper_timber(hw_, wins, cross=True):
        """Vakwerk op de verdieping: stijlen naast de ramen, regels, Andreaskruisen."""
        beam(mb, -hw_ + 0.12, 0.5, -hw_ + 0.12, WT, 0.22)
        beam(mb, hw_ - 0.12, 0.5, hw_ - 0.12, WT, 0.22)
        beam(mb, -hw_, 0.56, hw_, 0.56, 0.14)
        beam(mb, -hw_, 2.82, hw_, 2.82, 0.26, d=0.06)
        beam(mb, -hw_, WT - 0.1, hw_, WT - 0.1, 0.2)
        beam(mb, -hw_, 3.55, hw_, 3.55, 0.14)
        posts = [-hw_ + 0.12]
        for u in wins:
            for s in (-1, 1):
                posts.append(u + s * 0.66)
                beam(mb, u + s * 0.66, 2.95, u + s * 0.66, WT - 0.2, 0.16)
            if cross:
                beam(mb, u - 0.58, 2.97, u + 0.58, 3.5, 0.11)
                beam(mb, u - 0.58, 3.5, u + 0.58, 2.97, 0.11)
        posts.append(hw_ - 0.12)
        posts.sort()
        for i, (pa, pb) in enumerate(zip(posts, posts[1:])):
            if pb - pa > 0.55:
                if (pa + pb) / 2 < 0:
                    beam(mb, pa + 0.08, 2.97, pb - 0.08, WT - 0.22, 0.15)
                else:
                    beam(mb, pa + 0.08, WT - 0.22, pb - 0.08, 2.97, 0.15)
        # schoren op de begane grond bij de hoeken
        beam(mb, -hw_ + 0.2, 1.7, -hw_ + 0.95, 2.72, 0.14)
        beam(mb, hw_ - 0.2, 1.7, hw_ - 0.95, 2.72, 0.14)

    # voorgevel
    with F(mb, 'x', X):
        wins = [-3.7, -1.25, 1.25, 3.7]
        upper_timber(Y, wins)
        for u in wins:
            win(mb, u, 3.75, 0.9, 1.2, shutters=SH, sill=0xd9cdb5, flowers=0x5a3a22)
        for u in (-1.25, 1.25, 3.7):
            win(mb, u, 1.0, 0.9, 1.25, shutters=SH, sill=0xd9cdb5, surround=0xc9a98c, st=0.1)
        door_(mb, -3.7, 1.05, 2.15, 0x6a3f22, frame=0xc9a98c, glass=GLASS, step=ST)
        cyl(mb, (0.0, -2.45, 2.35), (0.45, -2.45, 2.35), 0.025, c=0x222222, k='metal', segs=4, smooth=False)
        octa(mb, (0.45, -2.45, 2.15), 0.14, 0xf4e6a0, 'glass', sz=0.22)  # gevellantaarn
    # achtergevel (eenvoudiger)
    with F(mb, '-x', X):
        beam(mb, -Y, 2.82, Y, 2.82, 0.26, d=0.06)
        beam(mb, -Y, WT - 0.1, Y, WT - 0.1, 0.2)
        for u in (-Y + 0.12, Y - 0.12):
            beam(mb, u, 0.5, u, WT, 0.22)
        for u in (-3.0, 0.0, 3.0):
            beam(mb, u - 0.66, 2.95, u - 0.66, WT - 0.2, 0.16)
            beam(mb, u + 0.66, 2.95, u + 0.66, WT - 0.2, 0.16)
            winl(mb, u, 3.75, 0.9, 1.2, sill=0xd9cdb5)
        for u in (-2.0, 2.0):
            winl(mb, u, 1.0, 0.9, 1.2, sill=0xd9cdb5)
    # zijgevels met topgevel-vakwerk
    for f in ('y', '-y'):
        with F(mb, f, Y):
            upper_timber(X, [-1.6, 1.6])
            for u in (-1.6, 1.6):
                win(mb, u, 3.75, 0.9, 1.2, shutters=SH, sill=0xd9cdb5, flowers=0x5a3a22 if f == '-y' else None)
            win(mb, 1.6 if f == 'y' else -1.6, 1.0, 0.9, 1.25, shutters=SH, sill=0xd9cdb5)
            # topgevel: regels, stijlen, schoren, randbalken
            hz = lambda z: X * (1 - (z - WT) / h)  # halve breedte op hoogte z
            beam(mb, -X + 0.1, WT, -0.05, WT + h - 0.12, 0.2)
            beam(mb, X - 0.1, WT, 0.05, WT + h - 0.12, 0.2)
            for zz in (WT + 1.85, WT + 3.55):
                beam(mb, -hz(zz) + 0.05, zz, hz(zz) - 0.05, zz, 0.16)
            for u in (-0.45, 0.45):
                beam(mb, u, WT, u, WT + 3.55, 0.15)
            beam(mb, 0, WT + 3.55, 0, WT + h - 0.2, 0.15)
            for s in (-1, 1):
                beam(mb, s * 0.5, WT + 0.05, s * 1.35, WT + 1.8, 0.14)
                beam(mb, s * 2.85, WT + 0.05, s * 2.2, WT + 1.0, 0.14)
                beam(mb, s * 0.5, WT + 1.9, s * 1.05, WT + 3.5, 0.13)
                win(mb, s * 1.95, WT + 0.4, 0.62, 0.9, sill=0xd9cdb5)
            win(mb, 0, WT + 2.25, 0.55, 0.8, bars=False)
    info = roof_gable(mb, -X, X, -Y, Y, WT, h, TILE, over=0.55, overg=0.45, ridge='y', row=0.36, seg=1.3,
                      gutter=ZINC, fascia=0x5a3a26, verge=0x5a3a26)
    for t in (-2.45, 2.45):
        dormer(mb, info, t, 2.35, 1.45, 1.25, 0.75, PL, TILE, shutters=None, frame=WHITE)
    for t in (-Y + 0.3, Y - 0.3):
        downpipe(mb, info, 1, t, 0.12)
    chimney(mb, -1.0, -3.3, 8.0, WT + h + 0.9)
    return finish(mb, coll)


# ================================================================== B02 roze herenhuis

def b02(coll):
    mb = TMB('B02_roze_herenhuis')
    X, Y, WT = 5.0, 4.5, 7.0
    PK, SR, SH = 0xe7ae9c, 0xc4826f, 0x6a4128
    h = 4.5
    J = 0.25  # overstek van de topgevel (jetty)
    setbase(mb, 'plaster', PK)
    shell(mb, -X, X, -Y, Y, ZB, WT, PK, du=2.3, dz=2.35, a=0.03)
    with F(mb, 'x', X + J):
        gable_panel(mb, -Y, Y, WT, h, 0xf2e6cf, dz=1.5, a=0.02)
    with F(mb, '-x', X):
        gable_panel(mb, -Y, Y, WT, h, PK, dz=2.25, a=0.03)
    for f, d, hw_ in (('x', X, Y), ('-x', X, Y), ('y', Y, X), ('-y', Y, X)):
        with F(mb, f, d):
            stones(mb, -hw_ - 0.06, hw_ + 0.06, ZB, 0.35, 0, 0.06, 0x9c8f82, bw=2.5)
            with S(mb, 'ashlar'):
                fbox(mb, -hw_ - 0.04, hw_ + 0.04, 2.8, 2.95, 0, 0.05, SR)   # lijst tussen verdiepingen
    with F(mb, 'x', X):
        # schuurdeur en garagedeur
        for u, w, hh in ((-2.15, 2.4, 2.5), (2.25, 2.2, 2.3)):
            with S(mb, 'planks', force=True):
                fbox(mb, u - w / 2, u + w / 2, 0, hh, 0, 0.05, 0x6e4426, 'satin')
                fbox(mb, u - w / 2 + 0.1, u + w / 2 - 0.1, hh * 0.5 - 0.06, hh * 0.5 + 0.06, 0.05, 0.08, 0x553218)
            for zz in (0.5, hh - 0.6):
                fbox(mb, u - 0.08, u - 0.03, zz, zz + 0.25, 0.05, 0.09, 0x2a2a2a, 'metal')
            with S(mb, 'ashlar'):
                fbox(mb, u - w / 2 - 0.2, u - w / 2, 0, hh + 0.2, 0, 0.1, SR)
                fbox(mb, u + w / 2, u + w / 2 + 0.2, 0, hh + 0.2, 0, 0.1, SR)
                fbox(mb, u - w / 2 - 0.2, u + w / 2 + 0.2, hh, hh + 0.25, 0, 0.12, SR)
        win(mb, 0.05, 1.3, 0.55, 0.8, surround=SR, st=0.12, sill=SR, bars=False)
        for z in (3.25, 5.3):
            for u in (-2.7, 0.0, 2.7):
                win(mb, u, z, 0.95, 1.3 if z < 4 else 1.15, surround=SR, st=0.12, sill=SR, shutters=SH,
                    flowers=0x6b4128 if z < 4 and u != 0 else None)
        with S(mb, 'timber', force=True):
            fbox(mb, -Y - 0.05, Y + 0.05, WT - 0.28, WT, 0, J + 0.04, TIMBER)    # draagbalk overstek
            for i in range(10):
                uu = -Y + 0.3 + i * (2 * Y - 0.6) / 9
                fbox(mb, uu - 0.08, uu + 0.08, WT - 0.42, WT - 0.28, 0, J + 0.02, TIMBER)
    setbase(mb, 'plaster', 0xf2e6cf)
    with F(mb, 'x', X + J):
        hz = lambda z: Y * (1 - (z - WT) / h)
        beam(mb, -Y + 0.1, WT, -0.05, WT + h - 0.12, 0.2)
        beam(mb, Y - 0.1, WT, 0.05, WT + h - 0.12, 0.2)
        beam(mb, -Y, WT + 0.08, Y, WT + 0.08, 0.18)
        for zz in (WT + 1.6, WT + 3.05):
            beam(mb, -hz(zz) + 0.05, zz, hz(zz) - 0.05, zz, 0.16)
        for s in (-1, 1):
            for u in (0.42, 1.58):
                beam(mb, s * u, WT + 0.1, s * u, WT + 1.6, 0.15)
            beam(mb, s * 1.7, WT + 0.15, s * 3.2, WT + 1.5, 0.15)
            beam(mb, s * 3.4, WT + 0.15, s * 2.4, WT + 1.5, 0.13)
            beam(mb, s * 0.3, WT + 1.68, s * 1.25, WT + 2.98, 0.13)
            win(mb, s * 1.0, WT + 0.35, 0.62, 0.95, shutters=SH, sill=0xd9cdb5)
        beam(mb, 0, WT + 3.05, 0, WT + h - 0.15, 0.15)
        win(mb, 0, WT + 1.95, 0.5, 0.7, bars=False)
    # zijgevels en achtergevel
    setbase(mb, 'plaster', PK)
    for f in ('y', '-y'):
        with F(mb, f, Y):
            for z in (3.25, 5.3):
                for u in (-2.5, 2.5):
                    win(mb, u, z, 0.9, 1.25 if z < 4 else 1.1, surround=SR, st=0.11, sill=SR, shutters=SH)
            win(mb, -1.5, 1.0, 0.9, 1.2, surround=SR, st=0.11, sill=SR, shutters=SH)
            door_(mb, 2.2, 1.0, 2.15, 0x6e4426, frame=SR, step=0x9c8f82)
    with F(mb, '-x', X):
        for u in (-2.0, 2.0):
            winl(mb, u, 3.3, 0.85, 1.2, frame=SR, sill=SR)
            winl(mb, u, 1.0, 0.85, 1.2, frame=SR, sill=SR)
        winl(mb, 0, WT + 0.6, 0.6, 0.9, frame=SR)
    info = roof_gable(mb, -X, X + J, -Y, Y, WT, h, 0x9c4a2e, over=0.45, overg=0.5, ridge='x', row=0.35,
                      seg=1.4, gutter=ZINC)
    for s in (1, -1):
        for t in (-2.6, 1.4):
            skylight(mb, info, s, 1.5, 2.4, t - 0.4, t + 0.4)
        downpipe(mb, info, s, -(X + J) + 0.15, 0.12)
    chimney(mb, -2.6, -0.9, 9.5, WT + h + 0.6, c=0xc7907c, surf='plaster')
    return finish(mb, coll)


# ================================================================== B03 smal blauw

def b03(coll):
    mb = TMB('B03_smal_blauw')
    X, Y = 4.0, 2.5
    J, JS = 0.35, 0.22       # overstek verdieping voor / zijkant
    Z1, WT = 3.0, 5.8
    BL, BL2, SH = 0xb7cde2, 0xc8dbeb, 0x55708e
    hy = Y + JS
    h = hy * math.tan(math.radians(55))
    setbase(mb, 'plaster', BL)
    shell(mb, -X, X, -Y, Y, ZB, Z1, BL, du=1.6, dz=1.8, a=0.03)
    setbase(mb, 'plaster', BL2, zmin=Z1)
    shell(mb, -X, X + J, -hy, hy, Z1, WT, BL2, du=1.5, dz=2.8, a=0.025)
    poly(mb, [(-X, -hy, Z1), (X + J, -hy, Z1), (X + J, hy, Z1), (-X, hy, Z1)], shade(BL2, 0.8), want=(0, 0, -1))
    with F(mb, 'x', X + J):
        gable_panel(mb, -hy, hy, WT, h, BL2, dz=1.3, a=0.025)
    with F(mb, '-x', X):
        gable_panel(mb, -hy, hy, WT, h, BL2, dz=1.3, a=0.025)
    for f, d, hw_ in (('x', X, Y), ('-x', X, Y), ('y', Y, X), ('-y', Y, X)):
        with F(mb, f, d):
            stones(mb, -hw_ - 0.06, hw_ + 0.06, ZB, 0.45, 0, 0.07, 0x8f8a84, bw=0.8)
    # balkkoppen onder de overstek
    setbase(mb, 'plaster', BL)
    with F(mb, 'x', X):
        with S(mb, 'timber', force=True):
            for i in range(9):
                uu = -Y + 0.2 + i * (2 * Y - 0.4) / 8
                fbox(mb, uu - 0.08, uu + 0.08, Z1 - 0.16, Z1, 0, J + 0.04, TIMBER)
        door_(mb, -1.3, 0.95, 2.15, 0x34506e, frame=WHITE, st=0.12, glass=GLASS, step=0x8f8a84)
        win(mb, 1.05, 1.0, 0.85, 1.25, sill=WHITE, surround=WHITE, st=0.1, flowers=0x6b4128)
    setbase(mb, 'plaster', BL2, zmin=Z1)
    with F(mb, 'x', X + J):
        beam(mb, -hy, Z1 + 0.1, hy, Z1 + 0.1, 0.2)
        beam(mb, -hy, WT - 0.1, hy, WT - 0.1, 0.2)
        beam(mb, -hy, Z1 + 0.75, hy, Z1 + 0.75, 0.13)
        for u in (-hy + 0.12, hy - 0.12, -1.8, -0.5, 0.5, 1.8):
            beam(mb, u, Z1 + 0.1, u, WT - 0.1, 0.16)
        for s in (-1, 1):
            beam(mb, s * 0.5, Z1 + 0.8, s * 0.12, WT - 0.15, 0.12)
            beam(mb, s * 0.12, Z1 + 0.8, s * 0.5, WT - 0.15, 0.12)
            win(mb, s * 1.15, Z1 + 0.85, 0.85, 1.25, sill=WHITE, shutters=SH)
        # topgevel
        hz = lambda z: hy * (1 - (z - WT) / h)
        beam(mb, -hy + 0.1, WT, -0.05, WT + h - 0.12, 0.18)
        beam(mb, hy - 0.1, WT, 0.05, WT + h - 0.12, 0.18)
        for zz in (WT + 1.5, WT + 2.6):
            beam(mb, -hz(zz) + 0.05, zz, hz(zz) - 0.05, zz, 0.14)
        for s in (-1, 1):
            beam(mb, s * 0.6, WT, s * 0.6, WT + 1.5, 0.14)
            beam(mb, s * 0.75, WT + 0.05, s * 1.7, WT + 1.45, 0.13)
        win(mb, 0, WT + 0.35, 0.75, 0.95, sill=WHITE, shutters=SH)
        win(mb, 0, WT + 1.75, 0.4, 0.55, bars=False)
    for f in ('y', '-y'):
        with F(mb, f, hy):
            beam(mb, -X - J, Z1 + 0.1, X, Z1 + 0.1, 0.2)
            beam(mb, -X - J, WT - 0.1, X, WT - 0.1, 0.2)
            for u in (-2.5, -1.0, 0.8, 2.6):
                beam(mb, u, Z1 + 0.1, u, WT - 0.1, 0.15)
            beam(mb, -2.4, Z1 + 0.2, -1.1, WT - 0.2, 0.13)
            win(mb, 1.7, Z1 + 0.85, 0.8, 1.2, sill=WHITE, shutters=SH)
        setbase(mb, 'plaster', BL)
        with F(mb, f, Y):
            win(mb, -1.5 if f == 'y' else 1.5, 1.0, 0.8, 1.15, sill=WHITE, surround=WHITE, st=0.1)
        setbase(mb, 'plaster', BL2, zmin=Z1)
    with F(mb, '-x', X):
        setbase(mb, 'plaster', BL)
        win(mb, 0, 1.0, 0.8, 1.15, sill=WHITE)
        setbase(mb, 'plaster', BL2, zmin=Z1)
        win(mb, 0.6, Z1 + 0.85, 0.8, 1.15, sill=WHITE, shutters=SH)
    info = roof_gable(mb, -X, X + J, -hy, hy, WT, h, 0xa94a2c, over=0.4, overg=0.45, ridge='x', row=0.34,
                      seg=1.3, gutter=ZINC, fascia=0x4a3426, verge=0x4a3426)
    skylight(mb, info, 1, 1.0, 1.8, -0.3, 0.45)
    downpipe(mb, info, 1, -(X + J) + 0.25, 0.12)
    chimney(mb, -1.6, 1.0, 8.5, WT + h + 0.5, c=0xa36a52)
    # klimop op de -Y-gevel en de linker voorhoek
    setbase(mb, 'misc')
    ivy = jc(0x3a6a2a, 0.22)
    rr = random.Random(3)
    for i in range(16):
        x = 3.7 - rr.random() * 3.2 * (1 - i / 22)
        z = 0.3 + i * 0.33 + rr.random() * 0.2
        mb.at((x, (-hy if z > Z1 - 0.1 else -Y) - 0.05, z), s=(0.85, 0.22, 0.75))
        blob(mb, (0, 0, 0), 0.38 + 0.2 * rr.random(), ivy, subdiv=1, amp=0.45, freq=2.4, seed=i)
        mb.pop()
    for i, (u, z) in enumerate(((-2.35, 0.6), (-2.1, 1.3), (-2.4, 2.0), (-2.2, 2.7))):
        mb.at((X + 0.04, u, z), s=(0.22, 0.8, 0.75))
        blob(mb, (0, 0, 0), 0.42, ivy, subdiv=1, amp=0.45, freq=2.4, seed=20 + i)
        mb.pop()
    return finish(mb, coll)


# ================================================================== B04 stadsmuur

def b04(coll):
    mb = TMB('B04_stadsmuur')
    W, T, H = 8.0, 1.2, 7.0
    STC = 0xa8977c
    towers = ((0.9, -5.35), (0.9, 5.35))
    R = 2.35
    setbase(mb, 'stone', STC)
    with F(mb, 'x', T):
        panel(mb, -W, W, ZB, H, STC, du=1.2, dz=0.6, stagger=True, a=0.1)
        # poort: donkere boog met houten deur en stenen boogrand
        with S(mb, 'misc', force=True):
            poly(mb, [(0.02, a, b) for a, b in arch_poly(0, 0, 3.0, 4.2)], 0x1c1916, want=(1, 0, 0))
        with S(mb, 'planks', force=True):
            prism(mb, arch_poly(0, 0, 2.6, 3.9), 0.02, 0.05, 0x5b3a22)
            for i in range(1, 6):
                uu = -1.3 + 2.6 * i / 6
                fbox(mb, uu - 0.015, uu + 0.015, 0.05, 2.6 + 1.25 * math.sqrt(max(0, 1 - (uu / 1.3) ** 2)) - 0.1,
                     0.05, 0.06, 0x3e2716)
        with S(mb, 'ashlar'):
            arc_ring(mb, 0, 4.2 - 1.5, 1.5, 1.95, 0, 0.12, 0xbcae94, n=9)
            fbox(mb, -1.95, -1.5, ZB, 2.7, 0, 0.12, 0xbcae94)
            fbox(mb, 1.5, 1.95, ZB, 2.7, 0, 0.12, 0xbcae94)
        with S(mb, 'misc', force=True):
            for u in (-2.4, 2.4):
                fbox(mb, u - 0.07, u + 0.07, 4.3, 5.3, -0.02, 0.03, 0x1c1916)
    with F(mb, '-x', T):
        panel(mb, -W, W, ZB, H, shade(STC, 0.95), du=1.6, dz=0.9, stagger=True, a=0.08)
    for f in ('y', '-y'):
        with F(mb, f, W):
            panel(mb, -T, T, ZB, H, shade(STC, 0.92), du=0.8, dz=0.6, stagger=True, a=0.08)
    # weergang en kantelen
    poly(mb, [(-T, -W, H), (0.75, -W, H), (0.75, W, H), (-T, W, H)], 0x8f8270, want=(0, 0, 1))
    bx(mb, (0.75, -W, H), (T, W, H + 0.8), jc(STC, 0.08), skip=('z-',))
    bx(mb, (-T, -W, H), (-0.95, W, H + 0.45), jc(STC, 0.08), skip=('z-',))
    y = -W + 0.4
    while y < W - 0.3:
        if all(abs(y - ty) > R + 0.3 for _, ty in towers):
            bx(mb, (0.75, y - 0.42, H + 0.8), (T, y + 0.42, H + 1.65), jv(STC, 0.1, y), skip=('z-',))
            if int(round(y * 10)) % 3 == 0:
                with S(mb, 'misc', force=True):
                    bx(mb, (T, y - 0.05, H + 1.0), (T + 0.02, y + 0.05, H + 1.5), 0x1c1916, skip=('z-', 'x-'))
        y += 1.45
    # torens
    for i, (tx, ty) in enumerate(towers):
        base = shade(STC, 1.03 if i else 0.97)
        stone_cyl(mb, tx, ty, R, ZB, 10.8, base, segs=16, dz=0.75, a=0.1)
        stone_cyl(mb, tx, ty, R + 0.22, 10.8, 11.55, shade(base, 1.06), segs=16, dz=0.75, a=0.06)
        poly(mb, [(tx + (R + 0.22) * math.cos(2 * math.pi * j / 16), ty + (R + 0.22) * math.sin(2 * math.pi * j / 16),
                   10.8) for j in range(16)], shade(base, 0.7), want=(0, 0, -1))
        for j in range(16):     # kraagstenen
            a = 2 * math.pi * (j + 0.5) / 16
            with FA(mb, (tx + R * math.cos(a), ty + R * math.sin(a), 0), math.degrees(a)):
                fbox(mb, -0.14, 0.14, 10.25, 10.8, -0.1, 0.2, shade(base, 0.9), bottom=True)
        for (ang, z) in ((-55, 2.4), (0, 3.6), (55, 2.8), (-30, 6.2), (30, 6.6), (0, 8.0), (-60, 8.6), (60, 8.9)):
            a = math.radians(ang)
            with FA(mb, (tx + R * math.cos(a), ty + R * math.sin(a), 0), ang), S(mb, 'misc', force=True):
                fbox(mb, -0.07, 0.07, z, z + 1.0, -0.12, 0.03, 0x1c1916, skip=('z-',))
        a = math.radians(0)
        with FA(mb, (tx + R, ty, 0), 0):
            win(mb, 0, 9.1, 0.45, 0.9, frame=0x6b5a45, glass=0x1c1916, bars=False, arch=True)
        roof = (0xa9573a, 0x4d5560)[i]
        cone_roof(mb, tx, ty, 11.45, R + 0.45, 17.3, roof, segs=16, rows=8, kick=0.3,
                  surf=('tile_flat', 'slate')[i])
    return finish(mb, coll)


# ================================================================== B05 dorpskerk

def b05(coll):
    mb = TMB('B05_dorpskerk')
    NX0, NX1, NY, WT = -5.8, 2.3, 4.0, 6.5
    TX0, TX1, TY, TH = 2.2, 5.5, 1.65, 15.0
    STN, LT = 0xd2c3a3, 0xe4d8bf
    nh = 4.0
    setbase(mb, 'stone', STN)
    shell(mb, NX0, NX1, -NY, NY, ZB, WT, STN, du=1.7, dz=0.85, stagger=True, a=0.07)
    for f, d in (('x', NX1), ('-x', -NX0)):
        with F(mb, f, d):
            gable_panel(mb, -NY, NY, WT, nh, STN, dz=0.85, du=1.7, stagger=True, a=0.07)
    shell(mb, TX0, TX1, -TY, TY, ZB, TH, shade(STN, 1.02), du=1.1, dz=0.9, stagger=True, a=0.07)
    poly(mb, [(TX0, -TY, TH), (TX1, -TY, TH), (TX1, TY, TH), (TX0, TY, TH)], 0x777777, want=(0, 0, 1))
    # hoekblokken (kettingen) en lijsten van de toren
    for f, d, hw_ in (('x', TX1, TY), ('y', TY, (TX1 - TX0) / 2), ('-y', TY, (TX1 - TX0) / 2)):
        off = (TX0 + TX1) / 2
        with F(mb, f, d):
            cen = 0 if f == 'x' else (-off if f == 'y' else off)
            with S(mb, 'ashlar', force=True):
                for i in range(int((TH + 0.6) / 0.9)):
                    z0 = ZB + i * 0.9
                    ln = 0.75 if i % 2 else 0.45
                    for s in (-1, 1):
                        e = cen + s * hw_
                        fquad(mb, min(e, e - s * ln), max(e, e - s * ln), z0 + 0.03, z0 + 0.87, 0.02, jv(LT, 0.05, s, i, d))
                for zz in (TH - 3.6, TH - 0.25):
                    fbox(mb, cen - hw_ - 0.15, cen + hw_ + 0.15, zz, zz + 0.25, 0, 0.18, LT)
            # galmgaten met galmborden
            zb = TH - 3.2
            with S(mb, 'misc', force=True):
                poly(mb, [(0.02, a, b) for a, b in arch_poly(cen, zb, 1.0, 2.3)], 0x1d1b19, want=(1, 0, 0))
            with S(mb, 'timber', force=True):
                for k in range(6):
                    zz = zb + 0.2 + k * 0.28
                    fbox(mb, cen - 0.5, cen + 0.5, zz, zz + 0.07, 0.0, 0.1, 0x5f5040, skip=('y-', 'y+'))
            with S(mb, 'ashlar', force=True):
                arc_ring(mb, cen, zb + 2.3 - 0.5, 0.5, 0.68, 0, 0.12, LT, n=6)
                fbox(mb, cen - 0.68, cen - 0.5, zb, zb + 1.8, 0, 0.12, LT)
                fbox(mb, cen + 0.5, cen + 0.68, zb, zb + 1.8, 0, 0.12, LT)
    with F(mb, 'x', TX1):
        door_(mb, 0, 1.5, 2.8, 0x5a3520, frame=LT, st=0.24, sd=0.14, arch=True, double=True)
        # roosvenster
        n = 14
        rc = 5.9
        poly(mb, [(0.015, 0.75 * math.cos(2 * math.pi * i / n), rc + 0.75 * math.sin(2 * math.pi * i / n))
                  for i in range(n)], 0x37477a, 'glass', want=(1, 0, 0))
        with S(mb, 'ashlar', force=True):
            arc_ring(mb, 0, rc, 0.75, 0.98, 0, 0.12, LT, n=7)
            mb.at((0, 0, 2 * rc), rx=180)   # onderste helft = gespiegelde boog
            arc_ring(mb, 0, rc, 0.75, 0.98, 0, 0.12, LT, n=7)
            mb.pop()
        for i in range(4):
            a = math.pi * i / 4
            beam(mb, -0.74 * math.cos(a), rc - 0.74 * math.sin(a), 0.74 * math.cos(a), rc + 0.74 * math.sin(a),
                 0.05, 0.06, LT, surf='ashlar')
        # klok
        cz = TH - 4.6
        with S(mb, 'misc', force=True):
            mb.at((0, 0, cz), ry=90)
            cyl(mb, (0, 0, -0.02), (0, 0, 0.08), 0.62, c=0x2c2c2c, segs=16, smooth=False)
            cyl(mb, (0, 0, 0.08), (0, 0, 0.1), 0.52, c=0xf2efe4, segs=16, smooth=False)
            mb.pop()
            fbox(mb, -0.02, 0.02, cz, cz + 0.42, 0.1, 0.13, 0x1a1a1a)
            fbox(mb, 0.0, 0.3, cz - 0.02, cz + 0.02, 0.1, 0.13, 0x1a1a1a)
        # treden
        with S(mb, 'ashlar', force=True):
            for k in range(2):
                fbox(mb, -1.4 + 0.25 * k, 1.4 - 0.25 * k, ZB, 0.12 + 0.12 * k, 0, 0.5 - 0.25 * k, 0xb9ad96)
    # zijgevels schip: boogramen en steunberen
    for f in ('y', '-y'):
        with F(mb, f, NY):
            sg = -1 if f == 'y' else 1
            for x in (-4.3, -1.8, 0.7):
                win(mb, sg * x, 2.3, 0.95, 2.8, frame=0x6b6b6b, glass=0x34466e, arch=True, surround=LT, st=0.16,
                    sill=LT)
            for x in (NX0 + 0.3, -3.05, -0.55, 1.95):
                u = sg * x
                fbox(mb, u - 0.3, u + 0.3, ZB, 3.6, 0, 0.7, jc(STN, 0.06))
                prism(mb, [(u - 0.3, 3.6), (u + 0.3, 3.6), (u + 0.3, 4.6), (u - 0.3, 4.6)], 0, 0.25, jc(STN, 0.06))
                cap = shade(STN, 0.9)
                poly(mb, [(0.25, u - 0.3, 4.6), (0.25, u + 0.3, 4.6), (0.7, u + 0.3, 3.6), (0.7, u - 0.3, 3.6)],
                     cap, want=(1, 0, 1))
                poly(mb, [(0.25, u - 0.3, 4.6), (0.7, u - 0.3, 3.6), (0.25, u - 0.3, 3.6)], STN, want=(0, -1, 0))
                poly(mb, [(0.25, u + 0.3, 4.6), (0.7, u + 0.3, 3.6), (0.25, u + 0.3, 3.6)], STN, want=(0, 1, 0))
            with S(mb, 'ashlar', force=True):
                fbox(mb, -6.0 if f == '-y' else -2.4, 2.4 if f == '-y' else 6.0, WT - 0.3, WT, 0, 0.15, LT)
    with F(mb, '-x', -NX0):
        win(mb, 0, 3.0, 1.0, 1.0, frame=0x6b6b6b, glass=0x34466e, bars=False, surround=LT, st=0.15)
    # nave-voorgevel naast de toren: kleine ramen
    with F(mb, 'x', NX1):
        for u in (-3.1, 3.1):
            win(mb, u, 2.6, 0.6, 1.8, frame=0x6b6b6b, glass=0x34466e, arch=True, surround=LT, st=0.12, bars=False)
    roof_gable(mb, NX0, NX1, -NY, NY, WT, nh, 0xa85a3c, over=0.35, overg=0.3, ridge='x', row=0.36, seg=1.6,
               gutter=None)
    # torenspits (achtkant, leien) met kruis
    cx = (TX0 + TX1) / 2
    mb.at((cx, 0, 0), rz=22.5)
    prof = [(2.45, TH - 0.1), (2.2, TH + 0.3)]
    for i in range(1, 9):
        t = i / 8
        prof.append((2.2 * (1 - t), TH + 0.3 + (21.3 - TH - 0.3) * t))
    with S(mb, 'slate', force=True):
        lathe(mb, prof, SLATE, 'mat', segs=8, smooth=False)
    mb.pop()
    cyl(mb, (cx, 0, 21.1), (cx, 0, 22.4), 0.045, c=0x2d2d2d, k='metal', segs=4, smooth=False)
    bx(mb, (cx - 0.04, -0.3, 21.85), (cx + 0.04, 0.3, 21.93), 0x2d2d2d, 'metal')
    octa(mb, (cx, 0, 21.45), 0.1, 0xc9a646, 'metal')
    return finish(mb, coll)


# ================================================================== B06 mairie

def b06(coll):
    mb = TMB('B06_mairie')
    X0, X1, Y = -5.6, 1.8, 8.0
    STN, LT, DK = 0xe3dac6, 0xefe8d8, 0xc9bea6
    Z0, Z1, Z2 = 0.9, 4.6, 8.3
    setbase(mb, 'ashlar', LT, zmin=Z1 + 0.25)
    shell(mb, X0, X1, -Y, Y, ZB, Z0, DK, du=1.4, a=0.05)
    shell(mb, X0, X1, -Y, Y, Z0, Z1, STN, du=2.0, dz=0.925, stagger=True, a=0.045)
    shell(mb, X0, X1, -Y, Y, Z1, Z2, LT, du=3.2, dz=1.85, stagger=True, a=0.03)
    shell(mb, X0, X1, -Y, Y, Z2, 9.7, LT, a=0.0)
    # lijsten rondom
    for f, d, hw_ in (('x', X1, Y), ('-x', -X0, Y), ('y', Y, (X1 - X0) / 2), ('-y', Y, (X1 - X0) / 2)):
        cen = 0 if f in ('x', '-x') else (-(X0 + X1) / 2 if f == 'y' else (X0 + X1) / 2)
        with F(mb, f, d):
            fbox(mb, cen - hw_ - 0.1, cen + hw_ + 0.1, Z0 - 0.15, Z0, 0, 0.1, DK)
            fbox(mb, cen - hw_ - 0.12, cen + hw_ + 0.12, Z1, Z1 + 0.25, 0, 0.12, LT)
            fbox(mb, cen - hw_ - 0.2, cen + hw_ + 0.2, Z2, Z2 + 0.3, 0, 0.18, LT)
            fbox(mb, cen - hw_ - 0.35, cen + hw_ + 0.35, Z2 + 0.3, Z2 + 0.55, 0, 0.35, 0xf4efe4)
            for s in (-1, 1):   # hoekpilasters
                e = cen + s * hw_
                fbox(mb, min(e, e - s * 0.7), max(e, e - s * 0.7), Z0, Z2, 0, 0.1, LT)
    roof_x0 = X0 + 0.3
    with S(mb, 'slate', force=True):
        hip_roof(mb, roof_x0, X1 - 0.3, -Y + 0.3, Y - 0.3, 9.55, 2.4, 0x59606a, over=0.0)
    # balustrade op de voorgevel
    with F(mb, 'x', X1):
        fbox(mb, -Y, Y, 9.55, 9.7, 0, 0.32, 0xf4efe4)
        u = -Y + 0.4
        while u < Y - 0.3:
            fbox(mb, u - 0.08, u + 0.08, 8.85, 9.55, 0.05, 0.25, 0xeee7d6, skip=('z-', 'z+'))
            u += 0.45
        for u in (-Y + 0.35, -3.9, 3.9, Y - 0.35):
            fbox(mb, u - 0.25, u + 0.25, 8.85, 9.75, 0, 0.34, LT)
    # gevelramen
    bays_out = (-6.6, -4.6, 4.6, 6.6)
    with F(mb, 'x', X1):
        for u in bays_out:
            setbase(mb, 'ashlar', STN, zmin=Z0)
            win(mb, u, 1.55, 1.15, 2.4, arch=True, surround=LT, st=0.14, keystone=0xf4efe4, sill=LT,
                frame=WHITE, sash=False)
            setbase(mb, 'ashlar', LT, zmin=Z1 + 0.25)
            win(mb, u, 5.3, 1.15, 2.35, surround=LT, st=0.12, hood=LT, sill=LT)
        for u in (-1.9, 1.9):
            setbase(mb, 'ashlar', STN, zmin=Z0)
            win(mb, u, 1.55, 1.1, 2.4, sill=LT, keystone=0xf4efe4, lintel=LT)
            setbase(mb, 'ashlar', LT, zmin=Z1 + 0.25)
            win(mb, u, 5.3, 1.1, 2.3, sill=LT)
        door_(mb, 0, 1.8, 3.4, 0x3d2b1f, frame=LT, st=0.2, arch=True, double=True, z=Z0, glass=GLASS)
        win(mb, 0, 5.3, 1.1, 2.3, sill=LT)
    for f in ('y', '-y'):
        with F(mb, f, Y):
            for u in (-3.3, -1.0, 1.3):
                u2 = u + 1.9 if f == 'y' else -u - 1.9
                setbase(mb, 'ashlar', STN, zmin=Z0)
                win(mb, u2, 1.55, 1.1, 2.3, surround=LT, st=0.12, sill=LT, keystone=0xf4efe4)
                setbase(mb, 'ashlar', LT, zmin=Z1 + 0.25)
                win(mb, u2, 5.3, 1.1, 2.25, surround=LT, st=0.12, sill=LT, hood=LT)
    with F(mb, '-x', -X0):
        for u in (-6, -3, 0, 3, 6):
            setbase(mb, 'ashlar', STN, zmin=Z0)
            winl(mb, u, 1.6, 1.0, 2.0, sill=LT)
            setbase(mb, 'ashlar', LT, zmin=Z1 + 0.25)
            winl(mb, u, 5.3, 1.0, 2.0, sill=LT)
    # portiek: podium, treden, zuilen, hoofdgestel, fronton
    PY, PX1, CX = 3.6, 4.2, 3.65
    bx(mb, (X1 - 0.05, -PY, ZB), (PX1, PY, Z0), jc(DK, 0.04), skip=('z-', 'x-'))
    for k in range(4):
        x1 = PX1 + 0.35 * (4 - k)
        bx(mb, (PX1 - 0.02, -PY - 0.4 + 0.1 * k, ZB), (x1, PY + 0.4 - 0.1 * k, 0.225 * k), jv(0xd8cfba, 0.03, k),
           skip=('z-', 'x-'))
    for cy_ in (-2.85, -0.95, 0.95, 2.85):
        bx(mb, (CX - 0.42, cy_ - 0.42, Z0), (CX + 0.42, cy_ + 0.42, Z0 + 0.28), LT, skip=('z-',))
        cyl(mb, (CX, cy_, Z0 + 0.28), (CX, cy_, 7.25), 0.36, 0.29, c=0xf0eadc, segs=10, smooth=True, caps=(False, False))
        cyl(mb, (CX, cy_, 7.25), (CX, cy_, 7.45), 0.29, 0.4, c=LT, segs=10, smooth=False, caps=(False, False))
        bx(mb, (CX - 0.46, cy_ - 0.46, 7.45), (CX + 0.46, cy_ + 0.46, 7.6), LT, skip=('z+',))
        with F(mb, 'x', X1):
            fbox(mb, cy_ - 0.3, cy_ + 0.3, Z0, Z2, 0, 0.1, LT)
    poly(mb, [(X1, -PY, 7.6), (CX + 0.5, -PY, 7.6), (CX + 0.5, PY, 7.6), (X1, PY, 7.6)], 0xddd3be, want=(0, 0, -1))
    bx(mb, (X1, -PY - 0.1, 7.6), (CX + 0.55, PY + 0.1, 8.35), LT, skip=('z-', 'x-'))
    bx(mb, (X1, -PY - 0.25, 8.35), (CX + 0.75, PY + 0.25, 8.6), 0xf4efe4, skip=('x-',))
    with F(mb, 'x', CX + 0.6):
        gable_panel(mb, -PY, PY, 8.6, 1.75, LT)
        with S(mb, 'misc', force=True):
            mb.at((0, 0, 9.25), ry=90)
            cyl(mb, (0, 0, -0.02), (0, 0, 0.09), 0.5, c=0x2b2b2b, segs=16, smooth=False)
            cyl(mb, (0, 0, 0.09), (0, 0, 0.11), 0.42, c=0xf5f1e6, segs=16, smooth=False)
            mb.pop()
            fbox(mb, -0.02, 0.02, 9.25, 9.6, 0.1, 0.13, 0x1a1a1a)
            fbox(mb, -0.02, 0.26, 9.23, 9.27, 0.1, 0.13, 0x1a1a1a)
    roof_gable(mb, X1, CX + 0.6, -PY, PY, 8.6, 1.75, 0xece4d2, over=0.3, overg=0.2, th=0.22, ridge='x',
               row=3.0, seg=8.0, step=0.0, a=0.0, under=0xddd3be, fascia=0xf4efe4, ridge_c=0xf4efe4,
               surf='ashlar', trim='ashlar', ridge_roll_=False)
    # vlaggenmast met driekleur
    px, py = -1.9, 0.0
    cyl(mb, (px, py, 10.5), (px, py, 15.2), 0.06, c=WHITE, k='satin', segs=6, smooth=False)
    octa(mb, (px, py, 15.25), 0.1, 0xc9a646, 'metal')
    with S(mb, 'misc', force=True):
        for i, col in enumerate((0x1f3f8f, 0xf5f5f5, 0xd0283a)):
            y0, y1 = py + 0.06 + 0.5 * i, py + 0.06 + 0.5 * (i + 1)
            quad(mb, (px, y0, 14.0), (px, y1, 13.95), (px, y1, 14.95), (px, y0, 15.0), col, 'satin', both=True)
    for (x, y) in ((-3.8, -5.5), (-3.8, 5.5)):
        chimney(mb, x, y, 10.0, 12.2, sw=0.55, c=0xd8cfba, surf='ashlar')
    # lantaarns op het podium
    for s in (-1, 1):
        y = s * (PY - 0.3)
        cyl(mb, (PX1 - 0.25, y, Z0), (PX1 - 0.25, y, Z0 + 2.4), 0.05, c=0x1f2a24, k='metal', segs=6, smooth=False)
        octa(mb, (PX1 - 0.25, y, Z0 + 2.6), 0.18, 0xf6e7b0, 'glass', sz=0.28)
    return finish(mb, coll)


# ================================================================== B07 hoekpand café

def b07(coll):
    mb = TMB('B07_hoekpand_cafe')
    X0, X1, Y0, Y1 = -5.0, 3.6, -7.5, 6.0
    CR, BR, DG, GOLD = 0xe7dbbd, 0xa3472f, 0x2c4a3b, 0xc9a646
    ZG, ZT = 3.8, 10.4
    setbase(mb, 'ashlar', CR)
    shell(mb, X0, X1, Y0, Y1, ZB, ZG, CR, du=2.2, dz=1.1, stagger=True, a=0.04)
    with S(mb, 'brick', BR, zmin=ZG + 0.25):
        shell(mb, X0, X1, Y0, Y1, ZG, ZT, BR, du=2.6, dz=1.1, stagger=True, a=0.07)
    for f, d, hw_ in (('x', X1, (Y1 - Y0) / 2), ('-x', -X0, (Y1 - Y0) / 2), ('y', Y1, (X1 - X0) / 2),
                      ('-y', -Y0, (X1 - X0) / 2)):
        cen = {'x': (Y0 + Y1) / 2, '-x': -(Y0 + Y1) / 2, 'y': -(X0 + X1) / 2, '-y': (X0 + X1) / 2}[f]
        with F(mb, f, d):
            fbox(mb, cen - hw_ - 0.1, cen + hw_ + 0.1, ZG - 0.05, ZG + 0.25, 0, 0.12, CR)
            fbox(mb, cen - hw_ - 0.2, cen + hw_ + 0.2, ZT, ZT + 0.3, 0, 0.12, CR)
            fbox(mb, cen - hw_ - 0.32, cen + hw_ + 0.32, ZT + 0.3, ZT + 0.5, 0, 0.3, 0xf1e8d2)
    with S(mb, 'slate', force=True):
        hip_roof(mb, X0 + 0.0, X1, Y0, Y1, ZT + 0.62, 3.0, 0x50575f, over=0.15)
    # hoektoren (achthoek) met koepel
    TCX, TCY, AP = 2.55, 4.95, 1.6
    side = 2 * AP * math.tan(math.pi / 8)
    TTOP = 12.5
    for k in range(8):
        ang = 45 * k
        a = math.radians(ang)
        with FA(mb, (TCX + AP * math.cos(a), TCY + AP * math.sin(a), 0), ang):
            panel(mb, -side / 2, side / 2, ZB, ZG, CR, dz=1.1, a=0.04)
            with S(mb, 'brick', BR, zmin=ZG + 0.25):
                panel(mb, -side / 2, side / 2, ZG, TTOP, BR, dz=1.1, a=0.07)
            fbox(mb, -side / 2 - 0.06, side / 2 + 0.06, ZG - 0.05, ZG + 0.25, 0, 0.12, CR)
            fbox(mb, -side / 2 - 0.12, side / 2 + 0.12, ZT, ZT + 0.3, 0, 0.12, CR)
            fbox(mb, -side / 2 - 0.15, side / 2 + 0.15, TTOP, TTOP + 0.3, 0, 0.25, 0xf1e8d2)
            with S(mb, 'brick', BR, zmin=ZG + 0.25):
                if ang in (0, 45, 90):
                    win(mb, 0, 4.6, 0.75, 1.75, sash=True, sill=CR, keystone=CR)
                    win(mb, 0, 7.75, 0.75, 1.6, sash=True, sill=CR, keystone=CR)
                if ang in (0, 45, 90, 315, 135):
                    winl(mb, 0, 11.0, 0.5, 0.95)
            if ang == 45:
                door_(mb, 0, 1.0, 2.5, DG, frame=CR, glass=GLASS, step=0xbdb49f)
                with S(mb, 'paint', force=True):
                    fbox(mb, -0.62, 0.62, 2.75, 3.3, 0.05, 0.12, DG)
            elif ang in (0, 90):
                with S(mb, 'paint', force=True):
                    fbox(mb, -0.45, 0.45, 0.55, 2.9, 0, 0.06, DG)
                poly(mb, [(0.075, -0.38, 0.62), (0.075, 0.38, 0.62), (0.075, 0.38, 2.83), (0.075, -0.38, 2.83)],
                     GLASS, 'glass', want=(1, 0, 0))
    with S(mb, 'slate', force=True):
        lathe(mb, [(AP / math.cos(math.pi / 8) + 0.1, TTOP + 0.3), (1.6, TTOP + 0.55), (1.45, TTOP + 1.2),
                   (1.1, TTOP + 1.75), (0.55, TTOP + 2.1), (0.0, TTOP + 2.2)], 0x5d6468, 'satin', segs=8,
              smooth=False, center=(TCX, TCY, 0))
    cyl(mb, (TCX, TCY, TTOP + 2.1), (TCX, TCY, TTOP + 2.6), 0.12, 0.06, c=GOLD, k='metal', segs=6, smooth=False)
    octa(mb, (TCX, TCY, TTOP + 2.75), 0.13, GOLD, 'metal')
    # voorgevel: winkelpui met luifel
    SU0, SU1 = -6.9, 2.35
    with F(mb, 'x', X1):
        fbox(mb, SU0 - 0.15, SU1 + 0.15, 2.9, 3.55, 0, 0.16, DG, 'satin')
        fbox(mb, SU0, SU1, 3.25, 3.3, 0.16, 0.18, GOLD, 'metal')
        fbox(mb, SU0, SU1, ZB, 0.55, 0, 0.1, DG, 'satin')
        # etalageruiten per vak: caféstores (vak met de deur: donker)
        bays = (SU0, -4.6, -2.85, -1.75, 0.3, SU1)
        for ua, ub in zip(bays, bays[1:]):
            glass_pane(mb, ua, ub, 0.55, 2.9, 0.03, GLASS, 'dark' if ua == -2.85 else 'cafe')
        for u in (SU0, -4.6, -2.85, -1.75, 0.3, SU1):
            fbox(mb, u - 0.12, u + 0.12, 0.0, 2.9, 0, 0.14, DG, 'satin')
        for u in (-5.75, -3.7, -0.7, 1.3):
            fbox(mb, u - 0.025, u + 0.025, 0.55, 2.9, 0, 0.08, DG, 'satin')
        fbox(mb, SU0, SU1, 2.3, 2.35, 0, 0.08, DG, 'satin')
        door_(mb, -2.3, 0.95, 2.3, DG, glass=GLASS, step=0xbdb49f)
        # verdiepingen
        for u in (-6.3, -4.05, -1.8, 0.45):
            win(mb, u, 4.6, 1.0, 1.75, sash=True, sill=CR, lintel=CR, keystone=CR)
            win(mb, u, 7.75, 1.0, 1.6, sash=True, sill=CR, lintel=CR)
        # gestreepte luifel (rood-wit)
        mb.ctx.append(('misc', True, None))
        n = 16
        for i in range(n):
            ua = SU0 + (SU1 - SU0) * i / n
            ub = SU0 + (SU1 - SU0) * (i + 1) / n
            col = 0xc8202a if i % 2 == 0 else 0xf3efe6
            quad(mb, (0.05, ua, 3.05), (1.55, ua, 2.45), (1.55, ub, 2.45), (0.05, ub, 3.05), col, 'satin')
            quad(mb, (1.55, ua, 2.45), (1.55, ub, 2.45), (1.55, ub, 2.18), (1.55, ua, 2.18), col, 'satin')
        for u in (SU0 + 0.3, SU1 - 0.3):
            cyl(mb, (0.05, u, 2.4), (1.5, u, 2.47), 0.02, c=0x333333, k='metal', segs=4, smooth=False)
        # vlaggetjeslijn (bunting) langs de gevel
        cols = (0xf2c81c, 0x3aa64a, 0xf5f5f5, 0xd22b2b)
        nfl = 20
        line = [(0.3, -7.3 + 10.2 * i / nfl, 4.35 - 0.45 * math.sin(math.pi * i / nfl)) for i in range(nfl + 1)]
        tube(mb, line[::2], 0.012, 0x444444, segs=3, smooth=False, caps=(False, False))
        for i, (p, q) in enumerate(zip(line, line[1:])):
            um, zm = (p[1] + q[1]) / 2, (p[2] + q[2]) / 2
            poly(mb, [(0.3, p[1] + 0.05, p[2] - 0.01), (0.3, q[1] - 0.05, q[2] - 0.01), (0.3, um, zm - 0.34)],
                 cols[i % 4], 'satin', want=(1, 0, 0))
            poly(mb, [(0.3, p[1] + 0.05, p[2] - 0.01), (0.3, q[1] - 0.05, q[2] - 0.01), (0.3, um, zm - 0.34)],
                 cols[i % 4], 'satin', want=(-1, 0, 0))
        mb.ctx.pop()
    # zijgevel (+Y): bakkerij-etalage en ramen
    with F(mb, 'y', Y1):
        with S(mb, 'brick', BR, zmin=ZG + 0.25):
            for u in (-0.6, 1.6, 3.8):
                win(mb, u, 4.6, 1.0, 1.75, sash=True, sill=CR, lintel=CR, keystone=CR)
                win(mb, u, 7.75, 1.0, 1.6, sash=True, sill=CR, lintel=CR)
        fbox(mb, -0.8, 2.6, 2.75, 3.3, 0, 0.14, 0x7a2a2a, 'satin')
        fbox(mb, -0.8, 2.6, ZB, 0.6, 0, 0.1, 0x7a2a2a, 'satin')
        for ua, ub in ((-0.7, 0.9), (0.9, 2.5)):
            glass_pane(mb, ua, ub, 0.6, 2.75, 0.03, GLASS, 'lace')
        for u in (-0.8, 0.9, 2.6):
            fbox(mb, u - 0.08, u + 0.08, 0.0, 2.75, 0, 0.12, 0x7a2a2a, 'satin')
    with F(mb, '-y', -Y0):
        for u in (-2.5, 0.5):
            winl(mb, u, 1.0, 1.0, 1.6, sill=CR)
            with S(mb, 'brick', BR, zmin=ZG + 0.25):
                winl(mb, u, 4.6, 1.0, 1.75, sill=CR)
                winl(mb, u, 7.75, 1.0, 1.6, sill=CR)
    with F(mb, '-x', -X0):
        with S(mb, 'brick', BR, zmin=ZG + 0.25):
            for u in (-4.5, -1.5, 1.5, 4.5):
                winl(mb, u, 4.6, 1.0, 1.6, sill=CR)
                winl(mb, u, 7.75, 1.0, 1.5, sill=CR)
        door_(mb, 0, 1.0, 2.2, 0x4a3a2a, frame=CR)
    for (x, y) in ((-3.5, -5.5), (-3.5, 3.0), (-0.5, -3.0)):
        chimney(mb, x, y, 11.5, 14.4, sw=0.7, c=BR)
    # terras: tafeltjes en stoelen
    setbase(mb, 'misc')
    for ty in (-6.0, -3.6, -1.0):
        tx = 4.75
        cyl(mb, (tx, ty, 0.72), (tx, ty, 0.76), 0.36, c=0xe9e4da, k='satin', segs=10, smooth=False)
        cyl(mb, (tx, ty, ZB + 0.3), (tx, ty, 0.72), 0.03, c=0x2b2b2b, k='metal', segs=4, smooth=False,
            caps=(False, False))
        cyl(mb, (tx, ty, 0.0), (tx, ty, 0.03), 0.22, c=0x2b2b2b, k='metal', segs=8, smooth=False)
        for s in (-1, 1):
            cy_ = ty + s * 0.62
            cbox(mb, (tx, cy_, 0.46), (0.42, 0.42, 0.05), 0x9a6a3a)
            cbox(mb, (tx, cy_ + s * 0.2, 0.72), (0.42, 0.04, 0.48), 0xc8202a if s > 0 else 0x9a6a3a)
            for dy in (-0.18, 0.18):   # poten als twee zijframes
                quad(mb, (tx - 0.19, cy_ + dy, -0.2), (tx + 0.19, cy_ + dy, -0.2), (tx + 0.17, cy_ + dy, 0.44),
                     (tx - 0.17, cy_ + dy, 0.44), 0x2b2b2b, 'metal')
    return finish(mb, coll)


# ================================================================== B08 chalet

def b08(coll):
    mb = TMB('B08_chalet')
    X, Y = 4.5, 5.8
    Z1, WT = 2.8, 6.0
    STN, WD, WD2, SH = 0x8f8a80, 0x8b5a2b, 0xa8743e, 0x3f5f3a
    h = Y * math.tan(math.radians(25))
    setbase(mb, 'stone', STN)
    shell(mb, -X, X, -Y, Y, ZB, Z1, STN, du=1.4, dz=0.68, stagger=True, a=0.12)
    with S(mb, 'planks', WD, zmin=Z1 + 0.12):
        shell(mb, -X, X, -Y, Y, Z1, WT, WD, du=0.42, a=0.08)
    for f in ('x', '-x'):
        with F(mb, f, X):
            gable_boards(mb, -Y, Y, WT, h, WD, du=0.42)
    for f, d, hw_ in (('x', X, Y), ('-x', X, Y), ('y', Y, X), ('-y', Y, X)):
        with F(mb, f, d), S(mb, 'timber', force=True):
            fbox(mb, -hw_ - 0.05, hw_ + 0.05, Z1 - 0.1, Z1 + 0.12, 0, 0.12, 0x6b4423)
    with F(mb, 'x', X):
        door_(mb, -2.1, 1.0, 2.1, 0x5a3a1e, frame=0x6b4423, st=0.12, step=STN)
        for u in (-4.1, 0.1):
            win(mb, u, 1.0, 0.75, 0.9, frame=WHITE, shutters=SH, sill=0x7d766c, surround=0xd8d2c4, st=0.12)
        # houtstapel
        fx0, fx1, fu0, fu1 = 0.0, 0.75, 1.5, 5.3
        mb.ctx.append(('misc', True, None))
        fbox(mb, fu0 - 0.05, fu1 + 0.05, ZB, 0.05, 0, 0.8, 0x6b4423)
        nu, nz = round((fu1 - fu0) / 0.3), round(1.6 / 0.27)
        for i in range(nz):
            for j in range(nu):
                ua = fu0 + (fu1 - fu0) * j / nu + (0.14 if i % 2 else 0)
                ub = ua + (fu1 - fu0) / nu - 0.02
                if ub > fu1:
                    continue
                za = 0.05 + 1.6 * i / nz
                zb = za + 1.6 / nz - 0.02
                col = jv(0xbc9566, 0.16, ua, za)
                poly(mb, [(fx1, ua, za), (fx1, ub, za), (fx1, ub, zb), (fx1, ua, zb)], col, want=(1, 0, 0))
        fbox(mb, fu0, fu1, 0.05, 1.65, 0, fx1 - 0.01, 0x7a5432, top=0x6a4a2c)
        mb.ctx.pop()
        # verdieping achter het balkon
        mb.ctx.append(('planks', False, WD, Z1 + 0.12))
        door_(mb, -1.5, 0.9, 2.1, 0x6b4423, frame=0x6b4423, st=0.1, z=Z1 + 0.12, glass=GLASS)
        for u in (-4.0, 1.5, 4.0):
            win(mb, u, Z1 + 0.75, 0.8, 1.1, frame=WHITE, shutters=SH, sill=WD2)
        # topgevel
        door_(mb, 0, 0.9, 1.95, 0x6b4423, frame=0x6b4423, st=0.1, z=WT + 0.12, glass=GLASS)
        for s in (-1, 1):
            win(mb, s * 2.0, WT + 0.45, 0.65, 0.85, frame=WHITE, shutters=SH, sill=WD2)
        with S(mb, 'planks', force=True):
            fbox(mb, -0.6, 0.6, WT + 2.15, WT + 2.25, 0, 0.06, WD2)   # sierplank
        mb.ctx.pop()

    def balcony(z, u0, u1, depth, boxes=True):
        """Balkon langs de voorgevel: vloer, consoles, leuning met planken en bloembakken."""
        mb.ctx.append(('planks', True, None))
        bx(mb, (X, u0, z - 0.18), (X + depth, u1, z), jc(0x7a4e28, 0.05), skip=('x-',))
        for u in [u0 + 0.3 + i * (u1 - u0 - 0.6) / max(1, round((u1 - u0) / 2.2)) for i in
                  range(round((u1 - u0) / 2.2) + 1)]:
            with F(mb, 'x', X):
                beam(mb, u, z - 0.95, u, z - 0.18, 0.16, 0.0 + depth * 0.0 + 0.12, 0x6b4423)
            with S(mb, 'timber', force=True):
                bx(mb, (X, u - 0.07, z - 0.38), (X + depth - 0.1, u + 0.07, z - 0.18), 0x6b4423, skip=('x-',))
        xr = X + depth - 0.06
        bx(mb, (xr - 0.06, u0, z + 0.88), (xr + 0.06, u1, z + 0.98), WD2, skip=())
        bx(mb, (xr - 0.04, u0, z), (xr + 0.04, u1, z + 0.08), WD2, skip=('z-',))
        n = round((u1 - u0) / 0.3)
        for i in range(n):
            ua = u0 + (u1 - u0) * i / n + 0.03
            ub = ua + (u1 - u0) / n - 0.08
            quad(mb, (xr, ua, z + 0.08), (xr, ub, z + 0.08), (xr, ub, z + 0.88), (xr, ua, z + 0.88),
                 jv(WD2, 0.06, ua, z), 'mat')
        for uu in (u0 + 0.05, u1 - 0.05):
            bx(mb, (X, uu - 0.05, z), (xr, uu + 0.05, z + 0.98), WD2, skip=('z-',))
            nn = round(depth / 0.3)
            for i in range(nn):
                xa = X + depth * i / nn + 0.03
                xb = xa + depth / nn - 0.08
                quad(mb, (xa, uu, z + 0.08), (xb, uu, z + 0.08), (xb, uu, z + 0.88), (xa, uu, z + 0.88), WD2, 'mat')
        for uu in (u0 + 0.2, u1 - 0.2):
            bx(mb, (xr - 0.07, uu - 0.07, z), (xr + 0.07, uu + 0.07, z + 1.0), 0x6b4423, skip=('z-',))
        if boxes:
            segs_ = round((u1 - u0) / 3.0)
            for i in range(segs_):
                ua = u0 + 0.4 + (u1 - u0 - 0.8) * i / segs_
                ub = u0 + 0.4 + (u1 - u0 - 0.8) * (i + 1) / segs_ - 0.5
                bx(mb, (xr + 0.06, ua, z + 0.6), (xr + 0.3, ub, z + 0.86), 0x6b4423, skip=('x-',))
                nfl = int((ub - ua) / 0.3)
                mb.ctx.append(('misc', True, None))
                bx(mb, (xr + 0.1, ua + 0.02, z + 0.86), (xr + 0.28, ub - 0.02, z + 0.94), jc(LEAF, 0.1),
                   skip=('z-',))
                for j in range(nfl):
                    uu = ua + 0.1 + j * (ub - ua - 0.2) / max(1, nfl - 1)
                    col = GERAN[int(rnd(uu, z) * 4)]
                    octa(mb, (xr + 0.2, uu, z + 0.98 + 0.06 * rnd(uu, z, 2)), 0.1, col)
                    if j % 2 == 0:
                        octa(mb, (xr + 0.3, uu + 0.05, z + 0.55), 0.13, 0x3f7a2f if j % 4 else col, sz=0.16)
                mb.ctx.pop()
        mb.ctx.pop()

    balcony(Z1 + 0.12, -Y - 0.25, Y + 0.25, 1.15)
    balcony(WT + 0.12, -2.6, 2.6, 0.95)
    for f in ('y', '-y'):
        with F(mb, f, Y):
            winl(mb, -1.0, 1.0, 0.7, 0.85, sill=0x7d766c)
            with S(mb, 'planks', WD, zmin=Z1 + 0.12):
                for u in (-2.0, 2.0):
                    win(mb, u, Z1 + 0.75, 0.8, 1.1, frame=WHITE, shutters=SH, sill=WD2)
    with F(mb, '-x', X), S(mb, 'planks', WD, zmin=Z1 + 0.12):
        for u in (-2.5, 2.5):
            winl(mb, u, Z1 + 0.75, 0.8, 1.1, sill=WD2)
        winl(mb, 0, WT + 0.6, 0.7, 0.9, sill=WD2)
    over, overg = 1.05, 1.3
    info = roof_gable(mb, -X, X, -Y, Y, WT, h, 0x5b4d44, over=over, overg=overg, th=0.18, ridge='x', row=0.5,
                      seg=2.4, a=0.1, fascia=0x6b4423, verge=0x6b4423, gutter=0x6b6b6b, under=0x8a5a30,
                      surf='slate', ridge_roll_=False)
    # gordingen onder het overstek
    tn = h / Y
    for yy in (0.0, -2.9, 2.9, -Y + 0.12, Y - 0.12):
        zt = WT + h - abs(yy) * tn
        with S(mb, 'timber', force=True):
            bx(mb, (-X - overg, yy - 0.12, zt - 0.3), (X + overg, yy + 0.12, zt), 0x6b4423, skip=())
    chimney(mb, -1.8, 2.0, 7.0, WT + h + 0.8, c=0x8f8a80, cap=0x5b4d44, surf='stone')
    return finish(mb, coll)


# ================================================================== B09 mas

def b09(coll):
    mb = TMB('B09_mas')
    X, Y0, Y1, WT = 4.0, -7.5, 2.5, 6.0
    BX1, BY1, BWT = 3.0, 8.4, 4.3
    OC, OC2, SH, LT = 0xd2b48a, 0xc9a777, 0x93b3c7, 0xe8d9bb
    TC = 0xc4704a
    setbase(mb, 'plaster', OC)
    shell(mb, -X, X, Y0, Y1, ZB, WT, OC, du=1.5, dz=0.75, stagger=True, a=0.09)
    with S(mb, 'stone', OC2):
        shell(mb, -X, BX1, Y1, BY1, ZB, BWT, OC2, faces=('x', '-x', 'y'), du=1.5, dz=0.82, stagger=True, a=0.1)
    h = X * math.tan(math.radians(18))
    hb = (BX1 + X) / 2 * math.tan(math.radians(18))
    for f, d in (('y', Y1), ('-y', -Y0)):
        with F(mb, f, d):
            gable_panel(mb, -X, X, WT, h, OC, dz=0.65, du=1.5, stagger=True, a=0.09)
    with F(mb, 'y', BY1), S(mb, 'stone', OC2):
        gable_panel(mb, -BX1, X, BWT, hb, OC2, dz=0.6, du=1.5, stagger=True, a=0.1)
    # génoise (dakrand van pannenrijen) onder de goot
    for f, d, u0, u1, zt in (('x', X, Y0, Y1, WT), ('-x', X, -Y1, -Y0, WT), ('x', BX1, Y1, BY1, BWT),
                             ('-x', X, -BY1, -Y1, BWT)):
        with F(mb, f, d):
            for r, (z0, z1, dx) in enumerate(((zt - 0.36, zt - 0.2, 0.12), (zt - 0.2, zt, 0.24))):
                with S(mb, 'tile_flat' if r else 'plaster', force=True):
                    fbox(mb, u0, u1, z0, z1, 0, dx, 0xd98e62 if r else 0xe6dcc8, skip=('y-', 'y+'))
    with F(mb, 'x', X):
        door_(mb, -2.5, 1.15, 2.35, 0x7d6a54, frame=LT, st=0.18, step=0xbfae90, glass=None)
        for u in (-6.3, -4.4, -0.7, 1.2):
            win(mb, u, 0.95, 0.85, 1.35, shutters=SH, sill=LT, surround=LT, st=0.12, frame=WHITE)
        for u in (-6.3, -4.4, -2.5, -0.7, 1.2):
            win(mb, u, 3.55, 0.75, 1.15, shutters=SH, sill=LT, frame=WHITE)
    with F(mb, 'x', BX1):
        u = (Y1 + BY1) / 2
        with S(mb, 'misc', force=True):
            poly(mb, [(0.015, a, b) for a, b in arch_poly(u, 0, 3.0, 3.1)], 0x2a2420, want=(1, 0, 0))
        with S(mb, 'planks', force=True):
            prism(mb, arch_poly(u, 0, 2.9, 3.0), 0.0, 0.06, 0x7a5a3a)
            for i in range(1, 8):
                uu = u - 1.45 + 2.9 * i / 8
                fbox(mb, uu - 0.012, uu + 0.012, 0.03, 1.55 + 1.4 * math.sqrt(max(0, 1 - ((uu - u) / 1.45) ** 2)),
                     0.06, 0.07, 0x5e4228)
            fbox(mb, u - 0.03, u + 0.03, 0.0, 3.0, 0.06, 0.09, 0x4a3220)
        with S(mb, 'ashlar', force=True):
            arc_ring(mb, u, 3.1 - 1.5, 1.5, 1.82, 0, 0.12, LT, n=8)
            fbox(mb, u - 1.82, u - 1.5, ZB, 1.6, 0, 0.12, LT)
            fbox(mb, u + 1.5, u + 1.82, ZB, 1.6, 0, 0.12, LT)
    for f in ('-y',):
        with F(mb, f, -Y0):
            win(mb, -1.2, 3.6, 0.7, 1.0, shutters=SH, sill=LT, surround=LT, st=0.1)
            win(mb, 1.5, 1.0, 0.8, 1.2, shutters=SH, sill=LT, surround=LT, st=0.1)
            win(mb, 0, WT + 0.35, 0.5, 0.5, bars=False, surround=LT, st=0.08)
    with F(mb, '-x', X):
        for u in (-1.0, 3.0, 5.6):
            winl(mb, u, 3.6, 0.7, 1.0, sill=LT)
        winl(mb, 3.0, 1.0, 0.8, 1.2, sill=LT)
    with F(mb, 'y', BY1), S(mb, 'stone', OC2):
        win(mb, 0, 2.3, 0.6, 0.6, bars=False, surround=LT, st=0.1)
    roof_gable(mb, -X, X, Y0, Y1, WT, h, TC, over=0.35, overg=0.3, ridge='y', barrel=True, a=0.12,
               fascia=0xb86440, under=0x9a6a4a, ridge_r=0.16)
    roof_gable(mb, -X, BX1, Y1 - 0.6, BY1, BWT, hb, shade(TC, 0.95), over=0.35, overg=0.3, ridge='y', barrel=True,
               a=0.12, fascia=0xb86440, under=0x9a6a4a, ridge_r=0.15)
    chimney(mb, -1.2, -5.0, WT + 0.5, WT + h + 1.0, c=0xd8c09a, cap=0xc4704a, surf='plaster')
    # pergola met wijnrank voor de deur
    PX = 5.55
    WDC = 0x6e5236
    setbase(mb, 'timber')
    for y in (-4.45, -0.55):
        bx(mb, (PX - 0.1, y - 0.1, ZB + 0.3), (PX + 0.1, y + 0.1, 2.6), WDC, skip=('z-',))
    bx(mb, (PX - 0.11, -4.75, 2.6), (PX + 0.11, -0.25, 2.8), WDC)
    for y in (-4.45, -3.15, -1.85, -0.55):
        bx(mb, (X, y - 0.07, 2.8), (PX + 0.35, y + 0.07, 2.95), WDC)
    setbase(mb, 'misc')
    vine = jc(0x4f7d32, 0.16)
    for (y, x, r) in ((-4.0, 4.8, 0.95), (-2.6, 5.4, 0.95), (-1.2, 4.7, 0.95), (-0.5, 5.6, 0.7)):
        mb.at((x, y, 3.0), s=(1, 1, 0.38))
        blob(mb, (0, 0, 0), r, vine, subdiv=1, amp=0.3, seed=int(-y * 10))
        mb.pop()
    tube(mb, [(PX + 0.15, -4.35, 0), (PX + 0.2, -4.3, 0.9), (PX + 0.12, -4.4, 1.8), (PX + 0.18, -4.3, 2.75)], 0.06,
         0x5a4028, segs=5, smooth=False)
    for (y, x) in ((-3.4, 5.3), (-2.2, 4.9), (-1.2, 5.5)):
        octa(mb, (x, y, 2.55), 0.1, 0x4b2a55, sz=0.18)
    # potten met lavendel
    for y in (-3.35, -1.65):
        lathe(mb, [(0.0, 0.0), (0.2, 0.0), (0.27, 0.42), (0.3, 0.46), (0.0, 0.46)], 0xb86440, 'mat', segs=8,
              smooth=False, center=(X + 0.45, y, 0))
        blob(mb, (X + 0.45, y, 0.68), 0.3, jc(0x8a6fb5, 0.12), subdiv=1, amp=0.25, seed=int(-y * 10), squash=1.2)
    return finish(mb, coll)


# ================================================================== B10 weerstation

def b10(coll):
    mb = TMB('B10_weerstation')
    TCX, TCY = -1.2, -3.6
    WH, CH = 0xf1f0ea, 0.7
    setbase(mb, 'concrete', WH)
    prof = [(ZB, 3.25), (2.0, 3.2), (6.5, 2.55), (16.0, 2.4)]
    levels = [ZB, 2.0, 3.5, 5.0, 6.5, 8.1, 9.7, 11.3, 12.9, 14.5, 16.0]

    def Sz(z):
        for (za, sa), (zb, sb) in zip(prof, prof[1:]):
            if za <= z <= zb:
                return sa + (sb - sa) * (z - za) / (zb - za)
        return prof[-1][1]

    def ring(s, z):
        c = CH
        pts = [(s, -s + c), (s, s - c), (s - c, s), (-s + c, s), (-s, s - c), (-s, -s + c), (-s + c, -s), (s - c, -s)]
        return [mb.v((TCX + px, TCY + py, z)) for px, py in pts]
    rings = [ring(Sz(z), z) for z in levels]
    for i, (A, B) in enumerate(zip(rings, rings[1:])):
        for j in range(8):
            jj = (j + 1) % 8
            mb.face((A[j], A[jj], B[jj], B[j]), WH, 'mat')
    # ramen op de vier hoofdgevels
    for k, ang in enumerate((0, 90, 180, 270)):
        a = math.radians(ang)
        for zr, us in ((7.3, (-0.7, 0.7)), (8.9, (0.0,)), (10.5, (-0.7, 0.7)), (12.1, (-0.7, 0.7)),
                       (13.7, (0.0,)), (15.0, (-0.8, 0.0, 0.8)), (3.8, (0.0,))):
            s = Sz(zr + 0.3)
            with FA(mb, (TCX + s * math.cos(a), TCY + s * math.sin(a), 0), ang):
                for u in us:
                    if ang == 0 and zr == 3.8:
                        continue
                    fbox(mb, u - 0.24, u + 0.24, zr, zr + 0.55, -0.12, 0.03, 0x2a3138, 'glass')
                    fbox(mb, u - 0.3, u + 0.3, zr - 0.08, zr, -0.12, 0.08, 0xdcdad2)
        with FA(mb, (TCX + Sz(1.0) * math.cos(a), TCY + Sz(1.0) * math.sin(a), 0), ang):
            if ang == 0:
                door_(mb, 0, 1.1, 2.2, 0x6f7479, frame=0xdcdad2, st=0.12, glass=GLASS)
            else:
                fbox(mb, -0.3, 0.3, 0.9, 1.5, -0.05, 0.03, 0x2a3138, 'glass')
    # platform, reling, radome en mast
    s = 2.65
    bx(mb, (TCX - s, TCY - s, 16.0), (TCX + s, TCY + s, 16.3), 0xdcdad2)
    railing(mb, [(TCX + s - 0.1, TCY - s + 0.1, 16.3), (TCX + s - 0.1, TCY + s - 0.1, 16.3),
                 (TCX - s + 0.1, TCY + s - 0.1, 16.3), (TCX - s + 0.1, TCY - s + 0.1, 16.3),
                 (TCX + s - 0.1, TCY - s + 0.1, 16.3)], h=1.05, post=1.05)
    RED, WT_ = 0xc8321f, 0xf4f2ee
    zz = 16.3
    mb.ctx.append(('misc', True, None))
    for i, col in enumerate((WT_, RED, WT_, RED)):
        cyl(mb, (TCX, TCY, zz), (TCX, TCY, zz + 0.85), 1.3, c=col, k='satin', segs=16, smooth=True,
            caps=(i == 0, False))
        zz += 0.85
    lathe(mb, [(1.3, zz), (1.1, zz + 0.25), (0.0, zz + 0.32)], RED, 'satin', segs=16, smooth=False,
          center=(TCX, TCY, 0))
    zm = zz + 0.3
    for i in range(4):
        cyl(mb, (TCX, TCY, zm), (TCX, TCY, zm + 0.5), 0.2 - 0.025 * i, 0.2 - 0.025 * (i + 1), c=(RED, WT_)[i % 2],
            k='satin', segs=8, smooth=True, caps=(False, i == 3))
        zm += 0.5
    mb.ctx.pop()
    cyl(mb, (TCX, TCY, zm), (TCX, TCY, zm + 0.5), 0.03, c=0x777777, k='metal', segs=4, smooth=False)
    for (dx, dy, hh) in ((1.8, 1.8, 2.2), (-1.9, 1.6, 1.6)):
        cyl(mb, (TCX + dx, TCY + dy, 16.3), (TCX + dx, TCY + dy, 16.3 + hh), 0.04, c=0x8d9196, k='metal', segs=4,
            smooth=False)
    # aanbouwen (wit, plat dak)
    for (x0, x1, y0, y1, hh) in ((-4.8, 1.6, -0.3, 5.2, 4.4), (-3.9, 0.4, 5.2, 8.6, 6.6)):
        shell(mb, x0, x1, y0, y1, ZB, hh, WH, du=2.0, dz=1.5, a=0.03)
        poly(mb, [(x0, y0, hh), (x1, y0, hh), (x1, y1, hh), (x0, y1, hh)], 0xb9b7b0, want=(0, 0, 1))
        for f, d, u0, u1 in (('x', x1, y0, y1), ('-x', -x0, -y1, -y0), ('y', y1, -x1, -x0), ('-y', -y0, x0, x1)):
            with F(mb, f, d):
                fbox(mb, u0 - 0.05, u1 + 0.05, hh, hh + 0.45, -0.2, 0.05, 0xe6e4dc)
    with F(mb, 'x', 1.6):
        for u in (0.8, 2.3, 3.8):
            fbox(mb, u - 0.55, u + 0.55, 1.4, 2.4, -0.05, 0.03, 0x2a3138, 'glass')
            fbox(mb, u - 0.6, u + 0.6, 1.32, 1.4, -0.05, 0.1, 0xdcdad2)
        door_(mb, 4.6, 1.0, 2.2, 0x6f7479, frame=0xdcdad2, st=0.1)
    with F(mb, 'x', 0.4):
        for u in (6.2, 7.6):
            fbox(mb, u - 0.4, u + 0.4, 4.9, 5.8, -0.05, 0.03, 0x2a3138, 'glass')
            fbox(mb, u - 0.4, u + 0.4, 2.0, 2.9, -0.05, 0.03, 0x2a3138, 'glass')
    with F(mb, 'y', 8.6):
        for u in (-1.0, 1.6):
            fbox(mb, u - 0.4, u + 0.4, 4.9, 5.8, -0.05, 0.03, 0x2a3138, 'glass')
    railing(mb, [(1.45, -0.2, 4.85), (1.45, 5.1, 4.85)], h=1.0, post=1.3)
    for (x, y, hh) in ((-1.5, 7.0, 3.0), (-2.6, 6.2, 2.0)):
        cyl(mb, (x, y, 6.6), (x, y, 6.6 + hh), 0.05, c=0x8d9196, k='metal', segs=4, smooth=False)
    bx(mb, (-0.6, 1.5, 4.4), (0.6, 2.6, 5.4), 0xc6c3ba)   # technische kast op het dak
    # terras met keermuur en reling
    TX0, TX1, TY0, TY1, TZ = 1.9, 5.8, -8.8, -0.3, 1.0
    STN = 0xb7ab95
    for f, d, u0, u1 in (('x', TX1, TY0, TY1), ('-y', -TY0, TX0, TX1), ('y', TY1, -TX1, -1.6)):
        with F(mb, f, d):
            with S(mb, 'stone', STN):
                panel(mb, u0, u1, ZB, TZ, STN, du=0.7, dz=0.4, stagger=True, a=0.1)
            with S(mb, 'ashlar'):
                fbox(mb, u0 - 0.06, u1 + 0.06, TZ - 0.05, TZ + 0.08, 0, 0.08, 0xd2c8b4)
    poly(mb, [(TX0 - 0.6, TY0, TZ), (TX1, TY0, TZ), (TX1, TY1, TZ), (TX0 - 0.6, TY1, TZ)], 0xcfcac0, want=(0, 0, 1))
    railing(mb, [(TX1 - 0.12, TY1 - 0.1, TZ), (TX1 - 0.12, TY0 + 0.12, TZ), (TX0 + 0.3, TY0 + 0.12, TZ)],
            h=1.05, post=1.2)
    for k in range(5):    # trap naar het terras
        y0 = TY1 + 0.0
        bx(mb, (TX1 - 1.4, TY1, ZB), (TX1 - 0.2, TY1 + 0.32 * (5 - k), TZ * k / 5 + 0.2), 0xc2b8a4,
           skip=('z-', 'y-'))
    return finish(mb, coll)


BUILDERS = [
    ('B01_vakwerkhuis', b01), ('B02_roze_herenhuis', b02), ('B03_smal_blauw', b03), ('B04_stadsmuur', b04),
    ('B05_dorpskerk', b05), ('B06_mairie', b06), ('B07_hoekpand_cafe', b07), ('B08_chalet', b08),
    ('B09_mas', b09), ('B10_weerstation', b10),
]


# ------------------------------------------------------------------ previews

SUN_EL, SUN_AZ = 35.0, 55.0   # graden; azimut vanaf +X richting +Y


def setup_scene():
    """Fysieke lucht (meervoudige verstrooiing) voor reflecties, zon op 35°."""
    sc = bpy.context.scene
    if sc.world is None:
        sc.world = bpy.data.worlds.new('World')
    w = sc.world
    w.use_nodes = True
    nt = w.node_tree
    for nd in list(nt.nodes):
        if nd.type not in ('OUTPUT_WORLD',):
            nt.nodes.remove(nd)
    out = next(nd for nd in nt.nodes if nd.type == 'OUTPUT_WORLD')
    bg = nt.nodes.new('ShaderNodeBackground')
    sky = nt.nodes.new('ShaderNodeTexSky')
    try:
        sky.sky_type = 'MULTIPLE_SCATTERING'
    except TypeError:
        sky.sky_type = 'NISHITA'
    sky.sun_elevation = math.radians(SUN_EL)
    sky.sun_rotation = math.radians(90 - SUN_AZ)
    sky.sun_disc = False
    nt.links.new(sky.outputs['Color'], bg.inputs['Color'])
    bg.inputs['Strength'].default_value = 0.06
    nt.links.new(bg.outputs['Background'], out.inputs['Surface'])
    lt = bpy.data.objects.get('PrevSun')
    if lt is None:
        ld = bpy.data.lights.new('PrevSun', 'SUN')
        lt = bpy.data.objects.new('PrevSun', ld)
        sc.collection.objects.link(lt)
    lt.data.energy = 5.0
    lt.data.angle = math.radians(1.5)
    el, az = math.radians(SUN_EL), math.radians(SUN_AZ)
    sdir = Vector((math.cos(el) * math.cos(az), math.cos(el) * math.sin(az), math.sin(el)))
    lt.rotation_euler = (-sdir).to_track_quat('-Z', 'Y').to_euler()
    sc.render.engine = 'BLENDER_EEVEE'
    sc.eevee.taa_render_samples = 48
    for attr, val in (('use_raytracing', True), ('use_shadows', True)):
        if hasattr(sc.eevee, attr):
            setattr(sc.eevee, attr, val)
    try:
        sc.view_settings.view_transform = 'AgX'
    except TypeError:
        sc.view_settings.view_transform = 'Filmic'
    sc.view_settings.look = 'None'
    sc.render.image_settings.file_format = 'PNG'


def shot(path, loc, target, lens, res=(1100, 760)):
    sc = bpy.context.scene
    cam = bpy.data.objects.get('PrevCam')
    if cam is None:
        cam = bpy.data.objects.new('PrevCam', bpy.data.cameras.new('PrevCam'))
        sc.collection.objects.link(cam)
    cam.data.lens = lens
    cam.data.clip_end = 1000
    L, T = Vector(loc), Vector(target)
    cam.location = L
    cam.rotation_euler = (T - L).to_track_quat('-Z', 'Y').to_euler()
    sc.camera = cam
    sc.render.resolution_x, sc.render.resolution_y = res
    sc.render.filepath = path
    bpy.ops.render.render(write_still=True)


def preview(coll, objs, far=False, back=False, lineup=False, close=False):
    """Per gebouw: dichtbij (15 m, ooghoogte) en optioneel op 40 m / achterkant."""
    os.makedirs(PREV_DIR, exist_ok=True)
    setup_scene()
    g = MB('PrevGround')
    box(g, (-150, -150, -0.05), (150, 150, 0), 0x6f7f52)
    box(g, (9, -150, -0.04), (16, 150, 0.004), 0x4c4e52)
    g.to_object(coll)
    if lineup:
        for i, o in enumerate(objs):
            o.location = (0, (i - (len(objs) - 1) / 2) * 21, 0)
        shot(os.path.join(PREV_DIR, 'lineup.png'), (70, -40, 18), (0, 0, 4), 24, res=(1800, 700))
        for o in objs:
            o.location = (0, 0, 0)
        return
    for o in objs:
        for p in objs:
            p.hide_render = p is not o
        bb = [Vector(v) for v in o.bound_box]
        hgt = max(v.z for v in bb)
        xmax = max(v.x for v in bb)
        tag = o.name.split('_')[0]
        a = math.radians(-38)
        d = 15.0
        lens = 18 if hgt > 14 else 26
        shot(os.path.join(PREV_DIR, f'{tag}_near.png'), (xmax + d * math.cos(a), d * math.sin(a), 1.7),
             (0, 0, min(hgt * 0.45, 6.0) + (2.5 if hgt > 14 else 0.0)), lens)
        if far:
            a = math.radians(-25)
            shot(os.path.join(PREV_DIR, f'{tag}_far.png'), (xmax + 40 * math.cos(a), 40 * math.sin(a), 1.7),
                 (0, 0, hgt * 0.4), 35)
        if close:
            a = math.radians(-30)
            shot(os.path.join(PREV_DIR, f'{tag}_close.png'), (xmax + 7 * math.cos(a), 7 * math.sin(a), 1.7),
                 (xmax, 0.0, 3.2), 30)
        if back:
            shot(os.path.join(PREV_DIR, f'{tag}_back.png'), (-xmax - 14, 11, 4.0), (0, 0, hgt * 0.4), 22)
    for p in objs:
        p.hide_render = False


def sheet(names, suffix, cols=3):
    """Zet previews samen in één afbeelding (half formaat) om snel te bekijken."""
    import numpy as np
    imgs = []
    for n in names:
        p = os.path.join(PREV_DIR, f'{n}_{suffix}.png')
        if not os.path.exists(p):
            continue
        im = bpy.data.images.load(p)
        w, h = im.size
        a = np.array(im.pixels[:], dtype=np.float32).reshape(h, w, 4)[::2, ::2]
        imgs.append(a)
        bpy.data.images.remove(im)
    if not imgs:
        return
    h, w = max(i.shape[0] for i in imgs), max(i.shape[1] for i in imgs)
    rows = (len(imgs) + cols - 1) // cols
    out = np.ones((rows * h, cols * w, 4), dtype=np.float32)
    for k, a in enumerate(imgs):
        r, c = divmod(k, cols)
        y0 = (rows - 1 - r) * h
        out[y0:y0 + a.shape[0], c * w:c * w + a.shape[1]] = a
    img = bpy.data.images.new('sheet', cols * w, rows * h, alpha=True)
    img.pixels = out.ravel()
    img.filepath_raw = os.path.join(PREV_DIR, f'sheet_{suffix}.png')
    img.file_format = 'PNG'
    img.save()


def main():
    argv = sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else []
    only = [a for a in argv if a.startswith('B')]
    if os.environ.get('BLD_ONLY'):
        only += os.environ['BLD_ONLY'].split(',')
    do_render = '--render' in argv or bool(os.environ.get('BLD_RENDER'))
    do_export = (not only) or '--export' in argv
    coll = reset()
    ensure_textures(force='--retex' in argv)
    if '--texsheet' in argv:
        os.makedirs(PREV_DIR, exist_ok=True)
        tex_sheet(os.path.join(PREV_DIR, 'texsheet.png'))
    roots = []
    total = 0
    for name, fn in BUILDERS:
        if only and not any(name.startswith(o) for o in only):
            continue
        o = fn(coll)
        assert o.name == name, o.name
        t = stats([o])
        total += t
        bb = [Vector(v) for v in o.bound_box]
        print(f'STAT {name}: tris={t} mats={len(o.data.materials)} '
              f'x=[{min(v.x for v in bb):.2f},{max(v.x for v in bb):.2f}] '
              f'y=[{min(v.y for v in bb):.2f},{max(v.y for v in bb):.2f}] '
              f'z=[{min(v.z for v in bb):.2f},{max(v.z for v in bb):.2f}]')
        roots.append(o)
    print(f'STAT totaal tris={total}')
    if do_export:
        size = export_tex(roots, OUT_PATH)
        print(f'STAT export {OUT_PATH} {size / 1024:.0f} KB')
    if do_render:
        preview(coll, roots, far='--far' in argv, back='--back' in argv, lineup='--lineup' in argv,
                close='--close' in argv)
        tags = [o.name.split('_')[0] for o in roots]
        for suf in ('near', 'far', 'back', 'close'):
            sheet(tags, suf)


main()
