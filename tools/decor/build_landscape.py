"""Bouwt het verre landschap (bergmassieven, beboste heuvels, akkervlakten) en
exporteert public/models/decor/landscape.glb.

Draaien (Blender 4.2+ met numpy):
    blender -b -P tools/decor/build_landscape.py                    (export)
    blender -b -P tools/decor/build_landscape.py -- --render        (+ previews)
    blender -b -P tools/decor/build_landscape.py -- M01 H02 --render
        (alleen deze stukken; dan géén export naar public/, alleen previews)
    LS_FOG=0 ... -- --render     (previews zonder afstandsnevel)

Elk stuk is één mesh-object op (0, 0, 0) zonder rotatie: een hoogteveld op een
regelmatig raster met een rok (skirt) rondom tot Z = -80, zodat het spel het
op golvend terrein kan zetten zonder dat er ooit een onderrand zichtbaar wordt.
Oorsprong = midden van de voetafdruk; Z = 0 ligt op de buitencontour (de rand
van het raster zakt daarbuiten nog wat weg onder de grond).
Afspraak zoals in lib.py: +X = voorkant (naar de weg), +Y langs de weg.

  M01..M08  bergmassieven (ridged multifractal + rivier- en hellingerosie)
            3x Alpen (sneeuw, gletsjers), 2x kalk (Ventoux-achtig, kale
            puintop / grijze rotsbanden), 3x groene Pyreneeën-ruggen
  H01..H04  beboste heuvels (glooiend, open plekken, akkers onderaan)
  F01, F02  vlakke akkerlappendekens (velden, heggen), randen vervagen naar
            neutraal weidegroen zodat tegels naast elkaar passen

Kleur zit in vertexkleuren ('Col', lineair): hoogte + helling + ruis, met een
beetje ingebakken AO in dalen en lichte ontzadiging voor de nevel. Eén gedeeld
materiaal (lib.kind_mat('mat')).

Custom props op elk object: kind ('alpen', 'kalk', 'pyreneeen', 'heuvel',
'veld'), width (Y), depth (X), height (hoogste punt boven Z = 0), in meters.
"""
import heapq
import math
import os
import sys

import bpy
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from lib import OUT_DIR, export_glb, kind_mat, reset, stats  # noqa: E402

PREV_DIR = '/private/tmp/claude-501/s/656368451381/scratchpad/landscape'
BASE_Z = -80.0  # onderkant van de rok


# ------------------------------------------------------------------ ruis

class Perlin:
    """Gevectoriseerde 2D-gradiëntruis (Perlin), uitkomst ongeveer -1..1."""

    def __init__(self, seed):
        rng = np.random.default_rng(seed)
        p = rng.permutation(256)
        self.perm = np.concatenate([p, p]).astype(np.int64)
        a = rng.uniform(0, 2 * np.pi, 256)
        self.gx, self.gy = np.cos(a), np.sin(a)

    def __call__(self, x, y):
        x0, y0 = np.floor(x), np.floor(y)
        fx, fy = x - x0, y - y0
        xi = x0.astype(np.int64) & 255
        yi = y0.astype(np.int64) & 255
        P = self.perm

        def g(ix, iy, dx, dy):
            h = P[P[ix] + iy]
            return self.gx[h] * dx + self.gy[h] * dy
        n00 = g(xi, yi, fx, fy)
        n10 = g(xi + 1, yi, fx - 1, fy)
        n01 = g(xi, yi + 1, fx, fy - 1)
        n11 = g(xi + 1, yi + 1, fx - 1, fy - 1)
        u = fx * fx * fx * (fx * (fx * 6 - 15) + 10)
        v = fy * fy * fy * (fy * (fy * 6 - 15) + 10)
        a = n00 + u * (n10 - n00)
        b = n01 + u * (n11 - n01)
        return (a + v * (b - a)) * 1.41


def _oct(i, x, y):
    """Per octaaf iets draaien en verschuiven: geen rasterrichting zichtbaar."""
    a = 0.62 * i + 0.3
    c, s = math.cos(a), math.sin(a)
    return c * x - s * y + 17.3 * i, s * x + c * y - 9.1 * i


def fbm(nz, x, y, octaves=5, lac=2.03, gain=0.5):
    tot, amp, f, norm = 0.0, 1.0, 1.0, 0.0
    for i in range(octaves):
        xx, yy = _oct(i, x * f, y * f)
        tot = tot + amp * nz(xx, yy)
        norm += amp
        amp *= gain
        f *= lac
    return tot / norm


def ridged(nz, x, y, octaves=7, lac=2.07, gain=2.1, offset=1.0, H=1.1):
    """Ridged multifractal (Musgrave): scherpe graten, ruwer hoog op de graat,
    gladder in de dalen (gewicht per octaaf = signaal van het vorige)."""
    tot = np.zeros_like(x)
    w = np.ones_like(x)
    f = 1.0
    for i in range(octaves):
        xx, yy = _oct(i, x * f, y * f)
        s = offset - np.abs(nz(xx, yy))
        s = s * s * w
        w = np.clip(s * gain, 0.0, 1.0)
        tot += s * f ** (-H)
        f *= lac
    lo, hi = tot.min(), tot.max()
    return (tot - lo) / (hi - lo)


# ------------------------------------------------------------------ hulpjes

def sstep(e0, e1, x):
    t = np.clip((x - e0) / (e1 - e0), 0.0, 1.0)
    return t * t * (3 - 2 * t)


def blur(a, sigma):
    """Gaussische vervaging in cellen (separabel, randen herhaald)."""
    if sigma <= 0:
        return a.copy()
    r = max(1, int(math.ceil(sigma * 2.5)))
    k = np.exp(-0.5 * (np.arange(-r, r + 1) / sigma) ** 2)
    k /= k.sum()
    out = a
    for ax in (0, 1):
        pad = [(0, 0), (0, 0)]
        pad[ax] = (r, r)
        p = np.pad(out, pad, mode='edge')
        n = out.shape[ax]
        acc = np.zeros_like(out)
        for i, w in enumerate(k):
            acc += w * (p[i:i + n, :] if ax == 0 else p[:, i:i + n])
        out = acc
    return out


def hexrgb(c):
    return np.array([((c >> 16) & 255) / 255, ((c >> 8) & 255) / 255, (c & 255) / 255])


def C(c):
    """Hex → sRGB-array (1, 1, 3), handig om tegen (nx, ny) te broadcasten."""
    return hexrgb(c)[None, None, :]


def lerp(a, b, t):
    return a + (b - a) * np.asarray(t)[..., None]


def to_linear(c):
    c = np.clip(c, 0.0, 1.0)
    return np.where(c > 0.04045, ((c + 0.055) / 1.055) ** 2.4, c / 12.92)


def desat(c, amt):
    lum = (c * np.array([0.2126, 0.7152, 0.0722])).sum(-1, keepdims=True)
    return c + (lum - c) * amt


def grid(W, D, budget, skirt=True):
    """Raster voor een voetafdruk W (Y) x D (X) binnen een driehoekenbudget."""
    ds = math.sqrt(2 * W * D / (budget * 0.965))
    nx = int(D / ds) + 1
    ny = int(W / ds) + 1
    while True:
        tris = 2 * (nx - 1) * (ny - 1) + (4 * ((nx - 1) + (ny - 1)) if skirt else 0)
        if tris <= budget:
            break
        nx -= 1
        ny = int(round((nx - 1) * W / D)) + 1
    x = np.linspace(-D / 2, D / 2, nx)
    y = np.linspace(-W / 2, W / 2, ny)
    X, Y = np.meshgrid(x, y, indexing='ij')
    return X, Y, D / (nx - 1), W / (ny - 1)


# ------------------------------------------------------------------ erosie

class Flow:
    """Buren-tabel voor stroming over het raster (8 buren)."""

    def __init__(self, nx, ny, dsx, dsy):
        self.nx, self.ny = nx, ny
        nb = []
        for i in range(nx):
            for j in range(ny):
                lst = []
                for di in (-1, 0, 1):
                    for dj in (-1, 0, 1):
                        if di == 0 and dj == 0:
                            continue
                        ii, jj = i + di, j + dj
                        if 0 <= ii < nx and 0 <= jj < ny:
                            lst.append((ii * ny + jj, math.hypot(di * dsx, dj * dsy)))
                nb.append(lst)
        self.nb = nb
        self.border = [i * ny + j for i in range(nx) for j in range(ny)
                       if i in (0, nx - 1) or j in (0, ny - 1)]
        self.cell = dsx * dsy

    def route(self, z, eps=1e-3):
        """Priority-flood: vult putten op (z wordt aangepast) en geeft de
        verwerkingsvolgorde (stroomafwaarts eerst) plus per knoop de ontvanger."""
        N = len(z)
        closed = bytearray(N)
        rcv = [-1] * N
        rd = [1.0] * N
        order = []
        heap = [(z[i], i) for i in self.border]
        heapq.heapify(heap)
        for i in self.border:
            closed[i] = 1
        nb = self.nb
        push, pop = heapq.heappush, heapq.heappop
        while heap:
            zi, i = pop(heap)
            order.append(i)
            for j, d in nb[i]:
                if closed[j]:
                    continue
                closed[j] = 1
                if z[j] <= zi + eps:
                    z[j] = zi + eps
                rcv[j] = i
                rd[j] = d
                push(heap, (z[j], j))
        return order, rcv, rd

    def drainage(self, z, order):
        """Afvoeroppervlak met meervoudige stroomrichting (MFD, naar alle lagere
        buren naar helling) plus per knoop de steilste ontvanger. MFD houdt de
        dalen vrij van de 45-graden-zaagtand van pure D8-routering."""
        N = len(z)
        A = [self.cell] * N
        srcv = [-1] * N
        sd = [1.0] * N
        nb = self.nb
        for i in reversed(order):
            zi = z[i]
            lst = []
            tot = 0.0
            best, bj, bd = 0.0, -1, 1.0
            for j, d in nb[i]:
                dz = zi - z[j]
                if dz > 0:
                    sl = dz / d
                    w = sl ** 1.1
                    lst.append((j, w))
                    tot += w
                    if sl > best:
                        best, bj, bd = sl, j, d
            srcv[i], sd[i] = bj, bd
            if tot > 0:
                ai = A[i] / tot
                for j, w in lst:
                    A[j] += ai * w
        return A, srcv, sd

    def fluvial(self, h, iters, K, m=0.5, smooth=0.5):
        """Stroomvermogen-erosie, impliciet (Braun & Willett 2013): beken
        snijden V-dalen in, stroomopwaarts vertakt (dendritisch). De
        erosie-delta wordt licht vervaagd tegen rasterpatronen."""
        for _ in range(iters):
            z = h.ravel().tolist()
            order, _, _ = self.route(z)
            A, srcv, sd = self.drainage(z, order)
            z0 = list(z)
            for i in order:
                r = srcv[i]
                if r < 0:
                    continue
                F = K * A[i] ** m / sd[i]
                z[i] = (z[i] + F * z[r]) / (1 + F)
            dz = (np.array(z0) - np.array(z)).reshape(h.shape)
            fill = (np.array(z0).reshape(h.shape) - h)  # opgevulde putten
            h = h + fill - blur(dz, smooth)
        return h

    def accumulation(self, h):
        z = h.ravel().tolist()
        order, _, _ = self.route(z)
        return np.array(self.drainage(z, order)[0]).reshape(h.shape) / self.cell


def thermal(h, dsx, dsy, talus, iters, rate=0.35):
    """Hellingerosie: te steile stukken storten af tot de taludhoek. Geeft
    ook terug waar puin is neergekomen (voor puinwaaiers in de kleur)."""
    h = h.copy()
    dep = np.zeros_like(h)
    dirs = [(1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (-1, -1), (1, -1), (-1, 1)]
    nx, ny = h.shape
    for _ in range(iters):
        for di, dj in dirs:
            d = math.hypot(di * dsx, dj * dsy)
            si = slice(max(0, -di), nx - max(0, di))
            sj = slice(max(0, -dj), ny - max(0, dj))
            ti = slice(max(0, di), nx - max(0, -di))
            tj = slice(max(0, dj), ny - max(0, -dj))
            ex = h[si, sj] - h[ti, tj] - talus * d
            mv = np.clip(ex, 0, None) * rate * 0.5
            h[si, sj] -= mv
            h[ti, tj] += mv
            dep[ti, tj] += mv
    return h, dep


# ------------------------------------------------------------------ mesh

def build_mesh(coll, name, X, Y, Z, vcol=None, fcol=None, extra=None):
    """Hoogteveld + rok tot BASE_Z → één mesh-object.

    vcol: (nx, ny, 3) sRGB per vertex (glad), of
    fcol: (nx-1, ny-1, 3) sRGB per rastercel (scherpe akkerranden).
    extra: (verts, tris, tri_cols) losse geometrie (heggen) in sRGB."""
    nx, ny = Z.shape
    V = np.stack([X, Y, Z], -1).reshape(-1, 3)
    idx = np.arange(nx * ny).reshape(nx, ny)
    a = idx[:-1, :-1].ravel()
    b = idx[1:, :-1].ravel()
    c = idx[1:, 1:].ravel()
    d = idx[:-1, 1:].ravel()
    z = Z.ravel()
    # diagonaal met het kleinste hoogteverschil: graten en dalen blijven een
    # rechte ribbe in plaats van een zaagtand
    ac = np.abs(z[a] - z[c]) <= np.abs(z[b] - z[d])
    t1 = np.where(ac[:, None], np.stack([a, b, c], 1), np.stack([a, b, d], 1))
    t2 = np.where(ac[:, None], np.stack([a, c, d], 1), np.stack([b, c, d], 1))
    T = np.concatenate([t1, t2])
    ntop = len(T)
    if fcol is not None:
        cc = fcol.reshape(-1, 3)
        Tcol = np.concatenate([cc, cc])  # per driehoek
    # rok: rand tegen de klok in (van boven gezien), naar buiten gericht
    rim = ([idx[i, 0] for i in range(nx)] + [idx[nx - 1, j] for j in range(1, ny)]
           + [idx[i, ny - 1] for i in range(nx - 2, -1, -1)] + [idx[0, j] for j in range(ny - 2, 0, -1)])
    nr = len(rim)
    top = V[rim]
    bot = top.copy()
    bot[:, 2] = BASE_Z
    o = len(V)
    V = np.concatenate([V, top, bot])
    sk = []
    for k in range(nr):
        k2 = (k + 1) % nr
        at, bt, ab, bb = o + k, o + k2, o + nr + k, o + nr + k2
        sk += [(at, ab, bb), (at, bb, bt)]
    T = np.concatenate([T, np.array(sk)])
    if vcol is not None:
        vc = vcol.reshape(-1, 3)
        rc = vc[rim]
        vc = np.concatenate([vc, rc * 0.7, rc * 0.45])
    else:
        rc = np.concatenate([fcol[:, 0], fcol[-1, :], fcol[::-1, -1], fcol[0, ::-1]])
        rc = rc[np.linspace(0, len(rc) - 1, nr).astype(int)] * 0.6
        Tcol = np.concatenate([Tcol, np.repeat(rc, 2, axis=0)])
    if extra is not None:
        ev, et, ec = extra
        T = np.concatenate([T, np.asarray(et) + len(V)])
        V = np.concatenate([V, ev])
        Tcol = np.concatenate([Tcol, ec])

    me = bpy.data.meshes.new(name)
    me.from_pydata(V.tolist(), [], T.tolist())
    me.update()
    smooth = np.zeros(len(T), dtype=bool)
    smooth[:ntop] = True
    if extra is not None:
        smooth[len(T) - len(extra[1]):] = True  # kruinen/heggen zacht
    me.polygons.foreach_set('use_smooth', smooth)
    if vcol is not None:
        attr = me.color_attributes.new('Col', 'FLOAT_COLOR', 'POINT')
        rgba = np.concatenate([to_linear(vc), np.ones((len(vc), 1))], 1)
    else:
        attr = me.color_attributes.new('Col', 'FLOAT_COLOR', 'CORNER')
        lc = np.repeat(to_linear(Tcol), 3, axis=0)
        rgba = np.concatenate([lc, np.ones((len(lc), 1))], 1)
    attr.data.foreach_set('color', rgba.astype(np.float32).ravel())
    me.color_attributes.active_color = attr
    # ook als render-kleur, anders exporteert glTF een witte COLOR_0
    me.color_attributes.default_color_name = 'Col'
    me.materials.append(kind_mat('mat'))
    me.update()
    ob = bpy.data.objects.new(name, me)
    coll.objects.link(ob)
    return ob


# ------------------------------------------------------------------ massieven

def outline(nz, u, v, p=2.6, wob=0.08):
    """Genormaliseerde 'straal' van de voetafdruk: 1 = buitencontour."""
    r = (np.abs(u) ** p + np.abs(v) ** p) ** (1 / p)
    return r + wob * fbm(nz, u * 2.2, v * 2.2, 3)


CFG = {
    # vc = ligging hoofdkam (-1 = achterrand, 0 = midden); pf/pb = holheid
    # voor-/achterflank; rw = aandeel ridged-ruis; rscale = graatafstand (m);
    # K/lam/its = rivier-erosie tegen 'opheffing' in; talus/tit = puin
    'alpen': dict(vc=-0.55, pf=1.5, pb=1.1, rw=0.7, rscale=800, H=0.95, crag=0.07, sharp=0.7, warp=0.35, K=0.02, lam=0.08, its=30,
                  talus=1.2, tit=6),
    'kalk': dict(vc=-0.4, pf=1.25, pb=1.0, rw=0.3, rscale=1300, warp=0.25, K=0.012, lam=0.1, its=30,
                 talus=0.9, tit=10),
    'kalkrots': dict(vc=-0.5, pf=1.4, pb=1.1, rw=0.55, rscale=1000, crag=0.06, sharp=0.5, warp=0.3, K=0.015, lam=0.1, its=30,
                     talus=1.3, tit=5),
    'pyreneeen': dict(vc=-0.5, pf=1.6, pb=1.2, rw=0.45, rscale=750, warp=0.3, K=0.025, lam=0.08, its=40,
                      talus=0.85, tit=10),
}


def massif_height(kind, W, D, Hp, seed, X, Y, dsx, dsy, over=None):
    cfg = dict(CFG[kind], **(over or {}))
    rng = np.random.default_rng(seed)
    nz = [Perlin(seed * 13 + k) for k in range(6)]
    u = Y / (W / 2)
    v = X / (D / 2)
    r = outline(nz[0], u, v)
    # hoofdkam langs Y, achterin; de voorkant (+X, naar de weg) is de lange
    # flank met uitlopers en dalen, de achterkant is korter en steiler
    vc = cfg['vc'] + 0.12 * fbm(nz[1], u * 0.9, np.full_like(u, 3.7), 3)
    k = int(rng.integers(2, 5))
    py = rng.uniform(-0.55, 0.55, k)
    ph = rng.uniform(0.5, 0.9, k)
    ph[int(rng.integers(k))] = 1.0
    pw = rng.uniform(0.2, 0.42, k)
    P = sum((ph[i] * np.exp(-((u - py[i]) / pw[i]) ** 2)) ** 6 for i in range(k)) ** (1 / 6)
    P = 0.3 + 0.7 * P
    front = (v - vc) / (1 - vc)
    back = (vc - v) / (1 + vc)
    t = np.clip(np.where(v >= vc, front, back) * (1 + 0.18 * fbm(nz[2], u * 1.5, v * 1.5, 3)), 0, 1)
    prof = np.where(v >= vc, (1 - t) ** cfg['pf'], (1 - t) ** cfg['pb'])
    base = P * prof

    # ridged multifractal met domeinvervorming (kronkelige graten)
    s = cfg['rscale']
    wx = X / s + cfg['warp'] * fbm(nz[3], X / s * 1.3, Y / s * 1.3, 4)
    wy = Y / s + cfg['warp'] * fbm(nz[4], X / s * 1.3 + 5.2, Y / s * 1.3, 4)
    R = ridged(nz[5], wx, wy, 6, H=cfg.get('H', 1.1))
    h = base * (1 - cfg['rw'] + cfg['rw'] * 1.25 * R)
    if cfg.get('crag'):
        # grillige rotskammen en -torens hoog op de berg
        Rc = ridged(nz[4], wx * 4.1 + 3.3, wy * 4.1 - 1.7, 3, H=0.8)
        h += cfg['crag'] * base ** 1.5 * (Rc - 0.45)
    if kind == 'kalk':
        # Ventoux: lange, zacht gewelfde rug met een uitgesproken kale top
        dome = np.exp(-((u - py[0]) / 0.6) ** 2) * prof
        h = 0.7 * h + 0.35 * dome
    h = np.clip(h * sstep(1.0, 0.86, r), 0, None)
    h0 = h * (Hp / h.max())

    # rivier-erosie tegen een 'opheffing' naar de grondvorm in: dalen snijden
    # in en vertakken, graten en toppen blijven staan
    fl = Flow(*h0.shape, dsx, dsy)
    h = h0.copy()
    for _ in range(cfg['its']):
        h = fl.fluvial(h, 1, cfg['K'])
        h += cfg['lam'] * (h0 - h)
    if kind == 'kalkrots':
        # kalkbanken: getrapte rotswanden (terrassen), vooral middenhoog
        step = Hp / 9
        sv = h / step + 0.4 * fbm(nz[1], X / 300, Y / 300, 3)
        fr = sv - np.floor(sv)
        ter = (np.floor(sv) + sstep(0.55, 1.0, fr)) * step
        h = h + 0.5 * (ter - h) * sstep(0.12, 0.35, h / Hp)
    h, dep = thermal(h, dsx, dsy, cfg['talus'], cfg['tit'])
    if cfg.get('sharp'):
        # onscherp masker: graten (arêtes) en geulen scherper, vooral hoog
        h = h + cfg['sharp'] * (h - blur(h, 2.5)) * sstep(0.15, 0.6, h / h.max())
    h = np.maximum(h, 0)
    h *= Hp / h.max()
    return h, dep, r, fl, nz


def massif(coll, name, kind, W, D, Hp, seed):
    X, Y, dsx, dsy = grid(W, D, 45000)
    h, dep, r, fl, nz = massif_height(kind, W, D, Hp, seed, X, Y, dsx, dsy)
    A = fl.accumulation(h)
    rng = np.random.default_rng(seed + 99)

    # 'hoogte' als oppervlakte-percentiel: a = deel van de berg dat lager ligt.
    # Zo liggen boomgrens en sneeuwgrens altijd op een zinnig deel van de
    # flank, hoe hol het profiel ook is.
    land = h > 2.0
    q = np.zeros_like(h)
    hv = h[land]
    q[land] = np.argsort(np.argsort(hv)) / max(1, hv.size - 1)
    a = q if kind != 'pyreneeen' else 0.5 * q + 0.5 * h / Hp
    gx, gy = np.gradient(h, dsx, dsy)
    S = np.degrees(np.arctan(np.hypot(gx, gy)))
    curv1 = blur(h, 1.5) - h
    curv2 = blur(h, 6) - h
    occl = np.clip(curv1 / 6 + curv2 / 40, 0, 1)
    la = np.clip(np.log10(A) / 3.0, 0, 1)        # 0 = graat, 1 = beekdal
    n1 = fbm(nz[2], X / 400, Y / 400, 4)          # grote vlekken
    n2 = fbm(nz[4], X / 60, Y / 60, 3)            # fijne vlekken
    sp = rng.uniform(-1, 1, h.shape)              # spikkel per vertex (bomen)
    depn = np.clip(blur(dep, 1.0) / (Hp * 0.004), 0, 1)
    strata = np.sin(2 * np.pi * (h / 31.0 + 0.8 * n1 + 0.12 * n2))
    conv = h - blur(h, 1.5)                       # + = graat/rib, - = geul

    shp = h.shape + (3,)
    col = np.zeros(shp)

    def forest(dark, mid, light):
        f = lerp(np.broadcast_to(C(dark), shp), np.broadcast_to(C(mid), shp), 0.5 + 0.5 * n2)
        f = lerp(f, np.broadcast_to(C(light), shp), np.clip(sp, 0, 1) * 0.55)
        return f * (1 + 0.16 * np.minimum(sp, 0))[..., None]

    def rock(c1, c2, band=0.13, c3=None):
        rk = lerp(np.broadcast_to(C(c1), shp), np.broadcast_to(C(c2), shp), 0.5 + 0.5 * n1)
        if c3 is not None:  # derde tint in grote vlekken (oker, donker)
            rk = lerp(rk, np.broadcast_to(C(c3), shp), sstep(0.15, 0.55, fbm(nz[1], X / 250, Y / 250, 3)))
        # ribben lichter, geulen donkerder; gelaagdheid op steile wanden
        lit = 1 + np.clip(conv / 4.0, -0.28, 0.18) + band * strata * sstep(30, 50, S) + 0.08 * n2 + 0.05 * sp
        return rk * lit[..., None]

    if kind == 'alpen':
        tl = 0.42 + 0.06 * n1
        f_forest = sstep(tl + 0.04, tl - 0.04, a + 0.04 * n2) * sstep(46, 36, S)
        meadow = lerp(np.broadcast_to(C(0x637a43), shp), np.broadcast_to(C(0x83845a), shp), sstep(0.4, 0.75, a) * (0.5 + 0.5 * n2))
        rk = rock(0x5c5b59, 0x716d68, 0.14, c3=0x786b5a)
        f_rock = np.clip(sstep(30, 44, S + 7 * n2) + sstep(0.62, 0.78, a + 0.05 * n1), 0, 1)
        # grasrichels in de rotszone waar het minder steil is
        f_rock *= 1 - 0.7 * sstep(34, 24, S + 6 * n2) * sstep(0.8, 0.6, a)
        f_scree = np.clip(depn * 1.4 + 0.5 * sstep(0.6, 0.72, a) * sstep(38, 26, S), 0, 1) * sstep(tl - 0.06, tl + 0.02, a)
        col = lerp(meadow, rk, f_rock)
        col = lerp(col, np.broadcast_to(C(0x928d85), shp) * (1 + 0.06 * n2)[..., None], f_scree * 0.8)
        col = lerp(col, forest(0x223a22, 0x2f4a2a, 0x40603a), f_forest)
        # sneeuw: boven de sneeuwgrens, niet op de steilste wanden, langer in
        # geulen (couloirs); gletsjers in holle, vlakkere komken
        sl = 0.75 + 0.06 * n1 - 0.12 * la * sstep(30, 45, S)
        f_snow = sstep(sl - 0.02, sl + 0.04, a + 0.05 * n2 + 0.03 * sp) * sstep(62, 50, S - 10 * la - 6 * n2)
        # vlekken en strepen sneeuw iets onder de grens
        f_snow = np.maximum(f_snow, sstep(sl - 0.12, sl - 0.02, a) * sstep(0.25, 0.55, n2 + 0.3 * la) * sstep(50, 38, S))
        f_glac = (sstep(0.6, 0.72, a + 0.04 * n1) * sstep(40, 26, S)
                  * np.clip(sstep(0.0, 4.0, curv2) + sstep(0.35, 0.7, la), 0, 1))
        f_snow = np.clip(f_snow + f_glac, 0, 1)
        snow = lerp(np.broadcast_to(C(0xf3f5f8), shp), np.broadcast_to(C(0xbccbdc), shp), sstep(22, 48, S))
        snow = lerp(snow, np.broadcast_to(C(0xd5e1ea), shp), f_glac * (0.6 + 0.4 * n2))
        col = lerp(col, snow, f_snow)
    elif kind in ('kalk', 'kalkrots'):
        top = 0.74 if kind == 'kalk' else 0.70
        tl = top + 0.05 * n1
        if kind == 'kalk':
            bare = lerp(np.broadcast_to(C(0xd6d2c8), shp), np.broadcast_to(C(0xc3beb2), shp), 0.5 + 0.5 * n2)
            rk = rock(0x8e8980, 0xa39e94, band=0.1)
        else:
            bare = lerp(np.broadcast_to(C(0x9d9991), shp), np.broadcast_to(C(0x8d8981), shp), 0.5 + 0.5 * n2)
            rk = rock(0x76736d, 0x8b877f, band=0.16, c3=0x8e8372)
        garr = lerp(np.broadcast_to(C(0x737a4c), shp), np.broadcast_to(C(0x8e8b62), shp), 0.5 + 0.5 * n2)
        f_forest = sstep(tl + 0.03, tl - 0.05, a + 0.05 * n2) * sstep(42, 30, S)
        f_forest *= np.clip(0.75 + 0.5 * n1 + 0.3 * sp * 0.3, 0, 1)
        f_rock = sstep(32, 46, S + 6 * n2) * sstep(0.25, 0.5, a + 0.1 * n1)
        if kind == 'kalkrots':
            # begroeide richels tussen de kalkbanken
            ledge = sstep(30, 20, S + 5 * n2) * sstep(0.9, 0.75, a)
            f_forest = np.maximum(f_forest, ledge * 0.85)
            f_rock *= 1 - ledge
        col = lerp(garr, bare, sstep(tl - 0.12, tl + 0.02, a))
        col = lerp(col, rk, f_rock)
        col = lerp(col, bare * 1.03, np.clip(depn * 1.5, 0, 1) * sstep(tl - 0.15, tl - 0.02, a))
        col = lerp(col, forest(0x2a3a22, 0x3b4b2c, 0x52603a), f_forest)
    else:  # pyreneeen
        tl = 0.70 + 0.06 * n1
        f_forest = sstep(tl + 0.03, tl - 0.04, a + 0.05 * n2) * sstep(46, 36, S)
        meadow = lerp(np.broadcast_to(C(0x67884a), shp), np.broadcast_to(C(0x8c9259), shp), sstep(0.7, 0.95, a) * (0.4 + 0.6 * (0.5 + 0.5 * n2)))
        rk = rock(0x6f6b64, 0x857e73, band=0.08)
        f_rock = sstep(44, 56, S + 6 * n2) * sstep(0.5, 0.75, a) * 0.85
        col = lerp(meadow, rk, f_rock)
        col = lerp(col, np.broadcast_to(C(0xa19c90), shp), depn * 0.6 * sstep(0.6, 0.8, a))
        fo = forest(0x23391f, 0x33502b, 0x4a6a35)
        # beuk (lichter) onderin, naald (donker) hoger
        fo = fo * (1 + 0.1 * sstep(0.5, 0.15, a))[..., None]
        col = lerp(col, fo, f_forest)

    # zachte AO in holle dalen + lichte nevel-ontzadiging
    col = col * (1 - 0.32 * occl)[..., None]
    col = desat(col, 0.12)
    ob = build_mesh(coll, name, X, Y, h - 30 * sstep(0.96, 1.08, r), vcol=col)
    return ob, h


# ------------------------------------------------------------------ heuvels

def hills(coll, name, W, D, Hh, seed):
    X, Y, dsx, dsy = grid(W, D, 20000)
    rng = np.random.default_rng(seed)
    nz = [Perlin(seed * 7 + k) for k in range(5)]
    u, v = Y / (W / 2), X / (D / 2)
    r = outline(nz[0], u, v, p=2.2, wob=0.1)
    k = int(rng.integers(3, 6))
    py = rng.uniform(-0.6, 0.6, k)
    px = rng.uniform(-0.45, 0.15, k)
    ph = rng.uniform(0.45, 1.0, k)
    pw = rng.uniform(0.22, 0.45, k)
    dome = sum(ph[i] * np.exp(-((u - py[i]) / pw[i]) ** 2 - ((v - px[i]) / 0.7) ** 2) for i in range(k))
    roll = fbm(nz[1], X / 260, Y / 260, 5)
    bill = 1 - np.abs(fbm(nz[0], X / 500 + 4.1, Y / 500, 3))  # zachte ruggen
    h = (0.35 * dome + 0.8 * np.clip(0.5 + 0.7 * roll, 0, None) * dome ** 0.3 + 0.25 * bill * dome ** 0.5) * sstep(1.0, 0.72, r)
    h = np.clip(h, 0, None)
    h *= Hh / h.max()
    fl = Flow(*h.shape, dsx, dsy)
    h0 = h.copy()
    for _ in range(25):
        h = fl.fluvial(h, 1, 0.02)
        h += 0.08 * (h0 - h)
    h, _ = thermal(h, dsx, dsy, 0.6, 6)
    h *= Hh / h.max()
    a = h / Hh
    gx, gy = np.gradient(h, dsx, dsy)
    S = np.degrees(np.arctan(np.hypot(gx, gy)))
    occl = np.clip((blur(h, 1.5) - h) / 2.5 + (blur(h, 6) - h) / 12, 0, 1)
    n1 = fbm(nz[2], X / 220, Y / 220, 4)
    n2 = fbm(nz[3], X / 45, Y / 45, 3)
    sp = rng.uniform(-1, 1, h.shape)
    shp = h.shape + (3,)

    # bos: gemengd loof (lichter, iets geler) en naald (donker) in vlekken
    loof = lerp(np.broadcast_to(C(0x3b5a2c), shp), np.broadcast_to(C(0x4f6e34), shp), 0.5 + 0.5 * n2)
    naald = lerp(np.broadcast_to(C(0x243b22), shp), np.broadcast_to(C(0x2f4a2a), shp), 0.5 + 0.5 * n2)
    fo = lerp(loof, naald, sstep(-0.2, 0.3, n1 + 0.3 * (a - 0.5)))
    fo = lerp(fo, fo * 1.35, np.clip(sp, 0, 1) * 0.5) * (1 + 0.18 * np.minimum(sp, 0))[..., None]
    meadow = lerp(np.broadcast_to(C(0x78994a), shp), np.broadcast_to(C(0x96a35c), shp), 0.5 + 0.5 * n2)
    # akkers onderaan: blokjes via gekwantiseerde, vervormde coördinaten
    wq = 55.0
    qx = np.floor((X + 25 * fbm(nz[4], X / 200, Y / 200, 2)) / (wq * 1.6))
    qy = np.floor((Y + 25 * fbm(nz[4], X / 200 + 3, Y / 200, 2)) / wq)
    hsh = np.mod(np.sin(qx * 12.9898 + qy * 78.233 + seed) * 43758.5453, 1.0)
    pal = np.array([hexrgb(c) for c in (0xc4a95c, 0x7c5c3f, 0x7da24c, 0x9ab05a, 0xb59a52, 0x6e9443)])
    fields = pal[(hsh * len(pal)).astype(int) % len(pal)]
    f_field = sstep(0.22, 0.12, a + 0.05 * n2) * sstep(14, 8, S) * sstep(0.88, 0.75, r)
    f_clear = np.maximum(sstep(0.4, 0.55, n1 + 0.25 * n2), sstep(0.32, 0.45, fbm(nz[0], X / 110 + 9, Y / 110, 3))) * 0.9
    f_forest = np.clip(1 - f_clear, 0, 1) * sstep(0.12, 0.2, a + 0.06 * n2 + 0.08 * n1)
    col = lerp(meadow, fields, f_field)
    col = lerp(col, fo, f_forest)
    col = col * (1 - 0.25 * occl)[..., None]
    col = desat(col, 0.1)
    ob = build_mesh(coll, name, X, Y, h - 20 * sstep(0.95, 1.08, r), vcol=col)
    return ob, h


# ------------------------------------------------------------------ akkers

FIELD_TYPES = {
    #            kleur A,  kleur B (rij), rijcontrast
    'tarwe': (0xcdae5e, 0xbf9f52, 0.5),
    'stoppel': (0xd8c68e, 0xcbb87e, 0.4),
    'ploeg': (0x7a5a3e, 0x654a33, 1.0),
    'weide': (0x6f9a48, 0x76a04c, 0.3),
    'mais': (0x5d8a3a, 0x50782f, 0.8),
    'zonnebloem': (0xd9b92a, 0x8e8a2c, 0.9),
    'lavendel': (0x7a68a6, 0x55604a, 1.0),
    'koolzaad': (0xd6cc3a, 0xc2bb3a, 0.4),
}


def fields(coll, name, W, D, seed, mix_w):
    X, Y, dsx, dsy = grid(W, D, 9200)
    nx, ny = X.shape
    rng = np.random.default_rng(seed)
    nz = [Perlin(seed * 5 + k) for k in range(4)]
    # rand-vervaging: 0 op de tegelrand, 1 vanaf 70 m naar binnen
    edge = np.minimum(np.minimum(X + D / 2, D / 2 - X), np.minimum(Y + W / 2, W / 2 - Y))
    fade = sstep(0, 70, edge)
    # licht vervormd raster: percelen worden scheve vierhoeken; de tegelrand
    # blijft recht zodat tegels naadloos aansluiten
    wf = sstep(0, 40, edge)
    Xw = X + 14 * fbm(nz[0], X / 260, Y / 260, 3) * wf
    Yw = Y + 14 * fbm(nz[1], X / 260 + 7, Y / 260, 3) * wf
    Z = 3.0 * fbm(nz[2], X / 300, Y / 300, 3) * sstep(0, 60, edge)

    # percelen: recursieve splitsing van het celraster
    pid = np.zeros((nx - 1, ny - 1), dtype=int)
    rects = []

    def split(i0, i1, j0, j1):
        di, dj = i1 - i0, j1 - j0
        lim_i = rng.integers(6, 13)
        lim_j = rng.integers(7, 16)
        if di <= lim_i and dj <= lim_j:
            rects.append((i0, i1, j0, j1))
            pid[i0:i1, j0:j1] = len(rects) - 1
            return
        if (dj / 1.3 > di and dj > lim_j) or di <= lim_i:
            c = j0 + max(3, int(dj * rng.uniform(0.32, 0.68)))
            split(i0, i1, j0, c)
            split(i0, i1, c, j1)
        else:
            c = i0 + max(3, int(di * rng.uniform(0.32, 0.68)))
            split(i0, c, j0, j1)
            split(c, i1, j0, j1)
    split(0, nx - 1, 0, ny - 1)

    types = list(mix_w.keys())
    wts = np.array(list(mix_w.values()), dtype=float)
    wts /= wts.sum()
    ptype = rng.choice(len(types), size=len(rects), p=wts)
    pvar = rng.uniform(-1, 1, len(rects))
    ii, jj = np.meshgrid(np.arange(nx - 1), np.arange(ny - 1), indexing='ij')
    fc = np.zeros((nx - 1, ny - 1, 3))
    for k, (i0, i1, j0, j1) in enumerate(rects):
        ca, cb, rc = FIELD_TYPES[types[ptype[k]]]
        A, B = hexrgb(ca), hexrgb(cb)
        sl = (slice(i0, i1), slice(j0, j1))
        # rijen langs de lange zijde van het perceel
        rows = (jj[sl] if (i1 - i0) > (j1 - j0) else ii[sl]) % 2
        cc = A[None, None] + (B - A)[None, None] * (rows * rc)[..., None]
        fc[sl] = cc * (1 + 0.07 * pvar[k])
    cxm = (X[:-1, :-1] + X[1:, 1:]) / 2
    cym = (Y[:-1, :-1] + Y[1:, 1:]) / 2
    fc *= (1 + 0.05 * fbm(nz[3], cxm / 40, cym / 40, 2))[..., None]
    cfade = (fade[:-1, :-1] + fade[1:, 1:]) / 2
    fc = lerp(np.broadcast_to(C(0x6f9248), fc.shape), fc, cfade)
    fc = desat(fc, 0.08)

    # heggen: lage donkergroene ruggen op een deel van de perceelgrenzen,
    # soms een bomenrij (hoger, bolliger)
    Pw = np.stack([Xw, Yw, Z], -1)
    hv, ht, hc = [], [], []
    pair_rng = {}

    def pair(p, q):
        key = (min(p, q), max(p, q))
        if key not in pair_rng:
            rr = np.random.default_rng(seed * 1000 + key[0] * 7919 + key[1])
            pair_rng[key] = (rr.uniform() < 0.55, rr.uniform(1.3, 2.2), rr.uniform() < 0.18, rr.integers(1 << 30))
        return pair_rng[key]

    hn = Perlin(seed * 5 + 9)

    def hedge(p, q, w, hh, cbase):
        """Heg als lage driehoekige rug van p naar q; de hoogte is een continue
        functie van de plek, zodat aansluitende stukken naadloos doorlopen."""
        d = q[:2] - p[:2]
        L = np.linalg.norm(d)
        if L < 1e-6:
            return
        t = d / L
        n = np.array([-t[1], t[0]])
        o = len(hv)
        for P0 in (p, q):
            hg = hh * (1 + 0.3 * float(hn(np.array(P0[0] / 23.0), np.array(P0[1] / 23.0))))
            hv.append([P0[0] + n[0] * w, P0[1] + n[1] * w, P0[2] - 0.6])
            hv.append([P0[0], P0[1], P0[2] + hg])
            hv.append([P0[0] - n[0] * w, P0[1] - n[1] * w, P0[2] - 0.6])
        # p: o, o+1, o+2 ; q: o+3, o+4, o+5 — beide flanken naar buiten
        for tri in ((o, o + 3, o + 4), (o, o + 4, o + 1), (o + 2, o + 1, o + 4), (o + 2, o + 4, o + 5)):
            ht.append(tri)
        hc.extend([cbase * 1.1, cbase * 1.1, cbase * 0.8, cbase * 0.8])

    def crown(c, rad, hgt, cbase, rr):
        """Boomkruin als grove, licht vervormde bol (6 x 2 ringen + top/voet)."""
        o = len(hv)
        x, y, z = c
        rot = rr.uniform(0, np.pi / 3)
        rings = ((0.35, 0.85), (0.72, 1.0))  # (hoogte-fractie, straal-fractie)
        for fz, fr in rings:
            for i in range(6):
                an = rot + i * np.pi / 3 + fz
                k = rr.uniform(0.85, 1.15)
                hv.append([x + np.cos(an) * rad * fr * k, y + np.sin(an) * rad * fr * k, z + hgt * fz])
        hv.append([x, y, z + hgt * rr.uniform(0.95, 1.08)])  # o+12 top
        hv.append([x, y, z + hgt * 0.15])                      # o+13 onderkant
        cl = cbase * rr.uniform(0.85, 1.15)
        for i in range(6):
            j = (i + 1) % 6
            ht.append((o + j, o + i, o + 13))
            hc.append(cl * 0.62)
            ht.append((o + i, o + j, o + 6 + j))
            ht.append((o + i, o + 6 + j, o + 6 + i))
            hc.extend([cl * 0.88, cl * 0.88])
            ht.append((o + 6 + i, o + 6 + j, o + 12))
            hc.append(cl * 1.15)

    hedge_c = hexrgb(0x354f2c)
    tree_c = hexrgb(0x34502b)
    for i in range(nx - 1):
        for j in range(ny - 1):
            for di, dj in ((1, 0), (0, 1)):
                i2, j2 = i + di, j + dj
                if i2 >= nx - 1 or j2 >= ny - 1:
                    continue
                p, q = pid[i, j], pid[i2, j2]
                if p == q:
                    continue
                on, w, trees, s = pair(p, q)
                # grenslijn: gedeelde ribbe van beide cellen
                if di == 1:
                    a, b = Pw[i + 1, j], Pw[i + 1, j + 1]
                else:
                    a, b = Pw[i, j + 1], Pw[i + 1, j + 1]
                if not on:
                    continue
                ef = min(sstep(25, 70, min(D / 2 - abs(a[0]), W / 2 - abs(a[1]))),
                         sstep(25, 70, min(D / 2 - abs(b[0]), W / 2 - abs(b[1]))))
                if ef < 0.5:
                    continue
                if trees:
                    rr = np.random.default_rng(s + i * 131 + j)
                    for f in (0.25, 0.75):
                        if rr.uniform() < 0.85:
                            crown(a + (b - a) * f + np.array([rr.uniform(-1, 1), rr.uniform(-1, 1), 0]),
                                  rr.uniform(3.5, 5.0), rr.uniform(9, 14), tree_c, rr)
                else:
                    hedge(a, b, w, 2.1, hedge_c)
    extra = (np.array(hv), np.array(ht), desat(np.array(hc), 0.08)) if ht else None
    ob = build_mesh(coll, name, Xw, Yw, Z, fcol=fc, extra=extra)
    return ob, Z


# ------------------------------------------------------------------ stukken

MASSIFS = [
    # naam, soort, breedte (Y), diepte (X), piekhoogte, seed
    ('M01', 'alpen', 2500, 1200, 780, 11),
    ('M02', 'alpen', 2200, 1150, 700, 23),
    ('M03', 'alpen', 1800, 1050, 640, 37),
    ('M04', 'kalk', 2500, 1200, 650, 41),
    ('M05', 'kalkrots', 1900, 1000, 600, 53),
    ('M06', 'pyreneeen', 2300, 1150, 560, 67),
    ('M07', 'pyreneeen', 1900, 1000, 460, 71),
    ('M08', 'pyreneeen', 1500, 900, 360, 83),
]
HILLS = [
    ('H01', 1000, 600, 130, 101),
    ('H02', 850, 550, 75, 113),
    ('H03', 1200, 700, 195, 127),
    ('H04', 1100, 650, 150, 131),
]
FIELDS = [
    # noord-/midden-Frankrijk: graan, ploeg, weide, maïs, koolzaad, wat zonnebloem
    ('F01', 600, 400, 211, dict(tarwe=4, stoppel=2, ploeg=3, weide=4, mais=2, zonnebloem=2, koolzaad=1)),
    # Provence: lavendel, zonnebloem, tarwe, ploeg
    ('F02', 600, 400, 223, dict(lavendel=5, zonnebloem=3, tarwe=3, ploeg=2, weide=2, stoppel=1)),
]


# ------------------------------------------------------------------ preview

FOG = 0x9fb0bf  # ≈ horizonkleur van de preview-lucht
FOG_K = float(os.environ.get('LS_FOG', 7e-5))  # exp-nevel per meter (≈ 19 % op 3 km: heldere dag)


def preview_material():
    """Alleen voor de previews: vertexkleur + exponentiële afstandsnevel,
    zoals het spel het in de verte zal tonen."""
    m = bpy.data.materials.new('PrevFog')
    m.use_nodes = True
    nt = m.node_tree
    out = next(n for n in nt.nodes if n.type == 'OUTPUT_MATERIAL')
    bsdf = next(n for n in nt.nodes if n.type == 'BSDF_PRINCIPLED')
    bsdf.inputs['Roughness'].default_value = 0.95
    vc = nt.nodes.new('ShaderNodeVertexColor')
    vc.layer_name = 'Col'
    nt.links.new(vc.outputs['Color'], bsdf.inputs['Base Color'])
    # afstand tot de camera zelf uitrekenen (camerapositie zet shoot() in
    # de knoop 'CamPos'); robuuster dan de View Distance van Camera Data
    geo = nt.nodes.new('ShaderNodeNewGeometry')
    cp = nt.nodes.new('ShaderNodeCombineXYZ')
    cp.name = 'CamPos'
    sub = nt.nodes.new('ShaderNodeVectorMath')
    sub.operation = 'DISTANCE'
    nt.links.new(geo.outputs['Position'], sub.inputs[0])
    nt.links.new(cp.outputs[0], sub.inputs[1])
    m1 = nt.nodes.new('ShaderNodeMath')
    m1.operation = 'MULTIPLY'
    m1.inputs[1].default_value = -FOG_K
    nt.links.new(sub.outputs['Value'], m1.inputs[0])
    ex = nt.nodes.new('ShaderNodeMath')
    ex.operation = 'EXPONENT'
    nt.links.new(m1.outputs[0], ex.inputs[0])
    inv = nt.nodes.new('ShaderNodeMath')
    inv.operation = 'SUBTRACT'
    inv.inputs[0].default_value = 1.0
    nt.links.new(ex.outputs[0], inv.inputs[1])
    em = nt.nodes.new('ShaderNodeEmission')
    fc = hexrgb(FOG)
    em.inputs['Color'].default_value = (*to_linear(fc), 1)
    em.inputs['Strength'].default_value = 1.0
    mx = nt.nodes.new('ShaderNodeMixShader')
    nt.links.new(inv.outputs[0], mx.inputs[0])
    nt.links.new(bsdf.outputs[0], mx.inputs[1])
    nt.links.new(em.outputs[0], mx.inputs[2])
    nt.links.new(mx.outputs[0], out.inputs['Surface'])
    return m


def preview_scene(coll):
    sc = bpy.context.scene
    w = bpy.data.worlds.new('PrevWorld')
    sc.world = w
    try:
        w.use_nodes = True
    except Exception:
        pass
    nt = w.node_tree
    bg = nt.nodes.get('Background')
    sky = nt.nodes.new('ShaderNodeTexSky')
    sky.sky_type = 'SINGLE_SCATTERING'
    sky.sun_elevation = math.radians(38)
    sky.sun_rotation = math.radians(150)
    sky.sun_disc = False
    for attr, val in (('air_density', 1.0), ('aerosol_density', 0.6), ('dust_density', 0.6)):
        if hasattr(sky, attr):
            setattr(sky, attr, val)
    nt.links.new(sky.outputs['Color'], bg.inputs['Color'])
    bg.inputs['Strength'].default_value = 0.05
    ld = bpy.data.lights.new('PrevSun', 'SUN')
    ld.energy = 2.2
    ld.angle = math.radians(1.0)
    lt = bpy.data.objects.new('PrevSun', ld)
    sc.collection.objects.link(lt)
    # zon van rechtsvoor-boven (camera kijkt naar -X; rechts = +Y): strijklicht
    from mathutils import Vector
    lt.rotation_euler = Vector((-0.45, -0.7, -0.55)).to_track_quat('-Z', 'Y').to_euler()
    # grondvlak
    mb_v = np.array([[-30000, -30000, -1.0], [30000, -30000, -1.0], [30000, 30000, -1.0], [-30000, 30000, -1.0]])
    me = bpy.data.meshes.new('PrevGround')
    me.from_pydata(mb_v.tolist(), [], [(0, 1, 2, 3)])
    at = me.color_attributes.new('Col', 'FLOAT_COLOR', 'POINT')
    g = (*to_linear(hexrgb(0x5f8240)), 1.0)
    at.data.foreach_set('color', np.array([g] * 4, dtype=np.float32).ravel())
    gr = bpy.data.objects.new('PrevGround', me)
    coll.objects.link(gr)
    cam = bpy.data.objects.new('PrevCam', bpy.data.cameras.new('PrevCam'))
    sc.collection.objects.link(cam)
    cam.data.clip_start = 1.0
    cam.data.clip_end = 40000
    cam.data.sensor_width = 36
    sc.camera = cam
    sc.render.engine = 'BLENDER_EEVEE'
    try:
        sc.eevee.taa_render_samples = 16
    except Exception:
        pass
    sc.view_settings.view_transform = 'Standard'
    sc.render.image_settings.file_format = 'PNG'
    return cam, gr


def shoot(cam, path, loc, target, lens, res):
    from mathutils import Vector
    sc = bpy.context.scene
    L, T = Vector(loc), Vector(target)
    cam.location = L
    cam.rotation_euler = (T - L).to_track_quat('-Z', 'Y').to_euler()
    pm = bpy.data.materials.get('PrevFog')
    if pm is not None:
        cp = pm.node_tree.nodes['CamPos']
        for i in range(3):
            cp.inputs[i].default_value = L[i]
    cam.data.lens = lens
    sc.render.resolution_x, sc.render.resolution_y = res
    sc.render.filepath = path
    bpy.ops.render.render(write_still=True)


def sheet(paths, cols, out):
    """Plakt previews tot één contactvel (rij voor rij, van boven naar onder)."""
    imgs = []
    for p in paths:
        im = bpy.data.images.load(p)
        w, h = im.size
        a = np.empty(w * h * 4, dtype=np.float32)
        im.pixels.foreach_get(a)
        imgs.append(a.reshape(h, w, 4))
        bpy.data.images.remove(im)
    h, w = imgs[0].shape[:2]
    rows = (len(imgs) + cols - 1) // cols
    big = np.ones((rows * h, cols * w, 4), dtype=np.float32)
    for k, a in enumerate(imgs):
        r, c = divmod(k, cols)
        y0 = (rows - 1 - r) * h  # pixels beginnen linksonder
        big[y0:y0 + h, c * w:(c + 1) * w] = a
    im = bpy.data.images.new('sheet', cols * w, rows * h, alpha=True)
    im.pixels.foreach_set(big.ravel())
    im.filepath_raw = out
    im.file_format = 'PNG'
    im.save()
    for p in paths:
        os.remove(p)


def render_previews(coll, pieces):
    os.makedirs(PREV_DIR, exist_ok=True)
    cam, _ = preview_scene(coll)
    pm = preview_material()
    for ob in pieces.values():
        ob.data.materials[0] = pm
    gr = bpy.data.objects['PrevGround']
    gr.data.materials.append(pm)
    for ob in pieces.values():
        ob.hide_render = True

    def solo(name):
        for n, ob in pieces.items():
            ob.hide_render = n != name
            ob.location = (0, 0, 0)

    def outp(n):
        return os.path.join(PREV_DIR, n)

    ms = [n for n in pieces if n.startswith('M')]
    for tag, dist, side, lens in (('2km', 2200, 0, 30), ('800m', 850, 450, 22)):
        paths = []
        for n in ms:
            solo(n)
            hp = pieces[n]['height']
            shoot(cam, outp(f'_{n}_{tag}.png'), (dist, side, 3.0), (0, 0, hp * (0.3 if tag == '2km' else 0.45)),
                  lens, (800, 400))
            paths.append(outp(f'_{n}_{tag}.png'))
        if paths:
            sheet(paths, 2, outp(f'massifs_{tag}.png'))
    hs = [n for n in pieces if n.startswith('H')]
    if hs:
        paths = []
        for n in hs:
            solo(n)
            shoot(cam, outp(f'_{n}.png'), (750, 150, 3.0), (0, 0, pieces[n]['height'] * 0.4), 28, (800, 400))
            paths.append(outp(f'_{n}.png'))
        sheet(paths, 2, outp('hills.png'))
    fs = [n for n in pieces if n.startswith('F')]
    if fs:
        paths = []
        for n in fs:
            solo(n)
            shoot(cam, outp(f'_{n}_lo.png'), (360, 60, 3.0), (0, 0, 0), 30, (800, 400))
            shoot(cam, outp(f'_{n}_hi.png'), (420, 120, 90.0), (0, 0, 0), 30, (800, 400))
            paths += [outp(f'_{n}_lo.png'), outp(f'_{n}_hi.png')]
        sheet(paths, 2, outp('fields.png'))

    # panorama's: alles samen zoals in het spel (weg op x = 0, decor op -X)
    def pano(fname, layout, target_z=120):
        for ob in pieces.values():
            ob.hide_render = True
        for n, loc in layout:
            if n in pieces:
                pieces[n].hide_render = False
                pieces[n].location = loc
        shoot(cam, outp(fname), (0, 0, 3.0), (-3000, 0, target_z), 24, (1800, 800))
    pano('pano_alpen.png', [('M01', (-3200, -900, 0)), ('M02', (-4600, 1500, 0)), ('M03', (-2200, 2300, 0)),
                            ('M06', (-1900, -2600, 0)), ('H03', (-1100, 300, 0)), ('H01', (-800, -1300, 0)),
                            ('F01', (-350, 100, 0))])
    pano('pano_zuid.png', [('M04', (-3300, 300, 0)), ('M05', (-2300, -2100, 0)), ('M07', (-1800, 2300, 0)),
                           ('M08', (-4400, -3800, 0)), ('H04', (-1000, -400, 0)), ('H02', (-700, 1200, 0)),
                           ('F02', (-320, -200, 0))])
    for ob in pieces.values():
        ob.location = (0, 0, 0)


# ------------------------------------------------------------------ main

def main():
    argv = sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else []
    do_render = '--render' in argv
    only = [a for a in argv if not a.startswith('--')]
    coll = reset()
    pieces = {}

    def keep(ob, kind, W, D, h):
        ob['kind'] = kind
        ob['width'] = float(W)
        ob['depth'] = float(D)
        ob['height'] = round(float(h.max()), 1)
        pieces[ob.name] = ob

    for name, kind, W, D, Hp, seed in MASSIFS:
        if only and name not in only:
            continue
        ob, h = massif(coll, name, kind, W, D, Hp, seed)
        keep(ob, 'kalk' if kind.startswith('kalk') else kind, W, D, h)
    for name, W, D, Hh, seed in HILLS:
        if only and name not in only:
            continue
        ob, h = hills(coll, name, W, D, Hh, seed)
        keep(ob, 'heuvel', W, D, h)
    for name, W, D, seed, mw in FIELDS:
        if only and name not in only:
            continue
        ob, h = fields(coll, name, W, D, seed, mw)
        keep(ob, 'veld', W, D, h)

    report = {n: (stats([o]), o['width'], o['depth'], o['height']) for n, o in pieces.items()}
    path = os.path.join(OUT_DIR, 'landscape.glb') if not only else os.path.join(PREV_DIR, 'landscape_part.glb')
    size = export_glb(list(pieces.values()), path)
    for n, r in report.items():
        print('LANDSCAPE %s tris=%d W=%.0f D=%.0f H=%.1f' % (n, *r))
    print('LANDSCAPE glb', path, size)
    if do_render:
        render_previews(coll, pieces)


if __name__ == "__main__":
    main()
