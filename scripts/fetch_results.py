"""Fetch Chicago mayoral results and write docs/results.json for the dashboard.

Modes
  live      read the Board's election-night summary file (config.json summary_url)
  test      read the Board's pre-election test file (config.json test_summary_url)
  simulate  replay the real 2023 precinct results with simulated timing, to
            rehearse the whole pipeline (GitHub Actions -> Pages -> dashboard)

Usage: python scripts/fetch_results.py --mode live
Only the Python standard library is used.
"""
import argparse
import datetime as dt
import html
import json
import os
import random
import re
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DOCS = ROOT / "docs"
OUT = DOCS / "results.json"
NAME_CACHE = ROOT / "scripts" / "name-cache.json"
CHICAGO = dt.timezone(dt.timedelta(hours=-6))  # February is Central Standard Time
UA = "chicago-election-night-dashboard (+https://github.com/%s)" % os.environ.get("GITHUB_REPOSITORY", "")


def get(url, data=None):
    req = urllib.request.Request(url, data=data, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read().decode("utf-8", "replace")


# --- Board summary file -------------------------------------------------------
# Fixed-width layout documented by the Board (see DataMade's python-chicago-elections):
# contest code 1-4, candidate number 5-7, eligible precincts 8-11, votes 12-18,
# completed precincts 19-22, party 23-25, subdivision abbr 26-32,
# contest name 33-88, candidate name 89-126, subdivision name 127-151, vote for 152-154.
def parse_summary(text):
    races = {}
    for line in text.splitlines():
        if len(line) < 22 or not line[:4].strip().isdigit():
            continue
        code = int(line[0:4])
        r = races.setdefault(code, {"code": code, "name": line[32:88].strip(), "candidates": []})
        r["precincts_total"] = int(line[7:11] or 0)
        r["precincts_reporting"] = int(line[18:22] or 0)
        if line[32:88].strip():
            r["name"] = line[32:88].strip()
        r["candidates"].append({
            "number": int(line[4:7]),
            "votes": int(line[11:18] or 0),
            "name": line[88:126].strip().replace("''", '"'),
        })
    return list(races.values())


def norm(s):
    return re.sub(r"[^A-Z ]", "", (s or "").upper())


def match_roster(name, number, roster):
    for c in roster:
        if c.get("ballot") and c["ballot"] == number:
            return c
    n = norm(name)
    for c in roster:
        last = norm(c["name"]).split()[-1]
        if last and last in n.split():
            return c
    return None


def from_summary(url, cfg, roster, status):
    races = parse_summary(get(url))
    want = cfg.get("contest_match", "MAYOR").upper()
    race = next((r for r in races if want in r["name"].upper()), None)
    if race is None and races and races[0]["code"] == 10:
        race = races[0]
    if race is None:
        sys.exit("No contest matching %r in %s (found: %s)" % (want, url, ", ".join(r["name"] for r in races[:8])))

    cache = json.loads(NAME_CACHE.read_text()) if NAME_CACHE.exists() else {}
    cands = []
    for c in race["candidates"]:
        key = "%d-%d" % (race["code"], c["number"])
        if c["name"]:
            cache[key] = c["name"]  # the election-night file can drop names; remember them
        name = c["name"] or cache.get(key, "")
        r = match_roster(name, c["number"], roster)
        cid = r["id"] if r else "cand%d" % c["number"]
        cands.append({"id": cid, "name": r["name"] if r else (name.title() or "Candidate %d" % c["number"]), "votes": c["votes"], "ballot": c["number"]})
    NAME_CACHE.write_text(json.dumps(cache, indent=1))

    precincts = []
    if cfg.get("precinct_url"):
        try:
            precincts = scrape_precincts(cfg["precinct_url"], cands)
        except Exception as e:  # citywide totals still publish if this part fails
            print("precinct scrape failed:", e, file=sys.stderr)
    return {
        "status": status,
        "source": url,
        "contest": race["name"],
        "precincts_total": race["precincts_total"],
        "precincts_reporting": race["precincts_reporting"],
        "expected": cfg.get("expected_ballots"),
        "candidates": cands,
        "precincts": precincts,
    }


# --- Precinct tables (optional) ------------------------------------------------
# The Board's precinct pages are HTML: one table per ward, a header row of candidate
# names, then one row per precinct. Check the page format when the Board posts its
# test results in February and adjust here if needed.
def scrape_precincts(url, cands):
    page = get(url)
    out = []
    for table in re.findall(r"<table.*?</table>", page, flags=re.S | re.I):
        rows = [[html.unescape(re.sub(r"<[^>]+>", "", c)).strip() for c in re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", tr, flags=re.S | re.I)]
                for tr in re.findall(r"<tr.*?</tr>", table, flags=re.S | re.I)]
        rows = [r for r in rows if r]
        ward = next((int(m.group(1)) for r in rows[:2] for m in [re.search(r"Ward\s+(\d+)", " ".join(r), re.I)] if m), None)
        header = next((r for r in rows if r and r[0].lower().startswith("precinct")), None)
        if not ward or not header:
            continue
        cols = {}
        for i, h in enumerate(header):
            m = next((c for c in cands if norm(c["name"]).split()[-1] in norm(h).split()), None)
            if m and "%" not in h:
                cols.setdefault(m["id"], i)
        for r in rows:
            if not r[0].isdigit():
                continue
            votes = [int(r[cols[c["id"]]].replace(",", "") or 0) if c["id"] in cols and cols[c["id"]] < len(r) else 0 for c in cands]
            out.append([ward, int(r[0]), 1 if sum(votes) else 0, votes])
    return out


# --- Rehearsal: real 2023 precinct totals, simulated reporting -----------------
def simulate(cfg, minutes):
    d = json.loads((DOCS / "data" / "replay-2023.json").read_text())
    names = {c["id"]: c["name"] for c in json.loads((DOCS / "data" / "candidates.json").read_text())["2023"]}
    rnd = random.Random(20230228)
    tot = [0] * len(d["candidates"])
    out = []
    done = 0
    for w, p, _reg, _ballots, v, _rings in d["precincts"]:
        early, t, late = .2 + rnd.random() * .2, 28 + round(230 * rnd.random() ** 1.9), .015 + rnd.random() * .02
        f = (early if minutes >= 15 else 0) + (1 - early - late if minutes >= t else 0) + (late if minutes >= 318 else 0)
        vv = [round(x * f) for x in v]
        tot = [a + b for a, b in zip(tot, vv)]
        rep = minutes >= t
        done += rep
        out.append([w, p, int(rep), vv])
    return {
        "status": "test",
        "source": "rehearsal: 2023 precinct results with simulated timing",
        "contest": "Mayor (rehearsal)",
        "precincts_total": len(out),
        "precincts_reporting": done,
        "expected": 564495,
        "candidates": [{"id": c, "name": names.get(c, c), "votes": n} for c, n in zip(d["candidates"], tot)],
        "precincts": out,
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", choices=["live", "test", "simulate"], default="live")
    ap.add_argument("--file", help="parse a local summary file instead of downloading")
    ap.add_argument("--minutes", type=float, help="simulate: minutes after 7 p.m.")
    ap.add_argument("--start", help="simulate: ISO time the rehearsal started (minutes are counted from it, 1 real minute = 1 replay minute x --speed)")
    ap.add_argument("--speed", type=float, default=1.0)
    a = ap.parse_args()
    cfg = json.loads((ROOT / "config.json").read_text())
    roster = json.loads((DOCS / "data" / "candidates.json").read_text())[cfg.get("roster_year", "2027")]

    if a.mode == "simulate":
        m = a.minutes
        if m is None:
            start = dt.datetime.fromisoformat(a.start) if a.start else dt.datetime.now(dt.timezone.utc)
            m = (dt.datetime.now(dt.timezone.utc) - start).total_seconds() / 60 * a.speed
        res = simulate(cfg, m)
    elif a.file:
        global get
        text = Path(a.file).read_text(errors="replace")
        get = lambda url, data=None: text  # noqa: E731
        res = from_summary(a.file, cfg, roster, "test")
    else:
        url = cfg["summary_url"] if a.mode == "live" else cfg["test_summary_url"]
        res = from_summary(url, cfg, roster, "live" if a.mode == "live" else "test")

    res["updated"] = dt.datetime.now(CHICAGO).isoformat(timespec="seconds")
    new = json.dumps(res, separators=(",", ":"))
    old = OUT.read_text() if OUT.exists() else ""
    strip = lambda s: re.sub(r'"updated":"[^"]*"', "", s)  # noqa: E731
    if strip(old) != strip(new):
        OUT.write_text(new)
        print("updated: %s, %d of %d precincts, %d votes" % (res["contest"], res["precincts_reporting"], res["precincts_total"], sum(c["votes"] for c in res["candidates"])))
    else:
        print("no change")


if __name__ == "__main__":
    main()
