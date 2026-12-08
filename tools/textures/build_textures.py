"""Bouwt naadloos tegelbare PBR-grondtextures voor de fietsgame.

Draaien (Blender levert numpy en het JPEG-schrijven):

    /Applications/Blender.app/Contents/MacOS/Blender -b --python-exit-code 1 \
        -P tools/textures/build_textures.py -- [--sets gras,asfalt] [--preview DIR]

Uitvoer in public/textures/:
    <naam>_albedo.jpg  (sRGB)
    <naam>_normal.png  (OpenGL: +Y = groen = omhoog in de texture, tangent space)
    <naam>_rough.jpg   (grijs, ruwheid)
    <naam>_ao.jpg      (grijs, ambient occlusion; alleen sets met reliëf)

Alles is periodiek per constructie: ruis wordt in het frequentiedomein
gefilterd (FFT van witte ruis), Voronoi rekent met modulo-cellen, en alle
gestempelde stenen/sprieten schrijven met wrap-around indices. Er ontstaan
dus nergens naden.
"""

import os
import sys
import zlib
import struct
import time

import numpy as np

N = 1024
HIER = os.path.dirname(os.path.abspath(__file__))
PROJECT = os.path.abspath(os.path.join(HIER, '..', '..'))
UIT = os.path.join(PROJECT, 'public', 'textures')

# Echte maat (meter) die één tegel beslaat.
TEGEL_M = {
    'gras': 4.0, 'gras_droog': 4.0, 'aarde': 4.0, 'grind': 2.0,
    'rots': 6.0, 'asfalt': 4.0, 'kasseien': 2.0, 'blad_ruis': 100.0,
}

# Frequentieassen (cycli per tegel) — één keer uitrekenen.
_FY = (np.fft.fftfreq(N) * N).astype(np.float32)[:, None]
_FX = (np.fft.rfftfreq(N) * N).astype(np.float32)[None, :]
_F2 = _FX ** 2 + _FY ** 2


# ---------------------------------------------------------------------------
# Kleur
# ---------------------------------------------------------------------------

def hex_lin(h):
    """'#rrggbb' (sRGB) → lineaire RGB."""
    h = h.lstrip('#')
    c = np.array([int(h[i:i + 2], 16) / 255.0 for i in (0, 2, 4)], np.float32)
    return srgb_naar_lin(c)


def srgb_naar_lin(c):
    c = np.asarray(c, np.float32)
    return np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4).astype(np.float32)


def lin_naar_srgb(c):
    c = np.clip(c, 0, 1)
    return np.where(c <= 0.0031308, c * 12.92, 1.055 * np.power(c, 1 / 2.4) - 0.055).astype(np.float32)


def palet(*hexen):
    return np.stack([hex_lin(h) for h in hexen])


def mix(a, b, t):
    t = np.asarray(t, np.float32)
    if t.ndim == a.ndim - 1:
        t = t[..., None]
    return a + (b - a) * t


def smoothstep(a, b, x):
    t = np.clip((x - a) / (b - a), 0, 1)
    return t * t * (3 - 2 * t)


# ---------------------------------------------------------------------------
# Periodieke ruis en filters (alles via FFT, dus naadloos)
# ---------------------------------------------------------------------------

def normaliseer(a):
    a = a - a.mean()
    s = a.std()
    return (a / s if s > 0 else a).astype(np.float32)


def ruis(rng, freq, aniso=(1.0, 1.0)):
    """Gladde ruis met kenmerkende schaal `freq` cycli per tegel (gemiddelde 0, std 1).
    aniso=(ax, ay): >1 laat meer frequenties door in die richting (fijner)."""
    w = rng.standard_normal((N, N)).astype(np.float32)
    F = np.fft.rfft2(w)
    G = np.exp(-0.5 * ((_FX / (freq * aniso[0])) ** 2 + (_FY / (freq * aniso[1])) ** 2))
    return normaliseer(np.fft.irfft2(F * G, s=(N, N)))


def fbm(rng, freq, octaven=5, gain=0.5, lac=2.0, aniso=(1.0, 1.0)):
    som = np.zeros((N, N), np.float32)
    amp = 1.0
    for i in range(octaven):
        f = freq * lac ** i
        if f > N / 2:
            break
        som += amp * ruis(rng, f, aniso)
        amp *= gain
    return normaliseer(som)


def ribbel(rng, freq, octaven=5, gain=0.55):
    """Ridged fbm (scherpe kammen), ongeveer 0..1."""
    som = np.zeros((N, N), np.float32)
    amp, tot = 1.0, 0.0
    for i in range(octaven):
        r = 1.0 - np.abs(ruis(rng, freq * 2 ** i)) / 2.5
        som += amp * np.clip(r, 0, 1) ** 2
        tot += amp
        amp *= gain
    return som / tot


def vervaag(a, sigma_px):
    """Gaussische blur in pixels (periodiek)."""
    if sigma_px <= 0:
        return a
    G = np.exp(-2 * np.pi ** 2 * sigma_px ** 2 * _F2 / N ** 2)
    if a.ndim == 3:
        return np.stack([vervaag(a[..., i], sigma_px) for i in range(a.shape[2])], -1)
    return np.fft.irfft2(np.fft.rfft2(a) * G, s=(N, N)).astype(np.float32)


def laagdoorlaat(a, freq):
    """Laat alleen frequenties onder ~freq cycli/tegel door."""
    G = np.exp(-0.5 * _F2 / freq ** 2)
    return np.fft.irfft2(np.fft.rfft2(a) * G, s=(N, N)).astype(np.float32)


def sample(img, x, y):
    """Bilineair samplen met wrap-around."""
    x0 = np.floor(x).astype(np.int64)
    y0 = np.floor(y).astype(np.int64)
    fx = (x - x0).astype(np.float32)
    fy = (y - y0).astype(np.float32)
    x0 %= N
    y0 %= N
    x1 = (x0 + 1) % N
    y1 = (y0 + 1) % N
    a = img[y0, x0] * (1 - fx) + img[y0, x1] * fx
    b = img[y1, x0] * (1 - fx) + img[y1, x1] * fx
    return a * (1 - fy) + b * fy


def punt(img, x, y):
    return img[np.floor(y).astype(np.int64) % N, np.floor(x).astype(np.int64) % N]


_YY, _XX = np.mgrid[0:N, 0:N].astype(np.float32)


def worley(rng, cellen, wx=None, wy=None, jitter=0.9):
    """Periodieke Voronoi. Geeft F1, F2 (in cel-eenheden), cel-id en het
    celpunt (px, py, in cel-eenheden, niet gewrapt) van de dichtstbijzijnde cel."""
    jit = (rng.random((cellen, cellen, 2)) * jitter + (1 - jitter) / 2).astype(np.float32)
    u = (_XX + 0.5 + (0 if wx is None else wx)) * cellen / N
    v = (_YY + 0.5 + (0 if wy is None else wy)) * cellen / N
    iu = np.floor(u).astype(np.int64)
    iv = np.floor(v).astype(np.int64)
    F1 = np.full((N, N), 1e9, np.float32)
    F2 = np.full((N, N), 1e9, np.float32)
    ID = np.zeros((N, N), np.int64)
    PX = np.zeros((N, N), np.float32)
    PY = np.zeros((N, N), np.float32)
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            cx = iu + dx
            cy = iv + dy
            mx = cx % cellen
            my = cy % cellen
            px = cx + jit[my, mx, 0]
            py = cy + jit[my, mx, 1]
            d = np.hypot(u - px, v - py)
            nieuw = d < F1
            F2 = np.where(nieuw, F1, np.minimum(F2, d))
            F1 = np.where(nieuw, d, F1)
            ID = np.where(nieuw, my * cellen + mx, ID)
            PX = np.where(nieuw, px, PX)
            PY = np.where(nieuw, py, PY)
    return F1, F2, ID, PX, PY, u, v


def holtes(h, schalen=((2, 1.0), (6, 0.7), (16, 0.45))):
    """Cavity/AO uit hoogteveld: hoeveel lager een pixel ligt dan zijn omgeving.
    Geeft 'diepte' in dezelfde eenheid als h (>= 0)."""
    tot = np.zeros_like(h)
    for s, w in schalen:
        tot += w * np.maximum(vervaag(h, s) - h, 0)
    return tot


# ---------------------------------------------------------------------------
# Z-buffer 'splat' engine: sprieten en stenen met wrap-around, hoogste wint
# ---------------------------------------------------------------------------

class Splat:
    """Primitieven schrijven (pixelindex, hoogte, s-parameter, id). Per pixel
    wint de hoogste; daarna zoeken we per pixel id → attributen op."""

    HQ = (1 << 30) - 1

    def __init__(self, hmax):
        self.hmax = float(hmax)
        self.buf = np.full(N * N, -1, np.int64)
        self.attrs = {}
        self.aantal = 0

    def nieuw(self, m, **attrs):
        ids = np.arange(self.aantal, self.aantal + m, dtype=np.int64)
        self.aantal += m
        assert self.aantal < (1 << 20), 'te veel primitieven'
        for k, v in attrs.items():
            v = np.asarray(v, np.float32)
            if v.ndim == 0:
                v = np.full(m, v, np.float32)
            self.attrs.setdefault(k, []).append((ids[0], v))
        return ids

    def schrijf(self, idx, h, s, pid):
        hq = (np.clip(h / self.hmax, 0, 1) * self.HQ).astype(np.int64)
        sq = (np.clip(s, 0, 1) * 4095).astype(np.int64)
        key = (hq << 32) | (sq << 20) | pid
        np.maximum.at(self.buf, idx, key)

    def attr(self, naam, standaard):
        """Volledige attribuuttabel (aantal × ...) met standaardwaarde voor primitieven zonder."""
        std = np.asarray(standaard, np.float32)
        tab = np.empty((self.aantal,) + std.shape, np.float32)
        tab[:] = std
        for start, v in self.attrs.get(naam, []):
            tab[start:start + len(v)] = v
        return tab

    def los_op(self):
        b = self.buf
        leeg = b < 0
        pid = np.where(leeg, -1, b & 0xFFFFF).reshape(N, N)
        s = np.where(leeg, 0, (b >> 20) & 0xFFF).reshape(N, N) / 4095.0
        h = np.where(leeg, 0, (b >> 32)).reshape(N, N) / self.HQ * self.hmax
        return pid, h.astype(np.float32), s.astype(np.float32)


def sprieten(eng, rng, x0, y0, theta, L, hb, hr, kromming=0.0, breed=None, **attrs):
    """Grassprieten (van bovenaf): lijntjes van (x0,y0) in richting theta, lengte L px.
    Hoogte loopt op van hb (voet) naar hb+hr (top); s = positie langs de spriet."""
    nb = len(x0)
    pid = eng.nieuw(nb, **attrs)
    k = int(min(28, np.ceil(L.max() * 1.4) + 2))
    t = np.linspace(0, 1, k, dtype=np.float32)[None, :]
    c, sn = np.cos(theta)[:, None], np.sin(theta)[:, None]
    kr = np.broadcast_to(np.asarray(kromming, np.float32), (nb,))[:, None]
    stap = 120000
    for a in range(0, nb, stap):
        sl = slice(a, a + stap)
        Ls = L[sl, None]
        xs = x0[sl, None] + c[sl] * Ls * t - sn[sl] * kr[sl] * Ls * t * t
        ys = y0[sl, None] + sn[sl] * Ls * t + c[sl] * kr[sl] * Ls * t * t
        h = hb[sl, None] + hr[sl, None] * t ** 1.15
        ids = np.broadcast_to(pid[sl, None], xs.shape)
        tt = np.broadcast_to(t, xs.shape)
        idx = (np.floor(ys).astype(np.int64) % N) * N + np.floor(xs).astype(np.int64) % N
        eng.schrijf(idx.ravel(), h.ravel(), tt.ravel(), ids.ravel())
        if breed is not None:
            m = breed[sl]
            if m.any():
                ox = np.round(-sn[sl][m]).astype(np.int64)
                oy = np.round(c[sl][m]).astype(np.int64)
                idx2 = ((np.floor(ys[m]).astype(np.int64) + oy) % N) * N + (np.floor(xs[m]).astype(np.int64) + ox) % N
                eng.schrijf(idx2.ravel(), (h[m] - 0.002).ravel(), tt[m].ravel(), ids[m].ravel())
    return pid


def stenen(eng, rng, cx, cy, a, b, rot, hb, hp, vorm=2.0, profiel=2.0, bol=0.5, hoekig=0.12, **attrs):
    """Stenen als (super)ellipsen met onregelmatige rand en bolle doorsnede.
    a, b: halve assen in px; hb: voethoogte; hp: piekhoogte (m).
    vorm: superellips-exponent (2 = ellips, 3.5 = afgeronde rechthoek).
    profiel/bol: hoogte = hb + hp * (1 - r^profiel)^bol.  s = genormaliseerde straal."""
    m = len(cx)
    pid = eng.nieuw(m, **attrs)
    # Onregelmatige rand: harmonischen 2..6 met willekeurige fase.
    K = np.arange(2, 7, dtype=np.float32)
    amp = (rng.random((m, 5)).astype(np.float32) * hoekig / (K[None, :] ** 0.6))
    fase = rng.random((m, 5)).astype(np.float32) * 2 * np.pi
    R = np.ceil(np.maximum(a, b) * (1 + 2 * hoekig) + 1.5).astype(np.int64)
    vorm = np.broadcast_to(np.asarray(vorm, np.float32), (m,))
    profiel = np.broadcast_to(np.asarray(profiel, np.float32), (m,))
    bol = np.broadcast_to(np.asarray(bol, np.float32), (m,))
    for r in np.unique(R):
        sel = np.nonzero(R == r)[0]
        oy, ox = np.mgrid[-r:r + 1, -r:r + 1]
        ox = ox.ravel().astype(np.float32)
        oy = oy.ravel().astype(np.float32)
        per = max(1, 4_000_000 // len(ox))
        for a0 in range(0, len(sel), per):
            q = sel[a0:a0 + per]
            icx = np.floor(cx[q]).astype(np.int64)
            icy = np.floor(cy[q]).astype(np.int64)
            dx = ox[None, :] + 0.5 - (cx[q] - icx)[:, None]
            dy = oy[None, :] + 0.5 - (cy[q] - icy)[:, None]
            cr, sr = np.cos(rot[q])[:, None], np.sin(rot[q])[:, None]
            u = (dx * cr + dy * sr) / a[q][:, None]
            v = (-dx * sr + dy * cr) / b[q][:, None]
            phi = np.arctan2(v, u)
            rand = 1 + np.sum(amp[q][:, :, None] * np.cos(K[None, :, None] * phi[:, None, :] + fase[q][:, :, None]), axis=1)
            p = vorm[q][:, None]
            rr = (np.abs(u) ** p + np.abs(v) ** p) ** (1 / p) / rand
            binnen = rr < 1
            h = hb[q][:, None] + hp[q][:, None] * np.clip(1 - rr ** profiel[q][:, None], 0, 1) ** bol[q][:, None]
            idx = ((icy[:, None] + oy[None, :].astype(np.int64)) % N) * N + (icx[:, None] + ox[None, :].astype(np.int64)) % N
            ids = np.broadcast_to(pid[q][:, None], idx.shape)
            eng.schrijf(idx[binnen], h[binnen], rr[binnen], ids[binnen])
    return pid


def kleuren(eng, pid, s, naam0='c0', naam1='c1'):
    c0 = eng.attr(naam0, [0, 0, 0])
    c1 = eng.attr(naam1, [0, 0, 0])
    p = np.maximum(pid, 0)
    return mix(c0[p], c1[p], s)


# ---------------------------------------------------------------------------
# Afgeleide kaarten
# ---------------------------------------------------------------------------

def normaalkaart(h_m, tegel_m, sterkte=1.0, blur=0.6):
    """Hoogteveld (meter) → OpenGL tangent-space normaal (uint8 RGB).
    Beeldconventie: rij 0 = boven, v loopt omhoog → ny = +dh/drij."""
    px = tegel_m / N
    h = vervaag(h_m, blur) * sterkte
    # Sobel met wrap-around
    def rol(a, dy, dx):
        return np.roll(np.roll(a, dy, 0), dx, 1)
    gx = ((rol(h, 1, -1) + 2 * rol(h, 0, -1) + rol(h, -1, -1))
          - (rol(h, 1, 1) + 2 * rol(h, 0, 1) + rol(h, -1, 1))) / (8 * px)   # dh/dkolom
    gy = ((rol(h, -1, 1) + 2 * rol(h, -1, 0) + rol(h, -1, -1))
          - (rol(h, 1, 1) + 2 * rol(h, 1, 0) + rol(h, 1, -1))) / (8 * px)   # dh/drij
    n = np.stack([-gx, gy, np.ones_like(gx)], -1)
    n /= np.linalg.norm(n, axis=-1, keepdims=True)
    return np.clip(np.round((n * 0.5 + 0.5) * 255), 0, 255).astype(np.uint8)


def ontvlak(rgb, freq=3.0, mate=0.75):
    """Haal de grootste helderheidsvlekken (≤ freq cycli/tegel) grotendeels weg, zodat
    de tegel op 30-80 m niet als raster herkenbaar wordt. Macro-variatie komt uit blad_ruis."""
    lum = rgb @ np.array([0.2126, 0.7152, 0.0722], np.float32)
    laag = laagdoorlaat(lum, freq)
    gem = lum.mean()
    doel = gem + (laag - gem) * (1 - mate)
    return rgb * (doel / np.maximum(laag, 1e-4))[..., None]


# ---------------------------------------------------------------------------
# Wegschrijven
# ---------------------------------------------------------------------------

def schrijf_png(pad, arr):
    """Eigen PNG-schrijver (8-bit grijs/RGB), kiest het filter dat het kleinst comprimeert."""
    arr = np.ascontiguousarray(arr, np.uint8)
    h, w = arr.shape[:2]
    c = 1 if arr.ndim == 2 else arr.shape[2]
    rij = arr.reshape(h, w * c).astype(np.int16)
    links = np.zeros_like(rij)
    links[:, c:] = rij[:, :-c]
    boven = np.zeros_like(rij)
    boven[1:] = rij[:-1]
    lb = np.zeros_like(rij)
    lb[1:, c:] = rij[:-1, :-c]
    p = links + boven - lb
    pa, pb, pc = np.abs(p - links), np.abs(p - boven), np.abs(p - lb)
    paeth = np.where((pa <= pb) & (pa <= pc), links, np.where(pb <= pc, boven, lb))
    kandidaten = {
        1: rij - links, 2: rij - boven, 3: rij - (links + boven) // 2, 4: rij - paeth,
    }
    beste = None
    for f, d in kandidaten.items():
        raw = np.concatenate([np.full((h, 1), f, np.uint8), (d & 0xFF).astype(np.uint8)], 1).tobytes()
        z = zlib.compress(raw, 9)
        if beste is None or len(z) < len(beste):
            beste = z
    # Ook per rij het filter met de kleinste som van |verschil| (libpng-heuristiek).
    fs = np.array(list(kandidaten))
    ds = np.stack([((d + 128) & 0xFF) - 128 for d in kandidaten.values()])
    keuze = np.abs(ds).sum(2).argmin(0)
    gekozen = ds[keuze, np.arange(h)]
    raw = np.concatenate([fs[keuze][:, None].astype(np.uint8), (gekozen & 0xFF).astype(np.uint8)], 1).tobytes()
    z = zlib.compress(raw, 9)
    if len(z) < len(beste):
        beste = z
    kleurtype = {1: 0, 3: 2, 4: 6}[c]

    def chunk(t, data):
        return struct.pack('>I', len(data)) + t + data + struct.pack('>I', zlib.crc32(t + data) & 0xFFFFFFFF)
    with open(pad, 'wb') as f:
        f.write(b'\x89PNG\r\n\x1a\n')
        f.write(chunk(b'IHDR', struct.pack('>IIBBBBB', w, h, 8, kleurtype, 0, 0, 0)))
        f.write(chunk(b'IDAT', beste))
        f.write(chunk(b'IEND', b''))
    return os.path.getsize(pad)


def schrijf_jpg(pad, data01, kleur=True, max_kb=400):
    """JPEG via Blender. data01: HxWx3 (sRGB 0..1) of HxW (grijs 0..1), beeldconventie."""
    import bpy
    if data01.ndim == 2:
        data01 = np.repeat(data01[..., None], 3, -1)
    h, w = data01.shape[:2]
    img = bpy.data.images.new('tmp_tex', w, h, alpha=False)
    img.colorspace_settings.name = 'sRGB' if kleur else 'Non-Color'
    px = np.ones((h, w, 4), np.float32)
    # Quantiseer zelf naar 8 bit zodat Blender niets afrondt/omrekent.
    px[..., :3] = np.round(np.clip(data01[::-1], 0, 1) * 255) / 255
    img.pixels.foreach_set(px.ravel())
    img.file_format = 'JPEG'
    # max_kb=None: altijd kwaliteit 85, ongeacht de bestandsgrootte.
    for q in (85, 82, 78, 74, 70, 66, 62):
        img.save(filepath=pad, quality=q)
        if max_kb is None or os.path.getsize(pad) <= max_kb * 1024:
            break
    bpy.data.images.remove(img)
    return q


def lees_jpg(pad):
    """Terugladen (voor previews/controle), beeldconventie, 0..1."""
    import bpy
    img = bpy.data.images.load(pad)
    img.colorspace_settings.name = 'Non-Color'
    w, h = img.size
    a = np.empty(w * h * 4, np.float32)
    img.pixels.foreach_get(a)
    bpy.data.images.remove(img)
    return a.reshape(h, w, 4)[::-1, :, :3]


# ---------------------------------------------------------------------------
# Sets
# ---------------------------------------------------------------------------

def _grasveld(rng, cfg):
    """Gedeelde generator voor gras en droog gras: losse sprieten plus pollen
    (sprieten die vanuit een hart naar buiten waaieren), met diepe schaduw ertussen."""
    eng = Splat(0.25)
    # Velden die bepalen waar droge plekken, klaver en dunnere plekken liggen.
    droog = smoothstep(-0.3, 1.5, fbm(rng, cfg['droog_freq'], 4) + cfg['droog_bias'])
    klaver = smoothstep(1.0, 1.7, fbm(rng, 11, 3))
    dicht = 0.7 + 0.3 * smoothstep(-1.5, 1.0, fbm(rng, 9, 4))
    stroming = ruis(rng, 10) * np.pi
    nb = cfg['sprieten']

    # Losse sprieten.
    nl = int(nb * (1 - cfg['pol']))
    x0 = rng.random(nl).astype(np.float32) * N
    y0 = rng.random(nl).astype(np.float32) * N
    houd = rng.random(nl) < punt(dicht, x0, y0)
    x0, y0 = x0[houd], y0[houd]
    nl = len(x0)
    theta = punt(stroming, x0, y0) + rng.normal(0, 1.1, nl).astype(np.float32)
    L = np.clip(rng.lognormal(np.log(cfg['lengte']), 0.38, nl), 2, 24).astype(np.float32)
    hb = rng.random(nl).astype(np.float32) * 0.03
    hr = (0.025 + rng.random(nl) * 0.06).astype(np.float32) * (L / cfg['lengte']) ** 0.5

    # Pollen: sprieten waaieren uit vanuit een hart, hoger in het midden.
    npl = int(nb * cfg['pol'])
    npol = max(1, npl // cfg['per_pol'])
    pcx = rng.random(npol).astype(np.float32) * N
    pcy = rng.random(npol).astype(np.float32) * N
    pr = (cfg['pol_r'] * rng.lognormal(0, 0.35, npol)).astype(np.float32)
    w = rng.integers(0, npol, npl)
    hoek = rng.random(npl).astype(np.float32) * 2 * np.pi
    afst = np.abs(rng.normal(0, 1, npl)).astype(np.float32) * pr[w] * 0.45
    px0 = pcx[w] + np.cos(hoek) * afst
    py0 = pcy[w] + np.sin(hoek) * afst
    pth = hoek + rng.normal(0, 0.45, npl).astype(np.float32)
    pL = np.clip(rng.lognormal(np.log(cfg['lengte'] * 1.3), 0.35, npl), 2, 26).astype(np.float32)
    phb = (0.035 * np.exp(-afst / np.maximum(pr[w], 1)) + rng.random(npl) * 0.01).astype(np.float32)
    phr = (0.03 + rng.random(npl) * 0.06).astype(np.float32)

    x0 = np.concatenate([x0, px0]).astype(np.float32)
    y0 = np.concatenate([y0, py0]).astype(np.float32)
    theta = np.concatenate([theta, pth]).astype(np.float32)
    L = np.concatenate([L, pL])
    hb = np.concatenate([hb, phb])
    hr = np.concatenate([hr, phr])
    nb = len(x0)

    pd = punt(droog, x0, y0)
    is_droog = rng.random(nb) < cfg['droog_min'] + (cfg['droog_max'] - cfg['droog_min']) * pd
    groen, dor = cfg['groen'], cfg['dor']
    kg = groen[rng.integers(0, len(groen), nb)]
    kd = dor[rng.integers(0, len(dor), nb)]
    c = np.where(is_droog[:, None], kd, kg)
    # Natuurlijke spreiding in helderheid en tint.
    c = c * np.exp(rng.normal(0, cfg['spreiding'], (nb, 1))).astype(np.float32)
    c = c * np.exp(rng.normal(0, 0.05, (nb, 3))).astype(np.float32)
    tip = mix(c * 1.2, np.broadcast_to(cfg['tip'], c.shape), 0.25)
    sprieten(eng, rng, x0, y0, theta, L, hb, hr,
             kromming=rng.normal(0, 0.25, nb).astype(np.float32),
             breed=rng.random(nb) < cfg['breed'],
             c0=c * 0.75, c1=tip, ruw=0.88 + rng.random(nb) * 0.08)

    # Klavertjes: drie bolle blaadjes per plantje, alleen in klaverplekken.
    kand = cfg['klaver']
    if kand:
        kx = rng.random(kand).astype(np.float32) * N
        ky = rng.random(kand).astype(np.float32) * N
        ok = rng.random(kand) < punt(klaver, kx, ky)
        kx, ky = kx[ok], ky[ok]
        m = len(kx)
        rot0 = rng.random(m) * 2 * np.pi
        cxs, cys, rots = [], [], []
        for j in range(3):
            hk = rot0 + j * 2 * np.pi / 3
            cxs.append(kx + np.cos(hk) * 2.2)
            cys.append(ky + np.sin(hk) * 2.2)
            rots.append(hk)
        cx = np.concatenate(cxs).astype(np.float32)
        cy = np.concatenate(cys).astype(np.float32)
        rot = np.concatenate(rots).astype(np.float32)
        mm = len(cx)
        hbk = np.tile((0.02 + rng.random(m) * 0.05).astype(np.float32), 3)
        kc = hex_lin('#3d5a2c') * np.exp(rng.normal(0, 0.12, (mm, 1))).astype(np.float32)
        stenen(eng, rng, cx, cy, np.full(mm, 2.6, np.float32), np.full(mm, 2.1, np.float32), rot,
               hbk, np.full(mm, 0.004, np.float32), profiel=2, bol=0.5, hoekig=0.05,
               c0=kc * 1.15, c1=kc * 0.7, ruw=0.82)

    # Bloemetjes (zeldzaam): madeliefjes en boterbloemen.
    for aantal, kleur_b, hart, r in cfg['bloemen']:
        if not aantal:
            continue
        bx = rng.random(aantal).astype(np.float32) * N
        by = rng.random(aantal).astype(np.float32) * N
        rr = (r * (0.8 + rng.random(aantal) * 0.4)).astype(np.float32)
        stenen(eng, rng, bx, by, rr, rr, rng.random(aantal).astype(np.float32) * 6,
               (0.09 + rng.random(aantal) * 0.04).astype(np.float32), np.full(aantal, 0.003, np.float32),
               profiel=2, bol=0.3, hoekig=0.15,
               c0=np.broadcast_to(hex_lin(hart), (aantal, 3)), c1=np.broadcast_to(hex_lin(kleur_b), (aantal, 3)), ruw=0.8)

    pid, h, s = eng.los_op()
    kleur = kleuren(eng, pid, s)
    # Ondergrond (strooisel/aarde) waar geen spriet ligt.
    grond = mix(np.broadcast_to(cfg['grond'][0], (N, N, 3)), np.broadcast_to(cfg['grond'][1], (N, N, 3)),
                smoothstep(-1, 1, fbm(rng, 30, 3)))
    leeg = pid < 0
    kleur = np.where(leeg[..., None], grond, kleur)
    h = np.where(leeg, 0.0, h)
    # Zelfbeschaduwing: lage delen van de zode en gaten tussen sprieten zijn donker.
    diepte = holtes(h, ((1.2, 1.0), (3, 0.7), (8, 0.4)))
    schaduw = (cfg['schaduw'] + (1 - cfg['schaduw']) * np.clip(h / 0.10, 0, 1) ** 0.9) * np.exp(-diepte / cfg['holte'])
    kleur = kleur * schaduw[..., None]
    kleur = kleur * np.exp(0.08 * fbm(rng, 16, 3))[..., None]
    kleur = ontvlak(kleur, 3.0, 0.8)
    ruw = eng.attr('ruw', 0.95)[np.maximum(pid, 0)]
    ruw = np.where(leeg, 0.97, ruw)
    ao = np.exp(-diepte / cfg['holte'])
    return kleur, h, ruw, ao


def maak_gras(rng):
    cfg = dict(
        sprieten=720_000, lengte=7.0, breed=0.3, pol=0.35, per_pol=40, pol_r=7.0,
        droog_freq=11, droog_bias=-0.3, droog_min=0.05, droog_max=0.6, spreiding=0.22,
        groen=palet('#566f2e', '#4c6529', '#5f7834', '#46602a', '#6a8039', '#52692c', '#3f5626'),
        dor=palet('#8f8650', '#9e925a', '#857a45', '#a39a66'),
        tip=hex_lin('#a9a865'),
        klaver=26000,
        bloemen=[(140, '#e9e7de', '#d9b53a', 1.6), (90, '#d8b23a', '#c9a030', 1.3)],
        grond=(hex_lin('#2f2a1f'), hex_lin('#3d3526')),
        schaduw=0.35, holte=0.018,
    )
    return _grasveld(rng, cfg)


def maak_gras_droog(rng):
    cfg = dict(
        sprieten=430_000, lengte=9.0, breed=0.15, pol=0.7, per_pol=70, pol_r=11.0,
        droog_freq=10, droog_bias=0.4, droog_min=0.62, droog_max=0.97, spreiding=0.25,
        groen=palet('#6a6a3a', '#757240', '#5d5b34', '#666538'),
        dor=palet('#a8955f', '#9a8655', '#b3a170', '#8d7b4e', '#a08c5c', '#827248'),
        tip=hex_lin('#c8b98a'),
        klaver=0,
        bloemen=[(70, '#5e4f33', '#463a26', 1.5)],   # uitgebloeide zaadhoofdjes
        grond=(hex_lin('#7e6a50'), hex_lin('#917d61')),
        schaduw=0.45, holte=0.016,
    )
    return _grasveld(rng, cfg)


def maak_aarde(rng):
    eng = Splat(0.08)
    tegel = TEGEL_M['aarde']
    # Basisreliëf: golvend met kluitjes, gladder waar banden de grond aandrukken.
    aangedrukt = smoothstep(-0.3, 0.9, fbm(rng, 5, 4))
    basis = 0.012 * fbm(rng, 6, 6, 0.55) + 0.006 * fbm(rng, 40, 4, 0.6)
    basis = mix(basis[..., None], vervaag(basis, 5)[..., None], 0.75 * aangedrukt)[..., 0]
    # Kluiten (losse aarde) en steentjes.
    nk = 9000
    kx = rng.random(nk).astype(np.float32) * N
    ky = rng.random(nk).astype(np.float32) * N
    los = rng.random(nk) > punt(aangedrukt, kx, ky) * 0.8
    kx, ky = kx[los], ky[los]
    nk = len(kx)
    kr = np.clip(rng.lognormal(np.log(2.6), 0.45, nk), 1, 9).astype(np.float32)
    kc = palet('#6b5641', '#5e4b38', '#76604a', '#584633')[rng.integers(0, 4, nk)]
    kc = kc * np.exp(rng.normal(0, 0.1, (nk, 1))).astype(np.float32)
    stenen(eng, rng, kx, ky, kr, kr * (0.7 + rng.random(nk) * 0.3).astype(np.float32),
           (rng.random(nk) * np.pi).astype(np.float32), np.full(nk, 0.02, np.float32),
           (kr * 0.0016).astype(np.float32), profiel=2, bol=0.6, hoekig=0.25,
           c0=kc * 1.1, c1=kc * 0.75, ruw=0.96)
    ns = 4500
    sx = rng.random(ns).astype(np.float32) * N
    sy = rng.random(ns).astype(np.float32) * N
    sr = np.clip(rng.lognormal(np.log(1.8), 0.5, ns), 0.8, 9).astype(np.float32)
    sc = palet('#8b8479', '#9c9284', '#a9a294', '#7a7268', '#b3a58f', '#6e655b')[rng.integers(0, 6, ns)]
    sc = sc * np.exp(rng.normal(0, 0.12, (ns, 1))).astype(np.float32)
    stenen(eng, rng, sx, sy, sr, sr * (0.6 + rng.random(ns) * 0.4).astype(np.float32),
           (rng.random(ns) * np.pi).astype(np.float32), np.full(ns, 0.019, np.float32),
           (sr * 0.0016).astype(np.float32), profiel=2.2, bol=0.5, hoekig=0.2,
           c0=sc * 1.1, c1=sc * 0.8, ruw=0.8)
    # Strootjes en worteltjes.
    nst = 2500
    stx = rng.random(nst).astype(np.float32) * N
    sty = rng.random(nst).astype(np.float32) * N
    stc = palet('#9a8458', '#7d6a48', '#4a3a2a')[rng.integers(0, 3, nst)]
    sprieten(eng, rng, stx, sty, (rng.random(nst) * 2 * np.pi).astype(np.float32),
             np.clip(rng.lognormal(np.log(6), 0.4, nst), 2, 16).astype(np.float32),
             np.full(nst, 0.0185, np.float32), np.full(nst, 0.002, np.float32),
             kromming=rng.normal(0, 0.2, nst).astype(np.float32),
             c0=stc, c1=stc * 0.9, ruw=0.9)
    pid, hs, s = eng.los_op()
    hs = hs - 0.02
    h = np.maximum(basis, np.where(pid >= 0, hs + basis * 0.5, -1))
    # Grondkleur: mengsel van tinten, vochtiger (donkerder) in de laagtes.
    t1 = smoothstep(-1.2, 1.2, fbm(rng, 9, 4))
    t2 = smoothstep(-1, 1.5, fbm(rng, 25, 3))
    grond = mix(mix(np.broadcast_to(hex_lin('#6c5844'), (N, N, 3)), np.broadcast_to(hex_lin('#5a4835'), (N, N, 3)), t1),
                np.broadcast_to(hex_lin('#80705a'), (N, N, 3)), 0.5 * t2)
    grond = mix(grond, grond * 0.78, aangedrukt * 0.6)
    korrel = np.exp(0.12 * ruis(rng, 300))
    grond = grond * korrel[..., None]
    kleur = np.where((pid >= 0)[..., None], kleuren(eng, pid, s), grond)
    diepte = holtes(h, ((2, 1.0), (8, 0.6)))
    kleur = kleur * np.exp(-diepte / 0.004 * 0.35)[..., None]
    kleur = ontvlak(kleur, 3.0, 0.75)
    ruw = np.where(pid >= 0, eng.attr('ruw', 0.95)[np.maximum(pid, 0)], 0.95 - 0.12 * aangedrukt)
    ao = np.exp(-diepte / 0.004 * 0.6)
    return kleur, h, ruw, ao


def maak_grind(rng):
    eng = Splat(0.05)
    # Veel steentjes van verschillende maat, hoekig (gebroken steenslag) en wat ronde.
    ns = 42000
    cx = rng.random(ns).astype(np.float32) * N
    cy = rng.random(ns).astype(np.float32) * N
    r = np.clip(rng.lognormal(np.log(3.6), 0.42, ns), 1.0, 13).astype(np.float32)
    rek = (0.6 + rng.random(ns) * 0.4).astype(np.float32)
    pal = palet('#8e8b85', '#a29e95', '#787570', '#b3a68e', '#a89b82', '#5f5d59', '#c6c1b5', '#97806b', '#8a8478')
    gew = np.array([16, 14, 12, 10, 9, 5, 4, 3, 10], np.float64)
    c = pal[rng.choice(len(pal), ns, p=gew / gew.sum())]
    c = c * np.exp(rng.normal(0, 0.12, (ns, 1))).astype(np.float32)
    c = c * np.exp(rng.normal(0, 0.03, (ns, 3))).astype(np.float32)
    hb = (rng.random(ns) * 0.006).astype(np.float32)
    stenen(eng, rng, cx, cy, r, r * rek, (rng.random(ns) * np.pi).astype(np.float32), hb,
           (r * 0.0012 * (0.7 + rng.random(ns) * 0.5)).astype(np.float32),
           vorm=(2.0 + rng.random(ns) * 0.8).astype(np.float32), profiel=1.8, bol=0.55,
           hoekig=0.22, c0=c * 1.08, c1=c * 0.72, ruw=(0.7 + rng.random(ns) * 0.15))
    pid, h, s = eng.los_op()
    # Fijn materiaal (zand/stof) tussen de stenen.
    stof = mix(np.broadcast_to(hex_lin('#7d766a'), (N, N, 3)), np.broadcast_to(hex_lin('#958b7a'), (N, N, 3)),
               smoothstep(-1, 1, fbm(rng, 40, 3)))
    stof = stof * np.exp(0.15 * ruis(rng, 350))[..., None]
    leeg = pid < 0
    h = np.where(leeg, 0.002 * (1 + ruis(rng, 120) * 0.5), h)
    kleur = np.where(leeg[..., None], stof, kleuren(eng, pid, s))
    # Stoflaag die over de stenen ligt (vooral op lage stenen) en spikkel.
    stoflaag = smoothstep(-0.5, 1.6, fbm(rng, 12, 4)) * 0.35 * np.clip(1 - h / 0.012, 0, 1)
    kleur = mix(kleur, stof * 1.05, stoflaag)
    kleur = kleur * np.exp(0.07 * ruis(rng, 400))[..., None]
    diepte = holtes(h, ((1.5, 1.0), (4, 0.8), (10, 0.4)))
    ao = np.exp(-diepte / 0.003)
    kleur = kleur * (0.45 + 0.55 * ao)[..., None]
    kleur = ontvlak(kleur, 3.0, 0.8)
    ruw = np.where(leeg, 0.96, eng.attr('ruw', 0.85)[np.maximum(pid, 0)])
    ruw = np.clip(ruw + stoflaag * 0.3, 0, 1)
    return kleur, h, ruw, ao


def maak_rots(rng):
    tegel = TEGEL_M['rots']
    # Matige domein-warp: breuklijnen blijven hoekig maar niet kaarsrecht.
    wx = 10 * fbm(rng, 3, 3) + 2.5 * fbm(rng, 24, 3)
    wy = 10 * fbm(rng, 3, 3) + 2.5 * fbm(rng, 24, 3)
    # Drie niveaus van breukvlakken: per Voronoi-cel een eigen vlak.
    F1, F2, ID, PX, PY, u, v = worley(rng, 6, wx, wy, 0.85)
    A, B = rng.normal(0, 0.32, (2, 36)).astype(np.float32)
    C = rng.normal(0, 0.15, 36).astype(np.float32)
    facet = (A[ID] * (u - PX) + B[ID] * (v - PY)) * (tegel / 6) + C[ID]
    G1, G2, GID, GX, GY, gu, gv = worley(rng, 17, wx * 0.6, wy * 0.6, 0.9)
    A2, B2 = rng.normal(0, 0.15, (2, 289)).astype(np.float32)
    C2 = rng.normal(0, 0.03, 289).astype(np.float32)
    facet2 = (A2[GID] * (gu - GX) + B2[GID] * (gv - GY)) * (tegel / 17) + C2[GID]
    H1, H2, HID, HX, HY, hu, hv = worley(rng, 45, wx * 0.3, wy * 0.3, 0.9)
    A3, B3 = rng.normal(0, 0.12, (2, 45 * 45)).astype(np.float32)
    facet3 = (A3[HID] * (hu - HX) + B3[HID] * (hv - HY)) * (tegel / 45)
    # Voegen/scheuren (in px, ongeveer loodrechte afstand tot de celrand).
    e1 = (F2 - F1) * N / 6 * 0.5
    e2 = (G2 - G1) * N / 17 * 0.5
    breed1 = 1.0 + 2.2 * smoothstep(-1, 1.2, ruis(rng, 10))
    voeg1 = np.exp(-(e1 / breed1) ** 2) * smoothstep(-0.4, 0.5, ruis(rng, 5))
    voeg2 = np.exp(-(e2 / 1.1) ** 2) * smoothstep(0.3, 1.1, fbm(rng, 5, 3))
    gelaagd = fbm(rng, 4, 4, 0.5, 2.0, aniso=(0.4, 2.0))        # liggende banken
    ruwh = ribbel(rng, 14, 6) - 0.5
    fijn = fbm(rng, 60, 4, 0.55)
    h = (0.35 * facet + 0.12 * facet2 + 0.04 * facet3 + 0.01 * gelaagd + 0.08 * ruwh + 0.004 * fijn
         - 0.08 * voeg1 - 0.03 * voeg2)
    # Kleur: lichtgrijze kalksteen met beige zweem.
    t1 = smoothstep(-1.4, 1.4, fbm(rng, 5, 5) + 1.2 * C[ID] / 0.15)
    steen = mix(np.broadcast_to(hex_lin('#a39e94'), (N, N, 3)), np.broadcast_to(hex_lin('#8a857b'), (N, N, 3)), t1)
    steen = mix(steen, np.broadcast_to(hex_lin('#b4ad9e'), (N, N, 3)), 0.45 * smoothstep(0.3, 1.5, fbm(rng, 9, 4)))
    tint = rng.normal(0, 0.05, 45 * 45).astype(np.float32)
    tint2 = rng.normal(0, 0.07, 289).astype(np.float32)
    steen = steen * np.exp(tint[HID] + tint2[GID] + 0.12 * (ruwh + 0.0) + 0.06 * fijn + 0.05 * ruis(rng, 260))[..., None]
    steen = steen * np.exp(0.03 * gelaagd)[..., None]
    # Verticale verweringsstrepen (regenwater) — anisotrope ruis, langgerekt in v.
    strepen = smoothstep(0.3, 1.8, fbm(rng, 10, 4, 0.5, 2.0, aniso=(3.0, 0.35)))
    steen = steen * (1 - 0.2 * strepen)[..., None]
    # Korstmossen met rafelige randen; gele/oranje en zwarte stippen.
    lm = fbm(rng, 14, 5, 0.6)
    licheen = smoothstep(0.6, 1.4, lm) * (0.5 + 0.5 * smoothstep(-0.8, 0.8, ruis(rng, 90)))
    steen = mix(steen, np.broadcast_to(hex_lin('#a3a587'), (N, N, 3)), 0.6 * licheen)
    geel = smoothstep(1.3, 1.9, fbm(rng, 18, 4, 0.6)) * (0.5 + 0.5 * smoothstep(-0.5, 0.8, ruis(rng, 120)))
    steen = mix(steen, np.broadcast_to(hex_lin('#a49c5e'), (N, N, 3)), 0.55 * geel)
    S1, _, SID, *_ = worley(rng, 120, None, None, 0.9)
    stip_kans = rng.random(120 * 120)
    oranje = (S1 < 0.25) & (stip_kans[SID] < 0.06) & (lm > -0.2)
    zwart = (S1 < 0.25) & (stip_kans[SID] > 0.88)
    steen = np.where(oranje[..., None], mix(steen, np.broadcast_to(hex_lin('#a8783f'), (N, N, 3)), 0.7), steen)
    steen = np.where(zwart[..., None], mix(steen, np.broadcast_to(hex_lin('#3a3731'), (N, N, 3)), 0.6), steen)
    # Voegen donker en aangeslagen.
    voeg = np.clip(voeg1 * 0.85 + voeg2 * 0.5, 0, 1)
    steen = mix(steen, np.broadcast_to(hex_lin('#3c3832'), (N, N, 3)), voeg * 0.8)
    diepte = holtes(h, ((3, 1.0), (10, 0.6), (30, 0.3)))
    ao = np.exp(-diepte / 0.03)
    kleur = steen * (0.6 + 0.4 * ao)[..., None]
    kleur = ontvlak(kleur, 2.5, 0.7)
    ruw = np.clip(0.84 + 0.03 * fijn + 0.08 * licheen + 0.06 * voeg, 0, 1)
    return kleur, h, ruw, ao


def maak_asfalt(rng):
    eng = Splat(0.006)
    # Steenslag in de toplaag (enrobé 0/10: 4-10 mm → 1-2.5 px), afgesleten: vlakke toppen.
    ns = 92000
    cx = rng.random(ns).astype(np.float32) * N
    cy = rng.random(ns).astype(np.float32) * N
    r = np.clip(rng.lognormal(np.log(1.45), 0.35, ns), 0.7, 3.8).astype(np.float32)
    pal = palet('#77746f', '#8a8680', '#65625e', '#9d988f', '#7a7066', '#56544f', '#b0aba1')
    gew = np.array([20, 14, 18, 8, 6, 12, 3], np.float64)
    c = pal[rng.choice(len(pal), ns, p=gew / gew.sum())]
    c = c * np.exp(rng.normal(0, 0.12, (ns, 1))).astype(np.float32)
    hp = (r * 0.00035 * (0.6 + rng.random(ns) * 0.6)).astype(np.float32)
    stenen(eng, rng, cx, cy, r, r * (0.6 + rng.random(ns) * 0.4).astype(np.float32),
           (rng.random(ns) * np.pi).astype(np.float32), np.full(ns, 0.0015, np.float32), hp,
           vorm=2.3, profiel=4.0, bol=0.35, hoekig=0.18,
           c0=c * 1.1, c1=c * 0.75, ruw=(0.62 + rng.random(ns) * 0.18))
    pid, hs, s = eng.los_op()
    steen = pid >= 0
    # Bindmiddel/mortel: donkergrijs, verweerd (lichter) en met holtes (open structuur).
    matrix_h = 0.0012 + 0.0003 * fbm(rng, 80, 4)
    P1, _, PID, *_ = worley(rng, 220, None, None, 1.0)
    porie = (P1 < 0.30) & (rng.random(220 * 220)[PID] < 0.5)
    matrix_h = np.where(porie, matrix_h - 0.0012 * (1 - P1 / 0.30), matrix_h)
    h = np.where(steen, np.maximum(hs, matrix_h), matrix_h)
    t = smoothstep(-1.2, 1.2, fbm(rng, 7, 5))
    matrix = mix(np.broadcast_to(hex_lin('#484643'), (N, N, 3)), np.broadcast_to(hex_lin('#53504c'), (N, N, 3)), t)
    matrix = matrix * np.exp(0.10 * ruis(rng, 300))[..., None]
    kleur = np.where(steen[..., None], kleuren(eng, pid, s), matrix)
    kleur = np.where(porie[..., None], kleur * 0.45, kleur)
    ruw = np.where(steen, eng.attr('ruw', 0.9)[np.maximum(pid, 0)], 0.93)

    # Teerplekken (uitgezweet bitumen): iets donkerder en gladder, bewust subtiel
    # zodat ze bij herhaling niet als patroon opvallen.
    teer = 0.3 * smoothstep(1.4, 1.8, fbm(rng, 6, 5, 0.6)) * (0.6 + 0.4 * smoothstep(-0.5, 0.5, ruis(rng, 60)))
    kleur = mix(kleur, hex_lin('#2c2b29') * np.exp(0.06 * ruis(rng, 200))[..., None], teer)
    h = mix(h[..., None], vervaag(h, 1.5)[..., None] + 0.0003, teer)[..., 0]
    ruw = ruw - 0.15 * teer

    # Scheuren: Voronoi-randen met matige warp (geen eilandjes), maar alleen hier en daar.
    wx = 16 * fbm(rng, 3, 3) + 1.5 * ruis(rng, 90)
    wy = 16 * fbm(rng, 3, 3) + 1.5 * ruis(rng, 90)
    F1, F2, *_ = worley(rng, 6, wx, wy, 0.9)
    rand = (F2 - F1) * N / 6 * 0.5
    sc_mask = smoothstep(0.0, 0.6, fbm(rng, 3, 3))
    breedte = 0.7 + 0.5 * smoothstep(-1, 1, ruis(rng, 40))
    scheur = np.exp(-(rand / breedte) ** 2) * sc_mask
    G1, G2, *_ = worley(rng, 15, wx * 0.5 + 2 * ruis(rng, 60), wy * 0.5 + 2 * ruis(rng, 60), 0.95)
    rand2 = (G2 - G1) * N / 15 * 0.5
    scheur2 = np.exp(-(rand2 / 0.6) ** 2) * smoothstep(0.9, 1.5, fbm(rng, 4, 3)) * 0.7
    scheur = np.clip(scheur + scheur2, 0, 1)
    # Een deel van de grote scheuren is gedicht met bitumen (typisch Franse 'pontage').
    gedicht = np.exp(-(rand / 2.8) ** 2) * smoothstep(0.8, 1.2, fbm(rng, 3, 3)) * sc_mask
    kleur = mix(kleur, kleur * 0.4, scheur * (1 - gedicht))
    kleur = mix(kleur, np.broadcast_to(hex_lin('#1e1d1c'), (N, N, 3)), 0.85 * gedicht)
    h = h - 0.0015 * scheur * (1 - gedicht) + 0.0004 * gedicht
    ruw = mix(ruw[..., None], np.full((N, N, 1), 0.55, np.float32), gedicht)[..., 0]

    # Stof/vuil dat de korrels dempt.
    stof = smoothstep(-0.4, 1.4, fbm(rng, 9, 4)) * 0.15
    kleur = mix(kleur, np.broadcast_to(hex_lin('#625d56'), (N, N, 3)), stof)
    diepte = holtes(h, ((1.0, 1.0), (3, 0.6)))
    ao = np.exp(-diepte / 0.0008)
    kleur = kleur * (0.7 + 0.3 * ao)[..., None]
    kleur = ontvlak(kleur, 3.0, 0.85)
    ruw = np.clip(ruw + 0.04 * ruis(rng, 150), 0.45, 1)
    return kleur, h, ruw, ao


def maak_kasseien(rng):
    eng = Splat(0.06)
    rijen = 16
    hoogte_rij = N / rijen                      # 64 px = 12.5 cm
    # Rijen golven een beetje (periodiek in x).
    fasen = rng.random((rijen, 3)) * 2 * np.pi
    amps = rng.normal(0, 1.8, (rijen, 3))
    cxs, cys, as_, bs, rots = [], [], [], [], []
    for ri in range(rijen):
        lengtes = []
        while sum(lengtes) < N:
            lengtes.append(np.clip(rng.normal(96, 15), 66, 130))
        lengtes = np.array(lengtes)
        if sum(lengtes) - N > lengtes[-1] / 2:
            lengtes = lengtes[:-1]
        lengtes *= N / lengtes.sum()
        start = rng.random() * N
        mid = start + np.cumsum(lengtes) - lengtes / 2
        voeg_x = rng.uniform(8, 18, len(lengtes))
        voeg_y = rng.uniform(8, 15, len(lengtes))
        golf = sum(amps[ri, k] * np.sin(2 * np.pi * (k + 1) * mid / N + fasen[ri, k]) for k in range(3))
        cxs.append(mid + rng.normal(0, 2.5, len(mid)))
        # +20 px: de rijvoegen vallen niet precies op de tegelrand.
        cys.append((ri + 0.5) * hoogte_rij + 20 + golf + rng.normal(0, 2.2, len(mid)))
        as_.append((lengtes - voeg_x) / 2 * rng.uniform(0.84, 1.0, len(mid)))
        bs.append((hoogte_rij - voeg_y) / 2 * rng.uniform(0.84, 1.03, len(mid)))
        rots.append(rng.normal(0, 0.08, len(mid)))
    cx = np.concatenate(cxs).astype(np.float32)
    cy = np.concatenate(cys).astype(np.float32)
    a = np.concatenate(as_).astype(np.float32)
    b = np.concatenate(bs).astype(np.float32)
    rot = np.concatenate(rots).astype(np.float32)
    m = len(cx)
    # Graniet/zandsteen: grijs, blauwgrijs en bruingrijs, vuil.
    pal = palet('#6b6762', '#77726b', '#5e5b57', '#6a6a69', '#716659', '#827c72', '#575450', '#7a675d')
    gew = np.array([18, 14, 14, 10, 10, 6, 10, 3], np.float64)
    c = pal[rng.choice(len(pal), m, p=gew / gew.sum())]
    c = c * np.exp(rng.normal(0, 0.1, (m, 1))).astype(np.float32)
    modder = hex_lin('#55463a')
    # Hoogte: bolle, afgesleten koppen; sommige stenen staan hoger/lager of scheef.
    hb = (0.012 + rng.normal(0, 0.004, m)).astype(np.float32)
    hp = (0.024 + rng.normal(0, 0.005, m)).astype(np.float32)
    stenen(eng, rng, cx, cy, a, b, rot, hb, hp,
           vorm=(2.4 + rng.random(m) * 1.2).astype(np.float32), profiel=2.2, bol=0.55, hoekig=0.14,
           c0=c * 1.08, c1=mix(c * 0.8, np.broadcast_to(modder, c.shape), 0.45), ruw=(0.6 + rng.random(m) * 0.12))
    pid, hs, s = eng.los_op()
    steen = pid >= 0
    # Kanteling per steen plus lichte oneffenheden in het (gladgereden) oppervlak.
    kantel_x = rng.normal(0, 0.06, m).astype(np.float32)
    kantel_y = rng.normal(0, 0.06, m).astype(np.float32)
    p = np.maximum(pid, 0)
    px_m = TEGEL_M['kasseien'] / N
    dxm = ((_XX - cx[p] + N / 2) % N - N / 2) * px_m
    dym = ((_YY - cy[p] + N / 2) % N - N / 2) * px_m
    hs = hs + (kantel_x[p] * dxm + kantel_y[p] * dym) + 0.0005 * fbm(rng, 70, 4, 0.55) + 0.0015 * fbm(rng, 18, 3)
    # Voegen: donkere aarde/zand met mos.
    zand = mix(np.broadcast_to(hex_lin('#3f362c'), (N, N, 3)), np.broadcast_to(hex_lin('#5e5244'), (N, N, 3)),
               smoothstep(-1, 1.2, fbm(rng, 30, 4)))
    mos = smoothstep(0.3, 1.3, fbm(rng, 8, 4))
    zand = mix(zand, np.broadcast_to(hex_lin('#3b4429'), (N, N, 3)), 0.55 * mos)
    zand = zand * np.exp(0.15 * ruis(rng, 300))[..., None]
    voeg_h = 0.004 + 0.003 * fbm(rng, 50, 3)
    h = np.where(steen, np.maximum(hs, voeg_h), voeg_h)
    kleur = np.where(steen[..., None], kleuren(eng, pid, s), zand)
    # Granietspikkel en vlekken op de stenen.
    spikkel = np.exp(0.12 * ruis(rng, 380) + 0.06 * ruis(rng, 120))
    kleur = np.where(steen[..., None], kleur * spikkel[..., None], kleur)
    # Modderspatten (vooral aan stenen die laag liggen) en droge modderfilm.
    modderveld = smoothstep(0.4, 1.4, fbm(rng, 10, 5)) * np.clip(1.4 - (h / 0.035), 0, 1)
    kleur = mix(kleur, np.broadcast_to(hex_lin('#5f5040'), (N, N, 3)), 0.55 * modderveld)
    # Gras in de voegen (alleen waar geen steen ligt), vooral in sommige zones.
    gzone = smoothstep(0.2, 1.1, fbm(rng, 6, 3))
    ng = 200000
    gx = rng.random(ng).astype(np.float32) * N
    gy = rng.random(ng).astype(np.float32) * N
    in_voeg = (~steen)[np.floor(gy).astype(int) % N, np.floor(gx).astype(int) % N]
    kies = in_voeg & (rng.random(ng) < 0.08 + 0.8 * punt(gzone, gx, gy))
    gx, gy = gx[kies], gy[kies]
    ng = len(gx)
    geng = Splat(0.06)
    gc = palet('#4a5a2c', '#56662f', '#62693a', '#7a7046')[rng.integers(0, 4, ng)]
    gc = gc * np.exp(rng.normal(0, 0.18, (ng, 1))).astype(np.float32)
    sprieten(geng, rng, gx, gy, (rng.random(ng) * 2 * np.pi).astype(np.float32),
             np.clip(rng.lognormal(np.log(7), 0.4, ng), 2, 20).astype(np.float32),
             (0.003 + rng.random(ng) * 0.006).astype(np.float32), (0.01 + rng.random(ng) * 0.025).astype(np.float32),
             kromming=rng.normal(0, 0.3, ng).astype(np.float32), c0=gc * 0.55, c1=gc, ruw=0.92)
    gpid, gh, gs = geng.los_op()
    gras = (gpid >= 0) & (gh > h)
    kleur = np.where(gras[..., None], kleuren(geng, gpid, gs) * (0.5 + 0.5 * np.clip(gh / 0.03, 0, 1))[..., None], kleur)
    h = np.where(gras, gh, h)
    diepte = holtes(h, ((2, 1.0), (6, 0.8), (16, 0.4)))
    ao = np.exp(-diepte / 0.006)
    kleur = kleur * (0.5 + 0.5 * ao)[..., None]
    kleur = ontvlak(kleur, 3.0, 0.7)
    ruw = np.where(steen, eng.attr('ruw', 0.7)[p], 0.96)
    ruw = np.where(steen, ruw + 0.18 * np.clip(s, 0, 1) ** 2 + 0.25 * modderveld, ruw)
    ruw = np.where(gras, 0.92, ruw)
    return kleur, h, np.clip(ruw, 0, 1), ao


def maak_blad_ruis(rng):
    v = 0.6 * fbm(rng, 2.5, 5, 0.55) + 0.25 * fbm(rng, 7, 4, 0.5)
    v = normaliseer(v)
    return np.clip(0.5 + 0.16 * v, 0, 1)


SETS = {
    # naam: (maker, normaalsterkte, blur normaal (px), ao-bestand?)
    'gras': (maak_gras, 0.35, 1.0, False),
    'gras_droog': (maak_gras_droog, 0.35, 1.0, False),
    'aarde': (maak_aarde, 1.0, 0.8, True),
    'grind': (maak_grind, 1.0, 0.7, True),
    'rots': (maak_rots, 0.8, 0.8, True),
    'asfalt': (maak_asfalt, 4.0, 0.7, False),
    'kasseien': (maak_kasseien, 1.0, 0.8, True),
    'blad_ruis': (maak_blad_ruis, None, None, False),
}


# ---------------------------------------------------------------------------
# Previews
# ---------------------------------------------------------------------------

def _verklein(a, f):
    h, w = a.shape[:2]
    return a.reshape(h // f, f, w // f, f, *a.shape[2:]).mean((1, 3))


def preview(naam, alb_srgb01, normaal_u8, map_):
    """Contactvel: boven 3×3 albedo | 3×3 belicht (scherend licht), onder op ware
    grootte een uitsnede rond de tegelhoek (naad loopt door het midden)."""
    alb_lin = srgb_naar_lin(alb_srgb01)
    if alb_lin.ndim == 2:
        alb_lin = np.repeat(alb_lin[..., None], 3, -1)
    if normaal_u8 is not None:
        n = normaal_u8.astype(np.float32) / 255 * 2 - 1
        L = np.array([-0.62, 0.62, 0.48], np.float32)   # van linksboven, laag (~29°)
        L /= np.linalg.norm(L)
        nl = np.clip(n @ L, 0, 1)
        belicht = alb_lin * (0.12 + 1.5 * nl)[..., None]
    else:
        belicht = alb_lin
    a3 = np.tile(alb_lin, (3, 3, 1))
    b3 = np.tile(belicht, (3, 3, 1))
    boven = np.concatenate([_verklein(a3, 3), _verklein(b3, 3)], 1)
    sl = slice(N - N // 2, N + N // 2)
    onder = np.concatenate([a3[sl, sl], b3[sl, sl]], 1)
    vel = np.concatenate([boven, onder], 0)
    os.makedirs(map_, exist_ok=True)
    schrijf_png(os.path.join(map_, f'{naam}_preview.png'), np.round(lin_naar_srgb(vel) * 255).astype(np.uint8))


def naad_score(a):
    """Percentiel van de sprong over de tegelrand t.o.v. alle buursprongen binnen
    de tegel (x, y). Een echte naad geeft ~1.0; naadloos ligt ergens middenin."""
    a = a.astype(np.float32)
    if a.ndim == 3:
        a = a.mean(-1)
    dx = np.abs(np.diff(np.concatenate([a, a[:, :1]], 1), axis=1)).mean(0)
    dy = np.abs(np.diff(np.concatenate([a, a[:1]], 0), axis=0)).mean(1)
    return float((dx < dx[-1]).mean()), float((dy < dy[-1]).mean())


# ---------------------------------------------------------------------------

def bouw(naam, preview_map=None):
    t0 = time.time()
    maker, sterkte, blur, met_ao = SETS[naam]
    seed = sum(ord(c) * (i + 1) for i, c in enumerate(naam)) + 7
    rng = np.random.default_rng(seed)
    os.makedirs(UIT, exist_ok=True)
    pad = lambda s, ext: os.path.join(UIT, f'{naam}_{s}.{ext}')
    if naam == 'blad_ruis':
        g = maker(rng)
        schrijf_jpg(pad('albedo', 'jpg'), g, kleur=False)
        if preview_map:
            preview(naam, lees_jpg(pad('albedo', 'jpg')), None, preview_map)
        print(f'[{naam}] klaar in {time.time() - t0:.1f}s, naad {naad_score(g)}')
        return
    kleur_lin, h, ruw, ao = maker(rng)
    alb = lin_naar_srgb(kleur_lin)
    # Albedo altijd op kwaliteit 85 (grootte is geen bezwaar).
    q = schrijf_jpg(pad('albedo', 'jpg'), alb, kleur=True, max_kb=None)
    # Normaalkaart op volle scherpte: alleen de kleine anti-aliasblur uit SETS.
    nrm = normaalkaart(h, TEGEL_M[naam], sterkte, blur)
    schrijf_png(pad('normal', 'png'), nrm)
    # Ruwheid/AO licht verzachten: minder JPEG-ruis, geen zichtbaar verlies.
    ruw = vervaag(ruw.astype(np.float32), 0.6)
    ao = vervaag(ao.astype(np.float32), 0.8)
    schrijf_jpg(pad('rough', 'jpg'), np.clip(ruw, 0, 1), kleur=False)
    if met_ao:
        schrijf_jpg(pad('ao', 'jpg'), np.clip(ao, 0, 1), kleur=False)
    print(f'[{naam}] klaar in {time.time() - t0:.1f}s  q={q} nblur={blur:.1f}  gem. sRGB={alb.reshape(-1, 3).mean(0).round(3)}  '
          f'ruw={ruw.mean():.2f}  naad albedo={np.round(naad_score(alb), 2)} normaal={np.round(naad_score(nrm), 2)}')
    if preview_map:
        preview(naam, lees_jpg(pad('albedo', 'jpg')), nrm, preview_map)


def main():
    argv = sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else []
    sets = list(SETS)
    preview_map = None
    for i, a in enumerate(argv):
        if a == '--sets':
            sets = argv[i + 1].split(',')
        if a == '--preview':
            preview_map = argv[i + 1]
    for naam in sets:
        bouw(naam, preview_map)


if __name__ == '__main__':
    main()
