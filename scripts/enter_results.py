"""Write manual-results.json: hand-entered citywide totals, the backstop when the
Board's files can't be read. Used by the "Enter results by hand" workflow.

  python scripts/enter_results.py --votes "Johnson 81234, Giannoulias 79012, Mendoza 40210" \
      --reporting 412 [--total 1291] [--ballots 250000] [--note "Board, 9:40 p.m."]
  python scripts/enter_results.py --off      # go back to the Board's files

Names can be last names; they are matched to this year's candidate list.
"""
import argparse
import datetime as dt
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FILE = ROOT / "manual-results.json"
CHICAGO = dt.timezone(dt.timedelta(hours=-6))


def parse_votes(text, roster):
    out = []
    for part in [p for p in re.split(r",(?!\d{3}\b)|[;\n]+", text) if p.strip()]:
        m = re.match(r"^\s*(.+?)\s*[:=]?\s*([\d,]+)\s*$", part)
        if not m:
            sys.exit("Could not read %r. Write each as: Name 12345" % part.strip())
        name, votes = m.group(1).strip(), int(m.group(2).replace(",", ""))
        key = re.sub(r"[^a-z ]", "", name.lower())
        hits = [c for c in roster if key and (key == c["name"].lower() or key in re.sub(r"[^a-z ]", "", c["name"].lower()).split()
                                              or key == c["id"])]
        if len(hits) > 1:
            sys.exit("%r matches more than one candidate (%s); use the full name" % (name, ", ".join(c["name"] for c in hits)))
        if not hits:
            sys.exit("%r is not on the candidate list (%s)" % (name, ", ".join(c["name"] for c in roster)))
        out.append({"name": hits[0]["name"], "votes": votes})
    if not out:
        sys.exit("No votes given")
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--votes", default="")
    ap.add_argument("--reporting", type=int)
    ap.add_argument("--total", type=int, default=1291)
    ap.add_argument("--ballots", type=int)
    ap.add_argument("--note", default="")
    ap.add_argument("--off", action="store_true")
    a = ap.parse_args()
    if a.off:
        d = json.loads(FILE.read_text()) if FILE.exists() else {}
        d["active"] = False
        FILE.write_text(json.dumps(d, indent=1) + "\n")
        print("Hand-entered results switched off; the Board's files are used again.")
        return
    cfg = json.loads((ROOT / "config.json").read_text())
    roster = json.loads((ROOT / "docs" / "data" / "candidates.json").read_text())[cfg.get("roster_year", "2027")]
    cands = parse_votes(a.votes, roster)
    d = {"active": True, "entered": dt.datetime.now(CHICAGO).isoformat(timespec="seconds"), "note": a.note,
         "precincts_reporting": a.reporting, "precincts_total": a.total, "ballots": a.ballots, "candidates": cands}
    FILE.write_text(json.dumps(d, indent=1) + "\n")
    print("Saved: " + ", ".join("%s %s" % (c["name"], format(c["votes"], ",")) for c in cands))


if __name__ == "__main__":
    main()
