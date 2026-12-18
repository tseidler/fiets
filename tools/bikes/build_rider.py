"""Bouwt de wielrenner van het spel in Blender en exporteert public/models/rider.glb.

Draaien (Blender 4.2+):
    blender -b -P tools/bikes/build_rider.py [-- --preview <map>]

De renner bestaat uit losse, starre lichaamsdelen; elk deel is opgebouwd rond
zijn eigen gewricht (oorsprong = gewricht, spelassen: x zijkant, y omhoog,
z vooruit). src/rider.js hangt ze in een skelet en zet de houding per fiets
(romphoek, arm-IK naar het stuur, been-IK naar de pedalen).

  Torso        oorsprong = midden tussen de heupgewrichten, rechtop langs +y.
               Schoudergewrichten op (±0.175, 0.465, 0.02), nek op (0, 0.53, 0.0).
  Head         oorsprong = nekgewricht; hals, gezicht, helm, bril, riempjes.
  UpperArmL/R  van schouder (0) naar elleboog (0, -0.29, 0).
  ForearmL/R   van elleboog (0) tot en met de pols.
  HandL/R      oorsprong = elleboog; vuist om een stang door de greep
               (0, -0.30, 0) langs de x-as (duim aan de binnenkant). rider.js
               draait de hand 90° om de onderarm voor de greep op de remkappen.
  ThighL/R     van heup (0) naar knie (0, -0.43, 0).
  ShinL/R      van knie (0) naar enkel (0, -0.43, 0).
  FootL/R      oorsprong = enkel, schoen naar voren (+z), zool op y = -0.084.
  (L = linkerkant van de renner = spel +x; de L-delen zijn gespiegelde R-delen.)

Opbouw: elk deel bestaat uit lagen (huid, kleding, schoen...). Een organische
laag is een unie van ellipsoïden en gelofte ledematen → voxel-remesh → glad →
decimeren → afsnijden op de zoom. Kleding is dezelfde vorm, een paar millimeter
dikker, zodat de zoom een echt randje heeft en de naad onder de stof valt.
Gewrichten hebben aan beide kanten een bol met (bijna) dezelfde straal, zodat
er bij het buigen geen kier ontstaat.

Kleurattribuut 'Col' (lineair): ambient occlusion × kleurvariatie (huid: blos,
lippen, wenkbrauwen; helm: donkere ventilatiegaten; bril: kleurverloop). Het spel
vermenigvuldigt dit met de materiaalkleur (vertexColors).

Materialen die het spel per renner invult: Skin, Jersey (UV: u rond de romp,
0 = linkerzij, 0.25 = rug, 0.5 = rechterzij, 0.75 = borst; v = (h + 0.105) / 0.70
van zitvlak naar kraag), Sleeve (UV: v langs de arm), Helmet, SockAccent, Sock
(UV rond de kuit), BibLeg (UV rond de dij), RaceNumber (UV 0..1 over het
rugnummer). De rest (Lycra, Glove, Shoe, Lens...) komt uit het model.
"""
import math
import os
import sys

import bmesh
import bpy
from mathutils import Euler, Matrix, Vector
from mathutils.bvhtree import BVHTree

try:
    HERE = os.path.dirname(os.path.abspath(__file__))
except NameError:
    HERE = os.getcwd()
sys.path.insert(0, HERE)
import build_bikes as bb  # noqa: E402
from build_bikes import MB, M, V, sweep  # noqa: E402

OUT = os.path.normpath(os.path.join(HERE, '..', '..', 'public', 'models', 'rider.glb'))

UPPER, FORE, THIGH, SHIN = 0.29, 0.30, 0.43, 0.43
SHOULDER = (0.175, 0.465, 0.02)
NECK = (0.0, 0.53, 0.0)
NECK_LIFT = 0.006  # het hoofd is gebouwd rond het oude, hogere nekgewricht en schuift zoveel omhoog
JERSEY_H0, JERSEY_H = -0.105, 0.70  # v-bereik van de trui-UV
COLLAR_TILT = 0.95  # helling van de kraag naar achteren (rad)
# raglannaad van het schouderstuk: vlak door (|x|, h) = YOKE met normaal YOKE_N (naar buiten/boven)
YOKE = (0.1, 0.48)
YOKE_N = (0.873, 0.488)
X = Vector((1, 0, 0))
Y = Vector((0, 1, 0))


def mats():
    return {
        'skin': M('Skin', 0xd9a273, 0.58, vcol=True),
        'jersey': M('Jersey', 0xffd600, 0.6, vcol=True),
        'sleeve': M('Sleeve', 0xffd600, 0.6, vcol=True),
        'bib': M('Lycra', 0x121317, 0.55, 0.0, 0.1, vcol=True),
        'bibleg': M('BibLeg', 0x121317, 0.55, 0.0, 0.1, vcol=True),
        'gripper': M('LycraBand', 0x23252c, 0.38, vcol=True),
        'zipper': M('Zipper', 0x2a2c33, 0.4, 0.4, vcol=True),
        'number': M('RaceNumber', 0xf4f4ee, 0.75, vcol=True),
        'helmet': M('Helmet', 0xffd600, 0.25, 0.0, 1.0, vcol=True),
        'pad': M('HelmetPad', 0x15161a, 0.8, vcol=True),
        'strap': M('Strap', 0x1b1c21, 0.6, vcol=True),
        'lens': M('Lens', 0xf2f2f2, 0.08, 0.7, vcol=True),
        'gframe': M('GlassFrame', 0xf2f2f2, 0.28, 0.0, 0.5, vcol=True),
        'eye': M('Eye', 0xf4f1ea, 0.25, vcol=True),
        'hair': M('Hair', 0x2e2014, 0.75, vcol=True),
        'glove': M('Glove', 0xeeeeee, 0.65, vcol=True),
        'sock': M('Sock', 0xf4f4f4, 0.8, vcol=True),
        'sockacc': M('SockAccent', 0xdca800, 0.7, vcol=True),
        'shoe': M('Shoe', 0xf6f6f6, 0.3, 0.0, 0.5, vcol=True),
        'sole': M('ShoeSole', 0x141518, 0.3, 0.0, 0.8, vcol=True),
        'dial': M('ShoeDial', 0x25272d, 0.3, 0.7, vcol=True),
        'cleat': M('Cleat', 0xe2b714, 0.5, vcol=True),
    }


# ------------------------------------------------------------------ bronvormen

class Src(MB):
    """Gesloten bronvormen (ellipsoïden, ledematen) voor de voxel-remesh.
    grow maakt alles zoveel meter dikker (kledinglaag over de huid)."""

    def __init__(self, grow=0.0):
        super().__init__('src')
        self.g = grow

    def ell(self, c, r, rot=None, segs=20, rings=12):
        """Ellipsoïde rond c = (x, s, h), stralen r = (zij, diepte, hoogte);
        rot = Blender-Euler in graden (x-rotatie: bovenkant naar voren)."""
        g = self.g
        mat = Matrix.Translation(V(*c))
        if rot:
            mat = mat @ Euler([math.radians(a) for a in rot]).to_matrix().to_4x4()
        mat = mat @ Matrix.Diagonal((max(r[0] + g, 1e-4), max(r[1] + g, 1e-4), max(r[2] + g, 1e-4), 1.0))
        bmesh.ops.create_uvsphere(self.bm, u_segments=segs, v_segments=rings, radius=1.0, matrix=mat)

    def ball(self, c, r, **kw):
        self.ell(c, (r, r, r), **kw)

    def limb(self, pts, w, d=None, ex=2.0, segs=20, per=6, ref=X):
        """Superellips-doorsnede (w zij, d diepte; volle maten) langs pts."""
        g2 = 2 * self.g
        d = w if d is None else d
        gr = lambda a: [v + g2 for v in a] if isinstance(a, (list, tuple)) else a + g2  # noqa: E731
        sweep(self, pts, gr(w), gr(d), None, segs=segs, ex=ex, per=per, ref=ref)

    def chain(self, pts, radii):
        """Rechte kootjes met bolle gewrichten (vingers)."""
        for i, (p, r) in enumerate(zip(pts, radii)):
            self.ball(p, r, segs=10, rings=6)
            if i:
                self.limb([pts[i - 1], p], [2 * radii[i - 1], 2 * r], segs=10, per=1,
                          ref=_side_ref(pts[i - 1], p))


def _side_ref(a, b):
    t = (V(*b) - V(*a)).normalized()
    return Y if abs(t.dot(X)) > 0.8 else X


def tris(bm):
    return sum(len(f.verts) - 2 for f in bm.faces)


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


def decimate(bm, target, weight=None, smooth=0):
    """Collapse-decimate tot `target` driehoeken; weight(co) < 1 spaart een gebied."""
    n = tris(bm)
    if n <= target and not smooth:
        return bm.copy()
    o = _tmp_obj(bm)
    if smooth:
        s = o.modifiers.new('sm', 'SMOOTH')
        s.factor = 0.5
        s.iterations = smooth
    m = o.modifiers.new('dc', 'DECIMATE')
    if weight is not None:
        vg = o.vertex_groups.new(name='w')
        for v in o.data.vertices:
            vg.add([v.index], weight(v.co), 'REPLACE')
        m.vertex_group = 'w'
        m.vertex_group_factor = 1.0
    m.decimate_type = 'COLLAPSE'
    m.ratio = min(1.0, max(target / n, 1e-4))
    m.use_collapse_triangulate = True
    return _eval_bm(o)


def clip(bm, co, no, cap=False):
    """Houdt de kant van het vlak (co, no in spelcoördinaten x, s, h) waar de
    normaal naar wijst; cap = snijvlak dichten. Geeft de dekselvlakken terug."""
    geom = bm.verts[:] + bm.edges[:] + bm.faces[:]
    n = Vector((-no[0], -no[1], no[2])).normalized()
    r = bmesh.ops.bisect_plane(bm, geom=geom, dist=1e-6, plane_co=V(*co), plane_no=n, clear_inner=True)
    if not cap:
        return []
    edges = [e for e in r['geom_cut'] if isinstance(e, bmesh.types.BMEdge)]
    f = bmesh.ops.triangle_fill(bm, use_beauty=True, use_dissolve=False, edges=edges)
    return [g for g in f['geom'] if isinstance(g, bmesh.types.BMFace)]


def shell(build, grow=0.0, voxel=0.003, n=2000, smooth=3, clips=(), weight=None, pre=None, smooth2=0):
    """Bronvormen → remesh → (pre: uithollen) → decimeren → afsnijden.
    clips = [(co, no, cap)]. Geeft (bmesh, dekselvlakken)."""
    src = Src(grow)
    build(src)
    dense = remesh(src.bm, voxel, smooth)
    src.bm.free()
    if pre:
        dense.normal_update()
        pre(dense)
    bm = decimate(dense, n, weight, smooth2)
    dense.free()
    caps = []
    for co, no, cap in clips:
        caps += clip(bm, co, no, cap)
    caps = [f for f in caps if f.is_valid]
    return bm, caps


# ------------------------------------------------------------------ UV's

def uv_cyl(tfn, cx=0.0, cs=0.0, seam='back', warp=None):
    """Cilindrische UV rond de verticale as door (cx, cs). seam='back': u = 0
    achter, 0.25 rechts van de renner, 0.5 voor, 0.75 links; seam='left': u = 0
    aan de linkerzij van de renner, 0.25 op de rug. In beide gevallen loopt u
    van buitenaf gezien naar rechts op (tekst leesbaar, ook op gespiegelde delen). tfn(h) → v (Blender-v, 0 = onderkant canvas
    bij flipY=false: canvas-y = (1 - v) · hoogte). warp(u, co) → (u, v)
    vervangt tfn voor een plaatselijk aangepaste afbeelding."""
    def fn(bm, uvl, mir):
        x0, y0 = (cx if mir else -cx), -cs
        if seam == 'back':
            ang = lambda p: math.atan2(x0 - p.x, p.y - y0)  # noqa: E731
            pn = X
        else:
            ang = lambda p: math.atan2(p.y - y0, p.x - x0)  # noqa: E731
            pn = Y
        geom = bm.verts[:] + bm.edges[:] + bm.faces[:]
        bmesh.ops.bisect_plane(bm, geom=geom, dist=1e-6, plane_co=Vector((x0, y0, 0)), plane_no=pn)
        for f in bm.faces:
            uc = (ang(f.calc_center_median()) / (2 * math.pi)) % 1.0
            for lp in f.loops:
                u = (ang(lp.vert.co) / (2 * math.pi)) % 1.0
                if u - uc > 0.5:
                    u -= 1
                elif uc - u > 0.5:
                    u += 1
                lp[uvl].uv = warp(u, lp.vert.co) if warp else (u, tfn(lp.vert.co.z))
    return fn


# ------------------------------------------------------------------ kleur

def _hemi(k=20):
    out = []
    ga = math.pi * (3 - math.sqrt(5))
    for i in range(k):
        z = math.sqrt(1 - (i + 0.5) / k)
        r = math.sqrt(max(0, 1 - z * z))
        out.append((r * math.cos(i * ga), r * math.sin(i * ga), z))
    return out


DIRS = _hemi(20)


def bake_ao(bm, lay, maxd=0.05, skip=None):
    """skip(vert) → True: dit vlak werpt geen occlusie (dunne riempjes vlak
    boven de huid geven anders donkere vlekken op wang en kaak)."""
    if skip:
        bm.verts.index_update()
        polys = [[v.index for v in f.verts] for f in bm.faces if not skip(f.verts[0])]
        tree = BVHTree.FromPolygons([v.co.copy() for v in bm.verts], polys)
    else:
        tree = BVHTree.FromBMesh(bm)
    bm.normal_update()
    for v in bm.verts:
        n = v.normal
        if n.length < 0.5:
            v[lay] = 1.0
            continue
        u = n.orthogonal().normalized()
        w = n.cross(u)
        o = v.co + n * 0.0015
        occ = 0.0
        for dx, dy, dz in DIRS:
            h = tree.ray_cast(o, u * dx + w * dy + n * dz, maxd)
            if h[0] is not None:
                occ += 1.0 - h[3] / maxd
        v[lay] = max(0.3, 1.0 - 0.85 * occ / len(DIRS))
    for _ in range(2):  # middelen met de buren: geen vlekken per driehoek
        new = {}
        for v in bm.verts:
            nb = [e.other_vert(v)[lay] for e in v.link_edges]
            new[v] = v[lay] * 0.5 + (sum(nb) / len(nb)) * 0.5 if nb else v[lay]
        for v, a in new.items():
            v[lay] = a


def sstep(a, b, x):
    t = min(1.0, max(0.0, (x - a) / (b - a))) if a != b else float(x >= a)
    return t * t * (3 - 2 * t)


def mix3(a, b, t):
    return tuple(a[i] + (b[i] - a[i]) * t for i in range(3))


def skin_col(spots=()):
    """Huid: zachte vlekkerigheid + blos op spots [(c, straal, (r, g, b))]."""
    def fn(p, n):
        x, s, h = p
        m = 0.955 + 0.03 * math.sin(41 * x + 13 * h) * math.sin(33 * s - 19 * h) \
            + 0.015 * math.sin(97 * h + 71 * x + 53 * s)
        c = (m, m * 0.99, m * 0.975)
        for cc, r, col in spots:
            d2 = ((x - cc[0]) ** 2 + (s - cc[1]) ** 2 + (h - cc[2]) ** 2) / (r * r)
            if d2 < 4:
                c = mix3(c, (c[0] * col[0], c[1] * col[1], c[2] * col[2]), math.exp(-d2 * 1.5))
        return c
    return fn


FLUSH = (1.0, 0.86, 0.83)


# ------------------------------------------------------------------ delen

class Part:
    """Lichaamsdeel uit lagen; build() maakt er één object van (optioneel
    gespiegeld naar de linkerkant) met UV's, materialen en kleurattribuut."""

    def __init__(self, name):
        self.name = name
        self.layers = []
        self.lift = 0.0  # alles zoveel omhoog schuiven ná het kleuren

    def add(self, bm, mat, uv=None, col=None, caps=(), cap_mat=None, recalc=True):
        ml = [mat] if not isinstance(mat, list) else mat
        if cap_mat is not None:
            ml = ml + [cap_mat]
            for f in caps:
                f.material_index = len(ml) - 1
        self.layers.append((bm, ml, uv, col, recalc))

    def add_mb(self, mb, col=None, recalc=True):
        self.layers.append((mb.bm, mb.mats, None, col, recalc))

    def build(self, coll, name=None, mirror=False):
        big = bmesh.new()
        big.loops.layers.uv.new('UVMap')
        cl = big.verts.layers.float_color.new('Col')
        lid = big.verts.layers.int.new('lid')
        ao = big.verts.layers.float.new('ao')
        allm = []
        for li, (src, ml, uv, col, recalc, *_) in enumerate(self.layers):
            b = src.copy()
            if mirror:
                for v in b.verts:
                    v.co.x = -v.co.x
                bmesh.ops.reverse_faces(b, faces=b.faces[:])
            if recalc:
                bmesh.ops.recalc_face_normals(b, faces=b.faces[:])
            uvl = b.loops.layers.uv.get('UVMap') or b.loops.layers.uv.new('UVMap')
            if uv:
                uv(b, uvl, mirror)
            me = bpy.data.meshes.new('t')
            b.to_mesh(me)
            b.free()
            nf, nv = len(big.faces), len(big.verts)
            big.from_mesh(me)
            bpy.data.meshes.remove(me)
            big.verts.ensure_lookup_table()
            big.faces.ensure_lookup_table()
            idx = []
            for m in ml:
                if m not in allm:
                    allm.append(m)
                idx.append(allm.index(m))
            for f in big.faces[nf:]:
                f.material_index = idx[min(f.material_index, len(idx) - 1)]
                f.smooth = True
            for v in big.verts[nv:]:
                v[lid] = li
        thin = {i for i, L in enumerate(self.layers) if len(L) > 5 and L[5]}
        bake_ao(big, ao, skip=(lambda v: v[lid] in thin) if thin else None)
        sx = 1.0 if mirror else -1.0
        for v in big.verts:
            col = self.layers[v[lid]][3]
            c = col((sx * v.co.x, -v.co.y, v.co.z), v.normal) if col else (1.0, 1.0, 1.0)
            a = v[ao]
            v[cl] = (c[0] * a, c[1] * a, c[2] * a, 1.0)
        if self.lift:
            for v in big.verts:
                v.co.z += self.lift
        me = bpy.data.meshes.new(name or self.name)
        big.to_mesh(me)
        big.free()
        for m in allm:
            me.materials.append(m)
        me.validate()
        me.set_sharp_from_angle(angle=math.radians(58))
        me.color_attributes.active_color = me.color_attributes['Col']
        me.color_attributes.render_color_index = me.color_attributes.find('Col')
        o = bpy.data.objects.new(name or self.name, me)
        coll.objects.link(o)
        return o

    def free(self):
        for L in self.layers:
            L[0].free()


def project(tree, p, d):
    """Straal vanaf p (x, s, h) in richting d; geeft (punt, normaal) in
    Blender-coördinaten of None."""
    h = tree.ray_cast(V(*p), Vector((-d[0], -d[1], d[2])).normalized())
    return (h[0], h[1]) if h[0] is not None else None


def puck(mb, c, n, r, h, m, segs=16, bevel=0.25):
    """Platte cilinder (draaiknop) op punt c met as n (Blender-vectoren)."""
    n = n.normalized()
    u = n.orthogonal().normalized()
    w = n.cross(u)
    prof = [(r, 0.0), (r, h * (1 - bevel)), (r * (1 - bevel * 0.6), h)]
    rings = [[mb.bm.verts.new(c + n * hh + (u * math.cos(2 * math.pi * j / segs) + w * math.sin(2 * math.pi * j / segs)) * rr)
              for j in range(segs)] for rr, hh in prof]
    mi = mb.mi(m)
    for a, b in zip(rings, rings[1:]):
        for j in range(segs):
            mb.bm.faces.new((a[j], a[(j + 1) % segs], b[(j + 1) % segs], b[j])).material_index = mi
    mb.bm.faces.new(rings[-1]).material_index = mi


# ------------------------------------------------------------------ romp

# De romp is één star deel dat in rider.js als geheel voorover kantelt (op de
# racefiets ~1.15 rad vanaf verticaal, MTB ~0.8). Een echte renner kantelt
# zijn bekken veel minder: de rest komt uit een gebogen (bolle) rug. Het bekken
# (zitvlak, billen, onderbuik) wordt daarom in een eigen assenstelsel gebouwd
# dat PELVIS_BACK rad achterover staat t.o.v. de romp. Zo zitten de billen in
# koershouding óp en achter het zadel (niet als bult erboven) en loopt de rug
# van zadel tot nek in één bolle boog.
PELVIS_BACK = 0.65


def pel(s, h, x=0.0):
    """Punt uit het bekkenassenstelsel (s vooruit, h omhoog) in rompcoördinaten."""
    c, sn = math.cos(PELVIS_BACK), math.sin(PELVIS_BACK)
    return (x, s * c - h * sn, h * c + s * sn)


# (s-midden, h, breedte, diepte): zitvlak → bekken → onderrug (bekkenassen) →
# taille → ribbenkast → schouderlijn → nekaanzet (rompassen). Koershouding:
# bolle rug (het midden ligt achter de as heup-schouder), platte buik.
PELVIS = [(0.006, -0.12, 0.24, 0.14), (-0.008, -0.05, 0.322, 0.214), (-0.016, 0.04, 0.31, 0.206)]
THORAX = [(-0.05, 0.135, 0.28, 0.206), (-0.062, 0.25, 0.292, 0.226), (-0.058, 0.35, 0.33, 0.232),
          (-0.034, 0.45, 0.352, 0.19), (-0.012, 0.52, 0.235, 0.14), (-0.01, 0.555, 0.16, 0.12)]
TORSO = [(*pel(s, h)[1:], w, d) for s, h, w, d in PELVIS] + THORAX


def back_s(h, x=0.0):
    """Rugoppervlak (s) op hoogte h en zijafstand x van de borstkas (rompassen;
    superellips-doorsnede zoals in torso_body)."""
    for (s0, h0, w0, d0), (s1, h1, w1, d1) in zip(THORAX, THORAX[1:]):
        if h0 <= h <= h1:
            k = (h - h0) / (h1 - h0)
            s, w, d = s0 + (s1 - s0) * k, w0 + (w1 - w0) * k, d0 + (d1 - d0) * k
            f = max(0.0, 1 - (abs(x) / (w / 2)) ** 2.25) ** (1 / 2.25)
            return s - d / 2 * f
    raise ValueError(h)


def torso_body(t, upper=True):
    P = TORSO if upper else TORSO[:5]
    t.limb([(0, s, h) for s, h, _, _ in P], [p[2] for p in P], [p[3] for p in P], ex=2.25, segs=40, per=6)
    tilt = -math.degrees(PELVIS_BACK)
    for sx in (-1, 1):
        # bilspier: platgedrukt in de strakke broek; rondt alleen het zitvlak
        # af, steekt niet achter het bekken uit
        t.ell(pel(-0.04, -0.075, sx * 0.068), (0.07, 0.066, 0.058), rot=(tilt, 0, 0))
        if not upper:
            continue
        # strak lycra: alleen een zweem van ruggengraatgeul en schouderblad
        # (brede, ondiepe vormen die 2-3 mm boven de rug uitkomen)
        t.ell((sx * 0.04, back_s(0.25, 0.04) + 0.02, 0.25), (0.034, 0.023, 0.1))  # rugstrekkers langs de ruggengraat
        t.ell((sx * 0.086, back_s(0.33, 0.086) + 0.017, 0.33), (0.062, 0.02, 0.06), rot=(-6, 0, sx * 26))  # schouderblad, volgt de ronding van de rug
        t.ell((sx * 0.08, -0.03, 0.474), (0.085, 0.058, 0.03), rot=(0, sx * 20, 0))  # monnikskapspier
        # schouder: de kop rond het gewricht hoort bij de truistof (raglan),
        # zodat hij naadloos uit de monnikskapspier loopt; de bovenarm draait
        # er met een bijna even grote bol in
        t.ell((sx * 0.15, 0.01, 0.46), (0.053, 0.058, 0.052))
        t.ell((sx * SHOULDER[0], SHOULDER[2], SHOULDER[1] - 0.002), (0.0515, 0.054, 0.053), segs=24, rings=14)
        t.ell((sx * 0.125, -0.005, 0.484), (0.065, 0.05, 0.026), rot=(0, sx * 14, 0))  # schouderdak
    if upper:
        # nauwsluitende kraag rond het nekgewricht. De renner kijkt altijd
        # vooruit, dus het hoofd staat t.o.v. de romp 0.6 (MTB) tot 0.95 rad
        # (racefiets) achterover: de kraag helt daarom ruim 0.9 rad naar achteren en
        # is net wijder dan de hals, zodat keel → kraag → borst één lijn is.
        ax = (-math.sin(COLLAR_TILT), math.cos(COLLAR_TILT))
        t.limb([(0, NECK[2] + ax[0] * k, NECK[1] + ax[1] * k) for k in (-0.014, 0.002, 0.015)], 0.116, 0.116,
               segs=24, per=1)


def torso(coll, m):
    p = Part('Torso')
    hem_co, hem_no = (0, 0, 0.004), (0, -0.085, 0.21)
    jv = lambda h: (h - JERSEY_H0) / JERSEY_H  # noqa: E731
    jb, caps = shell(torso_body, grow=0.002, voxel=0.0035, n=6200, smooth=36,
                     clips=[(hem_co, hem_no, True)])

    cyl = uv_cyl(jv, cs=-0.02, seam='left')

    def juv(b, uvl, mir):
        """Romp cilindrisch; het schouderstuk (raglan: van de kraag schuin
        naar de oksel, voor en achter) krijgt mouwstof en een eigen, door
        Blender uitgevouwen UV-eiland per schouder. Dat eiland wordt op ware
        grootte geschaald in de eenheden van de mouwtextuur (u = 0.30 m,
        v = 0.20 m; de textuur herhaalt), zodat het patroon er niet rekt."""
        for sx in (-1, 1):
            geom = b.verts[:] + b.edges[:] + b.faces[:]
            bmesh.ops.bisect_plane(b, geom=geom, dist=1e-6, plane_co=Vector((sx * YOKE[0], 0, YOKE[1])),
                                   plane_no=Vector((sx * YOKE_N[0], 0, YOKE_N[1])))
        cyl(b, uvl, mir)

        def in_yoke(c):
            return c.z > 0.385 and (abs(c.x) - YOKE[0]) * YOKE_N[0] + (c.z - YOKE[1]) * YOKE_N[1] > 0
        for f in b.faces:
            f.select_set(False)
        yoke = [f for f in b.faces if f.material_index == 0 and in_yoke(f.calc_center_median())]
        for f in yoke:
            f.material_index = 1
            f.select_set(True)
        for e in b.edges:
            e.seam = len({lf.material_index == 1 for lf in e.link_faces}) > 1
        me = bpy.data.meshes.new('unwrap')
        b.to_mesh(me)
        o = bpy.data.objects.new('unwrap', me)
        bpy.context.scene.collection.objects.link(o)
        for ob in bpy.context.view_layer.objects:
            ob.select_set(False)
        o.select_set(True)
        bpy.context.view_layer.objects.active = o
        bpy.ops.object.mode_set(mode='EDIT')
        bpy.ops.uv.unwrap(method='ANGLE_BASED', margin=0.05)
        bpy.ops.object.mode_set(mode='OBJECT')
        uvd = me.uv_layers[0].data
        i = 0
        for f in b.faces:
            for lp in f.loops:
                if f.material_index == 1:
                    lp[uvl].uv = uvd[i].uv
                i += 1
        bpy.data.objects.remove(o)
        bpy.data.meshes.remove(me)
        for sx in (-1, 1):  # per schouder: UV-oppervlak gelijk aan het echte oppervlak
            isl = [f for f in yoke if f.is_valid and f.calc_center_median().x * sx > 0]
            a3 = sum(f.calc_area() for f in isl)
            a2 = 0.0
            for f in isl:
                q = [lp[uvl].uv for lp in f.loops]
                a2 += abs(sum(q[k].x * q[(k + 1) % len(q)].y - q[(k + 1) % len(q)].x * q[k].y for k in range(len(q)))) / 2
            k = math.sqrt(a3 / max(a2, 1e-9))
            for f in isl:
                for lp in f.loops:
                    lp[uvl].uv = (lp[uvl].uv.x * k / 0.30, lp[uvl].uv.y * k / 0.20)
    p.add(jb, [m['jersey'], m['sleeve']], uv=juv, caps=caps, cap_mat=m['bib'])
    tree = BVHTree.FromBMesh(jb)
    bb_, _ = shell(lambda t: torso_body(t, False), voxel=0.004, n=1500, smooth=10, clips=[((0, 0, 0.06), (0, 0, -1), False)])
    p.add(bb_, m['bib'], uv=uv_cyl(lambda h: h * 4))
    # zoomband onderaan de trui (anti-slip) en rits met trekker
    hb, hc = shell(torso_body, grow=0.0034, voxel=0.0035, n=3000, smooth=36,
                   clips=[(hem_co, hem_no, True), ((0, 0, 0.026), (0, 0.085, -0.21), True)])
    p.add(hb, m['gripper'], caps=hc, cap_mat=m['gripper'])
    d = MB('d')
    zp = []
    for i in range(28):  # tot onder de kraag: geen trekker die voor de keel uitsteekt
        h = 0.04 + i * 0.019
        hit = project(tree, (0, 0.6, h), (0, -1, 0))
        if hit and hit[1].y < -0.2:
            zp.append((0.0, -hit[0].y + 0.0006, h))
    sweep(d, zp, 0.007, 0.0028, m['zipper'], segs=6, ex=3, per=1, ref=X)
    top = zp[-1]
    sweep(d, [(0, top[1] + 0.0016, top[2] - 0.002), (0, top[1] + 0.003, top[2] - 0.018)], 0.006, 0.002, m['zipper'],
          segs=6, ex=3, per=1, ref=X)
    p.add_mb(d)
    # rugnummer: papier, met vier spelden op de rug geprikt, licht gekreukt
    nb = MB('n')
    nb.uv = nb.bm.loops.layers.uv.new('UVMap')
    nx, nh, x0, x1, h0, h1 = 9, 7, -0.098, 0.098, 0.128, 0.262
    grid = []
    for j in range(nh + 1):
        row = []
        for i in range(nx + 1):
            u, t = i / nx, j / nh
            hit = project(tree, (x0 + (x1 - x0) * u, -0.6, h1 + (h0 - h1) * t), (0, 1, 0))
            edge = min(u, 1 - u, t, 1 - t)
            lift = 0.0028 + 0.0022 * math.sin(u * 9 + t * 5) ** 2 * min(1.0, edge * 6) + 0.004 * edge
            row.append((nb.bm.verts.new(hit[0] + Vector((0, 1, 0)) * lift), (u, 1 - t)))
        grid.append(row)
    mi = nb.mi(m['number'])
    for j in range(nh):
        for i in range(nx):
            q = (grid[j][i], grid[j + 1][i], grid[j + 1][i + 1], grid[j][i + 1])
            f = nb.bm.faces.new([v for v, _ in q])
            if f.normal.y < 0:
                f.normal_flip()
                q = q[::-1]
            f.material_index = mi
            for lp in f.loops:
                lp[nb.uv].uv = next(uv for v, uv in q if v == lp.vert)
    p.layers.append((nb.bm, nb.mats, None, None, False))
    o = p.build(coll)
    p.free()
    return o


# ------------------------------------------------------------------ hoofd

CS, CH = 0.03, 0.175  # hoofdmidden t.o.v. het nekgewricht (s, h)
RIM_CO, RIM_NO = (0, 0.01, 0.2035), (0, -0.063, 0.28)  # helmrand (vlak, achter lager)


def F(f, y, z):
    """Gezichtscoördinaten (f naar voren, y opzij, z omhoog vanaf het hoofdmidden)."""
    return (y, CS + f, CH + z)


def head_skin(t):
    t.ell(F(-0.012, 0, 0.025), (0.077, 0.098, 0.092), segs=28, rings=18)  # schedel
    t.ell(F(0.03, 0, 0.035), (0.068, 0.06, 0.068))  # voorhoofd
    t.ell(F(0.034, 0, -0.03), (0.061, 0.064, 0.062))  # middengezicht
    t.ell(F(0.012, 0, -0.056), (0.0595, 0.07, 0.052))  # onderkaak: één vloeiende kaaklijn van oor tot kin
    t.ell(F(0.056, 0, -0.084), (0.026, 0.024, 0.021))  # kin
    for s in (1, -1):
        t.ell(F(0.046, 0.04 * s, -0.004), (0.026, 0.027, 0.02))  # jukbeen
        t.ell(F(-0.014, 0.0735 * s, -0.002), (0.0055, 0.014, 0.023), rot=(-12, 0, s * 8))  # oor: klein, plat tegen het hoofd
        t.ell(F(0.099, 0.0145 * s, -0.032), (0.009, 0.011, 0.009))  # neusvleugel
    # wenkbrauwboog
    t.limb([F(0.072, -0.056, 0.034), F(0.087, -0.03, 0.04), F(0.092, 0, 0.036), F(0.087, 0.03, 0.04),
            F(0.072, 0.056, 0.034)], 0.024, segs=10, per=4, ref=Y)
    # neus: rug, punt
    t.limb([F(0.09, 0, 0.026), F(0.1, 0, 0.0), F(0.11, 0, -0.022)], [0.015, 0.018, 0.022], [0.017, 0.019, 0.024],
           segs=10, per=3)
    t.ell(F(0.108, 0, -0.027), (0.0135, 0.013, 0.012))
    # lippen
    t.ell(F(0.087, 0, -0.04), (0.017, 0.014, 0.012))
    t.ell(F(0.091, 0, -0.052), (0.022, 0.012, 0.0085))
    t.ell(F(0.087, 0, -0.068), (0.019, 0.0105, 0.008))
    # hals: bol in het nekgewricht, slanke kolom naar de schedel (kaak steekt er strak overheen)
    # (bol en kolom blijven binnen de kraag en de borst van de romp: geen
    # huid die bij een achterover gekanteld hoofd onder de halslijn uitpuilt)
    t.ball((0, 0, -NECK_LIFT), 0.044, segs=24, rings=14)
    t.limb([(0, -0.002, -NECK_LIFT), (0, -0.002, 0.05), (0, 0.004, 0.115)], [0.1, 0.098, 0.096], [0.104, 0.104, 0.104],
           segs=24, per=4)


def head_carve(bm):
    """Oogkassen en de lijn tussen de lippen in de dichte remesh."""
    for v in bm.verts:
        f, y, z = -v.co.y - CS, v.co.x, v.co.z - CH
        if f < 0.05:
            continue
        d = 0.0
        for s in (1, -1):
            r2 = ((y - 0.032 * s) / 0.021) ** 2 + ((z - 0.012) / 0.015) ** 2
            if r2 < 1:
                d += 0.0075 * (1 - r2) ** 2
        if abs(y) < 0.03 and f > 0.07:
            zl = -0.0595 - 0.004 * (y / 0.027) ** 2
            d += 0.0045 * math.exp(-((z - zl) / 0.0022) ** 2) * sstep(0.03, 0.02, abs(y))
        if d:
            v.co.y += d


def face_col():
    base = skin_col([(F(0.075, 0.045, -0.02), 0.03, FLUSH), (F(0.075, -0.045, -0.02), 0.03, FLUSH),
                     (F(0.115, 0, -0.025), 0.018, FLUSH), (F(-0.012, 0.08, 0), 0.03, (1, 0.82, 0.8)),
                     (F(-0.012, -0.08, 0), 0.03, (1, 0.82, 0.8))])

    def fn(p, n):
        c = base(p, n)
        y, f, z = p[0], p[1] - CS, p[2] - CH
        if f > 0.06:
            # lippen
            k = sstep(0.0115, 0.006, abs(z + 0.0595)) * sstep(0.028, 0.02, abs(y)) * sstep(0.072, 0.082, f)
            c = mix3(c, (0.74, 0.47, 0.45), k * 0.85)
            # wenkbrauwen
            zb = 0.039 - 0.25 * max(0.0, abs(y) - 0.03)
            k = sstep(0.0065, 0.003, abs(z - zb)) * sstep(0.008, 0.014, abs(y)) * sstep(0.058, 0.05, abs(y))
            c = mix3(c, (0.2, 0.15, 0.12), k * 0.85)
            # oogkas iets donkerder
            for s in (1, -1):
                r2 = ((y - 0.032 * s) / 0.022) ** 2 + ((z - 0.012) / 0.016) ** 2
                c = mix3(c, (c[0] * 0.78, c[1] * 0.72, c[2] * 0.72), max(0.0, 1 - r2))
        return c
    return fn


def helmet_src(t):
    t.ell((0, 0.012, 0.215), (0.103, 0.142, 0.108), segs=40, rings=24)
    t.ell((0, -0.055, 0.205), (0.09, 0.092, 0.09), segs=32, rings=18)


# Ventilatiesleuven bovenop: (x0, s0, x1, s1, halve breedte) in het bovenaanzicht.
VENTS = [(0.0, -0.03, 0.0, 0.092, 0.0085)]
for _sx in (-1, 1):
    VENTS += [(_sx * 0.038, -0.04, _sx * 0.03, 0.094, 0.0085), (_sx * 0.073, -0.045, _sx * 0.058, 0.07, 0.008),
              (_sx * 0.03, -0.1, _sx * 0.034, -0.068, 0.008)]
VENTS.append((0.0, -0.11, 0.0, -0.062, 0.008))


def vent_mask(x, s, h):
    """0..1: hoe diep het punt in een ventilatiesleuf ligt (alleen de bovenkant)."""
    if h < 0.238:
        return 0.0
    best = 9.0
    for x0, s0, x1, s1, hw in VENTS:
        dx, ds = x1 - x0, s1 - s0
        tt = min(1.0, max(0.0, ((x - x0) * dx + (s - s0) * ds) / (dx * dx + ds * ds)))
        best = min(best, math.hypot(x - x0 - dx * tt, s - s0 - ds * tt) / hw)
    return sstep(1.0, 0.3, best) * sstep(0.238, 0.25, h)


def helmet_carve(bm):
    c = V(0, 0.0, 0.2)
    for v in bm.verts:
        k = vent_mask(-v.co.x, -v.co.y, v.co.z)
        if k > 0:
            v.co -= (v.co - c).normalized() * (0.014 * k)


def head(coll, m):
    p = Part('Head')
    p.lift = NECK_LIFT
    face_w = lambda co: 0.22 if (-co.y - CS > 0.045 and co.z < CH + 0.06) else (0.5 if co.z > 0.12 else 1.0)  # noqa: E731
    up = (RIM_CO[0], RIM_CO[1], RIM_CO[2] + 0.02)
    sk, _ = shell(head_skin, voxel=0.0017, n=7000, smooth=14, smooth2=5, weight=face_w, pre=head_carve,
                  clips=[(up, (0, 0.063, -0.28), False)])
    p.add(sk, m['skin'], col=face_col())
    # kort haar onder de helmrand: nek en bakkebaarden
    hb, _ = shell(lambda t: t.ell(F(-0.014, 0, 0.022), (0.0815, 0.1025, 0.0955), segs=28, rings=18), voxel=0.003,
                  n=900, smooth=1, clips=[(up, (0, 0.063, -0.28), False), (F(0, 0, -0.062), (0, -0.25, 1), False),
                                          (F(-0.004, 0, 0), (0, -1, 0.1), False)])
    p.add(hb, m['hair'], col=lambda q, n: (0.8 + 0.2 * math.sin(700 * q[0] + 300 * q[2]),) * 3)
    # helm: schaal met uitgeholde sleuven, vlakke onderrand met donkere voering
    vw = lambda co: 0.2 if vent_mask(-co.x, -co.y, co.z) > 0 or abs(co.z - 0.246) < 0.012 else 1.0  # noqa: E731
    hm, caps = shell(helmet_src, voxel=0.002, n=9000, smooth=4, smooth2=10, weight=vw, pre=helmet_carve,
                     clips=[(RIM_CO, RIM_NO, True)])

    def helmet_col(q, n):
        k = vent_mask(*q)
        return (1 - 0.93 * sstep(0.2, 0.7, k),) * 3
    p.add(hm, m['helmet'], col=helmet_col, caps=caps, cap_mat=m['pad'])
    # ogen (achter de bril)
    eb = Src()
    for s in (1, -1):
        eb.ball(F(0.0672, 0.032 * s, 0.012), 0.0125, segs=14, rings=10)

    def eye_col(q, n):
        a = Vector((n.x, n.y, n.z)).angle(Vector((0, -1, 0)), 0.0)
        return (0.02, 0.02, 0.02) if a < 0.22 else ((0.22, 0.14, 0.08) if a < 0.5 else (1, 1, 1))
    p.add(eb.bm, m['eye'], col=eye_col)

    d = MB('d')
    skin_tree = BVHTree.FromBMesh(sk)

    def snap(q, k):
        """Punt q (x, s, h) voor fractie k naar 1 mm boven de huid trekken."""
        loc, nrm, _, _ = skin_tree.find_nearest(V(*q))
        w = loc + nrm * 0.0011
        return (q[0] + (-w.x - q[0]) * k, q[1] + (-w.y - q[1]) * k, q[2] + (w.z - q[2]) * k)
    # bril: één gebogen vizierglas (spiegelend, kleurverloop) met neusuitsparing
    na, nv, amax = 28, 6, math.radians(82)
    front, back = [], []
    for i in range(na + 1):
        a = -amax + 2 * amax * i / na
        k = abs(a) / amax
        top = 0.2135 - 0.012 * k ** 3
        bot = 0.157 + 0.02 * math.exp(-(a / 0.17) ** 2) + 0.022 * k ** 3
        cf, cb = [], []
        for j in range(nv + 1):
            h = top + (bot - top) * j / nv
            tilt = (0.2135 - h) * 0.14
            for lst, off in ((cf, 0.0008), (cb, -0.0008)):
                lst.append(d.bm.verts.new(V((0.089 + off) * math.sin(a), 0.036 + (0.107 + off) * math.cos(a) - tilt, h)))
        front.append(cf)
        back.append(cb)
    mi = d.mi(m['lens'])
    for i in range(na):
        for j in range(nv):
            d.bm.faces.new((front[i][j], front[i + 1][j], front[i + 1][j + 1], front[i][j + 1])).material_index = mi
            d.bm.faces.new((back[i][j], back[i][j + 1], back[i + 1][j + 1], back[i + 1][j])).material_index = mi
        for j in (0, nv):
            q = (front[i][j], back[i][j], back[i + 1][j], front[i + 1][j])
            d.bm.faces.new(q if j == 0 else q[::-1]).material_index = mi
    for i in (0, na):
        for j in range(nv):
            q = (front[i][j], front[i][j + 1], back[i][j + 1], back[i][j])
            d.bm.faces.new(q if i == 0 else q[::-1]).material_index = mi
    lens_pt = lambda a, h, off=0.0: ((0.089 + off) * math.sin(a), 0.036 + (0.107 + off) * math.cos(a) - (0.2135 - h) * 0.14, h)  # noqa: E731
    # montuur: bovenrand, neusbrug, pootjes naar de oren
    sweep(d, [lens_pt(-amax + 2 * amax * i / 14, 0.2145 - 0.012 * abs(-1 + 2 * i / 14) ** 3, 0.0012) for i in range(15)],
          0.0065, 0.007, m['gframe'], segs=6, ex=2.6, per=2, ref=Vector((0, 0, 1)))
    sweep(d, [lens_pt(-0.13, 0.166, -0.003), lens_pt(0, 0.181, -0.002), lens_pt(0.13, 0.166, -0.003)], 0.006, 0.006,
          m['gframe'], segs=6, per=3, ref=Vector((0, 0, 1)))
    for sx in (-1, 1):
        e = lens_pt(sx * amax, 0.203, 0.001)
        sweep(d, [e, (sx * 0.0835, 0.0, 0.2015), (sx * 0.08, -0.03, 0.196), (sx * 0.077, -0.045, 0.184)],
              0.0035, [0.011, 0.007, 0.006, 0.005], m['gframe'], segs=6, ex=2.6, per=3, ref=X)
        # helmriempjes: dunne platte bandjes voor en achter het oor, samen
        # onder de kin door; ze volgen de huid (snap) op 1 mm afstand
        junc = snap((sx * 0.07, 0.028, 0.118), 1.0)
        for a in ((sx * 0.084, 0.075, 0.2185), (sx * 0.09, -0.03, 0.195)):
            pts = [tuple(a[i] + (junc[i] - a[i]) * t for i in range(3)) for t in (0, 0.3, 0.6, 0.85, 1)]
            sweep(d, [snap(q, min(1.0, t * 2.2)) for q, t in zip(pts, (0, 0.3, 0.6, 0.85, 1))], 0.009, 0.0016,
                  m['strap'], segs=6, ex=3, per=2, ref=Y)
        chin = [junc, (sx * 0.064, 0.04, 0.09), (sx * 0.05, 0.05, 0.07), (sx * 0.028, 0.058, 0.06), (0, 0.06, 0.058)]
        sweep(d, [chin[0]] + [snap(q, 1.0) for q in chin[1:]], 0.009, 0.0016, m['strap'], segs=6, ex=3, per=2, ref=Y)
        # achterhoofdsteun met draaiknop
        sweep(d, [(sx * 0.074, -0.02, 0.196), (sx * 0.056, -0.058, 0.166), (sx * 0.024, -0.076, 0.157), (0, -0.079, 0.156)],
              0.006, 0.009, m['strap'], segs=6, ex=3, per=4, ref=Vector((0, 0, 1)))
    bk = snap((0.012, 0.06, 0.058), 1.0)
    sweep(d, [(bk[0] - 0.006, bk[1], bk[2] - 0.0008), (bk[0] + 0.006, bk[1], bk[2] - 0.0008)], 0.011, 0.0032, m['pad'],
          segs=8, ex=4, per=1, ref=Y)  # gespje
    puck(d, V(0, -0.079, 0.156), Vector((0, 1, 0)), 0.0135, 0.009, m['pad'], segs=14)

    p.layers.append((d.bm, d.mats, None, None, True, True))  # bril en riempjes: geen occlusie op de huid
    o = p.build(coll)
    p.free()
    # kleurverloop alleen op het glas (per materiaal, niet op het montuur)
    me = o.data
    li = [i for i, mm in enumerate(me.materials) if mm == m['lens']][0]
    cols = me.color_attributes['Col'].data
    for poly in me.polygons:
        if poly.material_index == li:
            for vi in poly.vertices:
                co = me.vertices[vi].co
                t = sstep(0.213, 0.158, co.z - NECK_LIFT)
                c = mix3(mix3((0.16, 0.3, 0.85), (0.75, 0.25, 0.5), min(1, t * 2)), (1.0, 0.55, 0.15), max(0, t * 2 - 1))
                cols[vi].color = (c[0], c[1], c[2], 1.0)
    return o


# ------------------------------------------------------------------ armen

def upper_arm_src(t):
    t.limb([(0, 0, 0.0), (0, 0.004, -0.07), (0, 0.004, -0.15), (0, 0.0, -0.23), (0, 0, -UPPER)],
           [0.094, 0.09, 0.084, 0.075, 0.07], [0.094, 0.092, 0.086, 0.076, 0.07], segs=20, per=5)
    t.ball((0, 0, 0), 0.0485, segs=24, rings=14)
    t.ell((0.004, 0.0, -0.05), (0.045, 0.048, 0.08))  # deltaspier: loopt taps uit in de arm
    t.ell((0.0, 0.013, -0.145), (0.034, 0.034, 0.09))  # biceps
    t.ell((0.004, -0.014, -0.125), (0.035, 0.034, 0.1))  # triceps
    t.ball((0, 0, -UPPER), 0.0375, segs=20, rings=12)


def upper_arm(m):
    p = Part('UpperArm')
    hem = -0.2
    sl, caps = shell(upper_arm_src, grow=0.0018, voxel=0.003, n=1100, smooth=16, clips=[((0, 0, hem), (0, 0, 1), True)])
    p.add(sl, m['sleeve'], uv=uv_cyl(lambda h: 1 + h / 0.2), caps=caps, cap_mat=m['gripper'])
    gb, gc = shell(upper_arm_src, grow=0.003, voxel=0.003, n=900, smooth=16,
                   clips=[((0, 0, hem), (0, 0, 1), True), ((0, 0, hem + 0.03), (0, 0, -1), True)])
    p.add(gb, m['gripper'], caps=gc, cap_mat=m['gripper'])
    sk, _ = shell(upper_arm_src, voxel=0.003, n=900, smooth=16, clips=[((0, 0, hem + 0.02), (0, 0, -1), False)])
    p.add(sk, m['skin'], col=skin_col([((0, -0.02, -UPPER), 0.045, FLUSH)]))
    return p


def forearm_src(t):
    t.limb([(0, 0, 0.0), (0, 0.002, -0.06), (0, 0.002, -0.13), (0, 0.0, -0.2), (0, 0, -0.255)],
           [0.072, 0.078, 0.068, 0.056, 0.052], [0.068, 0.072, 0.06, 0.048, 0.046], segs=20, per=5)
    t.ball((0, 0, 0), 0.0368, segs=20, rings=12)
    t.ell((0, -0.03, 0.004), (0.017, 0.016, 0.02))  # ellebooguitsteeksel
    t.ell((0.013, 0.012, -0.075), (0.028, 0.028, 0.075))  # onderarmspier (buitenkant)
    t.ell((-0.012, -0.01, -0.085), (0.028, 0.028, 0.08))  # buigers (binnenkant)
    t.ell((0.024, 0.004, -0.238), (0.008, 0.009, 0.009))  # polsknobbel


def forearm(m):
    p = Part('Forearm')
    sk, _ = shell(forearm_src, voxel=0.0028, n=1400, smooth=8)
    p.add(sk, m['skin'], col=skin_col([((0, -0.02, 0), 0.04, FLUSH)]))
    return p


GRIP_H = -FORE
BAR_R = 0.0165
# vingers: (x, lengteschaal, straal) — wijsvinger aan de binnenkant (−x)
FINGERS = [(-0.03, 0.96, 0.0093), (-0.0098, 1.0, 0.0095), (0.0104, 0.95, 0.009), (0.0296, 0.8, 0.008)]


def finger_pts(x, k, r, frac0=0.0):
    """Kootjes rond de stang: knokkel → twee gewrichten → top."""
    rc = BAR_R + r + 0.0012
    ang = math.radians(8)
    pts = []
    for L in (0.0, 0.046 * k, 0.027 * k, 0.022 * k):
        ang += L / rc
        pts.append((x * (1 - 0.06 * len(pts)), rc * math.cos(ang), GRIP_H - rc * math.sin(ang)))
    if frac0:
        a, b = pts[0], pts[1]
        pts[0] = tuple(a[i] + (b[i] - a[i]) * frac0 for i in range(3))
    return pts


def palm_src(t):
    t.limb([(0, 0.0, -0.222), (0, 0.004, -0.245), (0, 0.012, -0.262)], [0.054, 0.06, 0.074], [0.047, 0.044, 0.038],
           segs=18, per=3)  # pols
    t.ell((0.0, 0.021, -0.283), (0.042, 0.0145, 0.044), rot=(-20, 0, 0))  # middenhand
    t.ell((-0.02, 0.004, -0.262), (0.02, 0.018, 0.027))  # duimmuis
    t.ell((0.027, 0.004, -0.268), (0.014, 0.016, 0.03))  # pinkmuis
    for x, k, r in FINGERS:
        t.ball(finger_pts(x, k, r)[0], r + 0.0022, segs=10, rings=6)  # knokkels


THUMB = [(-0.03, 0.0, -0.257), (-0.047, -0.017, -0.276), (-0.043, -0.031, -0.297), (-0.028, -0.036, -0.314)]
THUMB_R = [0.0125, 0.0112, 0.0102, 0.0092]


def hand(m):
    p = Part('Hand')

    def glove_src(t):
        palm_src(t)
        for x, k, r in FINGERS:
            f = finger_pts(x, k, r)
            mid = tuple(f[0][i] + (f[1][i] - f[0][i]) * 0.62 for i in range(3))
            t.chain([f[0], mid], [r, r])
        t.chain(THUMB[:2], THUMB_R[:2])

    def finger_src(t):
        for x, k, r in FINGERS:
            f = finger_pts(x, k, r, 0.4)
            t.chain(f, [r, r, r * 0.95, r * 0.86])
        t.chain(THUMB[1:], THUMB_R[1:])
    gl, caps = shell(glove_src, grow=0.0012, voxel=0.0013, n=1900, smooth=3, clips=[((0, 0, -0.228), (0, 0, -1), True)])
    p.add(gl, m['glove'], caps=caps, cap_mat=m['glove'],
          col=lambda q, n: (0.2, 0.2, 0.22) if (q[1] < -0.002 and q[2] > -0.3) else (1, 1, 1))
    fg, _ = shell(finger_src, voxel=0.0013, n=1500, smooth=3)
    p.add(fg, m['skin'], col=skin_col([((0, -0.01, -0.325), 0.03, FLUSH)]))
    return p


# ------------------------------------------------------------------ benen

def thigh_src(t):
    t.limb([(0, -0.008, 0.0), (0.003, 0.0, -0.08), (0.003, 0.004, -0.18), (0, 0.004, -0.28), (0, 0.002, -0.36),
            (0, 0, -THIGH)], [0.15, 0.146, 0.134, 0.116, 0.102, 0.098], [0.15, 0.16, 0.148, 0.126, 0.108, 0.1],
           segs=24, per=5)
    t.ball((0, -0.004, 0), 0.075, segs=28, rings=16)
    t.ell((0.004, 0.047, -0.19), (0.036, 0.034, 0.15))  # rechte dijspier
    t.ell((0.034, 0.02, -0.225), (0.037, 0.044, 0.14), rot=(0, 3, 0))  # buitenste dijspier
    t.ell((-0.03, 0.03, -0.345), (0.03, 0.031, 0.062), rot=(0, -8, 0))  # binnenste dijspier (druppel boven de knie)
    t.ell((0.023, -0.04, -0.215), (0.036, 0.035, 0.15))  # hamstring buiten
    t.ell((-0.022, -0.04, -0.2), (0.036, 0.035, 0.15))  # hamstring binnen
    t.ell((-0.034, -0.004, -0.11), (0.04, 0.05, 0.1))  # adductoren
    t.ball((0, 0, -THIGH), 0.0535, segs=24, rings=14)
    t.ell((0, 0.04, -0.424), (0.026, 0.018, 0.03))  # knieschijf
    for sx in (-1, 1):  # hamstringpezen achter de knie
        t.limb([(sx * 0.03, -0.04, -0.34), (sx * 0.034, -0.036, -0.425)], 0.022, segs=10, per=1)


def thigh(m):
    p = Part('Thigh')
    hem = -0.305
    bib, caps = shell(thigh_src, grow=0.002, voxel=0.0032, n=2000, smooth=9, clips=[((0, 0, hem), (0, 0, 1), True)])
    p.add(bib, m['bibleg'], uv=uv_cyl(lambda h: 1 + h / 0.305), caps=caps, cap_mat=m['gripper'])
    gb, gc = shell(thigh_src, grow=0.0032, voxel=0.0032, n=1500, smooth=4,
                   clips=[((0, 0, hem), (0, 0, 1), True), ((0, 0, hem + 0.042), (0, 0, -1), True)])
    p.add(gb, m['gripper'], caps=gc, cap_mat=m['gripper'])
    sk, _ = shell(thigh_src, voxel=0.003, n=1400, smooth=9, clips=[((0, 0, hem + 0.025), (0, 0, -1), False)])
    p.add(sk, m['skin'], col=skin_col([((0, 0.045, -0.42), 0.05, FLUSH)]))
    return p


SOCK_TOP = -0.232


def shin_src(t):
    t.limb([(0, 0.004, 0.0), (0, 0.0, -0.06), (0, -0.008, -0.14), (0, -0.008, -0.24), (0, -0.002, -0.34),
            (0, 0.0, -0.4), (0, 0.002, -SHIN)], [0.094, 0.094, 0.09, 0.076, 0.061, 0.057, 0.06],
           [0.096, 0.098, 0.1, 0.084, 0.066, 0.066, 0.068], segs=22, per=5)
    t.ball((0, 0.002, 0), 0.0515, segs=24, rings=14)
    t.ell((0, 0.043, -0.052), (0.018, 0.011, 0.026))  # scheenbeenknobbel onder de knie
    t.ell((-0.02, -0.04, -0.14), (0.03, 0.032, 0.088))  # kuitspier, binnenkop (groter, lager)
    t.ell((0.021, -0.038, -0.122), (0.028, 0.03, 0.076))  # kuitspier, buitenkop
    t.ell((0.03, -0.01, -0.2), (0.019, 0.03, 0.085))  # scholspier
    t.ell((0.017, 0.022, -0.15), (0.02, 0.022, 0.1))  # voorste scheenbeenspier
    t.limb([(0, -0.03, -0.28), (0, -0.033, -0.42)], [0.026, 0.02], [0.024, 0.02], segs=10, per=1)  # achillespees
    t.ball((0, 0, -SHIN), 0.036, segs=20, rings=12)


def shin(m):
    p = Part('Shin')
    sk, _ = shell(shin_src, voxel=0.003, n=1700, smooth=8, clips=[((0, 0, SOCK_TOP - 0.025), (0, 0, 1), False)])
    p.add(sk, m['skin'], col=skin_col([((0, 0.045, -0.02), 0.05, FLUSH)]))
    so, caps = shell(shin_src, grow=0.0016, voxel=0.0028, n=1300, smooth=8, clips=[((0, 0, SOCK_TOP), (0, 0, -1), True)])
    p.add(so, m['sock'], uv=uv_cyl(lambda h: 1 - (SOCK_TOP - h) / 0.21), caps=caps, cap_mat=m['sock'])
    ab, ac = shell(shin_src, grow=0.0026, voxel=0.0028, n=900, smooth=8,
                   clips=[((0, 0, SOCK_TOP), (0, 0, -1), True), ((0, 0, SOCK_TOP - 0.028), (0, 0, 1), True)])
    p.add(ab, m['sockacc'], caps=ac, cap_mat=m['sockacc'])
    return p


def shoe_src(t):
    ss = [-0.058, -0.02, 0.03, 0.08, 0.13, 0.175, 0.2]
    top = [-0.012, 0.002, 0.002, -0.012, -0.028, -0.043, -0.06]
    bot = [-0.088, -0.09, -0.09, -0.09, -0.09, -0.087, -0.082]
    w = [0.058, 0.074, 0.084, 0.094, 0.096, 0.082, 0.05]
    t.limb([(0.002 * (i > 2), s, (a + b) / 2) for i, (s, a, b) in enumerate(zip(ss, top, bot))], w,
           [a - b for a, b in zip(top, bot)], ex=2.5, segs=24, per=5)
    t.ell((0, -0.04, -0.05), (0.031, 0.03, 0.042))  # hielkap
    t.ell((-0.008, 0.186, -0.068), (0.031, 0.024, 0.018))  # teendoos (grote teen binnen)
    t.ell((0, 0.035, -0.012), (0.024, 0.03, 0.018), rot=(-18, 0, 0))  # tong


def foot(m):
    p = Part('Foot')

    def sock_src(t):
        t.ball((0, 0, 0), 0.0375, segs=20, rings=12)
        t.limb([(0, -0.004, -0.03), (0, 0.0, 0.0), (0, 0.002, 0.04)], [0.064, 0.062, 0.062], [0.076, 0.07, 0.068],
               segs=18, per=3)
        t.ell((0.031, -0.006, -0.002), (0.011, 0.014, 0.014))  # buitenenkel
        t.ell((-0.031, 0.0, 0.008), (0.012, 0.014, 0.014))  # binnenenkel
    so, _ = shell(sock_src, voxel=0.003, n=500, smooth=3)
    p.add(so, m['sock'], uv=uv_cyl(lambda h: 0.2))
    up, _ = shell(shoe_src, voxel=0.002, n=2400, smooth=4, clips=[((0, 0, -0.0745), (0, 0, 1), False)])

    def shoe_col(q, n):
        x, s, h = q
        k = sstep(0.011, 0.006, abs(x + 0.004)) * sstep(0.0, 0.02, s) * sstep(0.125, 0.105, s) * (n.z > 0.5)
        return (1 - 0.75 * k,) * 3
    p.add(up, m['shoe'], col=shoe_col)
    tree = BVHTree.FromBMesh(up)
    sl, caps = shell(shoe_src, grow=0.0014, voxel=0.002, n=700, smooth=3,
                     clips=[((0, 0, -0.0845), (0, 0, 1), True), ((0, 0, -0.073), (0, 0, -1), True)])
    p.add(sl, m['sole'], caps=caps, cap_mat=m['sole'])
    d = MB('d')
    # schoenplaatje (driehoekig, drie bouten) onder de bal van de voet
    sweep(d, [(0, 0.045, -0.0885), (0, 0.075, -0.0895), (0, 0.118, -0.0885)], [0.04, 0.062, 0.05], [0.008, 0.011, 0.008],
          m['cleat'], segs=10, ex=3.2, per=2, ref=X)
    sweep(d, [(0, -0.058, -0.086), (0, -0.03, -0.086)], 0.04, 0.006, m['dial'], segs=8, ex=3, per=1, ref=X)  # hielblokje
    # twee draaiknoppen aan de buitenkant met draadjes over de wreef
    for s, hx in ((0.03, 0.2), (0.088, 0.19)):
        hit = project(tree, (0.2, s, hx - 0.12), (-1, 0, -0.75))
        if not hit:
            continue
        puck(d, hit[0] - hit[1] * 0.001, hit[1], 0.0125, 0.0075, m['dial'], segs=16)
        puck(d, hit[0] + hit[1] * 0.0065, hit[1], 0.0085, 0.002, m['sole'], segs=12)
        for ds in (-0.014, 0.014):
            line = []
            for i in range(7):
                t = i / 6
                q = project(tree, (0.026 - 0.05 * t, s + ds * t + (0.004 if ds > 0 else -0.004), 0.2), (0, 0, -1))
                if q:
                    line.append((-(q[0].x), -(q[0].y), q[0].z + 0.0008))
            if len(line) > 2:
                sweep(d, line, 0.0022, 0.0022, m['dial'], segs=5, per=1, ref=Y)
    p.add_mb(d)
    return p


# ------------------------------------------------------------------ bouwen

def run(export=True, render_dir=None):
    coll = bb.reset()
    m = mats()
    torso(coll, m)
    head(coll, m)
    for fn in (upper_arm, forearm, hand, thigh, shin, foot):
        p = fn(m)
        p.build(coll, p.name + 'R')
        p.build(coll, p.name + 'L', mirror=True)
        p.free()
    stats = {}
    for o in coll.objects:
        o.data.calc_loop_triangles()
        stats[o.name] = len(o.data.loop_triangles)
    stats['total'] = sum(stats.values())
    if export:
        os.makedirs(os.path.dirname(OUT), exist_ok=True)
        for o in bpy.context.view_layer.objects:
            o.select_set(False)
        for o in coll.objects:
            o.select_set(True)
        bpy.ops.export_scene.gltf(
            filepath=OUT, export_format='GLB', use_selection=True, export_apply=True, export_yup=True,
            export_extras=True, export_cameras=False, export_lights=False, export_texcoords=True,
            export_normals=True, export_vertex_color='ACTIVE', export_all_vertex_colors=False,
            export_animations=False)
        stats['bytes'] = os.path.getsize(OUT)
    if render_dir:
        preview(coll, render_dir)
    return stats


# ------------------------------------------------------------------ preview (alleen render)

C4 = Matrix(((1, 0, 0, 0), (0, 0, -1, 0), (0, 1, 0, 0), (0, 0, 0, 1)))  # spel → Blender


def _limb_mat(a, b):
    """Zoals orientLimb in rider.js: oorsprong a, lokale −y naar b."""
    y = (a - b).normalized()
    z = Vector((0, 0.6, 0.8))
    z = (z - y * z.dot(y)).normalized()
    x = y.cross(z)
    mat = Matrix((x, y, z)).transposed().to_4x4()
    mat.translation = a
    return mat


def pose(coll, hands=(0.2, 0.9234, 0.4715), saddle=(0.9846, -0.2505), reach=0.8, neutral=True, phase=0.9, flare=0.2):
    """Zet de delen in de rijhouding van rider.js (spelcoördinaten)."""
    def put(name, mg):
        coll.objects[name].matrix_world = C4 @ mg @ C4.inverted()
    hip = Vector((0, saddle[0] + 0.08, saddle[1]))

    def shoulder(th, side):
        c, s = math.cos(th), math.sin(th)
        return Vector((SHOULDER[0] * side, hip.y + SHOULDER[1] * c - SHOULDER[2] * s, hip.z + SHOULDER[1] * s + SHOULDER[2] * c))
    H = Vector(hands)
    th = min((abs((shoulder(t / 100, 1) - H).length - (UPPER + FORE) * reach), t / 100) for t in range(40, 146))[1]
    T = Matrix.Translation(hip) @ Matrix.Rotation(th, 4, 'X')
    put('Torso', T)
    put('Head', T @ Matrix.Translation(Vector((NECK[0], NECK[1], NECK[2]))) @ Matrix.Rotation(0.12 - th, 4, 'X'))
    for side, sfx in ((1, 'L'), (-1, 'R')):
        S = shoulder(th, side)
        hd = Vector((H.x * side, H.y, H.z))
        d = min(max((S - hd).length, 0.08), UPPER + FORE - 0.002)
        u = (hd - S).normalized()
        a = math.acos(min(1, max(-1, (UPPER * UPPER + d * d - FORE * FORE) / (2 * UPPER * d))))
        pole = Vector((flare * side, -1, -0.25))
        pole = (pole - u * pole.dot(u)).normalized()
        el = S + u * (UPPER * math.cos(a)) + pole * (UPPER * math.sin(a))
        put('UpperArm' + sfx, _limb_mat(S, el))
        fm = _limb_mat(el, el + (hd - el).normalized() * FORE)
        put('Forearm' + sfx, fm)
        put('Hand' + sfx, fm @ Matrix.Rotation(side * math.pi / 2, 4, 'Y') if neutral else fm)
    bby, bbz, pr = 0.275, 0.0, 0.1725
    for side, sfx, sg in ((1, 'L', -1), (-1, 'R', 1)):
        ty = bby + sg * pr * math.cos(phase) + 0.092
        tz = bbz + sg * pr * math.sin(phase) - 0.08
        wy, wz = hip.y - ty, hip.z - tz
        d = min(math.hypot(wy, wz), THIGH + SHIN - 0.02)
        g = math.atan2(wz, wy)
        p1 = g - math.acos(min(1, max(-1, (THIGH * THIGH + d * d - SHIN * SHIN) / (2 * THIGH * d))))
        dl = math.atan2(wz - THIGH * math.sin(p1), wy - THIGH * math.cos(p1))
        A = Matrix.Translation(Vector((0.095 * side, hip.y, hip.z))) @ Matrix.Rotation(p1, 4, 'X')
        put('Thigh' + sfx, A)
        B = A @ Matrix.Translation(Vector((0, -THIGH, 0))) @ Matrix.Rotation(dl - p1, 4, 'X')
        put('Shin' + sfx, B)
        put('Foot' + sfx, B @ Matrix.Translation(Vector((0, -SHIN, 0))) @ Matrix.Rotation(0.08 - dl, 4, 'X'))


def shot(path, loc, tgt, lens=60, res=(1400, 1000)):
    sc = bpy.context.scene
    cam = bpy.data.objects.get('RiderCam')
    if cam is None:
        cam = bpy.data.objects.new('RiderCam', bpy.data.cameras.new('RiderCam'))
        sc.collection.objects.link(cam)
        ld = bpy.data.lights.new('RiderSun', 'SUN')
        ld.energy = 3.5
        ld.angle = math.radians(8)
        sun = bpy.data.objects.new('RiderSun', ld)
        sc.collection.objects.link(sun)
        sun.rotation_euler = (math.radians(48), math.radians(8), math.radians(35))
        if sc.world is None:
            sc.world = bpy.data.worlds.new('World')
        sc.world.use_nodes = True
        bg = sc.world.node_tree.nodes.get('Background')
        bg.inputs[0].default_value = (0.75, 0.8, 0.88, 1)
        bg.inputs[1].default_value = 1.0
    loc, tgt = Vector(loc), Vector(tgt)
    cam.data.lens = lens
    cam.data.clip_start = 0.02
    cam.location = loc
    cam.rotation_euler = (tgt - loc).to_track_quat('-Z', 'Y').to_euler()
    sc.camera = cam
    sc.render.resolution_x, sc.render.resolution_y = res
    sc.view_settings.view_transform = 'Standard'
    sc.render.image_settings.file_format = 'PNG'
    sc.render.filepath = path
    bpy.ops.render.render(write_still=True)


def preview(coll, render_dir):
    os.makedirs(render_dir, exist_ok=True)
    j = os.path.join
    pose(coll)
    # Blender: x = zij (+x = links van de renner), −y = vooruit, z = omhoog
    shot(j(render_dir, 'road_side.png'), (-2.6, -0.1, 1.0), (0, -0.1, 0.9), 50)
    shot(j(render_dir, 'road_34.png'), (-1.6, -2.0, 1.5), (0, -0.1, 0.95), 50)
    shot(j(render_dir, 'road_back.png'), (0.9, 2.2, 1.7), (0, -0.05, 1.0), 50)
    shot(j(render_dir, 'head.png'), (-0.45, -1.05, 1.5), (0, -0.42, 1.52), 70)
    shot(j(render_dir, 'head_side.png'), (-0.8, -0.4, 1.55), (0, -0.4, 1.5), 70)
    shot(j(render_dir, 'hands.png'), (-0.55, -0.85, 1.15), (-0.1, -0.45, 0.93), 70)
    shot(j(render_dir, 'legs.png'), (-1.2, -0.45, 0.6), (0, 0.0, 0.55), 50)
    shot(j(render_dir, 'back_close.png'), (0.35, 1.0, 1.75), (0, 0.0, 1.25), 50)
    shot(j(render_dir, 'hips_side.png'), (-1.3, 0.05, 1.15), (0, 0.05, 1.1), 50)
    shot(j(render_dir, 'back_low.png'), (0.0, 2.0, 1.2), (0, 0.0, 1.1), 50)
    pose(coll, hands=(0.3, 0.9663, 0.3029), saddle=(0.9886, -0.277), reach=0.8, neutral=False, phase=2.6, flare=0.55)
    shot(j(render_dir, 'mtb_34.png'), (-1.6, -2.0, 1.5), (0, -0.1, 0.95), 50)
    shot(j(render_dir, 'mtb_hands.png'), (-0.75, -0.8, 1.2), (-0.2, -0.3, 0.95), 70)


if __name__ == '__main__':
    args = sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else []
    rd = args[args.index('--preview') + 1] if '--preview' in args else None
    kw = dict(globals().get('RUN_ARGS', {}))
    if rd:
        kw['render_dir'] = rd
    print(run(**kw))
