"""Eén gemiddelde ronde uit de recon: referentie = eerste volle ronde,
elk punt gemiddeld over alle passages in dezelfde richting, gestart op het
rechte stuk (start/finish). Schrijft lap.json + lap.svg."""
import json
import math
import sys

S = sys.argv[1]
d = json.load(open(S + '/data/xy.json'))
f = json.load(open(S + '/data/fit.json'))
xy, cum = d['xy'], d['cum']
N = len(xy)
LAP_A, LAP_B = 1002.0, 4084.0  # eerste volle ronde (poort op (-80, 8))
CIRC_A, CIRC_B = 400.0, 13350.0  # circuitdeel (zonder aan- en afvoer)
STEP = 2.0


def interp(s):
    """Punt + snelheid op afstand s langs de rit."""
    lo, hi = 0, N - 1
    while hi - lo > 1:
        m = (lo + hi) // 2
        if cum[m] <= s:
            lo = m
        else:
            hi = m
    t = 0 if cum[hi] == cum[lo] else (s - cum[lo]) / (cum[hi] - cum[lo])
    p = [xy[lo][k] + (xy[hi][k] - xy[lo][k]) * t for k in range(3)]
    v = f[lo]['v'] + (f[hi]['v'] - f[lo]['v']) * t
    tt = f[lo]['t'] + (f[hi]['t'] - f[lo]['t']) * t
    return p, v, tt


# 1. Referentieronde per 2 m.
L = LAP_B - LAP_A
ref = []
for k in range(int(L // STEP)):
    p, v, t = interp(LAP_A + k * STEP)
    ref.append({'x': p[0], 'y': p[1], 'h': p[2], 'v': v, 't': t})
M = len(ref)
for k in range(M):
    a, b = ref[(k - 2) % M], ref[(k + 2) % M]
    ref[k]['hx'], ref[k]['hy'] = b['x'] - a['x'], b['y'] - a['y']

# 2. Alle circuitpunten (per 2 m) met hun richting; middelen per referentiepunt.
allp = []
s = CIRC_A
while s < CIRC_B:
    p, v, _ = interp(s)
    q, _, _ = interp(s + 4)
    r, _, _ = interp(s - 4)
    allp.append((p[0], p[1], p[2], q[0] - r[0], q[1] - r[1]))
    s += STEP
cell = 10.0
grid = {}
for i, p in enumerate(allp):
    grid.setdefault((int(p[0] // cell), int(p[1] // cell)), []).append(i)
counts = []
for k, rp in enumerate(ref):
    hl = math.hypot(rp['hx'], rp['hy']) or 1
    sx = sy = sh = w = 0.0
    passes = 0
    cx, cy = int(rp['x'] // cell), int(rp['y'] // cell)
    for dx in (-1, 0, 1):
        for dy in (-1, 0, 1):
            for i in grid.get((cx + dx, cy + dy), []):
                p = allp[i]
                dd = math.hypot(p[0] - rp['x'], p[1] - rp['y'])
                pl = math.hypot(p[3], p[4]) or 1
                cos = (p[3] * rp['hx'] + p[4] * rp['hy']) / (pl * hl)
                if dd < 7 and cos > 0.7:
                    ww = 1 - dd / 7
                    sx += p[0] * ww
                    sy += p[1] * ww
                    sh += p[2] * ww
                    w += ww
                    passes += 1
    if w > 0:
        rp['ax'], rp['ay'], rp['ah'] = sx / w, sy / w, sh / w
    else:
        rp['ax'], rp['ay'], rp['ah'] = rp['x'], rp['y'], rp['h']
    counts.append(passes)


# 3. Licht gladstrijken (gesloten lus, ±3 punten = ±6 m).
def smooth(key, n=3):
    out = []
    for k in range(M):
        out.append(sum(ref[(k + j) % M][key] for j in range(-n, n + 1)) / (2 * n + 1))
    return out


X, Y, H = smooth('ax'), smooth('ay'), smooth('ah', 5)

# 4. Start: zuidelijk deel van het rechte stuk naar het noorden (x≈9, y≈-317).
start = min(range(M), key=lambda k: math.hypot(X[k] - 9, Y[k] + 317))
order = list(range(start, M)) + list(range(0, start))
pts = []
sacc = 0.0
for n, k in enumerate(order):
    if n:
        pk = order[n - 1]
        sacc += math.hypot(X[k] - X[pk], Y[k] - Y[pk])
    pts.append({'s': round(sacc, 1), 'x': round(X[k], 2), 'y': round(Y[k], 2), 'h': round(H[k], 2),
                'v_recon': round(ref[k]['v'] * 3.6, 1), 'n': counts[k]})
lap_len = sacc + math.hypot(X[order[0]] - X[order[-1]], Y[order[0]] - Y[order[-1]])

# 5. Kenmerken: verkenningsstops (≥8 s onder 1.5 km/u), looppassages (≥6 m
# aaneen 1.5..5 km/u én bergop), steile afdalingen (>12% over 20 m).
def runs(pred, minlen):
    out, cur = [], None
    for p in pts:
        if pred(p):
            cur = [p['s'], p['s']] if cur is None else [cur[0], p['s']]
        elif cur:
            if cur[1] - cur[0] >= minlen:
                out.append(cur)
            cur = None
    if cur and cur[1] - cur[0] >= minlen:
        out.append(cur)
    return out


def grade_at(i, span=10):
    a, b = pts[max(0, i - span)], pts[min(len(pts) - 1, i + span)]
    return (b['h'] - a['h']) / max(1, b['s'] - a['s'])


for i, p in enumerate(pts):
    p['g'] = round(grade_at(i), 3)
run = runs(lambda p: 1.2 < p['v_recon'] < 5.5 and p['g'] > 0.06, 6)
desc = runs(lambda p: p['g'] < -0.12, 15)
climb = runs(lambda p: p['g'] > 0.10, 15)
feat = {'run': run, 'steep_down': desc, 'steep_up': climb}
json.dump({'lap_m': round(lap_len, 1), 'step_m': STEP, 'origin_latlon': [d['lat0'], d['lon0']],
           'features': feat, 'points': pts}, open(S + '/data/lap.json', 'w'))
print(f'ronde {lap_len:.0f} m, {len(pts)} punten; passages per punt min {min(counts)} gem {sum(counts)/len(counts):.1f}')
print(f'hoogte {min(p["h"] for p in pts):.1f}..{max(p["h"] for p in pts):.1f} m')
for k, v in feat.items():
    print(k, [(round(a), round(b)) for a, b in v])

# 6. SVG: bovenaanzicht (noord boven), kleur = hoogte, markeringen.
minx, maxx = min(p['x'] for p in pts) - 30, max(p['x'] for p in pts) + 30
miny, maxy = min(p['y'] for p in pts) - 30, max(p['y'] for p in pts) + 30
span = max(maxx - minx, maxy - miny)
maxx = minx + span  # vierkant, legenda rechtsboven in de lege ruimte
miny = maxy - span
sc = 1000 / span
W, Hh = 1000, 1000
hmin, hmax = min(p['h'] for p in pts), max(p['h'] for p in pts)


def P(p):
    return (p['x'] - minx) * sc, (maxy - p['y']) * sc


def col(h):
    t = (h - hmin) / (hmax - hmin)
    r = int(40 + 215 * t)
    g = int(90 + 80 * (1 - abs(t - 0.5) * 2))
    b = int(220 * (1 - t))
    return f'rgb({r},{g},{b})'


svg = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{W:.0f}" height="{Hh:.0f}" '
       f'style="background:#f4f1e8;font-family:Helvetica,Arial;font-size:13px">']
for i in range(len(pts)):
    a, b = pts[i], pts[(i + 1) % len(pts)]
    (x1, y1), (x2, y2) = P(a), P(b)
    svg.append(f'<line x1="{x1:.1f}" y1="{y1:.1f}" x2="{x2:.1f}" y2="{y2:.1f}" stroke="{col(a["h"])}" '
               f'stroke-width="6" stroke-linecap="round"/>')


def mark(s, label, color, dy=-10):
    p = min(pts, key=lambda q: abs(q['s'] - s))
    x, y = P(p)
    svg.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="7" fill="{color}" stroke="#000"/>')
    svg.append(f'<text x="{x + 9:.1f}" y="{y + dy:.1f}" fill="#111">{label}</text>')


for a, b in run:
    mark((a + b) / 2, f'loop {a:.0f}m', '#ff2d2d')
for a, b in desc:
    mark(a, f'afdaling {a:.0f}m', '#2d6bff', 16)
mark(0, 'START (0 m)', '#22aa22')
for s_ in range(500, int(lap_len), 500):
    mark(s_, f'{s_} m', '#ffffff', 4)
# pijl: rijrichting aan de start
svg.append(f'<text x="{W - 330:.0f}" y="30" font-size="16" font-weight="bold">Zonhoven, gemiddelde ronde</text>')
svg.append(f'<text x="{W - 330:.0f}" y="55">lengte {lap_len:.0f} m</text>')
svg.append(f'<text x="{W - 330:.0f}" y="75">hoogte {hmin:.0f}–{hmax:.0f} m (blauw → rood)</text>')
svg.append(f'<text x="{W - 330:.0f}" y="95">noord = boven</text>')
svg.append(f'<text x="{W - 330:.0f}" y="125" fill="#c00">rood = looppassage (recon)</text>')
svg.append(f'<text x="{W - 330:.0f}" y="145" fill="#24c">blauw = steile afdaling &gt;12%</text>')
svg.append('</svg>')
open(sys.argv[2], 'w').write('\n'.join(svg))
