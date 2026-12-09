"""Voting-age population by race for every precinct, from the 2020 Census.

Uses 2020 Census redistricting data (P.L. 94-171) table P4, "Hispanic or Latino, and not
Hispanic or Latino by race for the population 18 years and over", at census-block level.
Each Cook County block is placed in the precinct containing its internal point
(Chicago precincts are built from whole census blocks).
Writes docs/data/demog-<year>.json for each precinct file given.

Usage: python scripts/build_demographics.py docs/data/replay-2023.json:2023 docs/data/precincts-2025.json:2025
Needs: shapely.
"""
import csv
import io
import json
import struct
import sys
import urllib.request
import zipfile
from pathlib import Path

from shapely.geometry import Point, Polygon
from shapely.ops import unary_union
from shapely.strtree import STRtree

UA = {"User-Agent": "chicago-election-night-dashboard"}
TIGER = "https://www2.census.gov/geo/tiger/TIGER2020/TABBLOCK20/tl_2020_17_tabblock20.zip"
API = "https://api.census.gov/data/2020/dec/pl?get=P4_001N,P4_002N,P4_005N,P4_006N&for=block:*&in=state:17&in=county:031&in=tract:{tract}"
GROUPS = ["white", "black", "hispanic", "other"]
CACHE = Path("/tmp/census")


def fetch(url, binary=False):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=300) as r:
        b = r.read()
    return b if binary else b.decode("utf-8")


def dbf_rows(data):
    n, hlen, rlen = struct.unpack("<xxxxIHH", data[:12])
    fields, pos = [], 32
    while data[pos] != 0x0D:
        name = data[pos:pos + 11].split(b"\0")[0].decode()
        fields.append((name, data[pos + 16]))
        pos += 32
    for i in range(n):
        rec, off, row = data[hlen + i * rlen: hlen + (i + 1) * rlen], 1, {}
        for name, ln in fields:
            row[name] = rec[off:off + ln].decode("latin-1").strip()
            off += ln
        yield row


def blocks():
    CACHE.mkdir(exist_ok=True)
    z = zipfile.ZipFile(io.BytesIO(fetch(TIGER, True)))
    dbf = z.read(next(n for n in z.namelist() if n.endswith(".dbf")))
    pts = {}
    for r in dbf_rows(dbf):
        if r["COUNTYFP20"] == "031" and int(r["POP20"] or 0) > 0:
            pts[r["GEOID20"]] = (float(r["INTPTLON20"]), float(r["INTPTLAT20"]))
    tracts = sorted({g[5:11] for g in pts})
    print("%d populated Cook County blocks in %d tracts" % (len(pts), len(tracts)))
    vap = {}
    for i in range(0, len(tracts), 50):  # the API takes a comma list of tracts
        rows = json.loads(fetch(API.format(tract=",".join(tracts[i:i + 50]))))
        h = rows[0]
        for r in rows[1:]:
            d = dict(zip(h, r))
            geoid = d["state"] + d["county"] + d["tract"] + d["block"]
            tot, hisp, wh, bl = (int(d[k]) for k in ("P4_001N", "P4_002N", "P4_005N", "P4_006N"))
            if tot:
                vap[geoid] = (wh, bl, hisp, max(0, tot - wh - bl - hisp))
    print("%d blocks with adults" % len(vap))
    return pts, vap


def decode(flat):
    out, x, y = [], 0, 0
    for i in range(0, len(flat), 2):
        x += flat[i]; y += flat[i + 1]
        out.append((x / 1e5, y / 1e5))
    return out


def main(args):
    pts, vap = blocks()
    for arg in args:
        src, year = arg.split(":")
        rows = json.loads(Path(src).read_text())["precincts"]
        keys = ["%d-%d" % (r[0], r[1]) for r in rows]
        polys = [unary_union([Polygon(decode(p[0]), [decode(h) for h in p[1:]]).buffer(0) for p in r[-1]]).buffer(0.00003) for r in rows]
        tree = STRtree(polys)
        tot = [[0, 0, 0, 0] for _ in keys]
        missed = 0
        for g, v in vap.items():
            if g not in pts:
                continue
            hit = tree.query(Point(*pts[g]), predicate="within")
            if len(hit) == 0:
                missed += 1  # suburban Cook County block
                continue
            t = tot[int(hit[0])]
            for j in range(4):
                t[j] += v[j]
        out = Path("docs/data/demog-%s.json" % year)
        out.write_text(json.dumps({"source": "2020 Census P.L. 94-171, table P4 (voting-age population), blocks matched to precincts",
                                   "groups": GROUPS, "keys": keys, "vap": tot}, separators=(",", ":")))
        city = [sum(t[j] for t in tot) for j in range(4)]
        print("%s: %d precincts, citywide adults %s (white, Black, Hispanic, other); %d blocks outside the city" % (year, len(keys), city, missed))


if __name__ == "__main__":
    main(sys.argv[1:])
