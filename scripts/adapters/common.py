"""Shared helpers and the Snapshot shape every adapter returns.

Snapshot (a dict):
  contest              contest name as the source spells it
  precincts_reporting  int or None
  precincts_total      int or None
  ballots              ballots cast citywide, if the source says (else None)
  refreshed            the source's own "as of" time, as text, if any
  candidates           [{"name", "votes", "number"}] citywide, in the source's order
  precincts            {(ward, precinct): {"votes": {name: votes}, "reported": bool}} or {}
"""
import os
import re
import urllib.request

UA = "chicago-election-night-dashboard (+https://github.com/%s)" % os.environ.get("GITHUB_REPOSITORY", "")


def get(url, binary=False, timeout=45):
    if re.match(r"^(\.|/|[A-Za-z]:\\)|^[^:]+$", url):  # a local file, for tests and dry runs
        with open(url, "rb") as f:
            body = f.read()
    else:
        req = urllib.request.Request(url, headers={"User-Agent": UA, "Cache-Control": "no-cache", "Pragma": "no-cache"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            body = r.read()
    return body if binary else body.decode("utf-8", "replace")


def to_int(s):
    s = str(s).strip().replace(",", "")
    return int(float(s)) if s else 0


def norm(s):
    return re.sub(r"[^A-Z ]", "", (s or "").upper().replace("-", " ")).strip()


def pick_contest(names, want):
    """Index of the first contest whose name contains `want` (case-insensitive) as a word."""
    pat = re.compile(r"(?<![A-Z0-9])%s(?![A-Z0-9])" % re.escape(want.upper()))
    for i, n in enumerate(names):
        if pat.search((n or "").upper()):
            return i
    return None


def snapshot(contest, candidates, precincts_reporting=None, precincts_total=None, ballots=None, refreshed=None, precincts=None):
    return {"contest": contest, "candidates": candidates, "precincts_reporting": precincts_reporting,
            "precincts_total": precincts_total, "ballots": ballots, "refreshed": refreshed, "precincts": precincts or {}}
