"""Fetch Chicago mayoral results and write docs/results.json for the dashboard.

Sources are listed in config.json under "sources", per mode, in order of
preference. Each has a "type" handled by an adapter in scripts/adapters/:

  board_ap     the Board's media page chicagoelections.gov/ap (TXT, PDF or HTML; citywide)
  board_pdf    the Board's election-night Summary Report PDF (citywide totals)
  board_site   chicagoelections.gov/elections/results/<id> (every precinct, one request)
  summary_txt  the Board's old fixed-width AP file
  feed         any CSV / JSON / delimited text the Board might provide, mapped in config
  manual       hand-entered totals (manual-results.json, "Enter results by hand" workflow)

Citywide totals come from the first citywide source that works. Precinct results
come from the first precinct source that works; if none does this minute, the last
good precinct numbers stay. If no citywide source works but precincts do, the
citywide totals are the precinct sums. Hand-entered totals, while switched on,
take the place of every citywide source.

Modes
  live        election night (config sources.live)
  test        the Board's pre-election test results (config sources.test)
  board-2023  the Board's real Feb 28, 2023 results page, to check the scraper today
  simulate    replay the real 2023 precinct results with simulated timing, to
              rehearse the whole pipeline (GitHub Actions -> Pages -> dashboard)

Usage: python scripts/fetch_results.py --mode live
       python scripts/fetch_results.py --mode test --source board_pdf=report.pdf   (a local file)
"""
import argparse
import datetime as dt
import json
import random
import re
import sys
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from adapters import ADAPTERS, manual  # noqa: E402
from adapters.common import norm  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
DOCS = ROOT / "docs"
OUT = DOCS / "results.json"
CHICAGO = dt.timezone(dt.timedelta(hours=-6))  # February is Central Standard Time


def now():
    return dt.datetime.now(CHICAGO)


def match_roster(name, number, roster):
    n = norm(name).split()
    for c in roster:
        last = norm(c["name"]).split()[-1:]
        if last and last[0] in n:
            return c
    for c in roster:
        if c.get("ballot") and c["ballot"] == number:
            return c
    return None


def is_writein(name):
    return "WRITE" in (name or "").upper() and "IN" in (name or "").upper()


def run_sources(kind, sources, cfg, log):
    for src in sources:
        fn = ADAPTERS.get(src.get("type"))
        if fn is None:
            log.append("%s: unknown source type %r" % (kind, src.get("type")))
            continue
        try:
            snap = fn(src, cfg)
            if not snap["candidates"]:
                raise LookupError("no candidates")
            log.append("%s: %s ok (%s)" % (kind, src["type"], snap["contest"]))
            return src, snap
        except Exception as e:  # try the next source
            log.append("%s: %s failed: %s" % (kind, src["type"], e))
            if "-v" in sys.argv:
                traceback.print_exc()
    return None, None


def build(cfg, sources, roster, status, old, log):
    city_src, city = None, None
    if manual.active():
        city_src, city = run_sources("citywide", [{"type": "manual"}], cfg, log)
    if city is None:
        city_src, city = run_sources("citywide", sources.get("citywide", []), cfg, log)

    # precinct results: at most every `every` minutes (default 1); otherwise keep the last ones
    prec_src, prec = None, None
    psources = sources.get("precincts", [])
    last = old.get("precincts_fetched")
    every = min([s.get("every", 1) for s in psources] or [1])
    due = not last or (now() - dt.datetime.fromisoformat(last)).total_seconds() >= every * 60 - 5
    if psources and due:
        prec_src, prec = run_sources("precincts", psources, cfg, log)

    if city is None and prec is not None:
        city_src, city = prec_src, prec
        log.append("citywide: using precinct sums")
    if city is None:
        raise SystemExit("no source worked; docs/results.json left as it was")

    # one list of candidates, in the citywide source's order; write-ins are folded together
    cands, ids = [], {}
    for c in city["candidates"]:
        if is_writein(c["name"]):
            cid, name = "writein", "Write-ins"
        else:
            r = match_roster(c["name"], c.get("number"), roster)
            cid = r["id"] if r else "cand%d" % c["number"]
            name = r["name"] if r else c["name"].title()
        ids[norm(c["name"])] = cid
        prev = next((x for x in cands if x["id"] == cid), None)
        if prev:
            prev["votes"] += c["votes"]
        else:
            cands.append({"id": cid, "name": name, "votes": c["votes"], "ballot": c.get("number")})

    def cid_of(name):
        if norm(name) in ids:
            return ids[norm(name)]
        if is_writein(name):
            return "writein"
        r = match_roster(name, None, roster)
        return r["id"] if r else None

    order = [c["id"] for c in cands]
    precincts, fetched = [], last
    if prec is not None and prec["precincts"]:
        for (w, p), d in sorted(prec["precincts"].items()):
            v = [0] * len(order)
            for name, n in d["votes"].items():
                cid = cid_of(name)
                if cid in order:
                    v[order.index(cid)] += n
            precincts.append([w, p, int(bool(d["reported"])), v])
        fetched = now().isoformat(timespec="seconds")
    elif old.get("precincts") and old.get("candidates"):
        # keep the last good precinct numbers, re-ordered to today's candidate list
        old_order = [c["id"] for c in old["candidates"]]
        for w, p, rep, v in old["precincts"]:
            nv = [0] * len(order)
            for cid, n in zip(old_order, v):
                if cid in order:
                    nv[order.index(cid)] = n
            precincts.append([w, p, rep, nv])

    res = {
        "status": status,
        "source": (city.get("url") or city_src.get("url") or city_src.get("type")) if city_src else "",
        "contest": city["contest"],
        "precincts_total": city["precincts_total"] or (prec or {}).get("precincts_total") or 0,
        "precincts_reporting": city["precincts_reporting"] if city["precincts_reporting"] is not None else (prec or {}).get("precincts_reporting") or 0,
        "expected": cfg.get("expected_ballots"),
        "ballots": city.get("ballots"),
        "board_refreshed": city.get("refreshed"),
        "manual": city_src.get("type") == "manual" if city_src else False,
        "candidates": cands,
        "precincts": precincts,
    }
    if fetched:
        res["precincts_fetched"] = fetched
    if prec_src:
        res["precinct_source"] = prec_src.get("type")
    return res


def sane(new, old, log):
    """Refuse a snapshot that looks like a bad read rather than a real update."""
    if old.get("status") not in ("live", "test") or old.get("contest") != new.get("contest"):
        return True
    ov, nv = sum(c["votes"] for c in old.get("candidates", [])), sum(c["votes"] for c in new["candidates"])
    if ov > 5000 and nv < ov * 0.5:
        log.append("refused: total votes fell from %d to %d; keeping the last numbers" % (ov, nv))
        return False
    return True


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
    ap.add_argument("--mode", choices=["live", "test", "board-2023", "simulate"], default="live")
    ap.add_argument("--source", action="append", default=[],
                    help="use only this source, as type=url (or a local file); repeatable")
    ap.add_argument("--minutes", type=float, help="simulate: minutes after 7 p.m.")
    ap.add_argument("--start", help="simulate: ISO time the rehearsal started (minutes are counted from it, 1 real minute = 1 replay minute x --speed)")
    ap.add_argument("--speed", type=float, default=1.0)
    ap.add_argument("--out", help="write here instead of docs/results.json")
    ap.add_argument("-v", action="store_true", help="print tracebacks for failed sources")
    a = ap.parse_args()
    cfg = json.loads((ROOT / "config.json").read_text())
    out = Path(a.out) if a.out else OUT
    old = {}
    try:
        old = json.loads(out.read_text())
    except (OSError, ValueError):
        pass
    log = []

    if a.mode == "simulate":
        m = a.minutes
        if m is None:
            start = dt.datetime.fromisoformat(a.start) if a.start else dt.datetime.now(dt.timezone.utc)
            m = (dt.datetime.now(dt.timezone.utc) - start).total_seconds() / 60 * a.speed
        res = simulate(cfg, m)
    else:
        sources = cfg["sources"][a.mode]
        if a.source:
            sources = {"citywide": [], "precincts": []}
            for s in a.source:
                typ, _, url = s.partition("=")
                src = {"type": typ, "url": url} if typ != "board_site" else (
                    {"type": typ, "file": url} if Path(url).exists() else {"type": typ, "election_id": url})
                sources["precincts" if typ == "board_site" else "citywide"].append(src)
        year = sources.get("roster_year") or cfg.get("roster_year", "2027")
        roster = json.loads((DOCS / "data" / "candidates.json").read_text())[year]
        status = "live" if a.mode == "live" else "test"
        try:
            res = build(dict(cfg, **{k: v for k, v in sources.items() if k == "contest_match"}), sources, roster, status, old, log)
        finally:
            print("\n".join(log))
        if not sane(res, old, log):
            print(log[-1])
            sys.exit(2)

    res["updated"] = now().isoformat(timespec="seconds")
    new = json.dumps(res, separators=(",", ":"))
    strip = lambda s: re.sub(r'"(updated|precincts_fetched)":"[^"]*"', "", s)  # noqa: E731
    if strip(json.dumps(old, separators=(",", ":"))) != strip(new):
        out.write_text(new)
        print("updated: %s, %d of %d precincts, %d votes%s" % (
            res["contest"], res["precincts_reporting"], res["precincts_total"],
            sum(c["votes"] for c in res["candidates"]), " (entered by hand)" if res.get("manual") else ""))
    else:
        print("no change")


if __name__ == "__main__":
    main()
