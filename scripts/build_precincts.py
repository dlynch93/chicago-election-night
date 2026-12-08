"""Download the City's current precinct boundaries (Ward Precincts 2025-, dataset i8fv-xe4b),
simplify them, and write docs/data/precincts-2025.json in the dashboard's compact format.
Usage: python scripts/build_precincts.py     (standard library only)
"""
import json
import urllib.request
from pathlib import Path

URL = "https://data.cityofchicago.org/resource/i8fv-xe4b.geojson?$limit=5000"
OUT = Path(__file__).resolve().parent.parent / "docs" / "data" / "precincts-2025.json"
TOL = 0.00006  # degrees, roughly 5 metres


def dp(pts, tol):
    """Douglas-Peucker line simplification."""
    if len(pts) < 5:
        return pts
    keep = [False] * len(pts)
    keep[0] = keep[-1] = True
    stack = [(0, len(pts) - 1)]
    while stack:
        a, b = stack.pop()
        (x1, y1), (x2, y2) = pts[a], pts[b]
        dx, dy = x2 - x1, y2 - y1
        L = (dx * dx + dy * dy) or 1e-18
        best, idx = 0, None
        for i in range(a + 1, b):
            x, y = pts[i]
            t = max(0, min(1, ((x - x1) * dx + (y - y1) * dy) / L))
            d = (x - x1 - t * dx) ** 2 + (y - y1 - t * dy) ** 2
            if d > best:
                best, idx = d, i
        if idx is not None and best > tol * tol:
            keep[idx] = True
            stack += [(a, idx), (idx, b)]
    out = [p for p, k in zip(pts, keep) if k]
    return out if len(out) >= 4 else pts


def pack(ring):
    q = [(round(x * 1e5), round(y * 1e5)) for x, y in dp(ring, TOL)]
    flat = list(q[0])
    for i in range(1, len(q)):
        flat += [q[i][0] - q[i - 1][0], q[i][1] - q[i - 1][1]]
    return flat


def main():
    req = urllib.request.Request(URL, headers={"User-Agent": "chicago-election-night-dashboard"})
    with urllib.request.urlopen(req, timeout=120) as r:
        g = json.load(r)
    props = g["features"][0]["properties"]
    wk = next(k for k in props if k.lower() in ("ward", "ward_num", "ward_number"))
    pk = next(k for k in props if k.lower() in ("precinct", "precinct_num", "precinct_number", "prec_num"))
    out = []
    for f in g["features"]:
        geom = f["geometry"]
        if not geom:
            continue
        polys = geom["coordinates"] if geom["type"] == "MultiPolygon" else [geom["coordinates"]]
        out.append([int(float(f["properties"][wk])), int(float(f["properties"][pk])), [[pack(r) for r in poly] for poly in polys]])
    out.sort()
    OUT.write_text(json.dumps({"source": URL, "precincts": out}, separators=(",", ":")))
    print("wrote %d precincts to %s (%d KB)" % (len(out), OUT, OUT.stat().st_size // 1024))


if __name__ == "__main__":
    main()
