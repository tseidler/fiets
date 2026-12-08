"""Bouwt de fan-campers en voertuigen langs de weg en exporteert ze als één GLB.

Draaien (Blender 4.2+ / 5.x):
    blender -b -P tools/decor/build_vehicles.py                  # alles bouwen + exporteren
    blender -b -P tools/decor/build_vehicles.py -- --render DIR  # + preview-renders in DIR
    blender -b -P tools/decor/build_vehicles.py -- --render DIR --only V02_retrobus --views near,far
Met --only wordt niet geëxporteerd (de GLB moet altijd alle modellen bevatten).
Renderen kan ook via de omgevingsvariabele VEH_RENDER=<map>.

Output: public/models/decor/vehicles.glb met één root-object per model:
  V01_camper        moderne witte camper met truitjesslinger, luifel en vlaggen
  V02_retrobus      oranje jaren-70 busje met hefdak, waslijn en Belgische vlag
  V03_caravan       retro eitjescaravan met vlaggetjeslijn en parasol
  V04_stationwagen  oranje jaren-70 stationwagen met drie koersfietsen op het dak
  V05_frietkraam    frietwagen met loket, klep, menubord en reuzenfriet op het dak
  V06_tentkamp      fankamp zonder voertuig: koepeltent, partytent, bbq, vlaggen

Afspraken (contract met de spelcode): Blender-coördinaten, meters, Z omhoog,
grond op Z = 0. +X = de kant van de weg (luifel, stoelen, vlaggen kijken naar
+X); de lange as van een voertuig loopt langs Y, de neus wijst naar +Y.
Oorsprong = midden van de voetafdruk van het voertuig. Het kampeerspul mag tot
3,5 m voorbij de +X-flank uitsteken, niets meer dan 1,5 m voorbij de −X-flank.
"""
import sys, os; sys.path.insert(0, os.path.dirname(os.path.abspath(__file__))); from lib import *  # noqa: E401,E702,F403

import math
import random
import tempfile

import bpy
from mathutils import Matrix, Vector

from texlib import export_glb as export_tex  # noqa: E402
from texlib_veh import VMB, S, ensure_textures, to_object_veh  # noqa: E402

OUT_PATH = os.path.join(OUT_DIR, 'vehicles.glb')

# ------------------------------------------------------------------ kleuren
WIT = 0xf3f3ef
ZWART = 0x1b1c1f
BAND = 0x1e1f22          # autoband
RUBBER = 0x26282b        # raamrubber, kozijnen
GLAS = 0x27313a          # getint autoglas
CHROOM = 0xd6d9dd
ORANJE = 0xe8761c
CREME = 0xf1e6c8
ROOD = 0xd8232a
GEEL = 0xf6c51b
GROEN = 0x1f9a4a
BLAUW = 0x1f4f9e


# ------------------------------------------------------------------ 2D-hulpjes
def _v2(p):
    return Vector((p[0], p[1]))


def area2(P):
    """Getekende oppervlakte van een 2D-polygoon (> 0 = tegen de klok in)."""
    n = len(P)
    return 0.5 * sum(P[i][0] * P[(i + 1) % n][1] - P[(i + 1) % n][0] * P[i][1] for i in range(n))


def dedupe(P, eps=1e-4):
    out = []
    for p in P:
        if not out or abs(p[0] - out[-1][0]) > eps or abs(p[1] - out[-1][1]) > eps:
            out.append((p[0], p[1]))
    while len(out) > 1 and abs(out[0][0] - out[-1][0]) < eps and abs(out[0][1] - out[-1][1]) < eps:
        out.pop()
    return out


def fillet(pts, radii, n=4):
    """Gesloten polygoon met afgeronde hoeken (straal per hoek, 0 = scherp)."""
    if not isinstance(radii, (list, tuple)):
        radii = [radii] * len(pts)
    out = []
    N = len(pts)
    for i in range(N):
        P, A, B = _v2(pts[i]), _v2(pts[i - 1]), _v2(pts[(i + 1) % N])
        r = radii[i]
        u, v = A - P, B - P
        lu, lv = u.length, v.length
        if r <= 0 or lu < 1e-6 or lv < 1e-6:
            out.append((P.x, P.y))
            continue
        u.normalize()
        v.normalize()
        ang = math.acos(max(-1.0, min(1.0, u.dot(v))))
        if ang < 1e-3 or ang > math.pi - 1e-3:
            out.append((P.x, P.y))
            continue
        t = r / math.tan(ang / 2)
        tmax = 0.48 * min(lu, lv)
        if t > tmax:
            t = tmax
            r = t * math.tan(ang / 2)
        T1, T2 = P + u * t, P + v * t
        C = P + (u + v).normalized() * (r / math.sin(ang / 2))
        a1 = math.atan2(T1.y - C.y, T1.x - C.x)
        a2 = math.atan2(T2.y - C.y, T2.x - C.x)
        d = a2 - a1
        while d > math.pi:
            d -= 2 * math.pi
        while d < -math.pi:
            d += 2 * math.pi
        for j in range(n + 1):
            a = a1 + d * j / n
            out.append((C.x + r * math.cos(a), C.y + r * math.sin(a)))
    return dedupe(out)


def spline(ctrl, n=6):
    """Open Catmull-Rom-kromme door de controlepunten (n punten per stuk)."""
    P = [_v2(p) for p in ctrl]
    m = len(P)
    out = []
    for i in range(m - 1):
        p0 = P[i - 1] if i > 0 else P[0] * 2 - P[1]
        p1, p2 = P[i], P[i + 1]
        p3 = P[i + 2] if i + 2 < m else P[-1] * 2 - P[-2]
        for j in range(n):
            t = j / n
            q = 0.5 * (2 * p1 + (p2 - p0) * t + (2 * p0 - 5 * p1 + 4 * p2 - p3) * t * t
                       + (-p0 + 3 * p1 - 3 * p2 + p3) * t * t * t)
            out.append((q.x, q.y))
    out.append((P[-1].x, P[-1].y))
    return out


def inset(P, d):
    """Polygoon d naar binnen verschoven (verstek per hoekpunt)."""
    s = 1 if area2(P) > 0 else -1
    N = len(P)
    out = []
    for i in range(N):
        a, b, c = _v2(P[i - 1]), _v2(P[i]), _v2(P[(i + 1) % N])
        e1, e2 = (b - a).normalized(), (c - b).normalized()
        n1 = Vector((-e1.y, e1.x)) * s
        n2 = Vector((-e2.y, e2.x)) * s
        m = n1 + n2
        m = m.normalized() if m.length > 1e-6 else n1
        k = max(m.dot(n1), 0.35)
        q = b + m * (d / k)
        out.append((q.x, q.y))
    return out


def insert_levels(P, levels):
    """Extra hoekpunten waar de omtrek de hoogtes `levels` kruist."""
    out = []
    N = len(P)
    for i in range(N):
        a, b = P[i], P[(i + 1) % N]
        out.append(a)
        hits = []
        for z in levels:
            if (a[1] - z) * (b[1] - z) < 0:
                t = (z - a[1]) / (b[1] - a[1])
                hits.append((t, (a[0] + (b[0] - a[0]) * t, z)))
        out.extend(p for _, p in sorted(hits))
    return dedupe(out)


def clip_half(P, f):
    """Sutherland-Hodgman: deel van P waar f(p) >= 0 (f lineair)."""
    out = []
    N = len(P)
    for i in range(N):
        a, b = P[i], P[(i + 1) % N]
        fa, fb = f(a), f(b)
        if fa >= 0:
            out.append(a)
        if (fa >= 0) != (fb >= 0):
            t = fa / (fa - fb)
            out.append((a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t))
    return dedupe(out)


def clip_z(P, z0, z1):
    return clip_half(clip_half(P, lambda p: p[1] - z0), lambda p: z1 - p[1])


def yspan(P, z):
    """(ymin, ymax) van de omtrek P op hoogte z."""
    ys = []
    N = len(P)
    for i in range(N):
        a, b = P[i], P[(i + 1) % N]
        if (a[1] - z) * (b[1] - z) <= 0 and a[1] != b[1]:
            ys.append(a[0] + (b[0] - a[0]) * (z - a[1]) / (b[1] - a[1]))
    return (min(ys), max(ys)) if ys else (0.0, 0.0)


def zspan(P, y):
    """(zmin, zmax) van de omtrek P op lengtepositie y."""
    zs = []
    N = len(P)
    for i in range(N):
        a, b = P[i], P[(i + 1) % N]
        if (a[0] - y) * (b[0] - y) <= 0 and a[0] != b[0]:
            zs.append(a[1] + (b[1] - a[1]) * (y - a[0]) / (b[0] - a[0]))
    return (min(zs), max(zs)) if zs else (0.0, 0.0)


def arch(yc, zc, R, zb, n=9):
    """Wielkast-uitsparing boven een wiel, van voor (+Y) naar achter."""
    a0 = math.asin(max(-1.0, min(1.0, (zb - zc) / R)))
    return [(yc + R * math.cos(a0 + (math.pi - 2 * a0) * i / (n - 1)),
             zc + R * math.sin(a0 + (math.pi - 2 * a0) * i / (n - 1))) for i in range(n)]


def rrect(y0, y1, z0, z1, r, n=2):
    return fillet([(y0, z0), (y1, z0), (y1, z1), (y0, z1)], r, n)


# ------------------------------------------------------------------ 3D-hulpjes
def oface(mb, verts, want, c, k='mat', smooth=False):
    """Vlak met gegarandeerde oriëntatie: de normaal wijst naar `want`
    (lokale richting, wordt met de huidige transform meegedraaid)."""
    f = mb.face(list(verts), c, k, smooth)
    if f is not None:
        f.normal_update()
        w = mb.xf.to_3x3() @ Vector(want)
        if f.normal.dot(w) < 0:
            f.normal_flip()
    return f


def newell(pts):
    n = Vector()
    m = len(pts)
    for i in range(m):
        a, b = Vector(pts[i]), Vector(pts[(i + 1) % m])
        n += Vector(((a.y - b.y) * (a.z + b.z), (a.z - b.z) * (a.x + b.x), (a.x - b.x) * (a.y + b.y)))
    return n


def prism3(mb, pts, t, c, k='mat', nrm=None, back=None, side_c=None, off=0.0, sides=True):
    """Dunne plaat uit een vlakke 3D-polygoon (dikte t langs de normaal).
    off schuift de plaat langs de normaal; back = kleur van de achterkant;
    sides=False laat de smalle zijvlakken weg (heel dunne stof)."""
    pts = [Vector(p) for p in pts]
    n = (Vector(nrm) if nrm is not None else newell(pts)).normalized()
    s = 1 if newell(pts).dot(n) >= 0 else -1   # draairichting t.o.v. n
    F = [mb.v(p + n * (off + t / 2)) for p in pts]
    B = [mb.v(p + n * (off - t / 2)) for p in pts]
    oface(mb, F, n, c, k)
    oface(mb, B, -n, back if back is not None else c, k)
    m = len(pts) if sides else 0
    for i in range(m):
        j = (i + 1) % m
        out = (pts[j] - pts[i]).cross(n) * s
        oface(mb, (F[i], F[j], B[j], B[i]), out, side_c if side_c is not None else c, k)


def side_panel(mb, side, poly, W, off0, off1, c, k='mat'):
    """Plaat op een vlakke zijwand (x = side·W/2): poly = [(y, z)],
    off0..off1 = afstand vanaf de wand naar buiten. De kant tegen de wand
    krijgt geen vlak (onzichtbaar)."""
    poly = dedupe(poly)
    if area2(poly) < 0:
        poly = poly[::-1]
    xa, xb = side * (W / 2 + off0), side * (W / 2 + off1)
    A = [mb.v((xa, y, z)) for y, z in poly]
    B = [mb.v((xb, y, z)) for y, z in poly]
    oface(mb, B, (side, 0, 0), c, k)
    n = len(poly)
    for i in range(n):
        j = (i + 1) % n
        ey, ez = poly[j][0] - poly[i][0], poly[j][1] - poly[i][1]
        oface(mb, (A[i], A[j], B[j], B[i]), (0, ez, -ey), c, k)


def decal(mb, pts, nrm, c, k='mat'):
    """Enkelzijdig vlak (sticker), normaal naar nrm."""
    oface(mb, [mb.v(p) for p in pts], nrm, c, k)


def side_window(mb, side, W, y0, y1, z0, z1, rr=0.05, frame=RUBBER, glass=GLAS, fw=0.035, poly=None, q=None):
    """Raam met rubber (of aluminium) rand op een zijwand; poly = afwijkende
    glasvorm, q = kwadrant van de glastextuur (gordijnen; standaard die van
    het voertuig)."""
    if poly is None:
        poly = rrect(y0, y1, z0, z1, rr)
    fr = inset(poly, -fw)
    with S(mb, 'rubber' if frame == RUBBER else 'alu'):
        side_panel(mb, side, fr, W, -0.004, 0.014, frame, 'satin')
    with S(mb, 'glas', q=q or mb.glass_q):
        side_panel(mb, side, poly, W, 0.0, 0.022, glass, 'glass')


def prof_strip(mb, P, pred, off, th, x0, x1, c, k='mat'):
    """Strook die de omtrek P volgt (bijv. voorruit over een bolle neus):
    het langste aaneengesloten stuk omtrek waar pred(y, z) waar is, off naar
    buiten verschoven, dikte th, over de breedte x0..x1."""
    if area2(P) < 0:
        P = P[::-1]
    N = len(P)
    ok = [pred(*p) for p in P]
    best, cur = [], []
    for i in range(2 * N):
        if ok[i % N]:
            cur.append(i % N)
            if len(cur) > len(best) and len(cur) <= N:
                best = list(cur)
        else:
            cur = []
    if len(best) < 2:
        return
    pts = [_v2(P[i]) for i in best]
    nr = []
    for i in best:
        a, b, cc = _v2(P[i - 1]), _v2(P[i]), _v2(P[(i + 1) % N])
        e1, e2 = (b - a).normalized(), (cc - b).normalized()
        m = Vector((e1.y, -e1.x)) + Vector((e2.y, -e2.x))
        nr.append(m.normalized())
    inner = [p + n * off for p, n in zip(pts, nr)]
    outer = [p + n * (off + th) for p, n in zip(pts, nr)]
    poly = [(q.x, q.y) for q in inner + outer[::-1]]
    extrude(mb, poly, x0, x1, c, k, axis='x')


def rbody(mb, prof, W, r, col, k='gloss', steps=3, zones=None, cap_c=None):
    """Carrosserie: zijprofiel prof = [(y, z)] over de breedte W (langs X)
    met afgeronde langsranden (straal r). col = kleur of functie (y, z) van
    de randvlakken; zones = [(z0, z1, kleur)] verdelen de vlakke zijwanden
    in horizontale banen (de randvlakken volgen dezelfde banen als col None
    is). Geeft (P, vlakke zijwand-omtrek) terug."""
    levels = sorted({z for zz in (zones or []) for z in zz[:2]})
    P = insert_levels(dedupe(prof), levels) if levels else dedupe(prof)
    if area2(P) < 0:
        P = P[::-1]
    N = len(P)

    def zone_c(z):
        for z0, z1, zc in zones:
            if z0 <= z < z1:
                return zc
        return zones[-1][2]
    if col is None:
        col = lambda y, z: zone_c(z)  # noqa: E731
    lay = [((W / 2 - r) + r * math.sin(math.pi / 2 * i / steps), r * (1 - math.cos(math.pi / 2 * i / steps)))
           for i in range(steps + 1)]
    order = [(-x, d) for x, d in reversed(lay)] + list(lay)
    rings, insets = [], []
    for x, d in order:
        Q = inset(P, d) if d > 1e-6 else P
        insets.append(Q)
        rings.append([mb.v((x, y, z)) for y, z in Q])
    for li in range(len(rings) - 1):
        A, B = rings[li], rings[li + 1]
        xm = (order[li][0] + order[li + 1][0]) / 2
        sx = 0.0 if abs(xm) < 1e-6 else math.copysign(0.5, xm)
        for j in range(N):
            j2 = (j + 1) % N
            p, q = P[j], P[j2]
            ny, nz = q[1] - p[1], -(q[0] - p[0])
            L = math.hypot(ny, nz) or 1.0
            cy, cz = (p[0] + q[0]) / 2, (p[1] + q[1]) / 2
            oface(mb, (A[j], A[j2], B[j2], B[j]), (sx, ny / L, nz / L),
                  col(cy, cz) if callable(col) else col, k, smooth=True)
    flat = insets[-1]
    for side, ring, (x, _) in ((-1, rings[0], order[0]), (1, rings[-1], order[-1])):
        if zones:
            for z0, z1, zc in zones:
                piece = clip_z(flat, z0, z1)
                if len(piece) >= 3:
                    oface(mb, [mb.v((x, y, z)) for y, z in piece], (side, 0, 0), zc, k)
        else:
            cc = cap_c if cap_c is not None else (col(0, 1) if callable(col) else col)
            oface(mb, ring, (side, 0, 0), cc, k)
    return P, flat


def torus(mb, center, axis, R, r, c, k='mat', segs=14, rsegs=4):
    """Torus rond `axis` (eenheidsvector) door center."""
    C, a = Vector(center), Vector(axis).normalized()
    e1, e2 = _frame_pair(a)
    rings = []
    for i in range(segs):
        t = 2 * math.pi * i / segs
        rad = e1 * math.cos(t) + e2 * math.sin(t)
        rc = C + rad * R
        rings.append((rc, [mb.v(rc + (rad * math.cos(2 * math.pi * j / rsegs) + a * math.sin(2 * math.pi * j / rsegs)) * r)
                           for j in range(rsegs)]))
    for i in range(segs):
        (c0, A), (c1, B) = rings[i], rings[(i + 1) % segs]
        for j in range(rsegs):
            j2 = (j + 1) % rsegs
            mid = (A[j].co + A[j2].co + B[j].co + B[j2].co) / 4
            cen = mb.xf @ ((c0 + c1) / 2)
            f = mb.face((A[j], A[j2], B[j2], B[j]), c, k, True)
            if f is not None:
                f.normal_update()
                if f.normal.dot(mid - cen) < 0:
                    f.normal_flip()


def _frame_pair(a):
    ref = Vector((0, 0, 1)) if abs(a.z) < 0.9 else Vector((1, 0, 0))
    e1 = a.cross(ref).normalized()
    return e1, a.cross(e1).normalized()


_DBG = {}


def dbg(mb, label):
    """Met VEH_DEBUG=1: driehoeken per onderdeel printen (budget bewaken)."""
    if not os.environ.get('VEH_DEBUG'):
        return
    n = sum(len(f.verts) - 2 for f in mb.bm.faces)
    print(f'   {mb.name:16s} {label:12s} +{n - _DBG.get(mb.name, 0):5d}')
    _DBG[mb.name] = n


def finish(mb, coll):
    """VMB → object met PBR-materialen; alles glad gearceerd met scherpe
    randen boven 40°."""
    o = to_object_veh(mb, coll)
    me = o.data
    for p in me.polygons:
        p.use_smooth = True
    try:
        me.set_sharp_from_angle(angle=math.radians(40))
    except (AttributeError, TypeError):
        pass
    return o


def sag_pts(p0, p1, sag, n=10):
    p0, p1 = Vector(p0), Vector(p1)
    return [p0 + (p1 - p0) * (i / n) - Vector((0, 0, sag * 4 * (i / n) * (1 - i / n))) for i in range(n + 1)]


def line(mb, pts, c=0x2b2b2b, r=0.006):
    tube(mb, pts, r, c, 'mat', segs=4)


# ------------------------------------------------------------------ wielen, licht
def wheel(mb, x, y, R, w, side, tyre=BAND, rim=CHROOM, rim_k='metal', cap=None, segs=14, rim_r=0.6):
    """Wiel met band en (wiel)dop; side = +1 dop naar +X, −1 naar −X."""
    mb.at((x, y, R), ry=90 if side > 0 else -90)
    h = w / 2
    rr = R * rim_r
    c = mb.xf @ Vector((0, 0, 0))
    if c.z < 0.5:   # alleen wielen op de grond geven vuil rond de wielkast
        mb.wheels.append((c.x, c.y, c.z))
    with S(mb, 'band', wheel=(mb.xf.inverted(), R, h, rr)):
        lathe(mb, [(0.0, -h), (R - 0.045, -h), (R, -h + 0.05), (R, h - 0.05), (R - 0.045, h), (rr, h)],
              tyre, 'mat', segs, close=False)
    with S(mb, 'lak' if rim_k == 'gloss' else 'alu'):   # velgen: geen roest
        lathe(mb, [(rr * 1.02, h - 0.01), (rr * 0.8, h + 0.03), (0.0, h + 0.05)], rim, rim_k, segs, close=True)
    if cap is not None:  # gekleurde naafdop
        with S(mb, 'chroom' if cap == CHROOM else 'lak'):
            lathe(mb, [(rr * 0.3, h + 0.04), (rr * 0.28, h + 0.07), (0.0, h + 0.075)], cap, 'gloss', 8, close=True)
    mb.pop()


def wheels(mb, W, axles, R, w=0.2, inset_x=0.12, **kw):
    for y in axles:
        for s in (-1, 1):
            wheel(mb, s * (W / 2 - inset_x), y, R, w, s, **kw)


def lamp(mb, center, nrm, r, c, k='gloss', rim=None, segs=10):
    """Ronde lamp (lens + optionele chromen ring) die naar nrm kijkt."""
    n = Vector(nrm).normalized()
    C = Vector(center)
    if rim is not None:
        cyl(mb, C - n * 0.02, C + n * 0.03, r * 1.18, r * 1.12, rim, 'metal', segs=segs)
    cyl(mb, C - n * 0.02, C + n * 0.045, r, r * 0.92, c, k, segs=segs)


# ------------------------------------------------------------------ vlaggen
def flag(mb, top, L, H, cell, nu=8, nv=2, dir=-1, amp=0.07, t=0.014, marks=(), droop=0.06, phase=0.0):
    """Wapperende vlag met de bovenhoek aan de mast in `top` (x, y, z); de vlag
    waait langs dir·Y (lengte L, hoogte H) en kijkt naar ±X (de weg).
    cell(u, v) → kleur van vakje (u = 0 aan de mast, v = 0 boven).
    marks = figuren die op beide zijden iets voor het doek liggen:
      ('disc', u, v, r, kleur)  ('band', u0, v0, u1, v1, breedte, kleur, lift)
      ('poly', [(u, v), ...], kleur)"""
    with S(mb, 'vlagstof'):
        _flag(mb, Vector(top), L, H, cell, nu, nv, dir, amp, t, marks, droop, phase)


def _flag(mb, T, L, H, cell, nu, nv, dir, amp, t, marks, droop, phase):
    n = Vector((1, 0, 0))
    al = Vector((0, dir, 0))

    def P(u, v, s=0.0):
        w = amp * math.sin(u * math.pi * 1.7 + phase) * (0.25 + 0.75 * u)
        return T + al * (u * L) + Vector((0, 0, -v * H - droop * u * u)) + n * (w + s)

    grid = {}
    for s in (1, -1):
        grid[s] = [[mb.v(P(i / nu, j / nv, s * t / 2)) for j in range(nv + 1)] for i in range(nu + 1)]
        for i in range(nu):
            for j in range(nv):
                g = grid[s]
                oface(mb, (g[i][j], g[i + 1][j], g[i + 1][j + 1], g[i][j + 1]), n * s,
                      cell((i + 0.5) / nu, (j + 0.5) / nv), 'mat', True)
    F, B = grid[1], grid[-1]
    for i in range(nu):   # boven- en onderrand
        oface(mb, (F[i][0], F[i + 1][0], B[i + 1][0], B[i][0]), (0, 0, 1), cell((i + 0.5) / nu, 0.01))
        oface(mb, (F[i][nv], F[i + 1][nv], B[i + 1][nv], B[i][nv]), (0, 0, -1), cell((i + 0.5) / nu, 0.99))
    for j in range(nv):   # mast- en vrije kant
        oface(mb, (F[0][j], F[0][j + 1], B[0][j + 1], B[0][j]), -al, cell(0.01, (j + 0.5) / nv))
        oface(mb, (F[nu][j], F[nu][j + 1], B[nu][j + 1], B[nu][j]), al, cell(0.99, (j + 0.5) / nv))

    for m in marks:
        for s in (1, -1):
            if m[0] == 'disc':
                _, u, v, r, c = m
                pts = [P(u + r * math.cos(2 * math.pi * a / 6) / L, v + r * math.sin(2 * math.pi * a / 6) / H,
                         s * (t / 2 + 0.008)) for a in range(6)]
                oface(mb, [mb.v(p) for p in pts], n * s, c, 'mat')
            elif m[0] == 'poly':
                _, uv, c = m
                oface(mb, [mb.v(P(u, v, s * (t / 2 + 0.008))) for u, v in uv], n * s, c, 'mat')
            else:
                _, u0, v0, u1, v1, wd, c, lift = m
                du, dv = (u1 - u0) * L, (v1 - v0) * H
                ln = math.hypot(du, dv)
                pu, pv = -dv / ln * wd / 2 / L, du / ln * wd / 2 / H
                k = 8
                prev = None
                for i in range(k + 1):
                    tt = i / k
                    uc, vc = u0 + (u1 - u0) * tt, v0 + (v1 - v0) * tt
                    a = (min(1, max(0, uc + pu)), min(1, max(0, vc + pv)))
                    b = (min(1, max(0, uc - pu)), min(1, max(0, vc - pv)))
                    cur = [mb.v(P(a[0], a[1], s * (t / 2 + lift))), mb.v(P(b[0], b[1], s * (t / 2 + lift)))]
                    if prev is not None:
                        oface(mb, (prev[0], prev[1], cur[1], cur[0]), n * s, c, 'mat')
                    prev = cur


def pole(mb, x, y, h, c=0xe8e8e8, r=0.028):
    cyl(mb, (x, y, 0), (x, y, h), r, r * 0.8, c, 'satin', segs=6)
    sphere(mb, (x, y, h + 0.03), 0.045, 0xd4b04a, 'metal', segs=6, rings=4)


# kleur-functies per vlag (u = 0 aan de mast, v = 0 boven)
def fl_fr(u, v):
    return 0x0a4fa8 if u < 1 / 3 else (0xf4f4f2 if u < 2 / 3 else 0xe23a32)


def fl_be(u, v):
    return 0x141414 if u < 1 / 3 else (0xf8d42a if u < 2 / 3 else 0xe0303a)


def fl_nl(u, v):
    return 0xb81e2c if v < 1 / 3 else (0xf4f4f2 if v < 2 / 3 else 0x22488f)


def fl_bzh(u, v):
    if u < 1 / 3 and v < 5 / 9:
        return 0xf4f4f2           # kanton (hermelijn)
    return 0x151515 if int(v * 9) % 2 == 0 else 0xf4f4f2


def fl_white(u, v):
    return 0xf6f6f4


def fl_red(u, v):
    return 0xd3262d


BZH_MARKS = [('poly', [(u - 0.025, v), (u, v - 0.05), (u + 0.025, v), (u, v + 0.07)], 0x151515)
             for u in (0.06, 0.165, 0.27) for v in (0.12, 0.33)] + \
            [('poly', [(u - 0.025, v), (u, v - 0.05), (u + 0.025, v), (u, v + 0.07)], 0x151515)
             for u in (0.11, 0.22) for v in (0.225, 0.435)]
EUSK_MARKS = [('band', 0, 0, 1, 1, 0.12, 0x0f8a3c, 0.007), ('band', 0, 1, 1, 0, 0.12, 0x0f8a3c, 0.007),
              ('band', 0.5, 0, 0.5, 1, 0.11, 0xf6f6f4, 0.013), ('band', 0, 0.5, 1, 0.5, 0.11, 0xf6f6f4, 0.013)]


def dots_marks(rows=3, cols=4, r=0.065, c=0xd3262d):
    out = []
    for j in range(rows):
        v = (j + 0.5) / rows
        for i in range(cols):
            u = (i + 0.25 + 0.5 * (j % 2)) / cols
            if u < 0.97:
                out.append(('disc', u, v, r, c))
    return out


# ------------------------------------------------------------------ fan-spul
JERSEY_TRUNK = [(-0.06, 0.0), (0.0, -0.045), (0.06, 0.0), (0.16, -0.03), (0.185, -0.1), (0.17, -0.5),
                (-0.17, -0.5), (-0.185, -0.1), (-0.16, -0.03)]
JERSEY_SLEEVE = [(0.155, -0.025), (0.31, -0.115), (0.255, -0.215), (0.182, -0.165)]
JERSEYS = [  # (romp, mouwen, borstband, stippen)
    (0xf6cf12, 0xf6cf12, None, None),          # gele trui
    (0x1fa246, 0x1fa246, None, None),          # groene trui
    (0xf6f6f2, 0xf6f6f2, None, 0xd3262d),      # bolletjestrui
    (0x1d4fa0, 0xf6f6f2, 0xf6f6f2, None),
    (0xf6f6f2, 0xf6f6f2, None, None),          # witte trui
    (0xd2232a, 0x1b1b1d, 0xf6f6f2, None),
    (0x5bb8e8, 0x1a2f5a, None, None),
    (0x1b1b1d, 0x1b1b1d, 0xf07a1a, None),
    (0xe8508c, 0xe8508c, 0x1b1b1d, None),
    (0xf6f6f2, 0xd2232a, 0x1d4fa0, None),
    (0x1e7a4a, 0xf6cf12, None, None),
]


def jersey(mb, top, design, s=0.85, roll=0.0):
    """Mini-koerstrui aan de lijn: hangpunt top, plat vlak naar +X."""
    body, sleeve, band, dots = design
    T = Vector(top)
    cr, sr = math.cos(math.radians(roll)), math.sin(math.radians(roll))

    def m(p, dx=0.0):
        y, z = p[0] * s, p[1] * s
        return T + Vector((dx, y * cr - z * sr, y * sr + z * cr))
    mb.ctx.append(dict(surf='vlagstof'))
    prism3(mb, [m(p) for p in JERSEY_TRUNK], 0.022, body, 'mat', nrm=(1, 0, 0), sides=False)
    for sg in (1, -1):
        prism3(mb, [m((sg * y, z)) for y, z in JERSEY_SLEEVE], 0.014, sleeve, 'mat', nrm=(1, 0, 0), sides=False)
    # borstband, stippen en kraag als stickers op de voorkant (+X)
    X = (1, 0, 0)
    if band is not None:
        decal(mb, [m(p, 0.017) for p in ((-0.17, -0.2), (0.17, -0.2), (0.17, -0.29), (-0.17, -0.29))], X, band)
    if dots is not None:
        for y, z in ((-0.09, -0.13), (0.08, -0.17), (-0.03, -0.27), (0.1, -0.36), (-0.11, -0.4), (0.02, -0.44),
                     (0.24, -0.13), (-0.24, -0.13)):
            decal(mb, [m((y + 0.03 * math.cos(a * math.pi / 3), z + 0.03 * math.sin(a * math.pi / 3)), 0.017)
                       for a in range(6)], X, dots)
    decal(mb, [m(p, 0.017) for p in ((-0.06, 0.0), (0.0, -0.045), (0.06, 0.0), (0.0, -0.07))], X,
          shade(body, 0.6) if body != 0xf6f6f2 else 0x1b1b1d)
    mb.ctx.pop()


def jersey_line(mb, p0, p1, sag, designs, s=0.85, seed=1):
    pts = sag_pts(p0, p1, sag, 12)
    line(mb, pts, 0xf2f2f2, 0.005)
    rnd = random.Random(seed)
    n = len(designs)
    for i, d in enumerate(designs):
        t = (i + 0.5) / n
        p = Vector(p0) + (Vector(p1) - Vector(p0)) * t - Vector((0, 0, sag * 4 * t * (1 - t)))
        # om-en-om iets verder naar voren: overlappende mouwen geven geen z-fighting
        jersey(mb, p + Vector((0.012 + 0.014 * (i % 2), 0, 0)), d, s, roll=rnd.uniform(-5, 5))


def pennant_line(mb, p0, p1, sag, cols, size=(0.24, 0.32), gap=0.36):
    """Vlaggetjeslijn met driehoekige wimpels (vlak loodrecht op de lijn)."""
    P0, P1 = Vector(p0), Vector(p1)
    pts = sag_pts(P0, P1, sag, 12)
    line(mb, pts, 0xf2f2f2, 0.005)
    d = (P1 - P0)
    ln = d.length
    d.normalize()
    nrm = d.cross(Vector((0, 0, 1))).normalized()
    if nrm.x < 0:
        nrm = -nrm
    n = int(ln / gap)
    for i in range(n):
        t0 = (i + 0.5) / n - size[0] / 2 / ln
        t1 = t0 + size[0] / ln

        def at(t):
            return P0 + (P1 - P0) * t - Vector((0, 0, sag * 4 * t * (1 - t) + 0.005))
        a, b = at(t0), at(t1)
        c = (a + b) / 2 - Vector((0, 0, size[1]))
        with S(mb, 'vlagstof'):
            prism3(mb, [a, b, c], 0.01, cols[i % len(cols)], 'mat', nrm=nrm)


def chair(mb, x, y, rz=0.0, fabric=0x2a5ea8, frame=0x2b2b2e):
    """Opvouwbare campingstoel; de zitting kijkt naar lokaal +X."""
    mb.at((x, y, 0), rz=rz)
    for sy in (-1, 1):
        cyl(mb, (0.25, sy * 0.25, 0), (0.2, sy * 0.25, 0.63), 0.012, None, frame, 'satin', segs=5)
        cyl(mb, (-0.25, sy * 0.25, 0), (-0.3, sy * 0.25, 0.96), 0.012, None, frame, 'satin', segs=5)
        cyl(mb, (0.25, sy * 0.25, 0.02), (-0.25, sy * 0.25, 0.02), 0.01, None, frame, 'satin', segs=4)
        with S(mb, 'stoelstof'):
            box(mb, (-0.22, sy * 0.25 - 0.03, 0.62), (0.26, sy * 0.25 + 0.03, 0.65), fabric, 'mat')
    # zitting (iets doorhangend) en rugleuning
    with S(mb, 'stoelstof'):
        prism3(mb, [(0.23, -0.23, 0.45), (0.23, 0.23, 0.45), (-0.22, 0.23, 0.41), (-0.22, -0.23, 0.41)], 0.03,
               fabric)
        prism3(mb, [(-0.22, -0.24, 0.43), (-0.22, 0.24, 0.43), (-0.3, 0.24, 0.94), (-0.3, -0.24, 0.94)], 0.03,
               fabric)
    mb.pop()


def table(mb, x, y, w=0.9, d=0.6, h=0.72, top=0xeeeeea, leg=0x9aa0a6, rz=0.0):
    """Klaptafel: blad + vier poten."""
    mb.at((x, y, 0), rz=rz)
    box(mb, (-d / 2, -w / 2, h - 0.03), (d / 2, w / 2, h), top, 'satin')
    for sx in (-1, 1):
        for sy in (-1, 1):
            cyl(mb, (sx * (d / 2 - 0.06), sy * (w / 2 - 0.06), 0), (sx * (d / 2 - 0.06), sy * (w / 2 - 0.06), h - 0.03),
                0.014, None, leg, 'satin', segs=5)
    mb.pop()


def cooler(mb, x, y, rz=0.0, body=0x2e7fc4, lid=0xf2f2f0):
    mb.at((x, y, 0), rz=rz)
    box(mb, (-0.22, -0.32, 0.0), (0.22, 0.32, 0.36), body, 'satin')
    box(mb, (-0.235, -0.335, 0.36), (0.235, 0.335, 0.43), lid, 'satin')
    cyl(mb, (0.0, -0.2, 0.43), (0.0, 0.2, 0.43), 0.02, None, lid, 'satin', segs=5)
    mb.pop()


def crate(mb, x, y, z=0.0, c=0xf2c21a, rz=0.0):
    """Bierkrat met donkere 'flessenhalzen'-rij bovenop."""
    mb.at((x, y, z), rz=rz)
    box(mb, (-0.2, -0.15, 0), (0.2, 0.15, 0.28), c, 'satin')
    for i in range(3):
        cbox(mb, (-0.12 + i * 0.12, 0, 0.29), (0.07, 0.24, 0.02), 0x3b2412, 'gloss')
    cbox(mb, (0.0, 0.0, 0.2), (0.42, 0.1, 0.035), shade(c, 0.6), 'satin')
    mb.pop()


def awning(mb, x0, y0, y1, z0, depth, drop, cols, strip=0.3, valance=0.16, case=0xd9dadc, pole_c=0x8e9399):
    """Uitgerolde luifel aan de +X-flank: cassette op x0/z0, doek tot depth
    verder en drop lager, gestreept langs Y, met zoom en twee steunpalen."""
    n = max(2, int(round((y1 - y0) / strip)))
    dy = (y1 - y0) / n
    xa, za = x0 + depth, z0 - drop
    poly = [(x0, z0), (xa, za), (xa, za - 0.02), (x0, z0 - 0.02)]
    for i in range(n):
        c = cols[i % len(cols)]
        with S(mb, 'doek'):
            extrude(mb, poly, y0 + i * dy, y0 + (i + 1) * dy, c, 'mat', axis='y')
            extrude(mb, [(xa, za), (xa + 0.02, za), (xa + 0.02, za - valance), (xa, za - valance)],
                    y0 + i * dy, y0 + (i + 1) * dy, c, 'mat', axis='y')
    cyl(mb, (x0 + 0.02, y0 - 0.05, z0 + 0.02), (x0 + 0.02, y1 + 0.05, z0 + 0.02), 0.075, None, case, 'satin',
        segs=8, ry=0.06)
    cyl(mb, (xa + 0.03, y0, za - 0.03), (xa + 0.03, y1, za - 0.03), 0.025, None, pole_c, 'satin', segs=6)
    for y in (y0 + 0.05, y1 - 0.05):
        cyl(mb, (xa + 0.03, y, za - 0.03), (xa + 0.1, y, 0.0), 0.02, None, pole_c, 'satin', segs=6)


def gazebo(mb, x, y, size=3.0, h=2.05, peak=0.7, roof=0xf5c518, val=0xf6f6f2, leg=0xc8ccd0):
    """Partytent: vier poten, piramidedak (dubbelzijdig) en een zoom."""
    s = size / 2
    for sx in (-1, 1):
        for sy in (-1, 1):
            cbox(mb, (x + sx * (s - 0.03), y + sy * (s - 0.03), h / 2), (0.04, 0.04, h), leg, 'satin')
    A = Vector((x, y, h + peak))
    C = [Vector((x + a * s, y + b * s, h)) for a, b in ((-1, -1), (1, -1), (1, 1), (-1, 1))]
    for i in range(4):
        a, b = C[i], C[(i + 1) % 4]
        out = ((a + b) / 2 - Vector((x, y, h))).normalized() + Vector((0, 0, 1))
        oface(mb, [mb.v(a), mb.v(b), mb.v(A)], out, roof, 'mat')
        oface(mb, [mb.v(a - Vector((0, 0, 0.02))), mb.v(b - Vector((0, 0, 0.02))), mb.v(A - Vector((0, 0, 0.02)))],
              -out, shade(roof, 0.85), 'mat')
        # zoom
        mid = (a + b) / 2 - Vector((x, y, h))
        o = mid.normalized() * 0.012
        prism3(mb, [a + o, b + o, b + o - Vector((0, 0, 0.24)), a + o - Vector((0, 0, 0.24))], 0.012, val, 'mat',
               nrm=mid.normalized())
    for i in range(4):   # dakrand-buizen
        a, b = C[i], C[(i + 1) % 4]
        cyl(mb, a - Vector((0, 0, 0.03)), b - Vector((0, 0, 0.03)), 0.02, None, leg, 'satin', segs=5)


def parasol(mb, x, y, h=2.25, R=1.25, cols=(0xf07a1a, 0xf6f2e6), ribs=8):
    cyl(mb, (x, y, 0), (x, y, h + 0.15), 0.022, None, 0xe8e8e8, 'satin', segs=6)
    cyl(mb, (x, y, 0), (x, y, 0.06), 0.25, None, 0x3a3a3a, 'satin', segs=10)

    def c(p):
        a = math.atan2(p.y - y, p.x - x) % (2 * math.pi)
        return cols[int(a / (2 * math.pi / ribs)) % len(cols)]
    # boven- en onderkant van het doek (lathe: profiel van rand naar top)
    lathe(mb, [(R, h - 0.32), (R * 0.55, h - 0.1), (0.04, h + 0.02)], c, 'mat', ribs * 2, False, (x, y, 0),
          close=False)
    lathe(mb, [(0.04, h - 0.0), (R * 0.55, h - 0.12), (R, h - 0.34)], lambda p: shade(c(p), 0.85), 'mat',
          ribs * 2, False, (x, y, 0), close=False)
    sphere(mb, (x, y, h + 0.06), 0.06, cols[0], 'mat', segs=6, rings=4)


def bike(mb, frame_c=0xc8202a, accent=0xf6f6f2, metal=0xc0c4c8):
    """Simpele koersfiets: wielen in het lokale Y-Z-vlak, voorwiel op +Y,
    oorsprong op de grond midden tussen de wielen. Buizen zonder doppen
    (de uiteinden zitten in andere buizen) om driehoeken te sparen."""
    R = 0.34
    nc = (False, False)
    old_paint, mb.paint = mb.paint, 'lak'
    for yw in (-0.5, 0.5):
        with S(mb, 'rubber'):
            torus(mb, (0, yw, R), (1, 0, 0), R - 0.016, 0.016, BAND, 'mat', 12, 3)
        torus(mb, (0, yw, R), (1, 0, 0), R - 0.045, 0.011, metal, 'metal', 12, 3)
        cyl(mb, (-0.045, yw, R), (0.045, yw, R), 0.02, None, metal, 'metal', segs=5)
        for a in (30, 150):   # spaken-suggestie
            ca, sa = math.cos(math.radians(a)), math.sin(math.radians(a))
            cyl(mb, (0, yw - ca * 0.29, R - sa * 0.29), (0, yw + ca * 0.29, R + sa * 0.29), 0.004, None, metal,
                'metal', segs=3, caps=nc)
    Hr, Hf = (-0.5, R), (0.5, R)
    BB, ST, HT, HB = (-0.06, 0.27), (-0.18, 0.84), (0.36, 0.83), (0.40, 0.68)

    def p(a, x=0.0):
        return (x, a[0], a[1])
    for a, b, r in ((ST, HT, 0.014), (BB, HB, 0.017), (BB, ST, 0.015), (HB, HT, 0.018)):
        cyl(mb, p(a), p(b), r, None, frame_c, 'gloss', segs=5, caps=nc)
    for sx in (-1, 1):
        cyl(mb, p(BB, sx * 0.02), p(Hr, sx * 0.05), 0.009, None, frame_c, 'gloss', segs=4, caps=nc)
        cyl(mb, p((ST[0], ST[1] - 0.03), sx * 0.02), p(Hr, sx * 0.05), 0.008, None, frame_c, 'gloss', segs=4,
            caps=nc)
        tube(mb, [p(HB, sx * 0.02), p((0.45, 0.5), sx * 0.045), p(Hf, sx * 0.045)], 0.01, frame_c, 'gloss', segs=4,
             caps=nc)
    cyl(mb, p(ST), p((-0.205, 0.93)), 0.011, None, metal, 'metal', segs=4, caps=nc)
    cbox(mb, (0, -0.215, 0.945), (0.07, 0.25, 0.035), 0x1b1b1d, 'satin')
    cyl(mb, p(HT), p((0.45, 0.87)), 0.012, None, metal, 'metal', segs=4, caps=nc)
    cyl(mb, (-0.2, 0.45, 0.87), (0.2, 0.45, 0.87), 0.012, None, accent, 'satin', segs=4, caps=nc)
    for sx in (-1, 1):
        tube(mb, [(sx * 0.2, 0.45, 0.87), (sx * 0.2, 0.54, 0.82), (sx * 0.2, 0.48, 0.745)],
             0.012, accent, 'satin', segs=4, caps=nc)
    cyl(mb, (0.06, BB[0], BB[1]), (0.075, BB[0], BB[1]), 0.1, None, metal, 'metal', segs=8)
    mb.paint = old_paint


def flagpole_with(mb, x, y, h, flags):
    """Mast met één of meer vlaggen: flags = [(L, H, cell, nu, nv, marks, zoff)]."""
    pole(mb, x, y, h)
    for i, (L, H, cell, nu, nv, marks, zoff) in enumerate(flags):
        flag(mb, (x, y - 0.03, h - 0.08 - zoff), L, H, cell, nu, nv, -1, marks=marks, phase=0.6 * i + x * 0.3)


# ================================================================== V01 camper
def build_camper(coll):
    """Moderne witte halfintegraal-camper (7 m) met fanaankleding."""
    mb = VMB('V01_camper', glass_q=(0, 1))
    W, r = 2.3, 0.2
    R, zw, zb = 0.37, 0.37, 0.42
    yf, yr = 2.5, -0.95
    Ra = 0.47
    upper = [((-3.5, zb), 0.08), ((-3.5, 2.98), 0.15), ((1.0, 2.98), 0.6), ((2.45, 2.30), 0.25),
             ((3.05, 1.35), 0.15), ((3.45, 1.10), 0.18), ((3.52, 0.50), 0.1), ((3.42, zb), 0.0)]
    bottom = arch(yf, zw, Ra, zb) + arch(yr, zw, Ra, zb)
    pts = [p for p, _ in upper] + bottom
    rad = [q for _, q in upper] + [0.0] * len(bottom)
    prof = fillet(pts, rad, 4)

    def col(y, z):
        if z < zw + Ra + 0.05 and min(abs(y - yf), abs(y - yr)) < Ra + 0.04 and z > zb + 0.01:
            return 0x2b2d30
        if z < 0.62:
            return 0x6f7378 if y > 3.2 else 0xc4c8cc
        return WIT
    P, flat = rbody(mb, prof, W, r, col, 'gloss', zones=[(0.0, 0.62, 0xc4c8cc), (0.62, 4.0, WIT)])
    dbg(mb, 'romp')

    # voorruit met zwarte rand, grille, bumper, koplampen
    Pw = insert_levels(P, [1.42, 1.5, 2.15, 2.22])
    prof_strip(mb, Pw, lambda y, z: 1.42 <= z <= 2.22 and y > 2.3, 0.003, 0.012, -W / 2 + 0.09, W / 2 - 0.09,
               ZWART, 'satin')
    prof_strip(mb, Pw, lambda y, z: 1.5 <= z <= 2.15 and y > 2.3, 0.012, 0.012, -W / 2 + 0.16, W / 2 - 0.16,
               GLAS, 'glass')
    yfr = yspan(P, 0.8)[1]
    cbox(mb, (0, yfr + 0.01, 0.82), (1.1, 0.06, 0.26), 0x2a2c30, 'satin')
    for i in range(3):
        cbox(mb, (0, yfr + 0.045, 0.74 + i * 0.08), (1.0, 0.02, 0.025), 0x55595e, 'satin')
    cyl(mb, (-W / 2 + 0.05, yspan(P, 0.55)[1] + 0.02, 0.55), (W / 2 - 0.05, yspan(P, 0.55)[1] + 0.02, 0.55),
        0.09, None, 0x55595e, 'satin', segs=8, ex=4, ry=0.13)
    for s in (-1, 1):
        y1 = yspan(P, 1.0)[1]
        prism3(mb, [(s * 0.62, y1 - 0.02, 0.92), (s * 0.95, y1 - 0.05, 0.94), (s * 0.95, y1 - 0.06, 1.06),
                    (s * 0.62, y1 - 0.03, 1.02)], 0.06, 0xe9eef2, 'glass', nrm=(0, 1, 0.2))
    dbg(mb, 'front')
    # spiegels
    for s in (-1, 1):
        tube(mb, [(s * (W / 2 - 0.02), 2.62, 1.95), (s * (W / 2 + 0.2), 2.85, 2.05), (s * (W / 2 + 0.24), 3.05, 1.98)],
             0.018, ZWART, 'satin', segs=5)
        cbox(mb, (s * (W / 2 + 0.25), 3.07, 1.82), (0.08, 0.14, 0.32), ZWART, 'satin')
    # achterkant: lichten en fietsendrager met twee fietsen
    yb = -3.5
    for s in (-1, 1):
        box(mb, (s * (W / 2 - 0.05) - 0.07, yb - 0.03, 0.6), (s * (W / 2 - 0.05) + 0.07, yb + 0.02, 1.25),
            0xc0262c, 'gloss')
    cyl(mb, (-W / 2 + 0.1, yb - 0.04, 0.5), (W / 2 - 0.1, yb - 0.04, 0.5), 0.06, None, 0x55595e, 'satin', segs=8,
        ex=4, ry=0.09)
    for s in (-1, 1):
        cyl(mb, (s * 0.55, yb - 0.04, 0.6), (s * 0.55, yb - 0.04, 2.25), 0.025, None, 0x2b2b2e, 'satin', segs=6)
    for yy in (yb - 0.25, yb - 0.5):
        box(mb, (-0.85, yy - 0.04, 0.88), (0.85, yy + 0.04, 0.92), 0x2b2b2e, 'satin')
        cyl(mb, (-0.55, yb, 0.9), (-0.55, yy, 0.9), 0.02, None, 0x2b2b2e, 'satin', segs=5)
        cyl(mb, (0.55, yb, 0.9), (0.55, yy, 0.9), 0.02, None, 0x2b2b2e, 'satin', segs=5)
    for yy, fc in ((yb - 0.25, 0x1d6fd0), (yb - 0.5, 0xf6f6f2)):
        mb.at((0, yy, 0.56), rz=90)
        bike(mb, fc, 0x1b1b1d)
        mb.pop()
    cbox(mb, (0, yb - 0.04, 2.2), (1.2, 0.05, 0.05), 0x2b2b2e, 'satin')
    dbg(mb, 'achter+fiets')
    # dak: twee dakluiken, airco, zonnepaneel
    for y, sz in ((1.3, 0.55), (-1.4, 0.45)):
        cbox(mb, (0.2, y, 3.0), (sz + 0.1, sz + 0.1, 0.06), 0xe2e2de, 'satin')
        prism3(mb, [(0.2 - sz / 2, y - sz / 2, 3.05), (0.2 + sz / 2, y - sz / 2, 3.05),
                    (0.2 + sz / 2, y + sz / 2, 3.12), (0.2 - sz / 2, y + sz / 2, 3.12)], 0.03, 0x3a4048, 'glass')
    cbox(mb, (-0.3, -0.3, 3.1), (0.8, 0.9, 0.22), 0xeeeeea, 'satin')
    prism3(mb, [(-0.85, -3.2, 3.02), (0.35, -3.2, 3.02), (0.35, -2.1, 3.02), (-0.85, -2.1, 3.02)], 0.04,
           0x1c2a4a, 'glass', nrm=(0, 0, 1))

    dbg(mb, 'dak')
    # ramen, deur en swooshes op beide flanken
    for s in (-1, 1):
        # cabineraam (volgt de schuine voorruit)
        cw = [(1.95, 1.4)]
        for z in (1.4, 1.7, 2.0):
            cw.append((yspan(flat, z)[1] - 0.1, z))
        cw.append((1.95, 2.0))
        side_window(mb, s, W, 0, 0, 0, 0, poly=fillet(dedupe(cw), 0.05, 2), q=(0, 0))
        # cabinedeur-naad
        side_panel(mb, s, [(1.85, 0.7), (1.88, 0.7), (1.88, 2.05), (1.85, 2.05)], W, 0.0, 0.016, 0x8a8e93)
        if s > 0:
            side_window(mb, s, W, 0.55, 1.45, 1.55, 2.2, 0.06)
            side_window(mb, s, W, -2.55, -1.55, 1.55, 2.2, 0.06)
            # entreedeur: naden, raampje, greep, opstap
            for a, b in (((-0.58, 0.62), (-0.55, 2.55)), ((0.1, 0.62), (0.13, 2.55)), ((-0.58, 2.52), (0.13, 2.55))):
                side_panel(mb, s, rrect(a[0], b[0], a[1], b[1], 0.0), W, 0.0, 0.02, 0x8a8e93)
            side_window(mb, s, W, -0.45, 0.0, 1.75, 2.3, 0.05, fw=0.025)
            side_panel(mb, s, rrect(-0.02, 0.06, 1.3, 1.36, 0.0), W, 0.0, 0.035, 0x5a5e63, 'satin')
            cbox(mb, (W / 2 + 0.15, -0.22, 0.38), (0.32, 0.6, 0.05), 0x8a8e93, 'satin')
        else:
            side_window(mb, s, W, 0.2, 1.4, 1.55, 2.2, 0.06)
            side_window(mb, s, W, -2.3, -1.5, 1.6, 2.15, 0.06)
            for y0, y1, z0, z1 in ((-0.6, 0.2, 0.7, 1.05), (-3.15, -2.6, 0.7, 1.2)):  # serviceluiken
                side_panel(mb, s, rrect(y0, y1, z0, z1, 0.04), W, 0.0, 0.016, 0xd6d8da, 'satin')
        # swooshes: antraciet + grijs, schuin oplopend naar achter
        sw_top, sw_bot = [], []
        for i in range(11):
            t = i / 10
            y = 2.15 - 5.4 * t
            zc = 1.22 + 0.03 * t + 1.1 * max(0.0, (t - 0.82) / 0.18) ** 2
            th = 0.03 + 0.2 * t
            sw_top.append((y, zc + th / 2))
            sw_bot.append((y, zc - th / 2))
        side_panel(mb, s, sw_top + sw_bot[::-1], W, 0.0, 0.012, 0x3a3d42, 'satin')
        g_top, g_bot = [], []
        for i in range(8):
            t = i / 7
            y = 1.4 - 4.6 * t
            zc = 1.42 + 0.02 * t + 1.0 * max(0.0, (t - 0.78) / 0.22) ** 2
            th = 0.02 + 0.05 * t
            g_top.append((y, zc + th / 2))
            g_bot.append((y, zc - th / 2))
        side_panel(mb, s, g_top + g_bot[::-1], W, 0.0, 0.012, 0x9a9ea4, 'satin')

    dbg(mb, 'flanken')
    wheels(mb, W, (yf, yr), R, 0.22, inset_x=0.16, rim=0xd2d5d9, rim_k='satin', segs=12)

    dbg(mb, 'wielen')
    # ---- fanaankleding aan de +X-kant
    xs = W / 2
    awning(mb, xs + 0.04, -2.75, 0.95, 2.86, 2.45, 0.6, (0x2f6fb5, 0xf2f2f0), strip=0.41)
    dbg(mb, 'luifel')
    jersey_line(mb, (xs + 0.07, 2.3, 2.5), (xs + 0.07, -3.4, 2.5), 0.38, JERSEYS[:10], 0.95, seed=3)
    dbg(mb, 'truien')
    table(mb, xs + 1.35, -1.1, 0.9, 0.6)
    chair(mb, xs + 1.45, -2.05, rz=15, fabric=0x2a5ea8)
    chair(mb, xs + 2.05, -0.05, rz=-25, fabric=0xd8232a)
    cooler(mb, xs + 0.6, -2.3, rz=10)
    dbg(mb, 'meubels')
    flagpole_with(mb, xs + 3.2, 3.1, 5.2, [(1.2, 0.8, fl_fr, 6, 1, (), 0.0),
                                           (1.0, 0.7, fl_white, 6, 1, dots_marks(3, 4, 0.06), 0.95)])
    flagpole_with(mb, xs + 3.3, -0.3, 4.8, [(1.35, 0.9, fl_bzh, 6, 9, BZH_MARKS, 0.0)])
    flagpole_with(mb, xs + 3.2, -3.0, 5.0, [(1.25, 0.8, fl_red, 6, 1, EUSK_MARKS, 0.0)])
    dbg(mb, 'vlaggen')
    return finish(mb, coll)


# ================================================================== V02 retrobus
def build_retrobus(coll):
    """Oranje jaren-70 busje (4,5 m) met opgeklapt hefdak."""
    mb = VMB('V02_retrobus', paint='lak_oud', glass_q=(1, 0))
    W, r = 1.78, 0.24
    R, zw, zb = 0.33, 0.33, 0.37
    yf, yr, Ra = 1.5, -0.95, 0.4
    upper = [((-2.25, zb), 0.12), ((-2.22, 1.96), 0.35), ((1.55, 1.98), 0.45), ((2.12, 1.72), 0.12),
             ((2.22, 1.18), 0.25), ((2.28, 0.62), 0.18), ((2.18, zb), 0.0)]
    bottom = arch(yf, zw, Ra, zb) + arch(yr, zw, Ra, zb)
    prof = fillet([p for p, _ in upper] + bottom, [q for _, q in upper] + [0.0] * len(bottom), 5)
    zones = [(0.0, 0.5, CREME), (0.5, 1.68, ORANJE), (1.68, 3.0, CREME)]

    def col(y, z):
        if z < zw + Ra + 0.05 and min(abs(y - yf), abs(y - yr)) < Ra + 0.04 and z > zb + 0.01:
            return 0x2b2d30
        return CREME if z < 0.5 or z >= 1.68 else ORANJE
    P, flat = rbody(mb, prof, W, r, col, 'gloss', zones=zones)

    # gedeelde voorruit
    Pw = insert_levels(P, [1.2, 1.25, 1.66, 1.71])
    for s in (-1, 1):
        x0, x1 = sorted((s * 0.02, s * (W / 2 - 0.2)))
        prof_strip(mb, Pw, lambda y, z: 1.2 <= z <= 1.71 and y > 1.8, 0.003, 0.012, x0, x1, ZWART, 'satin')
        x0, x1 = sorted((s * 0.06, s * (W / 2 - 0.25)))
        prof_strip(mb, Pw, lambda y, z: 1.25 <= z <= 1.66 and y > 1.8, 0.012, 0.012, x0, x1, GLAS, 'glass')
    # V-neus (crème), ronde koplampen, reservewiel, chromen bumpers
    def ynose(z):
        return yspan(P, z)[1]
    vp = [(-0.66, 1.14), (0.66, 1.14), (0.0, 0.84)]
    prism3(mb, [(x, ynose(z) + 0.012, z) for x, z in vp], 0.01, CREME, 'gloss', nrm=(0, 1, 0.05))
    for s in (-1, 1):
        lamp(mb, (s * 0.6, ynose(0.86) + 0.0, 0.86), (0, 1, 0.05), 0.09, 0xf4f0dc, 'glass', rim=CHROOM)
        lamp(mb, (s * 0.6, ynose(1.04) + 0.0, 1.04), (0, 1, 0.05), 0.03, 0xf0a020, 'gloss')
    yn = ynose(0.6)
    mb.at((0, yn + 0.14, 0.6), rz=90)
    mb.at((0, 0, -0.3))
    wheel(mb, 0, 0, 0.3, 0.18, 1, rim=CREME, rim_k='gloss', cap=CHROOM)
    mb.pop()
    mb.pop()
    cbox(mb, (0, yn + 0.03, 0.6), (0.12, 0.08, 0.12), 0x3a3a3a, 'satin')
    for yb, sg in ((ynose(0.45) + 0.08, 1), (-2.25 - 0.07, -1)):
        cyl(mb, (-W / 2 - 0.02, yb, 0.45), (W / 2 + 0.02, yb, 0.45), 0.045, None, CHROOM, 'gloss', segs=8, ex=4,
            ry=0.07)
        for s in (-1, 1):
            cyl(mb, (s * 0.45, yb, 0.45), (s * 0.45, yb, 0.68), 0.025, None, CHROOM, 'gloss', segs=6)
    # achterkant: raam, lichten, ventilatieroosters
    Pr = insert_levels(P, [1.22, 1.62])
    prof_strip(mb, Pr, lambda y, z: 1.22 <= z <= 1.62 and y < -2.0, 0.008, 0.014, -0.55, 0.55, GLAS, 'glass')
    for s in (-1, 1):
        box(mb, (s * 0.66 - 0.07, -2.3, 0.62), (s * 0.66 + 0.07, -2.22, 0.88), 0xc0262c, 'gloss')
    # zijkanten
    for s in (-1, 1):
        cw = [(1.45, 1.22)] + [(yspan(flat, z)[1] - 0.06, z) for z in (1.22, 1.45, 1.65)] + [(1.45, 1.65)]
        side_window(mb, s, W, 0, 0, 0, 0, poly=fillet(dedupe(cw), 0.04, 2), fw=0.03, q=(0, 0))
        side_panel(mb, s, rrect(1.36, 1.39, 0.55, 1.7, 0.0), W, 0.0, 0.016, 0x8a5a2a)
        for y0, y1 in ((-1.95, -1.2), (-1.05, -0.2), (0.0, 0.85) if s > 0 else (-0.05, 1.2)):
            side_window(mb, s, W, y0, y1, 1.22, 1.62, 0.07, fw=0.03)
        for i in range(5):   # motorroosters
            side_panel(mb, s, rrect(-2.0 + i * 0.07, -1.97 + i * 0.07, 1.68, 1.84, 0.0), W, 0.0, 0.014, 0x2b2b2b)
        cbox(mb, (s * (W / 2 + 0.03), -0.6, 1.17), (0.03, 3.0, 0.025), CHROOM, 'gloss')
        # spiegel
        tube(mb, [(s * (W / 2 - 0.02), 1.65, 1.45), (s * (W / 2 + 0.16), 1.85, 1.5)], 0.012, CHROOM, 'gloss', segs=5)
        cyl(mb, (s * (W / 2 + 0.16), 1.85, 1.5), (s * (W / 2 + 0.16), 1.83, 1.5), 0.07, None, CHROOM, 'gloss',
            segs=8)
    # dubbele schuifdeur-naden aan +X
    for a, b in (((-0.1, 0.5), (-0.07, 1.68)), ((0.43, 0.5), (0.46, 1.68)), ((0.95, 0.5), (0.98, 1.68))):
        side_panel(mb, 1, rrect(a[0], b[0], a[1], b[1], 0.0), W, 0.0, 0.016, 0x8a5a2a)
    for y in (0.36, 0.53):
        side_panel(mb, 1, rrect(y - 0.05, y + 0.05, 1.02, 1.06, 0.0), W, 0.0, 0.03, CHROOM, 'gloss')
    wheels(mb, W, (yf, yr), R, 0.19, inset_x=0.12, rim=CREME, rim_k='gloss', cap=CHROOM)

    # hefdak: scharnier voor, achterkant omhoog; oranje/crème canvas
    ztop = 1.98
    yh, yt, lift = 1.3, -2.0, 0.88
    cbox(mb, (0, (yh + yt) / 2, ztop + 0.02), (1.62, yh - yt + 0.12, 0.05), WIT, 'satin')
    canvas = [(yh, ztop), (yt, ztop), (yt, ztop + lift)]
    with S(mb, 'doek'):
        extrude(mb, canvas, -0.72, 0.72, 0xe8862a, 'mat', axis='x')
    for s in (-1, 1):
        # crème raampanelen in het canvas (binnen de driehoek)
        side_panel(mb, s, [(-1.7, 2.08), (-0.9, 2.08), (-0.9, 2.47), (-1.7, 2.69)], 1.44, 0.0, 0.012, CREME, 'mat')
    ang = math.degrees(math.atan2(lift, yh - yt))
    mb.at((0, yh, ztop + 0.02), rx=ang)
    box(mb, (-0.82, yt - yh - 0.08, 0.0), (0.82, 0.12, 0.08), WIT, 'satin')
    mb.pop()

    # ---- aankleding: crème luifel, stoelen, waslijn, Belgische vlag
    xs = W / 2
    awning(mb, xs + 0.03, -1.7, 0.9, 1.92, 1.8, 0.22, (CREME, CREME, 0xf6efd9), strip=0.32, valance=0.14)
    extrude(mb, [(xs + 1.83, 1.70 - 0.14), (xs + 1.86, 1.70 - 0.14), (xs + 1.86, 1.70 - 0.1), (xs + 1.83, 1.70 - 0.1)],
            -1.7, 0.9, ORANJE, 'mat', axis='y')
    chair(mb, xs + 1.0, -0.9, rz=10, fabric=0x2e8a57)
    chair(mb, xs + 1.15, 0.1, rz=-15, fabric=ORANJE)
    table(mb, xs + 1.1, -0.4, 0.6, 0.5, 0.6, top=0xf2efe6)
    # waslijn tussen twee paaltjes
    p0, p1 = Vector((xs + 2.7, 1.6, 1.75)), Vector((xs + 2.7, -2.0, 1.75))
    for p in (p0, p1):
        cyl(mb, (p.x, p.y, 0), (p.x, p.y, p.z + 0.05), 0.02, None, 0x8e9399, 'satin', segs=5)
    line(mb, sag_pts(p0, p1, 0.18, 10), 0xf2f2f2, 0.005)
    clothes = [('shirt', 0xf6cf12), ('sok', 0xf6f6f2), ('broek', 0x1b1b1d), ('shirt', 0x2e7fc4), ('sok', 0xd8232a),
               ('handdoek', 0xe8508c), ('shirt', 0xf6f6f2), ('broek', 0x1b1b1d)]
    for i, (kind, c) in enumerate(clothes):
        t = (i + 0.6) / (len(clothes) + 0.4)
        p = p0 + (p1 - p0) * t - Vector((0, 0, 0.18 * 4 * t * (1 - t)))
        if kind == 'shirt':
            jersey(mb, p + Vector((0.01, 0, 0)), (c, c, None, None), 0.75)
        elif kind == 'sok':
            prism3(mb, [p + Vector((0, -0.04, 0)), p + Vector((0, 0.04, 0)), p + Vector((0, 0.04, -0.22)),
                        p + Vector((0, 0.11, -0.27)), p + Vector((0, 0.11, -0.32)), p + Vector((0, -0.04, -0.3))],
                   0.012, c, 'mat', nrm=(1, 0, 0))
        elif kind == 'broek':
            prism3(mb, [p + Vector((0, -0.17, 0)), p + Vector((0, 0.17, 0)), p + Vector((0, 0.18, -0.42)),
                        p + Vector((0, 0.03, -0.42)), p + Vector((0, 0.0, -0.22)), p + Vector((0, -0.03, -0.42)),
                        p + Vector((0, -0.18, -0.42))], 0.016, c, 'mat', nrm=(1, 0, 0))
        else:
            prism3(mb, [p + Vector((0, -0.2, 0)), p + Vector((0, 0.2, 0)), p + Vector((0, 0.2, -0.6)),
                        p + Vector((0, -0.2, -0.6))], 0.014, c, 'mat', nrm=(1, 0, 0))
    flagpole_with(mb, xs + 3.3, 2.0, 4.2, [(1.1, 0.75, fl_be, 6, 1, (), 0.0)])
    return finish(mb, coll)


# ================================================================== V03 caravan
def build_caravan(coll):
    """Retro eitjescaravan (4 m incl. dissel), crème met oranje bies."""
    mb = VMB('V03_caravan', glass_q=(1, 0))
    W, r = 1.95, 0.34
    R, zw, zb = 0.29, 0.29, 0.38
    ya, Ra = -0.45, 0.36
    top = spline([(-1.95, zb), (-2.02, 0.95), (-1.85, 1.62), (-1.35, 2.07), (-0.45, 2.24), (0.35, 2.19),
                  (0.9, 1.88), (1.17, 1.3), (1.2, 0.72), (1.12, zb)], 6)
    prof = dedupe(top + arch(ya, zw, Ra, zb))
    zones = [(0.0, 0.82, CREME), (0.82, 0.98, ORANJE), (0.98, 1.02, CREME), (1.02, 1.06, 0x7a4a24),
             (1.06, 3.0, CREME)]

    def zc(z):
        for z0, z1, c in zones:
            if z0 <= z < z1:
                return c
        return CREME

    def col(y, z):
        if z < zw + Ra + 0.06 and abs(y - ya) < Ra + 0.05 and z > zb + 0.01:
            return 0x2b2d30
        return zc(z)
    P, flat = rbody(mb, prof, W, r, col, 'gloss', zones=zones)

    CUR = 0xe0892e   # oranje gordijntjes achter het glas
    FR = 0xb9bcc0
    # panoramaraam voor en raampje achter (volgen de bolling)
    Pw = insert_levels(P, [1.18, 1.23, 1.68, 1.73])
    prof_strip(mb, Pw, lambda y, z: 1.18 <= z <= 1.73 and y > 0.5, 0.004, 0.012, -0.62, 0.62, FR, 'satin')
    prof_strip(mb, Pw, lambda y, z: 1.23 <= z <= 1.68 and y > 0.5, 0.014, 0.012, -0.56, 0.56, CUR, 'glass')
    prof_strip(mb, Pw, lambda y, z: 1.23 <= z <= 1.68 and y < -1.0, 0.004, 0.012, -0.45, 0.45, FR, 'satin')
    Pr = insert_levels(P, [1.28, 1.63])
    prof_strip(mb, Pr, lambda y, z: 1.28 <= z <= 1.63 and y < -1.0, 0.014, 0.012, -0.4, 0.4, CUR, 'glass')
    for s in (-1, 1):   # achterlichten
        y0 = yspan(P, 0.62)[0]
        box(mb, (s * 0.62 - 0.08, y0 - 0.03, 0.55), (s * 0.62 + 0.08, y0 + 0.03, 0.68), 0xc0262c, 'gloss')
    # dakluikje
    cbox(mb, (0.0, -0.4, 2.25), (0.45, 0.45, 0.06), WIT, 'satin')
    cbox(mb, (0.0, -0.4, 2.29), (0.36, 0.36, 0.04), 0x8a96a0, 'glass')
    for s in (-1, 1):
        if s > 0:
            side_window(mb, s, W, -1.6, -0.95, 1.22, 1.68, 0.08, frame=FR, glass=GLAS, fw=0.03)
            # deur met raampje en greep
            side_panel(mb, s, rrect(0.0, 0.62, 0.45, 1.92, 0.12), W, -0.002, 0.012, 0xe9dcbc, 'gloss')
            side_window(mb, s, W, 0.12, 0.5, 1.35, 1.72, 0.06, frame=FR, glass=GLAS, fw=0.025)
            side_panel(mb, s, rrect(0.5, 0.58, 1.1, 1.14, 0.0), W, 0.0, 0.035, CHROOM, 'gloss')
            cbox(mb, (W / 2 + 0.16, 0.31, 0.3), (0.3, 0.5, 0.05), 0x8a8e93, 'satin')
        else:
            side_window(mb, s, W, -1.55, -0.95, 1.22, 1.68, 0.08, frame=FR, glass=GLAS, fw=0.03)
            side_window(mb, s, W, 0.05, 0.6, 1.22, 1.68, 0.08, frame=FR, glass=GLAS, fw=0.03)
    wheels(mb, W, (ya,), R, 0.17, inset_x=0.14, rim=0xe8e2d0, rim_k='gloss', cap=CHROOM)
    # dissel met koppeling, neuswiel en gasflessenkist
    yfb = yspan(P, 0.45)[1]
    for s in (-1, 1):
        cyl(mb, (s * 0.55, yfb - 0.4, 0.36), (s * 0.06, 1.85, 0.42), 0.035, None, 0x3a3c40, 'satin', segs=6,
            ex=4)
    cyl(mb, (0, 1.8, 0.42), (0, 2.0, 0.45), 0.06, 0.05, 0x2b2b2e, 'satin', segs=8)
    sphere(mb, (0, 2.0, 0.48), (0.06, 0.08, 0.05), 0x2b2b2e, 'satin', segs=8, rings=5)
    cyl(mb, (0.16, 1.6, 0.12), (0.16, 1.6, 0.72), 0.03, None, 0x9a9ea4, 'satin', segs=6)
    mb.at((0.16, 1.6, 0.0))
    wheel(mb, 0.0, 0.0, 0.1, 0.06, 1, rim=0x9a9ea4, rim_k='satin', segs=10)
    mb.pop()
    cbox(mb, (0.0, 1.38, 0.62), (0.75, 0.4, 0.42), CREME, 'gloss')
    cbox(mb, (0.0, 1.38, 0.84), (0.8, 0.45, 0.04), ORANJE, 'gloss')

    # ---- aankleding: vlaggetjeslijnen, parasol, tafel en stoelen
    xs = W / 2
    pcols = (GEEL, GROEN, 0xf6f6f2, ROOD)
    for y in (2.0, -2.1):
        cyl(mb, (xs + 2.9, y, 0), (xs + 2.9, y, 2.45), 0.025, None, 0xe8e8e8, 'satin', segs=6)
    pennant_line(mb, (xs + 2.9, 2.0, 2.4), (xs + 2.9, -2.1, 2.4), 0.35, pcols)
    pennant_line(mb, (xs - 0.25, -0.9, 2.12), (xs + 2.9, -2.1, 2.36), 0.22, pcols[::-1])
    pennant_line(mb, (xs - 0.3, 0.3, 2.12), (xs + 2.9, 2.0, 2.36), 0.22, pcols)
    parasol(mb, xs + 1.6, -0.3, 2.2, 1.2)
    lathe(mb, [(0.35, 0.7), (0.35, 0.73), (0.0, 0.73)], 0xf2f2f0, 'satin', 12, False, (xs + 1.6, -0.3, 0))
    cyl(mb, (xs + 1.6, -0.3, 0.0), (xs + 1.6, -0.3, 0.7), 0.03, None, 0x8e9399, 'satin', segs=6)
    chair(mb, xs + 1.45, -1.0, rz=25, fabric=ORANJE)
    chair(mb, xs + 1.5, 0.45, rz=-25, fabric=0x2a5ea8)
    return finish(mb, coll)


# ================================================================== V04 stationwagen
def build_stationwagen(coll):
    """Oranje jaren-70 stationwagen (4,8 m) met drie koersfietsen op het dak."""
    mb = VMB('V04_stationwagen', paint='lak_oud')
    W, r = 1.74, 0.09
    R, zw, zb = 0.31, 0.31, 0.3
    yf, yr, Ra = 1.42, -1.23, 0.37
    upper = [((-2.38, zb), 0.05), ((-2.41, 0.98), 0.05), ((-2.36, 1.42), 0.1), ((0.55, 1.44), 0.12),
             ((1.25, 0.98), 0.06), ((2.3, 0.93), 0.06), ((2.4, 0.75), 0.05), ((2.4, zb), 0.0)]
    bottom = arch(yf, zw, Ra, zb) + arch(yr, zw, Ra, zb)
    prof = fillet([p for p, _ in upper] + bottom, [q for _, q in upper] + [0.0] * len(bottom), 4)

    def col(y, z):
        if z < zw + Ra + 0.05 and min(abs(y - yf), abs(y - yr)) < Ra + 0.04 and z > zb + 0.01:
            return 0x1e1f22
        return ORANJE
    P, flat = rbody(mb, prof, W, r, col, 'gloss', steps=2, cap_c=ORANJE)

    # voorruit, achterruit
    Pw = insert_levels(P, [1.0, 1.03, 1.38, 1.41])
    prof_strip(mb, Pw, lambda y, z: 1.0 <= z <= 1.41 and y > 0.4, 0.003, 0.012, -W / 2 + 0.06, W / 2 - 0.06,
               ZWART, 'satin')
    prof_strip(mb, Pw, lambda y, z: 1.03 <= z <= 1.38 and y > 0.4, 0.012, 0.012, -W / 2 + 0.1, W / 2 - 0.1,
               GLAS, 'glass')
    Pr = insert_levels(P, [1.0, 1.36])
    prof_strip(mb, Pr, lambda y, z: 1.0 <= z <= 1.36 and y < -2.0, 0.006, 0.014, -W / 2 + 0.12, W / 2 - 0.12,
               GLAS, 'glass')
    # zijruiten: voorportier, achterportier, laadruimte
    for s in (-1, 1):
        fd = [(0.06, 1.0)] + [(yspan(flat, z)[1] - 0.07, z) for z in (1.0, 1.36)] + [(0.06, 1.36)]
        side_window(mb, s, W, 0, 0, 0, 0, poly=fillet(dedupe(fd), 0.03, 2), fw=0.03)
        side_window(mb, s, W, -1.1, -0.06, 1.0, 1.36, 0.03, fw=0.03)
        side_window(mb, s, W, -2.25, -1.24, 1.0, 1.36, 0.05, fw=0.03)
        # chromen sierlijsten + portiernaden + grepen
        side_panel(mb, s, rrect(-2.3, 2.3, 0.84, 0.865, 0.0), W, 0.0, 0.014, CHROOM, 'gloss')
        side_panel(mb, s, rrect(-2.3, 1.15, 0.965, 0.985, 0.0), W, 0.0, 0.014, CHROOM, 'gloss')
        for y in (0.0, -1.17):
            side_panel(mb, s, rrect(y - 0.012, y + 0.012, 0.42, 0.96, 0.0), W, 0.0, 0.012, 0x7a3a10)
        side_panel(mb, s, rrect(0.92, 0.944, 0.72, 0.96, 0.0), W, 0.0, 0.012, 0x7a3a10)
        for y in (-0.25, -1.4):
            side_panel(mb, s, rrect(y - 0.07, y + 0.07, 0.9, 0.93, 0.0), W, 0.0, 0.03, CHROOM, 'gloss')
        tube(mb, [(s * (W / 2 - 0.02), 1.05, 1.02), (s * (W / 2 + 0.1), 1.12, 1.06)], 0.012, ZWART, 'satin', segs=5)
        cbox(mb, (s * (W / 2 + 0.12), 1.12, 1.1), (0.05, 0.1, 0.09), ZWART, 'satin')
    # front: grille + rechthoekige koplampen; zwarte bumpers
    yfr = yspan(P, 0.7)[1]
    cbox(mb, (0, yfr + 0.012, 0.73), (0.9, 0.03, 0.2), 0x202124, 'satin')
    for i in range(4):
        cbox(mb, (0, yfr + 0.03, 0.66 + i * 0.045), (0.86, 0.012, 0.012), 0x55595e, 'metal')
    cbox(mb, (0, yfr + 0.02, 0.73), (0.96, 0.02, 0.24), CHROOM, 'gloss')
    for s in (-1, 1):
        cbox(mb, (s * 0.65, yfr + 0.02, 0.74), (0.3, 0.03, 0.17), 0xeef2f4, 'glass')
        cbox(mb, (s * 0.65, yfr + 0.012, 0.74), (0.34, 0.03, 0.21), CHROOM, 'gloss')
        cbox(mb, (s * 0.72, yfr + 0.015, 0.55), (0.16, 0.03, 0.06), 0xf0a020, 'gloss')
    for yb in (yfr + 0.06, -2.41 - 0.06):
        cyl(mb, (-W / 2 - 0.03, yb, 0.47), (W / 2 + 0.03, yb, 0.47), 0.07, None, 0x18191b, 'satin', segs=8, ex=4,
            ry=0.1)
    cbox(mb, (0, yfr + 0.12, 0.47), (0.5, 0.01, 0.11), 0xf2f2ee, 'satin')   # blanco nummerplaat
    for s in (-1, 1):   # achterlichten (hoog en smal, zoals een jaren-70 break)
        x0 = s * (W / 2 - 0.12)
        box(mb, (min(x0, s * (W / 2 - 0.02)), -2.45, 0.55), (max(x0, s * (W / 2 - 0.02)), -2.39, 1.0), 0xc0262c,
            'gloss')
    wheels(mb, W, (yf, yr), R, 0.19, inset_x=0.12, rim=0xb4b8bc, rim_k='metal')

    # imperiaal + drie fietsen
    zr = 1.44
    for y in (0.15, -1.75):
        cbox(mb, (0, y, zr + 0.08), (1.55, 0.04, 0.03), ZWART, 'satin')
        for s in (-1, 1):
            cbox(mb, (s * 0.74, y, zr + 0.035), (0.04, 0.06, 0.08), ZWART, 'satin')
    for i, (x, fc, ac) in enumerate(((-0.55, 0xc8202a, 0xf6f6f2), (0.0, 0x7fc8e8, 0x1b1b1d), (0.55, 0xf2f2ee, 0xc8202a))):
        cbox(mb, (x, -0.8, zr + 0.11), (0.05, 2.2, 0.03), 0x2b2b2e, 'satin')
        mb.at((x, -0.8, zr + 0.12), rz=0 if i != 1 else 180)
        bike(mb, fc, ac)
        mb.pop()

    # ---- aankleding: koelbox en strandstoel
    xs = W / 2
    cooler(mb, xs + 0.9, 1.2, rz=-20, body=0xd8232a, lid=0xf2f2f0)
    mb.at((xs + 1.7, -0.4, 0), rz=-10)
    for sy in (-1, 1):   # houten strandstoel: twee zijframes + gestreept doek
        cyl(mb, (0.45, sy * 0.27, 0.025), (-0.45, sy * 0.27, 0.95), 0.02, None, 0xb8864e, 'satin', segs=5, ex=4)
        cyl(mb, (-0.35, sy * 0.27, 0.025), (0.15, sy * 0.27, 0.45), 0.02, None, 0xb8864e, 'satin', segs=5, ex=4)
    sling = [(0.35, 0.42), (0.08, 0.3), (-0.15, 0.45), (-0.4, 0.9)]
    poly = [(a, b) for a, b in sling] + [(a, b - 0.02) for a, b in sling[::-1]]
    for j in range(4):
        extrude(mb, poly, -0.26 + j * 0.13, -0.26 + (j + 1) * 0.13, (0x2f6fb5, 0xf6f6f2)[j % 2], 'mat', axis='y')
    mb.pop()
    return finish(mb, coll)


# ================================================================== V05 frietkraam
def build_frietkraam(coll):
    """Frietwagen met loket aan +X, opgeklapte klep en reuzenfriet op het dak."""
    mb = VMB('V05_frietkraam')
    W, r = 2.15, 0.14
    R, zw, zb = 0.36, 0.36, 0.42
    yf, yr, Ra = 1.75, -1.5, 0.44
    upper = [((-2.6, zb), 0.08), ((-2.6, 2.72), 0.15), ((1.75, 2.75), 0.5), ((2.3, 2.15), 0.12),
             ((2.5, 1.45), 0.25), ((2.6, 0.95), 0.25), ((2.62, 0.5), 0.1), ((2.52, zb), 0.0)]
    bottom = arch(yf, zw, Ra, zb) + arch(yr, zw, Ra, zb)
    prof = fillet([p for p, _ in upper] + bottom, [q for _, q in upper] + [0.0] * len(bottom), 5)
    zones = [(0.0, 1.0, 0xd42a1e), (1.0, 1.08, 0xf6f6f2), (1.08, 4.0, GEEL)]

    def col(y, z):
        if z < zw + Ra + 0.05 and min(abs(y - yf), abs(y - yr)) < Ra + 0.04 and z > zb + 0.01:
            return 0x2b2d30
        if z > 2.66:
            return 0xf6f6f2
        return 0xd42a1e if z < 1.0 else (0xf6f6f2 if z < 1.08 else GEEL)
    P, flat = rbody(mb, prof, W, r, col, 'gloss', zones=zones)

    Pw = insert_levels(P, [1.5, 1.55, 2.12, 2.17])
    prof_strip(mb, Pw, lambda y, z: 1.5 <= z <= 2.17 and y > 2.0, 0.003, 0.012, -W / 2 + 0.08, W / 2 - 0.08,
               ZWART, 'satin')
    prof_strip(mb, Pw, lambda y, z: 1.55 <= z <= 2.12 and y > 2.0, 0.012, 0.012, -W / 2 + 0.13, W / 2 - 0.13,
               GLAS, 'glass')
    yn = yspan(P, 0.9)[1]
    for s in (-1, 1):
        lamp(mb, (s * 0.72, yspan(P, 1.12)[1], 1.12), (0, 1, 0.25), 0.11, 0xf4f0dc, 'glass', rim=CHROOM)
    cbox(mb, (0, yn + 0.01, 0.9), (0.7, 0.04, 0.3), 0x2a2c30, 'satin')
    cyl(mb, (-W / 2, yspan(P, 0.55)[1] + 0.04, 0.55), (W / 2, yspan(P, 0.55)[1] + 0.04, 0.55), 0.06, None, CHROOM,
        'gloss', segs=8, ex=4, ry=0.09)
    cbox(mb, (0, -2.66, 0.52), (W - 0.1, 0.08, 0.14), 0x55595e, 'satin')
    for s in (-1, 1):
        box(mb, (s * 0.85 - 0.08, -2.64, 0.7), (s * 0.85 + 0.08, -2.58, 0.95), 0xc0262c, 'gloss')
        side_panel(mb, s, [(1.62, 0.7), (1.65, 0.7), (1.65, 2.2), (1.62, 2.2)], W, 0.0, 0.014, 0x8a2a1a)
        cw = [(1.7, 1.55)] + [(yspan(flat, z)[1] - 0.08, z) for z in (1.55, 2.1)] + [(1.7, 2.1)]
        side_window(mb, s, W, 0, 0, 0, 0, poly=fillet(dedupe(cw), 0.04, 2), q=(0, 0))
        tube(mb, [(s * (W / 2 - 0.02), 2.0, 2.0), (s * (W / 2 + 0.18), 2.25, 2.0)], 0.015, ZWART, 'satin', segs=5)
        cbox(mb, (s * (W / 2 + 0.2), 2.27, 1.85), (0.06, 0.12, 0.26), ZWART, 'satin')
    side_panel(mb, -1, rrect(-2.4, 1.3, 2.05, 2.45, 0.08), W, 0.0, 0.012, 0xd42a1e, 'gloss')   # band links
    # achterdeuren-naad
    prism3(mb, [(-0.01, -2.605, 0.55), (0.01, -2.605, 0.55), (0.01, -2.605, 2.5), (-0.01, -2.605, 2.5)], 0.01,
           0x8a6a1a, nrm=(0, -1, 0))

    # loket aan +X: donkere binnenkant, toonbank, lampje, klep met streepjeszoom
    xs = W / 2
    y0, y1, z0, z1 = -1.75, 0.95, 1.18, 2.25
    side_panel(mb, 1, rrect(y0 - 0.06, y1 + 0.06, z0 - 0.06, z1 + 0.06, 0.04), W, -0.004, 0.012, 0xb8bcc0, 'satin')
    side_panel(mb, 1, rrect(y0, y1, z0, z1, 0.03), W, 0.0, 0.02, 0x2a2420, 'satin')
    side_panel(mb, 1, rrect(y0 + 0.1, y1 - 0.1, z0 + 0.12, z0 + 0.42, 0.02), W, 0.0, 0.03, 0xa8acb0, 'metal')
    side_panel(mb, 1, rrect(y0 + 0.1, y1 - 0.1, z1 - 0.08, z1 - 0.04, 0.0), W, 0.0, 0.03, 0xfff2c8, 'glow')
    for i, c in enumerate((0xd8232a, GEEL, 0xf6f6f2, 0xd8232a, 0x6a3a1a)):
        cyl(mb, (xs + 0.12, y0 + 0.3 + i * 0.12, z0 + 0.02), (xs + 0.12, y0 + 0.3 + i * 0.12, z0 + 0.2), 0.03,
            0.025, c, 'gloss', segs=6)
    box(mb, (xs, y0 - 0.05, z0 - 0.04), (xs + 0.38, y1 + 0.05, z0 + 0.0), 0xc8ccd0, 'satin')
    for y in (y0 + 0.2, y1 - 0.2):
        cyl(mb, (xs + 0.02, y, z0 - 0.3), (xs + 0.34, y, z0 - 0.04), 0.015, None, 0x8e9399, 'satin', segs=5)
    ang = 112.0
    L = z1 - z0 + 0.06
    ex, ez = xs + L * math.sin(math.radians(ang)), z1 + 0.03 - L * math.cos(math.radians(ang))
    extrude(mb, [(xs + 0.01, z1 + 0.03), (ex, ez), (ex - 0.02, ez + 0.05), (xs + 0.01, z1 + 0.09)],
            y0 - 0.08, y1 + 0.08, GEEL, 'gloss', axis='y')
    for i in range(9):   # rood-witte zoom aan de klep
        ya = y0 - 0.08 + i * (y1 - y0 + 0.16) / 9
        extrude(mb, [(ex, ez), (ex + 0.02, ez), (ex + 0.02, ez - 0.2), (ex, ez - 0.2)], ya,
                ya + (y1 - y0 + 0.16) / 9, (0xd42a1e, 0xf6f6f2)[i % 2], 'mat', axis='y')
    for y in (y0, y1):
        cyl(mb, (xs + 0.02, y, z1 - 0.4), (ex - 0.1, y, ez + 0.02), 0.012, None, 0x8e9399, 'satin', segs=5)
    # menubord rechts van het loket (gekleurde vlakken, geen tekst)
    side_panel(mb, 1, rrect(1.05, 1.55, 1.2, 2.3, 0.03), W, 0.0, 0.02, 0x202124, 'satin')
    for i in range(6):
        z = 1.3 + i * 0.16
        side_panel(mb, 1, rrect(1.1, 1.38, z, z + 0.08, 0.0), W, 0.0, 0.03, (GEEL, 0xf6f6f2)[i % 2], 'mat')
        side_panel(mb, 1, rrect(1.42, 1.5, z, z + 0.08, 0.0), W, 0.0, 0.03, 0xd42a1e, 'mat')

    # reuzenfriet op het dak
    zt = 2.75
    cyl(mb, (0, 0.6, zt), (0, 0.6, zt + 0.35), 0.05, None, 0x8e9399, 'satin', segs=6)
    lathe(mb, [(0.0, zt + 0.3), (0.12, zt + 0.35), (0.48, zt + 1.25), (0.5, zt + 1.3), (0.44, zt + 1.3),
               (0.0, zt + 1.22)], lambda p: 0xf6f6f2 if p.z > zt + 1.18 else 0xd42a1e, 'satin', 14, False,
          (0, 0.6, 0), close=False)
    rnd = random.Random(7)
    for i in range(16):
        a = 2 * math.pi * i / 16 + rnd.uniform(-0.15, 0.15)
        rr = 0.08 + 0.2 * ((i * 7) % 5) / 4
        mb.at((rr * math.cos(a), 0.6 + rr * math.sin(a), zt + 1.15), rx=rnd.uniform(-10, 10), ry=rnd.uniform(-10, 10))
        cbox(mb, (0, 0, 0.3 + rnd.uniform(0.0, 0.25)), (0.085, 0.085, 0.75), 0xffcf3a, 'satin')
        mb.pop()
    sphere(mb, (0.08, 0.55, zt + 1.62), (0.2, 0.2, 0.1), 0xf8f4e4, 'gloss', segs=10, rings=5)
    wheels(mb, W, (yf, yr), R, 0.22, inset_x=0.14, rim=0xd2d5d9, rim_k='satin')

    # ---- aankleding: statafels en een stoepbord
    for i, (y, hoes) in enumerate(((-2.0, False), (-0.4, True), (1.4, False))):
        x = xs + 2.2 + (0.3 if i == 1 else 0.0)
        if hoes:   # witte stretchhoes (zandloper)
            lathe(mb, [(0.3, 0.0), (0.12, 0.45), (0.1, 0.65), (0.2, 0.95), (0.4, 1.06), (0.4, 1.1), (0.0, 1.1)],
                  0xf6f6f4, 'satin', 14, True, (x, y, 0), close=True)
        else:
            cyl(mb, (x, y, 0.0), (x, y, 0.02), 0.28, None, 0x3a3a3a, 'satin', segs=10)
            cyl(mb, (x, y, 0.0), (x, y, 1.06), 0.03, None, 0x8e9399, 'satin', segs=6)
            cyl(mb, (x, y, 1.06), (x, y, 1.1), 0.36, None, 0x6b4a30, 'satin', segs=14)
    mb.at((xs + 1.5, 1.9, 0), rz=60)
    for s in (-1, 1):
        prism3(mb, [(s * 0.02, -0.3, 0.0), (s * 0.02, 0.3, 0.0), (s * 0.2, 0.3, 0.95), (s * 0.2, -0.3, 0.95)], 0.03,
               0x2a2420, 'satin')
        for i in range(4):
            z = 0.35 + i * 0.14
            prism3(mb, [(s * (0.02 + 0.19 * z / 0.95) + s * 0.02, -0.22, z),
                        (s * (0.02 + 0.19 * z / 0.95) + s * 0.02, 0.22, z),
                        (s * (0.02 + 0.19 * (z + 0.08) / 0.95) + s * 0.02, 0.22, z + 0.08),
                        (s * (0.02 + 0.19 * (z + 0.08) / 0.95) + s * 0.02, -0.22, z + 0.08)], 0.008,
                   (GEEL, 0xf6f6f2, 0xd42a1e, 0xf6f6f2)[i], 'mat')
    mb.pop()
    return finish(mb, coll)


# ================================================================== V06 tentkamp
def build_tentkamp(coll):
    """Fankamp zonder voertuig: koepeltent, gele partytent, bbq, vlaggenmast."""
    mb = VMB('V06_tentkamp')
    # koepeltent (achteraan, −X), deur naar de weg
    tx, ty = -1.0, -1.5

    def tent_c(p):
        a = math.degrees(math.atan2((p.y - ty) / 1.3, (p.x - tx) / 1.1)) % 360
        if (a < 28 or a > 332) and p.z < 0.95:
            return 0x1f3a26          # open deur (donker gaas)
        return 0x3c8a3a if int(a / 45) % 2 == 0 else 0xd8d8cc
    prof = [(math.cos(math.pi / 2 * i / 6) ** 0.8, 1.25 * math.sin(math.pi / 2 * i / 6)) for i in range(7)]
    prof = [(max(rr, 0.0), z) for rr, z in prof]
    prof[-1] = (0.0, 1.25)
    lathe(mb, prof, tent_c, 'mat', 16, True, (tx, ty, 0), close=False, sx=1.1, sy=1.3)
    for a in (35, -35):   # tentstokken (gekruiste bogen)
        ca, sa = math.cos(math.radians(a)), math.sin(math.radians(a))
        pts = []
        for i in range(11):
            t = math.pi * i / 10
            u = math.cos(t)
            rr = abs(u) ** 0.8 * math.copysign(1, u)
            pts.append((tx + rr * 1.12 * ca, ty + rr * 1.32 * sa, 1.27 * math.sin(t) ** 1.0 if i not in (0, 10) else 0.0))
        tube(mb, pts, 0.014, 0x2b2b2e, 'satin', segs=4)
    # gele partytent met lange tafel en stoelen
    gx, gy = 1.0, 1.0
    gazebo(mb, gx, gy, 3.0, 2.05, 0.7, GEEL, 0xf6f6f2)
    table(mb, gx, gy, 1.8, 0.7, 0.74, top=0xf2f2ee)
    for i, (dx, dy, rz, c) in enumerate(((0.7, -0.5, 180, 0x2a5ea8), (0.7, 0.5, 180, ROOD), (-0.75, -0.4, 0, ORANJE),
                                         (-0.75, 0.45, 0, 0x2e8a57))):
        chair(mb, gx + dx, gy + dy, rz=rz + (8 if i % 2 else -8), fabric=c)
    # bbq (kogelbarbecue) en koelbox
    bx, by = 2.3, -1.3
    for a in (90, 210, 330):
        ca, sa = math.cos(math.radians(a)), math.sin(math.radians(a))
        cyl(mb, (bx + 0.3 * ca, by + 0.3 * sa, 0), (bx + 0.12 * ca, by + 0.12 * sa, 0.6), 0.015, None, 0x8e9399,
            'satin', segs=5)
    lathe(mb, [(0.0, 0.5), (0.2, 0.53), (0.3, 0.62), (0.33, 0.75)], 0x1b1b1d, 'gloss', 14, True, (bx, by, 0),
          close=True)
    lathe(mb, [(0.33, 0.76), (0.3, 0.88), (0.18, 0.97), (0.0, 1.0)], 0x1b1b1d, 'gloss', 14, True, (bx, by, 0),
          close=True)
    cyl(mb, (bx, by, 1.0), (bx, by, 1.05), 0.04, None, 0x6b4a30, 'satin', segs=6)
    cooler(mb, 0.2, -2.6, rz=15, body=0x2e7fc4)
    # bierkratten (gestapeld) naast de tent
    crate(mb, -1.2, 0.3, 0.0, 0xf2c21a, rz=5)
    crate(mb, -1.2, 0.3, 0.3, 0x2e8a3a, rz=-3)
    crate(mb, -0.75, 0.25, 0.0, 0xd8232a, rz=12)
    crate(mb, -1.15, 0.75, 0.0, 0xf2c21a, rz=-8)
    # hoge vlaggenmast: grote Nederlandse vlag + bolletjesvlag
    flagpole_with(mb, 2.7, 2.9, 6.0, [(1.6, 1.05, fl_nl, 6, 3, (), 0.0),
                                      (1.0, 0.7, fl_white, 6, 1, dots_marks(3, 4, 0.06), 1.35)])
    o = finish(mb, coll)
    # oorsprong naar het midden van de voetafdruk (XY), grond blijft Z = 0
    xs = [v.co.x for v in o.data.vertices]
    ys = [v.co.y for v in o.data.vertices]
    o.data.transform(Matrix.Translation((-(min(xs) + max(xs)) / 2, -(min(ys) + max(ys)) / 2, 0)))
    return o


# ------------------------------------------------------------------ preview + main
BUILDERS = [('V01_camper', build_camper), ('V02_retrobus', build_retrobus), ('V03_caravan', build_caravan),
            ('V04_stationwagen', build_stationwagen), ('V05_frietkraam', build_frietkraam),
            ('V06_tentkamp', build_tentkamp)]

VIEWS = {   # camera (positie, doel, brandpuntsafstand)
    'near': ((9.5, 7.5, 1.7), (0.6, 0.0, 1.5), 26),
    'far': ((24, 17, 4.0), (0.8, 0.0, 1.6), 40),
    'back': ((-8.0, -9.0, 4.5), (0.0, 0.0, 1.3), 30),
    'side': ((14.0, 0.0, 2.0), (1.2, 0.0, 1.6), 30),
    'front': ((3.0, 11.0, 2.0), (0.5, 0.0, 1.4), 30),
    'wheel': ((4.2, 3.4, 0.9), (1.0, 0.6, 0.6), 35),
}


def extents(o):
    vs = [o.matrix_world @ v.co for v in o.data.vertices]
    return [(min(v[i] for v in vs), max(v[i] for v in vs)) for i in range(3)]


SUN_EL, SUN_AZ = 35.0, 40.0   # graden; azimut vanaf +X richting +Y


def setup_scene():
    """Fysieke lucht (Nishita) zodat lak, chroom en glas iets te spiegelen hebben."""
    sc = bpy.context.scene
    if sc.world is None:
        sc.world = bpy.data.worlds.new('World')
    w = sc.world
    w.use_nodes = True
    nt = w.node_tree
    for nd in list(nt.nodes):
        if nd.type != 'OUTPUT_WORLD':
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
        lt = bpy.data.objects.new('PrevSun', bpy.data.lights.new('PrevSun', 'SUN'))
        sc.collection.objects.link(lt)
    lt.data.energy = 5.0
    lt.data.angle = math.radians(1.5)
    el, az = math.radians(SUN_EL), math.radians(SUN_AZ)
    sdir = Vector((math.cos(el) * math.cos(az), math.cos(el) * math.sin(az), math.sin(el)))
    lt.rotation_euler = (-sdir).to_track_quat('-Z', 'Y').to_euler()
    sc.render.engine = 'BLENDER_EEVEE'
    sc.eevee.taa_render_samples = 48
    for attr in ('use_raytracing', 'use_shadows'):
        if hasattr(sc.eevee, attr):
            setattr(sc.eevee, attr, True)
    try:
        sc.view_settings.view_transform = 'AgX'
    except TypeError:
        sc.view_settings.view_transform = 'Filmic'
    sc.render.image_settings.file_format = 'PNG'


def shot(path, loc, target, lens, res=(1100, 700)):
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


def preview_ground(coll):
    g = MB('PrevGround')
    box(g, (-30, -30, -0.05), (30, 30, 0.0), 0x6e9a4a)
    box(g, (5.4, -30, -0.04), (12, 30, 0.005), 0x55575c)
    return g.to_object(coll)


def parse_args():
    argv = sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else []
    opts = {'render': os.environ.get('VEH_RENDER'), 'only': None, 'views': ['near', 'far'], 'export': True}
    i = 0
    while i < len(argv):
        a = argv[i]
        if a == '--render':
            nxt = argv[i + 1] if i + 1 < len(argv) and not argv[i + 1].startswith('--') else None
            opts['render'] = nxt or os.path.join(tempfile.gettempdir(), 'vehicles')
            i += 1 if nxt else 0
        elif a == '--only':
            opts['only'] = argv[i + 1].split(',')
            i += 1
        elif a == '--views':
            opts['views'] = argv[i + 1].split(',')
            i += 1
        elif a == '--no-export':
            opts['export'] = False
        i += 1
    if opts['only']:
        opts['export'] = False
    return opts


def main():
    opts = parse_args()
    coll = reset()
    ensure_textures(force='--retex' in sys.argv)
    roots = []
    for name, fn in BUILDERS:
        if opts['only'] and not any(name.startswith(o) for o in opts['only']):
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
              f'{t:5d} tris  {len(o.data.vertices)} verts')
    print(f'totaal {total} tris')
    if opts['export']:
        size = export_tex(roots, OUT_PATH)
        print(f'GLB: {OUT_PATH} ({size / 1024:.0f} kB)')
    if opts['render']:
        os.makedirs(opts['render'], exist_ok=True)
        for m in bpy.data.materials:   # omgeklapte normalen worden in de preview zichtbaar als gaten
            m.use_backface_culling = True
        setup_scene()
        preview_ground(coll)
        for o in roots:
            for p in roots:
                p.hide_render = p is not o
            for v in opts['views']:
                loc, tgt, lens = VIEWS[v]
                shot(os.path.join(opts['render'], f'{o.name}_{v}.png'), loc, tgt, lens)


main()
