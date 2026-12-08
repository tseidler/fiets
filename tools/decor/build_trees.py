"""Bouwt realistische bomen en planten en exporteert public/models/decor/vegetation.glb.

Draaien (Blender 5.x, met numpy):
    blender -b -P tools/decor/build_trees.py                      (export)
    blender -b -P tools/decor/build_trees.py -- --render          (+ previews, Eevee: GPU nodig)
    blender -b -P tools/decor/build_trees.py -- --render G01_plataan G05_spar allee
    blender -b -P tools/decor/build_trees.py -- --atlas           (atlassen als PNG naar de previewmap)

Vervangt build_vegetation.py (gestileerde icosfeer-kruinen) met dezelfde namen
en 'kind'-props, maar nu met:
  * stammen en takken als buizen met UV's op een gegenereerde bast-atlas
    (kleur + normal map, herhaalt langs de stam);
  * bladeren als alpha-geteste kaarten (quads, voor- en achterkant als eigen
    vlak) met een zelf getekende blad-atlas (numpy): trosjes bladeren aan een
    twijgje, naaldtakken, cipresschubben, gras en bloemen;
  * per kaart een vertexkleur (tint × nep-AO: binnen/onder in de kruin donker,
    buiten/boven licht) en normalen die vanuit het kruinmidden naar buiten
    wijzen, zodat een kruin als volume belicht wordt i.p.v. als losse plaatjes;
  * G19_bosrand: een strook X-billboards met in Blender gerenderde bomen
    (impostor-atlas) voor bosranden op de verre heuvels.

Afspraken (zie src/world.js en src/envModels.js): Blender-coördinaten, Z op,
meters, grond Z = 0; per model één mesh-object op (0, 0, 0) zonder rotatie,
oorsprong = stamvoet, de stam loopt tot Z = -0.3 de grond in. Custom prop
'kind' komt als glTF-extra mee. Materialen: alphaMode MASK (cutoff 0.5) via
een Math-Round-node; bladkaarten hebben echte achterkanten, dus het spel mag
backface culling aanhouden.
"""
import math
import os
import random
import sys
import tempfile

import bpy
import numpy as np
from mathutils import Matrix, Vector

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from lib import OUT_DIR, ground, render, reset  # noqa: E402

PREV_DIR = '/private/tmp/claude-501/s/656368451381/scratchpad/trees'
SS = 2  # supersampling bij het tekenen van de atlassen
F32 = np.float32


# ================================================================== atlassen tekenen

class Canvas:
    """RGBA-tekenvel (sRGB, rij 0 = boven) met supersampling.

    Coördinaten in output-pixels; tekenen wordt geknipt op de huidige tegel
    (self.clip) zodat niets in een buurtegel lekt."""

    def __init__(self, w, h, seed=0):
        self.w, self.h = w, h
        self.rgb = np.zeros((h * SS, w * SS, 3), F32)
        self.a = np.zeros((h * SS, w * SS), F32)
        self.rng = np.random.default_rng(seed)
        self.clip = (0, 0, w, h)
        self.margin = 2

    def tile(self, x0, y0, x1, y1, margin=2):
        """Zet de knip-tegel en geeft de UV-rechthoek (u0, v0, u1, v1) terug
        (Blender-UV: v = 0 onderaan het beeld)."""
        self.clip = (x0, y0, x1, y1)
        self.margin = margin
        return (x0 / self.w, 1 - y1 / self.h, x1 / self.w, 1 - y0 / self.h)

    def grid(self, bx0, by0, bx1, by1):
        cx0, cy0, cx1, cy1 = self.clip
        m = self.margin
        X0 = max(int(math.floor(max(bx0, cx0 + m) * SS)), 0)
        Y0 = max(int(math.floor(max(by0, cy0 + m) * SS)), 0)
        X1 = min(int(math.ceil(min(bx1, cx1 - m) * SS)), self.w * SS)
        Y1 = min(int(math.ceil(min(by1, cy1 - m) * SS)), self.h * SS)
        if X1 <= X0 or Y1 <= Y0:
            return None
        xs = (np.arange(X0, X1, dtype=F32) + 0.5) / SS
        ys = (np.arange(Y0, Y1, dtype=F32) + 0.5) / SS
        X, Y = np.meshgrid(xs, ys)
        return (slice(Y0, Y1), slice(X0, X1)), X, Y

    def put(self, sl, mask, col):
        if not mask.any():
            return
        rgb = self.rgb[sl]
        a = self.a[sl]
        if np.ndim(col) == 1:
            rgb[mask] = col
        else:
            rgb[mask] = col[mask]
        a[mask] = 1.0

    def fill(self, col):
        """Hele tegel dekkend vullen (dichte loof-tegels)."""
        g = self.grid(*self.clip)
        if g:
            sl, X, Y = g
            self.put(sl, np.ones(X.shape, bool), np.array(col, F32))

    def line(self, p0, p1, r0, r1, col, shade=0.35):
        """Taps toelopend lijnstuk (capsule) met ronde belichting dwars."""
        (x0, y0), (x1, y1) = p0, p1
        r = max(r0, r1)
        g = self.grid(min(x0, x1) - r - 1, min(y0, y1) - r - 1, max(x0, x1) + r + 1, max(y0, y1) + r + 1)
        if g is None:
            return
        sl, X, Y = g
        dx, dy = x1 - x0, y1 - y0
        ll = dx * dx + dy * dy
        if ll < 1e-9:
            t = np.zeros_like(X)
        else:
            t = np.clip(((X - x0) * dx + (Y - y0) * dy) / ll, 0, 1)
        px, py = X - (x0 + t * dx), Y - (y0 + t * dy)
        dist = np.sqrt(px * px + py * py)
        rr = np.maximum(r0 + (r1 - r0) * t, 0.35)
        mask = dist <= rr
        # belichting dwars op de lijn: één kant lichter (licht van linksboven)
        nlen = math.sqrt(ll) if ll > 0 else 1.0
        side = (px * (-dy) + py * dx) / nlen / rr  # -1..1
        s = 1.0 + shade * (-0.6 * side) - shade * 0.5 * (side * side)
        self.put(sl, mask, np.array(col, F32)[None, None, :] * s[..., None])

    def polyline(self, pts, r0, r1, col, shade=0.35):
        n = len(pts) - 1
        for i in range(n):
            self.line(pts[i], pts[i + 1], r0 + (r1 - r0) * i / n, r0 + (r1 - r0) * (i + 1) / n, col, shade)

    def ellipse(self, c, rx, ry, ang, col, shade=0.25):
        cx, cy = c
        r = max(rx, ry)
        g = self.grid(cx - r - 1, cy - r - 1, cx + r + 1, cy + r + 1)
        if g is None:
            return
        sl, X, Y = g
        ca, sa = math.cos(ang), math.sin(ang)
        u = ((X - cx) * ca + (Y - cy) * sa) / rx
        v = (-(X - cx) * sa + (Y - cy) * ca) / ry
        d = u * u + v * v
        mask = d <= 1
        s = 1.0 + shade * (0.5 - d) - shade * 0.4 * (X - cx + Y - cy) / r
        self.put(sl, mask, np.array(col, F32)[None, None, :] * s[..., None])

    def leaf(self, base, ang, L, W, shape, col, petiole=0.12, vein=1.0, curl=0.0):
        """Eén blad: steel vanaf `base`, top in richting `ang` (rad, beeld-
        coördinaten, y omlaag), lengte L, breedte W (px)."""
        dx, dy = math.cos(ang), math.sin(ang)
        bx, by = base
        col = np.array(col, F32)
        if petiole > 0:
            self.line((bx, by), (bx + dx * L * petiole, by + dy * L * petiole), max(0.6, L * 0.012),
                      max(0.5, L * 0.01), col * 0.75, 0.2)
        ox, oy = bx + dx * L * petiole, by + dy * L * petiole
        R = L * 1.05
        g = self.grid(ox - R, oy - R, ox + R, oy + R)
        if g is None:
            return
        sl, X, Y = g
        U = ((X - ox) * dx + (Y - oy) * dy) / L
        V = (-(X - ox) * dy + (Y - oy) * dx) / L
        if curl:
            V = V - curl * (U - 0.5) ** 2  # licht gebogen blad
        hw = W / L / 2
        Uc = np.clip(U, 0, 1)
        sU = np.clip(np.sin(np.pi * Uc), 0, 1)  # geen negatieve basis bij machten (NaN)
        if shape == 'hand':  # plataan/esdoorn: 5 gelobde, spitse lobben
            cu = 0.4
            du = U - cu
            Rr = np.sqrt(du * du + V * V)
            ph = np.arctan2(V, du)
            lobes = ((0.0, 0.34), (1.1, 0.3), (-1.1, 0.3), (2.1, 0.15), (-2.1, 0.15))
            rmax = np.full_like(U, 0.25)
            for pk, lk in lobes:
                dd = np.abs(ph - pk)
                rmax = np.maximum(rmax, 0.25 + lk * np.exp(-(dd / 0.42) ** 1.5))
            rmax = rmax * (hw * 2 / 1.0)
            mask = Rr <= rmax
            edge = Rr / np.maximum(rmax, 1e-4)
            veinmask = np.zeros_like(mask)
            for pk, lk in lobes[:3]:
                veinmask |= (np.abs(np.sin(ph - pk)) * Rr < 0.008) & (np.cos(ph - pk) > 0)
            sidev = np.sign(np.sin(ph))
        else:
            if shape == 'ovaal':      # linde/hart, breed aan de voet
                prof = sU ** 0.55 * (1.12 - 0.5 * Uc) * (1 - Uc ** 6)
            elif shape == 'driehoek':  # populier/berk: ruitvormig, spitse top
                prof = np.minimum(1, Uc * 3.2) ** 0.7 * (1 - Uc) ** 0.9 * 1.25
            elif shape == 'eik':      # eik: afgeronde lobben
                lob = 0.5 + 0.5 * np.abs(np.sin(Uc * np.pi * 4.2 + 0.4)) ** 0.6
                prof = sU ** 0.5 * (1.15 - 0.35 * Uc) * lob
            elif shape == 'lancet':   # olijf/oleander: smal en lang
                prof = sU ** 0.85
            else:                     # 'klein': rond-ovaal (liguster, buxus)
                prof = sU ** 0.6
            prof = prof * hw
            mask = (U >= 0) & (U <= 1) & (np.abs(V) <= prof)
            edge = np.abs(V) / np.maximum(prof, 1e-4)
            veinmask = np.abs(V) < max(0.006, 0.9 / L)
            # zijnerven: schuine streepjes vanaf de hoofdnerf
            veinmask |= (np.abs(np.mod(U * 7 - np.abs(V) * 6, 1.0) - 0.5) < 0.05) & (edge < 0.8)
            sidev = np.sign(V)
        s = 1.0 + 0.11 * sidev + 0.12 * (0.5 - np.clip(U, 0, 1)) * 0.5
        s = s - 0.18 * np.clip((edge - 0.7) / 0.3, 0, 1)
        s = s + vein * 0.12 * veinmask
        s = s * (1 + self.rng.normal(0, 0.035, size=U.shape).astype(F32))
        self.put(sl, mask, col[None, None, :] * s[..., None])

    def finish(self):
        """Downsample naar output-resolutie (gewogen op dekking) en vul de
        transparante pixels met de kleur van de buren (geen donkere randen bij
        mipmapping). Geeft een (h, w, 4) float-array (sRGB, rij 0 boven)."""
        h, w = self.h, self.w
        a = self.a.reshape(h, SS, w, SS).mean((1, 3))
        c = (self.rgb * self.a[..., None]).reshape(h, SS, w, SS, 3).sum((1, 3))
        cnt = self.a.reshape(h, SS, w, SS).sum((1, 3))
        rgb = c / np.maximum(cnt, 1e-6)[..., None]
        rgb = fill_holes(rgb, (a > 0).astype(F32))
        return np.dstack([np.clip(rgb, 0, 1), a]).astype(F32)


def fill_holes(rgb, w):
    """Pull-push: lege pixels (w == 0) krijgen de gemiddelde kleur van de
    dichtstbijzijnde gevulde pixels."""
    H, W = w.shape
    if H < 2 or W < 2 or H % 2 or W % 2:
        tot = w.sum()
        avg = (rgb * w[..., None]).sum((0, 1)) / max(tot, 1e-6)
        return np.where(w[..., None] > 0, rgb, avg[None, None, :])
    ws = w.reshape(H // 2, 2, W // 2, 2).sum((1, 3))
    cs = (rgb * w[..., None]).reshape(H // 2, 2, W // 2, 2, 3).sum((1, 3))
    low = cs / np.maximum(ws, 1e-6)[..., None]
    low = fill_holes(low, (ws > 0).astype(F32))
    up = low.repeat(2, 0).repeat(2, 1)
    return np.where(w[..., None] > 0, rgb, up)


def jit(col, rnd, amt=0.08, bright=(0.85, 1.12)):
    """Kleur met wat variatie in tint en helderheid."""
    b = rnd.uniform(*bright)
    return tuple(max(0.0, min(1.0, c * b * (1 + rnd.uniform(-amt, amt)))) for c in col)


def leaf_cluster(cv, rect, rnd, shape, lsize, wr, cols, n_side=6, leaves_per=4, twig=(0.32, 0.25, 0.17),
                 tip_cluster=False, spread=1.0, petiole=0.12, back_cols=None):
    """Een trosje bladeren aan een vertakt twijgje in tegel rect = (x0, y0, x1,
    y1). Het twijgje begint onderaan in het midden (aanhechting van de kaart)."""
    x0, y0, x1, y1 = rect
    tw, th = x1 - x0, y1 - y0
    base = (x0 + tw * 0.5, y1 - 2)
    top = (x0 + tw * (0.5 + rnd.uniform(-0.08, 0.08)), y0 + th * 0.24)
    main = [(base[0] + (top[0] - base[0]) * t + math.sin(t * 3 + rnd.random()) * tw * 0.03,
             base[1] + (top[1] - base[1]) * t) for t in np.linspace(0, 1, 8)]
    twigs = [(main, 1.0)]
    for i in range(n_side):
        t = 0.18 + 0.72 * i / max(1, n_side - 1) + rnd.uniform(-0.04, 0.04)
        k = min(int(t * 7), 6)
        p = main[k]
        side = -1 if i % 2 else 1
        ang = -math.pi / 2 + side * rnd.uniform(0.6, 1.05) * spread
        ln = tw * rnd.uniform(0.22, 0.36) * (1.15 - 0.4 * t)
        pts = [p]
        a = ang
        for _ in range(4):
            a += rnd.uniform(-0.15, 0.15) - side * 0.05
            q = pts[-1]
            pts.append((q[0] + math.cos(a) * ln / 4, q[1] + math.sin(a) * ln / 4))
        twigs.append((pts, 0.55))
    leaves = []
    for pts, wgt in twigs:
        n = len(pts)
        for j in range(leaves_per if wgt < 1 else leaves_per + 2):
            t = (j + 1) / (leaves_per + 1) if not tip_cluster else 0.55 + 0.45 * (j + 1) / (leaves_per + 1)
            fi = min(int(t * (n - 1)), n - 2)
            f = t * (n - 1) - fi
            p = (pts[fi][0] + (pts[fi + 1][0] - pts[fi][0]) * f, pts[fi][1] + (pts[fi + 1][1] - pts[fi][1]) * f)
            da = math.atan2(pts[fi + 1][1] - pts[fi][1], pts[fi + 1][0] - pts[fi][0])
            side = 1 if j % 2 else -1
            a = da + side * rnd.uniform(0.45, 1.15)
            leaves.append((p, a))
        # topblad
        d = math.atan2(pts[-1][1] - pts[-2][1], pts[-1][0] - pts[-2][0])
        leaves.append((pts[-1], d + rnd.uniform(-0.2, 0.2)))
    for pts, wgt in twigs:
        cv.polyline(pts, 2.6 * wgt + 0.6, 0.9, twig, 0.3)
    rnd.shuffle(leaves)
    for k, (p, a) in enumerate(leaves):
        depth = k / max(1, len(leaves) - 1)  # eerst getekend = achteraan = donkerder
        L = rnd.uniform(*lsize)
        # blad moet binnen de tegel blijven
        ex, ey = p[0] + math.cos(a) * L * 1.1, p[1] + math.sin(a) * L * 1.1
        if not (x0 + 3 < ex < x1 - 3 and y0 + 3 < ey < y1 - 3):
            L *= 0.6
            ex, ey = p[0] + math.cos(a) * L * 1.1, p[1] + math.sin(a) * L * 1.1
            if not (x0 + 3 < ex < x1 - 3 and y0 + 3 < ey < y1 - 3):
                continue
        under = back_cols is not None and rnd.random() < 0.3
        c = jit(rnd.choice(back_cols if under else cols), rnd)
        c = tuple(v * (0.62 + 0.38 * depth) for v in c)
        cv.leaf(p, a, L, L * wr * rnd.uniform(0.85, 1.15), shape, c, petiole, curl=rnd.uniform(-0.08, 0.08))


def needle_twig(cv, pts, rnd, nlen, col, tip_col, spacing=3.0, ang=1.0, width=1.1):
    """Twijg met naalden aan beide kanten (fijnspar)."""
    cv.polyline(pts, 2.2, 1.0, (0.33, 0.22, 0.14), 0.2)
    segs = list(zip(pts, pts[1:]))
    total = sum(math.dist(a, b) for a, b in segs)
    s = 0.0
    for a, b in segs:
        L = math.dist(a, b)
        d = math.atan2(b[1] - a[1], b[0] - a[0])
        t = 0.0
        while t < L:
            p = (a[0] + (b[0] - a[0]) * t / L, a[1] + (b[1] - a[1]) * t / L)
            frac = (s + t) / max(total, 1)
            c = tuple(x + (y - x) * max(0.0, (frac - 0.7) / 0.3) for x, y in zip(col, tip_col))
            for side in (-1, 1):
                aa = d + side * (ang + rnd.uniform(-0.25, 0.25))
                ln = nlen * rnd.uniform(0.75, 1.15) * (1 - 0.35 * frac)
                cv.line(p, (p[0] + math.cos(aa) * ln, p[1] + math.sin(aa) * ln), width, 0.5,
                        jit(c, rnd, 0.06, (0.8, 1.15)), 0.3)
            t += spacing
        s += L


def periodic_noise(h, w, rng, beta=1.0, sx=1.0, sy=1.0, fmin=0.0):
    """Ruis die in beide richtingen naadloos herhaalt (FFT, 1/f^beta).
    sx/sy > 1 rekt de structuren in die richting uit (lagere frequenties)."""
    fy = np.fft.fftfreq(h)[:, None] * h * sy
    fx = np.fft.fftfreq(w)[None, :] * w * sx
    f = np.sqrt(fx * fx + fy * fy)
    f[0, 0] = 1.0
    amp = 1.0 / f ** beta
    amp[f < fmin] = 0
    amp[0, 0] = 0
    spec = (rng.normal(size=(h, w)) + 1j * rng.normal(size=(h, w))) * amp
    n = np.real(np.fft.ifft2(spec))
    n = (n - n.mean()) / (n.std() + 1e-9)
    return n.astype(F32)


# ------------------------------------------------------------------ de atlassen

def atlas_leaves(seed=11):
    """Loofatlas 1024²: [plataan | eik] / [linde-populier-berk | olijf-lancet]."""
    cv = Canvas(1024, 1024, seed)
    rnd = random.Random(seed)
    T = {}
    # A: plataan — grote handvormige bladeren aan lange stelen
    T['plataan'] = cv.tile(0, 0, 512, 512)
    greens = [(0.36, 0.55, 0.20), (0.42, 0.60, 0.22), (0.31, 0.50, 0.18), (0.48, 0.62, 0.26)]
    leaf_cluster(cv, (0, 0, 512, 512), rnd, 'hand', (85, 125), 1.0, greens, n_side=6, leaves_per=3,
                 petiole=0.25, back_cols=[(0.55, 0.64, 0.38)])
    # B: eik — gelobde bladeren in toefjes aan de twijgtoppen
    T['eik'] = cv.tile(512, 0, 1024, 512)
    greens = [(0.30, 0.48, 0.16), (0.36, 0.53, 0.18), (0.27, 0.44, 0.15), (0.40, 0.55, 0.20)]
    leaf_cluster(cv, (512, 0, 1024, 512), rnd, 'eik', (68, 100), 0.55, greens, n_side=9, leaves_per=4,
                 tip_cluster=True, petiole=0.05, back_cols=[(0.48, 0.58, 0.34)])
    # C: linde/populier/berk — hartvormig en ruitvormig, klein
    T['ovaal'] = cv.tile(0, 512, 512, 1024)
    greens = [(0.40, 0.60, 0.22), (0.46, 0.64, 0.25), (0.34, 0.54, 0.19), (0.52, 0.66, 0.28)]
    for half in range(2):
        leaf_cluster(cv, (0, 512, 512, 1024), rnd, 'ovaal' if half == 0 else 'driehoek', (48, 72), 0.78, greens,
                     n_side=6, leaves_per=3, petiole=0.22, back_cols=[(0.55, 0.66, 0.40)])
    # D: olijf/lancet — smalle grijsgroene bladeren, zilveren onderkant
    T['lancet'] = cv.tile(512, 512, 1024, 1024)
    greys = [(0.45, 0.52, 0.36), (0.40, 0.48, 0.33), (0.50, 0.56, 0.40)]
    for half in range(2):
        leaf_cluster(cv, (512, 512, 1024, 1024), rnd, 'lancet', (60, 92), 0.2, greys, n_side=7, leaves_per=5,
                     petiole=0.04, spread=1.15, back_cols=[(0.68, 0.70, 0.60), (0.62, 0.66, 0.55)],
                     twig=(0.36, 0.32, 0.26))
    return cv.finish(), T


def atlas_needles(seed=12):
    """Naaldatlas 1024²: boven fijnsparwaaier (twijg links → rechts), linksonder
    cipres, rechtsonder twee dichte (dekkende) tegels: haag-loof en naalden."""
    cv = Canvas(1024, 1024, seed)
    rnd = random.Random(seed)
    T = {}
    # fijnspar: hoofdtwijg horizontaal, zijtwijgen naar voren, naalden
    T['spar'] = cv.tile(0, 0, 1024, 512)
    dark, tip = (0.13, 0.25, 0.12), (0.30, 0.45, 0.18)
    main = [(6 + i * 101, 256 + math.sin(i * 0.6) * 10 + i * 2) for i in range(10)]
    subs = []
    for i in range(30):
        t = 0.04 + 0.92 * i / 29
        k = min(int(t * 9), 8)
        f = t * 9 - k
        p = (main[k][0] + (main[k + 1][0] - main[k][0]) * f, main[k][1] + (main[k + 1][1] - main[k][1]) * f)
        side = -1 if i % 2 else 1
        ln = (210 - 120 * t) * rnd.uniform(0.85, 1.1)
        a = side * rnd.uniform(0.75, 0.95)
        pts = [p]
        for _ in range(4):
            a -= side * 0.08
            pts.append((pts[-1][0] + math.cos(a) * ln / 4, pts[-1][1] + math.sin(a) * ln / 4))
        subs.append(pts)
        # derde orde: kleine zijtwijgjes
        for j in range(3):
            q = pts[1 + j]
            b = a + (0.75 if j % 2 else -0.75)
            subs.append([q, (q[0] + math.cos(b) * ln * 0.32, q[1] + math.sin(b) * ln * 0.32)])
    for pts in subs:
        needle_twig(cv, pts, rnd, 20, dark, tip, spacing=2.6, ang=0.95, width=1.6)
    needle_twig(cv, main, rnd, 22, dark, tip, spacing=2.4, ang=0.9, width=1.8)
    # cipres: waaiers van schubbladtwijgjes in een vlamvorm, top boven
    T['cipres'] = cv.tile(0, 512, 512, 1024)
    for k in range(150):
        t = rnd.random()
        y = 1024 - 20 - t * 400
        wmax = 200 * math.sin(math.pi * min(1.0, 0.15 + t * 0.9)) ** 0.7 * (1 - t) ** 0.25 + 20
        x = 256 + rnd.uniform(-1, 1) * wmax * 0.8
        a = -math.pi / 2 + (x - 256) / 256 * 0.9 + rnd.uniform(-0.4, 0.4)
        ln = rnd.uniform(40, 80)
        c = jit((0.15, 0.27, 0.12), rnd, 0.1, (0.75, 1.2))
        ctip = tuple(min(1.0, v * 1.45) for v in c)
        p = (x, y)
        pts = [p]
        for _ in range(5):
            pts.append((pts[-1][0] + math.cos(a) * ln / 5, pts[-1][1] + math.sin(a) * ln / 5))
            a += rnd.uniform(-0.2, 0.2)
        cv.polyline(pts, 1.8, 0.8, (0.25, 0.2, 0.13), 0.2)
        for i, q in enumerate(pts[1:]):
            for side in (-1, 1):
                b = a + side * rnd.uniform(0.6, 1.0)
                l2 = ln * 0.35 * (1 - i / 6)
                cc = tuple(x0 + (x1 - x0) * i / 5 for x0, x1 in zip(c, ctip))
                for m in range(4):
                    cv.ellipse((q[0] + math.cos(b) * l2 * m / 4, q[1] + math.sin(b) * l2 * m / 4), 4.2, 3.0, b, cc)
            cv.ellipse(q, 4.5, 3.2, a, ctip)
    # dicht haagloof (liguster/buxus), naadloos herhalend
    T['haag'] = cv.tile(512, 512, 1024, 768, margin=0)
    cv.fill((0.10, 0.19, 0.07))
    for k in range(1100):
        x, y = rnd.uniform(512, 1024), rnd.uniform(512, 768)
        L = rnd.uniform(14, 24)
        a = rnd.uniform(0, 2 * math.pi)
        d = k / 900
        c = jit((0.28, 0.47, 0.16), rnd, 0.1, (0.55 + 0.5 * d, 0.7 + 0.5 * d))
        for ox in (-512, 0, 512):
            for oy in (-256, 0, 256):
                if 512 - 30 < x + ox < 1024 + 30 and 512 - 30 < y + oy < 768 + 30:
                    cv.leaf((x + ox, y + oy), a, L, L * 0.55, 'klein', c, 0.05, vein=0.5)
    # dichte naalden (kern van spar/cipres), naadloos
    T['naalddicht'] = cv.tile(512, 768, 1024, 1024, margin=0)
    cv.fill((0.05, 0.10, 0.05))
    for k in range(2600):
        x, y = rnd.uniform(512, 1024), rnd.uniform(768, 1024)
        a = rnd.uniform(0, 2 * math.pi)
        ln = rnd.uniform(8, 14)
        d = k / 2600
        c = jit((0.14, 0.26, 0.12), rnd, 0.1, (0.5 + 0.6 * d, 0.6 + 0.6 * d))
        for ox in (-512, 0, 512):
            for oy in (-256, 0, 256):
                p = (x + ox, y + oy)
                if 512 - 20 < p[0] < 1024 + 20 and 768 - 20 < p[1] < 1024 + 20:
                    cv.line(p, (p[0] + math.cos(a) * ln, p[1] + math.sin(a) * ln), 1.2, 0.6, c, 0.3)
    return cv.finish(), T


def grass_blade(cv, rnd, base, height, lean, width, col):
    pts = []
    for t in np.linspace(0, 1, 7):
        pts.append((base[0] + lean * height * t * t, base[1] - height * t))
    cv.polyline(pts, width, 0.5, col, 0.35)


def atlas_flowers(seed=13):
    """Bloem/gras-atlas 1024², 3 × 2 tegels van 340 × 512: gras, wilde bloemen,
    lavendel / brem, oleander, droog gras."""
    cv = Canvas(1024, 1024, seed)
    rnd = random.Random(seed)
    T = {}
    TW = 340

    def rect(c, r):
        return (c * TW, r * 512, c * TW + TW, r * 512 + 512)

    def blades(r, n, cols, hmin=0.45, hmax=0.95, wmin=2.5, wmax=5.0):
        x0, y0, x1, y1 = r
        for k in range(n):
            d = k / n
            bx = x0 + (x1 - x0) * (0.5 + rnd.gauss(0, 0.16))
            h = (y1 - y0) * rnd.uniform(hmin, hmax)
            lean = rnd.uniform(-0.45, 0.45) + (bx - (x0 + x1) / 2) / (x1 - x0) * 0.8
            c = jit(rnd.choice(cols), rnd, 0.08, (0.6 + 0.45 * d, 0.75 + 0.45 * d))
            grass_blade(cv, rnd, (bx, y1 - 3), h, lean, rnd.uniform(wmin, wmax), c)

    greens = [(0.30, 0.48, 0.14), (0.38, 0.55, 0.18), (0.45, 0.58, 0.22), (0.55, 0.56, 0.28)]
    r = rect(0, 0)
    T['gras'] = cv.tile(*r)
    blades(r, 170, greens)
    # wilde bloemen: gras + klaprozen, margrieten, korenbloemen, boterbloemen
    r = rect(1, 0)
    T['bloemen'] = cv.tile(*r)
    blades(r, 80, greens, 0.3, 0.7)
    x0, y0, x1, y1 = r
    for k in range(34):
        bx = x0 + (x1 - x0) * (0.5 + rnd.gauss(0, 0.2))
        h = (y1 - y0) * rnd.uniform(0.35, 0.92)
        lean = rnd.uniform(-0.15, 0.15)
        top = (bx + lean * h, y1 - h)
        cv.polyline([(bx, y1 - 3), ((bx + top[0]) / 2 + rnd.uniform(-6, 6), (y1 + top[1]) / 2), top], 1.6, 1.1,
                    (0.30, 0.45, 0.16), 0.2)
        kind = rnd.choice(['klaproos', 'klaproos', 'margriet', 'margriet', 'korenbloem', 'boterbloem'])
        if kind == 'klaproos':
            for m in range(4):
                a = m * math.pi / 2 + rnd.uniform(-0.3, 0.3)
                cv.ellipse((top[0] + math.cos(a) * 6, top[1] + math.sin(a) * 5), 9, 7, a,
                           jit((0.86, 0.12, 0.08), rnd, 0.05))
            cv.ellipse(top, 3.5, 3.5, 0, (0.1, 0.08, 0.06))
        elif kind == 'margriet':
            for m in range(13):
                a = m * 2 * math.pi / 13
                cv.ellipse((top[0] + math.cos(a) * 8, top[1] + math.sin(a) * 6), 6.5, 2.2, a, (0.95, 0.95, 0.9), 0.15)
            cv.ellipse(top, 4, 3.5, 0, (0.95, 0.75, 0.1))
        elif kind == 'korenbloem':
            for m in range(9):
                a = m * 2 * math.pi / 9
                cv.ellipse((top[0] + math.cos(a) * 6, top[1] + math.sin(a) * 5), 5, 2.4, a, (0.28, 0.42, 0.85))
            cv.ellipse(top, 3, 3, 0, (0.25, 0.2, 0.45))
        else:
            for m in range(5):
                a = m * 2 * math.pi / 5
                cv.ellipse((top[0] + math.cos(a) * 4.5, top[1] + math.sin(a) * 4), 5, 4, a, (0.98, 0.82, 0.1))
    # lavendel: grijsgroen blad onderin, aren met paarse bloempjes bovenin
    r = rect(2, 0)
    T['lavendel'] = cv.tile(*r)
    x0, y0, x1, y1 = r
    blades(r, 90, [(0.42, 0.50, 0.36), (0.48, 0.55, 0.40), (0.36, 0.44, 0.32)], 0.15, 0.42, 2.0, 3.2)
    for k in range(55):
        d = k / 55
        bx = x0 + (x1 - x0) * (0.5 + rnd.gauss(0, 0.08))
        a = -math.pi / 2 + rnd.gauss(0, 0.28)
        L = (y1 - y0) * rnd.uniform(0.7, 0.95)
        top = (bx + math.cos(a) * L, y1 - 3 + math.sin(a) * L)
        cv.line((bx, y1 - 3), top, 1.4, 1.0, (0.40, 0.48, 0.32), 0.2)
        spike = rnd.uniform(0.2, 0.3)
        for m in range(14):
            t = 1 - spike * m / 13
            p = (bx + math.cos(a) * L * t, y1 - 3 + math.sin(a) * L * t)
            c = jit((0.46, 0.34, 0.70), rnd, 0.1, (0.6 + 0.5 * d, 0.75 + 0.5 * d))
            for side in (-1, 1):
                cv.ellipse((p[0] + side * 3.2, p[1]), 3.6, 3.0, 0, c, 0.3)
    # brem: dunne groene stengels met gele vlinderbloempjes
    r = rect(0, 1)
    T['brem'] = cv.tile(*r)
    x0, y0, x1, y1 = r
    for k in range(70):
        d = k / 70
        bx = x0 + (x1 - x0) * (0.5 + rnd.gauss(0, 0.06))
        a = -math.pi / 2 + rnd.gauss(0, 0.4)
        L = (y1 - y0) * rnd.uniform(0.55, 0.95)
        pts = [(bx, y1 - 3)]
        for m in range(6):
            a += rnd.uniform(-0.08, 0.08)
            pts.append((pts[-1][0] + math.cos(a) * L / 6, pts[-1][1] + math.sin(a) * L / 6))
        cv.polyline(pts, 1.8, 0.9, jit((0.28, 0.42, 0.14), rnd, 0.1, (0.7 + 0.4 * d, 0.8 + 0.4 * d)), 0.25)
        for m in range(int(rnd.uniform(6, 14))):
            t = rnd.uniform(0.35, 1.0)
            i = min(int(t * 6), 5)
            p = pts[i]
            c = jit((0.98, 0.80, 0.08), rnd, 0.06, (0.75 + 0.3 * d, 0.85 + 0.25 * d))
            cv.ellipse((p[0] + rnd.uniform(-5, 5), p[1] + rnd.uniform(-4, 4)), 5.5, 4.2, rnd.uniform(0, 3), c, 0.3)
    # oleander: lancetbladeren + roze en witte bloemtrossen
    r = rect(1, 1)
    T['oleander'] = cv.tile(*r)
    x0, y0, x1, y1 = r
    leaf_cluster(cv, r, rnd, 'lancet', (70, 105), 0.2, [(0.22, 0.42, 0.16), (0.26, 0.46, 0.18)], n_side=5,
                 leaves_per=3, petiole=0.03, twig=(0.30, 0.38, 0.2))
    for k in range(7):
        cx = x0 + (x1 - x0) * rnd.uniform(0.2, 0.8)
        cy = y0 + (y1 - y0) * rnd.uniform(0.12, 0.5)
        pink = rnd.random() < 0.75
        for m in range(int(rnd.uniform(4, 8))):
            fx, fy = cx + rnd.uniform(-26, 26), cy + rnd.uniform(-20, 20)
            base = (0.93, 0.42, 0.58) if pink else (0.97, 0.95, 0.93)
            c = jit(base, rnd, 0.06)
            rot = rnd.uniform(0, 1)
            for p in range(5):
                a = (p + rot) * 2 * math.pi / 5
                cv.ellipse((fx + math.cos(a) * 6.5, fy + math.sin(a) * 6.5), 7.5, 5, a + 0.5, c, 0.3)
            cv.ellipse((fx, fy), 2.5, 2.5, 0, tuple(v * 0.75 for v in c))
    # droog gras met aren (bermen in de Provence)
    r = rect(2, 1)
    T['droog'] = cv.tile(*r)
    x0, y0, x1, y1 = r
    blades(r, 90, [(0.66, 0.60, 0.36), (0.58, 0.54, 0.30), (0.45, 0.50, 0.24)], 0.3, 0.75, 2.0, 3.5)
    for k in range(28):
        bx = x0 + (x1 - x0) * (0.5 + rnd.gauss(0, 0.15))
        a = -math.pi / 2 + rnd.gauss(0, 0.25)
        L = (y1 - y0) * rnd.uniform(0.6, 0.95)
        top = (bx + math.cos(a) * L, y1 - 3 + math.sin(a) * L)
        cv.line((bx, y1 - 3), top, 1.3, 0.9, (0.62, 0.58, 0.36), 0.2)
        for m in range(9):
            t = 1 - 0.18 * m / 8
            p = (bx + math.cos(a) * L * t, y1 - 3 + math.sin(a) * L * t)
            for side in (-1, 1):
                cv.ellipse((p[0] + side * 2.5, p[1]), 3.8, 2.2, a + side * 0.5, (0.80, 0.72, 0.46), 0.3)
    return cv.finish(), T


def atlas_bark(seed=14):
    """Bastatlas 1024² (RGB) + normal map: 4 verticale stroken van 256 px die
    naadloos herhalen (ook rondom): plataan, grijsbruin gegroefd, berk, spar."""
    rng = np.random.default_rng(seed)
    H, W = 1024, 256
    cols, hts = [], []
    # plataan: camouflagevlekken (afbladderende schors)
    n1 = periodic_noise(H, W, rng, 1.6, 1.0, 1.15) + 0.35 * periodic_noise(H, W, rng, 1.0)
    n2 = periodic_noise(H, W, rng, 1.7, 1.0, 1.1)
    pal = np.array([(0.80, 0.78, 0.62), (0.60, 0.61, 0.48), (0.47, 0.50, 0.40), (0.66, 0.58, 0.45),
                    (0.86, 0.84, 0.70)], F32)
    idx = np.clip(((n1 * 0.9 + 1.6) * 1.25).astype(int), 0, 4)
    idx = np.where(n2 > 1.0, 4, idx)
    c = pal[idx]
    c *= (1 + 0.06 * periodic_noise(H, W, rng, 0.6))[..., None]
    h = idx.astype(F32) * 0.25 + 0.1 * periodic_noise(H, W, rng, 0.8)
    cols.append(c)
    hts.append(h)
    # grijsbruin gegroefd (eik, linde, populier, olijf; tint via vertexkleur)
    f = periodic_noise(H, W, rng, 1.2, 1.0, 5.0)
    ridge = 1 - np.abs(np.tanh(f * 1.3))
    ridge = ridge ** 0.8
    fine = periodic_noise(H, W, rng, 0.7)
    h = ridge + 0.15 * fine
    t = np.clip(h, 0, 1)[..., None]
    c = (np.array((0.22, 0.20, 0.17), F32) * (1 - t) + np.array((0.66, 0.62, 0.56), F32) * t)
    c *= (1 + 0.07 * periodic_noise(H, W, rng, 1.2))[..., None]
    cols.append(c)
    hts.append(h * 1.6)
    # berk: wit met horizontale lenticellen en zwarte ruitvlekken
    base = np.ones((H, W, 3), F32) * np.array((0.90, 0.89, 0.85), F32)
    shade_n = periodic_noise(H, W, rng, 1.2, 1.0, 0.5)
    base *= (1 - 0.06 * shade_n)[..., None]
    lent = periodic_noise(H, W, rng, 0.9, 9.0, 1.0)  # horizontaal uitgerekt
    marks = periodic_noise(H, W, rng, 1.8, 2.2, 1.0)
    dark = np.array((0.10, 0.09, 0.08), F32)
    m1 = np.clip((lent - 1.5) * 2.5, 0, 1)
    m2 = np.clip((marks - 1.6) * 3.0, 0, 1)
    grey = np.clip((periodic_noise(H, W, rng, 1.5, 1.0, 0.8) - 1.2) * 2, 0, 1) * 0.35
    c = base * (1 - grey[..., None]) + np.array((0.55, 0.53, 0.50), F32) * grey[..., None]
    mm = np.maximum(m1, m2)[..., None]
    c = c * (1 - mm) + dark * mm
    cols.append(c)
    hts.append(0.4 - 0.5 * np.maximum(m1, m2) + 0.05 * shade_n)
    # spar: roodbruin met kleine schubben
    sc = periodic_noise(H, W, rng, 1.0, 1.0, 1.8, fmin=6)
    cr = 1 - np.abs(np.tanh(sc * 1.5))
    t = np.clip(cr ** 2, 0, 1)[..., None]
    c = np.array((0.22, 0.15, 0.11), F32) * (1 - t) + np.array((0.54, 0.40, 0.31), F32) * t
    c *= (1 + 0.08 * periodic_noise(H, W, rng, 1.3))[..., None]
    cols.append(c)
    hts.append(cr * 1.2)
    rgb = np.concatenate(cols, axis=1)
    hgt = np.concatenate(hts, axis=1)
    # normal map in Blender-oriëntatie (rij 0 = onder) berekenen
    hb = np.flipud(hgt)
    k = 2.2
    du = (np.roll(hb, -1, 1) - np.roll(hb, 1, 1)) * 0.5 * k
    dv = (np.roll(hb, -1, 0) - np.roll(hb, 1, 0)) * 0.5 * k
    n = np.dstack([-du, -dv, np.ones_like(du)])
    n /= np.linalg.norm(n, axis=2, keepdims=True)
    nrm = np.flipud(n * 0.5 + 0.5)
    alpha = np.ones((H, 1024, 1), F32)
    return (np.concatenate([np.clip(rgb, 0, 1), alpha], 2).astype(F32),
            np.concatenate([nrm, alpha], 2).astype(F32),
            {'plataan': (0.0, 0.25), 'bruin': (0.25, 0.5), 'berk': (0.5, 0.75), 'spar': (0.75, 1.0)})


def to_image(name, arr, noncolor=False, jpeg=False):
    """numpy (h, w, 4), rij 0 = boven → Blender-image, verpakt als PNG (met
    alpha) of JPEG (bast: geen alpha nodig, veel kleiner)."""
    h, w = arr.shape[:2]
    img = bpy.data.images.new(name, w, h, alpha=not jpeg)
    if noncolor:
        img.colorspace_settings.name = 'Non-Color'
    img.pixels.foreach_set(np.ascontiguousarray(np.flipud(arr)).astype(F32).ravel())
    if jpeg:
        path = os.path.join(tempfile.mkdtemp(prefix='bast_'), name + '.jpg')
        img.filepath_raw = path
        img.file_format = 'JPEG'
        img.save(quality=90)
        bpy.data.images.remove(img)
        img = bpy.data.images.load(path)
        if noncolor:
            img.colorspace_settings.name = 'Non-Color'
        img.pack()
        return img
    img.file_format = 'PNG'
    img.pack()
    return img


def save_png(arr, path):
    h, w = arr.shape[:2]
    img = bpy.data.images.new('tmp_save', w, h, alpha=True)
    img.pixels.foreach_set(np.ascontiguousarray(np.flipud(arr)).astype(F32).ravel())
    img.filepath_raw = path
    img.file_format = 'PNG'
    img.save()
    bpy.data.images.remove(img)


# ================================================================== materialen

M = {}    # naam → materiaal
TL = {}   # tegels loofatlas (UV-rechthoeken)
TN = {}   # tegels naaldatlas
TF = {}   # tegels bloem/gras-atlas
TB = {}   # bast-stroken (u0, u1)
TI = []   # impostor-tegels: (uv, ortho, zmax)


def _sock(node, ident, out=False):
    return next(s for s in (node.outputs if out else node.inputs) if s.identifier == ident)


def make_mat(name, img, nrm_img=None, alpha=True, rough=0.8, spec=0.35):
    """Principled BSDF: Base Color = textuur × vertexkleur 'Col'; alpha via
    Math-Round (→ glTF alphaMode MASK, cutoff 0.5). Backface culling aan: de
    kaarten hebben echte achterkanten (glTF doubleSided = false)."""
    m = bpy.data.materials.new(name)
    nt = m.node_tree
    b = next(n for n in nt.nodes if n.type == 'BSDF_PRINCIPLED')
    tex = nt.nodes.new('ShaderNodeTexImage')
    tex.image = img
    vc = nt.nodes.new('ShaderNodeVertexColor')
    vc.layer_name = 'Col'
    mix = nt.nodes.new('ShaderNodeMix')
    mix.data_type = 'RGBA'
    mix.blend_type = 'MULTIPLY'
    mix.inputs['Factor'].default_value = 1.0
    nt.links.new(tex.outputs['Color'], _sock(mix, 'A_Color'))
    nt.links.new(vc.outputs['Color'], _sock(mix, 'B_Color'))
    nt.links.new(_sock(mix, 'Result_Color', True), b.inputs['Base Color'])
    if alpha:
        r = nt.nodes.new('ShaderNodeMath')
        r.operation = 'ROUND'
        nt.links.new(tex.outputs['Alpha'], r.inputs[0])
        nt.links.new(r.outputs[0], b.inputs['Alpha'])
    if nrm_img is not None:
        nt_ = nt.nodes.new('ShaderNodeTexImage')
        nt_.image = nrm_img
        nm = nt.nodes.new('ShaderNodeNormalMap')
        nt.links.new(nt_.outputs['Color'], nm.inputs['Color'])
        nt.links.new(nm.outputs['Normal'], b.inputs['Normal'])
    b.inputs['Roughness'].default_value = rough
    b.inputs['Specular IOR Level'].default_value = spec
    m.use_backface_culling = True
    m.surface_render_method = 'DITHERED'
    return m


def make_materials(dump=False):
    arr, t = atlas_leaves()
    TL.update(t)
    M['blad'] = make_mat('Blad', to_image('blad_atlas', arr), rough=0.75)
    if dump:
        save_png(arr, os.path.join(PREV_DIR, 'atlas_blad.png'))
    arr, t = atlas_needles()
    TN.update(t)
    M['naald'] = make_mat('Naald', to_image('naald_atlas', arr), rough=0.85)
    if dump:
        save_png(arr, os.path.join(PREV_DIR, 'atlas_naald.png'))
    arr, t = atlas_flowers()
    TF.update(t)
    M['bloem'] = make_mat('Bloem', to_image('bloem_atlas', arr), rough=0.8)
    if dump:
        save_png(arr, os.path.join(PREV_DIR, 'atlas_bloem.png'))
    col, nrm, strips = atlas_bark()
    TB.update(strips)
    M['bast'] = make_mat('Bast', to_image('bast_atlas', col, jpeg=True),
                         to_image('bast_normal', nrm, noncolor=True, jpeg=True),
                         alpha=False, rough=0.95, spec=0.2)
    if dump:
        save_png(col, os.path.join(PREV_DIR, 'atlas_bast.png'))


# ================================================================== geometrie

Z = Vector((0, 0, 1))


class Geo:
    """Verzamelt vlakken met per hoek UV, kleur (lineair, vermenigvuldiger) en
    normaal; to_object maakt er één mesh van met custom normals."""

    def __init__(self, name):
        self.name = name
        self.co, self.faces, self.uv, self.col, self.nrm, self.fmat, self.mats = [], [], [], [], [], [], []

    def v(self, p):
        self.co.append((p[0], p[1], p[2]))
        return len(self.co) - 1

    def face(self, idx, uvs, cols, nrms, mat):
        if mat not in self.mats:
            self.mats.append(mat)
        self.faces.append(tuple(idx))
        self.uv.extend(uvs)
        self.col.extend(cols)
        self.nrm.extend(tuple(n) for n in nrms)
        self.fmat.append(self.mats.index(mat))

    @property
    def tris(self):
        return sum(len(f) - 2 for f in self.faces)

    def to_object(self, coll):
        me = bpy.data.meshes.new(self.name)
        me.from_pydata(self.co, [], self.faces, shade_flat=False)
        n = len(me.loops)
        assert n == len(self.uv), (n, len(self.uv))
        uvl = me.uv_layers.new(name='UVMap')
        uvl.data.foreach_set('uv', np.asarray(self.uv, F32).ravel())
        ca = me.color_attributes.new('Col', 'FLOAT_COLOR', 'CORNER')
        c = np.ones((n, 4), F32)
        c[:, :3] = np.clip(np.asarray(self.col, F32), 0, 1)
        ca.data.foreach_set('color', c.ravel())
        me.color_attributes.active_color = ca
        me.color_attributes.default_color_name = 'Col'  # anders exporteert glTF een witte COLOR_0
        for m in self.mats:
            me.materials.append(m)
        me.polygons.foreach_set('material_index', np.asarray(self.fmat, np.int32))
        me.normals_split_custom_set(self.nrm)
        me.update()
        o = bpy.data.objects.new(self.name, me)
        coll.objects.link(o)
        return o


def rvec(rnd, s=1.0):
    return Vector((rnd.gauss(0, 1), rnd.gauss(0, 1), rnd.gauss(0, 1))) * (0.577 * s)


def frame0(t):
    ref = Z if abs(t.z) < 0.9 else Vector((1, 0, 0))
    u = t.cross(ref).normalized()
    return u, t.cross(u).normalized()


def child_dir(d, angle, az):
    """Richting die `angle` (rad) van d afwijkt, naar wereld-azimut az."""
    h = Vector((math.cos(az), math.sin(az), 0))
    perp = h - d * h.dot(d)
    if perp.length < 1e-3:
        perp = frame0(d)[0]
    perp.normalize()
    return (d * math.cos(angle) + perp * math.sin(angle)).normalized()


def grow(p0, d0, L, n, rnd, wob=0.1, trop=0.0, droop=0.0):
    """Pad van n stappen: kronkel (wob), groei naar boven (trop) en doorhangen
    dat naar de punt toe toeneemt (droop)."""
    pts = [Vector(p0)]
    d = Vector(d0).normalized()
    p = Vector(p0)
    for i in range(n):
        f = (i + 1) / n
        d = (d + rvec(rnd, wob) + Z * (trop - droop * f)).normalized()
        p = p + d * (L / n)
        pts.append(p.copy())
    return pts


class Br:
    """Tak: pad + stralen; at(f) geeft positie/richting/straal op fractie f."""

    def __init__(self, pts, radii):
        self.pts = [Vector(p) for p in pts]
        self.radii = list(radii)
        self.cum = [0.0]
        for a, b in zip(self.pts, self.pts[1:]):
            self.cum.append(self.cum[-1] + (b - a).length)
        self.L = self.cum[-1]

    def at(self, f):
        s = f * self.L
        n = len(self.pts)
        for i in range(n - 1):
            if s <= self.cum[i + 1] or i == n - 2:
                seg = self.cum[i + 1] - self.cum[i]
                t = 0.0 if seg < 1e-9 else min(max((s - self.cum[i]) / seg, 0.0), 1.0)
                p = self.pts[i].lerp(self.pts[i + 1], t)
                d = (self.pts[i + 1] - self.pts[i]).normalized()
                return p, d, self.radii[i] + (self.radii[i + 1] - self.radii[i]) * t

    def anchors(self, f0, step, rnd):
        out = []
        s = f0 * self.L
        while s <= self.L + 1e-6:
            p, d, _ = self.at(s / max(self.L, 1e-6))
            out.append((p, d))
            s += step * rnd.uniform(0.8, 1.2)
        return out


def bark_tint(tint, rnd=None):
    """Bastkleur: tint, donkerder vlak bij de grond (vocht, schaduw)."""
    def f(q):
        k = 0.72 + 0.28 * min(1.0, max(0.0, (q.z + 0.3) / 1.6))
        return (tint[0] * k, tint[1] * k, tint[2] * k)
    return f


def tube(g, pts, radii, strip, colf, sides=8, mat=None):
    """Buis langs pts met UV's op een bast-strook (u rondom, v langs de tak,
    vierkante texels: één herhaling per 4 × omtrek)."""
    mat = mat or M['bast']
    pts = [Vector(p) for p in pts]
    n = len(pts)
    if not isinstance(radii, (list, tuple)):
        radii = [radii] * n
    u0, u1 = strip
    u0 += 0.6 / 1024
    u1 -= 0.6 / 1024
    vlen = 4.0 * 2 * math.pi * max(radii[0], 0.015)
    rings = []
    dist = 0.0
    u = None
    for i, p in enumerate(pts):
        t = (pts[min(i + 1, n - 1)] - pts[max(i - 1, 0)]).normalized()
        if u is None:
            u, w = frame0(t)
        else:
            u = (u - t * u.dot(t)).normalized()
            w = t.cross(u).normalized()
        if i:
            dist += (p - pts[i - 1]).length
        ring = []
        for j in range(sides + 1):
            a = 2 * math.pi * j / sides
            d = u * math.cos(a) + w * math.sin(a)
            q = p + d * radii[i]
            ring.append((g.v(q), d, (u0 + (u1 - u0) * j / sides, dist / vlen), colf(q)))
        rings.append(ring)
    for i in range(n - 1):
        for j in range(sides):
            c = (rings[i][j], rings[i][j + 1], rings[i + 1][j + 1], rings[i + 1][j])
            g.face([x[0] for x in c], [x[2] for x in c], [x[3] for x in c], [x[1] for x in c], mat)


def limb(g, pts, r0, r1, strip, colf, sides=6):
    n = len(pts)
    radii = [r0 + (r1 - r0) * (i / (n - 1)) ** 0.9 for i in range(n)]
    tube(g, pts, radii, strip, colf, sides)
    return Br(pts, radii)


def card(g, base, up, side, w, h, uvr, mat, colf, nrmf, flip=False):
    """Dubbelzijdige kaart: onderrand-midden op base, omhoog langs up."""
    u0, v0, u1, v1 = uvr
    if flip:
        u0, u1 = u1, u0
    hs = side * (w / 2)
    P = [base - hs, base + hs, base + hs + up * h, base - hs + up * h]
    uvs = [(u0, v0), (u1, v0), (u1, v1), (u0, v1)]
    cols = [colf(q) for q in P]
    nrms = [nrmf(q) for q in P]
    a = [g.v(q) for q in P]
    g.face(a, uvs, cols, nrms, mat)
    b = [g.v(q) for q in P]
    o = (0, 3, 2, 1)
    g.face([b[k] for k in o], [uvs[k] for k in o], [cols[k] for k in o], [nrms[k] for k in o], mat)


def ribbon(g, spine, sides, halfw, uvr, mat, colf, nrmf):
    """Dubbelzijdig lint langs een ruggengraat (naaldtak): u langs de tak
    (u0 = aanhechting), v dwars."""
    u0, v0, u1, v1 = uvr
    n = len(spine)
    cum = [0.0]
    for a, b in zip(spine, spine[1:]):
        cum.append(cum[-1] + (b - a).length)
    L = max(cum[-1], 1e-6)
    left = [s - e * w for s, e, w in zip(spine, sides, halfw)]
    right = [s + e * w for s, e, w in zip(spine, sides, halfw)]
    for i in range(n - 1):
        ua, ub = u0 + (u1 - u0) * cum[i] / L, u0 + (u1 - u0) * cum[i + 1] / L
        P = [left[i], left[i + 1], right[i + 1], right[i]]
        uvs = [(ua, v0), (ub, v0), (ub, v1), (ua, v1)]
        cols = [colf(q) for q in P]
        nrms = [nrmf(q) for q in P]
        a = [g.v(q) for q in P]
        g.face(a, uvs, cols, nrms, mat)
        b = [g.v(q) for q in P]
        o = (0, 3, 2, 1)
        g.face([b[k] for k in o], [uvs[k] for k in o], [cols[k] for k in o], [nrms[k] for k in o], mat)


def lathe_core(g, prof, sides, uvr, mat, colf, center=(0, 0, 0), sx=1.0, sy=1.0):
    """Dekkende kern (omwentelingslichaam, prof = [(r, z)]) met gespiegelde
    tegel-UV's: een dichte loof-tegel zonder naden."""
    u0, v0, u1, v1 = uvr
    cx, cy, cz = center
    rings = []
    for i, (r, z) in enumerate(prof):
        ring = []
        for j in range(sides):
            a = 2 * math.pi * j / sides
            d = Vector((math.cos(a), math.sin(a), 0))
            q = Vector((cx + r * sx * d.x, cy + r * sy * d.y, cz + z))
            nn = (d + Z * 0.35).normalized()
            ring.append((g.v(q), nn, (u0 if j % 2 == 0 else u1, v0 if i % 2 == 0 else v1), colf(q)))
        rings.append(ring)
    for i in range(len(prof) - 1):
        for j in range(sides):
            k = (j + 1) % sides
            c = (rings[i][j], rings[i][k], rings[i + 1][k], rings[i + 1][j])
            g.face([x[0] for x in c], [x[2] for x in c], [x[3] for x in c], [x[1] for x in c], mat)
    if prof[-1][0] > 1e-4:
        c = rings[-1]
        top = Vector((cx, cy, cz + prof[-1][1]))
        t = g.v(top)
        for j in range(sides):
            k = (j + 1) % sides
            g.face([c[j][0], c[k][0], t], [c[j][2], c[k][2], ((u0 + u1) / 2, v0)], [c[j][3], c[k][3], colf(top)],
                   [c[j][1], c[k][1], Z], mat)


class Crown:
    """Ellipsoïde rond de kruin: levert nep-AO (binnen/onder donker) en
    naar buiten wijzende normalen voor de bladkaarten."""

    def __init__(self, c, r):
        self.c = Vector(c)
        self.r = Vector(r)

    @staticmethod
    def of(anchors, pad=0.6):
        P = np.array([tuple(p) for p, _ in anchors], F32)
        c = P.mean(0)
        r = np.percentile(np.abs(P - c), 92, axis=0) * 1.1 + pad
        return Crown(c, np.maximum(r, 0.25))

    def rel(self, q):
        d = q - self.c
        return Vector((d.x / self.r.x, d.y / self.r.y, d.z / self.r.z))

    def out(self, q):
        e = self.rel(q)
        n = Vector((e.x / self.r.x, e.y / self.r.y, e.z / self.r.z))
        return n.normalized() if n.length > 1e-6 else Z.copy()

    def ao(self, q, lo=0.38):
        e = self.rel(q)
        rad = min(e.length, 1.3)
        outer = min(1.0, max(0.0, (rad - 0.15) / 0.85))
        up = min(1.0, max(0.0, e.z * 0.5 + 0.5))
        k = (0.55 * outer + 0.45 * up) ** 0.85
        return lo + (1 - lo) * k


def tint_jit(tint, rnd, amt=0.07, bright=(0.86, 1.06)):
    b = rnd.uniform(*bright)
    return (tint[0] * b * (1 + rnd.uniform(-amt, amt)), tint[1] * b * (1 + rnd.uniform(-amt * 0.6, amt * 0.6)),
            tint[2] * b * (1 + rnd.uniform(-amt, amt)))


def foliage(g, rnd, anchors, crown, tiles, mat, size, per=2, tint=(1, 1, 1), outward=0.6, upw=0.25,
            hang=0.0, max_cards=None, lo=0.38, aspect=1.0, spread=0.35, nup=0.3, tint_amt=0.07):
    """Bladkaarten rond ankerpunten (p, twijgrichting). Elke kaart: onderkant
    bij de twijg, groeit naar buiten/boven, vlak min of meer naar buiten
    gericht; kleur = tint × AO van de kruin; normaal = naar buiten."""
    specs = []
    for p, d in anchors:
        for _ in range(per):
            base = p + rvec(rnd, size * spread)
            o = crown.out(base)
            up = (d * 0.6 + o * outward + rvec(rnd, 0.45) + Z * (upw - hang)).normalized()
            pref = (o + Z * 0.5).normalized()
            side = up.cross(pref)
            if side.length < 1e-3:
                side = frame0(up)[0]
            side = Matrix.Rotation(rnd.uniform(-0.45, 0.45), 3, up) @ side.normalized()
            s = size * rnd.uniform(0.75, 1.25)
            specs.append((base - up * (s * aspect * 0.1), up, side, s, rnd.choice(tiles), rnd.random() < 0.5,
                          tint_jit(tint, rnd, tint_amt), rvec(rnd, 0.3)))
    if max_cards is not None and len(specs) > max_cards:
        specs = rnd.sample(specs, max(0, max_cards))
    for base, up, side, s, uvr, flip, tc, jn in specs:
        def colf(q, tc=tc):
            a = crown.ao(q, lo)
            return (tc[0] * a, tc[1] * a, tc[2] * a)

        def nrmf(q, jn=jn):
            return (crown.out(q) + Z * nup + jn).normalized()
        card(g, base, up, side, s, s * aspect, uvr, mat, colf, nrmf, flip)
    return len(specs)


# ================================================================== soorten

def plataan(coll, name, seed, h=12.0):
    """Plataan van de Franse allée: ~4 m kale stam met camouflagebast, vork in
    3-4 opgaande gesteltakken (vaasvorm), brede luchtige kruin."""
    rnd = random.Random(seed)
    g = Geo(name)
    bc = bark_tint((1.0, 1.0, 1.0))
    fork = 4.0 + rnd.uniform(-0.2, 0.4)
    lean = Vector((rnd.uniform(-0.06, 0.06), rnd.uniform(-0.06, 0.06), 1))
    trunk = grow((0, 0, -0.3), lean, fork + 0.3, 8, rnd, wob=0.035)
    tube(g, trunk, [0.46, 0.39, 0.36, 0.35, 0.34, 0.33, 0.32, 0.32, 0.33], TB['plataan'], bc, sides=12)
    top = trunk[-1]
    limbs, twigs = [], []
    nl = rnd.choice([3, 4, 4])
    a0 = rnd.uniform(0, 2 * math.pi)
    for i in range(nl):
        az = a0 + i * 2 * math.pi / nl + rnd.uniform(-0.3, 0.3)
        d = child_dir(Z, rnd.uniform(0.5, 0.78), az)
        L = (h - fork) * rnd.uniform(0.66, 0.78)
        pts = grow(top - Z * rnd.uniform(0.1, 0.5), d, L, 7, rnd, wob=0.1, trop=0.025)
        limbs.append(limb(g, pts, 0.22, 0.05, TB['plataan'], bc, sides=8))
    # middentakken: vullen de V tussen de gesteltakken
    for i in range(3):
        d = child_dir(Z, rnd.uniform(0.1, 0.3), a0 + (i + 0.5) * 2 * math.pi / 3)
        pts = grow(top - Z * 0.2, d, (h - fork) * rnd.uniform(0.5, 0.62), 4, rnd, wob=0.12, trop=0.02)
        limbs.append(limb(g, pts, 0.1, 0.03, TB['plataan'], bc, sides=6))
    for br in limbs:
        n = rnd.randint(10, 12) if br.L > (h - fork) * 0.64 else rnd.randint(5, 6)
        for k in range(n):
            f = 0.22 + 0.76 * k / (n - 1) + rnd.uniform(-0.03, 0.03)
            p, d, r = br.at(min(f, 1.0))
            ang = rnd.uniform(0.55, 1.0)
            az = rnd.uniform(0, 2 * math.pi)
            cd = child_dir(d, ang, az)
            if Vector((cd.x, cd.y, 0)).dot(Vector((p.x, p.y, 0))) < 0 and rnd.random() < 0.75:
                cd = child_dir(d, ang, az + math.pi)
            L = rnd.uniform(2.0, 3.4) * (1.15 - 0.45 * f)
            pts = grow(p, cd, L, 4, rnd, wob=0.18, trop=0.03, droop=0.1)
            twigs.append(limb(g, pts, min(r * 0.6, 0.085), 0.015, TB['plataan'], bc, sides=4))
    anchors = []
    for br in twigs:
        anchors += br.anchors(0.25, 0.42, rnd)
    for br in limbs:
        anchors += br.anchors(0.55, 0.5, rnd)
    crown = Crown.of(anchors)
    foliage(g, rnd, anchors, crown, [TL['plataan']], M['blad'], 1.3, per=4, tint=(0.98, 1.0, 0.92),
            max_cards=(7800 - g.tris) // 4, lo=0.33)
    return g


def populier(coll, name, seed, h=16.0):
    """Italiaanse (pyramide)populier: rechte stam tot in de top, veel korte
    steil opgaande takken, smalle zuil."""
    rnd = random.Random(seed)
    g = Geo(name)
    bc = bark_tint((0.92, 0.9, 0.86))
    trunk = grow((0, 0, -0.3), Z, h * 0.93, 10, rnd, wob=0.015)
    tube(g, trunk, [0.32 * (1 - 0.86 * i / 10) for i in range(11)], TB['bruin'], bc, sides=8)
    tr = Br(trunk, [0.3] * 11)
    branches = []
    n = 40
    for i in range(n):
        t = 0.09 + 0.83 * i / (n - 1)
        p, d, _ = tr.at(t)
        W = 1.55 * math.sin(math.pi * (0.08 + 0.86 * t)) ** 0.75 * (1.08 - 0.25 * t) + 0.25
        ang = rnd.uniform(0.22, 0.42)
        L = min(W / math.sin(ang) * 0.8, (h - p.z) * 1.1 + 0.4)
        cd = child_dir(Z, ang, i * 2.4 + rnd.uniform(-0.3, 0.3))
        pts = grow(p, cd, L, 3, rnd, wob=0.08, trop=0.03)
        branches.append(limb(g, pts, 0.07 * (1 - 0.5 * t), 0.012, TB['bruin'], bc, sides=4))
    anchors = []
    for br in branches:
        anchors += br.anchors(0.2, 0.42, rnd)
    anchors += tr.anchors(0.85, 0.4, rnd)
    crown = Crown.of(anchors, 0.4)
    foliage(g, rnd, anchors, crown, [TL['ovaal']], M['blad'], 0.85, per=3, tint=(0.9, 0.98, 0.85),
            outward=0.4, upw=0.55, max_cards=(7600 - g.tris) // 4, lo=0.33, spread=0.3)
    return g


def cipres(coll, name, seed, h=9.0):
    """Provençaalse cipres: smalle donkere vlam. Dekkende kern + veel
    rechtopstaande schubbladkaarten."""
    rnd = random.Random(seed)
    g = Geo(name)
    tube(g, [(0, 0, -0.3), (0, 0, 0.9)], [0.17, 0.15], TB['bruin'], bark_tint((0.8, 0.72, 0.62)), sides=7)

    def R(t):
        return 0.82 * math.sin(math.pi * min(1.0, 0.07 + t * 0.98)) ** 0.42 * (1 - t) ** 0.5 + 0.02

    z0 = 0.45
    prof = [(R(i / 11) * 0.7, z0 + (h - z0) * i / 11) for i in range(12)]
    prof[-1] = (0.0, h * 0.985)
    crown = Crown((0, 0, h * 0.5), (0.8, 0.8, h * 0.5))
    lathe_core(g, prof, 8, TN['naalddicht'], M['naald'], lambda q: (0.9 * crown.ao(q, 0.5),) * 3)
    specs = []
    for k in range(780):
        t = rnd.random() ** 1.1
        z = z0 + (h - z0) * t
        a = rnd.uniform(0, 2 * math.pi)
        o = Vector((math.cos(a), math.sin(a), 0))
        rr = R(t) * rnd.uniform(0.55, 1.0)
        s = rnd.uniform(0.75, 1.15) * (0.45 + 0.55 * (1 - t) ** 0.5)
        base = Vector((o.x * rr, o.y * rr, z - s * 0.45))
        up = (Z + o * rnd.uniform(0.1, 0.4) + rvec(rnd, 0.12)).normalized()
        side = Matrix.Rotation(rnd.uniform(-0.5, 0.5), 3, up) @ up.cross(o).normalized()
        specs.append((base, up, side, s))
    for base, up, side, s in specs:
        tc = tint_jit((0.92, 0.95, 0.85), rnd, 0.06)
        card(g, base, up, side, s * 0.8, s, TN['cipres'], M['naald'],
             lambda q, tc=tc: tuple(c * crown.ao(q, 0.45) for c in tc),
             lambda q: (crown.out(q) + Z * 0.2).normalized())
    return g


def spar(coll, name, seed, h=14.0):
    """Fijnspar: kransen horizontale takken die doorhangen en aan de punt iets
    opkrullen; per tak twee naaldlinten (plat + schuin) en een donkere kern."""
    rnd = random.Random(seed)
    g = Geo(name)
    bc = bark_tint((1.0, 1.0, 1.0))
    trunk = grow((0, 0, -0.3), Z, h + 0.2, 10, rnd, wob=0.01)
    tube(g, trunk, [0.03 * h * (1 - 0.92 * i / 10) for i in range(11)], TB['spar'], bc, sides=8)
    Rb = 0.22 * h
    z0 = 0.6
    crown = Crown((0, 0, h * 0.45), (Rb * 0.9, Rb * 0.9, h * 0.55))
    # smalle donkere kern: geen doorkijk door het midden, maar niet zichtbaar als kegel
    prof = [(0.0 if i == 9 else (Rb * 0.22 * (1 - i / 9) + 0.08), z0 + 0.5 + (h - 1.2 - z0) * i / 9) for i in range(10)]
    lathe_core(g, prof, 6, TN['naalddicht'], M['naald'], lambda q: (0.45 * crown.ao(q, 0.45),) * 3)
    z = z0
    w = 0
    while z < h - 0.45:
        t = (z - z0) / (h - z0)
        nb = 6 if t < 0.5 else 5 if t < 0.8 else 4
        L0 = Rb * (1 - t) ** 0.95 + 0.3
        rot = rnd.uniform(0, 2 * math.pi)
        for k in range(nb):
            az = rot + k * 2 * math.pi / nb + rnd.uniform(-0.4, 0.4)
            L = L0 * rnd.uniform(0.85, 1.1)
            elev = -0.15 + 0.55 * t + rnd.uniform(-0.08, 0.08)
            d = (Vector((math.cos(az), math.sin(az), 0)) * math.cos(elev) + Z * math.sin(elev)).normalized()
            pts = grow((0, 0, z), d, L, 3, rnd, wob=0.05, droop=0.35 * (1 - t) + 0.05)
            # punt licht opkrullen
            pts[-1] = pts[-1] + Z * (0.12 * L)
            if L > 0.9:
                tube(g, pts[:3], [0.045 * (1 - t) + 0.015, 0.025, 0.012], TB['spar'], bc, sides=3)
            hw = [L * 0.26, L * 0.24, L * 0.18, L * 0.1]
            dirn = (pts[-1] - pts[0]).normalized()
            e = dirn.cross(Z).normalized()
            tc = tint_jit((0.9, 0.95, 0.9), rnd, 0.06)

            def colf(q, tc=tc):
                a = crown.ao(q, 0.32)
                return (tc[0] * a, tc[1] * a, tc[2] * a)

            def nrmf(q):
                return (crown.out(q) + Z * 0.6).normalized()
            tilt = rnd.uniform(-0.25, 0.25)
            ea = Matrix.Rotation(tilt, 3, dirn) @ e
            ribbon(g, pts, [ea] * 4, hw, TN['spar'], M['naald'], colf, nrmf)
            # hangend gordijn van zijtwijgen onder de tak (zichtbaar van opzij)
            eb = Matrix.Rotation(rnd.choice((-1, 1)) * rnd.uniform(1.3, 1.6), 3, dirn) @ e
            sp2 = [p - Z * (0.55 * x) for p, x in zip(pts, hw)]
            sp2[0] = sp2[0] + dirn * (0.15 * L)
            ribbon(g, sp2, [eb] * 4, [x * 0.85 for x in hw], TN['spar'], M['naald'], colf, nrmf)
        z += rnd.uniform(0.38, 0.6) * (1.0 - 0.3 * t)
        w += 1
    # topscheut
    tc = (0.95, 1.0, 0.9)
    card(g, Vector((0, 0, h - 0.6)), Z, Vector((1, 0, 0)), 0.5, 1.0, TN['cipres'], M['naald'],
         lambda q: tc, lambda q: Z.copy())
    card(g, Vector((0, 0, h - 0.6)), Z, Vector((0, 1, 0)), 0.5, 1.0, TN['cipres'], M['naald'],
         lambda q: tc, lambda q: Z.copy())
    return g


def eik(coll, name, seed, h=10.5, linde=False):
    """Eik (korte stam, wijd uitwaaierende kronkelige gesteltakken, brede
    kruin) of linde (doorgaande stam, eivormige kruin)."""
    rnd = random.Random(seed)
    g = Geo(name)
    bc = bark_tint((0.95, 0.88, 0.78) if not linde else (0.88, 0.86, 0.82))
    fork = rnd.uniform(2.3, 2.9) if not linde else 3.0
    trunk_top = h * 0.82 if linde else fork
    trunk = grow((0, 0, -0.3), Vector((rnd.uniform(-0.1, 0.1), rnd.uniform(-0.1, 0.1), 1)), trunk_top + 0.3,
                 8 if linde else 5, rnd, wob=0.05)
    nr = len(trunk)
    r0 = 0.48 if not linde else 0.42
    tube(g, trunk, [r0 * (1.12 if i == 0 else 1.0) * (1 - (0.35 if not linde else 0.85) * i / (nr - 1))
                    for i in range(nr)], TB['bruin'], bc, sides=12)
    trb = Br(trunk, [r0] * nr)
    limbs, twigs = [], []
    nl = rnd.randint(5, 6) if not linde else 7
    a0 = rnd.uniform(0, 2 * math.pi)
    for i in range(nl):
        az = a0 + i * 2.4 + rnd.uniform(-0.3, 0.3)
        if linde:
            f = 0.38 + 0.5 * i / (nl - 1)
            p, _, _ = trb.at(f)
            ang = rnd.uniform(0.75, 1.0) * (1.1 - 0.4 * f)
            L = (h * 0.42) * (1.15 - 0.75 * f) + 0.8
            pts = grow(p, child_dir(Z, ang, az), L, 6, rnd, wob=0.12, trop=0.05)
            limbs.append(limb(g, pts, 0.17 * (1.2 - 0.6 * f), 0.04, TB['bruin'], bc, sides=6))
        else:
            p = trunk[-1] - Z * rnd.uniform(0.0, 0.5)
            ang = rnd.uniform(0.65, 1.05)
            L = h * rnd.uniform(0.48, 0.58)
            pts = grow(p, child_dir(Z, ang, az), L, 7, rnd, wob=0.2, trop=0.06)
            limbs.append(limb(g, pts, 0.25, 0.05, TB['bruin'], bc, sides=7))
    for br in limbs:
        n = rnd.randint(8, 10)
        for k in range(n):
            f = 0.25 + 0.73 * k / (n - 1)
            p, d, r = br.at(f)
            ang = rnd.uniform(0.5, 1.0)
            az = rnd.uniform(0, 2 * math.pi)
            cd = child_dir(d, ang, az)
            if cd.z < -0.2:
                cd = child_dir(d, ang, az + math.pi)
            L = rnd.uniform(1.4, 2.8) * (1.1 - 0.35 * f)
            pts = grow(p, cd, L, 3, rnd, wob=0.22, trop=0.04, droop=0.05)
            twigs.append(limb(g, pts, min(r * 0.6, 0.08), 0.015, TB['bruin'], bc, sides=4))
    anchors = []
    for br in twigs:
        anchors += br.anchors(0.25, 0.38, rnd)
    for br in limbs:
        anchors += br.anchors(0.6, 0.5, rnd)
    if linde:
        anchors += trb.anchors(0.9, 0.5, rnd)
    crown = Crown.of(anchors)
    foliage(g, rnd, anchors, crown, [TL['ovaal' if linde else 'eik']], M['blad'], 1.15, per=4,
            tint=(0.92, 0.97, 0.86) if not linde else (0.95, 1.0, 0.9), max_cards=(7800 - g.tris) // 4, lo=0.32)
    return g


def berk(coll, name, seed, h=11.0):
    """Berk: slanke witte stam met zwarte vlekken, opgaande takken met
    hangende twijgen, luchtige lichte kruin."""
    rnd = random.Random(seed)
    g = Geo(name)
    bc = bark_tint((1.0, 1.0, 1.0))
    trunk = grow((0, 0, -0.3), Vector((0.08, 0.03, 1)), h * 0.92, 9, rnd, wob=0.05)
    tube(g, trunk, [0.21 * (1 - 0.85 * i / 9) for i in range(10)], TB['berk'], bc, sides=8)
    tr = Br(trunk, [0.2] * 10)
    branches, twigs = [], []
    n = 15
    for i in range(n):
        f = 0.33 + 0.6 * i / (n - 1)
        p, d, _ = tr.at(f)
        ang = rnd.uniform(0.55, 0.85)
        L = rnd.uniform(1.8, 3.2) * (1.15 - 0.6 * (f - 0.33))
        pts = grow(p, child_dir(d, ang, i * 2.4), L, 4, rnd, wob=0.12, trop=0.02, droop=0.12)
        br = limb(g, pts, 0.06 * (1.2 - f), 0.012, TB['berk'], bc, sides=4)
        branches.append(br)
        for k in range(4):
            q, dd, r = br.at(0.35 + 0.18 * k)
            cd = child_dir(dd, rnd.uniform(0.4, 0.9), rnd.uniform(0, 2 * math.pi))
            pts2 = grow(q, cd, rnd.uniform(1.0, 1.8), 3, rnd, wob=0.1, droop=0.55)
            twigs.append(limb(g, pts2, 0.016, 0.006, TB['bruin'], bark_tint((0.45, 0.35, 0.3)), sides=3))
    anchors = []
    for br in twigs:
        anchors += br.anchors(0.25, 0.35, rnd)
    for br in branches:
        anchors += br.anchors(0.6, 0.45, rnd)
    crown = Crown.of(anchors)
    foliage(g, rnd, anchors, crown, [TL['ovaal']], M['blad'], 0.75, per=3, tint=(1.0, 1.0, 0.8),
            hang=0.5, outward=0.35, max_cards=(6000 - g.tris) // 4, lo=0.45, spread=0.3)
    return g


def olijf(coll, name, seed, h=5.0):
    """Olijfboom: drie in elkaar gedraaide knoestige stammen, laag en breed,
    grijsgroen blad met zilveren onderkant."""
    rnd = random.Random(seed)
    g = Geo(name)
    bc = bark_tint((0.82, 0.8, 0.76))
    tops = []
    for k in range(3):
        az = k * 2 * math.pi / 3 + rnd.uniform(-0.2, 0.2)
        pts = []
        for i in range(8):
            z = -0.3 + i * (2.0 / 7)
            r = 0.14 + 0.09 * math.sin(i * 1.3 + k * 2) + 0.06 * i / 7
            a = az + i * 0.42
            pts.append(Vector((r * math.cos(a), r * math.sin(a), z)))
        radii = [0.24 * (1.25 if i == 0 else 1.0) * (1 - 0.35 * i / 7) * rnd.uniform(0.9, 1.1) for i in range(8)]
        tube(g, pts, radii, TB['bruin'], bc, sides=8)
        tops.append((pts[-1], (pts[-1] - pts[-3]).normalized(), az))
    limbs, twigs = [], []
    for p, d, az in tops:
        for j in range(3):
            cd = child_dir(Vector((d.x * 0.3, d.y * 0.3, 1)).normalized(), rnd.uniform(0.45, 1.05),
                           az + rnd.uniform(-0.5, 0.5) + (j - 1) * 0.8)
            pts = grow(p, cd, rnd.uniform(1.8, 2.5), 5, rnd, wob=0.28, trop=0.05)
            limbs.append(limb(g, pts, 0.14, 0.035, TB['bruin'], bc, sides=6))
    for br in limbs:
        for k in range(5):
            q, dd, r = br.at(0.3 + 0.16 * k)
            cd = child_dir(dd, rnd.uniform(0.5, 1.0), rnd.uniform(0, 2 * math.pi))
            if cd.z < 0:
                cd.z = abs(cd.z)
            pts = grow(q, cd, rnd.uniform(0.8, 1.4), 3, rnd, wob=0.25, droop=0.1)
            twigs.append(limb(g, pts, 0.035, 0.01, TB['bruin'], bc, sides=3))
    anchors = []
    for br in twigs:
        anchors += br.anchors(0.2, 0.3, rnd)
    for br in limbs:
        anchors += br.anchors(0.55, 0.4, rnd)
    crown = Crown.of(anchors, 0.5)
    foliage(g, rnd, anchors, crown, [TL['lancet']], M['blad'], 0.85, per=4, tint=(0.95, 0.98, 0.92),
            max_cards=(7000 - g.tris) // 4, lo=0.4, upw=0.35)
    return g


def struik(coll, name, seed, h=1.3, w=1.6, tile='ovaal', tint=(0.85, 0.95, 0.8), bloem=None, n_bloem=0,
           budget=2400):
    """Struik: een bundel stengels uit de grond met bladkaarten erlangs en een
    rokje kaarten tegen de grond; optioneel bloemkaarten aan de buitenkant."""
    rnd = random.Random(seed)
    g = Geo(name)
    bc = bark_tint((0.7, 0.6, 0.5))
    stems = []
    for k in range(8):
        az = k * 2.4 + rnd.uniform(-0.3, 0.3)
        d = child_dir(Z, rnd.uniform(0.25, 0.85), az)
        L = h * rnd.uniform(0.75, 1.0) / max(d.z, 0.5)
        pts = grow((d.x * 0.05, d.y * 0.05, -0.2), d, L, 3, rnd, wob=0.15, trop=0.04)
        stems.append(limb(g, pts, 0.025 * w, 0.008, TB['bruin'], bc, sides=3))
    anchors = []
    for br in stems:
        anchors += br.anchors(0.3, 0.17 * max(w, h), rnd)
    for k in range(10):
        a = rnd.uniform(0, 2 * math.pi)
        rr = w * rnd.uniform(0.2, 0.42)
        anchors.append((Vector((math.cos(a) * rr, math.sin(a) * rr, 0.05)),
                        Vector((math.cos(a), math.sin(a), 0.6)).normalized()))
    crown = Crown((0, 0, h * 0.45), (w * 0.55, w * 0.55, h * 0.6))
    n_fl = n_bloem
    foliage(g, rnd, anchors, crown, [TL[tile]], M['blad'], 0.38 * max(w, h) ** 0.6, per=6, tint=tint,
            max_cards=(budget - g.tris - n_fl * 4) // 4, lo=0.35)
    if bloem:
        fa = []
        for k in range(n_fl):
            a = rnd.uniform(0, 2 * math.pi)
            el = rnd.uniform(0.15, 1.2)
            o = Vector((math.cos(a) * math.cos(el), math.sin(a) * math.cos(el), math.sin(el)))
            p = crown.c + Vector((o.x * crown.r.x, o.y * crown.r.y, o.z * crown.r.z)) * 0.75
            fa.append((p, o))
        foliage(g, rnd, fa, crown, [TF[bloem]], M['bloem'], 0.42, per=1, tint=(1, 1, 1), outward=0.9, upw=0.5,
                lo=0.6, aspect=1.5, spread=0.1)
    return g


def brem(coll, name, seed, h=1.4, w=1.6):
    """Brem: koepel van rechtopstaande groene twijgen vol gele bloempjes."""
    rnd = random.Random(seed)
    g = Geo(name)
    crown = Crown((0, 0, h * 0.4), (w * 0.55, w * 0.55, h * 0.65))
    for k in range(90):
        a = rnd.uniform(0, 2 * math.pi)
        rr = w * 0.35 * math.sqrt(rnd.random())
        o = Vector((math.cos(a), math.sin(a), 0))
        base = Vector((o.x * rr, o.y * rr, -0.05))
        lean = rr / (w * 0.35)
        up = (Z + o * (0.25 + 0.7 * lean) + rvec(rnd, 0.15)).normalized()
        s = h * rnd.uniform(0.75, 1.05) * (1.1 - 0.35 * lean)
        side = Matrix.Rotation(rnd.uniform(-0.7, 0.7), 3, up) @ up.cross(o if o.length else Vector((1, 0, 0)))
        if side.length < 1e-3:
            side = Vector((0, 1, 0))
        tc = tint_jit((1, 1, 1), rnd, 0.05, (0.85, 1.0))
        card(g, base, up, side.normalized(), s / 1.5, s, TF['brem'], M['bloem'],
             lambda q, tc=tc: tuple(c * crown.ao(q, 0.45) for c in tc),
             lambda q: (crown.out(q) + Z * 0.4).normalized(), rnd.random() < 0.5)
    return g


def lavendel(coll, name, seed, rows=3, length=5.0):
    """Lavendelveldje (Provence): 3 rijen bolle kussens langs Y."""
    rnd = random.Random(seed)
    g = Geo(name)
    for r in range(rows):
        x = (r - (rows - 1) / 2) * 1.3
        n = int(length / 0.72)
        for i in range(n):
            y = -length / 2 + (i + 0.5) * (length / n)
            c = Vector((x + rnd.uniform(-0.06, 0.06), y + rnd.uniform(-0.05, 0.05), 0))
            crown = Crown(c + Vector((0, 0, 0.25)), (0.45, 0.45, 0.4))
            rot = rnd.uniform(0, 1)
            # buitenring: sterk naar buiten hellend (bolle flank), binnenring steiler
            for ring, nk, tilt, s0, r0 in ((0, 10, (1.1, 1.5), 0.42, 0.1), (1, 7, (0.35, 0.6), 0.5, 0.05)):
                for k in range(nk):
                    a = (k + rot + ring * 0.5) * 2 * math.pi / nk
                    o = Vector((math.cos(a), math.sin(a), 0))
                    up = (Z + o * rnd.uniform(*tilt)).normalized()
                    s = s0 * rnd.uniform(0.9, 1.15)
                    side = Matrix.Rotation(rnd.uniform(-0.3, 0.3), 3, up) @ up.cross(o).normalized()
                    card(g, c + o * r0 - Vector((0, 0, 0.04)), up, side, s, s * 1.5, TF['lavendel'], M['bloem'],
                         lambda q, crown=crown: (crown.ao(q, 0.55),) * 3,
                         lambda q, crown=crown: (crown.out(q) + Z * 0.8).normalized(), rnd.random() < 0.5)
            s = rnd.uniform(0.55, 0.65)
            for k in range(2):
                side = Vector((1, 0, 0)) if k == 0 else Vector((0, 1, 0))
                card(g, c, Z, side, s, s * 1.5, TF['lavendel'], M['bloem'],
                     lambda q, crown=crown: (crown.ao(q, 0.55),) * 3, lambda q: Z.copy(), k == 1)
    return g


def haag(coll, name, seed, length=4.0, hgt=1.3, depth=0.8):
    """Gesnoeide haag langs Y: dekkende afgeronde kern met loof-tegel +
    uitstekende blaadjes voor een rafelige rand."""
    rnd = random.Random(seed)
    g = Geo(name)
    u0, v0, u1, v1 = TN['haag']
    hd = depth / 2
    prof = [(-hd + 0.02, -0.05), (-hd - 0.02, hgt * 0.45), (-hd, hgt * 0.82), (-hd + 0.1, hgt * 0.97),
            (0, hgt), (hd - 0.1, hgt * 0.97), (hd, hgt * 0.82), (hd + 0.02, hgt * 0.45), (hd - 0.02, -0.05)]
    ny = 8
    crown = Crown((0, 0, hgt * 0.55), (hd * 1.2, length / 2, hgt * 0.6))
    tint = (1.0, 1.0, 1.0)

    def colf(q):
        a = 0.6 + 0.4 * min(1.0, max(0.0, q.z / hgt)) ** 0.7
        return (tint[0] * a, tint[1] * a, tint[2] * a)
    grid = []
    for i in range(ny + 1):
        y = -length / 2 + length * i / ny
        row = []
        for j, (x, z) in enumerate(prof):
            q = Vector((x + rnd.uniform(-0.015, 0.015), y, z))
            nn = Vector((x / hd, 0, max(0.0, (z - hgt * 0.7) / (hgt * 0.3)) * 1.2)).normalized() \
                if (abs(x) > 1e-4 or z > hgt * 0.9) else Z.copy()
            if abs(x) < 1e-4:
                nn = Z.copy()
            row.append((g.v(q), nn, (u0 if i % 2 == 0 else u1, v0 if j % 2 == 0 else v1), colf(q)))
        grid.append(row)
    for i in range(ny):
        for j in range(len(prof) - 1):
            c = (grid[i][j], grid[i][j + 1], grid[i + 1][j + 1], grid[i + 1][j])
            # draairichting: normaal naar buiten (profiel loopt van -x via de top naar +x)
            c = c[::-1]
            g.face([x[0] for x in c], [x[2] for x in c], [x[3] for x in c], [x[1] for x in c], M['naald'])
    for i, s in ((0, -1), (ny, 1)):
        row = grid[i]
        idx = [x[0] for x in row]
        uvs = [(u0 + (u1 - u0) * (x + hd) / depth, v0 + (v1 - v0) * max(0.0, z) / hgt) for x, z in prof]
        cols = [x[3] for x in row]
        nrms = [Vector((0, s, 0))] * len(row)
        if s > 0:
            g.face(idx, uvs, cols, nrms, M['naald'])
        else:
            g.face(idx[::-1], uvs[::-1], cols[::-1], nrms, M['naald'])
    # uitstekende blaadjes over het oppervlak
    anchors = []
    for k in range(300):
        y = rnd.uniform(-length / 2 + 0.1, length / 2 - 0.1)
        side = rnd.random()
        if side < 0.4:
            p = Vector((rnd.uniform(-hd * 0.8, hd * 0.8), y, hgt * 0.9))
            d = Z.copy()
        else:
            sx = -1 if side < 0.7 else 1
            p = Vector((sx * hd * 0.9, y, rnd.uniform(0.35, hgt * 0.85)))
            d = Vector((sx * 0.3, 0, 1)).normalized()
        anchors.append((p, d))
    foliage(g, rnd, anchors, crown, [TL['ovaal']], M['blad'], 0.2, per=1, tint=(0.45, 0.62, 0.42),
            outward=0.25, upw=0.6, lo=0.6, spread=0.05)
    return g


def bloemen(coll, name, seed, w=2.6, d=1.4):
    """Bloemenstrook in de berm: graspollen (vers en droog) en wilde bloemen
    als gekruiste kaarten."""
    rnd = random.Random(seed)
    g = Geo(name)

    def colf_for(h, tc):
        return lambda q: tuple(c * (0.55 + 0.45 * min(1.0, max(0.0, q.z / h))) for c in tc)
    items = [('gras', 30, 0.35, 0.6), ('droog', 8, 0.45, 0.7), ('bloemen', 20, 0.45, 0.75)]
    for tile, n, h0, h1 in items:
        for k in range(n):
            p = Vector((rnd.uniform(-d / 2, d / 2), rnd.uniform(-w / 2, w / 2), -0.03))
            h = rnd.uniform(h0, h1)
            a = rnd.uniform(0, math.pi)
            tc = tint_jit((1, 1, 1), rnd, 0.05, (0.85, 1.0))
            for j in range(2):
                side = Vector((math.cos(a + j * math.pi / 2), math.sin(a + j * math.pi / 2), 0))
                up = (Z + rvec(rnd, 0.1)).normalized()
                card(g, p, up, side, h / 1.5, h, TF[tile], M['bloem'], colf_for(h, tc),
                     lambda q: (Z + Vector((0.2, 0, 0))).normalized(), rnd.random() < 0.5)
    return g


# ================================================================== impostors

IMPOSTOR_SRC = ['G07_eik', 'G08_eik', 'G09_berk', 'G01_plataan', 'G05_spar', 'G06_spar', 'G03_populier',
                'G04_cipres']


def flat_mat(m, L=(0.6, 0.3, 0.75), amb=0.55, dif=0.6):
    """Bake-variant van een materiaal: emissie = textuur × vertexkleur ×
    (amb + dif·max(0, N·L)), alpha via Round. Geen schaduwstralen: in Cycles
    zou de samenvallende achterkant van elke kaart het hemellicht blokkeren."""
    src = next(n for n in m.node_tree.nodes if n.type == 'TEX_IMAGE' and n.image.colorspace_settings.name != 'Non-Color')
    bm = bpy.data.materials.new(m.name + '_bake')
    nt = bm.node_tree
    for n in list(nt.nodes):
        nt.nodes.remove(n)
    out = nt.nodes.new('ShaderNodeOutputMaterial')
    tex = nt.nodes.new('ShaderNodeTexImage')
    tex.image = src.image
    vc = nt.nodes.new('ShaderNodeVertexColor')
    vc.layer_name = 'Col'
    mul = nt.nodes.new('ShaderNodeMix')
    mul.data_type = 'RGBA'
    mul.blend_type = 'MULTIPLY'
    mul.inputs['Factor'].default_value = 1.0
    nt.links.new(tex.outputs['Color'], _sock(mul, 'A_Color'))
    nt.links.new(vc.outputs['Color'], _sock(mul, 'B_Color'))
    geo = nt.nodes.new('ShaderNodeNewGeometry')
    dot = nt.nodes.new('ShaderNodeVectorMath')
    dot.operation = 'DOT_PRODUCT'
    nt.links.new(geo.outputs['Normal'], dot.inputs[0])
    dot.inputs[1].default_value = Vector(L).normalized()
    lam = nt.nodes.new('ShaderNodeMath')
    lam.operation = 'MAXIMUM'
    nt.links.new(_sock(dot, 'Value', True), lam.inputs[0])
    lam.inputs[1].default_value = 0.0
    sh = nt.nodes.new('ShaderNodeMath')
    sh.operation = 'MULTIPLY_ADD'
    nt.links.new(lam.outputs[0], sh.inputs[0])
    sh.inputs[1].default_value = dif
    sh.inputs[2].default_value = amb
    mul2 = nt.nodes.new('ShaderNodeMix')
    mul2.data_type = 'RGBA'
    mul2.blend_type = 'MULTIPLY'
    mul2.inputs['Factor'].default_value = 1.0
    nt.links.new(_sock(mul, 'Result_Color', True), _sock(mul2, 'A_Color'))
    nt.links.new(sh.outputs[0], _sock(mul2, 'B_Color'))
    em = nt.nodes.new('ShaderNodeEmission')
    nt.links.new(_sock(mul2, 'Result_Color', True), em.inputs['Color'])
    em.inputs['Strength'].default_value = 1.0
    tr = nt.nodes.new('ShaderNodeBsdfTransparent')
    mx = nt.nodes.new('ShaderNodeMixShader')
    rd = nt.nodes.new('ShaderNodeMath')
    rd.operation = 'ROUND'
    nt.links.new(tex.outputs['Alpha'], rd.inputs[0])
    nt.links.new(rd.outputs[0], mx.inputs['Fac'])
    nt.links.new(tr.outputs[0], mx.inputs[1])
    nt.links.new(em.outputs[0], mx.inputs[2])
    nt.links.new(mx.outputs[0], out.inputs['Surface'])
    bm.use_backface_culling = True
    return bm


def bake_impostors(coll, objs, res=(256, 512), dump=False):
    """Rendert bomen orthografisch van opzij (Cycles CPU: geen GPU nodig) naar
    een RGBA-atlas van 4 × 2 tegels."""
    sc = bpy.context.scene
    flat = {m: flat_mat(m) for m in M.values()}
    swapped = []
    for name in IMPOSTOR_SRC:
        me = objs[name].data
        orig = list(me.materials)
        swapped.append((me, orig))
        for i, m in enumerate(orig):
            me.materials[i] = flat[m]
    tmp = tempfile.mkdtemp(prefix='imp_')
    cam = bpy.data.objects.new('ImpCam', bpy.data.cameras.new('ImpCam'))
    sc.collection.objects.link(cam)
    cam.data.type = 'ORTHO'
    cam.data.clip_end = 200
    sun = bpy.data.objects.new('ImpSun', bpy.data.lights.new('ImpSun', 'SUN'))
    sun.data.energy = 3.0
    sun.data.angle = math.radians(5)
    sun.data.use_shadow = False  # in het spel ontvangen bomen geen schaduw
    sun.rotation_euler = (math.radians(50), math.radians(0), math.radians(70))
    sc.collection.objects.link(sun)
    if sc.world is None:
        sc.world = bpy.data.worlds.new('World')
    bg = sc.world.node_tree.nodes.get('Background')
    bg.inputs[0].default_value = (0.55, 0.66, 0.85, 1)
    bg.inputs[1].default_value = 1.1
    sc.camera = cam
    sc.render.engine = 'CYCLES'
    sc.cycles.device = 'CPU'
    sc.cycles.samples = 16
    sc.cycles.use_denoising = False
    sc.cycles.max_bounces = 3
    sc.cycles.transparent_max_bounces = 64
    sc.render.film_transparent = True
    sc.render.resolution_x, sc.render.resolution_y = res[0] * 2, res[1] * 2
    sc.render.resolution_percentage = 100
    sc.view_settings.view_transform = 'Standard'
    sc.render.image_settings.file_format = 'PNG'
    sc.render.image_settings.color_mode = 'RGBA'
    W, H = res[0] * 4, res[1] * 2
    atlas = np.zeros((H, W, 4), F32)
    tiles = []
    for k, name in enumerate(IMPOSTOR_SRC):
        o = objs[name]
        for ob in objs.values():
            ob.hide_render = ob is not o
        V = np.array([v.co[:] for v in o.data.vertices], F32)
        zmax = float(V[:, 2].max())
        ext = float(np.abs(V[:, :2]).max())
        s = max(zmax + 0.5, 4 * ext) * 1.03
        cam.data.ortho_scale = s
        cam.location = (60, 0, s / 2 - 0.3)
        cam.rotation_euler = (math.radians(90), 0, math.radians(90))
        path = os.path.join(tmp, '%s.png' % name)
        sc.render.filepath = path
        bpy.ops.render.render(write_still=True)
        img = bpy.data.images.load(path)
        px = np.array(img.pixels[:], F32).reshape(res[1] * 2, res[0] * 2, 4)
        bpy.data.images.remove(img)
        px = np.flipud(px)
        a = px[..., 3]
        h2, w2 = res[1], res[0]
        aa = a.reshape(h2, 2, w2, 2).mean((1, 3))
        cc = (px[..., :3] * a[..., None]).reshape(h2, 2, w2, 2, 3).sum((1, 3))
        cnt = a.reshape(h2, 2, w2, 2).sum((1, 3))
        rgb = cc / np.maximum(cnt, 1e-6)[..., None]
        col, row = k % 4, k // 4
        atlas[row * h2:(row + 1) * h2, col * w2:(col + 1) * w2, :3] = rgb
        atlas[row * h2:(row + 1) * h2, col * w2:(col + 1) * w2, 3] = aa
        x0, y0 = col * w2, row * h2
        # lege lucht boven de boom wegknippen (kleinere kaart, minder overdraw)
        rows_used = np.nonzero((aa > 0.02).any(axis=1))[0]
        top = max(0, int(rows_used[0]) - 2) if len(rows_used) else 0
        uv = (x0 / W, 1 - (y0 + h2) / H, (x0 + w2) / W, 1 - (y0 + top) / H)
        tiles.append((uv, s, zmax, name, (h2 - top) / h2))
    for ob in objs.values():
        ob.hide_render = False
    for me, orig in swapped:
        for i, m in enumerate(orig):
            me.materials[i] = m
    for bm in flat.values():
        bpy.data.materials.remove(bm)
    atlas[..., :3] = fill_holes(atlas[..., :3], (atlas[..., 3] > 0).astype(F32))
    bpy.data.objects.remove(cam)
    bpy.data.objects.remove(sun)
    sc.render.film_transparent = False
    TI.extend(tiles)
    M['bosrand'] = make_mat('Bosrand', to_image('bosrand_atlas', atlas), rough=0.9, spec=0.2)
    if dump:
        save_png(atlas, os.path.join(PREV_DIR, 'atlas_bosrand.png'))


def bosrand(coll, name, seed, length=40.0, depth=8.0, n=25):
    """Bosrand-impostor: ~25 X-billboards (2 kruisende dubbelzijdige quads)
    langs Y, gemengd loof en naald, hoogtes 8-16 m."""
    rnd = random.Random(seed)
    g = Geo(name)
    conifer = {'G05_spar', 'G06_spar', 'G04_cipres'}
    loof = [t for t in TI if t[3] not in conifer]
    naald = [t for t in TI if t[3] in conifer and t[3] != 'G04_cipres']
    for i in range(n):
        y = -length / 2 + length * (i + 0.5) / n + rnd.uniform(-0.6, 0.6)
        x = rnd.uniform(-depth / 2, depth / 2)
        uv, s, zmax, src, fill = rnd.choice(naald if rnd.random() < 0.35 else loof)
        Ht = rnd.uniform(8, 16)
        k = Ht / zmax
        ch, cw = s * k * fill, s * k / 2
        base = Vector((x, y, -0.3 * k))
        tc = tint_jit((0.95, 0.97, 1.0), rnd, 0.05, (0.8, 1.0))
        a = rnd.uniform(-0.4, 0.4)

        def colf(q, tc=tc, Ht=Ht):
            f = 0.62 + 0.38 * min(1.0, max(0.0, q.z / (0.45 * Ht)))
            return (tc[0] * f, tc[1] * f, tc[2] * f)
        for j in range(2):
            side = Vector((-math.sin(a + j * math.pi / 2), math.cos(a + j * math.pi / 2), 0))
            card(g, base, Z, side, cw, ch, uv, M['bosrand'], colf,
                 lambda q: Vector((0.35, 0, 1)).normalized(), rnd.random() < 0.5)
    return g


# ================================================================== export en previews

SPECIES = [
    # (naam, bouwer, kwargs, kind)
    ('G01_plataan', plataan, dict(seed=1, h=12.5), 'rij'),
    ('G02_plataan', plataan, dict(seed=2, h=10.5), 'rij'),
    ('G03_populier', populier, dict(seed=3, h=16.0), 'rij'),
    ('G04_cipres', cipres, dict(seed=4, h=9.0), 'rij'),
    ('G05_spar', spar, dict(seed=5, h=14.5), 'berg'),
    ('G06_spar', spar, dict(seed=6, h=11.0), 'berg'),
    ('G07_eik', eik, dict(seed=7, h=10.5), 'bos'),
    ('G08_eik', eik, dict(seed=8, h=10.3, linde=True), 'bos'),
    ('G09_berk', berk, dict(seed=9, h=11.0), 'bos'),
    ('G10_olijf', olijf, dict(seed=10), 'bos'),
    ('G11_struik', struik, dict(seed=11, h=1.2, w=1.5), 'struik'),
    ('G12_struik_groot', struik, dict(seed=12, h=1.55, w=2.2, tile='eik', tint=(0.8, 0.92, 0.78)), 'struik'),
    ('G13_oleander', struik, dict(seed=13, h=1.45, w=1.7, tile='lancet', tint=(0.55, 0.78, 0.5), bloem='oleander',
                                  n_bloem=120), 'struik'),
    ('G14_brem', brem, dict(seed=14), 'struik'),
    ('G15_lavendel', lavendel, dict(seed=15), 'veld'),
    ('G16_haag', haag, dict(seed=16), 'struik'),
    ('G17_bloemen', bloemen, dict(seed=17), 'veld'),
]


def export_glb(objs, path):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    bpy.context.view_layer.update()  # nieuwe objecten zijn pas daarna selecteerbaar
    for o in bpy.context.view_layer.objects:
        o.select_set(o in objs)
    bpy.ops.export_scene.gltf(
        filepath=path, export_format='GLB', use_selection=True, export_yup=True, export_extras=True,
        export_apply=True, export_texcoords=True, export_normals=True, export_materials='EXPORT',
        export_image_format='AUTO', export_vertex_color='MATERIAL', export_cameras=False, export_lights=False,
        export_animations=False)
    return os.path.getsize(path)


def previews(coll, roots, only):
    """Eevee-previews: per boom vanaf ooghoogte op 20 m en 60 m, plus een
    allée en een rij met alles."""
    os.makedirs(PREV_DIR, exist_ok=True)
    ground(coll, 400)
    sc = bpy.context.scene
    sc.render.film_transparent = False
    names = [n for n in roots if not only or n in only]
    allobjs = list(roots.values())

    def solo(keep):
        for o in allobjs:
            o.hide_render = o not in keep
    for n in names:
        o = roots[n]
        o.location = (0, 0, 0)
        solo([o])
        V = np.array([v.co[:] for v in o.data.vertices], F32)
        h = float(V[:, 2].max())
        if n == 'G19_bosrand':
            render(os.path.join(PREV_DIR, n + '_60.png'), loc=(60, -10, 3), target=(0, 0, 6), lens=35)
            continue
        if h < 3:
            render(os.path.join(PREV_DIR, n + '_close.png'), loc=(4.5, -1.5, 1.7), target=(0, 0, h * 0.4), lens=35)
            continue
        render(os.path.join(PREV_DIR, n + '_20.png'), loc=(20, -3, 1.7), target=(0, 0, h * 0.5), lens=38,
               res=(900, 1000))
        render(os.path.join(PREV_DIR, n + '_60.png'), loc=(60, -8, 1.7), target=(0, 0, h * 0.5), lens=70,
               res=(900, 1000))
    if not only or 'allee' in only:
        # allée met platanen langs de weg (weg ligt op x = 4..11)
        extra = []
        rnd = random.Random(3)
        for i in range(16):
            for sx in (-1.0, 16.0):
                src = roots['G01_plataan' if rnd.random() < 0.6 else 'G02_plataan']
                c = bpy.data.objects.new('prev_%d_%d' % (i, sx), src.data)
                coll.objects.link(c)
                c.location = (sx + rnd.uniform(-0.3, 0.3), -60 + i * 8.5 + rnd.uniform(-0.5, 0.5), 0)
                c.rotation_euler = (0, 0, rnd.uniform(0, 6.28))
                s = rnd.uniform(0.85, 1.05)
                c.scale = (s, s, s)
                extra.append(c)
        solo(extra)
        render(os.path.join(PREV_DIR, 'allee.png'), loc=(7.5, -75, 1.7), target=(7.5, 0, 4.5), lens=28,
               res=(1600, 900))
        for c in extra:
            bpy.data.objects.remove(c)
        # opstelling: alles op een rij
        solo(allobjs)
        for i, o in enumerate(allobjs):
            if o.name == 'G19_bosrand':
                o.location = (-30, 0, 0)
            else:
                o.location = (-(i % 2) * 6, -40 + i * 5, 0)
        render(os.path.join(PREV_DIR, 'lineup.png'), loc=(72, 2, 7), target=(0, 2, 4), lens=24, res=(1800, 900))
        for o in allobjs:
            o.location = (0, 0, 0)


def main():
    argv = sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else []
    do_render = '--render' in argv
    dump = '--atlas' in argv
    only = [a for a in argv if not a.startswith('--')]
    if dump:
        os.makedirs(PREV_DIR, exist_ok=True)
    coll = reset()
    make_materials(dump)
    roots, report = {}, {}
    for name, fn, kw, kind in SPECIES:
        g = fn(coll, name, **kw)
        o = g.to_object(coll)
        o['kind'] = kind
        roots[name] = o
        V = np.array([v.co[:] for v in o.data.vertices], F32)
        report[name] = (kind, round(float(V[:, 2].max()), 1), g.tris)
    bake_impostors(coll, roots, dump=dump)
    g = bosrand(coll, 'G19_bosrand', 19)
    o = g.to_object(coll)
    o['kind'] = 'bosrand'
    roots['G19_bosrand'] = o
    report['G19_bosrand'] = ('bosrand', round(max(v.co.z for v in o.data.vertices), 1), g.tris)
    size = export_glb(list(roots.values()), os.path.join(OUT_DIR, 'vegetation.glb'))
    for k, v in report.items():
        print('TREE %-18s kind=%-8s h=%5.1f m  tris=%d' % (k, *v))
    print('TREES glb bytes', size)
    if do_render:
        previews(coll, roots, only)


main()
