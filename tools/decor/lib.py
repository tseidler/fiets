"""Gedeelde bouwstenen voor het decor (publiek, campers, gebouwen, beplanting).

Alle decor-scripts bouwen in Blender-coördinaten met deze afspraak:
  +X = VOORKANT van het object (naar de weg toe; gevel, luifel, gezicht)
  +Y = langs de weg, +Z = omhoog, eenheden in meters, grond op Z = 0.
De glTF-export (+Y up) maakt daar spelcoördinaten van: (x, y, z)_spel =
(X, Z, -Y). In het spel staat de voorkant dus op +x; src/world.js draait een
object aan de rechterkant van de weg (x > 0) een halve slag om.

Kleur zit in vertexkleuren (attribuut 'Col', lineair), niet in materialen:
een object heeft hooguit een paar materialen, één per soort oppervlak
(KINDS: mat, glans, glas, metaal, emissie). Dat houdt het aantal draw calls in
het spel laag en maakt instancing mogelijk.
"""
import math
import os
import random

import bmesh
import bpy
from mathutils import Matrix, Vector, noise

try:
    HERE = os.path.dirname(os.path.abspath(__file__))
except NameError:
    HERE = os.getcwd()
OUT_DIR = os.path.normpath(os.path.join(HERE, '..', '..', 'public', 'models', 'decor'))

# soort oppervlak → (ruwheid, metallic, emissie)
KINDS = {
    'mat': (0.9, 0.0, 0.0),
    'satin': (0.6, 0.0, 0.0),
    'gloss': (0.3, 0.0, 0.0),
    'glass': (0.08, 0.0, 0.0),
    'metal': (0.35, 1.0, 0.0),
    'glow': (0.5, 0.0, 1.5),
}


def lin(c):
    """Hex (0xRRGGBB) of (r, g, b) in sRGB 0..1 → lineaire (r, g, b)."""
    if isinstance(c, int):
        c = (((c >> 16) & 255) / 255, ((c >> 8) & 255) / 255, (c & 255) / 255)
    return tuple(((v + 0.055) / 1.055) ** 2.4 if v > 0.04045 else v / 12.92 for v in c)


def shade(c, f):
    """Hexkleur lichter (f > 1) of donkerder (f < 1) maken; geeft een hex terug."""
    r, g, b = ((c >> 16) & 255, (c >> 8) & 255, c & 255)
    if f >= 1:
        k = f - 1
        r, g, b = (int(v + (255 - v) * min(k, 1)) for v in (r, g, b))
    else:
        r, g, b = (int(v * f) for v in (r, g, b))
    return (r << 16) | (g << 8) | b


def mix(a, b, t):
    ca = [((a >> s) & 255) for s in (16, 8, 0)]
    cb = [((b >> s) & 255) for s in (16, 8, 0)]
    r, g, bb = (int(x + (y - x) * t) for x, y in zip(ca, cb))
    return (r << 16) | (g << 8) | bb


_MATS = {}


def kind_mat(kind):
    """Eén gedeeld materiaal per soort: vertexkleur 'Col' → Base Color."""
    if kind in _MATS and _MATS[kind].name in bpy.data.materials:
        return _MATS[kind]
    rough, metal, emit = KINDS[kind]
    m = bpy.data.materials.new('Decor_' + kind)
    m.use_nodes = True
    nt = m.node_tree
    b = next(n for n in nt.nodes if n.type == 'BSDF_PRINCIPLED')
    a = nt.nodes.new('ShaderNodeVertexColor')
    a.layer_name = 'Col'
    nt.links.new(a.outputs['Color'], b.inputs['Base Color'])
    b.inputs['Roughness'].default_value = rough
    b.inputs['Metallic'].default_value = metal
    if emit:
        nt.links.new(a.outputs['Color'], b.inputs['Emission Color'])
        b.inputs['Emission Strength'].default_value = emit
    _MATS[kind] = m
    return m


class MB:
    """Verzamelt geometrie in één bmesh; per vlak een kleur en een soort.

    Alle primitieven nemen een kleur `c` (hex, of functie (centrum) → hex) en
    een soort `k` (sleutel van KINDS). `xf` is een optionele Matrix die op
    alles wordt toegepast wat daarna wordt toegevoegd (push/pop)."""

    def __init__(self, name):
        self.name = name
        self.bm = bmesh.new()
        self.cols = {}   # face index → lineaire kleur
        self.kinds = []  # volgorde van gebruikte soorten → material_index
        self.stack = [Matrix.Identity(4)]

    # -- transform-stapel
    @property
    def xf(self):
        return self.stack[-1]

    def push(self, m):
        self.stack.append(self.stack[-1] @ m)
        return self

    def pop(self):
        self.stack.pop()
        return self

    def at(self, loc=(0, 0, 0), rz=0.0, rx=0.0, ry=0.0, s=1.0):
        """Push translatie + rotatie (graden; volgorde Z·Y·X) + schaal."""
        m = (Matrix.Translation(Vector(loc)) @ Matrix.Rotation(math.radians(rz), 4, 'Z')
             @ Matrix.Rotation(math.radians(ry), 4, 'Y') @ Matrix.Rotation(math.radians(rx), 4, 'X'))
        if s != 1.0:
            m = m @ (Matrix.Scale(s, 4) if not isinstance(s, (tuple, list))
                     else Matrix.Diagonal((*s, 1.0)))
        return self.push(m)

    # -- basis
    def v(self, p):
        return self.bm.verts.new(self.xf @ Vector(p))

    def face(self, verts, c, k='mat', smooth=False):
        try:
            f = self.bm.faces.new(verts)
        except ValueError:
            return None
        if k not in self.kinds:
            self.kinds.append(k)
        f.material_index = self.kinds.index(k)
        f.smooth = smooth
        if callable(c):
            cen = sum((vv.co for vv in verts), Vector()) / len(verts)
            c = c(cen)
        self.cols[f] = lin(c)
        return f

    def merge(self, dist=0.0005):
        bmesh.ops.remove_doubles(self.bm, verts=self.bm.verts[:], dist=dist)

    def to_object(self, coll, parent=None, loc=None):
        bm = self.bm
        bm.faces.ensure_lookup_table()
        cols = [(f, self.cols.get(f, (1, 1, 1))) for f in bm.faces]
        me = bpy.data.meshes.new(self.name)
        # kleuren via een tijdelijke laag zodat de mapping de to_mesh overleeft
        lay = bm.loops.layers.float_color.new('Col')
        for f, c in cols:
            for lp in f.loops:
                lp[lay] = (*c, 1.0)
        bm.to_mesh(me)
        bm.free()
        for k in self.kinds:
            me.materials.append(kind_mat(k))
        if 'Col' in me.color_attributes:
            me.color_attributes.active_color = me.color_attributes['Col']
            # ook als render-kleur, anders exporteert glTF een witte COLOR_0
            me.color_attributes.default_color_name = 'Col'
        o = bpy.data.objects.new(self.name, me)
        coll.objects.link(o)
        if parent is not None:
            o.parent = parent
        if loc is not None:
            o.location = loc
        return o


# ------------------------------------------------------------------ primitieven

def box(mb, c0, c1, c, k='mat', top=None, smooth=False):
    """As-uitgelijnd blok van hoek c0 tot c1 (in de huidige transform).
    top = andere kleur voor het bovenvlak (bijv. dakrand)."""
    x0, y0, z0 = c0
    x1, y1, z1 = c1
    P = [mb.v(p) for p in ((x0, y0, z0), (x1, y0, z0), (x1, y1, z0), (x0, y1, z0),
                           (x0, y0, z1), (x1, y0, z1), (x1, y1, z1), (x0, y1, z1))]
    for idx in ((0, 3, 2, 1), (0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)):
        mb.face([P[i] for i in idx], c, k, smooth)
    mb.face([P[i] for i in (4, 5, 6, 7)], top if top is not None else c, k, smooth)


def cbox(mb, center, size, c, k='mat', top=None):
    """Blok rond een middelpunt met afmetingen (sx, sy, sz)."""
    cx, cy, cz = center
    sx, sy, sz = size
    box(mb, (cx - sx / 2, cy - sy / 2, cz - sz / 2), (cx + sx / 2, cy + sy / 2, cz + sz / 2), c, k, top)


def _frame(d):
    d = d.normalized()
    ref = Vector((0, 0, 1)) if abs(d.z) < 0.95 else Vector((1, 0, 0))
    u = d.cross(ref).normalized()
    w = d.cross(u).normalized()
    return u, w


def cyl(mb, p0, p1, r0, r1=None, c=0xffffff, k='mat', segs=12, caps=(True, True), smooth=True, ex=2.0, ry=None):
    """Cilinder/kegel van p0 naar p1. ex > 2 = afgeronde rechthoek-doorsnede;
    ry = afwijkende straal in de tweede richting (ovaal)."""
    if r1 is None:
        r1 = r0
    tube(mb, [p0, p1], [r0, r1], c, k, segs, caps, smooth, ex, ry=None if ry is None else [ry * r0 / max(r0, 1e-6), ry * r1 / max(r0, 1e-6)])


def tube(mb, pts, radii, c, k='mat', segs=10, caps=(True, True), smooth=True, ex=2.0, ry=None, twist_ref=None):
    """Buis langs een pad (lijst punten), straal per punt (of één getal).
    ry = lijst/getal voor de straal in de tweede richting (ovale doorsnede)."""
    pts = [Vector(p) for p in pts]
    n = len(pts)
    if not isinstance(radii, (list, tuple)):
        radii = [radii] * n
    if ry is None:
        ry = radii
    elif not isinstance(ry, (list, tuple)):
        ry = [ry] * n
    rings = []
    prev_u = None
    for i, p in enumerate(pts):
        d = pts[min(i + 1, n - 1)] - pts[max(i - 1, 0)]
        if twist_ref is not None:
            ref = Vector(twist_ref)
            u = d.cross(ref).normalized()
            w = d.normalized().cross(u).normalized()
        elif prev_u is None:
            u, w = _frame(d)
        else:  # parallel transport: geen draaiing langs het pad
            dn = d.normalized()
            u = (prev_u - dn * prev_u.dot(dn)).normalized()
            w = dn.cross(u).normalized()
        prev_u = u
        ring = []
        for j in range(segs):
            a = 2 * math.pi * j / segs + math.pi / segs
            ca, sa = math.cos(a), math.sin(a)
            cx = math.copysign(abs(ca) ** (2 / ex), ca)
            cy = math.copysign(abs(sa) ** (2 / ex), sa)
            ring.append(mb.v(p + u * (radii[i] * cx) + w * (ry[i] * cy)))
        rings.append(ring)
    for a, b in zip(rings, rings[1:]):
        for j in range(segs):
            mb.face((a[j], a[(j + 1) % segs], b[(j + 1) % segs], b[j]), c, k, smooth)
    if caps[0] and radii[0] > 1e-5:
        mb.face(rings[0][::-1], c, k, False)
    if caps[1] and radii[-1] > 1e-5:
        mb.face(rings[-1], c, k, False)


def lathe(mb, prof, c, k='mat', segs=16, smooth=True, center=(0, 0, 0), close=True, sx=1.0, sy=1.0):
    """Omwentelingslichaam rond de Z-as: prof = [(straal, z)] van onder naar
    boven. c mag een functie zijn. Straal 0 aan de uiteinden sluit netjes."""
    cx, cy, cz = center
    rings = []
    for r, z in prof:
        if r < 1e-6:
            rings.append([mb.v((cx, cy, cz + z))])
        else:
            rings.append([mb.v((cx + r * sx * math.cos(2 * math.pi * j / segs),
                                cy + r * sy * math.sin(2 * math.pi * j / segs), cz + z)) for j in range(segs)])
    for a, b in zip(rings, rings[1:]):
        if len(a) == 1 and len(b) == 1:
            continue
        if len(a) == 1:
            for j in range(segs):
                mb.face((a[0], b[(j + 1) % segs], b[j]), c, k, smooth)
        elif len(b) == 1:
            for j in range(segs):
                mb.face((a[j], a[(j + 1) % segs], b[0]), c, k, smooth)
        else:
            for j in range(segs):
                mb.face((a[j], a[(j + 1) % segs], b[(j + 1) % segs], b[j]), c, k, smooth)
    if close:
        if len(rings[0]) > 1:
            mb.face(rings[0][::-1], c, k, False)
        if len(rings[-1]) > 1:
            mb.face(rings[-1], c, k, False)


def sphere(mb, center, r, c, k='mat', segs=12, rings=8, smooth=True, sz=None):
    """(Ellipsoïde) bol: r = straal of (rx, ry, rz)."""
    rx, ry, rz = (r, r, r if sz is None else sz) if not isinstance(r, (tuple, list)) else r
    prof = [(math.sin(math.pi * i / rings), -math.cos(math.pi * i / rings)) for i in range(rings + 1)]
    prof = [(a, b * rz) for a, b in prof]
    lathe(mb, prof, c, k, segs, smooth, center, close=False, sx=rx, sy=ry)


def extrude(mb, poly, a0, a1, c, k='mat', axis='y', side_c=None):
    """2D-polygoon geëxtrudeerd langs een as. axis='y': poly = [(x, z)],
    axis='x': poly = [(y, z)], axis='z': poly = [(x, y)]. side_c = kleur
    van de zijvlakken (standaard c)."""
    def P(u, w, t):
        if axis == 'y':
            return (u, t, w)
        if axis == 'x':
            return (t, u, w)
        return (u, w, t)
    A = [mb.v(P(u, w, a0)) for u, w in poly]
    B = [mb.v(P(u, w, a1)) for u, w in poly]
    n = len(poly)
    # oriëntatie: normalen naar buiten ongeacht de draairichting van poly
    area = sum(poly[i][0] * poly[(i + 1) % n][1] - poly[(i + 1) % n][0] * poly[i][1] for i in range(n))
    flip = area > 0 if axis == 'y' else area < 0
    if flip:
        A, B = A[::-1], B[::-1]
    mb.face(A[::-1], c, k)
    mb.face(B, c, k)
    sc = side_c if side_c is not None else c
    for i in range(n):
        j = (i + 1) % n
        mb.face((A[i], A[j], B[j], B[i]), sc, k)


def quad(mb, a, b, cc, d, c, k='mat', both=True, smooth=False):
    """Vierhoek (optioneel dubbelzijdig: twee vlakken rug aan rug)."""
    V = [mb.v(p) for p in (a, b, cc, d)]
    mb.face(V, c, k, smooth)
    if both:
        W = [mb.v(p) for p in (a, b, cc, d)]
        mb.face(W[::-1], c, k, smooth)


def blob(mb, center, r, c, k='mat', subdiv=2, amp=0.25, freq=1.6, seed=0, squash=1.0, smooth=False):
    """Vervormde icosfeer (bladerdek, struik, wolk). c(center) mag variëren."""
    tmp = bmesh.new()
    bmesh.ops.create_icosphere(tmp, subdivisions=subdiv, radius=1.0)
    off = Vector((seed * 7.31, seed * 3.17, seed * 5.53))
    cen = Vector(center)
    vmap = {}
    for vv in tmp.verts:
        d = vv.co.normalized()
        n = noise.noise(d * freq + off)
        n2 = noise.noise(d * freq * 2.7 + off * 1.3)
        rr = r * (1 + amp * n + amp * 0.4 * n2)
        p = Vector((d.x * rr, d.y * rr, d.z * rr * squash))
        vmap[vv] = mb.v(cen + p)
    for f in tmp.faces:
        mb.face([vmap[vv] for vv in f.verts], c, k, smooth)
    tmp.free()


# ------------------------------------------------------------------ dak/gevel

def gable_roof(mb, x0, x1, y0, y1, z, h, c, k='mat', over=0.3, th=0.12, ridge='y', under=None):
    """Zadeldak boven rechthoek [x0,x1]×[y0,y1] vanaf hoogte z, nokhoogte h.
    ridge='y': nok loopt langs Y (dakvlakken naar ±X); 'x': nok langs X."""
    under = under if under is not None else shade(c, 0.6) if isinstance(c, int) else c
    if ridge == 'y':
        hw = (x1 - x0) / 2 + over
        xm = (x0 + x1) / 2
        slope = h / ((x1 - x0) / 2)
        drop = over * slope
        for s in (-1, 1):
            # plaat van de nok naar de goot, met dikte
            top = [(xm, z + h), (xm + s * hw, z - drop)]
            poly = [top[0], top[1], (top[1][0], top[1][1] - th), (top[0][0], top[0][1] - th)]
            extrude(mb, poly, y0 - over, y1 + over, c, k, axis='y', side_c=under)
        return [(x0, z), (x1, z), (xm, z + h)]
    else:
        hw = (y1 - y0) / 2 + over
        ym = (y0 + y1) / 2
        slope = h / ((y1 - y0) / 2)
        drop = over * slope
        for s in (-1, 1):
            top = [(ym, z + h), (ym + s * hw, z - drop)]
            poly = [top[0], top[1], (top[1][0], top[1][1] - th), (top[0][0], top[0][1] - th)]
            extrude(mb, poly, x0 - over, x1 + over, c, k, axis='x', side_c=under)
        return [(y0, z), (y1, z), (ym, z + h)]


def gable_wall(mb, x0, x1, y0, y1, z, h, c, k='mat', ridge='y', th=0.12):
    """Driehoekige topgevels onder een zadeldak. De schuine kanten liggen tegen
    de ONDERkant van het dak (th = dakdikte zoals in gable_roof), niet in het
    bovenvlak: anders z-fighten gevel en dak."""
    half = ((x1 - x0) if ridge == 'y' else (y1 - y0)) / 2
    dz = th * math.sqrt(1 + (h / half) ** 2)
    if ridge == 'y':
        extrude(mb, [(x0, z - dz), (x1, z - dz), ((x0 + x1) / 2, z + h - dz)], y0, y1, c, k, axis='y')
    else:
        extrude(mb, [(y0, z - dz), (y1, z - dz), ((y0 + y1) / 2, z + h - dz)], x0, x1, c, k, axis='x')


def hip_roof(mb, x0, x1, y0, y1, z, h, c, k='mat', over=0.3):
    """Schilddak: vier dakvlakken, nok langs de langste zijde."""
    x0 -= over; x1 += over; y0 -= over; y1 += over
    z -= over * 0.5
    w, d = x1 - x0, y1 - y0
    xm, ym = (x0 + x1) / 2, (y0 + y1) / 2
    if d >= w:
        r0 = mb.v((xm, y0 + w / 2, z + h)); r1 = mb.v((xm, y1 - w / 2, z + h))
    else:
        r0 = mb.v((x0 + d / 2, ym, z + h)); r1 = mb.v((x1 - d / 2, ym, z + h))
    A = mb.v((x0, y0, z)); B = mb.v((x1, y0, z)); C = mb.v((x1, y1, z)); D = mb.v((x0, y1, z))
    if d >= w:
        mb.face((A, B, r0), c, k)
        mb.face((B, C, r1, r0), c, k)
        mb.face((C, D, r1), c, k)
        mb.face((D, A, r0, r1), c, k)
    else:
        mb.face((A, B, r1, r0), c, k)
        mb.face((B, C, r1), c, k)
        mb.face((C, D, r0, r1), c, k)
        mb.face((D, A, r0), c, k)
    mb.face((A, D, C, B), shade(c, 0.55) if isinstance(c, int) else c, k)


def window(mb, x, y, z, w, h, frame=0xf2efe6, glass=0x2b3640, depth=0.06, shutters=None,
           sill=None, bars=True, face='x', boxes=None):
    """Raam op een gevel. face='x': gevel loodrecht op X (raam kijkt naar +X,
    x = gevelvlak); face='-x', 'y' of '-y' idem voor de andere gevels.
    shutters = kleur van luiken (opengeklapt), sill = kleur vensterbank,
    boxes = kleur van een bloembak (met bloemen)."""
    rot = {'x': 0, 'y': 90, '-x': 180, '-y': -90}[face]
    mb.at((0, 0, 0), rz=rot)
    # lokale coördinaten: gevel in het vlak X = 0 na rotatie; we transformeren
    # (x, y) naar de lokale gevel-as.
    if face == 'x':
        gx, gy = x, y
    elif face == '-x':
        gx, gy = -x, -y
    elif face == 'y':
        gx, gy = y, -x
    else:
        gx, gy = -y, x
    t = 0.05
    box(mb, (gx - 0.01, gy - w / 2, z), (gx + 0.012, gy + w / 2, z + h), glass, 'glass')
    # kozijn
    box(mb, (gx, gy - w / 2 - t, z - t), (gx + depth, gy - w / 2, z + h + t), frame, 'satin')
    box(mb, (gx, gy + w / 2, z - t), (gx + depth, gy + w / 2 + t, z + h + t), frame, 'satin')
    box(mb, (gx, gy - w / 2, z + h), (gx + depth, gy + w / 2, z + h + t), frame, 'satin')
    box(mb, (gx, gy - w / 2, z - t), (gx + depth, gy + w / 2, z), frame, 'satin')
    if bars:
        box(mb, (gx, gy - 0.02, z), (gx + depth * 0.7, gy + 0.02, z + h), frame, 'satin')
        box(mb, (gx, gy - w / 2, z + h * 0.62 - 0.02), (gx + depth * 0.7, gy + w / 2, z + h * 0.62 + 0.02), frame, 'satin')
    if sill is not None:
        box(mb, (gx, gy - w / 2 - 0.08, z - 0.09), (gx + 0.14, gy + w / 2 + 0.08, z - t), sill, 'mat')
    if shutters is not None:
        sw = w / 2 + 0.02
        for s in (-1, 1):
            y0 = gy + s * (w / 2 + t)
            y1 = y0 + s * sw
            box(mb, (gx + 0.01, min(y0, y1), z - 0.02), (gx + 0.05, max(y0, y1), z + h + 0.02), shutters, 'satin')
            # lamellen-suggestie: twee donkere latjes
            for zz in (z + h * 0.33, z + h * 0.66):
                box(mb, (gx + 0.05, min(y0, y1) + 0.03, zz - 0.015), (gx + 0.06, max(y0, y1) - 0.03, zz + 0.015),
                    shade(shutters, 0.7), 'satin')
    if boxes is not None:
        box(mb, (gx, gy - w / 2, z - 0.28), (gx + 0.2, gy + w / 2, z - 0.1), boxes, 'mat')
        rnd = random.Random(int(abs(gx * 100 + gy * 37 + z * 11)))
        for i in range(int(w / 0.12)):
            yy = gy - w / 2 + 0.06 + i * 0.12
            cc = rnd.choice([0xd8282f, 0xe8455a, 0xf5f0f0, 0xe0457a, 0xd01818])
            sphere(mb, (gx + 0.12 + rnd.uniform(-0.04, 0.04), yy, z - 0.07 + rnd.uniform(-0.02, 0.05)),
                   0.075, cc, 'mat', segs=6, rings=4, smooth=False)
            sphere(mb, (gx + 0.15, yy + 0.05, z - 0.12), 0.06, 0x3f7a2f, 'mat', segs=5, rings=3, smooth=False)
    mb.pop()


def door(mb, x, y, w, h, c=0x6b3b24, frame=0xe8e2d4, face='x', arch=False, z=0.0):
    rot = {'x': 0, 'y': 90, '-x': 180, '-y': -90}[face]
    mb.at((0, 0, 0), rz=rot)
    if face == 'x':
        gx, gy = x, y
    elif face == '-x':
        gx, gy = -x, -y
    elif face == 'y':
        gx, gy = y, -x
    else:
        gx, gy = -y, x
    box(mb, (gx - 0.02, gy - w / 2, z), (gx + 0.03, gy + w / 2, z + h), c, 'satin')
    # panelen
    for yy in (gy - w / 4, gy + w / 4):
        for zz, hh in ((z + 0.15, h * 0.35), (z + h * 0.55, h * 0.35)):
            box(mb, (gx + 0.03, yy - w / 4 + 0.05, zz), (gx + 0.05, yy + w / 4 - 0.05, zz + hh), shade(c, 0.8), 'satin')
    t = 0.08
    box(mb, (gx, gy - w / 2 - t, z), (gx + 0.07, gy - w / 2, z + h + t), frame, 'mat')
    box(mb, (gx, gy + w / 2, z), (gx + 0.07, gy + w / 2 + t, z + h + t), frame, 'mat')
    box(mb, (gx, gy - w / 2, z + h), (gx + 0.07, gy + w / 2, z + h + t), frame, 'mat')
    if arch:
        n = 8
        pts = [(gy + (w / 2 + t) * math.cos(math.pi * i / n), z + h + t + (w / 2) * 0.6 * math.sin(math.pi * i / n))
               for i in range(n + 1)]
        extrude(mb, [(p[0], p[1]) for p in pts], gx, gx + 0.07, frame, 'mat', axis='x')
    mb.pop()


# ------------------------------------------------------------------ scène

def reset():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    _MATS.clear()
    coll = bpy.data.collections.new('Decor')
    bpy.context.scene.collection.children.link(coll)
    return coll


def empty(coll, name, loc=(0, 0, 0), parent=None):
    o = bpy.data.objects.new(name, None)
    coll.objects.link(o)
    o.location = loc
    if parent is not None:
        o.parent = parent
    return o


def export_glb(objs, path, textures=False):
    """Exporteert de gegeven objecten (en hun kinderen) naar één GLB.
    textures: met UV's en de afbeeldingen van de materialen (als JPEG)."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    sel = set()

    def add(o):
        sel.add(o)
        for ch in o.children:
            add(ch)
    for o in objs:
        add(o)
    bpy.context.view_layer.update()  # nieuwe objecten staan pas daarna in de view layer
    for o in bpy.context.view_layer.objects:
        o.select_set(o in sel)
    extra = dict(export_texcoords=True, export_image_format='JPEG', export_image_quality=84) if textures \
        else dict(export_texcoords=False)
    bpy.ops.export_scene.gltf(
        filepath=path, export_format='GLB', use_selection=True, export_apply=True, export_yup=True,
        export_extras=True, export_cameras=False, export_lights=False,
        export_normals=True, export_vertex_color='ACTIVE', export_animations=False,
        export_materials='EXPORT', **extra)
    return os.path.getsize(path)


def stats(objs):
    tris = 0
    for o in objs:
        for ob in [o] + list(o.children_recursive):
            if ob.type == 'MESH':
                tris += sum(len(p.vertices) - 2 for p in ob.data.polygons)
    return tris


def render(path, objs=None, loc=(14, -10, 7), target=(0, 0, 2.5), lens=40, ortho=None, res=(1200, 800),
           sun=(50, 10, 35)):
    """Snelle preview-render (Eevee) van de scène."""
    sc = bpy.context.scene
    cam = bpy.data.objects.get('PrevCam')
    if cam is None:
        cam = bpy.data.objects.new('PrevCam', bpy.data.cameras.new('PrevCam'))
        sc.collection.objects.link(cam)
    lt = bpy.data.objects.get('PrevSun')
    if lt is None:
        ld = bpy.data.lights.new('PrevSun', 'SUN')
        ld.energy = 3.2
        ld.angle = math.radians(6)
        lt = bpy.data.objects.new('PrevSun', ld)
        sc.collection.objects.link(lt)
    lt.rotation_euler = tuple(math.radians(a) for a in sun)
    if sc.world is None:
        sc.world = bpy.data.worlds.new('World')
    sc.world.use_nodes = True
    bg = sc.world.node_tree.nodes.get('Background')
    bg.inputs[0].default_value = (0.62, 0.75, 0.9, 1)
    bg.inputs[1].default_value = 0.8
    if ortho:
        cam.data.type = 'ORTHO'
        cam.data.ortho_scale = ortho
    else:
        cam.data.type = 'PERSP'
        cam.data.lens = lens
    cam.data.clip_end = 500
    L, T = Vector(loc), Vector(target)
    cam.location = L
    cam.rotation_euler = (T - L).to_track_quat('-Z', 'Y').to_euler()
    sc.camera = cam
    try:
        sc.render.engine = 'BLENDER_EEVEE_NEXT'
    except TypeError:
        sc.render.engine = 'BLENDER_EEVEE'
    sc.render.resolution_x, sc.render.resolution_y = res
    sc.view_settings.view_transform = 'Standard'
    sc.render.image_settings.file_format = 'PNG'
    sc.render.filepath = path
    bpy.ops.render.render(write_still=True)


def ground(coll, size=60, c=0x6e9a4a):
    mb = MB('PrevGround')
    box(mb, (-size / 2, -size / 2, -0.05), (size / 2, size / 2, 0), c)
    road = MB('PrevRoad')
    box(road, (4, -size / 2, -0.04), (11, size / 2, 0.005), 0x55575c)
    return [mb.to_object(coll), road.to_object(coll)]
