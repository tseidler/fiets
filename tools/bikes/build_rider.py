"""Bouwt de wielrenner van het spel in Blender en exporteert public/models/rider.glb.

Draaien (Blender 4.2+):
    blender -b -P tools/bikes/build_rider.py

De renner bestaat uit losse, starre lichaamsdelen; elk deel is opgebouwd rond
zijn eigen gewricht (oorsprong = gewricht, spelassen: x zijkant, y omhoog,
z vooruit). src/rider.js hangt ze in een skelet en zet de houding per fiets
(romphoek, arm-IK naar het stuur, been-IK naar de pedalen).

  Torso      oorsprong = midden tussen de heupgewrichten, rechtop langs +y.
             Schoudergewrichten op (±0.175, 0.465, 0.02), nek op (0, 0.555, 0.03).
  Head       oorsprong = nekgewricht; hoofd, hals, helm, bril, oren.
  UpperArmL/R  van schouder (0) naar elleboog (0, -0.29, 0).
  ForearmL/R   van elleboog (0) naar greep (0, -0.30, 0), incl. handschoen.
  Thigh      van heup (0) naar knie (0, -0.43, 0).
  Shin       van knie (0) naar enkel (0, -0.43, 0).
  Foot       oorsprong = enkel, schoen naar voren (+z), zool op y = -0.084.

Materialen die het spel per renner invult: Skin, Jersey (rompstof met UV's:
u = rond, borst op u = 0.75, rug op u = 0.25; v = van zitvlak naar nek),
Sleeve (UV: v langs de arm), Helmet, SockAccent.
"""
import math
import os
import sys

import bpy
from mathutils import Vector

try:
    HERE = os.path.dirname(os.path.abspath(__file__))
except NameError:
    HERE = os.getcwd()
sys.path.insert(0, HERE)
import build_bikes as bb  # noqa: E402
from build_bikes import MB, M, V, beam, sweep, tube  # noqa: E402

OUT = os.path.normpath(os.path.join(HERE, '..', '..', 'public', 'models', 'rider.glb'))

UPPER, FORE, THIGH, SHIN = 0.29, 0.30, 0.43, 0.43
SHOULDER = (0.175, 0.465, 0.02)
NECK = (0.0, 0.555, 0.03)


def mats():
    return {
        'skin': M('Skin', 0xd9a273, 0.62),
        'jersey': M('Jersey', 0xffd600, 0.6),
        'sleeve': M('Sleeve', 0xffd600, 0.6),
        'bib': M('Lycra', 0x17181c, 0.55, 0.0, 0.15),
        'gripper': M('LycraBand', 0x2a2c33, 0.4),
        'helmet': M('Helmet', 0xffd600, 0.25, 0.0, 1.0),
        'vent': M('HelmetVent', 0x15161a, 0.5),
        'strap': M('Strap', 0x1b1c21, 0.6),
        'lens': M('Lens', 0x8a6a2a, 0.05, 1.0),
        'gframe': M('GlassFrame', 0xf2f2f2, 0.3),
        'glove': M('Glove', 0xf0f0f0, 0.6),
        'palm': M('GlovePalm', 0x22242a, 0.7),
        'sock': M('Sock', 0xf4f4f4, 0.8),
        'sockacc': M('SockAccent', 0xdca800, 0.7),
        'shoe': M('Shoe', 0xf6f6f6, 0.3, 0.0, 0.6),
        'sole': M('ShoeSole', 0x1a1b1f, 0.5),
        'dial': M('ShoeDial', 0x2c2e35, 0.35, 0.6),
        'hair': M('Hair', 0x3a2716, 0.8),
    }


def ellipsoid(mb, c, w, h, d, m, segs=16, ref=None):
    """Ellipsoïde rond c = (x, s, h): w = zijbreedte, h = hoogte, d = diepte."""
    x, s, hh = c
    n = 7
    pts, ws, ds = [], [], []
    for i in range(n):
        t = -1 + 2 * i / (n - 1)
        k = math.sqrt(max(0.0, 1 - t * t * 0.985))
        pts.append((x, s, hh + t * h / 2))
        ws.append(max(w * k, 0.002))
        ds.append(max(d * k, 0.002))
    sweep(mb, pts, ws, ds, m, segs=segs, per=3, ref=ref)


def torso(coll, m):
    mb = MB('Torso', uv=True)
    # (s, h, breedte, diepte): zitvlak → bil → heup → onderrug → middenrug →
    # bovenrug → schouderlijn → trapezius → nekaanzet. Koershouding: de rug
    # (achterkant = s - d/2) loopt bol door van bekken naar schouders — geen
    # holle onderrug en geen uitstekende billen — met een platte buik.
    prof = [(0.0, -0.105, 0.24, 0.15), (-0.01, -0.035, 0.33, 0.24), (-0.015, 0.06, 0.32, 0.23),
            (-0.028, 0.17, 0.285, 0.205), (-0.036, 0.29, 0.31, 0.224), (-0.032, 0.39, 0.35, 0.236),
            (-0.026, 0.47, 0.37, 0.196), (-0.006, 0.525, 0.25, 0.155), (0.016, 0.572, 0.13, 0.118)]
    hem = 0.30  # trui-zoom over het broekje

    def mat_at(u):
        return m['bib'] if u < hem else m['jersey']

    sweep(mb, [(0, s, h) for s, h, _, _ in prof], [p[2] for p in prof], [p[3] for p in prof], mat_at,
          segs=32, ex=2.15, per=6, ref=Vector((1, 0, 0)))
    # schouderkoppen (deltaspier) in mouwstof
    for sx in (-1, 1):
        ellipsoid(mb, (sx * 0.172, 0.015, 0.455), 0.105, 0.115, 0.11, m['sleeve'], segs=16)
    return mb.to_object(coll)


def head(coll, m):
    mb = MB('Head')
    # hals: schuin omhoog naar voren de schedel in
    tube(mb, [(0, -0.01, -0.06), (0, 0.0, 0.05), (0, 0.025, 0.13)], 0.052, m['skin'], segs=16, per=4)
    # hoofd: kin → kaak → jukbeen/ogen → slapen → kruin
    hp = [(0.085, 0.062, 0.07, 0.055), (0.06, 0.09, 0.118, 0.12), (0.035, 0.14, 0.145, 0.19),
          (0.015, 0.2, 0.155, 0.2), (0.005, 0.255, 0.13, 0.165), (0.0, 0.287, 0.055, 0.07)]
    sweep(mb, [(0, s, h) for s, h, _, _ in hp], [p[2] for p in hp], [p[3] for p in hp], m['skin'],
          segs=24, ex=2.1, per=5, ref=Vector((1, 0, 0)))
    # neus, oren, haar in de nek onder de helm
    sweep(mb, [(0, 0.118, 0.158), (0, 0.142, 0.122)], [0.02, 0.028], [0.018, 0.03], m['skin'], segs=10, per=1)
    for sx in (-1, 1):
        ellipsoid(mb, (sx * 0.077, 0.0, 0.15), 0.018, 0.058, 0.035, m['skin'], segs=10)
    ellipsoid(mb, (0, -0.06, 0.175), 0.13, 0.07, 0.06, m['hair'], segs=14)
    # zonnebril: gebogen glas om het gezicht + dun montuur + pootjes naar de oren
    lens, top = [], []
    for deg in range(-78, 79, 13):
        a = math.radians(deg)
        lens.append((0.083 * math.sin(a), 0.035 + 0.108 * math.cos(a), 0.152 - 0.004 * abs(math.sin(a))))
        top.append((0.084 * math.sin(a), 0.035 + 0.109 * math.cos(a), 0.176))
    sweep(mb, lens, 0.045, 0.005, m['lens'], segs=8, ex=3, per=3, ref=Vector((0, 0, 1)))
    sweep(mb, top, 0.007, 0.008, m['gframe'], segs=6, per=3, ref=Vector((0, 0, 1)))
    for sx in (-1, 1):
        tube(mb, [(sx * 0.081, 0.05, 0.17), (sx * 0.082, -0.005, 0.165), (sx * 0.078, -0.02, 0.15)],
             0.003, m['gframe'], segs=6, per=3)
    # helm: langgerekte aero-schaal (voor laag, staart achter), ventilatiesleuven, riempjes
    hm = [(0.14, 0.208, 0.15, 0.06), (0.105, 0.24, 0.198, 0.125), (0.035, 0.258, 0.222, 0.155),
          (-0.045, 0.25, 0.218, 0.152), (-0.105, 0.225, 0.188, 0.12), (-0.145, 0.193, 0.12, 0.066)]
    sweep(mb, [(0, s, h) for s, h, _, _ in hm], [p[2] for p in hm], [p[3] for p in hm], m['helmet'],
          segs=28, ex=2.5, per=5, ref=Vector((1, 0, 0)))
    for x in (-0.07, -0.03, 0.03, 0.07):
        top_h = 0.258 + 0.155 / 2 - abs(x) * 0.42
        beam(mb, (x, 0.1, top_h - 0.016), (x, -0.03, top_h - 0.002), 0.014, 0.014, m['vent'], ex=3, segs=8)
    for sx in (-1, 1):
        tube(mb, [(sx * 0.098, 0.04, 0.2), (sx * 0.083, 0.06, 0.12), (sx * 0.05, 0.085, 0.075),
                  (0, 0.09, 0.06)], 0.0035, m['strap'], segs=6, per=3)
        tube(mb, [(sx * 0.098, -0.06, 0.2), (sx * 0.083, 0.06, 0.12)], 0.0035, m['strap'], segs=6, per=1)
    return mb.to_object(coll)


def upper_arm(coll, m, name):
    mb = MB(name, uv=True)
    sweep(mb, [(0, 0, 0.03), (0, 0.006, -0.1), (0, 0.0, -0.2), (0, -0.004, -UPPER)],
          [0.1, 0.09, 0.082, 0.07], [0.1, 0.098, 0.084, 0.07],
          lambda u: m['sleeve'] if u < 0.5 else m['skin'], segs=18, per=5, ref=Vector((1, 0, 0)))
    # elastische mouwboord
    sweep(mb, [(0, 0.004, -0.13), (0, 0.004, -0.15)], 0.094, 0.1, m['gripper'], segs=18, per=1,
          ref=Vector((1, 0, 0)))
    return mb.to_object(coll)


def forearm(coll, m, name, side):
    """side = +1 rechterarm, -1 linker; duim aan de binnenkant (naar de fiets)."""
    mb = MB(name)
    ellipsoid(mb, (0, 0, 0), 0.072, 0.075, 0.07, m['skin'], segs=14)
    sweep(mb, [(0, 0, 0), (0, 0.004, -0.07), (0, 0.0, -0.2), (0, 0.0, -0.235)], [0.07, 0.078, 0.056, 0.052],
          [0.066, 0.07, 0.046, 0.042], m['skin'], segs=16, per=4, ref=Vector((1, 0, 0)))
    # handschoen (wit, donkere handpalm) en vingers in een gebalde greep
    sweep(mb, [(0, 0, -0.225), (0, 0.004, -0.26), (0, 0.006, -0.295)], [0.06, 0.088, 0.086],
          [0.048, 0.04, 0.042], m['glove'], segs=16, ex=2.4, per=3, ref=Vector((1, 0, 0)))
    sweep(mb, [(0, -0.012, -0.29), (0, -0.016, -0.318), (0, 0.006, -0.335)], [0.084, 0.08, 0.072],
          [0.04, 0.038, 0.03], m['skin'], segs=14, ex=2.6, per=3, ref=Vector((1, 0, 0)))
    beam(mb, (0, -0.02, -0.24), (0, -0.022, -0.29), 0.07, 0.012, m['palm'], ex=3, segs=10)
    tube(mb, [(-side * 0.038, 0.01, -0.245), (-side * 0.046, 0.012, -0.28), (-side * 0.036, 0.008, -0.31)],
         0.0125, m['skin'], segs=10, per=3)
    return mb.to_object(coll)


def thigh(coll, m):
    mb = MB('Thigh')
    ellipsoid(mb, (0, -0.01, 0.0), 0.15, 0.14, 0.16, m['bib'], segs=16)
    # quadriceps bol naar voren, hamstrings achter; broekje tot 2/3
    sweep(mb, [(0, -0.01, 0.02), (0, 0.006, -0.1), (0, 0.012, -0.22), (0, 0.004, -0.34), (0, 0.0, -0.43)],
          [0.16, 0.152, 0.132, 0.112, 0.1], [0.165, 0.168, 0.15, 0.122, 0.1],
          lambda u: m['bib'] if u < 0.62 else m['skin'], segs=20, per=5, ref=Vector((1, 0, 0)))
    sweep(mb, [(0, 0.01, -0.262), (0, 0.009, -0.282)], 0.137, 0.155, m['gripper'], segs=20, per=1,
          ref=Vector((1, 0, 0)))
    return mb.to_object(coll)


def shin(coll, m):
    mb = MB('Shin')
    ellipsoid(mb, (0, 0.005, 0.0), 0.1, 0.1, 0.105, m['skin'], segs=16)
    # kuit bol naar achter, dunne enkel; sok vanaf halverwege
    sweep(mb, [(0, 0.008, 0.0), (0, -0.012, -0.12), (0, -0.008, -0.22), (0, 0.0, -0.33), (0, 0.004, -0.43)],
          [0.098, 0.106, 0.088, 0.07, 0.062], [0.1, 0.124, 0.098, 0.074, 0.064],
          lambda u: m['skin'] if u < 0.5 else m['sock'], segs=18, per=5, ref=Vector((1, 0, 0)))
    sweep(mb, [(0, -0.006, -0.225), (0, -0.005, -0.25)], 0.092, 0.102, m['sockacc'], segs=18, per=1,
          ref=Vector((1, 0, 0)))
    return mb.to_object(coll)


def foot(coll, m):
    mb = MB('Foot')
    ellipsoid(mb, (0, 0.0, 0.0), 0.066, 0.07, 0.07, m['sock'], segs=14)
    # schoen: hiel → wreef → teen, zool en cleat, draaiknop
    sw = [(-0.062, -0.03), (-0.01, -0.028), (0.07, -0.042), (0.16, -0.058), (0.2, -0.064)]
    sweep(mb, [(0, s, h) for s, h in sw], [0.072, 0.088, 0.096, 0.086, 0.05], [0.094, 0.098, 0.07, 0.046, 0.03],
          m['shoe'], segs=20, ex=2.3, per=4, ref=Vector((1, 0, 0)))
    beam(mb, (0, -0.068, -0.077), (0, 0.204, -0.077), 0.088, 0.014, m['sole'], ex=5, segs=12)
    beam(mb, (0, 0.055, -0.089), (0, 0.11, -0.089), 0.06, 0.01, m['sole'], ex=4, segs=10)
    sweep(mb, [(0, 0.035, 0.002), (0, 0.035, 0.012)], 0.026, 0.026, m['dial'], segs=14, per=1)
    return mb.to_object(coll)


def run(export=True, render_dir=None):
    coll = bb.reset()
    m = mats()
    torso(coll, m)
    head(coll, m)
    for side, sfx in ((1, 'R'), (-1, 'L')):
        upper_arm(coll, m, 'UpperArm' + sfx)
        forearm(coll, m, 'Forearm' + sfx, side)
    thigh(coll, m)
    shin(coll, m)
    foot(coll, m)
    stats = {o.name: len(o.data.polygons) for o in coll.objects}
    if export:
        os.makedirs(os.path.dirname(OUT), exist_ok=True)
        for o in bpy.context.view_layer.objects:
            o.select_set(False)
        for o in coll.objects:
            o.select_set(True)
        bpy.ops.export_scene.gltf(
            filepath=OUT, export_format='GLB', use_selection=True, export_apply=True, export_yup=True,
            export_extras=True, export_cameras=False, export_lights=False, export_texcoords=True,
            export_normals=True, export_animations=False)
        stats['bytes'] = os.path.getsize(OUT)
    if render_dir:
        preview(coll, render_dir)
    return stats


def preview(coll, render_dir):
    """Zet de delen in een rijhouding (alleen voor de render) en rendert."""
    hipc = Vector(V(0, -0.25, 1.065))
    th = 0.95
    rot = lambda o, ax, a: o.rotation_euler.__setitem__(ax, a)  # noqa: E731
    o = coll.objects['Torso']
    o.location = hipc
    rot(o, 0, th)  # Blender-X-rotatie heeft dezelfde zin als spel-rotation.x
    h = coll.objects['Head']
    up = Vector((0, -math.sin(th), math.cos(th)))
    fwd = Vector((0, -math.cos(th), -math.sin(th)))
    h.location = hipc + up * NECK[1] + fwd * NECK[2]
    rot(h, 0, 0.15)
    t = coll.objects['Thigh']
    t.location = hipc + Vector((0, 0, 0))
    rot(t, 0, -1.0)
    s = coll.objects['Shin']
    s.location = t.location + Vector((0, -math.sin(1.0) * THIGH, -math.cos(1.0) * THIGH))
    rot(s, 0, 0.2)
    f = coll.objects['Foot']
    f.location = s.location + Vector((0, math.sin(0.2) * SHIN, -math.cos(0.2) * SHIN))
    for sx, sfx in ((1, 'R'), (-1, 'L')):
        ua = coll.objects['UpperArm' + sfx]
        sh = hipc + up * SHOULDER[1] + Vector((-sx * SHOULDER[0], 0, 0))
        ua.location = sh
        rot(ua, 0, -0.6)
        fa = coll.objects['Forearm' + sfx]
        fa.location = sh + Vector((0, -math.sin(0.6) * UPPER, -math.cos(0.6) * UPPER))
        rot(fa, 0, -1.4)
    for v in ('side', '34', 'front'):
        bb.render(os.path.join(render_dir, f'rider_{v}.png'), v, focus_h=1.0, scale=2.2)


if __name__ == '__main__':
    print(run(**globals().get('RUN_ARGS', {})))
