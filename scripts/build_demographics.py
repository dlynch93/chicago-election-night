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
ACS = "https://www2.census.gov/programs-surveys/acs/summary_file/{y}/table-based-SF/data/5YRData/acsdt5y{y}-b19001.dat"
BRACKETS = ["Less than $10,000", "$10,000 to $14,999", "$15,000 to $19,999", "$20,000 to $24,999", "$25,000 to $29,999",
            "$30,000 to $34,999", "$35,000 to $39,999", "$40,000 to $44,999", "$45,000 to $49,999", "$50,000 to $59,999",
            "$60,000 to $74,999", "$75,000 to $99,999", "$100,000 to $124,999", "$125,000 to $149,999",
            "$150,000 to $199,999", "$200,000 or more"]


def income():
    """Households by income bracket (ACS 5-year table B19001) for Cook County block groups."""
    for y in (2025, 2024, 2023):
        try:
            text = fetch(ACS.format(y=y))
        except Exception as e:
            print("ACS %d not available (%s)" % (y, e))
            continue
        lines = text.splitlines()
        head = lines[0].split("|")
        cols = [head.index("B19001_E%03d" % i) for i in range(2, 18)]
        out = {}
        for line in lines[1:]:
            f = line.split("|")
            if f[0].startswith("1500000US17031"):
                out[f[0][9:]] = [int(float(f[c] or 0)) for c in cols]
        print("ACS %d-year ending %d: %d Cook County block groups" % (5, y, len(out)))
        return y, out
    sys.exit("No ACS B19001 file found")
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
    acs_year, inc = income()
    bg_total = {}
    for g, v in vap.items():
        bg_total[g[:12]] = bg_total.get(g[:12], 0) + sum(v)
    for arg in args:
        src, year = arg.split(":")
        rows = json.loads(Path(src).read_text())["precincts"]
        keys = ["%d-%d" % (r[0], r[1]) for r in rows]
        polys = [unary_union([Polygon(decode(p[0]), [decode(h) for h in p[1:]]).buffer(0) for p in r[-1]]).buffer(0.00003) for r in rows]
        tree = STRtree(polys)
        tot = [[0, 0, 0, 0] for _ in keys]
        bg_prec = {}  # block group -> {precinct index: adults}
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
            d = bg_prec.setdefault(g[:12], {})
            d[int(hit[0])] = d.get(int(hit[0]), 0) + sum(v)
        out = Path("docs/data/demog-%s.json" % year)
        out.write_text(json.dumps({"source": "2020 Census P.L. 94-171, table P4 (voting-age population), blocks matched to precincts",
                                   "groups": GROUPS, "keys": keys, "vap": tot}, separators=(",", ":")))
        # share each block group's households among precincts by where its adults live
        hh = [[0.0] * 16 for _ in keys]
        for bg, parts in bg_prec.items():
            counts = inc.get(bg)
            if not counts:
                continue
            bg_adults = bg_total.get(bg) or sum(parts.values())
            for i, a in parts.items():
                for j in range(16):
                    hh[i][j] += counts[j] * a / bg_adults
        Path("docs/data/income-%s.json" % year).write_text(json.dumps({
            "source": "American Community Survey 5-year estimates ending %d, table B19001 (households by income), block groups shared among precincts by adult population" % acs_year,
            "brackets": BRACKETS, "keys": keys, "hh": [[round(x, 1) for x in r] for r in hh]}, separators=(",", ":")))
        print("%s: income written, citywide households %d" % (year, sum(map(sum, hh))))
        city = [sum(t[j] for t in tot) for j in range(4)]
        print("%s: %d precincts, citywide adults %s (white, Black, Hispanic, other); %d blocks outside the city" % (year, len(keys), city, missed))


if __name__ == "__main__":
    main(sys.argv[1:])
