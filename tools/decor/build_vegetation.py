"""Bouwt de beplanting langs de weg en exporteert public/models/decor/vegetation.glb.

Draaien (Blender 4.2+):
    blender -b -P tools/decor/build_vegetation.py                 (export)
    blender -b -P tools/decor/build_vegetation.py -- --render     (+ preview)

Gestileerde low-poly bomen: stam en takken als buizen, kruinen als clusters
vervormde icosferen met vertexkleur (lichter aan de zonkant/bovenkant,
donkerder onderin en binnenin = nep-AO). Eén object per soort (G##_...),
oorsprong = stamvoet, grond op Z = 0; de stam loopt 0.3 m de grond in zodat
een boom op een helling niet zweeft.

Custom prop 'kind': 'rij' (geschikt voor een bomenrij/allée), 'bos'
(bosjes en erven), 'berg' (naaldbos op de cols), 'struik' (laag), 'veld'.
"""
import math
import os
import random
import sys

from mathutils import Vector, noise

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from lib import MB, OUT_DIR, blob, cyl, export_glb, ground, lathe, mix, render, reset, shade, sphere, stats, tube  # noqa: E402

PREV_DIR = '/private/tmp/claude-501/s/656368451381/scratchpad/vegetation'


def leaf_col(base, light, dark, center, rad, seed=0, flowers=None, fl_rate=0.0):
    """Kleurfunctie voor een bladclump: onderkant/binnenkant donker, boven licht,
    plus ruis per vlak; optioneel bloemetjes (flowers = lijst kleuren)."""
    cen = Vector(center)
    rnd = random.Random(seed)

    def f(p):
        d = p - cen
        up = max(-1.0, min(1.0, d.z / max(rad, 1e-3)))
        # zonkant (+X, +Z) iets lichter
        sun = 0.5 * up + 0.25 * max(-1.0, min(1.0, (d.x - d.y * 0.3) / max(rad, 1e-3)))
        n = noise.noise(p * 1.7 + Vector((seed, seed * 0.5, 0)))
        t = 0.5 + 0.55 * sun + 0.35 * n
        if flowers and rnd.random() < fl_rate and up > -0.3:
            return rnd.choice(flowers)
        t += rnd.uniform(-0.12, 0.12)  # bladtextuur: elk vlak een eigen tint
        if t > 0.5:
            return mix(base, light, min(1.0, (t - 0.5) * 2))
        return mix(dark, base, max(0.0, t * 2))
    return f


def bark_col(base, alt=None, rate=0.0, seed=0, ring=None):
    rnd = random.Random(seed)

    def f(p):
        if ring is not None and rnd.random() < ring[1]:
            return ring[0]
        if alt is not None and rnd.random() < rate:
            return rnd.choice(alt) if isinstance(alt, list) else alt
        return shade(base, 0.9 + 0.2 * rnd.random())
    return f


def branch(mb, p0, d, length, r0, r1, col, bend=0.15, segs=7, n=4, seed=0):
    """Gebogen tak vanaf p0 in richting d; geeft het eindpunt terug."""
    rnd = random.Random(seed)
    d = Vector(d).normalized()
    pts = [Vector(p0)]
    radii = []
    cur = Vector(p0)
    for i in range(n):
        jitter = Vector((rnd.uniform(-1, 1), rnd.uniform(-1, 1), rnd.uniform(-0.3, 0.6))) * bend
        d = (d + jitter).normalized()
        cur = cur + d * (length / n)
        pts.append(cur.copy())
    radii = [r0 + (r1 - r0) * i / n for i in range(n + 1)]
    tube(mb, pts, radii, col, 'mat', segs=segs, caps=(False, True))
    return cur, d


def crown(mb, center, r, n, spread, base, light, dark, seed, subdiv=1, squash=0.85, amp=0.22,
          flowers=None, fl_rate=0.0, sz=None):
    """Kruin: n clumps rond center binnen een ellipsoïde (spread = (sx, sy, sz))."""
    rnd = random.Random(seed)
    c = Vector(center)
    sx, sy, szz = spread
    clumps = []
    n = int(n * 1.8)
    r = r * 0.78
    for i in range(n):
        # gelijkmatig verdeeld in een ellipsoïde (fibonacci-achtig + ruis)
        t = (i + 0.5) / n
        phi = math.acos(1 - 2 * t)
        th = math.pi * (1 + 5 ** 0.5) * i
        rr = rnd.uniform(0.55, 0.95)
        off = Vector((math.sin(phi) * math.cos(th) * sx, math.sin(phi) * math.sin(th) * sy,
                      math.cos(phi) * szz)) * rr
        clumps.append((c + off, r * rnd.uniform(0.75, 1.15)))
    clumps.append((c, r * 1.1))  # kern: geen doorkijk door het midden
    for k, (p, rad) in enumerate(clumps):
        col = leaf_col(base, light, dark, c, max(sx, sy, szz) + r, seed * 31 + k, flowers, fl_rate)
        blob(mb, p, rad, col, 'mat', subdiv=subdiv, amp=amp + 0.06, freq=1.8, seed=seed * 13 + k, squash=squash)
    return clumps


# ------------------------------------------------------------------ soorten

def plataan(coll, name, seed, h=11.0):
    """Plataan van de Franse allée: hoge kale stam met camouflagebast, vork in
    3-4 dikke takken, brede luchtige kruin."""
    mb = MB(name)
    rnd = random.Random(seed)
    bark = bark_col(0x8f8d6c, [0xc9c3a0, 0x5f6248, 0x7c8060, 0xb0ab88], 0.5, seed)
    fork = h * 0.42
    tube(mb, [(0, 0, -0.3), (0, 0, 0.3), (0.05, 0.02, fork * 0.6), (0.0, 0.0, fork)],
         [0.34, 0.3, 0.25, 0.22], bark, 'mat', segs=9, caps=(True, False))
    tips = []
    for i in range(4):
        a = i * math.pi / 2 + rnd.uniform(-0.4, 0.4)
        d = Vector((math.cos(a) * 0.55, math.sin(a) * 0.55, 1.0))
        tip, _ = branch(mb, (0, 0, fork - 0.1), d, h * 0.32, 0.17, 0.07, bark, 0.12, 7, 3, seed + i)
        tips.append(tip)
    base, light, dark = 0x4f8a2e, 0x9cc45a, 0x24461a
    for i, tp in enumerate(tips):
        crown(mb, tp + Vector((0, 0, 0.9)), 1.55, 5, (1.6, 1.6, 1.0), base, light, dark, seed * 7 + i)
    crown(mb, (0, 0, h * 0.82), 1.7, 6, (2.2, 2.2, 0.9), base, light, dark, seed * 7 + 9)
    return mb.to_object(coll)


def populier(coll, name, seed, h=14.0):
    """Italiaanse populier: zuilvormig, smal en hoog."""
    mb = MB(name)
    rnd = random.Random(seed)
    bark = bark_col(0x6f6656, [0x5a5246, 0x857a66], 0.4, seed)
    tube(mb, [(0, 0, -0.3), (0, 0, 1.5), (0, 0, h * 0.85)], [0.24, 0.2, 0.05], bark, 'mat', segs=7)
    base, light, dark = 0x4a7d2c, 0x8fb850, 0x22421a
    n = 20
    for i in range(n):
        t = i / (n - 1)
        z = 1.6 + t * (h - 2.2)
        w = 1.1 * math.sin(math.pi * (0.12 + 0.82 * t)) ** 0.8 + 0.2
        a = i * 2.4
        p = Vector((math.cos(a) * w * 0.35, math.sin(a) * w * 0.35, z))
        col = leaf_col(base, light, dark, (0, 0, h * 0.55), 2.0, seed * 5 + i)
        blob(mb, p, w * 0.8, col, 'mat', subdiv=1, amp=0.3, freq=1.8, seed=seed * 3 + i, squash=1.5)
    return mb.to_object(coll)


def cipres(coll, name, seed, h=8.5):
    """Provençaalse cipres: smalle, donkere vlam."""
    mb = MB(name)
    rnd = random.Random(seed)
    tube(mb, [(0, 0, -0.3), (0, 0, 0.7)], [0.16, 0.14], 0x5a4632, 'mat', segs=6)
    prof = []
    for i in range(12):
        t = i / 11
        r = 0.95 * (math.sin(math.pi * min(1.0, 0.08 + t * 0.95)) ** 0.6) * (1 - t) ** 0.35 + 0.02
        prof.append((max(r, 0.0) if i < 11 else 0.0, 0.4 + t * (h - 0.4)))
    prof[0] = (0.0, 0.4)
    base, light, dark = 0x2c5226, 0x557f3a, 0x15281a
    col = leaf_col(base, light, dark, (0, 0, h * 0.5), 1.0, seed)

    def jag(p):
        return col(p)
    lathe(mb, prof, jag, 'mat', segs=9, smooth=False)
    # pluizige rand: kleine clumps langs de flanken
    for i in range(9):
        t = (i + 0.5) / 9
        z = 0.8 + t * (h - 1.6)
        r = 0.85 * math.sin(math.pi * (0.1 + t * 0.85)) ** 0.6 * (1 - t) ** 0.3
        a = rnd.uniform(0, 2 * math.pi)
        blob(mb, (math.cos(a) * r * 0.7, math.sin(a) * r * 0.7, z), 0.38 + r * 0.25, col, 'mat', subdiv=1,
             amp=0.25, seed=seed + i, squash=1.4)
    return mb.to_object(coll)


def spar(coll, name, seed, h=10.0):
    """Fijnspar: lagen stervormige kegels met hangende puntjes, donkergroen."""
    mb = MB(name)
    rnd = random.Random(seed)
    tube(mb, [(0, 0, -0.3), (0, 0, h * 0.95)], [0.22, 0.04], 0x4e3a28, 'mat', segs=7)
    base, light, dark = 0x24502c, 0x4f7f45, 0x0f2615
    layers = 7
    for i in range(layers):
        t = i / layers
        z0 = 1.0 + t * (h - 1.8)
        R = 2.3 * (1 - t) ** 1.05 + 0.35
        hh = (h - 1.0) / layers * 1.9
        n = 9
        ring_bot, ring_mid = [], []
        top = mb.v((0, 0, z0 + hh))
        rot = rnd.uniform(0, 1)
        col = leaf_col(base, light, dark, (0, 0, z0 + hh * 0.5), R, seed * 11 + i)
        for j in range(n * 2):
            a = 2 * math.pi * (j + rot) / (n * 2)
            rr = R if j % 2 == 0 else R * 0.72
            zz = z0 - (0.25 if j % 2 == 0 else 0.0)
            ring_bot.append(mb.v((math.cos(a) * rr, math.sin(a) * rr, zz)))
        inner = mb.v((0, 0, z0 + 0.15))
        m = len(ring_bot)
        for j in range(m):
            mb.face((ring_bot[j], ring_bot[(j + 1) % m], top), col, 'mat')
            mb.face((ring_bot[(j + 1) % m], ring_bot[j], inner), lambda p: shade(dark, 0.8), 'mat')
    sphere(mb, (0, 0, h), (0.08, 0.08, 0.35), light, 'mat', 5, 3)
    return mb.to_object(coll)


def eik(coll, name, seed, h=8.0):
    """Eik/linde: korte dikke stam, vertakt, brede ronde kruin."""
    mb = MB(name)
    rnd = random.Random(seed)
    bark = bark_col(0x5e4a36, [0x4a3a2a, 0x6e5a44], 0.5, seed)
    fork = h * 0.3
    tube(mb, [(0, 0, -0.3), (0, 0, 0.4), (0.05, 0, fork)], [0.42, 0.36, 0.3], bark, 'mat', segs=9, caps=(True, False))
    tips = []
    for i in range(5):
        a = i * 2 * math.pi / 5 + rnd.uniform(-0.3, 0.3)
        d = Vector((math.cos(a) * 0.9, math.sin(a) * 0.9, 0.8))
        tip, _ = branch(mb, (0, 0, fork - 0.15), d, h * 0.3, 0.2, 0.08, bark, 0.2, 7, 3, seed + i)
        tips.append(tip)
    base, light, dark = 0x3f7a28, 0x86b84a, 0x1d3a14
    for i, tp in enumerate(tips):
        crown(mb, tp + Vector((0, 0, 0.6)), 1.5, 4, (1.3, 1.3, 0.9), base, light, dark, seed * 5 + i)
    crown(mb, (0, 0, h * 0.72), 1.9, 7, (2.4, 2.4, 1.3), base, light, dark, seed * 5 + 9)
    return mb.to_object(coll)


def berk(coll, name, seed, h=9.0):
    """Berk: witte stam met zwarte vlekken, luchtige lichtgroene kruin."""
    mb = MB(name)
    rnd = random.Random(seed)
    bark = bark_col(0xeeeae0, 0x23211e, 0.18, seed)
    tube(mb, [(0, 0, -0.3), (0.1, 0, h * 0.4), (0.0, 0.1, h * 0.85)], [0.17, 0.12, 0.04], bark, 'mat', segs=7)
    base, light, dark = 0x5f9436, 0xa8cc66, 0x2b4a1a
    for i in range(7):
        z = h * (0.42 + 0.075 * i)
        a = i * 2.4 + rnd.uniform(-0.3, 0.3)
        d = Vector((math.cos(a), math.sin(a), 0.5))
        tip, _ = branch(mb, (0.05, 0.03 * i, z), d, 1.5 - 0.1 * i, 0.05, 0.02, bark, 0.2, 5, 2, seed + i)
        col = leaf_col(base, light, dark, (0, 0, h * 0.7), 2.0, seed * 3 + i)
        for k in range(3):
            off = Vector((rnd.uniform(-0.5, 0.5), rnd.uniform(-0.5, 0.5), rnd.uniform(-0.6, 0.1)))
            blob(mb, tip + off, rnd.uniform(0.45, 0.65), col, 'mat', subdiv=1, amp=0.3, seed=seed + i * 5 + k,
                 squash=1.2)
    crown(mb, (0, 0.05, h * 0.85), 1.0, 3, (0.8, 0.8, 0.8), base, light, dark, seed * 3 + 9)
    return mb.to_object(coll)


def olijf(coll, name, seed, h=5.0):
    """Olijfboom: knoestige gedraaide stam, grijsgroen, laag en breed."""
    mb = MB(name)
    rnd = random.Random(seed)
    bark = bark_col(0x6f675a, [0x8a8170, 0x534c42], 0.5, seed)
    tube(mb, [(0, 0, -0.3), (0.1, 0.05, 0.6), (-0.15, 0.1, 1.3), (0.05, -0.05, 1.8)],
         [0.36, 0.28, 0.3, 0.2], bark, 'mat', segs=8, caps=(True, False))
    tips = []
    for i in range(4):
        a = i * math.pi / 2 + rnd.uniform(-0.5, 0.5)
        d = Vector((math.cos(a), math.sin(a), 0.6))
        tip, _ = branch(mb, (0.05, -0.05, 1.7), d, 1.8, 0.13, 0.05, bark, 0.3, 6, 3, seed + i)
        tips.append(tip)
    base, light, dark = 0x6f8a5a, 0xaebf94, 0x3a4c30
    for i, tp in enumerate(tips):
        crown(mb, tp + Vector((0, 0, 0.4)), 1.0, 4, (1.0, 1.0, 0.55), base, light, dark, seed + i * 3, squash=0.75)
    crown(mb, (0, 0, h * 0.68), 1.2, 4, (1.2, 1.2, 0.5), base, light, dark, seed + 17, squash=0.75)
    return mb.to_object(coll)


def struik(coll, name, seed, flowers=None, fl_rate=0.0, w=1.6, hgt=1.2, base=0x3d7a2d, light=0x7fb04c, dark=0x1c3a16):
    """Struik: een paar vervormde bollen op de grond, optioneel met bloemen."""
    mb = MB(name)
    rnd = random.Random(seed)
    n = 5
    for i in range(n):
        a = 2 * math.pi * i / n + rnd.uniform(-0.3, 0.3)
        r = rnd.uniform(0.15, 0.45) * w
        p = Vector((math.cos(a) * r, math.sin(a) * r, hgt * rnd.uniform(0.35, 0.55)))
        col = leaf_col(base, light, dark, (0, 0, hgt * 0.5), max(w, hgt), seed * 7 + i)
        rad = rnd.uniform(0.45, 0.6) * w
        blob(mb, p, rad, col, 'mat', subdiv=1, amp=0.3, seed=seed * 5 + i, squash=hgt / w)
        if flowers:
            # bloesems: kleine twintigvlakjes op de boven- en zonkant
            for _ in range(int(14 * fl_rate * w)):
                th = rnd.uniform(0, 2 * math.pi)
                ph = rnd.uniform(0.0, 1.2)
                q = p + Vector((math.sin(ph) * math.cos(th), math.sin(ph) * math.sin(th),
                                math.cos(ph) * hgt / w)) * rad * 1.02
                blob(mb, q, rnd.uniform(0.07, 0.11), rnd.choice(flowers), 'mat', subdiv=0, amp=0.1,
                     seed=rnd.randint(0, 999))
    return mb.to_object(coll)


def lavendel(coll, name, seed, rows=3, length=5.0):
    """Lavendelrijen (Provence): bolle paarse kussens op een rij, rijen naast elkaar."""
    mb = MB(name)
    rnd = random.Random(seed)
    for r in range(rows):
        x = (r - (rows - 1) / 2) * 1.3
        n = int(length / 0.75)
        for i in range(n):
            y = -length / 2 + (i + 0.5) * (length / n)
            p = Vector((x + rnd.uniform(-0.05, 0.05), y, 0.28))

            def col(q, p=p):
                d = q - p
                if d.z > 0.05:
                    return rnd.choice([0x8a6cc8, 0x7a5ab8, 0x9b80d6, 0x6e4fa8])
                return mix(0x5f7a4a, 0x7a8f5a, rnd.random())
            blob(mb, p, 0.42, col, 'mat', subdiv=2, amp=0.15, freq=3.0, seed=seed + r * 31 + i, squash=0.75)
    return mb.to_object(coll)


def haag(coll, name, seed, length=4.0, h=1.3, w=0.8):
    """Gesnoeide haag (buxus/liguster): afgeronde blok met ruis."""
    mb = MB(name)
    base, light, dark = 0x2f6a2a, 0x5f9a42, 0x173a16
    n = int(length / 0.9)
    for i in range(n):
        y = -length / 2 + (i + 0.5) * (length / n)
        col = leaf_col(base, light, dark, (0, y, h * 0.5), 1.0, seed + i)
        blob(mb, (0, y, h * 0.5), 0.62, col, 'mat', subdiv=2, amp=0.1, freq=3.0, seed=seed + i,
             squash=h / 1.25)
    return mb.to_object(coll)


def bloemen(coll, name, seed, w=2.6, d=1.4):
    """Bloemenperk/wilde bloemen in de berm: lage groene pollen met stippen kleur."""
    mb = MB(name)
    rnd = random.Random(seed)
    for i in range(14):
        p = Vector((rnd.uniform(-d / 2, d / 2), rnd.uniform(-w / 2, w / 2), 0.12))
        fl = rnd.choice([[0xe8392b, 0xf2f2f2], [0xf5d21b, 0xffffff], [0xe05aa0, 0xffffff], [0x3a6ad8, 0xf2f2f2]])
        col = leaf_col(0x4f8a34, 0x7fb050, 0x2a4a1c, p, 0.3, seed + i, fl, 0.45)
        blob(mb, p, rnd.uniform(0.16, 0.26), col, 'mat', subdiv=1, amp=0.3, seed=seed + i, squash=0.8)
    return mb.to_object(coll)


SPECIES = [
    # (naam, bouwer, kwargs, kind)
    ('G01_plataan', plataan, dict(seed=1, h=11.5), 'rij'),
    ('G02_plataan', plataan, dict(seed=2, h=10.0), 'rij'),
    ('G03_populier', populier, dict(seed=3, h=14.0), 'rij'),
    ('G04_cipres', cipres, dict(seed=4, h=8.5), 'rij'),
    ('G05_spar', spar, dict(seed=5, h=10.5), 'berg'),
    ('G06_spar', spar, dict(seed=6, h=8.0), 'berg'),
    ('G07_eik', eik, dict(seed=7, h=8.5), 'bos'),
    ('G08_eik', eik, dict(seed=8, h=7.0), 'bos'),
    ('G09_berk', berk, dict(seed=9, h=9.0), 'bos'),
    ('G10_olijf', olijf, dict(seed=10, h=5.0), 'bos'),
    ('G11_struik', struik, dict(seed=11), 'struik'),
    ('G12_struik_groot', struik, dict(seed=12, w=2.2, hgt=1.8, base=0x356b2a, light=0x6a9c42), 'struik'),
    ('G13_oleander', struik, dict(seed=13, w=1.8, hgt=1.7, flowers=[0xe0457a, 0xf06a9a, 0xffffff], fl_rate=0.35),
     'struik'),
    ('G14_brem', struik, dict(seed=14, w=1.5, hgt=1.2, base=0x5a8a2a, flowers=[0xf5d21b, 0xffe24a], fl_rate=0.55),
     'struik'),
    ('G15_lavendel', lavendel, dict(seed=15), 'veld'),
    ('G16_haag', haag, dict(seed=16), 'struik'),
    ('G17_bloemen', bloemen, dict(seed=17), 'veld'),
]


def main():
    argv = sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else []
    do_render = '--render' in argv
    only = [a for a in argv if not a.startswith('--')]
    coll = reset()
    roots = []
    for name, fn, kw, kind in SPECIES:
        if only and name not in only:
            continue
        o = fn(coll, name, **kw)
        o['kind'] = kind
        roots.append(o)
    report = {r.name: stats([r]) for r in roots}
    if not only:
        report['bytes'] = export_glb(roots, os.path.join(OUT_DIR, 'vegetation.glb'))
    print('VEGETATION', report, 'total tris', sum(v for k, v in report.items() if k != 'bytes'))
    if do_render:
        os.makedirs(PREV_DIR, exist_ok=True)
        ground(coll, 120)
        for i, r in enumerate(roots):
            r.location = (-(i % 2) * 7, -36 + i * 4.6, 0)
        render(os.path.join(PREV_DIR, 'lineup.png'), loc=(46, -8, 10), target=(0, 0, 4), lens=28, res=(1800, 900))
        for r in roots:
            r.location = (0, 0, 0)
        for i, r in enumerate(roots[:6]):
            r.location = (0, -15 + i * 6, 0)
        render(os.path.join(PREV_DIR, 'close.png'), loc=(22, -12, 4), target=(0, 0, 5), lens=30, res=(1600, 900))
        for r in roots:
            r.location = (0, 0, 0)


main()
