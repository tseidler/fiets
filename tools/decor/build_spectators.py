"""Bouwt het publiek langs de weg en exporteert public/models/decor/spectators.glb.

Draaien (Blender 4.2+):
    blender -b -P tools/decor/build_spectators.py                 (export)
    blender -b -P tools/decor/build_spectators.py -- --render     (+ previews)
    blender -b -P tools/decor/build_spectators.py -- --render S03_duivel

Elke toeschouwer is één romp-object (naam S##_...) met twee kinderen
<naam>_ArmL en <naam>_ArmR. Een arm heeft zijn oorsprong in het
schoudergewricht en draagt zijn rekwisiet (vlag, telefoon, drietand) zelf mee,
zodat src/world.js de armen kan laten zwaaien door ze om de kijkas (x) te
draaien. Spelassen: de toeschouwer kijkt naar +x (de weg), linkerhand op -z.

Custom props (glTF extras → userData):
  romp: kid (bool), sign [x, y, z] = ankerpunt voor een kartonnen bord
  arm:  wave = zwaai-amplitude (rad), hand = polspositie t.o.v. de schouder,
        free = hand is vrij en omhoog (geschikt voor een rookfakkel)
"""
import math
import os
import random
import sys

import bpy
from mathutils import Matrix, Vector

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from lib import (MB, OUT_DIR, box, cbox, cyl, export_glb, extrude, lathe, mix, render, reset,  # noqa: E402
                 shade, sphere, stats, tube, blob, ground)

PREV_DIR = '/private/tmp/claude-501/s/656368451381/scratchpad/spectators'

SKIN = [0xf1c9a5, 0xe0ac69, 0xc68642, 0x8d5524, 0xf3d2b8, 0x6b4226]
TAN = 0xd99a68

# Basismaten van een volwassene (Blender-coördinaten, +X = gezicht).
SHOULDER = Vector((-0.01, 0.195, 1.42))
NECK = Vector((0.0, 0.0, 1.50))
HEAD_C = Vector((0.005, 0.0, 1.655))
HEAD_R = (0.098, 0.083, 0.115)


def game(v):
    """Blender (x, y, z) → spelcoördinaten (x, z, -y), afgerond."""
    return [round(v[0], 4), round(v[2], 4), round(-v[1], 4)]


def look(d):
    """Rotatiematrix (4x4) die lokale +Z langs richting d legt."""
    return d.normalized().to_track_quat('Z', 'X').to_matrix().to_4x4()


def ellip_along(mb, center, d, rl, rw, rd, c, k='mat', segs=8, rings=5):
    """Ellipsoïde met lange as rl langs richting d (handen, voeten)."""
    mb.push(Matrix.Translation(Vector(center)) @ look(d))
    sphere(mb, (0, 0, 0), (rw, rd, rl), c, k, segs, rings)
    mb.pop()


# ------------------------------------------------------------------ romp

class Look:
    """Uiterlijk van één toeschouwer (alle kleuren hex)."""

    def __init__(self, **kw):
        self.skin = 0xe0ac69
        self.top = 0xffffff          # shirtkleur
        self.top2 = None             # tweede kleur (strepen/band/zijpanelen)
        self.pattern = None          # 'hstripes' | 'vstripes' | 'band' | 'polka' | 'side' | 'devil'
        self.top_kind = 'tee'        # 'tee' | 'tank' | 'none' | 'long' | 'jersey' | 'dress'
        self.bottom = 0x3a3f47       # broek
        self.bottom_kind = 'shorts'  # 'shorts' | 'trousers' | 'bib' | 'skirt' | 'tights'
        self.legs = None             # kleur benen (panty/kousen), anders huid
        self.socks = 0xf2f2f2
        self.shoes = 0x2a2c31
        self.hair = 0x3a2716
        self.hair_kind = 'short'     # 'short' | 'long' | 'bald' | 'none'
        self.hat = None              # 'cap' | 'capback' | 'bucket' | 'sunhat' | 'helmet' | 'flatcap' | 'devil' | 'wig' | 'bandana'
        self.hat_c = 0xffffff
        self.hat_c2 = None
        self.shades = False
        self.belly = False
        self.female = False
        self.beard = None
        self.mouth = 'open'          # 'open' | 'shout' | 'smile'
        self.backpack = None
        self.__dict__.update(kw)


def torso_profile(lk):
    """[(straal, z)] van kruis tot hals; diepte (X) wordt in lathe geschaald."""
    if lk.female:
        return [(0.0, 0.84), (0.13, 0.845), (0.175, 0.93), (0.16, 1.02), (0.135, 1.1),
                (0.15, 1.22), (0.155, 1.31), (0.15, 1.39), (0.11, 1.46), (0.055, 1.5)]
    return [(0.0, 0.84), (0.13, 0.845), (0.165, 0.93), (0.158, 1.03), (0.152, 1.12),
            (0.168, 1.24), (0.178, 1.33), (0.17, 1.41), (0.12, 1.47), (0.058, 1.505)]


def torso_r(prof, z):
    for (r0, z0), (r1, z1) in zip(prof, prof[1:]):
        if z0 <= z <= z1:
            t = (z - z0) / max(z1 - z0, 1e-6)
            return r0 + (r1 - r0) * t
    return prof[-1][0]


DEPTH = 0.68  # torso-diepte t.o.v. breedte


def top_color(lk, p):
    """Kleur van de romp op punt p (Blender, lokale lichaamsmaat)."""
    z = p.z
    ang = math.atan2(p.y, p.x)  # 0 = voorkant
    waist = 0.97 if lk.bottom_kind != 'bib' else 1.0
    if lk.top_kind == 'dress':
        waist = 0.0
    if z < waist:
        return lk.bottom
    if lk.top_kind == 'none':
        # bib-short bandjes over de blote romp?
        return lk.skin
    if lk.top_kind == 'tank' and z > 1.37 and not (0.05 < abs(p.y) < 0.125):
        return lk.skin  # hemd: blote schouders, alleen twee bandjes
    c = lk.top
    if lk.pattern == 'hstripes' and lk.top2 is not None:
        c = lk.top if int((z - waist) / 0.07) % 2 == 0 else lk.top2
    elif lk.pattern == 'vstripes' and lk.top2 is not None:
        c = lk.top if int((ang + math.pi) / (2 * math.pi) * 28) % 2 == 0 else lk.top2
    elif lk.pattern == 'band' and lk.top2 is not None and 1.18 < z < 1.3:
        c = lk.top2
    elif lk.pattern == 'side' and lk.top2 is not None and abs(abs(ang) - math.pi / 2) < 0.45:
        c = lk.top2
    elif lk.pattern == 'devil':
        c = lk.top
        if z > 1.3 and abs(ang) < 0.9:
            c = lk.top2  # rode puntkraag op de borst
    if lk.top_kind == 'jersey' and z > 1.42 and abs(ang) < 0.4:
        c = lk.top2 or shade(lk.top, 0.6)  # kraagje
    return c


def build_body(mb, lk):
    prof = torso_profile(lk)
    # --- benen
    leg_c = lk.legs if lk.legs is not None else lk.skin
    if lk.bottom_kind == 'trousers':
        low = 0.1
    elif lk.bottom_kind == 'bib':
        low = 0.62
    elif lk.bottom_kind == 'tights':
        low = 0.0
    else:
        low = 0.6
    for s in (1, -1):
        y0, y1 = 0.09 * s, 0.115 * s
        pts = [(0.0, y0, 0.93), (0.012, y0 * 0.98 + y1 * 0.02, 0.74), (0.025, (y0 + y1) / 2, 0.5),
               (-0.005, y1 * 0.95, 0.3), (-0.005, y1, 0.1)]
        radii = [0.082, 0.068, 0.05, 0.054, 0.034]
        if lk.bottom_kind == 'trousers':
            radii = [0.085, 0.072, 0.06, 0.058, 0.05]

        def leg_col(p, low=low):
            if p.z > low:
                return lk.bottom
            if p.z < 0.16 and lk.socks is not None:
                return lk.socks
            return leg_c
        tube(mb, pts, radii, leg_col, 'mat', segs=8)
        # schoen: ellipsoïde met donkere zool
        shoe = lk.shoes
        mb.push(Matrix.Translation(Vector((0.045, y1 * 1.05, 0.045))))
        sphere(mb, (0, 0, 0), (0.125, 0.05, 0.05),
               lambda p, shoe=shoe: 0x1d1e22 if p.z < 0.012 else shoe, 'satin', 8, 5)
        mb.pop()
    # --- romp (lathe met elliptische doorsnede)
    lathe(mb, prof, lambda p: top_color(lk, p), 'mat', segs=14, smooth=True, sx=DEPTH)
    if lk.top_kind == 'dress':
        # rok: kegel van taille tot net boven de knie
        lathe(mb, [(0.15, 1.0), (0.2, 0.85), (0.27, 0.58), (0.0, 0.58)], lk.top, 'mat', segs=14,
              smooth=True, sx=0.85, close=False)
    if lk.bottom_kind == 'skirt':
        lathe(mb, [(0.165, 0.98), (0.21, 0.82), (0.25, 0.62), (0.0, 0.62)], lk.bottom, 'mat', segs=14,
              smooth=True, sx=0.85, close=False)
    if lk.bottom_kind == 'bib':
        # bretels over een (blote) romp of jersey: twee banden
        for s in (1, -1):
            for x in (0.1, -0.1):
                pass
    if lk.belly:
        sphere(mb, (0.035, 0, 1.1), (0.125, 0.152, 0.175), lambda p: top_color(lk, p), 'mat', 12, 7)
    if lk.female and lk.top_kind != 'none':
        for s in (1, -1):
            sphere(mb, (0.075, 0.065 * s, 1.27), (0.06, 0.065, 0.06), lambda p: top_color(lk, p), 'mat', 8, 5)
    if lk.backpack is not None:
        cbox(mb, (-0.16, 0, 1.22), (0.12, 0.26, 0.36), lk.backpack, 'mat')
        for s in (1, -1):
            cbox(mb, (0.02, 0.1 * s, 1.33), (0.27, 0.03, 0.03), shade(lk.backpack, 0.7), 'mat')
    # --- hals en hoofd
    cyl(mb, NECK + Vector((-0.012, 0, -0.03)), NECK + Vector((0.0, 0, 0.09)), 0.046, 0.042, lk.skin, 'mat', segs=8)
    build_head(mb, lk)


def build_head(mb, lk):
    hc = HEAD_C
    rx, ry, rz = HEAD_R
    sphere(mb, hc, (rx, ry, rz), lk.skin, 'mat', 12, 8)
    # gezicht
    fx = hc.x + rx * 0.93
    sphere(mb, (fx + 0.008, 0, hc.z - 0.005), (0.022, 0.014, 0.024), shade(lk.skin, 0.95), 'mat', 6, 4)  # neus
    for s in (1, -1):
        sphere(mb, (hc.x, ry * s, hc.z), (0.018, 0.012, 0.028), shade(lk.skin, 0.92), 'mat', 6, 4)  # oor
        if not lk.shades:
            sphere(mb, (fx - 0.012, 0.032 * s, hc.z + 0.022), (0.008, 0.012, 0.009), 0x1c1a18, 'gloss', 6, 3)
    if lk.shades:
        # sportbril: doorlopende glazen + witte of zwarte montuurrand
        pts = [(fx - 0.035, 0.088, hc.z + 0.022), (fx - 0.003, 0.05, hc.z + 0.024), (fx + 0.006, 0.0, hc.z + 0.025),
               (fx - 0.003, -0.05, hc.z + 0.024), (fx - 0.035, -0.088, hc.z + 0.022)]
        tube(mb, pts, 0.017, 0x23262d, 'glass', segs=6, ry=0.01)
    mouth = {'open': (0.012, 0.024, 0.016), 'shout': (0.016, 0.026, 0.026), 'smile': (0.008, 0.026, 0.007)}[lk.mouth]
    sphere(mb, (fx - 0.006, 0, hc.z - 0.058), mouth, 0x5a1d1d, 'mat', 6, 4)
    if lk.beard is not None:
        blob(mb, (hc.x + 0.045, 0, hc.z - 0.1), 0.058, lk.beard, 'mat', subdiv=2, amp=0.2, freq=3.0, seed=3, squash=1.15)
    # haar
    if lk.hair_kind in ('short', 'long') and lk.hat not in ('wig', 'devil', 'helmet'):
        cap_dome(mb, hc + Vector((-0.008, 0, 0.004)), (rx + 0.008, ry + 0.009, rz + 0.008), lk.hair, tilt=-28, deg=100)
        if lk.hair_kind == 'long':
            sphere(mb, (hc.x - 0.06, 0, hc.z - 0.08), (0.06, 0.09, 0.13), lk.hair, 'mat', 8, 5)
    build_hat(mb, lk)


def cap_dome(mb, c, r, col, tilt=-20.0, deg=90.0, k='mat', segs=12, rings=5):
    """Halve (of gedeeltelijke) ellipsoïde: haar, petkapje, helm.
    deg = tot hoeveel graden vanaf de top; tilt kantelt rond Y (neg = voorkant omhoog)."""
    prof = []
    for i in range(rings + 1):
        a = math.radians(deg) * i / rings
        prof.append((math.sin(a), math.cos(a)))
    prof = prof[::-1]  # van rand naar top (lathe bouwt van onder naar boven)
    mb.push(Matrix.Translation(Vector(c)) @ Matrix.Rotation(math.radians(tilt), 4, 'Y'))
    lathe(mb, [(p[0], p[1] * r[2]) for p in prof], col, k, segs, True, close=True, sx=r[0], sy=r[1])
    mb.pop()


def visor(mb, x0, z, w, length, col, rev=False, droop=10):
    """Klep van een pet: halve ellips in het xy-vlak, iets naar beneden."""
    n = 8
    pts = [(length * math.sin(math.pi * i / n), -w / 2 * math.cos(math.pi * i / n)) for i in range(n + 1)]
    pts = [(0.0, w / 2)] + pts[::-1] if False else pts
    rot = 180 if rev else 0
    mb.push(Matrix.Translation(Vector((0, 0, z))) @ Matrix.Rotation(math.radians(rot), 4, 'Z')
            @ Matrix.Translation(Vector((x0, 0, 0))) @ Matrix.Rotation(math.radians(droop), 4, 'Y'))
    extrude(mb, pts, -0.006, 0.006, col, 'mat', axis='z')
    mb.pop()


def build_hat(mb, lk):
    hc = HEAD_C
    rx, ry, rz = HEAD_R
    h, c, c2 = lk.hat, lk.hat_c, lk.hat_c2
    if h in ('cap', 'capback'):
        cap_dome(mb, hc + Vector((-0.004, 0, 0.012)), (rx + 0.016, ry + 0.016, rz + 0.012),
                 (lambda p: c2 if c2 is not None and p.z > hc.z + 0.095 else c), tilt=-12, deg=86)
        visor(mb, rx * 0.86, hc.z + 0.045, 0.17, 0.1, c2 if c2 is not None else c, rev=(h == 'capback'))
    elif h == 'bucket':
        def chk(p):
            a = math.atan2(p.y, p.x - hc.x)
            i = int((a + math.pi) / (2 * math.pi) * 14)
            j = int((p.z - 1.6) / 0.03)
            return c if (i + j) % 2 == 0 else (c2 if c2 is not None else 0xffffff)
        lathe(mb, [(0.0, 1.805), (0.094, 1.8), (0.106, 1.69), (0.168, 1.648), (0.168, 1.638),
                   (0.104, 1.67), (0.0, 1.67)], chk, 'mat', segs=14, smooth=False,
              center=(hc.x - 0.005, 0, 0), sx=1.12, sy=1.0)
    elif h == 'sunhat':
        lathe(mb, [(0.0, 1.81), (0.092, 1.805), (0.106, 1.7), (0.26, 1.655), (0.26, 1.645),
                   (0.104, 1.68), (0.0, 1.68)],
              lambda p: c2 if c2 is not None and 1.69 < p.z < 1.725 and math.hypot(p.x - hc.x, p.y) < 0.12 else c,
              'mat', segs=18, smooth=True, center=(hc.x - 0.005, 0, 0), sx=1.08)
    elif h == 'helmet':
        def hcol(p):
            if p.z > hc.z + 0.07 and abs(abs(p.y) - 0.045) < 0.014 and p.x > hc.x - 0.12:
                return 0x18191d  # ventilatiesleuven
            return c if c2 is None or p.z > hc.z + 0.03 else c2
        cap_dome(mb, hc + Vector((-0.02, 0, 0.03)), (0.15, 0.112, 0.11), hcol, tilt=-14, deg=88, k='gloss',
                 segs=14, rings=6)
    elif h == 'flatcap':
        cap_dome(mb, hc + Vector((-0.01, 0, 0.05)), (0.125, 0.104, 0.075), c, tilt=8, deg=85)
        visor(mb, rx * 0.88, hc.z + 0.06, 0.16, 0.06, shade(c, 0.85), droop=18)
    elif h == 'devil':
        cap_dome(mb, hc + Vector((-0.008, 0, 0.0)), (rx + 0.014, ry + 0.014, rz + 0.012), c, tilt=-18, deg=108)
        for s in (1, -1):
            tube(mb, [(hc.x + 0.02, 0.055 * s, hc.z + 0.085), (hc.x + 0.03, 0.085 * s, hc.z + 0.15),
                      (hc.x + 0.06, 0.09 * s, hc.z + 0.21)], [0.028, 0.017, 0.002], c, 'satin', segs=7)
    elif h == 'wig':
        blob(mb, hc + Vector((-0.02, 0, 0.045)), 0.135, c, 'mat', subdiv=2, amp=0.22, freq=4.0, seed=5,
             squash=0.95)
    elif h == 'bandana':
        cap_dome(mb, hc + Vector((-0.006, 0, 0.006)), (rx + 0.011, ry + 0.011, rz + 0.009),
                 (lambda p: c2 if c2 is not None and int((p.x + p.y) / 0.03) % 2 == 0 else c), tilt=-22, deg=95)
        sphere(mb, (hc.x - 0.11, 0, hc.z + 0.0), (0.03, 0.03, 0.03), c, 'mat', 6, 4)


# ------------------------------------------------------------------ armen en rekwisieten

class Arm:
    """Arm-houding in lichaamscoördinaten (linkerarm, +Y). elbow/wrist = absolute
    punten; voor de rechterarm wordt y gespiegeld tenzij apart opgegeven."""

    def __init__(self, elbow, wrist, wave=0.25, prop=None, free=False, fist=False):
        self.elbow = Vector(elbow)
        self.wrist = Vector(wrist)
        self.wave = wave
        self.prop = prop
        self.free = free
        self.fist = fist

    def mirrored(self):
        e, w = self.elbow.copy(), self.wrist.copy()
        e.y, w.y = -e.y, -w.y
        return Arm(e, w, self.wave, self.prop, self.free, self.fist)


POSES = {
    'juich': lambda: (Arm((0.03, 0.34, 1.67), (0.07, 0.42, 1.93), 0.32, free=True),
                      Arm((0.03, -0.34, 1.67), (0.07, -0.42, 1.93), 0.32, free=True)),
    'vuisten': lambda: (Arm((0.04, 0.43, 1.47), (0.07, 0.36, 1.74), 0.22, fist=True, free=True),
                        Arm((0.04, -0.43, 1.47), (0.07, -0.36, 1.74), 0.22, fist=True, free=True)),
    'zwaai': lambda: (Arm((0.04, 0.36, 1.66), (0.1, 0.42, 1.94), 0.45, free=True),
                      Arm((0.0, 0.275, 1.15), (0.05, 0.3, 0.89), 0.04)),
    'klap': lambda: (Arm((0.12, 0.27, 1.17), (0.33, 0.04, 1.3), 0.12),
                     Arm((0.12, -0.27, 1.17), (0.33, -0.04, 1.3), 0.12)),
    'telefoon': lambda: (Arm((0.2, 0.3, 1.32), (0.4, 0.08, 1.58), 0.03, prop='phone'),
                         Arm((0.0, -0.275, 1.15), (0.05, -0.3, 0.89), 0.03)),
    'schreeuw': lambda: (Arm((0.17, 0.3, 1.38), (0.17, 0.08, 1.6), 0.05),
                         Arm((0.17, -0.3, 1.38), (0.17, -0.08, 1.6), 0.05)),
    'heupen': lambda: (Arm((-0.07, 0.34, 1.17), (0.02, 0.2, 1.0), 0.02),
                       Arm((-0.07, -0.34, 1.17), (0.02, -0.2, 1.0), 0.02)),
    'bord': lambda: (Arm((0.1, 0.36, 1.62), (0.16, 0.24, 1.88), 0.0),
                     Arm((0.1, -0.36, 1.62), (0.16, -0.24, 1.88), 0.0)),
}


def flag_pose(flag, other='juich'):
    """Vlag in de linkerhand hoog in de lucht; de andere arm volgens `other`."""
    left = Arm((0.05, 0.36, 1.66), (0.09, 0.4, 1.93), 0.38, prop=('flag', flag))
    right = POSES[other]()[1]
    return left, right


def flag_color(kind, u, v):
    """Kleur van vlag `kind` op (u, v) ∈ [0,1]²; u = vanaf de stok, v = van onder."""
    if kind == 'fr':
        return (0x1e3f99, 0xffffff, 0xe02a2a)[min(2, int(u * 3))]
    if kind == 'be':
        return (0x141414, 0xf8d22a, 0xe0262b)[min(2, int(u * 3))]
    if kind == 'nl':
        return (0x1f4aa0, 0xffffff, 0xc8202a)[min(2, int(v * 3))]
    if kind == 'co':
        return 0xfcd116 if v > 0.5 else (0x2e4da5 if v > 0.25 else 0xce1126)
    if kind == 'dk':
        return 0xffffff if abs(u - 0.38) < 0.07 or abs(v - 0.5) < 0.09 else 0xc8102e
    if kind == 'basque':
        if abs(u - 0.5) < 0.06 or abs(v - 0.5) < 0.08:
            return 0xffffff
        if abs((u - 0.5) * 1.5 - (v - 0.5)) < 0.1 or abs((u - 0.5) * 1.5 + (v - 0.5)) < 0.1:
            return 0x0a8a3c
        return 0xd52b1e
    if kind == 'breton':
        if u < 0.42 and v > 0.45:
            # hermelijnkanton: wit met zwarte stippen
            return 0x111111 if (int(u * 12) + int(v * 10)) % 3 == 0 else 0xffffff
        return 0x111111 if int(v * 9) % 2 == 0 else 0xffffff
    if kind == 'polka':
        return 0xd8131b if (int(u * 8) % 2 == 0 and int(v * 6) % 2 == 0) or \
                          (int(u * 8) % 2 == 1 and int(v * 6) % 2 == 1 and False) else 0xffffff
    if kind == 'geel':
        return 0xffd600
    return 0xffffff


def cloth(mb, origin, w, h, kind, nu=12, nv=7, wave=0.05, outward=1.0):
    """Wapperend doek vanaf de stok (origin = bovenhoek aan de stok), naar +Y
    (outward=1) of -Y uitgerold, tweezijdig."""
    ox, oy, oz = origin
    P = {}
    for i in range(nu + 1):
        for j in range(nv + 1):
            u, v = i / nu, j / nv
            x = ox + wave * math.sin(u * math.pi * 1.6 + 0.4) * u ** 0.7
            y = oy + outward * u * w
            z = oz - h + v * h - 0.04 * u * u
            P[i, j] = Vector((x, y, z))
    for side in (0, 1):
        V = {key: mb.v(p + Vector((0.003 if side else -0.003, 0, 0))) for key, p in P.items()}
        for i in range(nu):
            for j in range(nv):
                col = flag_color(kind, (i + 0.5) / nu, (j + 0.5) / nv)
                q = (V[i, j], V[i + 1, j], V[i + 1, j + 1], V[i, j + 1])
                if (side == 0) == (outward > 0):
                    q = q[::-1]
                mb.face(q, col, 'mat')


def build_arm(mb, lk, arm, side, sleeve):
    """Arm in lichaamscoördinaten (mb heeft al de -schouder-translatie)."""
    S = SHOULDER.copy()
    S.y *= side
    E, W = arm.elbow, arm.wrist
    skin = lk.skin
    sleeve_c = lk.top if lk.top_kind not in ('none', 'tank') else None
    if lk.top_kind == 'dress':
        sleeve_c = None
    # mouw
    if sleeve_c is not None and sleeve > 0:
        if sleeve >= 1.0:
            tube(mb, [S, E, W - (W - E).normalized() * 0.02], [0.056, 0.043, 0.036], sleeve_c, 'mat', segs=8)
        else:
            M_ = S.lerp(E, sleeve)
            tube(mb, [S + (S - E).normalized() * 0.01, M_], [0.058, 0.054], sleeve_c, 'mat', segs=8)
    tube(mb, [S, E, W], [0.05, 0.038, 0.03], skin if not (lk.top_kind == 'long') else lk.top, 'mat', segs=8)
    # hand (vuist of open hand) iets voorbij de pols
    d = (W - E).normalized()
    hc = W + d * 0.045
    hand_c = lk.hand if hasattr(lk, 'hand') else skin
    if arm.fist:
        sphere(mb, hc, (0.042, 0.042, 0.042), hand_c, 'mat', 7, 5)
    else:
        ellip_along(mb, hc, d, 0.058, 0.042, 0.02, hand_c, 'mat', 7, 5)
    prop = arm.prop
    if prop is None:
        return
    if prop == 'phone':
        # telefoon voor het gezicht, scherm naar de toeschouwer
        mb.push(Matrix.Translation(hc + Vector((0.03, 0, 0.03))) @ Matrix.Rotation(math.radians(-15), 4, 'Y'))
        cbox(mb, (0, 0, 0), (0.012, 0.075, 0.15), 0x202228, 'gloss')
        cbox(mb, (0.007, 0.022, 0.05), (0.004, 0.018, 0.018), 0x101114, 'glass')
        mb.pop()
    elif prop[0] == 'flag':
        kind = prop[1]
        top = hc + Vector((0.0, 0.03 * side, 1.25))
        base = hc - Vector((0.0, 0.0, 0.25))
        cyl(mb, base, top, 0.012, 0.011, 0xc9ccd2, 'metal', segs=6)
        sphere(mb, top, 0.02, 0xd9b23a, 'metal', 6, 4)
        cloth(mb, (top.x, top.y, top.z - 0.03), 0.82, 0.55, kind, outward=side)
    elif prop == 'trident':
        top = hc + Vector((0.18, 0.05 * side, 1.05))
        base = hc - Vector((0.05, 0.0, 0.35))
        cyl(mb, base, top, 0.016, 0.014, 0xd22a1c, 'satin', segs=6)
        # drietand: dwarsbalk + drie punten (geel)
        d2 = (top - base).normalized()
        across = Vector((0, 1, 0))
        cyl(mb, top - across * 0.12, top + across * 0.12, 0.016, c=0xf2c21b, k='satin', segs=6)
        for t in (-0.12, 0.0, 0.12):
            p0 = top + across * t
            cyl(mb, p0, p0 + d2 * 0.28, 0.016, 0.004, 0xf2c21b, 'satin', segs=6)
    elif prop == 'banana':
        a = hc + Vector((0.02, 0.0, 0.03))
        pts = [a + Vector((0.0, -0.06, -0.06)), a, a + Vector((0.03, 0.05, 0.09)), a + Vector((0.07, 0.07, 0.16))]
        tube(mb, pts, [0.016, 0.026, 0.024, 0.008], 0xf3d23a, 'mat', segs=7)
        sphere(mb, pts[0], 0.012, 0x4a3a20, 'mat', 5, 3)


# ------------------------------------------------------------------ kostuums

def build_devil_cape(mb):
    """Zwarte cape op de rug: dunne gebogen plaat van schouders tot knieën."""
    rows = [(1.46, 0.2, -0.13), (1.2, 0.27, -0.19), (0.9, 0.32, -0.23), (0.55, 0.36, -0.27)]
    n = 6
    V = []
    for z, w, x in rows:
        ring = []
        for i in range(n + 1):
            t = -1 + 2 * i / n
            ring.append(Vector((x - 0.06 * (1 - t * t), t * w, z)))
        V.append(ring)
    for side, dx in ((0, 0.0), (1, -0.012)):
        VV = [[mb.v(p + Vector((dx, 0, 0))) for p in ring] for ring in V]
        for a, b in zip(VV, VV[1:]):
            for i in range(n):
                q = (a[i], a[i + 1], b[i + 1], b[i])
                mb.face(q if side else q[::-1], 0x141416, 'satin')


def build_banana_suit(mb, lk):
    """Bananenpak: gebogen gele buis van knie tot boven het hoofd, gezicht in
    een opening aan de voorkant, bruin steeltje bovenop."""
    pts = [(0.0, 0, 0.55), (0.0, 0, 0.8), (-0.01, 0, 1.1), (0.0, 0, 1.4), (0.02, 0, 1.7), (0.08, 0, 1.92),
           (0.15, 0, 2.02)]
    radii = [0.17, 0.22, 0.235, 0.225, 0.19, 0.11, 0.045]
    tube(mb, pts, radii, lambda p: 0xf3d23a if p.z < 1.98 else 0x5a4425, 'mat', segs=12, ry=[r * 0.92 for r in radii])
    # randen van de schil (lichte ribben)
    for a in (-0.7, 0.7):
        rib = [Vector((p[0] + 0.0, 0, p[2])) for p in pts[:-1]]
        ribp = [(p.x + math.cos(a) * r * 0.99, math.sin(a) * r * 0.92 * 0.99, p.z) for p, r in zip(rib, radii)]
        tube(mb, ribp, 0.012, 0xe0b81f, 'mat', segs=5)
    # gezicht in de opening
    sphere(mb, (0.19, 0, 1.63), (0.04, 0.075, 0.095), lk.skin, 'mat', 10, 6)
    for s in (1, -1):
        sphere(mb, (0.225, 0.03 * s, 1.66), (0.007, 0.011, 0.009), 0x1c1a18, 'gloss', 6, 3)
    sphere(mb, (0.232, 0, 1.64), (0.016, 0.012, 0.018), shade(lk.skin, 0.95), 'mat', 6, 4)
    sphere(mb, (0.225, 0, 1.585), (0.01, 0.022, 0.014), 0x5a1d1d, 'mat', 6, 4)


# ------------------------------------------------------------------ varianten

def variants():
    """(naam, Look, (armL, armR), mouwlengte, schaal, extra) — de cast van het publiek."""
    rnd = random.Random(7)
    V = []
    V.append(('S01_vlag_baskisch', Look(skin=TAN, top=0x1f5fbf, top_kind='tank', bottom=0x55595f, hat='cap',
                                        hat_c=0xd42020, shades=True), flag_pose('basque', 'zwaai'), 0.0, 1.0, None))
    V.append(('S02_bloot_bucket', Look(skin=0xe9a77c, top_kind='none', bottom=0x5a4232, hat='bucket', hat_c=0xd8202a,
                                       hat_c2=0xffffff, hair=0x2a1d12, mouth='shout', socks=None, shoes=0x3a3d44),
              POSES['vuisten'](), 0.0, 1.02, None))
    V.append(('S03_duivel', Look(skin=0xf0c3a0, top=0x161618, top2=0xd61a1a, pattern='devil', top_kind='long',
                                 bottom=0xd61a1a, bottom_kind='tights', legs=0xd61a1a, socks=None,
                                 shoes=0x2a1d14, hat='devil', hat_c=0xd61a1a, beard=0xf4f2ee, mouth='shout',
                                 hand=0x161618),
              (Arm((0.15, 0.33, 1.55), (0.3, 0.38, 1.8), 0.3, prop='trident'),
               Arm((0.12, -0.36, 1.2), (0.3, -0.33, 1.3), 0.1, fist=True)), 1.0, 1.0, 'devil'))
    V.append(('S04_banaan', Look(skin=0xf0c3a0, top_kind='none', bottom=0x17181c, socks=0x17181c, shoes=0x17181c,
                                 hair_kind='none', mouth='smile'),
              (Arm((0.12, 0.36, 1.45), (0.2, 0.4, 1.7), 0.35, prop='banana'),
               Arm((0.03, -0.33, 1.15), (0.1, -0.34, 0.9), 0.08)), 0.0, 1.0, 'banana'))
    V.append(('S05_bolletjes', Look(skin=0xf3d2b8, top=0xffffff, pattern='polka', bottom=0x2b3a55, hat='cap',
                                    hat_c=0xffffff, hat_c2=0xd8131b, hair=0x6b4a26),
              POSES['juich'](), 0.45, 1.0, 'polka'))
    V.append(('S06_gele_pet_foto', Look(skin=0xf1c9a5, top=0xf4f4f4, bottom=0xc9b48a, hat='cap', hat_c=0xffd600,
                                        hair=0xb8b4ac, belly=True, mouth='smile', socks=0xf4f4f4, shoes=0x6b5a48),
              POSES['telefoon'](), 0.45, 1.0, None))
    V.append(('S07_wielertoerist', Look(skin=0xe0ac69, top=0x1d6fd1, top2=0xffffff, pattern='side', top_kind='jersey',
                                        bottom=0x17181c, bottom_kind='bib', hat='helmet', hat_c=0xffffff,
                                        hat_c2=0x1d6fd1, shades=True, socks=0xffffff, shoes=0xf4f4f4,
                                        mouth='smile'),
              POSES['klap'](), 0.42, 1.0, None))
    V.append(('S08_oranje', Look(skin=0xf3d2b8, top=0xff7a00, bottom=0xff7a00, hat='wig', hat_c=0xff7a00,
                                 mouth='shout', shades=True, socks=0xff7a00, shoes=0xf4f4f4),
              flag_pose('nl', 'juich'), 0.45, 1.0, None))
    V.append(('S09_zonnehoed', Look(skin=0xf3d2b8, top=0x5fb0d8, top2=0xffffff, top_kind='dress', female=True,
                                    hat='sunhat', hat_c=0xe8d6a8, hat_c2=0x1f3c6e, hair=0xc7952d, hair_kind='long',
                                    socks=None, shoes=0xc08860, mouth='smile'),
              POSES['telefoon'](), 0.0, 0.95, None))
    V.append(('S10_opa_pet', Look(skin=0xf1c9a5, top=0xdfe8f2, top2=0x5f7fa8, pattern='vstripes', top_kind='tee',
                                  bottom=0x6e665a, bottom_kind='trousers', hat='flatcap', hat_c=0x6a5f52,
                                  hair=0xd8d6d0, belly=True, mouth='smile', shoes=0x3a2a1e),
              POSES['heupen'](), 0.5, 0.98, None))
    V.append(('S11_kind_geel', Look(skin=0xe0ac69, top=0xffd600, bottom=0x2b3a55, hat='cap', hat_c=0xffd600,
                                    hair=0x2f2013, shoes=0xe8453a), POSES['juich'](), 0.45, 0.68, 'kid'))
    V.append(('S12_belg', Look(skin=0xf1c9a5, top=0xd42027, top2=0xffd600, pattern='band', bottom=0x17181c,
                               hat='cap', hat_c=0x141414, hat_c2=0xd42027, shades=True, mouth='shout'),
              flag_pose('be', 'vuisten'), 0.45, 1.03, None))
    V.append(('S13_bretoen', Look(skin=0xf3d2b8, top=0x23262d, bottom=0x6b7c8f, hat='bandana', hat_c=0x111111,
                                  hat_c2=0xffffff, beard=0x5a3a22, hair=0x5a3a22),
              flag_pose('breton', 'juich'), 0.45, 1.0, None))
    V.append(('S14_bord', Look(skin=0x8d5524, top=0x3aa55a, female=True, bottom=0x2b3a55, bottom_kind='shorts',
                               hair=0x151210, hair_kind='long', mouth='open'),
              POSES['bord'](), 0.4, 0.96, 'sign'))
    V.append(('S15_schreeuwer', Look(skin=0xe0ac69, top=0xffffff, top2=0xd8131b, pattern='hstripes',
                                     top_kind='jersey', bottom=0x17181c, hat='capback', hat_c=0x1d6fd1,
                                     shades=True, mouth='shout'),
              POSES['schreeuw'](), 0.42, 1.0, None))
    V.append(('S16_kind_bolletjes', Look(skin=0xf3d2b8, top=0xffffff, pattern='polka', bottom=0xd8131b,
                                         hair=0xc7952d, hair_kind='long', female=True, shoes=0xf4f4f4),
              POSES['zwaai'](), 0.45, 0.62, 'kid+polka'))
    V.append(('S17_fakkel', Look(skin=0xe0ac69, top=0x1a1b1f, bottom=0x3a3f47, hat='bandana', hat_c=0xd8131b,
                                 hat_c2=0x8a0d12, shades=True, mouth='shout', backpack=0x2c4a2c),
              POSES['zwaai'](), 0.45, 1.0, None))
    V.append(('S18_tricolore', Look(skin=0xf3d2b8, top=0x1e3f99, female=True, bottom=0xf4f4f4,
                                    bottom_kind='skirt', hair=0x2f2013, hair_kind='long', socks=None,
                                    shoes=0xe02a2a, mouth='open'),
              flag_pose('fr', 'zwaai'), 0.3, 0.97, None))
    V.append(('S19_colombia', Look(skin=0xc68642, top=0xfcd116, top2=0x2e4da5, pattern='band', bottom=0x2e4da5,
                                   hat='cap', hat_c=0xce1126, hair=0x151210, mouth='shout'),
              flag_pose('co', 'vuisten'), 0.45, 1.0, None))
    V.append(('S20_deen_rugzak', Look(skin=0xf3d2b8, top=0xc8102e, bottom=0x6e7681, hat='bucket', hat_c=0xc8102e,
                                      hat_c2=0xffffff, hair=0xe0c070, backpack=0x2b3a55, mouth='open'),
              flag_pose('dk', 'juich'), 0.45, 1.0, None))
    return V


def polka_dots(mb, lk, n_rings=5, per=9, r=0.024):
    """Rode bolletjes op het shirt (vlakke schijfjes net boven het oppervlak)."""
    prof = torso_profile(lk)
    for i in range(n_rings):
        z = 1.02 + i * 0.085
        for j in range(per):
            a = 2 * math.pi * (j + 0.5 * (i % 2)) / per
            rr = torso_r(prof, z) + 0.004
            p = Vector((rr * DEPTH * math.cos(a), rr * math.sin(a), z))
            nrm = Vector((math.cos(a) / DEPTH, math.sin(a), 0)).normalized()
            mb.push(Matrix.Translation(p) @ look(nrm))
            sphere(mb, (0, 0, 0), (r, r, 0.004), 0xd8131b, 'mat', 7, 3)
            mb.pop()


def build_person(coll, name, lk, arms, sleeve, scale, extra):
    kid = extra is not None and 'kid' in extra
    S = Matrix.Scale(scale, 4)
    # kinderen: groter hoofd t.o.v. het lichaam
    body = MB(name)
    body.push(S)
    if extra is not None and 'banana' in extra:
        build_body(body, lk)
        build_banana_suit(body, lk)
    else:
        if kid:
            # hoofd 20% groter rond de hals
            build_body_kidhead(body, lk)
        else:
            build_body(body, lk)
    if extra is not None and 'polka' in extra:
        polka_dots(body, lk, r=0.018 if kid else 0.024)
    if extra == 'devil':
        build_devil_cape(body)
    root = body.to_object(coll)
    root['kid'] = kid
    if extra == 'sign':
        mid = (arms[0].wrist + arms[1].wrist) / 2 + Vector((0.03, 0, 0.17))
        root['sign'] = game(mid * scale)
    for arm, side, suffix in ((arms[0], 1, 'ArmL'), (arms[1], -1, 'ArmR')):
        Sh = SHOULDER.copy()
        Sh.y *= side
        mb = MB(f'{name}_{suffix}')
        mb.push(S @ Matrix.Translation(-Sh))
        build_arm(mb, lk, arm, side, sleeve)
        o = mb.to_object(coll, parent=root, loc=Sh * scale)
        o['wave'] = arm.wave
        o['hand'] = game((arm.wrist - Sh) * scale)
        o['free'] = bool(arm.free)
    return root


def build_body_kidhead(mb, lk):
    """Kindlichaam: zelfde opbouw, maar hoofd en hals in een eigen schaal."""
    # alles behalve het hoofd: build_body bouwt het hoofd via build_head;
    # we wisselen build_head tijdelijk voor een versie met een vergrote transform.
    global build_head
    orig = build_head

    def big_head(mb2, lk2):
        mb2.push(Matrix.Translation(NECK) @ Matrix.Scale(1.22, 4) @ Matrix.Translation(-NECK))
        orig(mb2, lk2)
        mb2.pop()
    build_head = big_head
    try:
        build_body(mb, lk)
    finally:
        build_head = orig


def main():
    argv = sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else []
    do_render = '--render' in argv
    only = [a for a in argv if not a.startswith('--')]
    coll = reset()
    roots = []
    for name, lk, arms, sleeve, scale, extra in variants():
        if only and name not in only:
            continue
        roots.append(build_person(coll, name, lk, arms, sleeve, scale, extra))
    report = {r.name: stats([r]) for r in roots}
    if not only:
        size = export_glb(roots, os.path.join(OUT_DIR, 'spectators.glb'))
        report['bytes'] = size
    print('SPECTATORS', report, 'total tris', sum(v for k, v in report.items() if k != 'bytes'))
    if do_render:
        os.makedirs(PREV_DIR, exist_ok=True)
        ground(coll, 40)
        # op een rij langs Y, gezicht naar +X (camera schuin voor)
        per_row = 10
        n = min(len(roots), per_row)
        for i, r in enumerate(roots):
            r.location = (-(i // per_row) * 1.6, (i % per_row - (n - 1) / 2) * 0.95, 0)
        w = n * 0.95
        render(os.path.join(PREV_DIR, 'lineup.png'), loc=(w * 0.9 + 2.5, -w * 0.35, 1.6),
               target=(0, 0, 1.0), lens=35, res=(1800, 900))
        if len(roots) <= 3:
            render(os.path.join(PREV_DIR, 'close.png'), loc=(3.6, -1.4, 1.75), target=(0, 0, 1.25), lens=40)
        for r in roots:
            r.location = (0, 0, 0)


main()
