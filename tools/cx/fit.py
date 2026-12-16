"""Minimale FIT-parser: alleen 'record'-berichten (global 20).
Velden: 253 timestamp, 0 lat, 1 lon, 2 altitude, 4 cadence, 5 distance, 6 speed,
73 enhanced_speed, 78 enhanced_altitude, 3 heart_rate (niet gebruikt)."""
import json
import struct
import sys

data = open(sys.argv[1], 'rb').read()
hsize = data[0]
dsize = struct.unpack_from('<I', data, 4)[0]
assert data[8:12] == b'.FIT', 'geen FIT'
pos, end = hsize, hsize + dsize
defs = {}
records = []
last_ts = None
SEMI = 180 / 2 ** 31


def read(fmt_char, size, buf, little):
    e = '<' if little else '>'
    if fmt_char is None:
        return None
    return struct.unpack(e + fmt_char, buf)[0]


BT = {0x00: ('B', 1), 0x01: ('b', 1), 0x02: ('B', 1), 0x83: ('h', 2), 0x84: ('H', 2), 0x85: ('i', 4),
      0x86: ('I', 4), 0x8C: ('I', 4), 0x8B: ('H', 2), 0x0A: ('B', 1), 0x0D: ('B', 1), 0x88: ('f', 4),
      0x89: ('d', 8), 0x8E: ('q', 8), 0x8F: ('Q', 8), 0x90: ('Q', 8)}
INVALID = {'B': 0xFF, 'b': 0x7F, 'h': 0x7FFF, 'H': 0xFFFF, 'i': 0x7FFFFFFF, 'I': 0xFFFFFFFF}

while pos < end:
    h = data[pos]
    pos += 1
    if h & 0x80:  # compressed timestamp header
        lt = (h >> 5) & 0x3
        off = h & 0x1F
        d = defs[lt]
        ts = None
        if last_ts is not None:
            ts = (last_ts & ~0x1F) + off
            if off < (last_ts & 0x1F):
                ts += 0x20
            last_ts = ts
        vals = {}
        for fnum, size, bt in d['fields']:
            buf = data[pos:pos + size]
            pos += size
            f = BT.get(bt)
            if f and f[1] == size:
                vals[fnum] = read(f[0], size, buf, d['little'])
        pos += d['devsize']
        if d['gnum'] == 20:
            vals[253] = ts
            records.append(vals)
        continue
    lt = h & 0x0F
    if h & 0x40:  # definition
        has_dev = bool(h & 0x20)
        arch = data[pos + 1]
        little = arch == 0
        gnum = struct.unpack_from('<H' if little else '>H', data, pos + 2)[0]
        nf = data[pos + 4]
        pos += 5
        fields = []
        for _ in range(nf):
            fields.append((data[pos], data[pos + 1], data[pos + 2]))
            pos += 3
        devsize = 0
        if has_dev:
            nd = data[pos]
            pos += 1
            for _ in range(nd):
                devsize += data[pos + 1]
                pos += 3
        defs[lt] = {'gnum': gnum, 'fields': fields, 'little': little, 'devsize': devsize}
    else:
        d = defs[lt]
        vals = {}
        for fnum, size, bt in d['fields']:
            buf = data[pos:pos + size]
            pos += size
            f = BT.get(bt)
            if f and f[1] == size:
                v = read(f[0], size, buf, d['little'])
                if v == INVALID.get(f[0]):
                    v = None
                vals[fnum] = v
        pos += d['devsize']
        if 253 in vals and vals[253] is not None:
            last_ts = vals[253]
        if d['gnum'] == 20:
            records.append(vals)

out = []
for r in records:
    lat, lon = r.get(0), r.get(1)
    sp = r.get(73) if r.get(73) is not None else r.get(6)
    alt = r.get(78) if r.get(78) is not None else r.get(2)
    out.append({
        't': r.get(253),
        'lat': lat * SEMI if lat is not None else None,
        'lon': lon * SEMI if lon is not None else None,
        'alt': alt / 5 - 500 if alt is not None else None,
        'cad': r.get(4),
        'dist': r.get(5) / 100 if r.get(5) is not None else None,
        'v': sp / 1000 if sp is not None else None, 'pw': r.get(7),
    })
print(f'records {len(out)}; velden in eerste record: {sorted(records[0].keys()) if records else []}')
ok = [o for o in out if o['t'] is not None]
if ok:
    print(f'duur {ok[-1]["t"] - ok[0]["t"]} s; afstand {out[-1]["dist"]} m')
print('met cadans:', sum(1 for o in out if o['cad'] is not None), ' met snelheid:', sum(1 for o in out if o['v'] is not None))
json.dump(out, open(sys.argv[2], 'w'))
