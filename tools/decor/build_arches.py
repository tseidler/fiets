"""Bouwt de bogen over de weg: drie opblaasbogen (rood, geel met groene band,
wit met rode bollen) en twee aluminium truss-portalen (finish en Grand Départ)
en exporteert ze als één GLB.

Draaien (Blender 4.2+ / 5.x):
    blender -b -P tools/decor/build_arches.py                        # bouwen + exporteren
    blender -b -P tools/decor/build_arches.py -- --render DIR        # + previews (oog 1,5 m op 15 m / 40 m)
    blender -b -P tools/decor/build_arches.py -- --render DIR --only A_finish
Met --only wordt niet geëxporteerd (de GLB moet altijd alle modellen bevatten).

Output: public/models/decor/arches.glb met één root-object (één mesh) per model.

Afspraken (contract met de spelcode): Blender-coördinaten, meters, Z omhoog,
grond op Z = 0, oorsprong = midden van de weg op de grond. De boog overspant
de weg langs X; de renner nadert vanuit -Y, dus de VOORKANT kijkt naar -Y.
Vrije doorgang: |x| <= 4,3 m is leeg van 0 tot minstens 4,8 m hoogte.
Custom props (glTF extras):
  banner     = [x, y, z] midden van het spandoekvlak in SPELcoördinaten
               (spel = Blender (x, z, -y)); de spelcode zet daar het tekstvlak.
  bannerSize = [breedte, hoogte] in meters.
Achter het spandoek zit steeds een vlak paneel, zodat het tekstvlak er plat
voor kan hangen.
"""
import sys, os; sys.path.insert(0, os.path.dirname(os.path.abspath(__file__))); from lib import *  # noqa: E401,E702,F403

import math
import tempfile

import numpy as np

OUT_PATH = os.path.join(OUT_DIR, 'arches.glb')

# Nylon doek van een opblaasboog: gecoat, met een lichte glans.
KINDS['nylon'] = (0.38, 0.0, 0.0)

CLEAR_X = 4.3   # vrije halve breedte
CLEAR_Z = 4.8   # vrije hoogte


# ------------------------------------------------------------------ opblaasboog

class Pad:
    """Middellijn van de boog in het XZ-vlak: stukken recht en kwartcirkels,
    bemonsterd op gelijke booglengte."""

    def __init__(self):
        self.segs = []   # (lengte, functie t∈[0,1] → (punt, richting))

    def line(self, a, b):
        a, b = Vector(a), Vector(b)
        d = (b - a).normalized()
        self.segs.append(((b - a).length, lambda t, a=a, b=b, d=d: (a.lerp(b, t), d)))

    def arc(self, c, r, a0, a1):
        c = Vector(c)

        def f(t, c=c, r=r, a0=a0, a1=a1):
            a = a0 + (a1 - a0) * t
            p = c + Vector((math.cos(a), 0, math.sin(a))) * r
            s = 1 if a1 > a0 else -1
            d = Vector((-math.sin(a), 0, math.cos(a))) * s
            return p, d
        self.segs.append((abs(a1 - a0) * r, f))

    @property
    def length(self):
        return sum(L for L, _ in self.segs)

    def at(self, s):
        for L, f in self.segs:
            if s <= L + 1e-9:
                return f(min(max(s / L, 0.0), 1.0))
            s -= L
        L, f = self.segs[-1]
        return f(1.0)


def boog_pad(xc, zc, R):
    """Linkerpoot omhoog, bocht, ligger, bocht, rechterpoot omlaag."""
    p = Pad()
    p.line((-xc, 0, 0.0), (-xc, 0, zc - R))
    p.arc((-xc + R, 0, zc - R), R, math.pi, math.pi / 2)
    p.line((-xc + R, 0, zc), (xc - R, 0, zc))
    p.arc((xc - R, 0, zc - R), R, math.pi / 2, 0.0)
    p.line((xc, 0, zc - R), (xc, 0, 0.0))
    return p


def opblaasbuis(mb, pad, rad, kleur, segs=16, stap=0.2, paneel=1.05):
    """Opgeblazen buis langs het pad. rad(s, p) → (diepte, in-vlak, ex).
    Om de ~paneel meter zit een naad: daar knijpt de buis iets in en is de
    stof donkerder; daartussen bolt het doek licht op. kleur(s, cx, cy) → hex,
    met cx = -1 voorkant (-Y) .. +1 achterkant en cy = -1 binnenkant .. +1
    buitenkant. Geeft de ringen terug (voor bollen en touwbevestiging)."""
    L = pad.length
    n_pan = max(1, round(L / paneel))
    Lp = L / n_pan
    per = max(4, round(Lp / stap))
    # ringposities: gelijkmatig, plus vlak na elke naad een extra ring zodat
    # de naad een smalle donkere lijn wordt
    s_list = []
    for k in range(n_pan):
        s_list.append((k * Lp, True))
        s_list.append((k * Lp + 0.035, False))
        s_list += [(k * Lp + Lp * i / per, False) for i in range(1, per)]
    s_list.append((L, True))
    u = Vector((0, 1, 0))
    rings = []
    for s, is_naad in s_list:
        p, d = pad.at(s)
        w = d.cross(u).normalized()
        ru, rw, ex = rad(s, p)
        f = 1.0 - 0.045 * math.cos(math.pi * s / Lp) ** 8      # naad = insnoering
        f *= 1.0 + 0.012 * math.sin(2 * math.pi * s / Lp + 0.7)  # ongelijk opgeblazen
        ru, rw = ru * f, rw * f
        vs, cs = [], []
        for j in range(segs):
            a = 2 * math.pi * j / segs + math.pi / segs
            ca, sa = math.cos(a), math.sin(a)
            cx = math.copysign(abs(ca) ** (2 / ex), ca)
            cy = math.copysign(abs(sa) ** (2 / ex), sa)
            vs.append(mb.v(p + u * (ru * cx) + w * (rw * cy)))
            cs.append((cx, cy))
        rings.append({'s': s, 'p': p, 'd': d, 'u': u, 'w': w, 'ru': ru, 'rw': rw, 'ex': ex,
                      'v': vs, 'c': cs, 'naad': is_naad})
    for a, b in zip(rings, rings[1:]):
        naad = a['naad'] and b['s'] - a['s'] < 0.05
        sm = (a['s'] + b['s']) / 2
        for j in range(segs):
            k = (j + 1) % segs
            cx = (a['c'][j][0] + a['c'][k][0]) / 2
            cy = (a['c'][j][1] + a['c'][k][1]) / 2
            c = kleur(sm, cx, cy)
            if naad:
                c = shade(c, 0.74)
            mb.face((a['v'][j], a['v'][k], b['v'][k], b['v'][j]), c, 'nylon', True)
    for r, rev in ((rings[0], True), (rings[-1], False)):
        vs = r['v'][::-1] if rev else r['v']
        mb.face(vs, kleur(r['s'], 0, 0), 'nylon')
    return rings


def oppervlak(r, a):
    """Punt en normaal op een buisring onder hoek a."""
    ca, sa = math.cos(a), math.sin(a)
    ex = r['ex']
    cx = math.copysign(abs(ca) ** (2 / ex), ca)
    cy = math.copysign(abs(sa) ** (2 / ex), sa)
    p = r['p'] + r['u'] * (r['ru'] * cx) + r['w'] * (r['rw'] * cy)
    n = (r['u'] * (cx / r['ru']) + r['w'] * (cy / r['rw'])).normalized()
    return p, n, cx, cy


def schijf(mb, p, n, t, r, c, k='nylon', n_seg=8):
    """Plat rondje (bol op het doek) net boven het oppervlak."""
    t = (t - n * t.dot(n)).normalized()
    b = n.cross(t)
    p = p + n * 0.012
    mb.face([mb.v(p + (t * math.cos(2 * math.pi * i / n_seg) + b * math.sin(2 * math.pi * i / n_seg)) * r)
             for i in range(n_seg)], c, k)


def touw(mb, a, b, c=0xe8e4d8, sag=0.05):
    """Scheerlijn met een klein beetje doorhang."""
    a, b = Vector(a), Vector(b)
    pts = [a.lerp(b, t) - Vector((0, 0, sag * 4 * t * (1 - t))) for t in (0, 0.33, 0.66, 1)]
    tube(mb, pts, 0.011, c, 'mat', segs=3, caps=(False, False), smooth=True)


def haring(mb, p, c=0x9aa0a6):
    x, y, z = p
    cyl(mb, (x, y, -0.15), (x, y, 0.07), 0.012, c=c, k='metal', segs=4)
    cyl(mb, (x - 0.04, y, 0.07), (x + 0.04, y, 0.07), 0.01, c=c, k='metal', segs=4)


def zandzak(mb, p, c=0x6b6152):
    sphere(mb, p, (0.28, 0.2, 0.11), c, 'mat', segs=8, rings=5)


def opblaasboog(naam, kleur, accent=None, bollen=None):
    """Klassieke opblaasboog: dikke poten + ligger als één opgeblazen buis.
    kleur = hoofdkleur, accent(cx, cy) → hex of None, bollen = kleur van de
    stippen (of None)."""
    mb = MB(naam)
    XC, ZC, R = 5.1, 5.75, 0.9            # poot-as, ligger-as, bochtstraal (middellijn)
    pad = boog_pad(XC, ZC, R)
    L = pad.length
    leg_len = ZC - R

    def rad(s, p):
        # poten rond (0,62 × 0,62), ligger hoger en platter van voren (0,6 × 0,75)
        if s < leg_len:
            t = 0.0
        elif s > L - leg_len:
            t = 0.0
        else:
            q = min(s - leg_len, L - leg_len - s)
            t = min(1.0, q / (R * math.pi / 2))
        t = t * t * (3 - 2 * t)
        ru = 0.62 + (0.60 - 0.62) * t
        rw = 0.62 + (0.75 - 0.62) * t
        ex = 2.0 + 0.7 * t
        foot = 1.0 + 0.13 * max(0.0, 1.0 - p.z / 0.7) ** 2   # uitgezakte voet
        return ru * foot, rw * foot, ex

    def kl(s, cx, cy):
        if accent is not None:
            a = accent(cx, cy)
            if a is not None:
                return a
        return kleur

    rings = opblaasbuis(mb, pad, rad, kl)

    # bollen (bolletjestrui): rijen om de andere ring, verspringend
    if bollen is not None:
        gewoon = [r for r in rings if not r['naad'] and r['p'].z > 0.4]
        for i, r in enumerate(gewoon[::2]):
            for k in range(7):
                a = 2 * math.pi * (k + 0.5 * (i % 2)) / 7 + 0.2
                p, n, cx, cy = oppervlak(r, a)
                # achter het spandoekpaneel niet zichtbaar
                if cx < -0.3 and abs(p.x) < 4.4 and abs(p.z - ZC) < 0.7:
                    continue
                schijf(mb, p, n, r['d'], 0.15, bollen, n_seg=10)

    # spandoekpaneel (klittenband-doek) op de voorkant van de ligger
    bw, bh = 8.5, 1.2
    yf = -0.60 - 0.035
    pc = shade(kleur, 0.9) if bollen is None else 0xf4f4f2
    cbox(mb, (0, yf + 0.0125, ZC), (bw + 0.12, 0.025, bh + 0.12), pc, 'satin')
    # klittenbandrand (iets donkerder) boven en onder
    for z in (ZC + bh / 2 + 0.045, ZC - bh / 2 - 0.045):
        cbox(mb, (0, yf + 0.008, z), (bw + 0.12, 0.018, 0.035), shade(pc, 0.6), 'mat')

    # voet: donkere PVC-mof met D-ringen + zandzakken
    for sx in (-1, 1):
        x = sx * XC
        lathe(mb, [(0.0, 0.0), (0.80, 0.0), (0.80, 0.22), (0.76, 0.26), (0.0, 0.26)], 0x26282c, 'satin',
              segs=18, center=(x, 0, 0))
        for a in (0.6, 2.5, 3.8, 5.6):
            p = Vector((x + math.cos(a) * 0.82, math.sin(a) * 0.82, 0.12))
            cyl(mb, p - Vector((0, 0, 0.05)), p + Vector((0, 0, 0.05)), 0.03, c=0x8c9096, k='metal', segs=4)
        zandzak(mb, (x + sx * 0.95, -0.55, 0.1))
        zandzak(mb, (x + sx * 0.95, 0.55, 0.1))
        zandzak(mb, (x, -1.0, 0.1))

    # scheerlijnen naar haringen (alleen buiten de rijbaan)
    def bevestig(p):
        cbox(mb, p, (0.1, 0.1, 0.06), 0x2a2a2a, 'mat')
        return p
    lijnen = []
    for sx in (-1, 1):
        x = sx * XC
        top = bevestig((x + sx * 0.66, 0, 4.1))
        lijnen += [(top, (x + sx * 2.6, 0, 0.0))]
        for sy in (-1, 1):
            a = bevestig((x + sx * 0.3, sy * 0.58, 3.6))
            lijnen.append((a, (x + sx * 1.3, sy * 2.6, 0.0)))
        hoek = bevestig((sx * (XC + 0.35), 0, ZC + 0.55))
        lijnen.append((hoek, (x + sx * 3.4, 0, 0.0)))
    for a, b in lijnen:
        touw(mb, a, b)
        haring(mb, b)

    # ventilator aan de voet van de rechterpoot, met aanvoerslurf
    bx, by = XC + 1.25, 0.55
    cbox(mb, (bx, by, 0.24), (0.42, 0.36, 0.42), 0x30343a, 'satin', top=0x3a3f46)
    cyl(mb, (bx + 0.21, by, 0.26), (bx + 0.235, by, 0.26), 0.15, c=0x15171a, k='mat', segs=12)  # rooster
    for zz in (0.18, 0.26, 0.34):
        cyl(mb, (bx + 0.24, by - 0.14, zz), (bx + 0.24, by + 0.14, zz), 0.006, c=0x6a6e74, k='metal', segs=3)
    tube(mb, [(bx - 0.1, by - 0.12, 0.47), (bx, by - 0.12, 0.55), (bx + 0.1, by - 0.12, 0.47)], 0.015,
         0x1a1a1a, 'satin', segs=4)                      # handgreep
    tube(mb, [(bx - 0.2, by, 0.28), (bx - 0.42, by - 0.05, 0.36), (XC + 0.6, by - 0.15, 0.55)],
         [0.15, 0.17, 0.16], kleur, 'nylon', segs=10, caps=(False, False))   # aanvoerslurf
    tube(mb, [(bx + 0.1, by + 0.18, 0.1), (bx + 0.3, by + 0.6, 0.015), (bx + 1.4, by + 2.2, 0.015),
              (bx + 2.2, by + 3.6, 0.015)], 0.01, 0x111111, 'satin', segs=3, caps=(False, False))  # stroomkabel

    o = mb.to_object(COLL)
    o['banner'] = [0.0, round(ZC, 3), round(-yf, 3)]
    o['bannerSize'] = [bw, bh]
    return o


# ------------------------------------------------------------------ truss

ALU = 0xc9cdd2
ALU_D = 0xa9aeb4


def truss(mb, p0, p1, e1, e2, w, d, bay, rc, rd, rung_every=1):
    """Vierkant/rechthoekig vakwerk van p0 naar p1. e1/e2 = eenheidsvectoren
    van de doorsnede (breedte w langs e1, diepte d langs e2). Vier hoofdbuizen
    (straal rc), per vlak een zigzag van diagonalen (straal rd) en dwarsregels
    aan de uiteinden en om de rung_every vakken."""
    p0, p1, e1, e2 = Vector(p0), Vector(p1), Vector(e1), Vector(e2)
    L = (p1 - p0).length
    ax = (p1 - p0).normalized()
    n = max(1, round(L / bay))
    hoeken = [e1 * (-w / 2) + e2 * (-d / 2), e1 * (w / 2) + e2 * (-d / 2),
              e1 * (w / 2) + e2 * (d / 2), e1 * (-w / 2) + e2 * (d / 2)]
    for h in hoeken:
        cyl(mb, p0 + h, p1 + h, rc, c=ALU, k='metal', segs=6)

    def P(i, h):
        return p0 + ax * (L * i / n) + h
    for f in range(4):
        a, b = hoeken[f], hoeken[(f + 1) % 4]
        for i in range(n):
            # zigzag: om en om van a naar b
            s0, s1 = (a, b) if (i + f) % 2 == 0 else (b, a)
            cyl(mb, P(i, s0), P(i + 1, s1), rd, c=ALU, k='metal', segs=4, caps=(False, False))
        for i in range(0, n + 1):
            if i in (0, n) or (rung_every and i % rung_every == 0):
                cyl(mb, P(i, a), P(i, b), rd, c=ALU, k='metal', segs=4, caps=(False, False))


def dambord(mb, cx, y, z0, w, h, nx, ny, achter=False):
    """Klein geblokt paneel (finishdambord) op een torenvlak."""
    dx, dz = w / nx, h / ny
    # wit kader
    if not achter:
        quad(mb, (cx - w / 2 - 0.02, y + 0.002, z0 - 0.02), (cx + w / 2 + 0.02, y + 0.002, z0 - 0.02),
             (cx + w / 2 + 0.02, y + 0.002, z0 + h + 0.02), (cx - w / 2 - 0.02, y + 0.002, z0 + h + 0.02),
             0xf2f2f0, 'satin', both=False)
    else:
        quad(mb, (cx + w / 2 + 0.02, y - 0.002, z0 - 0.02), (cx - w / 2 - 0.02, y - 0.002, z0 - 0.02),
             (cx - w / 2 - 0.02, y - 0.002, z0 + h + 0.02), (cx + w / 2 + 0.02, y - 0.002, z0 + h + 0.02),
             0xf2f2f0, 'satin', both=False)
    for i in range(nx):
        for j in range(ny):
            c = 0x111111 if (i + j) % 2 == 0 else 0xf2f2f0
            x0, x1 = cx - w / 2 + i * dx, cx - w / 2 + (i + 1) * dx
            z1, z2 = z0 + j * dz, z0 + (j + 1) * dz
            if not achter:
                quad(mb, (x0, y, z1), (x1, y, z1), (x1, y, z2), (x0, y, z2), c, 'satin', both=False)
            else:
                quad(mb, (x1, y, z1), (x0, y, z1), (x0, y, z2), (x1, y, z2), c, 'satin', both=False)


def portaal(naam, finish):
    """Aluminium truss-portaal: twee vierkante torens, een liggende truss
    erover, spandoekpaneel eronder. finish=True: zwaarder, met finishcamera,
    luidsprekers en dambordjes; anders de lichtere startversie."""
    mb = MB(naam)
    if finish:
        T, XT, bay, rc, rd = 0.40, 5.0, 0.5, 0.025, 0.011
        bw, bh, zb0 = 9.0, 1.6, 4.92            # spandoek: breedte, hoogte, onderkant
        hb = 0.50                                 # hoogte liggende truss
    else:
        T, XT, bay, rc, rd = 0.30, 4.85, 0.42, 0.02, 0.009
        bw, bh, zb0 = 9.0, 1.3, 4.92
        hb = 0.36
    ZBC = zb0 + bh / 2
    zt0 = zb0 + bh + 0.09                         # onderkant liggende truss
    zt1 = zt0 + hb
    X, Y, Z = Vector((1, 0, 0)), Vector((0, 1, 0)), Vector((0, 0, 1))

    for sx in (-1, 1):
        x = sx * XT
        # voetplaat + verbindingsblok
        cbox(mb, (x, 0, 0.012), (T + 0.4, T + 0.4, 0.024), 0x7d8288, 'metal')
        for qx in (-1, 1):
            for qy in (-1, 1):
                cyl(mb, (x + qx * (T / 2 + 0.13), qy * (T / 2 + 0.13), 0.024),
                    (x + qx * (T / 2 + 0.13), qy * (T / 2 + 0.13), 0.05), 0.02, c=0x555a60, k='metal', segs=6)
        cbox(mb, (x, 0, 0.09), (T + 0.05, T + 0.05, 0.13), ALU_D, 'metal')
        # toren
        truss(mb, (x, 0, 0.155), (x, 0, zt0 - 0.03), X, Y, T, T, bay, rc, rd, rung_every=2)
        # hoekblok bovenop
        cbox(mb, (x, 0, (zt0 + zt1) / 2), (T + 0.06, T + 0.06, zt1 - zt0 + 0.06), ALU_D, 'metal')
        # ballast: twee betonblokken met spanband
        for qy in (-1, 1):
            cbox(mb, (x + sx * (T / 2 + 0.55), qy * 0.45, 0.2), (0.7, 0.5, 0.4), 0x9a9890, 'mat', top=0xa8a69e)
        cbox(mb, (x + sx * (T / 2 + 0.55), 0, 0.41), (0.06, 1.42, 0.02), 0xd9a400, 'mat')
        # kabelgoot langs de toren
        cyl(mb, (x + sx * (T / 2 + 0.04), T / 2, 0.05), (x + sx * (T / 2 + 0.04), T / 2, zt0 - 0.1), 0.025,
            c=0x1b1b1b, k='satin', segs=5)
        if finish:
            for yy, ach in ((-T / 2 - 0.035, False), (T / 2 + 0.035, True)):
                dambord(mb, x, yy, 2.1, T + 0.02, 1.15, 4, 10, achter=ach)
                # montagestrips
                cbox(mb, (x, yy * 0.93, 2.1 + 0.575), (T + 0.06, 0.03, 1.21), 0x222222, 'mat')

    # liggende truss (tussen de hoekblokken)
    truss(mb, (-XT + T / 2 + 0.03, 0, (zt0 + zt1) / 2), (XT - T / 2 - 0.03, 0, (zt0 + zt1) / 2), Y, Z, T, hb, bay,
          rc, rd, rung_every=2)

    # spandoekpaneel: aluminium frame met strak gespannen doek
    yf = -max(T, hb) / 2 - 0.05 if not finish else -T / 2 - 0.05
    pw, ph = bw + 0.14, bh + 0.14
    cbox(mb, (0, yf + 0.015, ZBC), (pw, 0.03, ph), 0xeeeeea, 'satin')
    for z in (ZBC - ph / 2, ZBC + ph / 2):
        cyl(mb, (-pw / 2, yf + 0.03, z), (pw / 2, yf + 0.03, z), 0.022, c=ALU, k='metal', segs=6)
    for xx in (-pw / 2, pw / 2):
        cyl(mb, (xx, yf + 0.03, ZBC - ph / 2), (xx, yf + 0.03, ZBC + ph / 2), 0.022, c=ALU, k='metal', segs=6)
    # ophanging aan de truss + koppeling aan de torens
    for xx in np.linspace(-bw / 2 + 0.3, bw / 2 - 0.3, 6):
        cbox(mb, (xx, yf + 0.04, ZBC + ph / 2 + 0.06), (0.05, 0.02, zt0 - (ZBC + ph / 2) + 0.12), 0x222222, 'mat')
    for sx in (-1, 1):
        for z in (ZBC - ph / 2 + 0.1, ZBC + ph / 2 - 0.1):
            cyl(mb, (sx * pw / 2, yf + 0.03, z), (sx * (XT - T / 2), yf + 0.03, z), 0.018, c=ALU_D, k='metal',
                segs=4)

    if finish:
        zt = zt1 + rc
        # finishcamera (fotofinish) op de truss rechts, kijkt schuin omlaag langs de lijn
        cx = 3.6
        cbox(mb, (cx, 0, zt + 0.04), (0.3, 0.3, 0.06), 0x3a3d42, 'metal')
        cyl(mb, (cx, 0, zt + 0.07), (cx, 0, zt + 0.32), 0.03, c=0x3a3d42, k='metal', segs=6)
        mb.at((cx, 0, zt + 0.48), ry=-25)
        cbox(mb, (0, 0, 0), (0.46, 0.26, 0.26), 0xe8e8e6, 'satin')            # behuizing
        cbox(mb, (-0.02, 0, 0.16), (0.56, 0.32, 0.02), 0xd8d8d6, 'satin')      # zonnekap
        cyl(mb, (-0.23, 0, 0), (-0.36, 0, 0), 0.075, c=0x15171a, k='satin', segs=10)  # objectief
        cyl(mb, (-0.36, 0, 0), (-0.365, 0, 0), 0.06, c=0x30455a, k='glass', segs=10)
        cbox(mb, (0.235, 0, 0.05), (0.01, 0.08, 0.04), 0x1a8a2a, 'glow')       # status-led
        mb.pop()
        # bekabeling langs de truss
        tube(mb, [(cx, T / 2 - 0.02, zt + 0.3), (cx + 0.4, T / 2 + 0.02, zt), (XT - 0.2, T / 2 + 0.02, zt)], 0.012,
             0x111111, 'satin', segs=4, caps=(False, False))
        # twee luidsprekers op beugels, naar voren en iets omlaag gericht
        for sx in (-1, 1):
            lx = sx * 2.6
            cyl(mb, (lx, 0, zt), (lx, 0, zt + 0.22), 0.03, c=0x2a2a2a, k='metal', segs=6)
            mb.at((lx, -0.02, zt + 0.55), rx=12, rz=-sx * 8)
            extrude(mb, [(-0.24, -0.33), (0.24, -0.33), (0.24, 0.33), (-0.24, 0.33)], -0.18, 0.2, 0x1c1c1e,
                    'satin')
            cbox(mb, (0, -0.185, 0), (0.42, 0.01, 0.58), 0x2d2f33, 'mat')      # grill
            for zz in (-0.15, 0.13):
                cyl(mb, (0, -0.19, zz), (0, -0.195, zz), 0.1 if zz < 0 else 0.06, c=0x101010, k='satin', segs=10)
            tube(mb, [(-0.26, 0, -0.33), (-0.26, 0, -0.1), (0.26, 0, -0.1), (0.26, 0, -0.33)], 0.012,
                 0x2a2a2a, 'metal', segs=4)                                    # beugel
            mb.pop()
    else:
        # start: klein klokkastje op de linkertoren (zonder tekst)
        x = -XT
        cbox(mb, (x, -T / 2 - 0.08, 3.0), (0.5, 0.12, 0.3), 0x1a1a1c, 'satin')
        cbox(mb, (x, -T / 2 - 0.141, 3.0), (0.42, 0.004, 0.2), 0x220606, 'glass')

    o = mb.to_object(COLL)
    o['banner'] = [0.0, round(ZBC, 3), round(-yf, 3)]
    o['bannerSize'] = [bw, bh]
    return o


# ------------------------------------------------------------------ main

def extents(o):
    xs = [v.co for v in o.data.vertices]
    return [(min(c[i] for c in xs), max(c[i] for c in xs)) for i in range(3)]


def doorgang(o):
    """Aantal vertices in de vrije doorgang (moet 0 zijn)."""
    return sum(1 for v in o.data.vertices if abs(v.co.x) < CLEAR_X and v.co.z < CLEAR_Z)


def parse_args():
    argv = sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else []
    opts = {'render': None, 'only': None, 'export': True}
    i = 0
    while i < len(argv):
        if argv[i] == '--render':
            nxt = argv[i + 1] if i + 1 < len(argv) and not argv[i + 1].startswith('--') else None
            opts['render'] = nxt or os.path.join(tempfile.gettempdir(), 'bogen')
            i += 1 if nxt is None else 2
            continue
        if argv[i] == '--only':
            opts['only'] = argv[i + 1].split(',')
            i += 2
            continue
        if argv[i] == '--no-export':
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
    for p in paths:
        os.remove(p)


def preview_grounds(coll):
    g = MB('PrevGrass')
    box(g, (-60, -80, -0.05), (60, 80, -0.002), 0x6e9a4a)
    road = MB('PrevRoad')
    box(road, (-3.5, -80, -0.04), (3.5, 80, 0.0), 0x55575c)
    for y in range(-80, 80, 6):
        box(road, (-0.06, y, 0.0), (0.06, y + 3, 0.004), 0xe8e8e8)
    return g.to_object(coll), road.to_object(coll)


BOUWERS = {
    'A_opblaas_rood': lambda: opblaasboog('A_opblaas_rood', 0xc8102e),
    # geel met een groene band langs de binnenrand van de boog
    'A_opblaas_geel': lambda: opblaasboog('A_opblaas_geel', 0xf3cc0c,
                                          accent=lambda cx, cy: 0x1f8a3c if cy < -0.55 else None),
    'A_opblaas_bolletjes': lambda: opblaasboog('A_opblaas_bolletjes', 0xf4f4f2, bollen=0xd41f26),
    'A_finish': lambda: portaal('A_finish', True),
    'A_start': lambda: portaal('A_start', False),
}


def main():
    global COLL
    opts = parse_args()
    COLL = reset()
    roots = []
    for name, f in BOUWERS.items():
        if opts['only'] and name not in opts['only']:
            continue
        roots.append(f())
    for o in roots:
        (x0, x1), (y0, y1), (z0, z1) = extents(o)
        print(f'{o.name:20s} x {x0:6.2f}..{x1:5.2f}  y {y0:6.2f}..{y1:5.2f}  z {z0:5.2f}..{z1:5.2f}  '
              f'{stats([o]):5d} tris  doorgang {doorgang(o)}  banner {list(o["banner"])} '
              f'size {list(o["bannerSize"])}')
    if opts['export']:
        size = export_glb(roots, OUT_PATH)
        print(f'GLB: {OUT_PATH} ({size / 1024:.0f} kB)')
    if opts['render']:
        os.makedirs(opts['render'], exist_ok=True)
        for m in bpy.data.materials:
            m.use_backface_culling = True
        preview_grounds(COLL)
        for o in roots:
            for p in roots:
                p.hide_render = p is not o
            views = [((0, -15, 1.5), (0, 0, 3.6), 24), ((0, -40, 1.5), (0, 0, 3.2), 50),
                     ((9.5, -8.5, 2.2), (3.5, 0, 3.0), 28)]
            parts = []
            for k, (loc, tgt, lens) in enumerate(views):
                p = os.path.join(opts['render'], f'_{o.name}_{k}.png')
                render(p, loc=loc, target=tgt, lens=lens, res=(800, 560), sun=(55, 10, 145))
                parts.append(p)
            combine(parts, os.path.join(opts['render'], f'{o.name}.png'))


main()
