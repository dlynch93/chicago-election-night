"""Build ward outlines by merging precinct shapes, so wards line up exactly with the
precinct map the page draws. Writes docs/data/wards-2023.json (from the 2023 replay
precincts) and docs/data/wards-2025.json (from the current precinct map).
Usage: pip install shapely && python scripts/build_wards.py
"""
import json
from pathlib import Path

from shapely.geometry import Polygon, MultiPolygon
from shapely.ops import unary_union

DATA = Path(__file__).resolve().parent.parent / "docs" / "data"
GAP = 0.00008  # degrees (~7 m): closes slivers left between simplified precincts


def unpack(flat):
    x, y, out = 0, 0, []
    for i in range(0, len(flat), 2):
        x += flat[i]
        y += flat[i + 1]
        out.append((x / 1e5, y / 1e5))
    return out


def pack(ring):
    q = [(round(x * 1e5), round(y * 1e5)) for x, y in ring]
    flat = list(q[0])
    for i in range(1, len(q)):
        flat += [q[i][0] - q[i - 1][0], q[i][1] - q[i - 1][1]]
    return flat


def build(rows, out):
    wards = {}
    for w, _p, rings in rows:
        for poly in rings:
            shape = Polygon(unpack(poly[0]), [unpack(h) for h in poly[1:]])
            wards.setdefault(int(w), []).append(shape.buffer(0))
    res = []
    for w in sorted(wards):
        g = unary_union(wards[w]).buffer(GAP, join_style="mitre").buffer(-GAP, join_style="mitre").simplify(0.00004)
        polys = list(g.geoms) if isinstance(g, MultiPolygon) else [g]
        polys = [p for p in polys if p.area > 1e-7]  # drop specks
        res.append([w, [[pack(p.exterior.coords)] + [pack(h.coords) for h in p.interiors if Polygon(h).area > 1e-7] for p in polys]])
    out.write_text(json.dumps({"source": "merged from the precinct map", "wards": res}, separators=(",", ":")))
    print("wrote %d wards to %s (%d KB)" % (len(res), out.name, out.stat().st_size // 1024))


def main():
    d = json.loads((DATA / "replay-2023.json").read_text())
    build([(w, p, rings) for w, p, _r, _b, _v, rings in d["precincts"]], DATA / "wards-2023.json")
    cur = DATA / "precincts-2025.json"
    if cur.exists():
        build(json.loads(cur.read_text())["precincts"], DATA / "wards-2025.json")


if __name__ == "__main__":
    main()
