"""The Board's old fixed-width results file (chicagoelections.gov/ap/summary.txt).

Layout documented by the Board (see DataMade's python-chicago-elections):
contest code 1-4, candidate number 5-7, eligible precincts 8-11, votes 12-18,
completed precincts 19-22, party 23-25, subdivision abbr 26-32,
contest name 33-88, candidate name 89-126, subdivision name 127-151, vote for 152-154.
The election-night file can drop candidate names, so names seen once are cached.
"""
import json
from pathlib import Path

from .common import get, pick_contest, snapshot

NAME_CACHE = Path(__file__).resolve().parent.parent / "name-cache.json"


def parse(text):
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
        r["candidates"].append({"number": int(line[4:7]), "votes": int(line[11:18] or 0),
                                "name": line[88:126].strip().replace("''", '"')})
    return list(races.values())


def fetch(src, cfg):
    """Adapter: {"type": "summary_txt", "url": ...}."""
    races = parse(get(src["url"]))
    i = pick_contest([r["name"] for r in races], src.get("contest_match") or cfg.get("contest_match", "MAYOR"))
    if i is None and races and races[0]["code"] == 10:
        i = 0
    if i is None:
        raise LookupError("no matching contest in %s" % src["url"])
    race = races[i]
    cache = json.loads(NAME_CACHE.read_text()) if NAME_CACHE.exists() else {}
    cands = []
    for c in race["candidates"]:
        key = "%d-%d" % (race["code"], c["number"])
        if c["name"]:
            cache[key] = c["name"]
        cands.append({"name": c["name"] or cache.get(key, "Candidate %d" % c["number"]), "votes": c["votes"], "number": c["number"]})
    NAME_CACHE.write_text(json.dumps(cache, indent=1))
    return snapshot(race["name"], cands, race["precincts_reporting"], race["precincts_total"])
