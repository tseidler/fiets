"""Analyse van de recon-GPX: projectie naar meters, aanloop vs circuit, ronden."""
import json
import math
import re
import sys

src = sys.argv[1]
txt = open(src, encoding='utf-8').read()
pts = [(float(a), float(b), float(c)) for a, b, c in re.findall(
    r'<trkpt lat="([-\d.]+)" lon="([-\d.]+)">\s*<ele>([-\d.]+)</ele>', txt)]
lat0 = sum(p[0] for p in pts) / len(pts)
lon0 = sum(p[1] for p in pts) / len(pts)
R = 6371000.0
kx = math.cos(math.radians(lat0)) * math.pi / 180 * R
ky = math.pi / 180 * R
xy = [((lo - lon0) * kx, (la - lat0) * ky, e) for la, lo, e in pts]
cum = [0.0]
for i in range(1, len(xy)):
    cum.append(cum[-1] + math.dist(xy[i][:2], xy[i - 1][:2]))
print(f'punten {len(xy)}, totaal {cum[-1]:.0f} m, centrum {lat0:.5f},{lon0:.5f}')
print(f'bbox x {min(p[0] for p in xy):.0f}..{max(p[0] for p in xy):.0f}  y {min(p[1] for p in xy):.0f}..{max(p[1] for p in xy):.0f}')
print(f'hoogte {min(p[2] for p in xy):.1f}..{max(p[2] for p in xy):.1f} m')

# Grid voor buren.
cell = 10.0
grid = {}
for i, (x, y, _) in enumerate(xy):
    grid.setdefault((int(x // cell), int(y // cell)), []).append(i)


def revisits(i, r=8.0, gap=300.0):
    x, y, _ = xy[i]
    cx, cy = int(x // cell), int(y // cell)
    passes = []
    for dx in (-1, 0, 1):
        for dy in (-1, 0, 1):
            for j in grid.get((cx + dx, cy + dy), []):
                if abs(cum[j] - cum[i]) > gap and math.dist(xy[j][:2], (x, y)) < r:
                    passes.append(cum[j])
    # aantal aparte passages (clusters langs de track)
    passes.sort()
    n, last = 0, -1e9
    for c in passes:
        if c - last > gap:
            n += 1
        last = c
    return n


rv = [revisits(i) for i in range(len(xy))]
# Per 100 m: gemiddeld aantal herbezoeken.
step = 200
for d0 in range(0, int(cum[-1]), step):
    idx = [i for i in range(len(xy)) if d0 <= cum[i] < d0 + step]
    if idx:
        print(f'{d0:6d} m  herbezoek gem {sum(rv[i] for i in idx) / len(idx):4.1f}  max {max(rv[i] for i in idx)}  '
              f'h {xy[idx[0]][2]:5.1f}  xy ({xy[idx[0]][0]:6.0f},{xy[idx[0]][1]:6.0f})')
json.dump({'xy': xy, 'cum': cum, 'rv': rv, 'lat0': lat0, 'lon0': lon0}, open(sys.argv[2], 'w'))
