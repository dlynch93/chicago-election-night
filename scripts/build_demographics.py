"""Voting-age population by race for every precinct, from the 2020 Census.

Uses 2020 Census redistricting data (P.L. 94-171) table P4, "Hispanic or Latino, and not
Hispanic or Latino by race for the population 18 years and over", at census-block level.
Each Cook County block is placed in the precinct containing its internal point
(Chicago precincts are built from whole census blocks).
Writes docs/data/demog-<year>.json for each precinct file given.

Usage: python scripts/build_demographics.py docs/data/replay-2023.json:2023 docs/data/precincts-2025.json:2025
Needs: shapely.
"""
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
PL_ZIP = "https://www2.census.gov/programs-surveys/decennial/2020/data/01-Redistricting_File--PL_94-171/Illinois/il2020.pl.zip"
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
    # P.L. 94-171 summary file (no API key needed): geo header maps record numbers to block ids,
    # segment 2 holds tables P3, P4, H1. P4 cells: 1 total 18+, 2 Hispanic, 5 white alone, 6 Black alone.
    z = zipfile.ZipFile(io.BytesIO(fetch(PL_ZIP, True)))
    names = z.namelist()
    geo = next(n for n in names if n.endswith("geo2020.pl"))
    seg2 = next(n for n in names if n.endswith("000022020.pl"))
    rec = {}
    for line in io.TextIOWrapper(z.open(geo), encoding="latin-1"):
        f = line.split("|")
        if f[2] == "750" and f[9][2:5] == "031":  # census blocks in Cook County
            rec[f[7]] = f[9]
    vap = {}
    for line in io.TextIOWrapper(z.open(seg2), encoding="latin-1"):
        f = line.rstrip("\n").split("|")
        g = rec.get(f[4])
        if not g:
            continue
        p4 = f[76:76 + 73]
        tot, hisp, wh, bl = int(p4[0]), int(p4[1]), int(p4[4]), int(p4[5])
        if tot:
            vap[g] = (wh, bl, hisp, max(0, tot - wh - bl - hisp))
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
