"""Hand-entered results: the backstop if every Board source fails.

manual-results.json (repo root) is written by the "Enter results by hand" workflow,
or can be edited on github.com. It is used only while "active" is true:

  {"active": true, "precincts_reporting": 412, "precincts_total": 1291,
   "ballots": 250000, "note": "from the Board's 9:40 p.m. briefing",
   "candidates": [{"name": "Brandon Johnson", "votes": 81234}, ...]}
"""
import json
from pathlib import Path

from .common import snapshot

FILE = Path(__file__).resolve().parent.parent.parent / "manual-results.json"


def load():
    try:
        return json.loads(FILE.read_text())
    except (OSError, ValueError):
        return {}


def active():
    return bool(load().get("active"))


def fetch(src, cfg):
    d = load()
    if not d.get("active"):
        raise LookupError("manual results are switched off")
    cands = [{"name": c["name"], "votes": int(c.get("votes") or 0), "number": i + 1} for i, c in enumerate(d.get("candidates", []))]
    if not cands:
        raise LookupError("manual-results.json has no candidates")
    return snapshot("Mayor (entered by hand)", cands, d.get("precincts_reporting"), d.get("precincts_total"),
                    d.get("ballots"), d.get("note") or d.get("entered"))
