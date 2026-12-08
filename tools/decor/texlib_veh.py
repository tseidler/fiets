"""Textuur- en materiaalbibliotheek voor de fan-voertuigen (build_vehicles.py).

Bouwt voort op texlib.py (gebouwen): dezelfde periodieke numpy-ruis, dezelfde
kaarten (albedo sRGB, normaal OpenGL, MR met G = ruwheid / B = metallic) en
hetzelfde principe 'textuur × vertexkleur'. Eigen oppervlakken:

  lak        glanzende autolak (ruwheid ~0,1, lichte sinaasappelhuid)
  lak_oud    jaren-70 lak: doffer, polijstwervels, roestputjes en blaasjes
  chroom     gepolijst chroom (metaal, ruwheid ~0,06)
  alu        geborsteld aluminium (velgen, luifelcassette, palen)
  kunststof  getextureerd bumperplastic
  rubber     raamrubbers, spiegelvoeten, zwarte rand
  band       loopvlak van een autoband (profielblokken, groeven)
  wang       bandwang (ribbels, opstaande 'letters')
  doek       canvas/luifeldoek (linnenbinding, kreukels)
  stoelstof  campingstoelstof (ripstop-raster)
  vlagstof   vlaggen en kleding (fijne binding, plooien)
  glas       spiegelend glas met interieur in vier kwadranten
  lens       lampglas (glad, zonder textuur)
  gloei      lichtgevend (zonder textuur)

VMB = MB (lib.py) die per vlak een oppervlak onthoudt (context S of afgeleid
uit soort + kleur), plus expliciete UV's voor glas en banden. to_object_veh
maakt er een object van met UV's in wereldmeters (box-projectie), banden
cilindrisch, en vertexkleur = tint × occlusie × vuil (wielkasten, onderkant)
× roest (alleen lak_oud).
"""
import json
import math
import os
import tempfile
from contextlib import contextmanager

import bmesh
import bpy
import numpy as np
from mathutils import Vector, noise as mnoise

import texlib
from lib import MB, lin
from texlib import _grid, blur, fbm, normal_map, ruis, sstep, to_srgb

TEX_VERSION = 4
TEX_DIR = os.environ.get('VEH_TEX_DIR', os.path.join(tempfile.gettempdir(), 'fiets_veh_tex'))

# meters per textuurtegel (u, v); None = expliciete UV's
TILE = {
    'lak': (0.6, 0.6), 'lak_oud': (1.2, 1.2), 'chroom': (0.5, 0.5), 'alu': (0.4, 0.4),
    'kunststof': (0.3, 0.3), 'rubber': (0.3, 0.3), 'doek': (0.5, 0.5), 'stoelstof': (0.25, 0.25),
    'vlagstof': (0.5, 0.5),
    'band': None, 'wang': None, 'glas': None,
}
RES = {'lak_oud': 1024, 'doek': 1024}
NSTR = {'lak': 0.6, 'lak_oud': 0.8, 'chroom': 0.4, 'alu': 0.6, 'kunststof': 0.8, 'rubber': 0.7, 'band': 1.0,
        'wang': 0.8, 'doek': 1.0, 'stoelstof': 0.9, 'vlagstof': 0.8}
PLAIN = {'lens': (0.08, 0.0), 'gloei': (0.5, 0.0), 'misc': (0.7, 0.0)}
# lichaamsoppervlakken die vuil en occlusie krijgen
BODY = {'lak', 'lak_oud', 'chroom', 'alu', 'kunststof', 'rubber', 'wang', 'band', 'lens'}
GLAS_REF = lin(0x27313a)


# ====================================================================== generatoren
# (albedo lineair (n,n,3), hoogte in m, ruwheid, metallic (scalair), (tu, tv))

def _c(h):
    return np.array(lin(h), np.float32)


def gen_lak(rng, n):
    T = TILE['lak'][0]
    peel = ruis(rng, n, 55) * 0.7 + ruis(rng, n, 24) * 0.3   # sinaasappelhuid, cellen ~1 cm
    mott = fbm(rng, n, 3, 3)
    swirl = ruis(rng, n, 30, (1.0, 0.04), 35) * 0.5 + ruis(rng, n, 30, (1.0, 0.04), -50) * 0.5
    alb = _c(0xeeeeee) * (1 + 0.012 * mott)[..., None]
    h = 2.6e-5 * peel
    rough = np.clip(0.09 + 0.015 * mott + 0.02 * sstep(1.4, 2.4, swirl), 0, 1)
    return alb, h, rough, 0.0, (T, T)


def gen_lak_oud(rng, n):
    """Jaren-70 lak: doffer, wervels, roestputjes met blaasjes, steenslag."""
    T = TILE['lak_oud'][0]
    peel = ruis(rng, n, 110) * 0.7 + ruis(rng, n, 50) * 0.3
    mott = fbm(rng, n, 4, 3)
    ox = sstep(0.3, 1.8, fbm(rng, n, 3, 3))                # verweerde (doffe) plekken
    swirl = ruis(rng, n, 60, (1.0, 0.03), 20) * 0.5 + ruis(rng, n, 60, (1.0, 0.03), -40) * 0.5
    m = fbm(rng, n, 6, 4) + 0.5 * ruis(rng, n, 30)
    rust = sstep(2.55, 2.85, m)                            # roestputjes (zeldzaam)
    blister = sstep(2.25, 2.55, m) * (1 - rust)            # opgezette lak eromheen
    chips = sstep(2.6, 2.9, fbm(rng, n, 30, 3))            # steenslag (grondverf)
    alb = _c(0xe9e7e4) * (1 + 0.02 * mott - 0.06 * ox)[..., None]
    alb = alb * (1 - blister * 0.25)[..., None]
    rc = _c(0x5a4a40) * (0.75 + 0.5 * sstep(-1, 1.5, ruis(rng, n, 160)))[..., None]
    alb = alb * (1 - rust[..., None]) + rc * rust[..., None]
    alb = alb * (1 - chips[..., None]) + _c(0x9a958c) * chips[..., None]
    h = 3.5e-5 * peel + 0.0004 * blister - 0.0003 * rust + 0.0002 * rust * ruis(rng, n, 200) - 0.0002 * chips
    rough = np.clip(0.2 + 0.18 * ox + 0.04 * sstep(1.2, 2.2, swirl) + 0.6 * rust + 0.15 * blister + 0.3 * chips,
                    0, 1)
    return alb, h, rough, 0.0, (T, T)


def gen_chroom(rng, n):
    T = TILE['chroom'][0]
    wav = fbm(rng, n, 3, 2)
    pol = ruis(rng, n, 80, (1.0, 0.05), 10)
    pit = sstep(2.6, 3.0, ruis(rng, n, 300))
    alb = _c(0xf2f2f2) * (1 - 0.25 * pit)[..., None]
    h = 4e-5 * wav + 2e-6 * pol
    rough = np.clip(0.05 + 0.02 * sstep(0.5, 2.0, pol) + 0.3 * pit, 0, 1)
    return alb, h, rough, 1.0, (T, T)


def gen_alu(rng, n):
    T = TILE['alu'][0]
    br = ruis(rng, n, 260, (1.0, 0.015)) * 0.6 + ruis(rng, n, 90, (1.0, 0.02)) * 0.4
    mott = fbm(rng, n, 4, 3)
    alb = _c(0xe4e5e7) * (1 + 0.03 * br + 0.02 * mott)[..., None]
    h = 3e-6 * br
    rough = np.clip(0.38 + 0.05 * br + 0.04 * mott, 0, 1)
    return alb, h, rough, 1.0, (T, T)


def gen_kunststof(rng, n):
    T = TILE['kunststof'][0]
    st = ruis(rng, n, 140) * 0.7 + ruis(rng, n, 300) * 0.3   # korrelstructuur ~2 mm
    mott = fbm(rng, n, 3, 3)
    scuff = sstep(1.8, 2.6, ruis(rng, n, 25, (1.0, 0.08), 5))
    alb = _c(0xe8e8e8) * (1 + 0.025 * mott + 0.08 * scuff)[..., None]
    h = 3e-5 * st
    rough = np.clip(0.55 + 0.04 * st + 0.08 * scuff, 0, 1)
    return alb, h, rough, 0.0, (T, T)


def gen_rubber(rng, n):
    T = TILE['rubber'][0]
    g = ruis(rng, n, 120)
    mott = fbm(rng, n, 4, 3)
    alb = _c(0xe0e0e0) * (1 + 0.04 * mott)[..., None]
    h = 1.5e-5 * g
    rough = np.clip(0.78 + 0.05 * mott, 0, 1)
    return alb, h, rough, 0.0, (T, T)


def gen_band(rng, n):
    """Loopvlak: u = omtrek (6 blokken per tegel), v = breedte (0..1 over de band)."""
    X, Y = _grid(n)
    blocks = 6
    bu = X * blocks
    k = np.floor(bu)
    lu = bu - k
    # drie langsgroeven, schouderblokken met schuine dwarsgroeven
    cg = np.zeros_like(X)
    for v0 in (0.32, 0.5, 0.68):
        cg = np.maximum(cg, sstep(0.028, 0.016, np.abs(Y - v0)))
    sh = (Y < 0.32) | (Y > 0.68)
    slant = lu + (Y - 0.5) * 0.9 * np.where(Y < 0.5, 1, -1)
    slant = slant - np.floor(slant)
    lat = sstep(0.07, 0.045, np.minimum(slant, 1 - slant)) * sh
    # middenribben: kleine lamellen (sipes) halverwege elk blok
    sip = sstep(0.02, 0.008, np.abs(((X * blocks * 2 + 0.25) % 1) - 0.5) - 0.48 + 0.02) * (~sh)
    groove = np.clip(np.maximum(np.maximum(cg, lat), 0.6 * sip), 0, 1)
    edge = sstep(0.04, 0.0, np.minimum(Y, 1 - Y))
    fine = ruis(rng, n, 200)
    hgt = 0.006 * (1 - groove) * (1 - edge * 0.5) + 0.00005 * fine
    hgt = blur(hgt, 1.2)
    alb = _c(0xe6e6e6) * (0.72 + 0.28 * (1 - groove))[..., None] * (1 + 0.03 * fine)[..., None]
    rough = np.clip(0.78 + 0.12 * groove + 0.03 * fine, 0, 1)
    return alb, hgt, rough, 0.0, (0.24, 0.25)


def gen_wang(rng, n):
    """Bandwang: v = 0 aan de velg, 1 aan de schouder; ribbels + opstaande letters."""
    X, Y = _grid(n)
    rib = np.sin(Y * math.pi * 2 * 14) * sstep(0.12, 0.2, Y) * sstep(0.95, 0.85, Y)
    rim = sstep(0.06, 0.0, np.abs(Y - 0.09))
    # 'letters': korte blokjes in een band op v 0,45..0,62
    lx = (X * 22) % 1
    li = np.floor(X * 22).astype(np.int32)
    on = (np.random.default_rng(5).random(22) > 0.3)[li % 22]
    letter = sstep(0.12, 0.2, lx) * sstep(0.88, 0.8, lx) * sstep(0.45, 0.48, Y) * sstep(0.62, 0.59, Y) * on
    letter = letter * (1 - 0.6 * (np.abs(((Y - 0.45) / 0.17 * 3) % 1 - 0.5) < 0.12) * (lx > 0.45) * (lx < 0.6))
    fine = ruis(rng, n, 180)
    h = 0.00025 * rib + 0.0012 * rim + 0.0008 * letter + 0.00003 * fine
    alb = _c(0xe2e2e2) * (1 + 0.03 * fine + 0.12 * letter)[..., None]
    rough = np.clip(0.8 - 0.06 * letter + 0.03 * fine, 0, 1)
    return alb, blur(h, 0.8), rough, 0.0, (0.2, 0.12)


def _weave(n, f, X, Y):
    """Linnenbinding met f draden per tegel (periodiek): hoogte -1..1."""
    wu = np.sin(2 * math.pi * f * X)
    wv = np.sin(2 * math.pi * f * Y)
    par = np.sign(np.sin(math.pi * f * X) * np.sin(math.pi * f * Y))
    return 0.5 * (np.abs(wu) * (par > 0) + np.abs(wv) * (par <= 0)) * 2 - 1


def gen_doek(rng, n):
    """Luifel/tentdoek: linnenbinding (draad ~2,5 mm), kreukels, vlekken."""
    T = TILE['doek'][0]
    X, Y = _grid(n)
    w = _weave(n, 200, X, Y)
    slub = ruis(rng, n, 60, (1.0, 0.05)) * 0.5 + ruis(rng, n, 60, (0.05, 1.0)) * 0.5
    crease = ruis(rng, n, 4, (1.0, 0.25), 15) * 0.6 + fbm(rng, n, 3, 3) * 0.4
    soil = sstep(0.3, 1.8, fbm(rng, n, 3, 3))
    alb = _c(0xeeeeee) * (1 + 0.05 * w + 0.03 * slub)[..., None] * (1 - 0.1 * soil)[..., None]
    h = 0.00012 * w + 0.00004 * slub + 0.0025 * crease
    rough = np.clip(0.88 + 0.03 * slub, 0, 1)
    return alb, h, rough, 0.0, (T, T)


def gen_stoelstof(rng, n):
    """Polyester ripstop: fijne binding + versterkingsraster om de 6 mm."""
    T = TILE['stoelstof'][0]
    X, Y = _grid(n)
    w = _weave(n, 150, X, Y)
    g = 40
    grid = np.maximum(sstep(0.08, 0.03, np.abs((X * g) % 1 - 0.5) - 0.42),
                      sstep(0.08, 0.03, np.abs((Y * g) % 1 - 0.5) - 0.42))
    sag = fbm(rng, n, 2, 2)
    alb = _c(0xececec) * (1 + 0.04 * w + 0.05 * grid)[..., None]
    h = 0.00008 * w + 0.0002 * grid + 0.0015 * sag
    rough = np.clip(0.62 - 0.06 * grid + 0.03 * w, 0, 1)
    return alb, h, rough, 0.0, (T, T)


def gen_vlagstof(rng, n):
    """Vlaggendoek/kleding: fijne binding, zachte plooien."""
    T = TILE['vlagstof'][0]
    X, Y = _grid(n)
    w = _weave(n, 160, X, Y)
    fold = ruis(rng, n, 5, (1.0, 0.2), 70) * 0.7 + ruis(rng, n, 12) * 0.3
    alb = _c(0xf0f0f0) * (1 + 0.04 * w + 0.04 * fold)[..., None]
    h = 0.00006 * w + 0.002 * fold
    rough = np.clip(0.8 + 0.03 * fold, 0, 1)
    return alb, h, rough, 0.0, (T, T)


def gen_glas(rng, n):
    """Interieur achter glas (UV per raam genormaliseerd naar een kwadrant):
    (0,0) donker interieur, (1,0) oranje gordijntjes opzij,
    (0,1) crème plisségordijn half dicht, (1,1) vitrage."""
    X, Y = _grid(n)
    qx = (X >= 0.5).astype(np.int32)
    qy = (Y >= 0.5).astype(np.int32)
    lx = (X - qx * 0.5) / 0.5
    ly = (Y - qy * 0.5) / 0.5
    room = _c(0x27313a)
    shapes = fbm(rng, n, 5, 3)
    dark = room * (0.7 + 0.25 * ly + 0.15 * shapes)[..., None]
    dark = dark * (1 - 0.4 * sstep(0.4, 0.0, ly))[..., None]
    fold = np.sin(lx * math.pi * 16 + 0.6 * ruis(rng, n, 8)) * 0.5 + 0.5
    cur = _c(0xd77a2a) * (0.55 + 0.45 * fold)[..., None]
    side = (lx < 0.22) | (lx > 0.78)
    sides = np.where(side[..., None], cur, dark)
    sides = np.where((ly > 0.9)[..., None], _c(0x6a4a2a), sides)          # roede
    pleat = np.abs(((ly * 22) % 1) - 0.5) * 2
    blind = _c(0xd8cfb8) * (0.72 + 0.28 * pleat)[..., None]
    blinds = np.where((ly > 0.55)[..., None], blind, dark)
    lace_p = (np.sin(lx * math.pi * 80) * np.sin(ly * math.pi * 60)) * 0.5 + 0.5
    lace = _c(0xc8c4ba) * (0.78 + 0.12 * fold + 0.1 * lace_p)[..., None]
    lace = lace * 0.75 + dark * 0.25
    alb = np.where((qx == 0)[..., None] & (qy == 0)[..., None], dark,
                   np.where((qx == 1)[..., None] & (qy == 0)[..., None], sides,
                            np.where((qx == 0)[..., None], blinds, lace)))
    return alb, np.zeros((n, n), np.float32), np.full((n, n), 0.05, np.float32), 0.0, (1.0, 1.0)


GENS = {
    'lak': gen_lak, 'lak_oud': gen_lak_oud, 'chroom': gen_chroom, 'alu': gen_alu, 'kunststof': gen_kunststof,
    'rubber': gen_rubber, 'band': gen_band, 'wang': gen_wang, 'doek': gen_doek, 'stoelstof': gen_stoelstof,
    'vlagstof': gen_vlagstof, 'glas': gen_glas,
}
SEEDS = {k: 3000 + i * 31 for i, k in enumerate(GENS)}
TEXTURED = set(GENS)


def tex_paths(surf):
    b = os.path.join(TEX_DIR, f'{surf}_v{TEX_VERSION}')
    return b + '_albedo.jpg', b + '_normal.jpg', b + '_mr.jpg'


_MEAN = {}


def ensure_textures(force=False):
    os.makedirs(TEX_DIR, exist_ok=True)
    meta_p = os.path.join(TEX_DIR, f'meta_v{TEX_VERSION}.json')
    meta = json.load(open(meta_p)) if os.path.exists(meta_p) else {}
    for surf, fn in GENS.items():
        pa, pn, pm = tex_paths(surf)
        if not force and surf in meta and all(os.path.exists(p) for p in (pa, pn, pm)):
            continue
        n = RES.get(surf, 512)
        rng = np.random.default_rng(SEEDS[surf])
        alb, h, rough, metal, (tu, tv) = fn(rng, n)
        alb = np.clip(alb, 0, 1)
        texlib._save(pa, to_srgb(alb), True, 90)
        texlib._save(pn, normal_map(h, tu, tv), False, 92)
        mr = np.stack([np.ones_like(rough), rough, np.full_like(rough, metal)], -1)
        texlib._save(pm, mr, False, 88)
        meta[surf] = [float(v) for v in alb.reshape(-1, 3).mean(0)]
        print(f'VTEX {surf}: n={n} mean={np.round(meta[surf], 3)} rough={rough.mean():.2f}')
    json.dump(meta, open(meta_p, 'w'))
    _MEAN.update({k: tuple(v) for k, v in meta.items()})


# ====================================================================== materialen

_VMATS = {}


def veh_mat(surf):
    if surf in _VMATS and _VMATS[surf].name in bpy.data.materials:
        return _VMATS[surf]
    m = bpy.data.materials.new('Veh_' + surf)
    m.use_nodes = True
    m.use_backface_culling = True
    nt = m.node_tree
    b = next(nd for nd in nt.nodes if nd.type == 'BSDF_PRINCIPLED')
    vc = nt.nodes.new('ShaderNodeVertexColor')
    vc.layer_name = 'Col'
    if surf in TEXTURED:
        pa, pn, pm = tex_paths(surf)
        ia = nt.nodes.new('ShaderNodeTexImage')
        ia.image = bpy.data.images.load(pa, check_existing=True)
        mx = nt.nodes.new('ShaderNodeMix')
        mx.data_type = 'RGBA'
        mx.blend_type = 'MULTIPLY'
        mx.inputs['Factor'].default_value = 1.0
        ins = [s for s in mx.inputs if s.type == 'RGBA']
        out = [s for s in mx.outputs if s.type == 'RGBA'][0]
        nt.links.new(ia.outputs['Color'], ins[0])
        nt.links.new(vc.outputs['Color'], ins[1])
        nt.links.new(out, b.inputs['Base Color'])
        if surf == 'glas':
            b.inputs['Roughness'].default_value = 0.05
            b.inputs['Metallic'].default_value = 0.0
        else:
            im = nt.nodes.new('ShaderNodeTexImage')
            im.image = bpy.data.images.load(pm, check_existing=True)
            im.image.colorspace_settings.name = 'Non-Color'
            sep = nt.nodes.new('ShaderNodeSeparateColor')
            nt.links.new(im.outputs['Color'], sep.inputs['Color'])
            nt.links.new(sep.outputs['Green'], b.inputs['Roughness'])
            nt.links.new(sep.outputs['Blue'], b.inputs['Metallic'])
            inn = nt.nodes.new('ShaderNodeTexImage')
            inn.image = bpy.data.images.load(pn, check_existing=True)
            inn.image.colorspace_settings.name = 'Non-Color'
            nm = nt.nodes.new('ShaderNodeNormalMap')
            nm.inputs['Strength'].default_value = NSTR.get(surf, 1.0)
            nt.links.new(inn.outputs['Color'], nm.inputs['Color'])
            nt.links.new(nm.outputs['Normal'], b.inputs['Normal'])
    else:
        rough, metal = PLAIN.get(surf, PLAIN['misc'])
        nt.links.new(vc.outputs['Color'], b.inputs['Base Color'])
        b.inputs['Roughness'].default_value = rough
        b.inputs['Metallic'].default_value = metal
        if surf == 'gloei':
            nt.links.new(vc.outputs['Color'], b.inputs['Emission Color'])
            b.inputs['Emission Strength'].default_value = 1.5
    _VMATS[surf] = m
    return m


# ====================================================================== mesh-bouwer

def _lum(c):
    return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]


def _near(c, hexc, tol=0.02):
    r = lin(hexc)
    return all(abs(a - b) < tol for a, b in zip(c, r))


LENS_COLS = (0xc0262c, 0xf0a020, 0xf4f0dc, 0xeef2f4, 0xe9eef2)
DARK_TRIM = (0x2b2d30, 0x1e1f22, 0x2a2c30, 0x202124, 0x18191b)


class VMB(MB):
    """MB met per vlak een oppervlak. Volgorde: context S (wint altijd), anders
    afgeleid uit soort + kleur:
      glass → glas (licht = lens), metal → chroom (licht) / alu,
      gloss → chroom (CHROOM-kleur), lens (lampkleuren), kunststof (donkere
              rand rond de wielkast), anders lak (of lak_oud bij paint='lak_oud'),
      satin → rubber (zwart), alu (neutraal grijs), anders kunststof,
      mat   → doek, glow → gloei."""

    def __init__(self, name, paint='lak', glass_q=(0, 0)):
        super().__init__(name)
        self.paint = paint
        self.glass_q = glass_q
        self.ctx = []          # [dict(surf, q, wheel)]
        self.fsurf = {}
        self.fuv = {}
        self.fmul = {}
        self.fwheel = {}       # face → (inverse matrix, R, h, rr)
        self.wheels = []       # (x, y, R) voor vuil rond de wielkasten

    def _auto(self, c, k):
        lu = _lum(c)
        if k == 'glass':
            return 'lens' if lu > 0.4 else 'glas'
        if k == 'metal':
            return 'chroom' if lu > 0.45 else 'alu'
        if k == 'glow':
            return 'gloei'
        if k == 'gloss':
            if _near(c, 0xd6d9dd):
                return 'chroom'
            if any(_near(c, h) for h in LENS_COLS):
                return 'lens'
            if any(_near(c, h) for h in DARK_TRIM):
                return 'kunststof'
            return self.paint
        if k == 'satin':
            if any(_near(c, h) for h in DARK_TRIM):
                return 'kunststof'
            if lu < 0.025:
                return 'rubber'
            sat = max(c) - min(c)
            if sat < 0.06 * max(max(c), 1e-3) + 0.01 and 0.2 < lu < 0.75:
                return 'alu'
            return 'kunststof'
        return 'doek'

    def face(self, verts, c, k='mat', smooth=False):
        f = super().face(verts, c, k, smooth)
        if f is None:
            return None
        ctx = self.ctx[-1] if self.ctx else None
        s = ctx['surf'] if ctx else self._auto(self.cols[f], k)
        if s == 'glas' and ctx is None:
            q = self.glass_q
        else:
            q = ctx.get('q') if ctx else None
        self.fsurf[f] = s
        if s == 'glas':
            self._glass_uv(f, q or (0, 0))
        elif s == 'band' and ctx and ctx.get('wheel') is not None:
            self.fwheel[f] = ctx['wheel']
        return f

    def _glass_uv(self, f, q):
        """Raam-UV genormaliseerd naar één kwadrant (marge 3 %); kleine of
        gebogen stukken krijgen het midden van het donkere kwadrant."""
        f.normal_update()
        nrm = f.normal
        if len(f.verts) < 4 or f.calc_area() < 0.04 or nrm.length < 0.5:
            self.fuv[f] = {v: (0.25, 0.3) for v in f.verts}
            return
        t, b = texlib._frame(nrm.normalized())
        P = [(v.co.dot(t), v.co.dot(b)) for v in f.verts]
        u0, u1 = min(p[0] for p in P), max(p[0] for p in P)
        v0, v1 = min(p[1] for p in P), max(p[1] for p in P)
        du, dv = max(u1 - u0, 1e-4), max(v1 - v0, 1e-4)
        m = 0.015
        self.fuv[f] = {v: (q[0] * 0.5 + m + (p[0] - u0) / du * (0.5 - 2 * m),
                           q[1] * 0.5 + m + (p[1] - v0) / dv * (0.5 - 2 * m)) for v, p in zip(f.verts, P)}


@contextmanager
def S(mb, surf, **kw):
    """Oppervlak-context: alle vlakken die hierbinnen ontstaan krijgen `surf`.
    q = glaskwadrant, wheel = (inverse matrix, R, h, rr) voor banden."""
    mb.ctx.append(dict(surf=surf, **kw))
    try:
        yield
    finally:
        mb.ctx.pop()


# ====================================================================== UV

def box_uv(p, n, surf):
    tu, tv = TILE.get(surf) or (1.0, 1.0)
    ax, ay, az = abs(n.x), abs(n.y), abs(n.z)
    if az >= ax and az >= ay:
        return (p.x / tu, p.y / tv)
    if ax >= ay:
        return (p.y / tu * (1 if n.x > 0 else -1), p.z / tv)
    return (-p.x / tu * (1 if n.y > 0 else -1), p.z / tv)


def tyre_uv(f, info):
    """Band: loopvlak cilindrisch (geheel aantal profielblokken rond), wangen
    polair. Geeft (oppervlak, {loop: uv})."""
    inv, R, h, rr = info
    n_loc = (inv.to_3x3() @ f.normal).normalized()
    side = abs(n_loc.z) > 0.8
    reps = max(4, round(2 * math.pi * R / 0.24)) if not side else 10
    uvs = []
    for lp in f.loops:
        q = inv @ lp.vert.co
        a = (math.atan2(q.y, q.x) / (2 * math.pi)) % 1.0
        if side:
            r = math.hypot(q.x, q.y)
            uvs.append([a * reps, min(1.0, max(0.0, (r - rr) / max(R - 0.045 - rr, 1e-3)))])
        else:
            uvs.append([a * reps, (q.z + h) / (2 * h) * 0.88 + 0.06])
    us = [u for u, _ in uvs]
    if max(us) - min(us) > reps / 2:
        for uv in uvs:
            if uv[0] < reps / 2:
                uv[0] += reps
    return ('wang' if side else 'band'), [tuple(uv) for uv in uvs]


# ====================================================================== verwering

def _sst(a, b, x):
    t = min(1.0, max(0.0, (x - a) / (b - a)))
    return t * t * (3 - 2 * t)


DIRT = lin(0x5e5040)
DUST = lin(0x8a8070)
RUST = lin(0x6e3416)


def grime(mb, p, n, s):
    """(vuilfactor 0..1, roestfactor 0..1) voor een punt op het voertuig."""
    if s not in BODY:
        return 0.0, 0.0
    z = p.z
    nz = mnoise.noise(p * 3.1 + Vector((1.7, 4.2, 0.3)))
    nz2 = mnoise.noise(p * 9.0 + Vector((5.1, 0.7, 2.9)))
    g = 0.38 * (1.0 - _sst(0.12, 0.95, z)) ** 1.6
    wd = 0.0
    for wx, wy, R in mb.wheels:
        d = math.hypot(p.y - wy, z - R)
        wd = max(wd, _sst(R + 0.6, R + 0.04, d) * (0.4 + 0.6 * _sst(0.2, 0.9, abs(p.x))))
    g += 0.42 * wd
    g *= 0.65 + 0.35 * nz + 0.15 * nz2
    if s == 'band':
        g = 0.18 + 0.2 * (1 - _sst(0.0, 0.4, z))       # stof op het loopvlak
    elif s == 'wang':
        g = 0.12 + 0.3 * (1 - _sst(0.0, 0.5, z))
    rust = 0.0
    if s == 'lak_oud':
        m = 0.5 + 0.5 * mnoise.noise(p * 2.3 + Vector((8.3, 1.1, 6.6))) + 0.25 * nz2
        rust = _sst(0.62, 0.9, m + 0.55 * wd + 0.35 * (1.0 - _sst(0.3, 0.8, z)))
        if n.z > 0.6:        # dak: alleen randen
            rust *= 0.4
    return min(0.85, max(0.0, g)), min(0.9, rust)


def _tint(c, surf):
    if surf == 'glas':
        ref = GLAS_REF
        v = [c[i] / max(ref[i], 1e-4) for i in range(3)]
    elif surf in TEXTURED:
        ref = _MEAN.get(surf, (0.8, 0.8, 0.8))
        v = [c[i] / max(ref[i], 1e-4) for i in range(3)]
    else:
        return c
    mx = max(v)
    if mx > 1.0:
        v = [x / mx for x in v]
    return tuple(v)


AO_K = {'lak': 0.35, 'lak_oud': 0.4, 'chroom': 0.25, 'alu': 0.3, 'kunststof': 0.4, 'rubber': 0.3, 'band': 0.4,
        'wang': 0.4, 'doek': 0.35, 'stoelstof': 0.3, 'vlagstof': 0.25, 'glas': 0.15, 'lens': 0.2, 'gloei': 0.0}


def to_object_veh(mb, coll, cell=(0.45, 0.32)):
    """VMB → object met UV's, materialen per oppervlak en gebakken vuil/roest."""
    bm = mb.bm
    # grote vlakke lakvlakken opknippen zodat vuil en roest per hoekpunt kunnen
    for s in ('lak', 'lak_oud'):
        texlib.CELL[s] = cell
    texlib.tessellate(mb)
    loose = [v for v in bm.verts if not v.link_faces]
    if loose:
        bmesh.ops.delete(bm, geom=loose, context='VERTS')
    bm.faces.ensure_lookup_table()
    bm.normal_update()
    ao = texlib.bake_ao(bm, maxd=2.5)
    uvl = bm.loops.layers.uv.new('UVMap')
    col = bm.loops.layers.float_color.new('Col')
    surfs = []
    for f in bm.faces:
        s = mb.fsurf.get(f, 'misc')
        tuv = None
        if s == 'band' and f in mb.fwheel:
            s, tuv = tyre_uv(f, mb.fwheel[f])
        if s not in surfs:
            surfs.append(s)
        f.material_index = surfs.index(s)
        n = f.normal
        base = mb.cols.get(f, (1, 1, 1))
        ex = mb.fuv.get(f)
        for li, lp in enumerate(f.loops):
            p = lp.vert.co
            if tuv is not None:
                lp[uvl].uv = tuv[li]
            elif ex is not None and lp.vert in ex:
                lp[uvl].uv = ex[lp.vert]
            else:
                lp[uvl].uv = box_uv(p, n, s)
            g, r = grime(mb, p, n, s)
            c = list(base)
            if r > 0:
                c = [c[i] * (1 - r) + RUST[i] * r for i in range(3)]
            if g > 0:
                d = DUST if s in ('band', 'wang') else DIRT
                c = [c[i] * (1 - g) + d[i] * g for i in range(3)]
            c = _tint(c, s)
            w = 1.0 - AO_K.get(s, 0.3) * ao(p, n)
            lp[col] = (min(1.0, c[0] * w), min(1.0, c[1] * w), min(1.0, c[2] * w), 1.0)
    me = bpy.data.meshes.new(mb.name)
    bm.to_mesh(me)
    bm.free()
    for s in surfs:
        me.materials.append(veh_mat(s))
    me.color_attributes.active_color = me.color_attributes['Col']
    me.color_attributes.default_color_name = 'Col'
    me.uv_layers.active = me.uv_layers['UVMap']
    o = bpy.data.objects.new(mb.name, me)
    coll.objects.link(o)
    return o
