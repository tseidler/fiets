"""Realistisch publiek langs de weg (v2): exporteert twee GLB's met dezelfde
twintig toeschouwers.

    public/models/decor/spectators.glb     hoog detail (≤ 4 500 driehoeken p.p.)
    public/models/decor/spectators_lo.glb  laag detail (≤ 1 400 driehoeken p.p.)

Draaien (Blender 5.x):
    blender -b -P tools/decor/build_spectators2.py                       (export)
    blender -b -P tools/decor/build_spectators2.py -- --render           (+ previews)
    blender -b -P tools/decor/build_spectators2.py -- --render S03_duivel S04_banaan

Werkwijze per toeschouwer: romp, hoofd en elke arm worden opgebouwd uit
overlappende primitieven (lofts, buizen, (super)ellipsoïden) met per vlak een
label (huid, shirt, broek, haar, ...). Een voxel-remesh versmelt die tot één
organisch oppervlak, een lichte smooth rondt de overgangen af en decimate
brengt het naar het budget. Daarna krijgt elk vlak het label van het
dichtstbijzijnde bronvlak, snijden vlakken (bisect) scherpe kleurgrenzen
(strepen, sokken, kraag) en worden kleur, huidvariatie en een gebakken
ambient occlusion in vertexkleuren gezet. Ogen, wenkbrauwen, tanden, brillen,
hoeden, vlaggen en andere rekwisieten zijn losse (niet geremeshte) geometrie.

Contract met src/world.js (gelijk aan build_spectators.py): één romp-object
per toeschouwer (S##_...) met twee kinderen <naam>_ArmL en <naam>_ArmR. De
oorsprong van een arm ligt in het schoudergewricht en de arm draagt zijn hand
en rekwisiet (vlag, telefoon, drietand, banaan) zelf mee. Blender: +X =
gezicht, linkerhand op +Y; spel: (x, z, -y).

Custom props (glTF extras → userData):
  romp: kid (bool), sign [x, y, z] = ankerpunt voor een kartonnen bord
  arm:  wave = zwaai-amplitude (rad), hand = polspositie t.o.v. de schouder,
        free = hand is vrij en omhoog (geschikt voor een rookfakkel)
"""
import math
import os
import sys
import time

import bmesh
import bpy
from mathutils import Matrix, Vector, noise
from mathutils.bvhtree import BVHTree

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from lib import KINDS, OUT_DIR, export_glb, ground, kind_mat, lathe, lin, render, reset, shade, sphere  # noqa: E402

PREV_DIR = os.environ.get('SPEC_PREV', '/private/tmp/claude-501/s/186170609753/scratchpad/publiek')

# Basismaten van een volwassene (Blender-coördinaten, +X = gezicht). Gelijk
# aan build_spectators.py zodat houdingen en ankerpunten hetzelfde blijven.
SHOULDER = Vector((-0.01, 0.195, 1.42))
NECK = Vector((0.0, 0.0, 1.50))
HEAD_C = Vector((0.005, 0.0, 1.655))
L_UP, L_FORE = 0.29, 0.262  # bovenarm, onderarm (schouder-elleboog, elleboog-pols)

BUDGET = {'hi': 4350, 'lo': 1340}
DEBUG = '--debug' in sys.argv


def game(v):
    """Blender (x, y, z) → spelcoördinaten (x, z, -y), afgerond."""
    return [round(v[0], 4), round(v[2], 4), round(-v[1], 4)]


def sgnpow(v, e):
    return math.copysign(abs(v) ** e, v)


def perp(d):
    ref = Vector((0, 0, 1)) if abs(d.z) < 0.95 else Vector((1, 0, 0))
    return d.cross(ref).normalized()


def look(d):
    """3x3-rotatie die lokale +Z langs richting d legt."""
    return d.normalized().to_track_quat('Z', 'X').to_matrix()


def sv(v, side):
    """Vector in 'arm-termen' (y > 0 = naar buiten) naar lichaamsruimte."""
    return Vector((v[0], v[1] * side, v[2]))


# ------------------------------------------------------------------ labels

TAGS = []
TAG_ID = {}
KIND_OF = {
    'skin': 'satin', 'hand': 'satin', 'hair': 'satin', 'wig': 'mat', 'shoe': 'satin',
    'eye': 'gloss', 'iris': 'gloss', 'pupil': 'gloss', 'teeth': 'gloss', 'lens': 'gloss',
    'frame': 'gloss', 'helmet': 'gloss', 'metal': 'metal', 'phone': 'gloss', 'trident': 'satin',
    'trident_y': 'satin', 'horn': 'satin',
}


def tag_id(c, k='mat'):
    """Label (naam) of expliciete kleur (hex + soort) → index."""
    name = '#%06x:%s' % (c, k) if isinstance(c, int) else c
    i = TAG_ID.get(name)
    if i is None:
        i = len(TAGS)
        TAGS.append(name)
        TAG_ID[name] = i
    return i


def tag_kind(name):
    if name.startswith('#'):
        return name.split(':')[1]
    return KIND_OF.get(name, 'mat')


class TB:
    """Verzamelt geometrie in één bmesh met per vlak een label (int-laag 'tag').
    Werkt met de primitieven uit lib (sphere, lathe, tube, cbox, extrude): die
    geven de 'kleur' door als label (naam of hex)."""

    def __init__(self):
        self.bm = bmesh.new()
        self.lay = self.bm.faces.layers.int.new('tag')
        self.stack = [Matrix.Identity(4)]

    @property
    def xf(self):
        return self.stack[-1]

    def push(self, m):
        self.stack.append(self.stack[-1] @ m)
        return self

    def pop(self):
        self.stack.pop()
        return self

    def v(self, p):
        return self.bm.verts.new(self.xf @ Vector(p))

    def face(self, verts, c='skin', k='mat', smooth=True):
        try:
            f = self.bm.faces.new(verts)
        except ValueError:
            return None
        if callable(c):
            c = c(sum((x.co for x in verts), Vector()) / len(verts))
        f[self.lay] = tag_id(c, k)
        f.smooth = smooth
        return f

    def face_out(self, verts, c, out, k='mat', smooth=True):
        """Vlak waarvan de normaal van punt `out` af wijst, of langs richting
        `out` als dat een Dir is."""
        a, b, cc = verts[0].co, verts[1].co, verts[2].co
        nrm = (b - a).cross(cc - a)
        if isinstance(out, Dir):
            ref = Vector(out)
        else:
            ref = sum((x.co for x in verts), Vector()) / len(verts) - Vector(out)
        if nrm.dot(ref) < 0:
            verts = verts[::-1]
        return self.face(verts, c, k, smooth)


class Dir(Vector):
    """Markeert een vector als richting (niet als punt) voor TB.face_out."""


def append(dst, src, xf=None):
    """Kopieert src (bmesh met 'tag'-laag) in dst."""
    ls = src.faces.layers.int.get('tag')
    ld = dst.faces.layers.int.get('tag') or dst.faces.layers.int.new('tag')
    us = src.loops.layers.uv.get('fuv')
    ud = None
    if us is not None:
        ud = dst.loops.layers.uv.get('fuv') or dst.loops.layers.uv.new('fuv')
        ld = dst.faces.layers.int.get('tag')
    vm = {v: dst.verts.new(xf @ v.co if xf is not None else v.co) for v in src.verts}
    for f in src.faces:
        try:
            nf = dst.faces.new([vm[v] for v in f.verts])
        except ValueError:
            continue
        nf[ld] = f[ls] if ls is not None else 0
        nf.smooth = f.smooth
        if ud is not None:
            for a, b in zip(nf.loops, f.loops):
                a[ud].uv = b[us].uv


def tris(bm):
    return sum(len(f.verts) - 2 for f in bm.faces)


# ------------------------------------------------------------------ primitieven

def cr(P, t):
    """Catmull-Rom door een lijst (Vectors of getallen), t ∈ [0, n-1]."""
    n = len(P)
    if n == 1:
        return P[0]
    i = min(int(t), n - 2)
    u = t - i
    p0, p1, p2, p3 = P[max(i - 1, 0)], P[i], P[i + 1], P[min(i + 2, n - 1)]
    return 0.5 * ((2 * p1) + (p2 - p0) * u + (2 * p0 - 5 * p1 + 4 * p2 - p3) * (u * u)
                  + (3 * p1 - p0 - 3 * p2 + p3) * (u * u * u))


def limb(tb, pts, radii, tag, ry=None, segs=14, step=0.012, fold=0.0, seed=0.0, ref=None, caps=True,
         ends=False, lobes=0, lobe_amp=0.0, fold_f=26.0):
    """Gladde buis door de punten (Catmull-Rom) met ovale doorsnede: `radii`
    langs u = d × ref, `ry` langs w = d × u. fold = plooiruis (fractie van de
    straal), ends = bolle uiteinden."""
    P = [Vector(p) for p in pts]
    n = len(P)
    R = list(radii) if isinstance(radii, (list, tuple)) else [radii] * n
    RY = R if ry is None else (list(ry) if isinstance(ry, (list, tuple)) else [ry] * n)
    L = sum((b - a).length for a, b in zip(P, P[1:]))
    N = max(2, int(L / step) + 1)
    samp = [(cr(P, (n - 1) * k / N), cr(R, (n - 1) * k / N), cr(RY, (n - 1) * k / N)) for k in range(N + 1)]
    rings = []
    prev_u = None
    s_acc = 0.0
    for k, (p, r, r2) in enumerate(samp):
        d = samp[min(k + 1, N)][0] - samp[max(k - 1, 0)][0]
        dn = d.normalized() if d.length > 1e-9 else Vector((0, 0, 1))
        if ref is not None:
            u = dn.cross(Vector(ref))
            u = u.normalized() if u.length > 1e-6 else perp(dn)
        elif prev_u is None:
            u = perp(dn)
        else:
            u = prev_u - dn * prev_u.dot(dn)
            u = u.normalized() if u.length > 1e-6 else perp(dn)
        w = dn.cross(u).normalized()
        prev_u = u
        if k:
            s_acc += (p - samp[k - 1][0]).length
        ring = []
        for j in range(segs):
            a = 2 * math.pi * j / segs
            ca, sa = math.cos(a), math.sin(a)
            f = 1.0
            if fold:
                f += fold * noise.noise(Vector((s_acc * fold_f + seed, ca * 1.3 + seed * 0.37, sa * 1.3)))
            if lobes:
                f += lobe_amp * math.cos(lobes * a)
            ring.append(tb.v(p + u * (r * ca * f) + w * (r2 * sa * f)))
        rings.append(ring)
    for A, B in zip(rings, rings[1:]):
        for j in range(segs):
            tb.face((A[j], A[(j + 1) % segs], B[(j + 1) % segs], B[j]), tag)
    if caps:
        tb.face(rings[0][::-1], tag)
        tb.face(rings[-1], tag)
    if ends:
        for p, r, r2 in (samp[0], samp[-1]):
            sphere(tb, p, (r + r2) / 2, tag, 'mat', 10, 6)


def loop_tube(tb, pts, r, tag, segs=6, ry=None):
    """Gesloten buis (ring) door een gesloten lijst punten."""
    P = [Vector(p) for p in pts]
    n = len(P)
    ry = r if ry is None else ry
    cen = sum(P, Vector()) / n
    rings = []
    for i, p in enumerate(P):
        d = (P[(i + 1) % n] - P[i - 1]).normalized()
        out = p - cen
        u = (out - d * out.dot(d)).normalized()
        w = d.cross(u).normalized()
        rings.append([tb.v(p + u * (r * math.cos(2 * math.pi * j / segs)) + w * (ry * math.sin(2 * math.pi * j / segs)))
                      for j in range(segs)])
    for i in range(n):
        A, B = rings[i], rings[(i + 1) % n]
        for j in range(segs):
            tb.face((A[j], A[(j + 1) % segs], B[(j + 1) % segs], B[j]), tag)


def loft(tb, secs, tag, segs=36, step=0.008, fold=0.0, seed=0.0, fold_z=30.0, fold_a=1.5, caps=True):
    """Romp-achtige loft langs Z. secs = [(z, cx, hw, hd_voor, hd_achter, e)]:
    superellips-doorsnede (e = exponent) met halve breedte hw (Y) en
    verschillende diepte voor (+X) en achter."""
    cols = [list(c) for c in zip(*secs)]
    n = len(secs)
    N = max(2, int((secs[-1][0] - secs[0][0]) / step))
    rings = []
    for k in range(N + 1):
        t = (n - 1) * k / N
        z, cx, hw, hf, hb, e = (cr(c, t) for c in cols)
        ex = 2.0 / e
        ring = []
        for j in range(segs):
            a = 2 * math.pi * j / segs
            ca, sa = math.cos(a), math.sin(a)
            x = (hf if ca > 0 else hb) * sgnpow(ca, ex)
            y = hw * sgnpow(sa, ex)
            if fold:
                ff = 1 + fold * noise.noise(Vector((z * fold_z + seed, ca * fold_a, sa * fold_a)))
                x, y = x * ff, y * ff
            ring.append(tb.v((cx + x, y, z)))
        rings.append(ring)
    for A, B in zip(rings, rings[1:]):
        for j in range(segs):
            tb.face((A[j], A[(j + 1) % segs], B[(j + 1) % segs], B[j]), tag)
    if caps:
        tb.face(rings[0][::-1], tag)
        tb.face(rings[-1], tag)


def xloft(tb, origin, fdir, secs, tag, segs=20, e=3.0):
    """Loft langs een horizontale richting (schoenen). secs = [(t, hw, zb, zt)]."""
    f = Vector(fdir).normalized()
    ld = Vector((0, 0, 1)).cross(f).normalized()
    o = Vector(origin)
    ex = 2.0 / e
    rings = []
    for t, hw, zb, zt in secs:
        c = o + f * t
        zc, hh = (zb + zt) / 2, (zt - zb) / 2
        rings.append([tb.v(c + ld * (hw * sgnpow(math.cos(2 * math.pi * j / segs), ex))
                           + Vector((0, 0, zc + hh * sgnpow(math.sin(2 * math.pi * j / segs), ex))))
                      for j in range(segs)])
    for A, B in zip(rings, rings[1:]):
        for j in range(segs):
            tb.face((A[j], A[(j + 1) % segs], B[(j + 1) % segs], B[j]), tag)
    tb.face(rings[0][::-1], tag)
    tb.face(rings[-1], tag)


def squad(tb, c, M, half, tag, e=2.0, segs=16, rings=10, amp=0.0, freq=4.0, seed=0.0):
    """Georiënteerde superquadric: M = 3x3 (kolommen = lokale assen), half =
    halve maten, e = 2 ellipsoïde, e > 2 afgeronde doos. amp = ruis (haar)."""
    hx, hy, hz = half
    ex = 2.0 / e
    tb.push(Matrix.Translation(Vector(c)) @ M.to_4x4())
    off = Vector((seed * 7.31, seed * 3.17, seed * 5.53))
    R = []
    for i in range(rings + 1):
        ph = -math.pi / 2 + math.pi * i / rings
        cp, sp = math.cos(ph), math.sin(ph)
        if i in (0, rings):
            p = Vector((0, 0, hz * (1 if i == rings else -1)))
            if amp:
                p *= 1 + amp * noise.noise(p.normalized() * freq + off)
            R.append([tb.v(p)])
            continue
        ring = []
        for j in range(segs):
            th = 2 * math.pi * j / segs
            p = Vector((hx * sgnpow(cp, ex) * sgnpow(math.cos(th), ex),
                        hy * sgnpow(cp, ex) * sgnpow(math.sin(th), ex), hz * sgnpow(sp, ex)))
            if amp:
                d = Vector((p.x / hx, p.y / hy, p.z / hz)).normalized()
                p *= 1 + amp * (noise.noise(d * freq + off) + 0.45 * noise.noise(d * freq * 2.7 + off * 1.3))
            ring.append(tb.v(p))
        R.append(ring)
    for A, B in zip(R, R[1:]):
        if len(A) == 1:
            for j in range(segs):
                tb.face((A[0], B[(j + 1) % segs], B[j]), tag)
        elif len(B) == 1:
            for j in range(segs):
                tb.face((A[j], A[(j + 1) % segs], B[0]), tag)
        else:
            for j in range(segs):
                tb.face((A[j], A[(j + 1) % segs], B[(j + 1) % segs], B[j]), tag)
    tb.pop()


def ell(tb, c, r, tag, segs=18, rings=12, e=2.0, rot=None, **kw):
    """As-uitgelijnde (of met rot geroteerde) ellipsoïde."""
    M = rot if rot is not None else Matrix.Identity(3)
    squad(tb, c, M, r, tag, e, segs, rings, **kw)


def ell_along(tb, c, d, rl, rw, rd, tag, segs=14, rings=10, e=2.0):
    squad(tb, c, look(d), (rw, rd, rl), tag, e, segs, rings)


def disc(tb, c, nrm, r, tag, segs=8, k='mat'):
    """Plat schijfje (één zijde, normaal = nrm)."""
    n = Vector(nrm).normalized()
    u = perp(n)
    w = n.cross(u)
    cen = tb.v(c)
    rim = [tb.v(Vector(c) + (u * math.cos(2 * math.pi * j / segs) + w * math.sin(2 * math.pi * j / segs)) * r)
           for j in range(segs)]
    for j in range(segs):
        tb.face_out([cen, rim[j], rim[(j + 1) % segs]], tag, Dir(n), k, smooth=False)


def cap_front(tb, c, axis, r, tag, segs=8, rings=3, maxang=80.0):
    """Bolkap (oogbol) rond as `axis`, tot maxang graden vanaf de pool."""
    a = Vector(axis).normalized()
    u = perp(a)
    w = a.cross(u)
    c = Vector(c)
    pole = tb.v(c + a * r)
    R = []
    for i in range(1, rings + 1):
        th = math.radians(maxang) * i / rings
        R.append([tb.v(c + a * (r * math.cos(th)) + (u * math.cos(2 * math.pi * j / segs)
                                                     + w * math.sin(2 * math.pi * j / segs)) * (r * math.sin(th)))
                  for j in range(segs)])
    for j in range(segs):
        tb.face_out([pole, R[0][j], R[0][(j + 1) % segs]], tag, c)
    for A, B in zip(R, R[1:]):
        for j in range(segs):
            tb.face_out([A[j], A[(j + 1) % segs], B[(j + 1) % segs], B[j]], tag, c)


def slab(tb, P, th, tagfn, smooth=True, uvs=None):
    """Gesloten plaat met dikte th rond een raster punten P[i][j] (vlag, cape).
    tagfn(i, j) = label van cel (i, j). uvs = (U, V): de plaat krijgt een
    UV-laag 'fuv' (voor de textuur van een vlag: kleur per texel i.p.v. per cel)."""
    nu, nv = len(P) - 1, len(P[0]) - 1
    ful = None
    if uvs is not None:
        ful = tb.bm.loops.layers.uv.get('fuv') or tb.bm.loops.layers.uv.new('fuv')
    vuv = {}

    def setuv(f):
        if f is not None and ful is not None:
            for lp in f.loops:
                lp[ful].uv = vuv[lp.vert]
    N = {}
    for i in range(nu + 1):
        for j in range(nv + 1):
            du = P[min(i + 1, nu)][j] - P[max(i - 1, 0)][j]
            dv = P[i][min(j + 1, nv)] - P[i][max(j - 1, 0)]
            N[i, j] = du.cross(dv).normalized()
    F = {(i, j): tb.v(P[i][j] + N[i, j] * th / 2) for i in range(nu + 1) for j in range(nv + 1)}
    B = {(i, j): tb.v(P[i][j] - N[i, j] * th / 2) for i in range(nu + 1) for j in range(nv + 1)}
    if uvs is not None:
        for (i, j), v in list(F.items()) + list(B.items()):
            vuv[v] = (uvs[0][i], uvs[1][j])
    for i in range(nu):
        for j in range(nv):
            n = (N[i, j] + N[i + 1, j + 1]).normalized()
            t = tagfn(i, j)
            setuv(tb.face_out([F[i, j], F[i + 1, j], F[i + 1, j + 1], F[i, j + 1]], t, Dir(n), smooth=smooth))
            setuv(tb.face_out([B[i, j], B[i + 1, j], B[i + 1, j + 1], B[i, j + 1]], t, Dir(-n), smooth=smooth))
    cen = sum((p for row in P for p in row), Vector()) / ((nu + 1) * (nv + 1))
    edge = []
    for i in range(nu):
        edge += [((i, 0), (i + 1, 0), (i, 0)), ((i, nv), (i + 1, nv), (i, nv - 1))]
    for j in range(nv):
        edge += [((0, j), (0, j + 1), (0, j)), ((nu, j), (nu, j + 1), (nu - 1, j))]
    for a, b, cell in edge:
        mid = (P[a[0]][a[1]] + P[b[0]][b[1]]) / 2
        setuv(tb.face_out([F[a], F[b], B[b], B[a]], tagfn(*cell), Dir(mid - cen + Vector((1e-6, 0, 0))), smooth=False))


# ------------------------------------------------------------------ remesh / decimate

def _tmp_obj(bm):
    me = bpy.data.meshes.new('tmp')
    bm.to_mesh(me)
    o = bpy.data.objects.new('tmp', me)
    bpy.context.scene.collection.objects.link(o)
    return o


def _eval_bm(o):
    dg = bpy.context.evaluated_depsgraph_get()
    oe = o.evaluated_get(dg)
    me = oe.to_mesh()
    bm = bmesh.new()
    bm.from_mesh(me)
    oe.to_mesh_clear()
    me0 = o.data
    bpy.data.objects.remove(o)
    bpy.data.meshes.remove(me0)
    return bm


def remesh(bm, voxel, smooth_iter=3, smooth_fac=0.5):
    o = _tmp_obj(bm)
    m = o.modifiers.new('rm', 'REMESH')
    m.mode = 'VOXEL'
    m.voxel_size = voxel
    m.adaptivity = 0.0
    if smooth_iter:
        s = o.modifiers.new('sm', 'SMOOTH')
        s.factor = smooth_fac
        s.iterations = smooth_iter
    return _eval_bm(o)


def decimate(bm, target, sym=False, weight=None):
    """Collapse-decimate tot `target` driehoeken. weight(co) < 1 spaart een
    gebied (gezicht, handen): lagere waarde = minder decimeren."""
    n = tris(bm)
    if n <= target:
        return bm.copy()
    o = _tmp_obj(bm)
    m = o.modifiers.new('dc', 'DECIMATE')
    if weight is not None:
        vg = o.vertex_groups.new(name='w')
        for v in o.data.vertices:
            vg.add([v.index], weight(v.co), 'REPLACE')
        m.vertex_group = 'w'
        m.vertex_group_factor = 1.0
    m.decimate_type = 'COLLAPSE'
    m.ratio = max(target / n, 1e-4)
    m.use_collapse_triangulate = True
    if sym:
        m.use_symmetry = True
        m.symmetry_axis = 'Y'
    return _eval_bm(o)


class Src:
    """Bronmesh met labels + BVH om labels over te dragen op de remesh."""

    def __init__(self, tb):
        self.bm = tb.bm
        bmesh.ops.recalc_face_normals(self.bm, faces=self.bm.faces[:])
        self.bm.normal_update()
        self.bm.faces.ensure_lookup_table()
        self.lay = self.bm.faces.layers.int['tag']
        self.tags = [f[self.lay] for f in self.bm.faces]
        self.bvh = BVHTree.FromBMesh(self.bm)

    def transfer(self, bm, off=0.025):
        """Label per vlak: stralen van net buiten het vlak terug langs de
        normaal raken het buitenste bronoppervlak (de kleding, niet het been
        eronder). Vier steekproeven per vlak, meerderheid telt."""
        lay = bm.faces.layers.int.get('tag') or bm.faces.layers.int.new('tag')
        bm.normal_update()
        for f in bm.faces:
            n = f.normal
            c = f.calc_center_median()
            votes = {}
            for i, p in enumerate([c] + [(c + v.co) / 2 for v in f.verts[:3]]):
                h = self.bvh.ray_cast(p + n * off, -n, off * 2.5)
                if h[0] is None:
                    h = self.bvh.find_nearest(p)
                if h[0] is None:
                    continue
                t = self.tags[h[2]]
                votes[t] = votes.get(t, 0) + (1.1 if i == 0 else 1.0)
            if votes:
                f[lay] = max(votes, key=votes.get)
            f.smooth = True


def bisect(bm, co, no, names):
    """Snijdt alleen vlakken met deze labels door met een vlak (scherpe kleurgrens)."""
    lay = bm.faces.layers.int['tag']
    ids = {TAG_ID[t] for t in names if t in TAG_ID}
    faces = [f for f in bm.faces if f[lay] in ids]
    if not faces:
        return
    edges = list({e for f in faces for e in f.edges})
    verts = list({v for f in faces for v in f.verts})
    bmesh.ops.bisect_plane(bm, geom=faces + edges + verts, plane_co=Vector(co), plane_no=Vector(no), dist=0.0004)


def clean_edge(bm, co, no, pos, neg, band=0.03):
    """Rechte zoom: snijdt langs het vlak en geeft vlakken van de twee labels
    binnen `band` het label van hun kant (pos aan de normaalkant)."""
    bisect(bm, co, no, [pos, neg])
    if pos not in TAG_ID or neg not in TAG_ID:
        return
    lay = bm.faces.layers.int['tag']
    ip, ineg = TAG_ID[pos], TAG_ID[neg]
    co, no = Vector(co), Vector(no).normalized()
    for f in bm.faces:
        if f[lay] in (ip, ineg):
            d = (f.calc_center_median() - co).dot(no)
            if abs(d) < band:
                f[lay] = ip if d > 0 else ineg


def body_edges(bm, lk, band):
    tk, bk = lk.top_kind, lk.bottom_kind
    if tk in ('tee', 'long', 'jersey', 'tank'):
        clean_edge(bm, (0, 0, top_waist(lk)), (0, 0, 1), 'top', 'bottom', band * 2)
    if tk == 'dress':
        clean_edge(bm, (0, 0, 0.552), (0, 0, 1), 'top', 'leg', band * 2)
    elif bk == 'shorts':
        clean_edge(bm, (0, 0, 0.572), (0, 0, 1), 'bottom', 'leg', band * 2)
    elif bk in ('bib', 'skirt'):
        clean_edge(bm, (0, 0, 0.622), (0, 0, 1), 'bottom', 'leg', band * 2)
    if tk == 'none':
        clean_edge(bm, (0, 0, 0.99), (0, 0, 1), 'skin', 'bottom', band)
    clean_edge(bm, (0, 0, 0.023), (0, 0, 1), 'shoe', 'sole', 0.012)
    clean_edge(bm, (0, 0, 0.093), (0, 0, 1), 'leg', 'shoe', 0.03)
    if bk == 'trousers':
        clean_edge(bm, (0, 0, 0.093), (0, 0, 1), 'bottom', 'shoe', 0.03)
    if tk in ('tee', 'long', 'tank'):
        top_z = (TORSO_F if lk.female else TORSO_M)[-1][0]
        clean_edge(bm, (0, 0, top_z + 0.002), (0, 0, 1), 'skin', 'collar', 0.02)


# ------------------------------------------------------------------ uiterlijk

class Look:
    """Uiterlijk van één toeschouwer (alle kleuren hex, sRGB)."""

    def __init__(self, **kw):
        self.skin = 0xd9a47c
        self.top = 0xffffff
        self.top2 = None
        self.pattern = None          # 'hstripes' | 'vstripes' | 'band' | 'polka' | 'side' | 'devil'
        self.top_kind = 'tee'        # 'tee' | 'tank' | 'none' | 'long' | 'jersey' | 'dress'
        self.bottom = 0x3a3f47
        self.bottom_kind = 'shorts'  # 'shorts' | 'trousers' | 'bib' | 'skirt' | 'tights'
        self.legs = None             # kleur benen (panty), anders huid
        self.socks = 0xeeeeea
        self.shoes = 0x2a2c31
        self.sole = None
        self.hair = 0x3a2716
        self.hair_kind = 'short'     # 'short' | 'long' | 'bald' | 'none'
        self.hat = None              # 'cap' | 'capback' | 'bucket' | 'sunhat' | 'helmet' | 'flatcap' | 'devil' | 'wig' | 'bandana'
        self.hat_c = 0xffffff
        self.hat_c2 = None
        self.shades = False
        self.frame = 0x1d1e22
        self.belly = False
        self.female = False
        self.beard = None
        self.stubble = False
        self.mouth = 'open'          # 'open' | 'shout' | 'smile'
        self.backpack = None
        self.hand = None             # handschoenkleur
        self.iris = 0x4b3121
        self.brow = None
        self.watch = False
        self.__dict__.update(kw)
        if self.sole is None:
            r, g, b = (self.shoes >> 16) & 255, (self.shoes >> 8) & 255, self.shoes & 255
            self.sole = 0xdedbd2 if (r + g + b) > 560 else 0x2a2a2b
        if self.brow is None:
            self.brow = shade(self.hair, 0.75) if self.hair_kind != 'none' else 0x3a2a1c


def fabric(c):
    """Stofkleur: iets ontzadigd en niet helemaal wit (geen speelgoedkleuren)."""
    r, g, b = ((c >> 16) & 255) / 255, ((c >> 8) & 255) / 255, (c & 255) / 255
    lum = 0.3 * r + 0.59 * g + 0.11 * b
    k = 0.16
    r, g, b = r + (lum - r) * k, g + (lum - g) * k, b + (lum - b) * k
    m = 0.93 if lum > 0.8 else 0.97
    return (int(min(1, r * m) * 255) << 16) | (int(min(1, g * m) * 255) << 8) | int(min(1, b * m) * 255)


def top_waist(lk):
    if lk.top_kind == 'dress':
        return 0.0
    return {'tee': 0.915, 'long': 0.9, 'jersey': 0.95, 'tank': 0.93}.get(lk.top_kind, 0.97)


def top_color(lk, p):
    """Shirtkleur op punt p (lichaamscoördinaten van een volwassene)."""
    z = p.z
    ang = math.atan2(p.y, p.x)
    waist = top_waist(lk)
    if lk.top_kind == 'tank' and z > 1.37 and not (0.05 < abs(p.y) < 0.125):
        return lk.skin
    c = lk.top
    if lk.pattern == 'hstripes' and lk.top2 is not None:
        c = lk.top if int((z - waist) / 0.07) % 2 == 0 else lk.top2
    elif lk.pattern == 'vstripes' and lk.top2 is not None:
        c = lk.top if int((ang + math.pi) / (2 * math.pi) * 14) % 2 == 0 else lk.top2
    elif lk.pattern == 'band' and lk.top2 is not None and 1.18 < z < 1.3:
        c = lk.top2
    elif lk.pattern == 'side' and lk.top2 is not None and abs(abs(ang) - math.pi / 2) < 0.45:
        c = lk.top2
    elif lk.pattern == 'devil' and p.x > 0 and abs(p.y) < 0.75 * (z - 1.16):
        c = lk.top2
    if lk.top_kind == 'jersey' and z > 1.42 and abs(ang) < 0.4:
        c = lk.top2 or shade(lk.top, 0.6)
    return c


def pattern_cuts(bm, lk):
    """Scherpe grenzen voor de shirtpatronen (zelfde vlakken als top_color)."""
    T = ['top']
    waist = top_waist(lk)
    p = lk.pattern
    if p == 'hstripes':
        k = 1
        while waist + k * 0.07 < 1.5:
            bisect(bm, (0, 0, waist + k * 0.07), (0, 0, 1), T)
            k += 1
    elif p == 'band':
        for z in (1.18, 1.3):
            bisect(bm, (0, 0, z), (0, 0, 1), T)
    elif p == 'vstripes':
        for k in range(7):
            a = k * 2 * math.pi / 14
            bisect(bm, (0, 0, 0), (-math.sin(a), math.cos(a), 0), T)
    elif p == 'side':
        for a in (math.pi / 2 - 0.45, math.pi / 2 + 0.45):
            bisect(bm, (0, 0, 0), (-math.sin(a), math.cos(a), 0), T)
    elif p == 'devil':
        bisect(bm, (0, 0, 1.16), (0, 1, -0.75), T)
        bisect(bm, (0, 0, 1.16), (0, -1, -0.75), T)
        bisect(bm, (0, 0, 0), (1, 0, 0), T)
    if lk.top_kind == 'jersey':
        bisect(bm, (0, 0, 1.42), (0, 0, 1), T)
        for a in (0.4, -0.4):
            bisect(bm, (0, 0, 0), (-math.sin(a), math.cos(a), 0), T)
    if lk.top_kind == 'tank':
        bisect(bm, (0, 0, 1.37), (0, 0, 1), T)
        for y in (0.05, 0.125, -0.05, -0.125):
            bisect(bm, (0, y, 0), (0, 1, 0), T)
    if lk.socks is not None and lk.bottom_kind != 'trousers':
        bisect(bm, (0, 0, 0.16), (0, 0, 1), ['leg'])


FLAG_BREAKS = {
    'fr': ([1 / 3, 2 / 3], []), 'be': ([1 / 3, 2 / 3], []), 'nl': ([], [1 / 3, 2 / 3]),
    'co': ([], [0.25, 0.5]), 'dk': ([0.31, 0.45], [0.41, 0.59]),
    'basque': ([0.44, 0.56], [0.42, 0.58]), 'breton': ([0.42], [k / 9 for k in range(1, 9)]),
}


def flag_color(kind, u, v):
    """Kleur van vlag `kind` op (u, v) ∈ [0,1]²; u = vanaf de stok, v = van onder."""
    if kind == 'fr':
        return (0x1e3f99, 0xf4f4f2, 0xd62a2a)[min(2, int(u * 3))]
    if kind == 'be':
        return (0x141414, 0xf2cc2a, 0xd8262b)[min(2, int(u * 3))]
    if kind == 'nl':
        return (0x1f4aa0, 0xf4f4f2, 0xc0202a)[min(2, int(v * 3))]
    if kind == 'co':
        return 0xf2c916 if v > 0.5 else (0x2e4da5 if v > 0.25 else 0xc81126)
    if kind == 'dk':
        return 0xf4f4f2 if 0.31 < u < 0.45 or 0.41 < v < 0.59 else 0xc0102e
    if kind == 'basque':
        if 0.44 < u < 0.56 or 0.42 < v < 0.58:
            return 0xf4f4f2
        if abs((u - 0.5) * 1.5 - (v - 0.5)) < 0.1 or abs((u - 0.5) * 1.5 + (v - 0.5)) < 0.1:
            return 0x0a8a3c
        return 0xcf2b1e
    if kind == 'breton':
        if u < 0.42 and v > 4 / 9:
            return 0x111111 if (int(u * 12) + int(v * 10)) % 3 == 0 else 0xf2f2f0
        return 0x111111 if int(v * 9) % 2 == 0 else 0xf2f2f0
    return 0xf4f4f2


# ------------------------------------------------------------------ romp

TORSO_M = [
    (0.80, 0.000, 0.118, 0.068, 0.078, 2.2),
    (0.86, 0.000, 0.160, 0.086, 0.102, 2.3),
    (0.93, 0.000, 0.171, 0.092, 0.108, 2.4),
    (1.00, 0.000, 0.162, 0.092, 0.097, 2.4),
    (1.08, 0.002, 0.150, 0.094, 0.086, 2.4),
    (1.17, 0.006, 0.155, 0.103, 0.088, 2.4),
    (1.26, 0.010, 0.166, 0.110, 0.094, 2.5),
    (1.33, 0.010, 0.172, 0.110, 0.100, 2.5),
    (1.39, 0.004, 0.176, 0.098, 0.100, 2.6),
    (1.43, -0.002, 0.160, 0.078, 0.090, 2.4),
    (1.465, -0.008, 0.128, 0.064, 0.075, 2.2),
    (1.495, -0.012, 0.078, 0.055, 0.062, 2.0),
    (1.512, -0.012, 0.062, 0.051, 0.056, 2.0),
]
TORSO_F = [
    (0.80, 0.000, 0.124, 0.068, 0.084, 2.2),
    (0.86, 0.000, 0.170, 0.084, 0.110, 2.3),
    (0.93, 0.000, 0.180, 0.088, 0.114, 2.4),
    (1.00, 0.000, 0.160, 0.086, 0.096, 2.4),
    (1.08, 0.002, 0.132, 0.084, 0.078, 2.3),
    (1.17, 0.006, 0.138, 0.090, 0.080, 2.3),
    (1.26, 0.010, 0.150, 0.098, 0.086, 2.4),
    (1.33, 0.010, 0.156, 0.098, 0.088, 2.4),
    (1.39, 0.004, 0.160, 0.090, 0.090, 2.5),
    (1.43, -0.002, 0.146, 0.072, 0.082, 2.4),
    (1.465, -0.008, 0.116, 0.060, 0.07, 2.2),
    (1.495, -0.012, 0.07, 0.05, 0.056, 2.0),
    (1.512, -0.012, 0.056, 0.046, 0.05, 2.0),
]


def sec_at(secs, z):
    for a, b in zip(secs, secs[1:]):
        if a[0] <= z <= b[0]:
            t = (z - a[0]) / (b[0] - a[0])
            return tuple(x + (y - x) * t for x, y in zip(a, b))
    return secs[0] if z < secs[0][0] else secs[-1]


def sec_range(secs, z0, z1):
    return [sec_at(secs, z0)] + [s for s in secs if z0 + 0.01 < s[0] < z1 - 0.01] + [sec_at(secs, z1)]


def sec_grow(secs, fn):
    """Alle maten + fn(z) (kleding over het lichaam)."""
    return [(z, cx, hw + fn(z), hf + fn(z), hb + fn(z), e) for z, cx, hw, hf, hb, e in secs]


def contour(s, a, grow=0.0):
    """Punt (x, y) op de superellips-doorsnede s onder hoek a."""
    z, cx, hw, hf, hb, e = s
    ca, sa = math.cos(a), math.sin(a)
    return (cx + (hf + grow if ca > 0 else hb + grow) * sgnpow(ca, 2 / e), (hw + grow) * sgnpow(sa, 2 / e))


def legs(tb, lk):
    th = 0.93 if lk.female else 1.0
    for s in (1, -1):
        thigh = [(0.0, 0.086 * s, 0.93), (0.012, 0.092 * s, 0.80), (0.02, 0.097 * s, 0.66),
                 (0.025, 0.100 * s, 0.54), (0.027, 0.102 * s, 0.49)]
        limb(tb, thigh, [0.095 * th, 0.088 * th, 0.077 * th, 0.062 * th, 0.053 * th], 'leg', segs=16)
        ell(tb, (0.03, 0.102 * s, 0.49), (0.05, 0.05, 0.055), 'leg', 14, 10)
        ell(tb, (0.068, 0.102 * s, 0.49), (0.02, 0.03, 0.032), 'leg', 10, 8)
        calf = [(0.025, 0.102 * s, 0.49), (0.012, 0.105 * s, 0.40), (0.004, 0.107 * s, 0.30),
                (-0.002, 0.109 * s, 0.18), (-0.004, 0.11 * s, 0.09), (-0.004, 0.11 * s, 0.05)]
        limb(tb, calf, [0.05 * th, 0.053 * th, 0.045 * th, 0.034, 0.031, 0.031], 'leg', segs=14)
        ell(tb, (-0.016, 0.106 * s, 0.375), (0.045 * th, 0.045 * th, 0.1), 'leg', 12, 10)
        bk = lk.bottom_kind if lk.top_kind != 'dress' else None
        if bk == 'shorts':
            limb(tb, [(0.0, 0.088 * s, 0.95), (0.012, 0.096 * s, 0.78), (0.022, 0.101 * s, 0.57)],
                 [0.108 * th, 0.101 * th, 0.089 * th], 'bottom', segs=18, fold=0.05, seed=s * 3.1)
        elif bk == 'bib':
            limb(tb, [(0.0, 0.088 * s, 0.95), (0.012, 0.093 * s, 0.78), (0.02, 0.098 * s, 0.62)],
                 [0.1, 0.092, 0.075], 'bottom', segs=18)
        elif bk == 'trousers':
            limb(tb, [(0.0, 0.088 * s, 0.95), (0.012, 0.094 * s, 0.78), (0.022, 0.1 * s, 0.62),
                      (0.028, 0.103 * s, 0.49), (0.012, 0.106 * s, 0.35), (0.0, 0.108 * s, 0.2),
                      (-0.004, 0.11 * s, 0.075)],
                 [0.108, 0.099, 0.086, 0.072, 0.068, 0.062, 0.059], 'bottom', segs=18, fold=0.06, seed=s * 2.3,
                 fold_f=22.0)


def shoes(tb, lk):
    up = [(-0.075, 0.025, 0.012, 0.06), (-0.064, 0.037, 0.012, 0.085), (-0.03, 0.043, 0.012, 0.096),
          (0.02, 0.046, 0.012, 0.09), (0.07, 0.049, 0.012, 0.074), (0.12, 0.05, 0.012, 0.06),
          (0.16, 0.046, 0.012, 0.05), (0.19, 0.036, 0.013, 0.042), (0.205, 0.02, 0.015, 0.034)]
    sole = [(-0.082, 0.03, 0.0, 0.024), (-0.071, 0.042, 0.0, 0.026), (0.0, 0.048, 0.0, 0.024),
            (0.08, 0.054, 0.0, 0.022), (0.15, 0.053, 0.0, 0.022), (0.19, 0.043, 0.0, 0.022),
            (0.213, 0.022, 0.002, 0.02)]
    for s in (1, -1):
        yaw = math.radians(7) * s
        f = Vector((math.cos(yaw), math.sin(yaw), 0))
        A = Vector((-0.005, 0.11 * s, 0.0))
        xloft(tb, A, f, up, 'shoe', segs=20, e=3.0)
        xloft(tb, A, f, sole, 'sole', segs=20, e=5.0)


def torso(tb, lk):
    T = TORSO_F if lk.female else TORSO_M
    tk = lk.top_kind
    top_z = T[-1][0]
    if tk == 'none':
        loft(tb, sec_range(T, 0.97, top_z), 'skin')
        loft(tb, sec_grow(sec_range(T, 0.80, 0.995), lambda z: 0.007), 'bottom')
        for y in (0.07, -0.07):
            ell(tb, (0.058, y, 1.31), (0.056, 0.074, 0.062), 'skin', 14, 10)
    elif tk == 'dress':
        loft(tb, sec_range(T, 0.80, 1.0), 'top')
        loft(tb, sec_grow(sec_range(T, 0.98, top_z), lambda z: 0.006), 'top', fold=0.015, seed=1.7)
        loft(tb, [(0.55, 0.0, 0.255, 0.155, 0.175, 2.0), (0.70, 0.0, 0.235, 0.138, 0.158, 2.1),
                  (0.86, 0.0, 0.208, 0.112, 0.136, 2.2), (0.95, 0.0, 0.196, 0.104, 0.128, 2.3),
                  (1.04, 0.0, 0.15, 0.095, 0.1, 2.3)], 'top', fold=0.05, fold_z=3.0, fold_a=4.0, seed=0.6)
    else:
        hem = top_waist(lk)
        loose = 0.004 if tk == 'jersey' else 0.013
        loft(tb, sec_grow(sec_range(T, hem, top_z), lambda z: loose - (loose - 0.005) * max(0, (z - 1.35) / 0.135)),
             'top', fold=0.018 if tk != 'jersey' else 0.006, seed=2.9)
        loft(tb, sec_grow(sec_range(T, 0.80, hem + 0.035), lambda z: loose - 0.009), 'bottom')
        cz = top_z - 0.012
        s = sec_at(T, cz)
        hz = 0.008 if tk == 'jersey' else 0.0
        loop_tube(tb, [(*contour(s, a, 0.006), cz + hz * (1 + math.cos(a)))
                       for a in [2 * math.pi * j / 32 for j in range(32)]],
                  0.009 if tk == 'jersey' else 0.007, 'collar', segs=6)
    if lk.bottom_kind == 'skirt':
        loft(tb, [(0.62, 0.0, 0.25, 0.15, 0.17, 2.0), (0.78, 0.0, 0.22, 0.13, 0.15, 2.1),
                  (0.92, 0.0, 0.185, 0.108, 0.128, 2.2), (1.03, 0.0, 0.15, 0.094, 0.094, 2.3)],
             'bottom', fold=0.05, fold_z=3.0, fold_a=5.0, seed=4.2)
    if lk.belly:
        ell(tb, (0.045, 0, 1.08), (0.118, 0.152, 0.165), 'top' if tk not in ('none',) else 'skin', 20, 14)
    if lk.female and tk != 'none':
        for y in (0.068, -0.068):
            ell(tb, (0.083, y, 1.285), (0.056, 0.064, 0.06), 'top', 14, 10)
    # schouderkoppen (overgang romp-arm) en hals
    k = 0.9 if lk.female else 1.0
    for y in (1, -1):
        g = 0.0 if tk == 'none' else (0.004 if tk in ('jersey', 'tank') else 0.01)
        ell(tb, (-0.012, 0.168 * y * k, 1.405), (0.058 + g, 0.05 + g, 0.052 + g), 'skin' if tk == 'none' else 'top',
            14, 10)
    nk = 0.94 if lk.female else 1.0
    limb(tb, [(-0.016, 0, 1.44), (-0.008, 0, 1.52), (0.0, 0, 1.6)], [0.061 * nk, 0.058 * nk, 0.056 * nk], 'skin',
         ry=[0.068 * nk, 0.062 * nk, 0.059 * nk], segs=14)
    if lk.backpack is not None:
        squad(tb, (-0.175, 0, 1.2), Matrix.Identity(3), (0.07, 0.14, 0.2), 'pack', e=3.2)
        squad(tb, (-0.225, 0, 1.13), Matrix.Identity(3), (0.035, 0.11, 0.1), 'pack', e=3.0)
        for s in (1, -1):
            limb(tb, [(-0.12, 0.1 * s, 1.36), (-0.03, 0.115 * s, 1.448), (0.07, 0.112 * s, 1.41),
                      (0.105, 0.115 * s, 1.3), (0.1, 0.13 * s, 1.18), (0.0, 0.168 * s, 1.08),
                      (-0.13, 0.12 * s, 1.03)], 0.005, 'strap', ry=0.021, ref=(0, 1, 0), segs=8)


def body_src(lk):
    tb = TB()
    legs(tb, lk)
    shoes(tb, lk)
    torso(tb, lk)
    return tb


# ------------------------------------------------------------------ hoofd

def jaw_drop(lk):
    return {'open': 0.01, 'shout': 0.022, 'smile': 0.0}[lk.mouth]


def mouth_geo(lk):
    """(midden-z, halve hoogte, halve breedte) van de mond, hoofd-lokaal."""
    d = jaw_drop(lk)
    return -0.06 - d / 2, (0.0025 if lk.mouth == 'smile' else 0.004 + d * 0.5), (0.024 if lk.mouth != 'shout' else 0.025)


def hair_thickness(lk):
    return 0.006 if lk.hat in ('cap', 'capback', 'bucket', 'sunhat', 'helmet', 'flatcap', 'bandana') else 0.012


def head_src(lk, HX):
    tb = TB()
    tb.push(HX)
    d = jaw_drop(lk)
    S = 'skin'
    ell(tb, (-0.012, 0, 0.025), (0.098, 0.077, 0.092), S, 24, 16)
    ell(tb, (0.03, 0, 0.035), (0.06, 0.068, 0.068), S, 18, 12)
    ell(tb, (0.036, 0, -0.03), (0.064, 0.066, 0.062), S, 18, 12)
    for s in (1, -1):
        ell(tb, (0.056, 0.046 * s, -0.004), (0.026, 0.027, 0.018), S, 12, 8)
        ell(tb, (-0.03, 0.054 * s, -0.07 - d * 0.4), (0.027, 0.025, 0.027), S, 12, 8)
        # oor: platte, naar achteren gekantelde schijf met lel
        R = Matrix.Rotation(math.radians(-14), 3, 'Y') @ Matrix.Rotation(math.radians(-8 * s), 3, 'Z')
        squad(tb, (-0.012, 0.078 * s, -0.004), R, (0.021, 0.009, 0.031), S, 2.3, 14, 10)
        ell(tb, (-0.002, 0.079 * s, -0.03), (0.009, 0.007, 0.01), S, 8, 6)
    ell(tb, (0.02, 0, -0.066 - d * 0.8), (0.062, 0.06, 0.05), S, 18, 12)
    ell(tb, (0.07, 0, -0.097 - d), (0.024, 0.027, 0.022), S, 12, 8)
    # wenkbrauwboog
    limb(tb, [(0.074, -0.056, 0.034), (0.088, -0.03, 0.04), (0.093, 0, 0.036), (0.088, 0.03, 0.04),
              (0.074, 0.056, 0.034)], 0.012, S, segs=10)
    # neus
    limb(tb, [(0.091, 0, 0.024), (0.104, 0, 0.0), (0.116, 0, -0.022)], [0.0075, 0.009, 0.011], S,
         ry=[0.0085, 0.0095, 0.012], ref=(0, 1, 0), segs=10)
    ell(tb, (0.114, 0, -0.027), (0.013, 0.0135, 0.012), S, 12, 8)
    for s in (1, -1):
        ell(tb, (0.103, 0.0145 * s, -0.032), (0.011, 0.009, 0.009), S, 10, 6)
    # lippen
    ell(tb, (0.092, 0, -0.051), (0.012, 0.026, 0.009), S, 14, 8)
    ell(tb, (0.087, 0, -0.068 - d), (0.01, 0.022, 0.008), S, 14, 8)
    ell(tb, (0.088, 0, -0.04), (0.014, 0.018, 0.012), S, 12, 8)
    # nekstomp (zit in de hals van de romp)
    limb(tb, [(-0.018, 0, -0.05), (-0.02, 0, -0.12), (-0.02, 0, -0.17)], 0.052, S, ry=0.057, segs=12)
    # haar
    hk = lk.hair_kind
    if lk.hat == 'wig':
        ell(tb, (-0.02, 0, 0.045), (0.128, 0.122, 0.118), 'wig', 28, 18, amp=0.14, freq=5.0, seed=5)
    elif hk in ('short', 'long') and lk.hat != 'devil':
        th = hair_thickness(lk)
        ell(tb, (-0.022, 0, 0.034), (0.098 + th, 0.077 + th, 0.092 + th), 'hair', 26, 16,
            amp=0.05 if th > 0.01 else 0.02, freq=7.0, seed=2)
        if hk == 'long':
            ell(tb, (-0.065, 0, -0.04), (0.055, 0.086, 0.13), 'hair', 18, 14, amp=0.05, freq=6.0, seed=4)
            ell(tb, (-0.095, 0, -0.14), (0.03, 0.07, 0.06), 'hair', 14, 10, amp=0.08, freq=6.0, seed=9)
            for s in (1, -1):
                ell(tb, (-0.005, 0.072 * s, -0.035), (0.04, 0.02, 0.085), 'hair', 12, 10, amp=0.06, freq=6.0,
                    seed=3 + s)
    if lk.beard is not None:
        ell(tb, (0.035, 0, -0.08 - d * 0.7), (0.072, 0.067, 0.052), 'beard', 20, 14, amp=0.06, freq=6.0, seed=7)
        limb(tb, [(0.094, -0.03, -0.054), (0.104, -0.012, -0.046), (0.106, 0, -0.045), (0.104, 0.012, -0.046),
                  (0.094, 0.03, -0.054)], 0.0075, 'beard', ry=0.006, segs=8)
        if lk.hat == 'devil':
            ell(tb, (0.07, 0, -0.14 - d), (0.035, 0.04, 0.055), 'beard', 14, 10, amp=0.08, freq=5.0, seed=8)
    tb.pop()
    return tb


def carve_head(bm, lk, HX):
    """Oogkassen en (open) mond uithollen in de dichte remesh."""
    inv = HX.inverted()
    lin3 = HX.to_3x3()
    back = (lin3 @ Vector((-1, 0, 0)))
    mz, mh, mw = mouth_geo(lk)
    depth = {'open': 0.016, 'shout': 0.022, 'smile': 0.003}[lk.mouth]
    for v in bm.verts:
        q = inv @ v.co
        if q.x < 0.04:
            continue
        dsp = 0.0
        for s in (1, -1):
            r2 = ((q.y - 0.032 * s) / 0.021) ** 2 + ((q.z - 0.012) / 0.015) ** 2
            if r2 < 1:
                dsp += 0.0075 * (1 - r2) ** 2
        r2 = (q.y / mw) ** 2 + ((q.z - mz) / mh) ** 2
        if r2 < 1 and q.x > 0.07:
            dsp += depth * (1 - r2) ** 0.6
        if dsp:
            v.co += back * dsp


def skin_color(lk, p, ctx):
    q = ctx['hinv'] @ p
    c = lk.skin
    if q.z > -0.2 and abs(q.y) < 0.12 and -0.15 < q.x < 0.2 and p.z > 1.3:
        mz, mh, mw = mouth_geo(lk)
        if lk.mouth != 'smile':
            r2 = (q.y / mw) ** 2 + ((q.z - mz) / mh) ** 2
            if r2 < 0.8 and q.x > 0.06:
                return 0x4a1c1a
        r2 = (q.y / (mw + 0.004)) ** 2 + ((q.z - mz) / (mh + 0.011)) ** 2
        if r2 < 1 and q.x > 0.075:
            return mix_hex(c, 0xa04a46, 0.38)
        # wangen, neus en oren iets roder
        for s in (1, -1):
            if (q.x - 0.07) ** 2 + (q.y - 0.045 * s) ** 2 + (q.z + 0.025) ** 2 < 0.03 ** 2:
                c = mix_hex(c, 0xc0605a, 0.1)
            if abs(q.y) > 0.07 and q.x < 0.01 and -0.05 < q.z < 0.04:
                c = mix_hex(c, 0xc0605a, 0.1)
        if q.x > 0.1 and q.z < 0.0:
            c = mix_hex(c, 0xc0605a, 0.08)
        if lk.stubble and q.z < -0.035 and q.x > -0.035 and not (q.z > -0.075 and abs(q.y) < 0.03 and q.x > 0.09):
            c = mix_hex(c, shade(lk.hair, 0.8), 0.28)
    return c


def mix_hex(a, b, t):
    ca = [((a >> s) & 255) for s in (16, 8, 0)]
    cb = [((b >> s) & 255) for s in (16, 8, 0)]
    r, g, bb = (int(x + (y - x) * t) for x, y in zip(ca, cb))
    return (r << 16) | (g << 8) | bb


def head_raw(lk, HX, bvh, lod):
    """Ogen, wenkbrauwen, tanden, bril en hoofddeksel (losse geometrie)."""
    tb = TB()
    inv = HX.inverted()
    lin3 = HX.to_3x3()
    back = (lin3 @ Vector((-1, 0, 0))).normalized()

    def hit(y, z, x0=0.3):
        h = bvh.ray_cast(HX @ Vector((x0, y, z)), back, 1.0)
        return None if h[0] is None else (inv @ h[0]).x

    hi = lod == 'hi'
    tb.push(HX)
    gaze = Vector((1, 0, 0.04)).normalized()
    for s in (1, -1):
        xs = hit(0.032 * s, 0.012)
        if xs is None:
            continue
        if lk.shades and not hi:
            continue
        c = Vector((xs - 0.0055, 0.032 * s, 0.012))
        if hi:
            cap_front(tb, c, gaze, 0.0115, 'eye', 8, 2, 78)
            disc(tb, c + gaze * 0.0113, gaze, 0.0052, 'iris', 7)
            disc(tb, c + gaze * 0.0119, gaze, 0.0022, 'pupil', 6)
            xb = hit(0.032 * s, 0.033)
            if xb is not None:
                pts = [(hit(y * s, z) or xb, y * s, z) for y, z in ((0.014, 0.03), (0.03, 0.036), (0.048, 0.031))]
                pts = [(x + 0.0015, y, z) for x, y, z in pts]
                limb(tb, pts, 0.0028, 'brow', ry=0.0042, ref=(0, 0, 1), segs=4, step=0.012)
        else:
            disc(tb, c + gaze * 0.0115, gaze, 0.0085, 'eye', 6)
            disc(tb, c + gaze * 0.0118, gaze, 0.0045, 'iris', 5)
    mz, mh, mw = mouth_geo(lk)
    if hi and lk.mouth in ('open', 'shout'):
        xm = hit(0.0, mz + mh * 0.6)
        if xm is not None:
            zt = mz + mh * 0.55
            limb(tb, [(xm - 0.004, -0.016, zt), (xm + 0.001, 0, zt), (xm - 0.004, 0.016, zt)],
                 0.0025, 'teeth', ry=min(0.0045, mh * 0.45), ref=(0, 0, 1), segs=4, step=0.01)
    if lk.shades:
        ys = [-0.07, -0.056, -0.04, -0.022, 0.0, 0.022, 0.04, 0.056, 0.07]
        pts = []
        for y in ys:
            xa = hit(y, 0.03)
            xb = hit(y, -0.005)
            if xa is None and xb is None:
                continue
            x = max(v for v in (xa, xb) if v is not None) + 0.007
            pts.append((x, y, 0.014 + 0.004 * (abs(y) > 0.05)))
        if len(pts) >= 3:
            limb(tb, pts, 0.0025, 'lens', ry=0.016, ref=(0, 0, 1), segs=4, step=0.012 if hi else 0.025)
            if hi:
                for p in (pts[0], pts[-1]):
                    sgn = 1 if p[1] > 0 else -1
                    limb(tb, [p, (p[0] - 0.05, 0.079 * sgn, 0.016), (-0.035, 0.08 * sgn, 0.012)], 0.0028, 'frame',
                         segs=4, step=0.04)
    build_hat(tb, lk, hi)
    tb.pop()
    return tb


def cap_dome(tb, c, r, tag, tilt=-20.0, deg=90.0, segs=16, rings=6):
    """Gedeeltelijke ellipsoïde (petkapje, helm, kap) vanaf de top tot `deg` graden."""
    prof = []
    for i in range(rings + 1):
        a = math.radians(deg) * i / rings
        prof.append((math.sin(a), math.cos(a)))
    prof = prof[::-1]
    # binnenkant (iets kleiner) zodat het kapje dikte heeft en van onder dicht is
    inner = [(x * 0.94, y * 0.94 - 0.002 / r[2]) for x, y in prof[::-1][::max(1, rings // 2)]]
    if inner[-1][0] < prof[0][0] * 0.9:
        inner.append((prof[0][0] * 0.94, prof[0][1] * 0.94 - 0.002 / r[2]))
    full = [(x, y * r[2]) for x, y in prof] + [(x, y * r[2]) for x, y in inner]
    full.append(full[0])
    tb.push(Matrix.Translation(Vector(c)) @ Matrix.Rotation(math.radians(tilt), 4, 'Y'))
    lathe(tb, full, tag, 'mat', segs, True, close=False, sx=r[0], sy=r[1])
    tb.pop()


def rim_point(c, r, tilt, deg, ang):
    """Punt op de rand van cap_dome onder hoek ang (0 = voorkant)."""
    a = math.radians(deg)
    p = Vector((r[0] * math.sin(a) * math.cos(ang), r[1] * math.sin(a) * math.sin(ang), r[2] * math.cos(a)))
    return Vector(c) + Matrix.Rotation(math.radians(tilt), 3, 'Y') @ p


def visor(tb, c, r, tilt, deg, length, width_ang, tag, rev=False, droop=10.0, n=10):
    """Klep langs de voorrand van een pet: band van rim-punten naar buiten."""
    base = math.pi if rev else 0.0
    pts_in, pts_out = [], []
    for i in range(n + 1):
        ang = base - width_ang + 2 * width_ang * i / n
        p = rim_point(c, r, tilt, deg, ang)
        outw = Vector((math.cos(ang), math.sin(ang), 0))
        k = math.cos((i / n - 0.5) * math.pi) ** 0.7
        q = p + outw * (length * k) + Vector((0, 0, -math.tan(math.radians(droop)) * length * k))
        pts_in.append(p - outw * 0.004)
        pts_out.append(q)
    P = [[a, b] for a, b in zip(pts_in, pts_out)]
    slab(tb, P, 0.006, lambda i, j: tag)


def build_hat(tb, lk, hi):
    h, c, c2 = lk.hat, lk.hat_c, lk.hat_c2
    segs = 16 if hi else 10
    rings = 5 if hi else 3
    if h in ('cap', 'capback'):
        cc, r, tilt, deg = (-0.012, 0, 0.032), (0.106, 0.088, 0.098), -10, 84
        if not hi:
            r = (0.11, 0.092, 0.101)
        cap_dome(tb, cc, r, 'hat' if c2 is None else (lambda p: 'hat2' if p.z > 1.765 else 'hat'),
                 tilt, deg, segs, rings)
        # knoopje bovenop
        sphere(tb, rim_point(cc, r, tilt, 0, 0) + Vector((0, 0, 0.003)), 0.008, 'hat2' if c2 else 'hat', 'mat', 6, 3)
        visor(tb, cc, r, tilt, deg, 0.085, 0.95, 'hat2' if c2 is not None else 'hat', rev=(h == 'capback'),
              n=10 if hi else 5)
    elif h == 'bucket':
        # emmerhoedje met geblokt patroon: ringen en segmenten vallen op de ruitjes
        n_seg = 20 if hi else 10
        prof = [(0.0, 0.152), (0.07, 0.15), (0.092, 0.143), (0.1, 0.115), (0.104, 0.09), (0.107, 0.065),
                (0.11, 0.04), (0.13, 0.022), (0.15, 0.006), (0.17, -0.008), (0.17, -0.016), (0.15, -0.002),
                (0.128, 0.012), (0.106, 0.025), (0.0, 0.025)]
        prof = [prof[i] for i in ((0, 2, 3, 4, 6, 7, 8, 9, 10, 11, 13, 14) if hi else (0, 2, 4, 7, 9, 10, 11, 14))]
        prof = prof[::-1]
        cx = -0.012
        R = []
        for r, z in prof:
            if r < 1e-6:
                R.append([tb.v((cx, 0, z))])
            else:
                R.append([tb.v((cx + r * 1.1 * math.cos(2 * math.pi * j / n_seg), r * math.sin(2 * math.pi * j / n_seg), z))
                          for j in range(n_seg)])
        step = 1

        def chk(i, j):
            return 'hat' if ((j // step) + i) % 2 == 0 else 'hat2'
        for i, (A, B) in enumerate(zip(R, R[1:])):
            for j in range(n_seg):
                if len(A) == 1:
                    tb.face_out([A[0], B[(j + 1) % n_seg], B[j]], chk(i, j), Vector((cx, 0, 0.06)))
                elif len(B) == 1:
                    tb.face_out([A[j], A[(j + 1) % n_seg], B[0]], chk(i, j), Vector((cx, 0, 0.06)))
                else:
                    tb.face([A[j], A[(j + 1) % n_seg], B[(j + 1) % n_seg], B[j]], chk(i, j), 'mat', True)
    elif h == 'sunhat':
        lathe(tb, [(0.0, 0.03), (0.103, 0.03), (0.26, -0.006), (0.26, 0.004), (0.104, 0.05), (0.09, 0.15), (0.0, 0.155)],
              lambda p: 'hat2' if 1.69 < p.z < 1.725 and math.hypot(p.x - HEAD_C.x + 0.012, p.y) < 0.12 else 'hat',
              'mat', 24 if hi else 12, True, center=(-0.012, 0, 0), sx=1.08)
    elif h == 'helmet':
        def hcol(p):
            q = p - HEAD_C
            if q.z > 0.07 and abs(abs(q.y) - 0.045) < 0.012 and q.x > -0.1:
                return '#18191d:mat'
            return 'hat' if c2 is None or q.z > 0.035 else 'hat2'
        cap_dome(tb, (-0.02, 0, 0.032), (0.15, 0.112, 0.112), hcol, -14, 86, 20 if hi else 10, 7 if hi else 3)
    elif h == 'flatcap':
        cc, r, tilt, deg = (-0.012, 0, 0.055), (0.122, 0.1, 0.07), 8, 84
        cap_dome(tb, cc, r, 'hat', tilt, deg, segs, rings)
        visor(tb, cc, r, tilt, deg, 0.05, 0.85, 'hat2' if c2 else 'hat', droop=20, n=8 if hi else 4)
    elif h == 'devil':
        cap_dome(tb, (-0.014, 0, 0.022), (0.112, 0.093, 0.106), 'hat', -18, 112, segs, rings + 1)
        for s in (1, -1):
            limb(tb, [(0.02, 0.05 * s, 0.1), (0.03, 0.085 * s, 0.155), (0.06, 0.095 * s, 0.215)],
                 [0.026, 0.016, 0.003], 'horn', segs=7 if hi else 5, step=0.025 if hi else 0.05)
    elif h == 'bandana':
        def bcol(p):
            if c2 is not None and int((p.x + p.y + p.z) / 0.03) % 2 == 0:
                return 'hat2'
            return 'hat'
        cap_dome(tb, (-0.016, 0, 0.03), (0.105, 0.087, 0.098), bcol, -22, 96, segs, rings)
        ell(tb, (-0.115, 0, 0.0), (0.026, 0.03, 0.026), 'hat', 8, 6)
        for s in (1, -1):
            limb(tb, [(-0.12, 0.01 * s, -0.005), (-0.14, 0.02 * s, -0.05), (-0.135, 0.03 * s, -0.09)],
                 [0.012, 0.01, 0.006], 'hat', ry=[0.02, 0.018, 0.012], segs=6 if hi else 4, step=0.02)


# ------------------------------------------------------------------ banaan

BANANA_PTS = [(0.0, 0, 0.52), (0.0, 0, 0.8), (-0.01, 0, 1.1), (0.0, 0, 1.4), (-0.025, 0, 1.65), (0.0, 0, 1.88),
              (0.07, 0, 2.02), (0.14, 0, 2.08)]
BANANA_W = [0.18, 0.235, 0.25, 0.24, 0.135, 0.105, 0.055, 0.026]
BANANA_D = [0.17, 0.215, 0.23, 0.22, 0.155, 0.11, 0.06, 0.028]
OPEN_C = (1.645, 0.07, 0.104)  # z, halve breedte, halve hoogte van de gezichtsopening


def banana_src():
    tb = TB()
    limb(tb, BANANA_PTS, BANANA_W, 'banana', ry=BANANA_D, segs=20, step=0.02, lobes=5, lobe_amp=0.035)
    limb(tb, [(0.13, 0, 2.075), (0.17, 0, 2.1), (0.2, 0, 2.1)], 0.02, 'stem', segs=8)
    ell(tb, (0.0, 0, 0.52), (0.12, 0.13, 0.03), 'stem', 12, 6)
    return tb


def in_opening(p, n, grow=1.0):
    z0, hw, hh = OPEN_C
    return ((p.y / (hw * grow)) ** 2 + ((p.z - z0) / (hh * grow)) ** 2) < 1 and p.x > 0.0 and n.x > 0.15


# ------------------------------------------------------------------ armen en rekwisieten

class Arm:
    """Arm-houding in lichaamscoördinaten. elbow (hint) en wrist zijn absolute
    punten; hand = 'open' | 'relax' | 'fist' | 'grip'. palm, grip (greep-as)
    en hdir (vingerrichting) in arm-termen: y > 0 = naar buiten."""

    def __init__(self, elbow, wrist, wave=0.25, prop=None, free=False, hand='open', palm=(0, -1, 0), grip=None,
                 hdir=None):
        self.elbow = Vector(elbow)
        self.wrist = Vector(wrist)
        self.wave = wave
        self.prop = prop
        self.free = free
        self.hand = hand
        self.palm = palm
        self.grip = grip
        self.hdir = hdir


POSES = {
    'juich': lambda: (Arm((0.03, 0.34, 1.67), (0.07, 0.42, 1.93), 0.32, free=True, hand='open', palm=(0.8, -0.6, 0)),
                      Arm((0.03, -0.34, 1.67), (0.07, -0.42, 1.93), 0.32, free=True, hand='open', palm=(0.8, -0.6, 0))),
    'vuisten': lambda: (Arm((0.04, 0.43, 1.47), (0.07, 0.36, 1.74), 0.22, free=True, hand='fist', palm=(-0.3, -1, 0)),
                        Arm((0.04, -0.43, 1.47), (0.07, -0.36, 1.74), 0.22, free=True, hand='fist', palm=(-0.3, -1, 0))),
    'zwaai': lambda: (Arm((0.04, 0.36, 1.66), (0.1, 0.42, 1.94), 0.45, free=True, hand='open', palm=(1, 0, 0)),
                      Arm((0.0, -0.275, 1.15), (0.05, -0.3, 0.89), 0.04, hand='relax')),
    'klap': lambda: (Arm((0.12, 0.27, 1.17), (0.31, 0.06, 1.3), 0.12, hand='open', palm=(0, -1, 0),
                         hdir=(0.75, -0.3, 0.6)),
                     Arm((0.12, -0.27, 1.17), (0.31, -0.06, 1.3), 0.12, hand='open', palm=(0, -1, 0),
                         hdir=(0.75, -0.3, 0.6))),
    'telefoon': lambda: (Arm((0.2, 0.3, 1.32), (0.4, 0.08, 1.58), 0.03, prop='phone', hand='grip', grip=(0, 0, 1),
                             hdir=(0.3, -1, 0.15)),
                         Arm((0.0, -0.275, 1.15), (0.05, -0.3, 0.89), 0.03, hand='relax')),
    'schreeuw': lambda: (Arm((0.17, 0.3, 1.38), (0.12, 0.105, 1.54), 0.05, hand='open', palm=(-0.2, -1, 0),
                             hdir=(0.85, -0.35, 0.3)),
                         Arm((0.17, -0.3, 1.38), (0.12, -0.105, 1.54), 0.05, hand='open', palm=(-0.2, -1, 0),
                             hdir=(0.85, -0.35, 0.3))),
    'heupen': lambda: (Arm((-0.07, 0.34, 1.17), (0.02, 0.2, 1.0), 0.02, hand='relax', palm=(0, -1, 0),
                           hdir=(0.45, -0.1, -1)),
                       Arm((-0.07, -0.34, 1.17), (0.02, -0.2, 1.0), 0.02, hand='relax', palm=(0, -1, 0),
                           hdir=(0.45, -0.1, -1))),
    'bord': lambda: (Arm((0.1, 0.36, 1.62), (0.16, 0.24, 1.88), 0.0, hand='open', palm=(1, -0.3, 0), hdir=(0.1, -0.2, 1)),
                     Arm((0.1, -0.36, 1.62), (0.16, -0.24, 1.88), 0.0, hand='open', palm=(1, -0.3, 0),
                         hdir=(0.1, -0.2, 1))),
}


def flag_pose(flag, other='juich'):
    """Vlag in de linkerhand hoog in de lucht; de andere arm volgens `other`."""
    left = Arm((0.05, 0.36, 1.66), (0.09, 0.4, 1.93), 0.38, prop=('flag', flag), hand='grip', grip=(0.0, 0.05, 1))
    right = POSES[other]()[1]
    return left, right


def ik(S, W, pole, L1=L_UP, L2=L_FORE):
    """Twee-botten-IK: elleboog bij gegeven schouder en pols, aan de kant van pole."""
    d = W - S
    D = d.length
    D2 = min(max(D, abs(L1 - L2) + 0.03), L1 + L2 - 0.004)
    if abs(D2 - D) > 1e-6:
        W = S + d.normalized() * D2
        d = W - S
        D = D2
    dn = d.normalized()
    a = (L1 * L1 - L2 * L2 + D * D) / (2 * D)
    h = math.sqrt(max(L1 * L1 - a * a, 0))
    pp = pole - S
    pv = pp - dn * pp.dot(dn)
    if pv.length < 1e-6:
        pv = perp(dn)
    return S + dn * a + pv.normalized() * h, W


def hand_frame(arm, side, E, W):
    a = sv(arm.hdir, side).normalized() if arm.hdir else (W - E).normalized()
    if arm.grip is not None:
        g = sv(arm.grip, side)
        t = (g - a * a.dot(g)).normalized()
        n = (a.cross(t) * side).normalized()
    else:
        n0 = sv(arm.palm, side)
        n = (n0 - a * a.dot(n0)).normalized()
        t = (n.cross(a) * side).normalized()
    return a, t, n


FINGERS = [(0.025, 0.074), (0.0085, 0.082), (-0.0085, 0.078), (-0.025, 0.062)]


def build_hand(tb, W, a, t, n, kind, k=1.0):
    """Hand vanaf de pols W: x langs de vingers (a), y naar de duim (t), z uit
    de handpalm (n). Geeft het middelpunt van de greep terug."""
    def P(x, y, z):
        return W + (a * x + t * y + n * z) * k
    M = Matrix((a, t, n)).transposed()
    tag = 'hand'
    squad(tb, P(0.047, 0.0, -0.002), M, (0.046 * k, 0.041 * k, 0.0155 * k), tag, e=2.6, segs=14, rings=10)
    squad(tb, P(0.03, 0.022, 0.006), M, (0.03 * k, 0.018 * k, 0.013 * k), tag, segs=10, rings=8)
    squad(tb, P(0.004, 0.0, 0.0), M, (0.02 * k, 0.029 * k, 0.017 * k), tag, segs=10, rings=8)
    if kind in ('open', 'relax'):
        curl = 0.2 if kind == 'open' else 0.95
        spread = 0.12 if kind == 'open' else 0.03
        for off, L in FINGERS:
            ang = off / 0.025 * spread
            d = a * math.cos(ang) + t * math.sin(ang)
            p = P(0.088, off, 0.0)
            seg = [p]
            for f in (0.35, 0.75, 1.05):
                th = curl * f
                p = p + (d * math.cos(th) + n * math.sin(th)) * (L / 3 * k)
                seg.append(p)
            limb(tb, seg, [0.0098 * k, 0.0091 * k, 0.0084 * k, 0.0076 * k], tag, segs=8, step=0.008, ends=True)
        if kind == 'open':
            th = [P(0.012, 0.026, 0.004), P(0.038, 0.05, 0.012), P(0.062, 0.067, 0.016), P(0.082, 0.076, 0.016)]
        else:
            th = [P(0.012, 0.026, 0.006), P(0.038, 0.046, 0.018), P(0.058, 0.05, 0.03), P(0.074, 0.044, 0.04)]
        limb(tb, th, [0.0135 * k, 0.0118 * k, 0.0102 * k, 0.0092 * k], tag, segs=8, step=0.008, ends=True)
        return P(0.1, 0.0, 0.02)
    for off, L in FINGERS:
        b = P(0.088, off, 0.0)
        pts = [b, b + a * (0.028 * k), b + (a * 0.042 + n * 0.02) * k, b + (a * 0.028 + n * 0.038) * k,
               b + (a * 0.008 + n * 0.036) * k]
        limb(tb, pts, 0.0102 * k, tag, segs=8, step=0.007, ends=True)
    if kind == 'fist':
        squad(tb, P(0.102, 0.0, 0.02), M, (0.02 * k, 0.036 * k, 0.018 * k), tag, segs=10, rings=8)
    th = [P(0.02, 0.03, 0.008), P(0.046, 0.044, 0.026), P(0.07, 0.03, 0.04), P(0.086, 0.012, 0.042)]
    limb(tb, th, [0.0135 * k, 0.012 * k, 0.0105 * k, 0.0095 * k], tag, segs=8, step=0.008, ends=True)
    return P(0.104, 0.0, 0.021)


def sleeve_kind(lk, sleeve):
    if lk.top_kind in ('none', 'tank', 'dress') or sleeve <= 0:
        return None
    return 'long' if lk.top_kind == 'long' else 'short'


def arm_src(lk, arm, side, sleeve, E, W):
    tb = TB()
    S = SHOULDER.copy()
    S.y *= side
    k = 0.9 if lk.female else (1.08 if lk.belly else 1.0)
    d1 = (E - S).normalized()
    d2 = (W - E).normalized()
    a, t, n = hand_frame(arm, side, E, W)
    sk = 'skin'
    ell_along(tb, S + d1 * 0.025 + Vector((0, 0.008 * side, 0.004)), d1, 0.075, 0.053 * k, 0.05 * k, sk, 16, 10)
    limb(tb, [S, S + (E - S) * 0.35, S + (E - S) * 0.7, E], [0.05 * k, 0.046 * k, 0.04 * k, 0.036 * k], sk, segs=14)
    sphere(tb, E, 0.037 * k, sk, 'mat', 12, 8)
    limb(tb, [E, E + (W - E) * 0.28, E + (W - E) * 0.65, W], [0.039 * k, 0.041 * k, 0.032 * k, 0.027 * k], sk,
         ry=[0.037 * k, 0.036 * k, 0.027 * k, 0.019 * k], ref=n, segs=14)
    sk_kind = sleeve_kind(lk, sleeve)
    if sk_kind == 'short':
        ell_along(tb, S + d1 * 0.025 + Vector((0, 0.008 * side, 0.006)), d1, 0.085, 0.064 * k, 0.062 * k, 'sleeve', 16, 10)
        limb(tb, [S - d1 * 0.02, S + (E - S) * (sleeve * 0.5), S + (E - S) * sleeve], [0.064 * k, 0.062 * k, 0.059 * k],
             'sleeve', segs=16, fold=0.05, seed=side * 1.7)
    elif sk_kind == 'long':
        ell_along(tb, S + d1 * 0.025 + Vector((0, 0.008 * side, 0.006)), d1, 0.085, 0.064 * k, 0.062 * k, 'sleeve', 16, 10)
        limb(tb, [S - d1 * 0.02, S + (E - S) * 0.5, E, E + (W - E) * 0.5, W - d2 * 0.008],
             [0.063 * k, 0.057 * k, 0.05 * k, 0.046 * k, 0.037 * k], 'sleeve', segs=16, fold=0.06, seed=side * 2.1)
    gc = build_hand(tb, W, a, t, n, arm.hand, 0.95 if lk.female else 1.0)
    return tb, gc, (a, t, n)


def arm_raw(lk, arm, side, gc, frame, lod, W):
    tb = TB()
    hi = lod == 'hi'
    a, t, n = frame
    prop = arm.prop
    if lk.watch and side == 1 and prop is None:
        limb(tb, [W - a * 0.03 + t * 0.0, W - a * 0.018], 0.03, '#202226:gloss', ry=0.023, ref=n, segs=8 if hi else 5)
    if prop is None:
        return tb
    if prop == 'phone':
        # rechtop langs de greep-as, scherm naar de toeschouwer (-X), lens naar de weg
        z_ax = t
        y_ax = z_ax.cross(Vector((1, 0, 0))).normalized()
        x_ax = y_ax.cross(z_ax).normalized()
        M = Matrix((x_ax, y_ax, z_ax)).transposed()
        c = gc + z_ax * 0.035 + x_ax * 0.012
        rs = (12, 6) if hi else (8, 4)
        squad(tb, c, M, (0.0045, 0.037, 0.075), '#1d1f25:gloss', 6.0, *rs)
        squad(tb, c + x_ax * 0.003, M, (0.0035, 0.034, 0.072), '#2c4f86:mat', 6.0, *rs)
        if hi:
            disc(tb, c + x_ax * 0.0068 + z_ax * 0.055 + y_ax * 0.02, x_ax, 0.006, '#0d0e10:gloss', 8)
    elif prop[0] == 'flag':
        kind = prop[1]
        g = sv((0.0, 0.05, 1), side).normalized()
        base = gc - g * 0.3
        top = gc + g * 1.22
        limb(tb, [base, top], 0.0115, '#c9ccd2:metal', segs=8 if hi else 5, step=0.5)
        sphere(tb, top, 0.02, '#c8a038:metal', 'metal', 8 if hi else 5, 5 if hi else 3)
        cloth(tb, top - Vector((0, 0, 0.03)), 0.82, 0.55, kind, side, hi)
    elif prop == 'trident':
        gdir = Vector((0.18, 0.05 * side, 1.05 + 0.35)).normalized()
        base = gc - gdir * 0.4
        top = gc + gdir * 1.05
        limb(tb, [base, top], 0.016, 'trident', segs=8 if hi else 5, step=0.5)
        across = Vector((0, 1, 0))
        limb(tb, [top - across * 0.12, top + across * 0.12], 0.016, 'trident_y', segs=8 if hi else 5, step=0.5)
        for tt in (-0.12, 0.0, 0.12):
            p0 = top + across * tt
            limb(tb, [p0 - gdir * 0.01, p0 + gdir * 0.27], [0.016, 0.003], 'trident_y', segs=7 if hi else 4,
                 step=0.1 if hi else 0.3)
    elif prop == 'banana':
        p = gc
        pts = [p + Vector((0.0, -0.05, -0.07)), p, p + Vector((0.03, 0.04, 0.09)), p + Vector((0.07, 0.06, 0.16))]
        limb(tb, pts, [0.015, 0.025, 0.023, 0.008], '#e9c93a:mat', segs=10 if hi else 6, step=0.02, lobes=5,
             lobe_amp=0.06)
        sphere(tb, pts[0] + Vector((0.0, -0.005, -0.008)), 0.011, '#4a3a20:mat', 'mat', 6, 3)
    return tb


def cloth(tb, origin, w, h, kind, side, hi):
    """Wapperend doek met dikte vanaf de stok (origin = bovenhoek aan de stok)."""
    # hoog detail: de kleur komt per texel uit de textuur (label flag_<soort> +
    # UV-laag), het raster hoeft alleen de plooien te volgen; laag detail:
    # kleur per cel
    nu, nv = (14, 8) if hi else (8, 5)
    bu, bvv = FLAG_BREAKS.get(kind, ([], []))
    def lines(n, br):
        gap = 0.5 / n
        uni = [i / n for i in range(n + 1) if i in (0, n) or all(abs(i / n - b) > gap for b in br)]
        return sorted(set(uni + list(br)))
    U = lines(nu, bu)
    V = lines(nv, bvv)
    ox, oy, oz = origin
    P = []
    for u in U:
        row = []
        for v in V:
            x = ox + 0.05 * math.sin(u * math.pi * 1.6 + 0.4) * u ** 0.7 + 0.012 * math.sin(v * math.pi * 2 + u * 5)
            y = oy + side * u * w
            z = oz - h + v * h - 0.04 * u * u
            row.append(Vector((x, y, z)))
        P.append(row)

    def col(i, j):
        return '#%06x:mat' % flag_color(kind, (U[i] + U[i + 1]) / 2, (V[j] + V[j + 1]) / 2)
    if hi:
        slab(tb, P, 0.004, lambda i, j: 'flag_' + kind, uvs=(U, V))
    else:
        slab(tb, P, 0.004, col)


def devil_cape(tb, hi):
    rows = [(1.46, 0.19, -0.115), (1.2, 0.27, -0.185), (0.9, 0.32, -0.225), (0.55, 0.36, -0.265)]
    n = 8 if hi else 4
    P = []
    for i in range(n + 1):
        t = -1 + 2 * i / n
        P.append([Vector((x - 0.06 * (1 - t * t) + 0.012 * math.sin(z * 9 + t * 3), t * w, z)) for z, w, x in rows])
    slab(tb, P, 0.01, lambda i, j: 'cape')


def polka_dots_body(tb, bvh, bm, lk, hi):
    lay = bm.faces.layers.int['tag']
    top = TAG_ID.get('top')
    bm.faces.ensure_lookup_table()
    per = 11 if hi else 8
    segs = 8 if hi else 4
    r = 0.019 if hi else 0.024
    zs = [0.97 + i * 0.07 for i in range(7)]
    for i, z in enumerate(zs):
        for j in range(per):
            a = 2 * math.pi * (j + 0.5 * (i % 2)) / per
            d = Vector((math.cos(a), math.sin(a), 0))
            h = bvh.ray_cast(Vector((0, 0, z)) + d * 0.5, -d, 0.6)
            if h[0] is None or bm.faces[h[2]][lay] != top:
                continue
            disc(tb, h[0] + h[1] * 0.0022, h[1], r, 'dot', segs)


def polka_dots_arm(tb, bvh, bm, S, E, hi):
    lay = bm.faces.layers.int['tag']
    sl = TAG_ID.get('sleeve')
    bm.faces.ensure_lookup_table()
    d1 = (E - S).normalized()
    u = perp(d1)
    w = d1.cross(u)
    for i, f in enumerate((0.05, 0.11)):
        c = S + (E - S) * (f / 0.29)
        for j in range(5 if hi else 3):
            a = 2 * math.pi * (j + 0.5 * i) / (5 if hi else 3)
            dd = u * math.cos(a) + w * math.sin(a)
            h = bvh.ray_cast(c + dd * 0.3, -dd, 0.35)
            if h[0] is None or bm.faces[h[2]][lay] != sl:
                continue
            disc(tb, h[0] + h[1] * 0.0022, h[1], 0.019 if hi else 0.024, 'dot', 8 if hi else 4)


# ------------------------------------------------------------------ kleur en AO

def _dirs(k=20):
    out = []
    ga = math.pi * (3 - math.sqrt(5))
    for i in range(k):
        z = math.sqrt(1 - (i + 0.5) / k)  # cosinus-gewogen
        r = math.sqrt(max(0, 1 - z * z))
        out.append((r * math.cos(i * ga), r * math.sin(i * ga), z))
    return out


DIRS = _dirs(28)


def bake_ao(parts, maxd=0.2, near=None):
    """Ambient occlusion per vertex over alle delen samen (laag 'ao')."""
    verts, polys = [], []
    off = 0
    for bm in parts:
        bm.verts.index_update()
        verts.extend(v.co.copy() for v in bm.verts)
        polys.extend([off + v.index for v in f.verts] for f in bm.faces)
        off += len(bm.verts)
    tree = BVHTree.FromPolygons(verts, polys)
    for bm in parts:
        lay = bm.verts.layers.float.get('ao') or bm.verts.layers.float.new('ao')
        bm.normal_update()
        for v in bm.verts:
            n = v.normal
            if n.length < 0.5:
                v[lay] = 1.0
                continue
            u = perp(n)
            w = n.cross(u)
            o = v.co + n * 0.003
            md = maxd if near is None or (v.co - near[0]).length > near[1] else near[2]
            occ = 0.0
            for dx, dy, dz in DIRS:
                h = tree.ray_cast(o, u * dx + w * dy + n * dz, md)
                if h[0] is not None:
                    occ += 1.0 - h[3] / md
            occ /= len(DIRS)
            ao = 1.0 - 0.9 * occ
            ao *= 0.8 + 0.2 * min(1.0, max(0.0, v.co.z / 0.3))
            v[lay] = max(0.3, ao)
        # twee keer middelen met de buren: geen strepen over grote driehoeken
        for _ in range(2):
            new = {}
            for v in bm.verts:
                nb = [e.other_vert(v)[lay] for e in v.link_edges]
                new[v] = v[lay] * 0.5 + (sum(nb) / len(nb)) * 0.5 if nb else v[lay]
            for v, a in new.items():
                v[lay] = a


def color_of(name, p, lk, ctx):
    if name[0] == '#':
        return int(name[1:7], 16)
    if name == 'skin':
        return skin_color(lk, p, ctx)
    if name == 'hand':
        return lk.hand if lk.hand is not None else lk.skin
    if name == 'top':
        c = top_color(lk, p)
        return c if c == lk.skin else fabric(c)
    if name == 'sleeve':
        return fabric(lk.top)
    if name == 'collar':
        if lk.top_kind == 'jersey':
            return fabric(lk.top2 or shade(lk.top, 0.6))
        return fabric(shade(lk.top, 0.9))
    if name == 'bottom':
        return fabric(lk.bottom)
    if name == 'leg':
        if lk.socks is not None and p.z < 0.16 and lk.bottom_kind != 'trousers':
            return fabric(lk.socks)
        return fabric(lk.legs) if lk.legs is not None else lk.skin
    if name == 'shoe':
        return fabric(lk.shoes)
    if name == 'sole':
        return lk.sole
    if name == 'hair':
        return lk.hair
    if name == 'beard':
        return lk.beard
    if name == 'brow':
        return lk.brow
    if name == 'eye':
        return 0xe9e4da
    if name == 'iris':
        return lk.iris
    if name == 'pupil':
        return 0x0b0b0c
    if name == 'teeth':
        return 0xe4dccb
    if name in ('hat', 'wig'):
        return fabric(lk.hat_c)
    if name == 'hat2':
        return fabric(lk.hat_c2 if lk.hat_c2 is not None else lk.hat_c)
    if name == 'horn':
        return 0xc81818
    if name == 'lens':
        return 0x15171c
    if name == 'frame':
        return lk.frame
    if name == 'pack':
        return fabric(lk.backpack)
    if name == 'strap':
        return fabric(shade(lk.backpack, 0.6))
    if name == 'banana':
        return 0xe9c83a
    if name == 'banana_rim':
        return 0xcfa928
    if name == 'banana_in':
        return 0x9a7a1c
    if name == 'stem':
        return 0x4e3b22
    if name == 'cape':
        return 0x161618
    if name == 'dot':
        return fabric(0xd8131b)
    if name.startswith('flag_'):
        return 0xf4f4f2  # de echte kleur komt per texel uit de textuur (texel_rgb)
    if name == 'trident':
        return 0xc8261a
    if name == 'trident_y':
        return 0xe6b81c
    return 0xff00ff


def variation(name, co):
    if name in ('skin', 'hand'):
        return 1.0 + 0.045 * noise.noise(co * 14.0) + 0.02 * noise.noise(co * 45.0)
    if name in ('hair', 'beard', 'wig', 'brow'):
        return 1.0 + 0.14 * noise.noise(Vector((co.x * 30, co.y * 30, co.z * 90)))
    if name[0] == '#' or name in ('eye', 'iris', 'pupil', 'teeth', 'lens', 'frame'):
        return 1.0
    return 1.0 + 0.05 * noise.noise(co * 7.0) + 0.025 * noise.noise(co * 31.0)


# ------------------------------------------------------------------ texturen
#
# Hoog detail: elk deel (romp, arm) krijgt een uitgevouwen UV-kaart en een
# eigen afbeelding. Per texel wordt de kleur uitgerekend op het punt op het
# lichaam waar die texel ligt: zo zijn patroonranden, lippen, haarlokken,
# naden en vlaggen scherp, los van de grootte van de driehoeken. De
# vertexkleur draagt alleen nog de ambient occlusion (spel: textuur × AO).

TEX = {'body': 768, 'arm': 256, 'flag': 448}
CONST_TAGS = {'eye', 'iris', 'pupil', 'teeth', 'lens', 'frame', 'sole', 'horn', 'banana_in', 'stem', 'cape',
              'trident', 'trident_y', 'dot'}
CLOTH_TAGS = {'top', 'sleeve', 'collar', 'bottom', 'hat', 'hat2', 'pack', 'strap', 'wig'}


def _rgb(c):
    return ((c >> 16) & 255) / 255, ((c >> 8) & 255) / 255, (c & 255) / 255


def emblem(lk, seed, p):
    """Opdruk op de borst van een effen shirt: 0 = geen, anders dekking 0..1."""
    if lk.pattern is not None or lk.top_kind not in ('tee', 'long') or p.x < 0.03:
        return 0.0
    kind = seed % 3
    if kind == 0:  # ring
        r = math.hypot(p.y, p.z - 1.275)
        return 1.0 if 0.034 < r < 0.047 or r < 0.014 else 0.0
    if kind == 1:  # drie regels 'tekst'
        for z, w in ((1.305, 0.085), (1.278, 0.06), (1.251, 0.074)):
            if abs(p.z - z) < 0.0075 and abs(p.y) < w and int((p.y + 1) * 62) % 5 != 0:
                return 1.0
    return 0.0


def texel_rgb(nm, p, lk, ctx, uv, seed):
    """Kleur (sRGB 0..1) van label nm op lichaamspunt p; uv = vlag-UV of None."""
    if nm.startswith('flag_'):
        c = _rgb(flag_color(nm[5:], uv[0], uv[1]))
        k = 1.0 + 0.05 * noise.noise(p * 9.0) - 0.05 * abs(math.sin(uv[0] * 9.0 + uv[1] * 2.0)) ** 6
        return c[0] * k, c[1] * k, c[2] * k
    c = _rgb(color_of(nm, p, lk, ctx))
    k = 1.0
    if nm in ('skin', 'hand') or (nm in ('leg', 'top') and color_of(nm, p, lk, ctx) == lk.skin):
        k = 1.0 + 0.045 * noise.noise(p * 14.0) + 0.02 * noise.noise(p * 45.0) + 0.014 * noise.noise(p * 170.0)
    elif nm in ('hair', 'beard', 'brow'):
        k = 1.0 + 0.16 * noise.noise(Vector((p.x * 30, p.y * 30, p.z * 90))) \
            + 0.1 * noise.noise(Vector((p.x * 110, p.y * 110, p.z * 300)))
    elif nm in CLOTH_TAGS or nm in ('leg', 'shoe'):
        # stof: zachte plooien, fijne draad
        k = 1.0 + 0.05 * noise.noise(p * 7.0) + 0.03 * noise.noise(p * 31.0) \
            + 0.012 * math.sin(p.z * 2100.0) + 0.012 * math.sin((p.x + p.y) * 1500.0)
        ang = math.atan2(p.y, p.x)
        if nm == 'top':
            e = emblem(lk, seed, p)
            if e > 0:
                dark = (c[0] + c[1] + c[2]) > 1.6
                d = (0.12, 0.13, 0.16) if dark else (0.93, 0.92, 0.88)
                c = tuple(c[i] + (d[i] - c[i]) * 0.85 * e for i in range(3))
            # zijnaden en zoom
            if abs(abs(ang) - math.pi / 2) < 0.022 and p.z < 1.36:
                k *= 0.9
            w = top_waist(lk)
            if 0 < p.z - w < 0.012:
                k *= 0.88
        elif nm == 'bottom':
            w = top_waist(lk)
            if abs(abs(ang) - math.pi / 2) < 0.025:
                k *= 0.84  # zijnaad
            if p.z > w - 0.035:
                k *= 0.86 if p.z > w - 0.03 else 0.7  # tailleband met stiksel
            if p.x > 0.02 and abs(p.y) < 0.004 and p.z > w - 0.13:
                k *= 0.8  # gulp
            if p.x < -0.02 and lk.bottom_kind in ('shorts', 'trousers'):
                # achterzakken: omtrek
                for sgn in (1, -1):
                    y, z = p.y * sgn - 0.085, p.z - (w - 0.115)
                    if abs(y) < 0.048 and abs(z) < 0.05 and (abs(abs(y) - 0.044) < 0.004 or abs(abs(z) - 0.046) < 0.004):
                        k *= 0.8
            elif p.x > 0.0 and lk.bottom_kind in ('shorts', 'trousers'):
                # steekzakken: schuine lijn vanaf de tailleband
                for sgn in (1, -1):
                    y = p.y * sgn
                    if 0.06 < y < 0.14 and abs((p.z - (w - 0.04)) + (0.14 - y) * 0.9) < 0.004:
                        k *= 0.8
        elif nm == 'shoe':
            if p.x > 0.06 and abs(math.sin(p.x * 260.0)) > 0.86 and abs(abs(p.y) - 0.09) < 0.022 and p.z > 0.05:
                k *= 0.62  # veters
    return min(1.0, c[0] * k), min(1.0, c[1] * k), min(1.0, c[2] * k)


def bake_texture(me, tags, lk, ctx, size, seed):
    """Rastert alle driehoeken in UV-ruimte en kleurt elke texel (texel_rgb)."""
    import numpy as np
    img = np.zeros((size, size, 3), np.float32)
    cov = np.zeros((size, size), bool)
    uvd = me.uv_layers['UVMap'].data
    fl = me.uv_layers.get('fuv')
    fud = fl.data if fl is not None else None
    me.calc_loop_triangles()
    V = me.vertices
    sc = ctx['scale']
    const = {}
    for lt in me.loop_triangles:
        nm = tags[lt.polygon_index]
        la, lb, lc = lt.loops
        ax, ay = uvd[la].uv[0] * size, uvd[la].uv[1] * size
        bx, by = uvd[lb].uv[0] * size, uvd[lb].uv[1] * size
        cx, cy = uvd[lc].uv[0] * size, uvd[lc].uv[1] * size
        den = (by - cy) * (ax - cx) + (cx - bx) * (ay - cy)
        if abs(den) < 1e-9:
            continue
        pa, pb, pc = (V[i].co / sc for i in lt.vertices)
        fa = fb = fc = None
        if fud is not None and nm.startswith('flag_'):
            fa, fb, fc = fud[la].uv, fud[lb].uv, fud[lc].uv
        fixed = None
        if nm[0] == '#' or nm in CONST_TAGS:
            fixed = const.get(nm)
            if fixed is None:
                fixed = const[nm] = _rgb(color_of(nm, pa, lk, ctx))
        x0, x1 = max(0, int(min(ax, bx, cx) - 1)), min(size - 1, int(max(ax, bx, cx) + 1))
        y0, y1 = max(0, int(min(ay, by, cy) - 1)), min(size - 1, int(max(ay, by, cy) + 1))
        for y in range(y0, y1 + 1):
            py = y + 0.5
            row, crow = img[y], cov[y]
            for x in range(x0, x1 + 1):
                px = x + 0.5
                wa = ((by - cy) * (px - cx) + (cx - bx) * (py - cy)) / den
                wb = ((cy - ay) * (px - cx) + (ax - cx) * (py - cy)) / den
                wc = 1.0 - wa - wb
                m = min(wa, wb, wc)
                # net buiten de driehoek: alleen als die texel nog leeg is (randen)
                if m < -0.35 or (m < 0 and crow[x]):
                    continue
                if fixed is not None:
                    row[x] = fixed
                else:
                    wa2, wb2 = min(1.0, max(0.0, wa)), min(1.0, max(0.0, wb))
                    wc2 = max(0.0, 1.0 - wa2 - wb2)
                    p = pa * wa2 + pb * wb2 + pc * wc2
                    uv = None if fa is None else (fa[0] * wa2 + fb[0] * wb2 + fc[0] * wc2,
                                                  fa[1] * wa2 + fb[1] * wb2 + fc[1] * wc2)
                    row[x] = texel_rgb(nm, p, lk, ctx, uv, seed)
                if m >= 0:
                    crow[x] = True
    # rand rond de eilanden opvullen (mipmaps en JPEG lekken anders zwart)
    filled = img.any(axis=2) | cov
    for _ in range(8):
        acc = np.zeros_like(img)
        cnt = np.zeros((size, size), np.float32)
        for dy, dx in ((0, 1), (0, -1), (1, 0), (-1, 0), (1, 1), (1, -1), (-1, 1), (-1, -1)):
            sm = np.roll(filled, (dy, dx), (0, 1))
            acc += np.roll(img, (dy, dx), (0, 1)) * sm[..., None]
            cnt += sm
        new = (~filled) & (cnt > 0)
        img[new] = acc[new] / cnt[new][:, None]
        filled |= new
    im = bpy.data.images.new(me.name + '_tex', size, size, alpha=False)
    rgba = np.ones((size, size, 4), np.float32)
    rgba[..., :3] = img
    im.pixels.foreach_set(rgba.ravel())
    im.pack()
    return im


def unwrap(me):
    """Smart UV Project in een nieuwe laag 'UVMap' (headless)."""
    o = bpy.data.objects.new('uvtmp', me)
    bpy.context.scene.collection.objects.link(o)
    bpy.context.view_layer.update()
    for ob in bpy.context.view_layer.objects:
        ob.select_set(False)
    o.select_set(True)
    bpy.context.view_layer.objects.active = o
    me.uv_layers.active = me.uv_layers.new(name='UVMap')
    bpy.ops.object.mode_set(mode='EDIT')
    bpy.ops.mesh.select_all(action='SELECT')
    bpy.ops.uv.smart_project(angle_limit=math.radians(66), island_margin=0.008)
    bpy.ops.object.mode_set(mode='OBJECT')
    bpy.data.objects.remove(o)


def tex_mat(name, kd, img):
    rough, metal, _ = KINDS[kd]
    m = bpy.data.materials.new(f'{name}_{kd}')
    m.use_nodes = True
    nt = m.node_tree
    b = next(n for n in nt.nodes if n.type == 'BSDF_PRINCIPLED')
    t = nt.nodes.new('ShaderNodeTexImage')
    t.image = img
    nt.links.new(t.outputs['Color'], b.inputs['Base Color'])
    b.inputs['Roughness'].default_value = rough
    b.inputs['Metallic'].default_value = metal
    m.use_backface_culling = True
    return m


def make_mesh(name, bm, lk, ctx, tex=None):
    """bmesh (labels + AO) → mesh met vertexkleur 'Col' en gedeelde materialen.
    tex = 'body' | 'arm': met UV's en een eigen kleurtextuur (zie hierboven);
    de vertexkleur is dan alleen de AO."""
    tl = bm.faces.layers.int['tag']
    al = bm.verts.layers.float.get('ao')
    cl = bm.loops.layers.float_color.new('Col')
    kinds = []
    cache = {}
    vcache = {}
    tags = []
    for f in bm.faces:
        nm = TAGS[f[tl]]
        tags.append(nm)
        kd = tag_kind(nm)
        if kd not in kinds:
            kinds.append(kd)
        f.material_index = kinds.index(kd)
        if tex:
            for lp in f.loops:
                ao = lp.vert[al] if al is not None else 1.0
                lp[cl] = (ao, ao, ao, 1.0)
            continue
        cen = f.calc_center_median()
        key = None if nm in ('skin', 'top', 'leg', 'hat', 'hat2') else nm
        if key is not None and key in cache:
            base = cache[key]
        else:
            base = lin(color_of(nm, cen / ctx['scale'], lk, ctx))
            if key is not None:
                cache[key] = base
        for lp in f.loops:
            ao = lp.vert[al] if al is not None else 1.0
            var = variation(nm, lp.vert.co / ctx['scale'])
            b = base
            if nm == 'skin':
                b = vcache.get(lp.vert)
                if b is None:
                    b = vcache[lp.vert] = lin(color_of(nm, lp.vert.co / ctx['scale'], lk, ctx))
            lp[cl] = (b[0] * ao * var, b[1] * ao * var, b[2] * ao * var, 1.0)
    bm.faces.layers.int.remove(tl)
    if al is not None:
        bm.verts.layers.float.remove(al)
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    if tex:
        size = TEX['flag'] if (tex == 'arm' and me.uv_layers.get('fuv') is not None) else TEX[tex]
        unwrap(me)
        img = bake_texture(me, tags, lk, ctx, size, sum(map(ord, name.split('_Arm')[0])))
        if me.uv_layers.get('fuv') is not None:
            me.uv_layers.remove(me.uv_layers['fuv'])
        for kd in kinds:
            me.materials.append(tex_mat(name, kd, img))
    else:
        if me.uv_layers.get('fuv') is not None:
            me.uv_layers.remove(me.uv_layers['fuv'])
        for kd in kinds:
            m = kind_mat(kd)
            m.use_backface_culling = True  # zoals in het spel (FrontSide)
            me.materials.append(m)
    me.color_attributes.active_color = me.color_attributes['Col']
    me.color_attributes.default_color_name = 'Col'
    return me


# ------------------------------------------------------------------ toeschouwer

class Person:
    def __init__(self, name, lk, arms, sleeve, scale, extra):
        self.name, self.lk, self.arms, self.sleeve, self.scale, self.extra = name, lk, arms, sleeve, scale, extra
        self.kid = extra is not None and 'kid' in extra
        self.banana = extra is not None and 'banana' in extra
        self.polka = extra is not None and 'polka' in extra
        self.devil = extra == 'devil'
        KH = (Matrix.Translation(NECK) @ Matrix.Scale(1.22, 4) @ Matrix.Translation(-NECK)) if self.kid else Matrix.Identity(4)
        self.HX = KH @ Matrix.Translation(HEAD_C)
        self.EW = {}
        for side, arm in ((1, arms[0]), (-1, arms[1])):
            S = SHOULDER.copy()
            S.y *= side
            self.EW[side] = ik(S, arm.wrist, arm.elbow)

    def dense(self):
        lk = self.lk
        t0 = time.time()
        self.src, self.hd = {}, {}
        tb = body_src(lk)
        self.src['body'] = Src(tb)
        self.hd['body'] = remesh(tb.bm, 0.006, 4, 0.5)
        tb = head_src(lk, self.HX)
        self.src['head'] = Src(tb)
        hb = remesh(tb.bm, 0.0035, 4, 0.5)
        carve_head(hb, lk, self.HX)
        self.hd['head'] = hb
        self.head_bvh = BVHTree.FromBMesh(hb)
        self.gc, self.frames = {}, {}
        for side, arm in ((1, self.arms[0]), (-1, self.arms[1])):
            E, W = self.EW[side]
            tb, gc, fr = arm_src(lk, arm, side, self.sleeve, E, W)
            self.src[side] = Src(tb)
            self.hd[side] = remesh(tb.bm, 0.004, 2, 0.5)
            self.gc[side], self.frames[side] = gc, fr
        if self.banana:
            tb = banana_src()
            self.src['banana'] = Src(tb)
            self.hd['banana'] = remesh(tb.bm, 0.007, 2, 0.5)
            # wat in het pak verborgen zit telt niet mee voor het budget
            bvh = BVHTree.FromBMesh(self.hd['banana'])
            for key in ('body', 'head'):
                bm = self.hd[key]
                bm.normal_update()
                kill = []
                for f in bm.faces:
                    c = f.calc_center_median()
                    if c.z < 0.5 or (key == 'head' and in_opening(c, f.normal, 1.25)):
                        continue
                    h = bvh.find_nearest(c)
                    if h[0] is not None and (c - h[0]).dot(h[1]) < -0.006:
                        kill.append(f)
                bmesh.ops.delete(bm, geom=kill, context='FACES')
            # gezichtsopening al in de dichte mesh: rafelrand blijft binnen de rand-ring
            ban = self.hd['banana']
            ban.normal_update()
            self.ban_bvh = bvh
            kill = [f for f in ban.faces if in_opening(f.calc_center_median(), f.normal)]
            bmesh.ops.delete(ban, geom=kill, context='FACES')
        print('  dicht', self.name, {k: tris(v) for k, v in self.hd.items()}, '%.1fs' % (time.time() - t0))

    def lod(self, lod, f=1.0):
        """Bouwt romp + armen voor detailniveau lod; f = budgetfactor."""
        lk = self.lk
        hi = lod == 'hi'
        B = BUDGET[lod] * f
        # losse onderdelen per arm
        raws = {side: arm_raw(lk, arm, side, self.gc[side], self.frames[side], lod, self.EW[side][1])
                for side, arm in ((1, self.arms[0]), (-1, self.arms[1]))}
        hraw = head_raw(lk, self.HX, self.head_bvh, lod)
        raw_t = sum(tris(r.bm) for r in raws.values()) + tris(hraw.bm)
        body_raw_est = (0 if not self.polka else (620 if hi else 150)) + (0 if not self.devil else (130 if hi else 40))
        if self.banana:
            body_raw_est += 260 if hi else 90
        rest = max(B - raw_t - body_raw_est, 500 if hi else 380)
        share = {'body': 0.44, 'head': 0.28, 'arm': 0.14} if hi else {'body': 0.5, 'head': 0.22, 'arm': 0.14}
        if self.banana:
            share = {'body': 0.18, 'head': 0.16, 'arm': 0.14, 'banana': 0.38}
        band = 0.03 if hi else 0.05

        def fit(key, target, post, sym=False, weight=None):
            dm = decimate(self.hd[key], target, sym, weight)
            post(dm)
            got = tris(dm)
            if got > 1.03 * target:
                dm.free()
                dm = decimate(self.hd[key], max(int(target * target / got), 60), sym, weight)
                post(dm)
            return dm

        hinv = self.HX.inverted()

        def w_head(co):
            q = hinv @ co
            return 0.5 if (q.x > 0.03 and q.z < 0.07) else 1.0

        def post_body(dm):
            self.src['body'].transfer(dm)
            body_edges(dm, lk, band)
            pattern_cuts(dm, lk)
        out = {}
        dec = {}
        dec['body'] = fit('body', int(rest * share['body']), post_body, True)
        dec['head'] = fit('head', int(rest * share['head']), self.src['head'].transfer, True, w_head)
        for side in (1, -1):
            def post_arm(dm, side=side):
                self.src[side].transfer(dm)
                self.arm_edges(dm, side, band)
            W = self.EW[side][1]
            dec[side] = fit(side, int(rest * share['arm']), post_arm,
                            weight=lambda co, W=W: 0.6 if (co - W).length < 0.13 else 1.0)
        body = bmesh.new()
        body.faces.layers.int.new('tag')
        if self.banana:
            ban = decimate(self.hd['banana'], int(rest * share['banana']))
            self.src['banana'].transfer(ban)
            self.banana_cut(ban, dec, body, hi)
        append(body, dec['body'])
        append(body, dec['head'])
        append(body, hraw.bm)
        if self.polka:
            tbd = TB()
            polka_dots_body(tbd, BVHTree.FromBMesh(dec['body']), dec['body'], lk, hi)
            append(body, tbd.bm)
            for side in (1, -1):
                S = SHOULDER.copy()
                S.y *= side
                polka_dots_arm(raws[side], BVHTree.FromBMesh(dec[side]), dec[side], S, self.EW[side][0], hi)
        if self.devil:
            tbc = TB()
            devil_cape(tbc, hi)
            append(body, tbc.bm)
        arms = {}
        for side in (1, -1):
            a = bmesh.new()
            a.faces.layers.int.new('tag')
            append(a, dec[side])
            append(a, raws[side].bm)
            arms[side] = a
        # schaal (kinderen) en AO over het geheel
        sc = Matrix.Scale(self.scale, 4)
        for bm in [body, arms[1], arms[-1]]:
            bmesh.ops.transform(bm, matrix=sc, verts=bm.verts[:])
        hc = (self.HX @ Vector((0.03, 0, -0.01))) * self.scale
        bake_ao([body, arms[1], arms[-1]], near=(hc, 0.13 * self.scale, 0.07 * self.scale))
        out['body'], out['L'], out['R'] = body, arms[1], arms[-1]
        out['tris'] = tris(body) + tris(arms[1]) + tris(arms[-1])
        if DEBUG:
            print('   ', self.name, lod, 'rest', int(rest), 'raw', raw_t, {k: tris(v) for k, v in dec.items()},
                  'body', tris(body), 'arms', tris(arms[1]), tris(arms[-1]))
        for bm in dec.values():
            bm.free()
        return out

    def arm_edges(self, bm, side, band):
        sk = sleeve_kind(self.lk, self.sleeve)
        S = SHOULDER.copy()
        S.y *= side
        E, W = self.EW[side]
        if sk == 'short':
            d1 = (E - S).normalized()
            clean_edge(bm, S + (E - S) * self.sleeve, -d1, 'sleeve', 'skin', band * 1.6)
        elif sk == 'long':
            d2 = (W - E).normalized()
            clean_edge(bm, W - d2 * 0.008, -d2, 'sleeve', 'hand', band * 0.6)
            clean_edge(bm, W - d2 * 0.008, -d2, 'sleeve', 'skin', band * 0.6)

    def banana_cut(self, ban, dec, body, hi):
        """Gezichtsopening in de banaan; wat binnen het pak valt verdwijnt."""
        bvh = BVHTree.FromBMesh(ban)
        ban.normal_update()

        def inside(p):
            h = bvh.find_nearest(p)
            return h[0] is not None and (p - h[0]).dot(h[1]) < 0
        for key in ('body', 'head'):
            bm = dec[key]
            bm.normal_update()
            kill = []
            for f in bm.faces:
                c = f.calc_center_median()
                if c.z < 0.5:
                    continue
                if key == 'head' and in_opening(c, f.normal, 1.15):
                    continue
                if all(inside(v.co + f.normal * 0.004) for v in f.verts):
                    kill.append(f)
            bmesh.ops.delete(bm, geom=kill, context='FACES')
        # rand van de opening en een binnenvoering (alleen van binnen zichtbaar)
        z0, hw, hh = OPEN_C
        pts = []
        n = 20 if hi else 10
        for i in range(n):
            a = 2 * math.pi * i / n
            y, z = hw * math.cos(a), z0 + hh * math.sin(a)
            h = self.ban_bvh.ray_cast(Vector((0.5, y, z)), Vector((-1, 0, 0)), 1.0)
            x = h[0].x if h[0] is not None else 0.1
            pts.append((x, y, z))
        append(body, ban)
        tb = TB()
        loop_tube(tb, pts, 0.009, 'banana_rim', segs=6 if hi else 4, ry=0.006)
        append(body, tb.bm)
        lin_tb = TB()
        idx = [3, 4, 5]
        limb(lin_tb, [BANANA_PTS[i] for i in idx], [BANANA_W[i] - 0.014 for i in idx], 'banana_in',
             ry=[BANANA_D[i] - 0.014 for i in idx], segs=14 if hi else 8, step=0.05, caps=False)
        bmesh.ops.reverse_faces(lin_tb.bm, faces=lin_tb.bm.faces[:])
        append(body, lin_tb.bm)

    def ctx(self):
        return {'hinv': self.HX.inverted(), 'scale': self.scale}

    def to_objects(self, coll, data, tex=False):
        lk = self.lk
        ctx = self.ctx()
        root = bpy.data.objects.new(self.name, make_mesh(self.name, data['body'], lk, ctx, 'body' if tex else None))
        coll.objects.link(root)
        root['kid'] = self.kid
        if self.extra == 'sign':
            mid = (self.EW[1][1] + self.EW[-1][1]) / 2 + Vector((0.03, 0, 0.17))
            root['sign'] = game(mid * self.scale)
        for side, suffix in ((1, 'ArmL'), (-1, 'ArmR')):
            Sh = SHOULDER.copy()
            Sh.y *= side
            me = make_mesh(f'{self.name}_{suffix}', data['L' if side == 1 else 'R'], lk, ctx, 'arm' if tex else None)
            me.transform(Matrix.Translation(-Sh * self.scale))
            o = bpy.data.objects.new(f'{self.name}_{suffix}', me)
            coll.objects.link(o)
            o.parent = root
            o.location = Sh * self.scale
            arm = self.arms[0 if side == 1 else 1]
            o['wave'] = arm.wave
            o['hand'] = game((self.EW[side][1] - Sh) * self.scale)
            o['free'] = bool(arm.free)
        return root


# ------------------------------------------------------------------ varianten

def variants():
    """(naam, Look, (armL, armR), mouwlengte, schaal, extra) — de cast van het publiek."""
    V = []
    V.append(('S01_vlag_baskisch', Look(skin=0xcf9468, top=0x2a5fae, top_kind='tank', bottom=0x55595f, hat='cap',
                                        hat_c=0xc42222, shades=True, stubble=True, hair=0x2a1d12),
              flag_pose('basque', 'zwaai'), 0.0, 1.0, None))
    V.append(('S02_bloot_bucket', Look(skin=0xe2a17a, top_kind='none', bottom=0x5a4232, hat='bucket', hat_c=0xc8202a,
                                       hat_c2=0xf2f0ea, hair=0x2a1d12, mouth='shout', socks=None, shoes=0x3a3d44,
                                       stubble=True),
              POSES['vuisten'](), 0.0, 1.02, None))
    V.append(('S03_duivel', Look(skin=0xeab896, top=0x161618, top2=0xc81a1a, pattern='devil', top_kind='long',
                                 bottom=0xc81a1a, bottom_kind='tights', legs=0xc81a1a, socks=None,
                                 shoes=0x2a1d14, hat='devil', hat_c=0xc81a1a, beard=0xeeebe4, mouth='shout',
                                 hand=0x161618, hair=0xd8d4cc, brow=0xd0ccc4, iris=0x4a6a86),
              (Arm((0.15, 0.33, 1.55), (0.3, 0.38, 1.8), 0.3, prop='trident', hand='grip', grip=(0.15, 0.05, 1)),
               Arm((0.12, -0.36, 1.2), (0.3, -0.33, 1.3), 0.1, hand='fist', palm=(-0.2, -1, 0.3))), 1.0, 1.0, 'devil'))
    V.append(('S04_banaan', Look(skin=0xeab896, top_kind='none', bottom=0x17181c, socks=0x17181c, shoes=0x17181c,
                                 hair_kind='none', mouth='smile', brow=0x6a4a2a),
              (Arm((0.12, 0.36, 1.45), (0.2, 0.4, 1.7), 0.35, prop='banana', hand='grip', grip=(0.2, 0.3, 1)),
               Arm((0.03, -0.33, 1.15), (0.1, -0.34, 0.9), 0.08, hand='relax')), 0.0, 1.0, 'banana'))
    V.append(('S05_bolletjes', Look(skin=0xeec3a3, top=0xf6f6f2, pattern='polka', bottom=0x2b3a55, hat='cap',
                                    hat_c=0xf4f4f2, hat_c2=0xd0131b, hair=0x6b4a26, iris=0x4a6a86),
              POSES['juich'](), 0.45, 1.0, 'polka'))
    V.append(('S06_gele_pet_foto', Look(skin=0xeac0a0, top=0xf0f0ec, bottom=0xc2ad84, hat='cap', hat_c=0xf2cf10,
                                        hair=0xb8b4ac, belly=True, mouth='smile', socks=0xf0f0ec, shoes=0x6b5a48,
                                        watch=True),
              POSES['telefoon'](), 0.45, 1.0, None))
    V.append(('S07_wielertoerist', Look(skin=0xd49e72, top=0x1d6fd1, top2=0xf4f4f2, pattern='side', top_kind='jersey',
                                        bottom=0x17181c, bottom_kind='bib', hat='helmet', hat_c=0xf4f4f2,
                                        hat_c2=0x1d6fd1, shades=True, frame=0xf0f0f0, socks=0xf4f4f2, shoes=0xf2f2f0,
                                        mouth='smile'),
              POSES['klap'](), 0.42, 1.0, None))
    V.append(('S08_oranje', Look(skin=0xeec3a3, top=0xf27a10, bottom=0xf27a10, hat='wig', hat_c=0xf2780e,
                                 mouth='shout', shades=True, socks=0xf27a10, shoes=0xf2f2f0, frame=0xf27a10),
              flag_pose('nl', 'juich'), 0.45, 1.0, None))
    V.append(('S09_zonnehoed', Look(skin=0xf0c8aa, top=0x5fa6cc, top2=0xf4f4f2, top_kind='dress', female=True,
                                    hat='sunhat', hat_c=0xe2d1a4, hat_c2=0x1f3c6e, hair=0xc29030, hair_kind='long',
                                    socks=None, shoes=0xb88458, mouth='smile', iris=0x4f6f52),
              POSES['telefoon'](), 0.0, 0.95, None))
    V.append(('S10_opa_pet', Look(skin=0xeac0a0, top=0xdfe6ee, top2=0x5f7ea6, pattern='vstripes', top_kind='tee',
                                  bottom=0x6e665a, bottom_kind='trousers', hat='flatcap', hat_c=0x6a5f52,
                                  hair=0xd2d0ca, belly=True, mouth='smile', shoes=0x3a2a1e, watch=True,
                                  iris=0x5a7088),
              POSES['heupen'](), 0.5, 0.98, None))
    V.append(('S11_kind_geel', Look(skin=0xd9a47c, top=0xf4cf10, bottom=0x2b3a55, hat='cap', hat_c=0xf4cf10,
                                    hair=0x2f2013, shoes=0xd8453a), POSES['juich'](), 0.45, 0.68, 'kid'))
    V.append(('S12_belg', Look(skin=0xeac0a0, top=0xc82027, top2=0xf2cc10, pattern='band', bottom=0x17181c,
                               hat='cap', hat_c=0x141414, hat_c2=0xc82027, shades=True, mouth='shout', stubble=True),
              flag_pose('be', 'vuisten'), 0.45, 1.03, None))
    V.append(('S13_bretoen', Look(skin=0xeec3a3, top=0x23262d, bottom=0x6b7c8f, hat='bandana', hat_c=0x111111,
                                  hat_c2=0xf2f2f0, beard=0x5a3a22, hair=0x5a3a22),
              flag_pose('breton', 'juich'), 0.45, 1.0, None))
    V.append(('S14_bord', Look(skin=0x8a5636, top=0x3a9a58, female=True, bottom=0x2b3a55, bottom_kind='shorts',
                               hair=0x151210, hair_kind='long', mouth='open', iris=0x2a1a10),
              POSES['bord'](), 0.4, 0.96, 'sign'))
    V.append(('S15_schreeuwer', Look(skin=0xd9a47c, top=0xf4f4f2, top2=0xc8131b, pattern='hstripes',
                                     top_kind='jersey', bottom=0x17181c, hat='capback', hat_c=0x1d6fd1,
                                     shades=True, mouth='shout', stubble=True),
              POSES['schreeuw'](), 0.42, 1.0, None))
    V.append(('S16_kind_bolletjes', Look(skin=0xf0c8aa, top=0xf6f6f2, pattern='polka', bottom=0xc8131b,
                                         hair=0xc29030, hair_kind='long', female=True, shoes=0xf2f2f0, iris=0x4a6a86),
              POSES['zwaai'](), 0.45, 0.62, 'kid+polka'))
    V.append(('S17_fakkel', Look(skin=0xd9a47c, top=0x1a1b1f, bottom=0x3a3f47, hat='bandana', hat_c=0xc8131b,
                                 hat_c2=0x8a0d12, shades=True, mouth='shout', backpack=0x2c4a2c, stubble=True),
              POSES['zwaai'](), 0.45, 1.0, None))
    V.append(('S18_tricolore', Look(skin=0xeec3a3, top=0x1e3f99, female=True, bottom=0xf0f0ec,
                                    bottom_kind='skirt', hair=0x2f2013, hair_kind='long', socks=None,
                                    shoes=0xd02a2a, mouth='open'),
              flag_pose('fr', 'zwaai'), 0.3, 0.97, None))
    V.append(('S19_colombia', Look(skin=0xb97e52, top=0xf2c916, top2=0x2e4da5, pattern='band', bottom=0x2e4da5,
                                   hat='cap', hat_c=0xc81126, hair=0x151210, mouth='shout', iris=0x2a1a10),
              flag_pose('co', 'vuisten'), 0.45, 1.0, None))
    V.append(('S20_deen_rugzak', Look(skin=0xf0c8aa, top=0xc0102e, bottom=0x6e7681, hat='bucket', hat_c=0xc0102e,
                                      hat_c2=0xf4f4f2, hair=0xd8b868, backpack=0x2b3a55, mouth='open', iris=0x4a6a86),
              flag_pose('dk', 'juich'), 0.45, 1.0, None))
    return V


# ------------------------------------------------------------------ main

def build_set(coll, people, lod):
    roots, report = [], {}
    limit = BUDGET[lod] + (150 if lod == 'hi' else 60)
    for p in people:
        f = 1.0
        for it in range(4):
            data = p.lod(lod, f)
            if data['tris'] <= limit or it == 3:
                break
            for k in ('body', 'L', 'R'):
                data[k].free()
            f *= (BUDGET[lod] / data['tris']) * 0.97
        roots.append(p.to_objects(coll, data, tex=lod == 'hi'))
        report[p.name] = data['tris']
        for k in ('body', 'L', 'R'):
            data[k].free()
    return roots, report


def clear_objects(roots):
    for r in roots:
        for o in [r] + list(r.children_recursive):
            me = o.data
            bpy.data.objects.remove(o)
            if me is not None and me.users == 0:
                bpy.data.meshes.remove(me)


def previews(coll, roots, tag, people=()):
    os.makedirs(PREV_DIR, exist_ok=True)
    per_row = 10
    n = min(len(roots), per_row)
    for i, r in enumerate(roots):
        r.location = (-(i // per_row) * 1.6, (i % per_row - (n - 1) / 2) * 0.95, 0)
    w = n * 0.95
    render(os.path.join(PREV_DIR, f'lineup_{tag}.png'), loc=(w * 0.9 + 2.5, -w * 0.35, 1.6),
           target=(-0.6 if len(roots) > per_row else 0, 0, 1.0), lens=35, res=(1800, 900), sun=(55, 10, 30))
    # close-ups: 3 m, ooghoogte, per groepje van drie
    for g in range(0, len(roots), 3):
        grp = roots[g:g + 3]
        for r in roots:
            r.hide_render = r not in grp
            for ch in r.children:
                ch.hide_render = r not in grp
        for i, r in enumerate(grp):
            r.location = (0, (i - (len(grp) - 1) / 2) * 0.9, 0)
        render(os.path.join(PREV_DIR, f'close_{tag}_{g // 3:02d}.png'), loc=(3.0, -0.6, 1.6), target=(0, 0, 1.25),
               lens=35, res=(1400, 1000), sun=(55, 10, 30))
        # koppen van dichtbij (1.1 m), voor het beoordelen van gezichten
        if tag == 'hi':
            for i, r in enumerate(grp):
                r.location = (0, (i - (len(grp) - 1) / 2) * 0.9, 0)
            render(os.path.join(PREV_DIR, f'heads_{tag}_{g // 3:02d}.png'), loc=(2.2, -0.35, 1.68),
                   target=(0, 0, 1.6), lens=50, res=(1400, 700), sun=(55, 10, 30))
    # portretten (alleen bij een kleine selectie)
    if tag == 'hi' and len(roots) <= 6:
        for r in roots:
            for o in [r] + list(r.children):
                o.hide_render = True
        for r, p in zip(roots, people):
            for o in [r] + list(r.children):
                o.hide_render = False
            r.location = (0, 0, 0)
            hc = (p.HX @ Vector((0, 0, -0.01))) * p.scale
            render(os.path.join(PREV_DIR, f'portrait_{r.name[:3]}.png'), loc=(hc.x + 0.85, hc.y - 0.3, hc.z + 0.05),
                   target=hc, lens=50, res=(700, 700), sun=(55, 10, 30))
            for o in [r] + list(r.children):
                o.hide_render = True
    for r in roots:
        r.hide_render = False
        for ch in r.children:
            ch.hide_render = False
        r.location = (0, 0, 0)


def main():
    argv = sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else []
    do_render = '--render' in argv
    only = [a for a in argv if not a.startswith('--')]
    coll = reset()
    t0 = time.time()
    people = []
    for name, lk, arms, sleeve, scale, extra in variants():
        if only and name not in only:
            continue
        p = Person(name, lk, arms, sleeve, scale, extra)
        p.dense()
        people.append(p)
    out = {}
    for lod, fname in (('hi', 'spectators.glb'), ('lo', 'spectators_lo.glb')):
        roots, report = build_set(coll, people, lod)
        out[lod] = report
        if not only:
            out[lod + '_bytes'] = export_glb(roots, os.path.join(OUT_DIR, fname), textures=lod == 'hi')
        if do_render:
            g = ground(coll, 40) if not bpy.data.objects.get('PrevGround') else None
            del g
            previews(coll, roots, lod, people)
        clear_objects(roots)
    print('SPECTATORS2', out, '%.0fs' % (time.time() - t0))


main()
