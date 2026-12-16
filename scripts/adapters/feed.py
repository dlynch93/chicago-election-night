"""Any tabular feed the Board might offer later (CSV, tab or pipe delimited text, JSON),
described in config.json instead of code. Examples:

  Long rows, one per precinct and candidate:
    {"type": "feed", "url": "https://.../results.csv", "format": "csv",
     "fields": {"contest": "ContestName", "candidate": "Candidate", "votes": "Votes",
                "ward": "Ward", "precinct": "Precinct"}}

  Wide rows, one per precinct with a column per candidate:
    {"type": "feed", "url": "https://.../precincts.csv", "format": "csv", "wide": true,
     "fields": {"ward": "Ward", "precinct": "Precinct"}, "skip_columns": ["Registered", "Ballots"]}

  JSON: same, plus "rows": "path.to.list" (dots walk into objects; omit if the
  document is the list). Citywide-only feeds just leave out ward and precinct.
  Optional fields: "precincts_reporting", "precincts_total", "ballots" (per row or
  as top-level keys of a JSON document), "reported" (per precinct row).
  "format": "tsv" or "psv" (pipe) for delimited text; "delimiter" to set any other.
"""
import csv
import io
import json
import re

from .common import get, snapshot, to_int


def _walk(doc, path):
    for k in [p for p in (path or "").split(".") if p]:
        doc = doc[int(k)] if isinstance(doc, list) else doc[k]
    return doc


def rows_of(text, src):
    fmt = (src.get("format") or "csv").lower()
    if fmt == "json":
        doc = json.loads(text)
        rows = _walk(doc, src.get("rows"))
        return rows, (doc if isinstance(doc, dict) else {})
    delim = src.get("delimiter") or {"csv": ",", "tsv": "\t", "psv": "|"}.get(fmt, ",")
    return list(csv.DictReader(io.StringIO(text), delimiter=delim)), {}


def fetch(src, cfg):
    rows, top = rows_of(get(src["url"]), src)
    f = src.get("fields", {})
    want = (src.get("contest_match") or cfg.get("contest_match", "MAYOR")).upper()
    if f.get("contest"):
        pat = re.compile(r"(?<![A-Z0-9])%s(?![A-Z0-9])" % re.escape(want))
        rows = [r for r in rows if pat.search(str(r.get(f["contest"], "")).upper())]
    if not rows:
        raise LookupError("feed has no rows for %r" % want)
    city, prec, order = {}, {}, []
    skip = set(src.get("skip_columns", [])) | {v for v in f.values() if v}

    def add(name, votes, row):
        name = str(name).strip()
        if name not in city:
            city[name] = 0
            order.append(name)
        city[name] += votes
        if f.get("ward") and f.get("precinct"):
            key = (to_int(row[f["ward"]]), to_int(row[f["precinct"]]))
            p = prec.setdefault(key, {"votes": {}, "reported": None})
            p["votes"][name] = p["votes"].get(name, 0) + votes
            if f.get("reported"):
                p["reported"] = str(row.get(f["reported"], "")).strip().lower() in ("1", "true", "yes", "y", "complete", "reported")

    for r in rows:
        if src.get("wide"):
            for k, v in r.items():
                if k in skip or not re.fullmatch(r"\s*[\d,]+\s*", str(v)):
                    continue
                add(k, to_int(v), r)
        else:
            add(r[f["candidate"]], to_int(r[f["votes"]]), r)

    for p in prec.values():
        if p["reported"] is None:
            p["reported"] = sum(p["votes"].values()) > 0

    def meta(key):
        col = f.get(key)
        if col and col in top:
            return to_int(top[col])
        if col and rows and col in rows[0]:
            return max(to_int(r[col]) for r in rows)
        return None

    pr, pt = meta("precincts_reporting"), meta("precincts_total")
    if prec and pr is None:
        pr, pt = sum(1 for p in prec.values() if p["reported"]), pt or len(prec)
    cands = [{"name": n, "votes": city[n], "number": i + 1} for i, n in enumerate(order)]
    return snapshot(src.get("contest_name", "Mayor"), cands, pr, pt, meta("ballots"), None, prec)
