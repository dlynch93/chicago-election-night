"""The Board's media page, chicagoelections.gov/ap.

The Board told us (Dec 2026) that this unlisted page comes back shortly before
election day with test "zero files" in PDF, TXT and HTML, and carries the
citywide results from about 7:15 p.m. The file names aren't known yet, so this
adapter reads the page, finds its result files and tries them in turn:
TXT (the Board's fixed-width AP layout), then PDF (Summary Report layout), then HTML.

Config: {"type": "board_ap", "url": "https://chicagoelections.gov/ap/"}
Optional "prefer": ["txt", "pdf", "html"] to change the order.
"""
import html as htmlmod
import re
import urllib.parse

from . import board_pdf, summary_txt
from .common import get, pick_contest, snapshot

KINDS = {"txt": r"\.txt$", "pdf": r"\.pdf$", "html": r"\.html?$"}


def links(page, base):
    found = []
    for href in re.findall(r'href="([^"#]+)"', page, re.I):
        url = urllib.parse.urljoin(base, htmlmod.unescape(href))
        if url not in found:
            found.append(url)
    return found


def from_html(text, src, cfg):
    """Best effort: treat the page's text lines like the Summary Report's."""
    t = re.sub(r"<(script|style).*?</\1>", " ", text, flags=re.S | re.I)
    t = re.sub(r"</(tr|p|div|h\d|li)>|<br\s*/?>", "\n", t, flags=re.I)
    t = re.sub(r"</t[dh]>", "  ", t, flags=re.I)
    lines = [re.sub(r"\s+", " ", htmlmod.unescape(re.sub(r"<[^>]+>", " ", l))).strip() for l in t.split("\n")]
    return board_pdf.parse_lines([l for l in lines if l])


def fetch(src, cfg):
    base = src["url"]
    want = src.get("contest_match") or cfg.get("contest_match", "MAYOR")
    page = get(base)
    if not re.search(r"<a\s", page, re.I):  # the address is itself a results file
        candidates = [base]
    else:
        candidates = [u for u in links(page, base) if any(re.search(p, urllib.parse.urlparse(u).path, re.I) for p in KINDS.values())]
    order = src.get("prefer", ["txt", "pdf", "html"])
    candidates.sort(key=lambda u: next((i for i, k in enumerate(order) if re.search(KINDS[k], urllib.parse.urlparse(u).path, re.I)), 99))
    errors = []
    for u in candidates:
        path = urllib.parse.urlparse(u).path.lower()
        try:
            if path.endswith(".pdf"):
                s = board_pdf.fetch({"url": u, "contest_match": want}, cfg)
            elif path.endswith(".txt") or u == base and not page.lstrip().startswith("<"):
                s = summary_txt.fetch({"url": u, "contest_match": want}, cfg)
            else:
                r = from_html(page if u == base else get(u), src, cfg)
                i = pick_contest([c["name"] for c in r["contests"]], want)
                if i is None:
                    raise LookupError("no %r contest" % want)
                c = r["contests"][i]
                s = snapshot(c["name"], [{"name": x["name"], "votes": x["votes"], "number": x["number"]} for x in c["candidates"]],
                             c["precincts_reporting"], c["precincts_total"], r.get("ballots"), r.get("refreshed"))
            s["url"] = u
            return s
        except Exception as e:  # try the next file
            errors.append("%s: %s" % (u, e))
    raise LookupError("nothing readable on %s (%s)" % (base, "; ".join(errors) or "no result files listed"))
