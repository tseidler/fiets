"""Bouwt de vijf fietsmodellen van het spel in Blender en exporteert ze als GLB.

Draaien (Blender 4.2+):
    blender -b -P tools/bikes/build_bikes.py
of vanuit een open Blender-sessie:
    exec(open(PAD).read(), {'__file__': PAD, 'RUN_ARGS': {'ids': ['cinelli']}})

Output: public/models/bikes/<id>.glb. Alles wordt op ware grootte opgebouwd in
SPELcoördinaten zodat src/bikeModels.js niets hoeft te draaien of te schalen:
  x = zijkant, +x = RECHTS van de renner (aandrijving: crank, ketting,
  cassette, derailleur); de remschijven zitten links (-x).
  s = rijrichting, h = omhoog.
In Blender is dat (-x, -s, h): de renner kijkt naar -Y, dus zijn rechterhand
ligt op Blender -X. De glTF-export (+Y up) maakt er (-x, h, s) van, precies de
spelassen (rijrichting +z, y-up, grond op y=0, wielstraal 0.34) met rechts op
-x, zoals bij een renner die naar +z kijkt.

Objecten per model (namen zijn contract met bikeModels.js):
  Frame   kader, één vloeiend carbon-oppervlak: voxel-remesh van losse buizen,
          waarna fill_concave() elke buisverbinding opvult tot een ronde
          overgang (zoals een gegoten carbon kader). Materialen Frame_* worden in het spel
          in de kleur van de gekozen variant getint, FrameShade_* donkerder.
          Custom props 'hands' / 'elbows' (glTF-coördinaten) = handanker voor de
          renner.
  Fork    voorvork (racefietsen), apart van het kader: draait mee met sturen.
          Zelfde Frame_*-materialen (in het spel getint).
  Front   stuurpen, stuur, voorrem (MTB: ook de veervork): draait mee met sturen.
          De stuuras staat als custom prop 'steer' op Frame: [punt, richting]
          in glTF-coördinaten (zie run()).
  Parts   alles wat stilstaat: zadel, ketting, derailleurs, achterrem...
  WheelF / WheelB   draaien om hun as (achterwiel incl. cassette)
  Crank   trapas, cranks en kettingbladen; PedalL (links, onder) / PedalR
"""
import math
import os

import bmesh
import bpy
import numpy as np
from mathutils import Matrix, Vector

R = 0.34          # buitenstraal band = WHEEL_R in src/bikeModels.js
PITCH = 0.0127    # kettingsteek (1/2 inch)
MTB_K = 0.907     # 29"-MTB's worden geschaald naar dezelfde wielstraal

try:
    HERE = os.path.dirname(os.path.abspath(__file__))
except NameError:  # exec zonder __file__
    HERE = os.getcwd()
OUT_DIR = os.path.normpath(os.path.join(HERE, '..', '..', 'public', 'models', 'bikes'))


def V(x, s, h):
    return Vector((-x, -s, h))


# ------------------------------------------------------------------ materialen

def _lin(hexv):
    out = []
    for sh in (16, 8, 0):
        c = ((hexv >> sh) & 255) / 255
        out.append(((c + 0.055) / 1.055) ** 2.4 if c > 0.04045 else c / 12.92)
    return tuple(out)


def M(name, hexv, rough=0.5, metal=0.0, coat=0.0, vcol=False):
    m = bpy.data.materials.get(name) or bpy.data.materials.new(name)
    m.use_nodes = True
    nt = m.node_tree
    b = next(n for n in nt.nodes if n.type == 'BSDF_PRINCIPLED')
    col = (*_lin(hexv), 1.0)
    for node in [n for n in nt.nodes if n.type in ('VERTEX_COLOR', 'MIX')]:
        nt.nodes.remove(node)
    b.inputs['Base Color'].default_value = col
    b.inputs['Roughness'].default_value = rough
    b.inputs['Metallic'].default_value = metal
    b.inputs['Coat Weight'].default_value = coat
    m.diffuse_color = col
    if vcol:  # kleurverloop (attribuut 'Col') × basiskleur, alleen voor de preview
        a = nt.nodes.new('ShaderNodeVertexColor')
        a.layer_name = 'Col'
        mix = nt.nodes.new('ShaderNodeMix')
        mix.data_type = 'RGBA'
        mix.blend_type = 'MULTIPLY'
        mix.inputs[0].default_value = 1.0
        mix.inputs[6].default_value = col
        nt.links.new(a.outputs['Color'], mix.inputs[7])
        nt.links.new(mix.outputs[2], b.inputs['Base Color'])
    return m


def common_mats():
    return {
        'carbon': M('Carbon', 0x17181c, 0.3, 0.0, 0.8),
        'matte': M('MatteBlack', 0x1b1c20, 0.7),
        'rubber': M('Rubber', 0x1c1c1e, 0.92),
        'tan': M('TanWall', 0xb88550, 0.8),
        'alu': M('Alu', 0xb9bec6, 0.35, 1.0),
        'steel': M('Steel', 0xd3d6da, 0.22, 1.0),
        'chain': M('Chain', 0x7c8086, 0.38, 1.0),
        'gold': M('Kashima', 0xc9952c, 0.22, 1.0),
        'tape': M('BarTape', 0x1d1e23, 0.85),
        'saddle': M('Saddle', 0x151517, 0.55, 0.0, 0.3),
    }


# ------------------------------------------------------------------ mesh-bouw

class MB:
    """Verzamelt geometrie in één bmesh met een eigen materiaallijst."""

    def __init__(self, name, uv=False):
        self.name = name
        self.bm = bmesh.new()
        self.mats = []
        self.uv = self.bm.loops.layers.uv.verify() if uv else None

    def mi(self, m):
        if m not in self.mats:
            self.mats.append(m)
        return self.mats.index(m)

    def to_object(self, coll, recalc=True):
        if recalc:
            bmesh.ops.recalc_face_normals(self.bm, faces=self.bm.faces[:])
        me = bpy.data.meshes.new(self.name)
        self.bm.to_mesh(me)
        self.bm.free()
        for m in self.mats:
            me.materials.append(m)
        o = bpy.data.objects.new(self.name, me)
        coll.objects.link(o)
        return o


def spline(pts, per):
    """Uniforme Catmull-Rom door pts; geeft punten + parameter u (0..1 per invoerpunt)."""
    n = len(pts)
    if per <= 1 or n == 2:
        if n == 2 and per > 1:
            return ([pts[0].lerp(pts[1], i / per) for i in range(per + 1)],
                    [i / per for i in range(per + 1)])
        return list(pts), [i / (n - 1) for i in range(n)]
    P = [pts[0] * 2 - pts[1]] + list(pts) + [pts[-1] * 2 - pts[-2]]
    out, us = [], []
    nseg = n - 1
    for i in range(nseg):
        p0, p1, p2, p3 = P[i], P[i + 1], P[i + 2], P[i + 3]
        for k in range(per if i < nseg - 1 else per + 1):
            t = k / per
            t2, t3 = t * t, t * t * t
            out.append(0.5 * ((2 * p1) + (p2 - p0) * t + (2 * p0 - 5 * p1 + 4 * p2 - p3) * t2
                              + (3 * p1 - p0 - 3 * p2 + p3) * t3))
            us.append((i + t) / nseg)
    return out, us


def _interp(vals, u):
    if not isinstance(vals, (list, tuple)):
        return vals
    f = u * (len(vals) - 1)
    i = min(int(f), len(vals) - 2)
    t = f - i
    return vals[i] * (1 - t) + vals[i + 1] * t


def sweep(mb, pts, w, d, m, segs=16, ex=2.0, per=6, caps=True, smooth=True, ref=None):
    """Doorsnede (superellips: w = breedte langs de zij-as, d = diepte in het
    zijvlak) langs een pad van spelpunten (x, s, h). w/d mogen lijsten zijn
    (één waarde per invoerpunt). ex > 2 maakt de doorsnede hoekiger (aero).
    m mag een functie u → materiaal zijn (u = 0..1 langs het pad); ref is een
    vaste zij-as (Blender-vector) i.p.v. de automatische keuze. Een MB met
    uv=True krijgt UV's: u rond de doorsnede, v langs het pad."""
    path, us = spline([V(*p) for p in pts], per)
    n = len(path)
    rings = []
    for i, p in enumerate(path):
        T = (path[min(i + 1, n - 1)] - path[max(i - 1, 0)]).normalized()
        r_ = Vector(ref) if ref is not None else Vector((1, 0, 0))
        if ref is None and abs(T.dot(r_)) > 0.9:
            r_ = Vector((0, 0, 1))
        side = (r_ - T * T.dot(r_)).normalized()
        N = T.cross(side)
        ww, dd = _interp(w, us[i]) / 2, _interp(d, us[i]) / 2
        ring = []
        for j in range(segs):
            a = 2 * math.pi * j / segs
            c, s_ = math.cos(a), math.sin(a)
            cx = math.copysign(abs(c) ** (2 / ex), c)
            cy = math.copysign(abs(s_) ** (2 / ex), s_)
            ring.append(mb.bm.verts.new(p + side * (ww * cx) + N * (dd * cy)))
        rings.append(ring)
    mat_at = m if callable(m) else (lambda u: m)
    for k, (a, b) in enumerate(zip(rings, rings[1:])):
        mi = mb.mi(mat_at((us[k] + us[k + 1]) / 2))
        for j in range(segs):
            f = mb.bm.faces.new((a[j], a[(j + 1) % segs], b[(j + 1) % segs], b[j]))
            f.material_index = mi
            f.smooth = smooth
            if mb.uv is not None:
                u0, u1 = j / segs, (j + 1) / segs
                for loop, uv in zip(f.loops, ((u0, us[k]), (u1, us[k]), (u1, us[k + 1]), (u0, us[k + 1]))):
                    loop[mb.uv].uv = uv
    if caps:
        for ring, u in ((rings[0][::-1], 0.0), (rings[-1], 1.0)):
            f = mb.bm.faces.new(ring)
            f.material_index = mb.mi(mat_at(u))
            f.smooth = False


def tube(mb, pts, r, m, segs=12, per=6):
    sweep(mb, pts, 2 * r, 2 * r, m, segs=segs, per=per)


def beam(mb, a, b, w, d, m, ex=4.0, segs=12):
    sweep(mb, [a, b], w, d, m, segs=segs, ex=ex, per=1)


def lathe(mb, c, prof, mats, segs=64, smooth=True):
    """Gesloten profiel [(straal, x)] rond de wielas (x) door c = (s, h)."""
    n = len(prof)
    if not isinstance(mats, (list, tuple)):
        mats = [mats] * n
    if not isinstance(smooth, (list, tuple)):
        smooth = [smooth] * n
    rings = []
    for j in range(segs):
        a = 2 * math.pi * j / segs
        ca, sa = math.cos(a), math.sin(a)
        rings.append([mb.bm.verts.new(V(x, c[0] + r * ca, c[1] + r * sa)) for r, x in prof])
    for j in range(segs):
        A, B = rings[j], rings[(j + 1) % segs]
        for k in range(n):
            k2 = (k + 1) % n
            f = mb.bm.faces.new((A[k], A[k2], B[k2], B[k]))
            f.material_index = mb.mi(mats[k])
            f.smooth = smooth[k]


def cyl_x(mb, c, x0, x1, r, m, segs=24, r_in=0.002):
    lathe(mb, c, [(r_in, x0), (r, x0), (r, x1), (r_in, x1)], m, segs,
          smooth=[False, True, False, False])


def gear(mb, c, x, teeth, r_root, r_tip, th, m, r_in):
    """Plat tandwiel loodrecht op x (kettingblad, cassettekrans, pulley)."""
    pts = []
    for i in range(teeth):
        for fa, rr in ((0.0, r_root), (0.3, r_tip), (0.5, r_tip), (0.8, r_root)):
            pts.append((2 * math.pi * (i + fa) / teeth, rr))
    bm = mb.bm

    def ring(rs, xx):
        return [bm.verts.new(V(xx, c[0] + r * math.cos(a), c[1] + r * math.sin(a))) for a, r in rs]

    inner = [(a, r_in) for a, _ in pts]
    o0, o1 = ring(pts, x - th / 2), ring(pts, x + th / 2)
    i0, i1 = ring(inner, x - th / 2), ring(inner, x + th / 2)
    mi = mb.mi(m)
    n = len(pts)
    for i in range(n):
        j = (i + 1) % n
        for quad in ((o0[i], o0[j], i0[j], i0[i]), (o1[i], i1[i], i1[j], o1[j]),
                     (o0[i], o1[i], o1[j], o0[j]), (i0[i], i0[j], i1[j], i1[i])):
            f = bm.faces.new(quad)
            f.material_index = mi
            f.smooth = False


def prism(mb, poly, x0, x1, m):
    """Zijaanzicht-polygoon [(s, h)] geëxtrudeerd van x0 tot x1."""
    bm = mb.bm
    A = [bm.verts.new(V(x0, s, h)) for s, h in poly]
    B = [bm.verts.new(V(x1, s, h)) for s, h in poly]
    mi = mb.mi(m)
    faces = [A[::-1], B] + [(A[i], A[(i + 1) % len(A)], B[(i + 1) % len(A)], B[i]) for i in range(len(A))]
    for vs in faces:
        f = bm.faces.new(vs)
        f.material_index = mi
        f.smooth = False


def arc(c, r, a0, a1, n):
    return [(c[0] + r * math.cos(math.radians(a0 + (a1 - a0) * i / n)),
             c[1] + r * math.sin(math.radians(a0 + (a1 - a0) * i / n))) for i in range(n + 1)]


def teeth_r(teeth, k=1.0):
    return teeth * PITCH * k / (2 * math.pi)


# ------------------------------------------------------------------ geometrie

_STEER = {}


class Steer:
    """Stuuras: d = richting (omhoog/achteruit), n = loodrecht naar voren,
    P0 = punt op de as ter hoogte van de vooras (offset/rake achter de as)."""

    def __init__(self, FA, ha, offset):
        a = math.radians(ha)
        self.d = (-math.cos(a), math.sin(a))
        self.n = (math.sin(a), math.cos(a))
        self.FA = FA
        self.P0 = (FA[0] - offset * self.n[0], FA[1] - offset * self.n[1])
        _STEER['ax'] = self  # stuuras van de fiets die nu gebouwd wordt (export in run())

    def __call__(self, t):
        return (self.P0[0] + self.d[0] * t, self.P0[1] + self.d[1] * t)

    def leg(self, t, fwd=0.0):
        """Punt op de vorkpoot-as (door de vooras, evenwijdig aan de stuuras)."""
        return (self.FA[0] + self.d[0] * t + self.n[0] * fwd, self.FA[1] + self.d[1] * t + self.n[1] * fwd)


def seat_line(BB, sa):
    a = math.radians(sa)
    d = (-math.cos(a), math.sin(a))
    return lambda L: (BB[0] + d[0] * L, BB[1] + d[1] * L)


def lerp2(a, b, t):
    return (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t)


def seg_param(p, a, b):
    """(t, afstand) van punt p (s, h) t.o.v. segment a-b in het zijvlak."""
    ds, dh = b[0] - a[0], b[1] - a[1]
    L2 = ds * ds + dh * dh
    t = ((p[0] - a[0]) * ds + (p[1] - a[1]) * dh) / L2
    q = (a[0] + ds * t, a[1] + dh * t)
    return t, math.hypot(p[0] - q[0], p[1] - q[1])


def smoothstep(e0, e1, x):
    t = min(1.0, max(0.0, (x - e0) / (e1 - e0)))
    return t * t * (3 - 2 * t)


# ------------------------------------------------------------------ kader-afwerking

def apply_mods(o):
    dg = bpy.context.evaluated_depsgraph_get()
    dg.update()
    me = bpy.data.meshes.new_from_object(o.evaluated_get(dg), preserve_all_data_layers=True, depsgraph=dg)
    old = o.data
    o.modifiers.clear()
    o.data = me
    if old.users == 0:
        bpy.data.meshes.remove(old)


def fill_concave(o, iters, step=0.5):
    """Vult holle overgangen op: elk hoekpunt schuift naar het gemiddelde van
    zijn buren, maar alleen naar buiten (langs de normaal). Bolle vormen (de
    buizen zelf) blijven dus precies zoals ze zijn; waar buizen op elkaar
    aansluiten groeit een vloeiende, zeepvlies-achtige overgang. Meer iters =
    grotere afronding (bereik ~ wortel(iters) x maaswijdte)."""
    me = o.data
    bm = bmesh.new()
    bm.from_mesh(me)
    bmesh.ops.triangulate(bm, faces=bm.faces[:])
    bm.to_mesh(me)
    bm.free()
    n = len(me.vertices)
    co = np.empty(n * 3, dtype=np.float64)
    me.vertices.foreach_get('co', co)
    co = co.reshape(n, 3)
    tri = np.empty(len(me.polygons) * 3, dtype=np.int32)
    me.polygons.foreach_get('vertices', tri)
    tri = tri.reshape(-1, 3)
    # gerichte randen: in een gesloten mesh komt elke richting één keer voor
    src = np.concatenate([tri[:, 0], tri[:, 1], tri[:, 2]])
    dst = np.concatenate([tri[:, 1], tri[:, 2], tri[:, 0]])
    deg = np.maximum(np.bincount(src, minlength=n), 1)[:, None]

    def normals():
        fn = np.cross(co[tri[:, 1]] - co[tri[:, 0]], co[tri[:, 2]] - co[tri[:, 0]])
        vn = np.zeros((n, 3))
        for k in range(3):
            for c in range(3):
                vn[:, c] += np.bincount(tri[:, k], weights=fn[:, c], minlength=n)
        return vn / np.maximum(np.linalg.norm(vn, axis=1), 1e-12)[:, None]

    # normalen naar buiten? (getekend volume > 0)
    sign = 1.0 if np.einsum('ij,ij->i', co[tri[:, 0]], np.cross(co[tri[:, 1]], co[tri[:, 2]])).sum() > 0 else -1.0
    vn = None
    for it in range(iters):
        if it % 4 == 0:
            vn = normals() * sign
        avg = np.stack([np.bincount(src, weights=co[dst, c], minlength=n) for c in range(3)], axis=1) / deg
        h = np.maximum(np.einsum('ij,ij->i', avg - co, vn), 0.0)
        co += vn * (h * step)[:, None]
    me.vertices.foreach_set('co', co.ravel())
    me.update()


def finish_frame(mb, coll, voxel=0.0022, faces=18000, smooth=4, paint=None, fillet=0):
    """Voxel-remesh van alle kaderbuizen tot één naadloos oppervlak; fillet > 0
    vult daarna de verbindingen op tot ronde overgangen (fill_concave),
    daarna decimeren en materialen per zone."""
    o = mb.to_object(coll)
    rm = o.modifiers.new('remesh', 'REMESH')
    rm.mode = 'VOXEL'
    rm.voxel_size = voxel
    rm.adaptivity = 0.0
    if smooth:
        sm = o.modifiers.new('smooth', 'SMOOTH')
        sm.factor = 0.5
        sm.iterations = smooth
    apply_mods(o)
    if fillet:
        fill_concave(o, fillet)
        sm = o.modifiers.new('smooth', 'SMOOTH')
        sm.factor = 0.5
        sm.iterations = 2
        apply_mods(o)
    n = len(o.data.polygons)
    if n > faces:
        dc = o.modifiers.new('dec', 'DECIMATE')
        dc.ratio = faces / n
        apply_mods(o)
    me = o.data
    me.polygons.foreach_set('use_smooth', [True] * len(me.polygons))
    if paint:
        names = [m.name for m in me.materials]
        idx = []
        for p in me.polygons:
            c = p.center
            m = paint(c.x, -c.y, c.z)
            idx.append(names.index(m.name) if m else 0)
        me.polygons.foreach_set('material_index', idx)
    me.update()
    return o


_FONT = None


def _font():
    global _FONT
    if _FONT is None:
        for path in ('/System/Library/Fonts/Supplemental/Arial Black.ttf',
                     'C:/Windows/Fonts/ariblk.ttf',
                     '/usr/share/fonts/truetype/msttcorefonts/Arial_Black.ttf'):
            if os.path.exists(path):
                _FONT = bpy.data.fonts.load(path, check_existing=True)
                break
        else:
            _FONT = False
    return _FONT or None


def text_decal(frame_o, coll, text, a, b, t, height, half_w, m, sides=(1, -1), shift=0.0):
    """Tekst plat op de zijkant van een buis (a→b in het zijvlak), via
    shrinkwrap op het kaderoppervlak geprojecteerd. Leesbaar vanaf beide kanten."""
    pa, pb = V(0, *a), V(0, *b)
    tdir = (pb - pa).normalized()
    P = pa.lerp(pb, t)
    dg_objs = []
    for side in sides:
        n = Vector((side, 0, 0))
        v = n.cross(tdir)
        if v.z < 0:
            v = -v
        u = v.cross(n)
        cu = bpy.data.curves.new('decal', 'FONT')
        cu.body = text
        cu.size = height
        cu.align_x = 'CENTER'
        cu.align_y = 'CENTER'
        cu.shear = 0.18
        cu.resolution_u = 4
        if _font():
            cu.font = _font()
        to = bpy.data.objects.new('decal', cu)
        coll.objects.link(to)
        rot = Matrix((u, v, n)).transposed().to_4x4()
        to.matrix_world = Matrix.Translation(P + n * (half_w + 0.003) + v * shift) @ rot
        dg = bpy.context.evaluated_depsgraph_get()
        dg.update()
        me = bpy.data.meshes.new_from_object(to.evaluated_get(dg))
        mw = to.matrix_world.copy()
        bpy.data.objects.remove(to)
        bpy.data.curves.remove(cu)
        bm = bmesh.new()
        bm.from_mesh(me)
        bmesh.ops.triangulate(bm, faces=bm.faces[:])
        bmesh.ops.subdivide_edges(bm, edges=bm.edges[:], cuts=1, use_grid_fill=True)
        bm.to_mesh(me)
        bm.free()
        me.transform(mw)
        mo = bpy.data.objects.new('decal_mesh', me)
        coll.objects.link(mo)
        sw = mo.modifiers.new('wrap', 'SHRINKWRAP')
        sw.target = frame_o
        sw.wrap_method = 'NEAREST_SURFACEPOINT'
        sw.wrap_mode = 'ABOVE_SURFACE'
        sw.offset = 0.0008
        apply_mods(mo)
        dg_objs.append(mo)
    # samenvoegen in het kader met het decal-materiaal
    fme = frame_o.data
    if m.name not in [x.name for x in fme.materials]:
        fme.materials.append(m)
    di = [x.name for x in fme.materials].index(m.name)
    bm = bmesh.new()
    bm.from_mesh(fme)
    n0 = len(bm.faces)
    for mo in dg_objs:
        bm.from_mesh(mo.data)
        me = mo.data
        bpy.data.objects.remove(mo)
        bpy.data.meshes.remove(me)
    bm.faces.ensure_lookup_table()
    for f in bm.faces[n0:]:
        f.material_index = di
        f.smooth = False
    bm.to_mesh(fme)
    bm.free()


def vertex_gradient(o, fn):
    """Kleurattribuut 'Col' (lineair grijs) = fn(x, s, h); in het spel × tint."""
    me = o.data
    attr = me.color_attributes.new('Col', 'FLOAT_COLOR', 'POINT')
    vals = []
    for v in me.vertices:
        g = fn(v.co.x, -v.co.y, v.co.z)
        vals += [g, g, g, 1.0]
    attr.data.foreach_set('color', vals)
    me.color_attributes.active_color = attr


# ------------------------------------------------------------------ onderdelen

def wheel(coll, name, c, o, mats, rear=False):
    mb = MB(name)
    th, tw, kh = o['tire_h'], o['tire_w'], o.get('knob', 0.0)
    Rc = R - kh - th
    # band: elliptische doorsnede; loopvlak zwart, zijwand eventueel tan
    prof, pm = [], []
    n = 24
    for k in range(n):
        a = 2 * math.pi * k / n
        prof.append((Rc + th * math.cos(a), tw * math.sin(a)))
        am = 2 * math.pi * (k + 0.5) / n
        pm.append(mats['rubber'] if math.cos(am) > 0.5 else o.get('wall', mats['rubber']))
    lathe(mb, c, prof, pm, segs=96)
    if kh:
        nk = 56
        for i in range(nk):
            a = 2 * math.pi * i / nk
            ca, sa = math.cos(a), math.sin(a)
            rows = [(-0.0065,), (0.0065,)] if i % 2 == 0 else [(0.0,)]
            rows = [r[0] for r in rows] + [-tw * 0.78, tw * 0.78]
            for x in rows:
                rr = Rc + th * math.sqrt(max(0.0, 1 - (x / tw) ** 2))
                r0, r1 = rr - 0.003, (R if abs(x) < tw * 0.5 else rr + kh * 0.8)
                beam(mb, (x, c[0] + r0 * ca, c[1] + r0 * sa), (x, c[0] + r1 * ca, c[1] + r1 * sa),
                     0.011 if abs(x) < tw * 0.5 else 0.008, 0.012, mats['rubber'], ex=4, segs=8)
    # velg (U-profiel, diepte = aero)
    Rb = Rc - th * 0.55
    dep, rw = o['rim_depth'], o['rim_w'] / 2
    rim = [(Rb, rw), (Rb - dep * 0.45, rw * 1.04), (Rb - dep * 0.85, rw * 0.78), (Rb - dep, rw * 0.32),
           (Rb - dep, -rw * 0.32), (Rb - dep * 0.85, -rw * 0.78), (Rb - dep * 0.45, -rw * 1.04), (Rb, -rw)]
    lathe(mb, c, rim, o.get('rim_m', mats['carbon']), segs=72)
    # naaf
    fr = 0.024
    fx = (0.028, -0.034) if rear else (0.03, -0.033)
    cyl_x(mb, c, -0.052, 0.052, 0.016, mats['matte'])
    for x in fx:
        cyl_x(mb, c, x - 0.003, x + 0.003, fr + 0.004, mats['matte'])
    cyl_x(mb, c, -0.064, 0.064, 0.008, mats['alu'], segs=12)
    # spaken
    ns = o['spokes']
    cross = o.get('cross_r' if rear else 'cross_f', 0.0)
    rn = Rb - dep + 0.002
    sw = o.get('spoke_w', (0.0024, 0.0024))
    for i in range(ns):
        ar = 2 * math.pi * (i + 0.5) / ns
        side = 0 if i % 2 == 0 else 1
        lead = 1 if (i // 2) % 2 == 0 else -1
        ah = ar + lead * cross
        beam(mb, (fx[side], c[0] + fr * math.cos(ah), c[1] + fr * math.sin(ah)),
             (0.002 if side == 0 else -0.002, c[0] + rn * math.cos(ar), c[1] + rn * math.sin(ar)),
             sw[0], sw[1], o.get('spoke_m', mats['steel']), ex=2, segs=4)
    # remschijf: altijd links (-x)
    rr, rx = o['rotor_r' if not rear else 'rotor_rr'], -0.046
    lathe(mb, c, [(rr - 0.018, rx - 0.001), (rr, rx - 0.001), (rr, rx + 0.001), (rr - 0.018, rx + 0.001)],
          mats['steel'], segs=48, smooth=False)
    for i in range(6):
        a = 2 * math.pi * i / 6 + 0.3
        beam(mb, (rx, c[0] + 0.02 * math.cos(a), c[1] + 0.02 * math.sin(a)),
             (rx, c[0] + (rr - 0.012) * math.cos(a + 0.25), c[1] + (rr - 0.012) * math.sin(a + 0.25)),
             0.003, 0.011, mats['matte'], segs=8)
    cyl_x(mb, c, rx - 0.004, rx + 0.004, 0.026, mats['matte'])
    if rear:
        cyl_x(mb, c, 0.015, 0.068, 0.017, mats['matte'])
        k = o.get('chain_k', 1.0)
        cogs = o['cassette']
        for i, t in enumerate(cogs):
            x = o['cog_x0'] - 0.0042 * i
            rp = teeth_r(t, k)
            gear(mb, c, x, t, rp - 0.0025, rp + 0.0028, 0.0018, mats['steel'] if t < 30 else mats['chain'], 0.018)
    return mb.to_object(coll)


def crankset(coll, BB, L, rings, k, arm_m, ring_m, mats):
    mb = MB('Crank')
    cyl_x(mb, BB, -0.068, 0.068, 0.012, mats['matte'])
    # Linker crank (-x) wijst naar beneden: dat is spel-x +0.07, waar de IK in
    # models.js het eerste been bij fase 0 onderaan verwacht.
    for sx, dirh in ((1, 1), (-1, -1)):
        x0 = sx * 0.07
        sweep(mb, [(x0, BB[0], BB[1]), (sx * 0.076, BB[0], BB[1] + dirh * L)], [0.016, 0.012], [0.036, 0.022],
              arm_m, segs=12, ex=3, per=1)
        cyl_x(mb, (BB[0], BB[1] + dirh * L), sx * 0.07 - 0.009, sx * 0.07 + 0.009, 0.012, arm_m)
        cyl_x(mb, BB, sx * 0.07 - 0.008, sx * 0.07 + 0.008, 0.02, arm_m)
    rmax = 0
    for t, x in rings:
        rp = teeth_r(t, k)
        rmax = max(rmax, rp)
        gear(mb, BB, x, t, rp - 0.003, rp + 0.0032, 0.0028, ring_m, rp - 0.013)
    # spider: vier armen van de as naar de bladen
    for i in range(4):
        a = math.radians(-90 + 45 + 90 * i)
        beam(mb, (0.055, BB[0], BB[1]), (0.05, BB[0] + (rmax - 0.012) * math.cos(a), BB[1] + (rmax - 0.012) * math.sin(a)),
             0.008, 0.02, arm_m, ex=3, segs=8)
    return mb.to_object(coll), rmax


def pedals(coll, BB, L, kind, mats):
    out = []
    for name, sx, dirh in (('PedalL', -1, -1), ('PedalR', 1, 1)):
        mb = MB(name)
        c = (BB[0], BB[1] + dirh * L)
        cyl_x(mb, c, sx * 0.078, sx * 0.098, 0.005, mats['steel'], segs=10)
        if kind == 'flat':
            beam(mb, (sx * 0.15, c[0] - 0.05, c[1]), (sx * 0.15, c[0] + 0.05, c[1]), 0.1, 0.016, mats['matte'], ex=6)
        else:
            sweep(mb, [(sx * 0.13, c[0] - 0.035, c[1]), (sx * 0.13, c[0] + 0.04, c[1] + 0.002)],
                  [0.068, 0.05], [0.018, 0.012], mats['carbon'], segs=12, ex=3, per=1)
        out.append(mb.to_object(coll))
    return out


def chain_loop(mb, x, BB, r_ring, RA, r_cog, J, T, rp, m):
    pts = (arc(BB, r_ring, -90, 90, 18) + arc(RA, r_cog, 90, 270, 14)
           + arc(J, rp, 90, -90, 8) + arc(T, rp, 90, 270, 8))
    pts.append(pts[0])
    sweep(mb, [(x, s, h) for s, h in pts], 0.006, 0.0085, m, segs=6, per=1)


def rear_derailleur(mb, x, RA, J, T, rp, mats, body_m):
    beam(mb, (x + 0.03, RA[0] - 0.005, RA[1] - 0.01), (x + 0.036, RA[0] - 0.03, RA[1] - 0.045),
         0.016, 0.028, body_m, ex=3)
    beam(mb, (x + 0.036, RA[0] - 0.03, RA[1] - 0.045), (x + 0.03, J[0] - 0.01, J[1] + 0.012),
         0.018, 0.03, body_m, ex=3)
    for xx in (x - 0.008, x + 0.008):
        sweep(mb, [(xx, J[0], J[1]), (xx, T[0], T[1])], 0.003, [0.034, 0.038], body_m, segs=8, ex=4, per=1)
    for p in (J, T):
        gear(mb, p, x, 11, rp - 0.003, rp + 0.002, 0.004, mats['matte'], 0.004)


def caliper(mb, c, rr, ang, m, x=-0.046):
    a = math.radians(ang)
    cc = (c[0] + (rr - 0.008) * math.cos(a), c[1] + (rr - 0.008) * math.sin(a))
    t = (-math.sin(a), math.cos(a))
    beam(mb, (x, cc[0] - t[0] * 0.03, cc[1] - t[1] * 0.03), (x, cc[0] + t[0] * 0.03, cc[1] + t[1] * 0.03),
         0.032, 0.03, m, ex=3.5)


_SADDLE = {}


def saddle(mb, cs, top, m, rail_m, L=0.27, W=0.14, nose=0.034, th=0.03):
    _SADDLE['pos'] = (cs, top)  # anker voor het bekken van de renner
    ss = [-0.48, -0.40, -0.22, 0.0, 0.18, 0.36, 0.52]
    ws = [W * 0.8, W, W * 0.92, W * 0.55, nose * 1.35, nose * 1.05, nose * 0.75]
    ds = [th * 0.85, th, th, th * 0.9, th * 0.8, th * 0.75, th * 0.6]
    lift = [0.010, 0.006, 0.0, -0.003, -0.003, -0.002, -0.004]
    pts = [(0, cs + f * L, top - d / 2 + li) for f, d, li in zip(ss, ds, lift)]
    sweep(mb, pts, ws, ds, m, segs=24, ex=2.4, per=5)
    for sx in (-1, 1):
        tube(mb, [(sx * 0.03, cs - 0.11, top - 0.016), (sx * 0.022, cs - 0.07, top - 0.042),
                  (sx * 0.022, cs + 0.07, top - 0.042), (sx * 0.01, cs + 0.12, top - 0.02)],
             0.0035, rail_m, segs=6, per=4)


def seatpost(mb, sl, L0, L1, w, d, m, ex=2.0):
    sweep(mb, [(0, *sl(L0)), (0, *sl(L1))], w, d, m, segs=16, ex=ex, per=1)
    c = sl(L1 + 0.005)
    beam(mb, (0, c[0] - 0.03, c[1]), (0, c[0] + 0.03, c[1]), 0.05, 0.018, m, ex=4)


def stem(mb, ax, t0, t1, length, ang, m, spacer_m, w=0.032, d=0.036, ex=3.0):
    base = ax(t1 - 0.022)
    clamp = (base[0] + math.cos(math.radians(ang)) * length, base[1] + math.sin(math.radians(ang)) * length)
    if t1 - 0.044 > t0:
        tube(mb, [(0, *ax(t0)), (0, *ax(t1 - 0.044))], 0.0175, spacer_m, segs=16, per=1)
    sweep(mb, [(0, *ax(t1 - 0.046)), (0, *ax(t1 + 0.004))], 0.04, 0.044, m, segs=16, ex=2.2, per=1)
    beam(mb, (0, *base), (0, *clamp), w, d, m, ex=ex)
    cyl_x(mb, clamp, -0.03, 0.03, 0.02, m)
    return clamp


def drop_bar(mb, cs, ch, mats, half=0.2, aero=False, tape=None, wing=True):
    tape = tape or mats['tape']
    for sx in (-1, 1):
        start = [(sx * 0.17, cs, ch)] if aero else [(0, cs, ch), (sx * 0.08, cs, ch), (sx * 0.17, cs + 0.004, ch)]
        tube(mb, start + [(sx * half, cs + 0.04, ch + 0.003), (sx * half, cs + 0.085, ch - 0.012),
                          (sx * (half + 0.004), cs + 0.098, ch - 0.06), (sx * (half + 0.006), cs + 0.07, ch - 0.108),
                          (sx * (half + 0.008), cs + 0.02, ch - 0.124), (sx * (half + 0.008), cs - 0.035, ch - 0.124)],
             0.0125, tape, segs=12, per=5)
        sweep(mb, [(sx * half, cs + 0.045, ch + 0.008), (sx * half, cs + 0.085, ch + 0.018),
                   (sx * half, cs + 0.112, ch + 0.034)],
              [0.03, 0.028, 0.02], [0.034, 0.034, 0.022], mats['matte'], segs=14, ex=2.6, per=4)
        sweep(mb, [(sx * half, cs + 0.108, ch + 0.02), (sx * (half + 0.004), cs + 0.118, ch - 0.04),
                   (sx * (half + 0.006), cs + 0.095, ch - 0.1)],
              0.011, [0.022, 0.016, 0.011], mats['carbon'], segs=8, ex=2.5, per=4)
    if aero and wing:
        sweep(mb, [(-0.175, cs, ch), (0.175, cs, ch)], 0.016, 0.05, mats['carbon'], segs=16, ex=3, per=1)
    return [half, ch + 0.058, cs + 0.082]


def cockpit(front, coll, ax, t0, w0, d0, length, ang, mats, tape=None, half=0.2):
    """Geïntegreerd carbon stuur uit één stuk: de kap op het balhoofd loopt
    door in de stuurpen en die in de platte bovenkant van het stuur (één
    remesh met opgevulde overgangen). t0 = bovenkant balhoofd op de stuuras,
    (w0, d0) = de doorsnede daar, zodat de kap het balhoofd voortzet. Daarna
    de bochten met stuurlint en de remgrepen (drop_bar). front moet 'carbon'
    als eerste materiaal hebben. Geeft het handanker terug."""
    car = mats['carbon']
    c = MB('CockpitTmp')
    c.mi(car)
    ca, sa = math.cos(math.radians(ang)), math.sin(math.radians(ang))
    base = ax(t0 + 0.03)
    clamp = (base[0] + ca * length, base[1] + sa * length)
    cs, ch = clamp
    sweep(c, [(0, *ax(t0 + 0.001)), (0, *ax(t0 + 0.02)), (0, *ax(t0 + 0.046))],
          [w0, w0 * 0.95, 0.034], [d0, d0 * 0.9, 0.04], car, segs=20, ex=2.6, per=3)
    sweep(c, [(0, base[0] - ca * 0.022, base[1] - sa * 0.022), (0, *lerp2(base, clamp, 0.5)), (0, *clamp),
              (0, cs + ca * 0.016, ch + sa * 0.016)],
          [0.04, 0.036, 0.052, 0.04], [0.036, 0.028, 0.022, 0.018], car, segs=20, ex=3, per=4)
    for sx in (-1, 1):
        sweep(c, [(0, cs, ch), (sx * 0.06, cs + 0.002, ch), (sx * 0.13, cs + 0.006, ch),
                  (sx * 0.18, cs + 0.012, ch + 0.001)],
              [0.02, 0.017, 0.016, 0.024], [0.052, 0.05, 0.044, 0.026], car, segs=16, ex=2.8, per=4)
    o = finish_frame(c, coll, voxel=0.002, faces=5000, smooth=3, fillet=50)
    front.bm.from_mesh(o.data)
    me = o.data
    bpy.data.objects.remove(o)
    bpy.data.meshes.remove(me)
    return drop_bar(front, cs, ch, mats, half=half, aero=True, tape=tape, wing=False)


def road_fork(fk, ax, FA, t1, w1, d1, legx, m, leg_w, leg_d, ex=2.4):
    """Carbon voorvork uit één stuk. De kroon begint op de naad met het
    balhoofd (stuuras-parameter t1) met dezelfde doorsnede (w1 breed, d1 diep)
    als de onderkant van het balhoofd. De poten ontspringen binnen die
    doorsnede en buigen als schouders naar buiten en omlaag langs de band
    (een omgekeerde U, geen dwarsbalk); finish_frame(fillet=...) vult de boog
    ertussen op. leg_w/leg_d = breedte/diepte van de poot van schouder tot pad
    (4 waarden)."""
    sweep(fk, [(0, *ax(t1)), (0, *ax(t1 - 0.02)), (0, *ax(t1 - 0.036))],
          [w1, w1 + 0.006, w1 * 0.9], [d1, d1 * 0.98, d1 * 0.85], m, segs=24, ex=2.6, per=3)
    for sx in (-1, 1):
        sweep(fk, [(sx * 0.012, *ax(t1 - 0.004)), (sx * 0.033, *ax(t1 - 0.03)), (sx * (legx - 0.002), *ax(t1 - 0.08)),
                   (sx * legx, *ax(0.22)), (sx * (legx + 0.003), *ax(0.12)),
                   (sx * (legx + 0.005), FA[0] - 0.032, FA[1] + 0.03), (sx * (legx + 0.005), FA[0], FA[1] - 0.004)],
              [0.03, 0.032, leg_w[0], leg_w[1], leg_w[2], leg_w[3], leg_w[3] * 0.85],
              [d1 * 0.9, d1 * 0.86, leg_d[0], leg_d[1], leg_d[2], leg_d[3], leg_d[3] * 0.9], m, segs=14, ex=ex, per=5)


def flat_bar(mb, clamp, mats, half=0.36, rise=0.02, grip_m=None):
    cs, ch = clamp
    for sx in (-1, 1):
        tube(mb, [(0, cs, ch), (sx * 0.06, cs, ch), (sx * 0.11, cs - 0.003, ch + rise),
                  (sx * half, cs - 0.022, ch + rise + 0.006)], 0.011, mats['carbon'], segs=12, per=4)
        g0, g1 = half - 0.125, half + 0.005
        tube(mb, [(sx * g0, cs - 0.014, ch + rise + 0.004), (sx * g1, cs - 0.022, ch + rise + 0.006)],
             0.0165, grip_m or mats['matte'], segs=14, per=1)
        x_lock = sx * g0
        cyl_x(mb, (cs - 0.014, ch + rise + 0.004), x_lock - 0.005, x_lock + 0.005, 0.019, mats['alu'], segs=14)
        # remgreep: hendelhuis + hendel naar voren/buiten
        lx = sx * (g0 - 0.025)
        beam(mb, (lx, cs - 0.01, ch + rise + 0.012), (lx, cs + 0.03, ch + rise + 0.02), 0.022, 0.022, mats['matte'], ex=3)
        sweep(mb, [(lx, cs + 0.02, ch + rise + 0.012), (sx * (g0 + 0.03), cs + 0.04, ch + rise + 0.0),
                   (sx * (g0 + 0.075), cs + 0.035, ch + rise - 0.008)], 0.006, 0.014, mats['matte'], segs=8, ex=3, per=3)
    # schakelpod onder rechts (+x)
    beam(mb, (half - 0.16, cs - 0.01, ch + rise - 0.012), (half - 0.15, cs + 0.02, ch + rise - 0.03), 0.02, 0.03,
         mats['matte'], ex=3)
    return [half - 0.06, ch + rise + 0.012, cs - 0.018]


def bottle_cage(mb, a, b, t, tube_d, m, bottle_m):
    ds, dh = b[0] - a[0], b[1] - a[1]
    L = math.hypot(ds, dh)
    ts, th = ds / L, dh / L
    ns, nh = -th, ts
    if nh < 0:
        ns, nh = -ns, -nh
    c = lerp2(a, b, t)
    rb = 0.036
    off = tube_d / 2 + 0.004
    sp0 = (0, c[0] + ns * off - ts * 0.075, c[1] + nh * off - th * 0.075)
    sp1 = (0, c[0] + ns * off + ts * 0.06, c[1] + nh * off + th * 0.06)
    beam(mb, sp0, sp1, 0.012, 0.004, m, ex=4, segs=8)
    q = (c[0] + ns * (off + rb), c[1] + nh * (off + rb))

    def ax_pt(o):
        return (0, q[0] + ts * o, q[1] + th * o)

    # bidon langs de buisrichting (onderkant bij -0.09)
    sweep(mb, [ax_pt(-0.09), ax_pt(-0.085), ax_pt(0.0), ax_pt(0.06), ax_pt(0.08)],
          [0.062, 0.072, 0.068, 0.072, 0.05], [0.062, 0.072, 0.068, 0.072, 0.05], bottle_m, segs=20, per=3)
    tube(mb, [ax_pt(0.078), ax_pt(0.1)], 0.016, m, segs=12, per=1)
    for o in (-0.045, 0.035):  # beugels van de houder om de bidon
        pts = []
        for deg in range(-110, 111, 22):
            r_ = math.radians(deg)
            rr = rb + 0.0025
            pts.append((rr * math.sin(r_), q[0] + ts * o - ns * rr * math.cos(r_),
                        q[1] + th * o - nh * rr * math.cos(r_)))
        tube(mb, pts, 0.0028, m, segs=6, per=3)


def merge_piece(mb, tmp, coll, **kw):
    """Remesht tmp tot één naadloos stuk (finish_frame) en voegt het toe aan
    mb. Het materiaal van tmp moet het eerste materiaal van mb zijn."""
    o = finish_frame(tmp, coll, **kw)
    mb.bm.from_mesh(o.data)
    me = o.data
    bpy.data.objects.remove(o)
    bpy.data.meshes.remove(me)


def susp_fork(mb, coll, ax, tc, legx, rs, rl, mats, t_ht, ht_w, ht_d):
    """Verende voorvork. Onderpoten met brug zijn één gegoten stuk; de kroon
    (tc = hoogte op de stuuras) loopt als schouders van de binnenpoten omhoog
    naar het midden en gaat daar met de doorsnede (ht_w, ht_d) over in de
    onderkant van het balhoofd (t_ht). mb krijgt 'matte' als eerste materiaal.

    De poten lopen evenwijdig aan de stuuras, LEG_OFF ervoor (de kroon zit
    dus compact onder het balhoofd); de rest van de vorksprong zit onderaan,
    in een gegoten uitvalpat dat van de onderpoot naar voren naar de as reikt."""
    mat = mats['matte']
    assert mb.mi(mat) == 0
    nref = V(0, ax.n[0], ax.n[1])
    LEG_OFF = 0.006
    rake = (ax.FA[0] - ax.P0[0]) * ax.n[0] + (ax.FA[1] - ax.P0[1]) * ax.n[1]
    sh = rake - LEG_OFF  # zoveel ligt de as vóór de pootlijn

    def leg(t, fwd=0.0):
        return ax.leg(t, fwd - sh)
    for sx in (-1, 1):
        x = sx * legx
        tube(mb, [(x, *leg(0.25)), (x, *leg(tc - 0.012))], rs, mats['gold'], segs=18, per=1)
        cyl_x(mb, ax.leg(0.0), sx * (legx - 0.018), sx * (legx + 0.02), 0.011, mat, segs=14)
    # onderpoten + brug (arch) voor de band langs
    lo = MB('LowersTmp')
    lo.mi(mat)
    dl = 2 * rl
    for sx in (-1, 1):
        x = sx * legx
        sweep(lo, [(x, *leg(0.012)), (x, *leg(0.05)), (x, *leg(0.2)), (x, *leg(0.258)),
                   (x, *leg(0.284))], [dl * 0.92, dl, dl, dl * 1.1, dl], [dl * 0.92, dl, dl, dl * 1.1, dl], mat,
              segs=18, per=3)
        # uitvalpat: vloeit uit de onderkant van de poot naar voren om de as
        sweep(lo, [(x, *leg(0.075)), (x, *leg(0.03, sh * 0.25)), (x, *leg(0.004, sh * 0.72)), (x, *ax.leg(-0.006)),
                   (x, *ax.leg(-0.02, 0.004))], [dl * 0.8, dl * 0.9, dl * 0.82, 0.03, 0.022],
              [dl * 0.8, dl * 1.0, dl * 0.95, 0.036, 0.026], mat, segs=16, ex=2.2, per=5)
    # brug: een lage, vloeiende boog die uit de bovenkant van de onderpoten
    # komt en vlak boven de band langs loopt (geen losse hoorntjes)
    half = [(1.0, 0.235, rl * 0.3, dl * 0.8, dl * 0.8), (0.94, 0.305, 0.014, 0.026, 0.03),
            (0.66, 0.347, 0.024, 0.022, 0.028), (0.34, 0.362, 0.029, 0.022, 0.028)]
    mid = (0.0, 0.367, 0.031, 0.022, 0.028)
    pts = [(-k, t, f, w, d) for k, t, f, w, d in half] + [mid] + [(k, t, f, w, d) for k, t, f, w, d in half[::-1]]
    # de boog buigt van de pootlijn naar voren tot boven de band (de as ligt sh vóór de poten)
    sweep(lo, [(k * legx, *leg(t, f + (sh * (1 - abs(k)) ** 0.6 if abs(k) < 1 else 0.0))) for k, t, f, w, d in pts],
          [q[3] for q in pts], [q[4] for q in pts], mat, segs=12, ex=2.4, per=5)
    merge_piece(mb, lo, coll, voxel=0.0025, faces=6500, smooth=3, fillet=60)
    # kroon uit één stuk
    cr = MB('CrownTmp')
    cr.mi(mat)
    # Slank en rond: van de naaf om de stuurbuis lopen twee armen schuin
    # omlaag en naar buiten (aflopende schouders) en eindigen in een korte
    # klem om elke binnenpoot.
    dc = 2 * rs + 0.012
    for sx in (-1, 1):
        sweep(cr, [(0, *ax(tc + 0.006)), (sx * legx * 0.45, *lerp2(ax(tc + 0.002), leg(tc + 0.002), 0.45)),
                   (sx * legx * 0.88, *lerp2(ax(tc - 0.012), leg(tc - 0.012), 0.9)),
                   (sx * legx, *leg(tc - 0.026)), (sx * legx, *leg(tc - 0.05))],
              [0.03, 0.026, 0.03, dc, dc - 0.003], [0.044, 0.036, 0.034, dc, dc - 0.003], mat, segs=18, ex=2.2, per=5,
              ref=nref)
    sweep(cr, [(0, *ax(tc - 0.02)), (0, *ax(tc + 0.004)), (0, *ax(t_ht))], [0.044, ht_w * 0.9, ht_w],
          [0.044, ht_d * 0.9, ht_d], mat, segs=24, ex=2.2, per=3)
    merge_piece(mb, cr, coll, voxel=0.002, faces=5000, smooth=3, fillet=60)


def mtb_stem(mb, coll, ax, t0, t1, length, ang, mat, ht_w, ht_d, w, d):
    """Stuurpen uit één stuk: de kap zet het balhoofd (ht_w, ht_d op t0) voort
    en vloeit over in de pen en de stuurklem. Geeft het klempunt terug."""
    ca, sa = math.cos(math.radians(ang)), math.sin(math.radians(ang))
    base = ax(t1 - 0.022)
    clamp = (base[0] + ca * length, base[1] + sa * length)
    st = MB('StemTmp')
    st.mi(mat)
    sweep(st, [(0, *ax(t0 + 0.001)), (0, *ax(t0 + 0.016)), (0, *ax(t1 + 0.004))], [ht_w, 0.042, 0.04],
          [ht_d, 0.046, 0.044], mat, segs=20, ex=2.4, per=3)
    sweep(st, [(0, base[0] - ca * 0.02, base[1] - sa * 0.02), (0, *lerp2(base, clamp, 0.5)), (0, *clamp),
               (0, clamp[0] + ca * 0.014, clamp[1] + sa * 0.014)], [w, w * 0.85, 0.05, 0.04], [d, d * 0.8, 0.04, 0.03],
          mat, segs=18, ex=3, per=4)
    sweep(st, [(-0.032, *clamp), (0.032, *clamp)], 0.044, 0.044, mat, segs=20, per=1)
    merge_piece(mb, st, coll, voxel=0.002, faces=3500, smooth=3, fillet=45)
    return clamp


# ------------------------------------------------------------------ racefietsen

# Opvulling van de buisverbindingen (iteraties van fill_concave): het kader
# krijgt royale overgangen, de vork iets minder (ruimte voor de band).
FILLET = 140
FILLET_FORK = 70

def road_common(coll, mats, RA, FA, BB, ax, frame_m, deep, cassette, rings, spoke_n, rotor, cog_x0=0.062):
    """Wielen + aandrijving voor de racefietsen; geeft (parts, info) terug."""
    o = {'tire_h': 0.0145, 'tire_w': 0.0145, 'rim_depth': deep[0], 'rim_w': 0.026, 'spokes': spoke_n,
         'cross_f': 0.0, 'cross_r': 0.5, 'rotor_r': rotor[0], 'rotor_rr': rotor[1], 'cassette': cassette,
         'cog_x0': cog_x0, 'spoke_w': (0.0024, 0.0024)}
    o.update(deep[2] if len(deep) > 2 else {})
    of = dict(o)
    wheel(coll, 'WheelF', FA, of, mats)
    orr = dict(o)
    orr['rim_depth'] = deep[1]
    wheel(coll, 'WheelB', RA, orr, mats, rear=True)
    crank, rmax = crankset(coll, BB, 0.165, rings, 1.0, mats['carbon'], mats['matte'], mats)
    pedals(coll, BB, 0.165, 'road', mats)
    return o, rmax


def road_drivetrain(parts, mats, RA, BB, rmax, cassette, cog_x0, sl, fd=True, chain_x=0.048):
    i = min(range(len(cassette)), key=lambda k: abs(cog_x0 - 0.0042 * k - chain_x))
    rc = teeth_r(cassette[i])
    rp = 0.017
    J = (RA[0] + 0.004, RA[1] - rc - 0.014 - rp)
    T = (RA[0] + 0.022, J[1] - 0.07)
    chain_loop(parts, chain_x, BB, rmax, RA, rc, J, T, rp, mats['chain'])
    rear_derailleur(parts, chain_x, RA, J, T, rp, mats, mats['matte'])
    if fd:
        a = math.radians(108)
        c = (BB[0] + (rmax + 0.014) * math.cos(a), BB[1] + (rmax + 0.014) * math.sin(a))
        t = (-math.sin(a), math.cos(a))
        beam(parts, (chain_x + 0.004, c[0] + t[0] * 0.035, c[1] + t[1] * 0.035),
             (chain_x + 0.004, c[0] - t[0] * 0.03, c[1] - t[1] * 0.03), 0.018, 0.016, mats['matte'], ex=3)
        sp = sl(0.17)
        beam(parts, (0.02, *sp), (chain_x, c[0], c[1] + 0.01), 0.02, 0.022, mats['matte'], ex=3)


def build_cinelli(coll, mats):
    FRAME = M('Frame_cinelli', 0xd65a1e, 0.22, 0.35, 1.0)
    ACC = M('Accent_cinelli', 0x2d6ed8, 0.25, 0.2, 1.0)
    DEC = M('Decal_cinelli', 0xf5f5f5, 0.35)
    RA, FA, BB = (-0.495, R), (0.495, R), (-0.09, 0.31)
    ax = Steer(FA, 73, 0.045)
    sl = seat_line(BB, 74)
    fr = MB('Frame')
    fr.mi(FRAME)
    fr.mi(ACC)
    # Licht klimkader: slanke, ronde buizen, aflopende bovenbuis, verlaagde
    # achtervork; balhoofd taps (onder breed) en naadloos door in de vorkkroon.
    T_HT0, T_HT1 = 0.395, 0.56
    HT_W, HT_D = (0.056, 0.044), (0.066, 0.05)  # (onder, boven)
    DT1 = ax(0.43)
    sweep(fr, [(0, *ax(T_HT0)), (0, *ax(0.47)), (0, *ax(T_HT1))], [HT_W[0], 0.046, HT_W[1]],
          [HT_D[0], 0.052, HT_D[1]], FRAME, segs=24, ex=2.4, per=4)
    sweep(fr, [(0, *sl(0.47)), (0, *lerp2(sl(0.47), ax(0.528), 0.55)), (0, *ax(0.528))], [0.03, 0.036, 0.044],
          [0.032, 0.034, 0.042], FRAME, segs=20, ex=2.4, per=4)
    sweep(fr, [(0, *BB), (0, *lerp2(BB, DT1, 0.5)), (0, *DT1)], [0.062, 0.054, 0.05], [0.058, 0.054, 0.058],
          FRAME, segs=24, ex=2.6, per=4)
    sweep(fr, [(0, *BB), (0, *sl(0.25)), (0, *sl(0.54))], [0.054, 0.036, 0.034], [0.05, 0.04, 0.038], FRAME,
          segs=20, ex=2.4, per=4)
    sweep(fr, [(-0.046, *BB), (0.046, *BB)], 0.05, 0.05, FRAME, segs=24, per=1)
    for sx in (-1, 1):
        sweep(fr, [(sx * 0.028, BB[0] - 0.02, BB[1] - 0.004), (sx * 0.034, BB[0] - 0.13, 0.302),
                   (sx * 0.058, -0.40, 0.322), (sx * 0.064, RA[0] + 0.012, RA[1])],
              [0.02, 0.018, 0.014, 0.012], [0.032, 0.026, 0.018, 0.016], FRAME, segs=14, per=5)
        sweep(fr, [(sx * 0.064, RA[0] + 0.012, RA[1] + 0.014), (sx * 0.05, -0.345, 0.52),
                   (sx * 0.02, sl(0.41)[0] - 0.012, sl(0.41)[1])], [0.012, 0.013, 0.017], [0.014, 0.017, 0.022], FRAME, segs=12, per=5)
        beam(fr, (sx * 0.064, RA[0] - 0.012, RA[1] - 0.004), (sx * 0.064, RA[0] + 0.03, RA[1] + 0.016),
             0.008, 0.03, FRAME, ex=3)
    fk = MB('Fork')
    fk.mi(FRAME)
    fk.mi(ACC)
    road_fork(fk, ax, FA, T_HT0, HT_W[0], HT_D[0], 0.047, FRAME, [0.028, 0.022, 0.017, 0.013],
              [0.044, 0.034, 0.025, 0.019])

    def paint(x, s, h):
        t, dist = seg_param((s, h), BB, DT1)
        if 0.10 < t < 0.24 and dist < 0.05 and abs(x) < 0.04:
            return ACC
        if s > 0.36 and 0.40 < h < 0.48 and abs(x) > 0.025:
            return ACC
        if s < -0.40 and 0.37 < h < 0.47 and abs(x) > 0.03:
            return ACC
        return None

    frame = finish_frame(fr, coll, paint=paint, fillet=FILLET)
    finish_frame(fk, coll, faces=4500, paint=paint, fillet=FILLET_FORK)
    text_decal(frame, coll, 'FIETS!', BB, DT1, 0.56, 0.036, 0.026, DEC)

    parts = MB('Parts')
    seatpost(parts, sl, 0.47, 0.655, 0.025, 0.03, mats['carbon'], ex=2.4)
    sp = sl(0.655)
    saddle(parts, sp[0] + 0.02, sp[1] + 0.045, mats['saddle'], mats['alu'])
    front = MB('Front')
    front.mi(mats['carbon'])
    hands = cockpit(front, coll, ax, T_HT1, HT_W[1], HT_D[1], 0.105, 10, mats,
                    tape=M('Tape_cinelli', 0x1b2a4a, 0.85))
    o, rmax = road_common(coll, mats, RA, FA, BB, ax, FRAME, (0.032, 0.032, {'wall': mats['tan']}),
                          [11, 12, 13, 14, 15, 17, 19, 21, 24, 27, 30], [(50, 0.048), (34, 0.04)], 24,
                          (0.08, 0.07))
    road_drivetrain(parts, mats, RA, BB, rmax, o['cassette'], o['cog_x0'], sl)
    caliper(front, FA, 0.08, 128, mats['matte'])
    caliper(parts, RA, 0.07, 32, mats['matte'])
    bottle_cage(parts, BB, DT1, 0.42, 0.054, mats['carbon'], M('Bottle_cinelli', 0xf2f2f2, 0.35))
    bottle_cage(parts, BB, sl(0.545), 0.5, 0.036, mats['carbon'], M('Bottle_cinelli2', 0x2d6ed8, 0.35))
    parts.to_object(coll)
    front.to_object(coll)
    return frame, hands, None


def build_giant(coll, mats):
    FRAME = M('Frame_giant', 0xb4703f, 0.28, 0.55, 1.0, vcol=True)
    DEC = M('Decal_giant', 0xaeb4bc, 0.3, 0.7)
    RA, FA, BB = (-0.495, R), (0.495, R), (-0.09, 0.305)
    ax = Steer(FA, 73, 0.045)
    sl = seat_line(BB, 74)
    fr = MB('Frame')
    fr.mi(FRAME)
    # Aero-kader: diepe, afgeplatte buizen; de bovenbuis wordt naar voren
    # breder en loopt vlak in het balhoofd, dat naadloos doorgaat in de kroon.
    T_HT0, T_HT1 = 0.395, 0.56
    HT_W, HT_D = (0.05, 0.042), (0.092, 0.074)  # (onder, boven)
    DT1 = ax(0.425)
    sweep(fr, [(0, *ax(T_HT0)), (0, *ax(T_HT1))], list(HT_W), list(HT_D), FRAME, segs=24, ex=2.8, per=1)
    sweep(fr, [(0, *sl(0.445)), (0, *lerp2(sl(0.445), ax(0.525), 0.5)), (0, *ax(0.525))], [0.03, 0.038, 0.05],
          [0.042, 0.036, 0.04], FRAME, segs=20, ex=2.8, per=4)
    sweep(fr, [(0, *BB), (0, *lerp2(BB, DT1, 0.5)), (0, *DT1)], [0.05, 0.044, 0.042], [0.07, 0.066, 0.07],
          FRAME, segs=24, ex=3.0, per=4)
    sweep(fr, [(0, *BB), (0, *sl(0.2)), (0, *sl(0.48))], [0.05, 0.034, 0.032], [0.056, 0.06, 0.05], FRAME,
          segs=20, ex=3.0, per=4)
    sweep(fr, [(-0.046, *BB), (0.046, *BB)], 0.048, 0.05, FRAME, segs=24, per=1)
    for sx in (-1, 1):
        sweep(fr, [(sx * 0.028, BB[0] - 0.02, BB[1] - 0.004), (sx * 0.034, BB[0] - 0.13, 0.3),
                   (sx * 0.058, -0.40, 0.322), (sx * 0.064, RA[0] + 0.012, RA[1])],
              [0.022, 0.02, 0.015, 0.012], [0.036, 0.03, 0.022, 0.018], FRAME, segs=14, ex=2.6, per=5)
        sweep(fr, [(sx * 0.064, RA[0] + 0.012, RA[1] + 0.014), (sx * 0.048, -0.33, 0.49),
                   (sx * 0.022, sl(0.31)[0] - 0.016, sl(0.31)[1])], [0.012, 0.013, 0.016], [0.02, 0.024, 0.028], FRAME, segs=12,
              ex=2.6, per=5)
        beam(fr, (sx * 0.064, RA[0] - 0.012, RA[1] - 0.004), (sx * 0.064, RA[0] + 0.03, RA[1] + 0.016),
             0.008, 0.03, FRAME, ex=3)
    fk = MB('Fork')
    fk.mi(FRAME)
    road_fork(fk, ax, FA, T_HT0, HT_W[0], HT_D[0], 0.049, FRAME, [0.024, 0.019, 0.015, 0.012],
              [0.062, 0.046, 0.032, 0.021], ex=2.8)
    frame = finish_frame(fr, coll, fillet=FILLET)
    fork = finish_frame(fk, coll, faces=4500, fillet=FILLET_FORK)
    text_decal(frame, coll, 'FIETS!', BB, DT1, 0.53, 0.05, 0.022, DEC)
    # kleurverloop: achter/boven bijna zwart, voor/onder vol (zoals de foto)
    for o in (frame, fork):
        vertex_gradient(o, lambda x, s, h: 0.07 + 0.93 * smoothstep(-0.36, 0.12, s - 0.75 * (h - 0.45)))

    parts = MB('Parts')
    seatpost(parts, sl, 0.40, 0.655, 0.022, 0.04, mats['carbon'], ex=2.6)
    sp = sl(0.655)
    saddle(parts, sp[0] + 0.02, sp[1] + 0.045, mats['saddle'], mats['carbon'], W=0.145, nose=0.04)
    # geïntegreerd stuur: aero-spacer + stuurpen + vleugelvormige bovenkant
    front = MB('Front')
    front.mi(mats['carbon'])
    hands = cockpit(front, coll, ax, T_HT1, HT_W[1], HT_D[1], 0.11, 8, mats)
    o, rmax = road_common(coll, mats, RA, FA, BB, ax, FRAME, (0.05, 0.055, {'spoke_w': (0.0014, 0.0036)}),
                          [11, 12, 13, 14, 15, 17, 19, 21, 24, 27, 30], [(52, 0.048), (36, 0.04)], 24,
                          (0.08, 0.07))
    road_drivetrain(parts, mats, RA, BB, rmax, o['cassette'], o['cog_x0'], sl)
    caliper(front, FA, 0.08, 128, mats['matte'])
    caliper(parts, RA, 0.07, 32, mats['matte'])
    bottle_cage(parts, BB, DT1, 0.42, 0.07, mats['carbon'], M('Bottle_giant', 0x1d1e22, 0.4))
    parts.to_object(coll)
    front.to_object(coll)
    return frame, hands, None


def mtb_common(coll, mats, RA, FA, BB, parts, tire, rotor, rim_m=None):
    o = {'tire_h': 0.026, 'tire_w': 0.0285, 'knob': 0.006, 'rim_depth': 0.022, 'rim_w': 0.032, 'spokes': 28,
         'cross_f': 0.5, 'cross_r': 0.5, 'rotor_r': rotor[0], 'rotor_rr': rotor[1],
         'cassette': [10, 12, 14, 16, 18, 21, 24, 28, 33, 39, 45, 51], 'cog_x0': 0.066, 'chain_k': MTB_K,
         'spoke_m': mats['matte'], 'rim_m': rim_m or mats['carbon']}
    o.update(tire)
    wheel(coll, 'WheelF', FA, o, mats)
    wheel(coll, 'WheelB', RA, o, mats, rear=True)
    L = 0.155
    crank, rmax = crankset(coll, BB, L, [(32, 0.05)], MTB_K, mats['carbon'], mats['matte'], mats)
    pedals(coll, BB, L, 'flat', mats)
    cogs = o['cassette']
    i = min(range(len(cogs)), key=lambda k: abs(o['cog_x0'] - 0.0042 * k - 0.05))
    rc = teeth_r(cogs[i], MTB_K)
    rp = 0.016
    J = (RA[0] + 0.006, RA[1] - rc - 0.016 - rp)
    T = (RA[0] + 0.03, J[1] - 0.1)
    chain_loop(parts, 0.05, BB, rmax, RA, rc, J, T, rp, mats['chain'])
    rear_derailleur(parts, 0.05, RA, J, T, rp, mats, mats['matte'])
    return o


def build_hardtail(coll, mats):
    FRAME = M('Frame_hardtail', 0x2f3f9e, 0.22, 0.45, 1.0)
    DEC = M('Decal_hardtail', 0xe9ecf2, 0.35, 0.3)
    RA, FA, BB = (-0.52, R), (0.52, R), (-0.125, 0.31)
    ax = Steer(FA, 69, 0.04)
    sl = seat_line(BB, 75)
    fr = MB('Frame')
    fr.mi(FRAME)
    # Carbon hardtail: taps balhoofd waar boven- en onderbuis breed in
    # uitlopen, alle verbindingen opgevuld (fillet).
    T_HT0, T_HT1 = 0.495, 0.61
    HT_W, HT_D = (0.062, 0.05), (0.068, 0.054)  # (onder, boven)
    DT1 = ax(0.525)
    sweep(fr, [(0, *ax(T_HT0)), (0, *ax(0.56)), (0, *ax(T_HT1))], [HT_W[0], 0.052, HT_W[1]],
          [HT_D[0], 0.056, HT_D[1]], FRAME, segs=24, ex=2.4, per=4)
    sweep(fr, [(0, *sl(0.40)), (0, *lerp2(sl(0.40), ax(0.588), 0.5)), (0, *ax(0.588))], [0.036, 0.038, 0.048],
          [0.04, 0.04, 0.046], FRAME, segs=20, ex=2.4, per=4)
    sweep(fr, [(0, *BB), (0, *lerp2(BB, DT1, 0.5)), (0, *DT1)], [0.064, 0.056, 0.056], [0.064, 0.06, 0.066],
          FRAME, segs=24, ex=2.6, per=4)
    sweep(fr, [(0, *BB), (0, *sl(0.22)), (0, *sl(0.44))], [0.054, 0.036, 0.036], [0.056, 0.04, 0.038], FRAME,
          segs=20, ex=2.4, per=4)
    sweep(fr, [(-0.046, *BB), (0.046, *BB)], 0.05, 0.05, FRAME, segs=24, per=1)
    ss = sl(0.385)
    for sx in (-1, 1):
        sweep(fr, [(sx * 0.028, BB[0] - 0.02, BB[1] - 0.006), (sx * 0.036, BB[0] - 0.10, 0.3),
                   (sx * 0.064, -0.42, 0.322), (sx * 0.07, RA[0] + 0.012, RA[1])],
              [0.024, 0.02, 0.016, 0.014], [0.034, 0.026, 0.02, 0.018], FRAME, segs=14, per=5)
        sweep(fr, [(sx * 0.07, RA[0] + 0.012, RA[1] + 0.016), (sx * 0.05, -0.37, 0.52),
                   (sx * 0.011, ss[0] - 0.006, ss[1])], [0.012, 0.013, 0.018], [0.016, 0.017, 0.024], FRAME,
              segs=12, per=5)
        beam(fr, (sx * 0.07, RA[0] - 0.014, RA[1] - 0.006), (sx * 0.07, RA[0] + 0.03, RA[1] + 0.018),
             0.009, 0.034, FRAME, ex=3)
    frame = finish_frame(fr, coll, fillet=FILLET)
    text_decal(frame, coll, 'FIETS!', BB, DT1, 0.55, 0.04, 0.028, DEC)

    parts = MB('Parts')
    seatpost(parts, sl, 0.42, 0.657, 0.0309, 0.0309, mats['carbon'])
    sweep(parts, [(0, *sl(0.425)), (0, *sl(0.445))], 0.042, 0.044, mats['matte'], segs=16, per=1)
    sp = sl(0.657)
    saddle(parts, sp[0] + 0.018, sp[1] + 0.044, mats['saddle'], mats['alu'], L=0.26, W=0.13)
    front = MB('Front')
    susp_fork(front, coll, ax, T_HT0 - 0.02, 0.057, 0.0145, 0.0195, mats, T_HT0, HT_W[0], HT_D[0])
    clamp = mtb_stem(front, coll, ax, T_HT1, 0.665, 0.07, 11, mats['matte'], HT_W[1], HT_D[1], 0.036, 0.04)
    hands = flat_bar(front, clamp, mats, half=0.36, rise=0.015)
    mtb_common(coll, mats, RA, FA, BB, parts, {'wall': mats['tan']}, (0.082, 0.072))
    caliper(front, FA, 0.082, 118, mats['matte'], x=-0.05)
    caliper(parts, RA, 0.072, 40, mats['matte'], x=-0.05)
    parts.to_object(coll)
    front.to_object(coll)
    return frame, hands, None


def build_fullsus(coll, mats):
    FRAME = M('Frame_fullsus', 0x2f8fd8, 0.6, 0.0, 0.0)
    SHADE = M('FrameShade_fullsus', 0x1d5a92, 0.6, 0.0, 0.0)
    RA, FA, BB = (-0.545, R), (0.545, R), (-0.145, 0.30)
    ax = Steer(FA, 65.5, 0.044)
    sl = seat_line(BB, 76)
    fr = MB('Frame')
    fr.mi(FRAME)
    fr.mi(mats['carbon'])
    # Carbon voordriehoek uit één stuk (opgevulde verbindingen), taps
    # balhoofd; de achterbouw is een eigen stuk (scharniert op de links).
    T_HT0, T_HT1 = 0.53, 0.635
    HT_W, HT_D = (0.064, 0.052), (0.072, 0.058)  # (onder, boven)
    DT1 = ax(0.562)
    sweep(fr, [(0, *ax(T_HT0)), (0, *ax(0.59)), (0, *ax(T_HT1))], [HT_W[0], 0.054, HT_W[1]],
          [HT_D[0], 0.06, HT_D[1]], FRAME, segs=24, ex=2.4, per=4)
    TT0, TT1 = sl(0.38), ax(0.612)
    sweep(fr, [(0, *TT0), (0, *lerp2(TT0, TT1, 0.45)), (0, *TT1)], [0.04, 0.042, 0.05], [0.05, 0.05, 0.05],
          FRAME, segs=20, ex=2.4, per=4)
    sweep(fr, [(0, *BB), (0, *lerp2(BB, DT1, 0.5)), (0, *DT1)], [0.066, 0.058, 0.058], [0.07, 0.066, 0.07],
          FRAME, segs=24, ex=2.6, per=4)
    sweep(fr, [(0, *BB), (0, *sl(0.2)), (0, *sl(0.43))], [0.052, 0.04, 0.04], [0.056, 0.046, 0.044], FRAME,
          segs=20, ex=2.4, per=4)
    sweep(fr, [(-0.046, *BB), (0.046, *BB)], 0.052, 0.052, FRAME, segs=24, per=1)
    # schokbreker-steun vanaf de bovenbuis en lug voor de onderste link
    st_top = lerp2(TT0, TT1, 0.22)
    sweep(fr, [(0, *st_top), (0, -0.14, 0.635)], 0.036, [0.04, 0.032], FRAME, segs=16, ex=2.6, per=1)
    sweep(fr, [(0, *BB), (0, -0.10, 0.37)], 0.05, 0.04, FRAME, segs=16, ex=2.6, per=1)
    for sx in (-1, 1):
        sweep(fr, [(sx * 0.036, -0.205, 0.335), (sx * 0.06, -0.40, 0.33), (sx * 0.075, RA[0] + 0.012, RA[1])],
              [0.02, 0.018, 0.014], [0.042, 0.03, 0.022], FRAME, segs=14, ex=2.6, per=5)
        sweep(fr, [(sx * 0.075, RA[0] + 0.012, RA[1] + 0.016), (sx * 0.056, -0.40, 0.50),
                   (sx * 0.034, -0.27, 0.6)], [0.013, 0.016, 0.02], [0.018, 0.024, 0.03], FRAME, segs=12,
              ex=2.4, per=5)
        beam(fr, (sx * 0.075, RA[0] - 0.014, RA[1] - 0.006), (sx * 0.075, RA[0] + 0.03, RA[1] + 0.02),
             0.01, 0.036, FRAME, ex=3)

    def paint(x, s, h):
        if abs(x) > 0.024 and h < 0.40 and s < -0.19:
            return mats['carbon']
        return None

    frame = finish_frame(fr, coll, paint=paint, fillet=FILLET)
    text_decal(frame, coll, 'FIETS!', BB, DT1, 0.56, 0.044, 0.03, SHADE)

    parts = MB('Parts')
    # dropper: zwarte buitenbuis + gouden binnenpoot
    sweep(parts, [(0, *sl(0.36)), (0, *sl(0.50))], 0.036, 0.036, mats['matte'], segs=18, per=1)
    sweep(parts, [(0, *sl(0.495)), (0, *sl(0.645))], 0.0309, 0.0309, mats['gold'], segs=18, per=1)
    sweep(parts, [(0, *sl(0.49)), (0, *sl(0.505))], 0.04, 0.04, mats['matte'], segs=18, per=1)
    c = sl(0.655)
    beam(parts, (0, c[0] - 0.03, c[1]), (0, c[0] + 0.03, c[1]), 0.05, 0.02, mats['matte'], ex=4)
    saddle(parts, c[0] + 0.018, c[1] + 0.043, mats['saddle'], mats['alu'], L=0.26, W=0.14)
    front = MB('Front')
    susp_fork(front, coll, ax, T_HT0 - 0.02, 0.062, 0.0163, 0.022, mats, T_HT0, HT_W[0], HT_D[0])
    clamp = mtb_stem(front, coll, ax, T_HT1, 0.695, 0.045, 2, mats['matte'], HT_W[1], HT_D[1], 0.04, 0.04)
    hands = flat_bar(front, clamp, mats, half=0.37, rise=0.03, grip_m=M('Grip_fullsus', 0x2aa7e0, 0.8))
    # schokdemper (piggyback) tussen steun en onderste link
    Ts, Bs = (-0.14, 0.635), (-0.125, 0.378)
    u = ((Bs[0] - Ts[0]), (Bs[1] - Ts[1]))
    Lsh = math.hypot(*u)
    u = (u[0] / Lsh, u[1] / Lsh)

    def at(t):
        return (Ts[0] + u[0] * t, Ts[1] + u[1] * t)

    tube(parts, [(0, *at(0.012)), (0, *at(0.12))], 0.022, mats['matte'], segs=20, per=1)
    tube(parts, [(0, *at(0.115)), (0, *at(0.165))], 0.0125, mats['gold'], segs=16, per=1)
    tube(parts, [(0, *at(0.16)), (0, *at(Lsh - 0.012))], 0.019, mats['matte'], segs=18, per=1)
    tube(parts, [(0.03, *at(0.02)), (0.03, *at(0.11))], 0.013, mats['matte'], segs=14, per=1)
    beam(parts, (0.004, *at(0.03)), (0.026, *at(0.03)), 0.012, 0.016, mats['matte'], ex=3)
    for p in (Ts, Bs):
        cyl_x(parts, p, -0.014, 0.014, 0.011, mats['alu'], segs=14)
    # links: bovenste (zitbuis ↔ zitschoren) en onderste (lug ↔ liggende schoren)
    for sx in (-1, 1):
        beam(parts, (sx * 0.034, -0.27, 0.6), (sx * 0.03, -0.205, 0.628), 0.01, 0.036, mats['matte'], ex=4)
        beam(parts, (sx * 0.036, -0.10, 0.37), (sx * 0.036, -0.205, 0.335), 0.01, 0.04, mats['matte'], ex=4)
    for p in ((-0.27, 0.6), (-0.205, 0.628), (-0.10, 0.37), (-0.205, 0.335)):
        cyl_x(parts, p, -0.044, 0.044, 0.008, mats['alu'], segs=12)
    mtb_common(coll, mats, RA, FA, BB, parts, {'tire_h': 0.028, 'tire_w': 0.031, 'rim_m': mats['carbon']},
               (0.092, 0.082))
    caliper(front, FA, 0.092, 118, mats['matte'], x=-0.052)
    caliper(parts, RA, 0.082, 40, mats['matte'], x=-0.05)
    parts.to_object(coll)
    front.to_object(coll)
    return frame, hands, None


def build_cx(coll, mats):
    """Veldritfiets: racegeometrie met hoger trapas (0,32 m) en slappere balhoek (71,5 graden),
    schijfremmen, 33 mm noppenbanden met tan zijwand, 1x aandrijving, geen bidonhouders."""
    FRAME = M('Frame_cx', 0xc23b22, 0.26, 0.35, 1.0)
    RA, FA, BB = (-0.490, R), (0.490, R), (-0.085, 0.32)
    ax = Steer(FA, 71.5, 0.048)
    sl = seat_line(BB, 73.5)
    fr = MB('Frame')
    fr.mi(FRAME)
    T_HT0, T_HT1 = 0.40, 0.55
    HT_W, HT_D = (0.056, 0.044), (0.064, 0.05)  # (onder, boven)
    DT1 = ax(0.432)
    sweep(fr, [(0, *ax(T_HT0)), (0, *ax(0.47)), (0, *ax(T_HT1))], [HT_W[0], 0.046, HT_W[1]],
          [HT_D[0], 0.052, HT_D[1]], FRAME, segs=24, ex=2.4, per=4)
    # bovenbuis: breed en plat aan de onderkant (schouderen), breder naar het balhoofd
    sweep(fr, [(0, *sl(0.50)), (0, *lerp2(sl(0.50), ax(0.52), 0.55)), (0, *ax(0.52))], [0.034, 0.038, 0.044],
          [0.034, 0.034, 0.042], FRAME, segs=20, ex=2.6, per=4)
    sweep(fr, [(0, *BB), (0, *lerp2(BB, DT1, 0.5)), (0, *DT1)], [0.06, 0.054, 0.05], [0.058, 0.054, 0.058],
          FRAME, segs=24, ex=2.6, per=4)
    sweep(fr, [(0, *BB), (0, *sl(0.25)), (0, *sl(0.55))], [0.05, 0.034, 0.034], [0.05, 0.038, 0.036], FRAME,
          segs=20, per=4)
    sweep(fr, [(-0.046, *BB), (0.046, *BB)], 0.046, 0.046, FRAME, segs=24, per=1)
    for sx in (-1, 1):
        # kettingstag: hoog en ruim voor de 33 mm band
        sweep(fr, [(sx * 0.028, BB[0] - 0.02, BB[1] - 0.004), (sx * 0.036, BB[0] - 0.13, 0.318),
                   (sx * 0.062, -0.40, 0.335), (sx * 0.066, RA[0] + 0.012, RA[1])],
              [0.02, 0.018, 0.014, 0.012], [0.03, 0.024, 0.018, 0.016], FRAME, segs=14, per=5)
        sweep(fr, [(sx * 0.066, RA[0] + 0.012, RA[1] + 0.014), (sx * 0.052, -0.36, 0.57),
                   (sx * 0.02, sl(0.50)[0] - 0.012, sl(0.50)[1])], [0.012, 0.013, 0.016], [0.014, 0.016, 0.02], FRAME, segs=12, per=5)
        beam(fr, (sx * 0.066, RA[0] - 0.012, RA[1] - 0.004), (sx * 0.066, RA[0] + 0.03, RA[1] + 0.016),
             0.008, 0.03, FRAME, ex=3)
    fk = MB('Fork')
    fk.mi(FRAME)
    # brede vork voor de 33 mm noppenband
    road_fork(fk, ax, FA, T_HT0, HT_W[0], HT_D[0], 0.052, FRAME, [0.028, 0.022, 0.018, 0.014],
              [0.044, 0.034, 0.026, 0.02])

    frame = finish_frame(fr, coll, fillet=FILLET)
    finish_frame(fk, coll, faces=4500, fillet=FILLET_FORK)

    parts = MB('Parts')
    seatpost(parts, sl, 0.47, 0.655, 0.025, 0.03, mats['carbon'], ex=2.4)
    sp = sl(0.655)
    saddle(parts, sp[0] + 0.02, sp[1] + 0.045, mats['saddle'], mats['alu'])
    front = MB('Front')
    front.mi(mats['carbon'])
    hands = cockpit(front, coll, ax, T_HT1, HT_W[1], HT_D[1], 0.095, 8, mats, tape=M('Tape_cx', 0x1b1d22, 0.85))
    # 700c x 33 mm: noppenband met tan zijwand, 40T-blad, 11-42 cassette
    o = {'tire_h': 0.017, 'tire_w': 0.0165, 'knob': 0.006, 'rim_depth': 0.03, 'rim_w': 0.026, 'spokes': 28,
         'cross_f': 0.0, 'cross_r': 0.5, 'rotor_r': 0.08, 'rotor_rr': 0.07,
         'cassette': [11, 13, 15, 17, 19, 21, 24, 28, 32, 36, 42], 'cog_x0': 0.062,
         'spoke_w': (0.0024, 0.0024), 'wall': mats['tan']}
    wheel(coll, 'WheelF', FA, dict(o), mats)
    wheel(coll, 'WheelB', RA, dict(o), mats, rear=True)
    crank, rmax = crankset(coll, BB, 0.170, [(40, 0.048)], 1.0, mats['carbon'], mats['matte'], mats)
    pedals(coll, BB, 0.170, 'road', mats)
    road_drivetrain(parts, mats, RA, BB, rmax, o['cassette'], o['cog_x0'], sl, fd=False)
    # schijfremklauwen links (-x): voor op de vorkpoot, achter op de kettingstag
    for c, rr in ((FA, 0.08), (RA, 0.07)):
        a = math.radians(128 if c is FA else 32)
        beam(front if c is FA else parts, (-0.052, c[0] + rr * math.cos(a), c[1] + rr * math.sin(a)),
             (-0.04, c[0] + (rr - 0.02) * math.cos(a), c[1] + (rr - 0.02) * math.sin(a)),
             0.016, 0.03, mats['matte'], ex=3)
    parts.to_object(coll)
    front.to_object(coll)
    return frame, hands, None


BUILDERS = {
    'cinelli': build_cinelli,
    'giant': build_giant,
    'hardtail': build_hardtail,
    'fullsus': build_fullsus,
    'cx': build_cx,
}


# ------------------------------------------------------------------ scène, export, render

def reset():
    sc = bpy.context.scene
    coll = bpy.data.collections.get('Bike')
    if coll is None:
        coll = bpy.data.collections.new('Bike')
        sc.collection.children.link(coll)
    for o in list(coll.objects):
        bpy.data.objects.remove(o)
    for me in list(bpy.data.meshes):
        if me.users == 0:
            bpy.data.meshes.remove(me)
    for cu in list(bpy.data.curves):
        if cu.users == 0:
            bpy.data.curves.remove(cu)
    for o in sc.objects:  # standaardscène (Cube/Light) niet meerenderen
        if o.users_collection and coll not in o.users_collection and o.type in ('MESH', 'LIGHT'):
            o.hide_render = True
            o.hide_set(True)
    return coll


def export_glb(coll, path):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    for o in bpy.context.view_layer.objects:
        o.select_set(False)
    for o in coll.objects:
        o.select_set(True)
    bpy.ops.export_scene.gltf(
        filepath=path, export_format='GLB', use_selection=True, export_apply=True, export_yup=True,
        export_extras=True, export_cameras=False, export_lights=False, export_texcoords=False,
        export_normals=True, export_vertex_color='ACTIVE', export_animations=False)


def render(path, view, focus_h=0.55, scale=1.8):
    sc = bpy.context.scene
    cam = bpy.data.objects.get('BikeCam')
    if cam is None:
        cam = bpy.data.objects.new('BikeCam', bpy.data.cameras.new('BikeCam'))
        sc.collection.objects.link(cam)
    sun = bpy.data.objects.get('BikeSun')
    if sun is None:
        ld = bpy.data.lights.new('BikeSun', 'SUN')
        ld.energy = 3.5
        ld.angle = math.radians(8)
        sun = bpy.data.objects.new('BikeSun', ld)
        sc.collection.objects.link(sun)
        sun.rotation_euler = (math.radians(40), math.radians(10), math.radians(60))
    if sc.world is None:
        sc.world = bpy.data.worlds.new('World')
    sc.world.use_nodes = True
    bg = sc.world.node_tree.nodes.get('Background')
    bg.inputs[0].default_value = (0.82, 0.83, 0.85, 1)
    bg.inputs[1].default_value = 0.9
    if view == 'side':
        cam.data.type = 'ORTHO'
        cam.data.ortho_scale = scale
        # vanaf rechts (aandrijfkant), voorwiel rechts in beeld zoals op de foto's
        cam.location = (-3.0, 0.0, focus_h + 0.05)
        cam.rotation_euler = (math.radians(90), 0, math.radians(-90))
    else:
        cam.data.type = 'PERSP'
        cam.data.lens = 50
        loc = Vector((-2.0, -2.1, 1.25)) if view == '34' else Vector((2.0, -2.1, 1.25))
        tgt = Vector((0, 0, focus_h))
        cam.location = loc
        cam.rotation_euler = (tgt - loc).to_track_quat('-Z', 'Y').to_euler()
    sc.camera = cam
    sc.render.resolution_x = 1600
    sc.render.resolution_y = 900
    sc.render.film_transparent = False
    sc.view_settings.view_transform = 'Standard'
    sc.render.image_settings.file_format = 'PNG'
    sc.render.filepath = path
    bpy.ops.render.render(write_still=True)


def run(ids=None, export=True, render_dir=None, views=('side', '34')):
    mats = common_mats()
    out = {}
    for bid in ids or list(BUILDERS):
        coll = reset()
        frame, hands, elbows = BUILDERS[bid](coll, mats)
        # glTF-coördinaten (x, y=h, z=s) — het spel leest ze uit node.userData
        frame['hands'] = [round(hands[0], 4), round(hands[1], 4), round(hands[2], 4)]
        if elbows:
            frame['elbows'] = [round(v, 4) for v in elbows]
        cs, top = _SADDLE['pos']
        frame['saddle'] = [0.0, round(top, 4), round(cs, 4)]
        # stuuras: punt (ter hoogte van de vooras) + eenheidsrichting omhoog
        st = _STEER['ax']
        frame['steer'] = [0.0, round(st.P0[1], 4), round(st.P0[0], 4), 0.0, round(st.d[1], 5), round(st.d[0], 5)]
        stats = {o.name: len(o.data.polygons) for o in coll.objects if o.type == 'MESH'}
        if export:
            path = os.path.join(OUT_DIR, bid + '.glb')
            export_glb(coll, path)
            stats['bytes'] = os.path.getsize(path)
        if render_dir:
            for v in views:
                render(os.path.join(render_dir, f'{bid}_{v}.png'), v)
        out[bid] = stats
    return out


if __name__ == '__main__':
    print(run(**globals().get('RUN_ARGS', {})))
