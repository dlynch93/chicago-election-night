"""Parse the Board's election-night "Summary Report" PDF.

The Board publishes results.chicagoelections.gov/results/Summary Report (2 Column).pdf
(Microsoft Reporting Services). Each page has a centered header, two columns of
contests and a footer with "Data Refreshed: <time>". A contest looks like

    Senator, U.S.
         ( 1291 of 1291 precincts reported )
    REP - Don Tracy                 93,434   11.97%
    DEM - Juliana Stratton         675,842   86.56%
                          Total    780,803

Nonpartisan contests (mayor) have no "REP - " prefix. Contest titles and long
candidate names can wrap onto a second line; both are handled. Words are read
with pdfplumber and split into columns at the widest empty vertical band near
the middle of the page, so the parser also works on a one-column version.
"""
import io
import re

NUM = r"\d[\d,]*"
RE_PRECINCTS = re.compile(r"^\(\s*(%s)\s+of\s+(%s)\s+precincts reported\s*\)$" % (NUM, NUM), re.I)
RE_CAND = re.compile(r"^(?:(?P<party>[A-Z]{2,4})\s+-\s+)?(?P<name>.*?\S)\s+(?P<votes>%s)\s+(?P<pct>[\d.]+)\s*%%$" % NUM)
RE_TAIL = re.compile(r"^(?P<votes>%s)\s+(?P<pct>[\d.]+)\s*%%$" % NUM)
RE_TOTAL = re.compile(r"^Total\s+(%s)$" % NUM, re.I)
RE_REG = re.compile(r"^Total Registration and Turnout\s+(%s)\s+(%s)$" % (NUM, NUM), re.I)
RE_REFRESHED = re.compile(r"Data Refreshed:\s*(.+?)\s*$", re.I)
SKIP = re.compile(r"^(Registered|Voters|Turnout|Registered\s+Turnout|Page \d+ of \d+|Printed:.*|Data Refreshed:.*)$", re.I)


def _int(s):
    return int(s.replace(",", ""))


def _lines(words, tol=3.0):
    """Group words into text lines by their top coordinate."""
    rows = []
    for w in sorted(words, key=lambda w: (round(w["top"]), w["x0"])):
        if rows and abs(rows[-1][0] - w["top"]) <= tol:
            rows[-1][1].append(w)
        else:
            rows.append([w["top"], [w]])
    return [(top, " ".join(x["text"] for x in sorted(ws, key=lambda x: x["x0"]))) for top, ws in rows]


def _gutter(words, width):
    """x position of the widest empty band in the middle 30-70% of the page, or None."""
    lo, hi = int(width * .3), int(width * .7)
    used = [False] * (hi - lo)
    for w in words:
        for x in range(max(lo, int(w["x0"])), min(hi, int(w["x1"]) + 1)):
            used[x - lo] = True
    best, run, start = None, 0, None
    for i, u in enumerate(used + [True]):
        if not u:
            start = i if start is None else start
        elif start is not None:
            if i - start > run:
                run, best = i - start, lo + (start + i) // 2
            start = None
    return best if run >= 12 else None


def page_lines(pdf_bytes):
    """Text lines in reading order (left column, then right column, page by page),
    plus the footer lines."""
    import pdfplumber  # imported here so the rest of the pipeline runs without it

    body, foot = [], []
    with pdfplumber.open(io.BytesIO(pdf_bytes)) as pdf:
        for page in pdf.pages:
            words = page.extract_words(keep_blank_chars=False, use_text_flow=False)
            lines = _lines(words)
            # header ends at the "Summary Report ..." title line; footer starts at "Data Refreshed"
            head_end = next((top for top, t in lines if re.search(r"Report\b.*Results|Summary Report", t)), None)
            foot_top = next((top for top, t in lines if t.startswith(("Data Refreshed", "Printed"))), page.height)
            foot += [t for top, t in lines if top >= foot_top]
            bw = [w for w in words if (head_end is None or w["top"] > head_end + 2) and w["top"] < foot_top - 1]
            g = _gutter(bw, page.width)
            cols = [bw] if g is None else [[w for w in bw if w["x0"] < g], [w for w in bw if w["x0"] >= g]]
            for c in cols:
                body += [t for _, t in _lines(c)]
    return body, foot


def parse_lines(lines, foot=()):
    """Turn report lines into {'refreshed', 'registered', 'ballots', 'contests': [...]}."""
    out = {"refreshed": None, "registered": None, "ballots": None, "contests": []}
    for t in foot:
        m = RE_REFRESHED.search(t)
        if m:
            out["refreshed"] = m.group(1)
    title, cur, pending = [], None, None
    for t in lines:
        t = t.strip()
        if not t or SKIP.match(t):
            continue
        m = RE_REG.match(t)
        if m:
            out["registered"], out["ballots"] = _int(m.group(1)), _int(m.group(2))
            title = []
            continue
        m = RE_PRECINCTS.match(t)
        if m:
            if title:
                cur = {"name": " ".join(title), "precincts_reporting": _int(m.group(1)),
                       "precincts_total": _int(m.group(2)), "candidates": [], "total": None}
                out["contests"].append(cur)
            elif cur is None and not out["contests"]:
                out["precincts_reporting"], out["precincts_total"] = _int(m.group(1)), _int(m.group(2))
            title, pending = [], None
            continue
        m = RE_TOTAL.match(t)
        if m and cur is not None:
            cur["total"] = _int(m.group(1))
            cur, pending = None, None
            continue
        m = RE_CAND.match(t)
        if not m and pending and RE_TAIL.match(t):  # name wrapped onto its own line
            m = RE_CAND.match(pending + " " + t)
        if m and cur is not None:
            name = m.group("name")
            if pending and not RE_TAIL.match(t):
                name = pending + " " + name
            cur["candidates"].append({"name": name, "party": m.group("party") or "", "votes": _int(m.group("votes")),
                                      "pct": float(m.group("pct")), "number": len(cur["candidates"]) + 1})
            pending = None
            continue
        if cur is not None:
            pending = (pending + " " + t) if pending else t  # first half of a wrapped name
        else:
            title.append(t)  # contest title (may wrap over two lines)
    return out


def fetch(src, cfg):
    """Adapter: {"type": "board_pdf", "url": ...}. Citywide totals for the configured contest."""
    from .common import get, pick_contest, snapshot
    r = parse(get(src["url"], binary=True))
    want = src.get("contest_match") or cfg.get("contest_match", "MAYOR")
    i = pick_contest([c["name"] for c in r["contests"]], want)
    if i is None:
        raise LookupError("no contest matching %r in the PDF (found: %s)" % (
            want, ", ".join(c["name"] for c in r["contests"][:8])))
    c = r["contests"][i]
    return snapshot(c["name"], [{"name": x["name"], "votes": x["votes"], "number": x["number"]} for x in c["candidates"]],
                    c["precincts_reporting"], c["precincts_total"], r.get("ballots"), r.get("refreshed"))


def parse(pdf_bytes):
    body, foot = page_lines(pdf_bytes)
    return parse_lines(body, foot)


if __name__ == "__main__":  # python scripts/adapters/board_pdf.py <url or file> [how many contests to print]
    import json
    import sys
    sys.path.insert(0, __import__("os").path.dirname(__import__("os").path.dirname(__file__)))
    from adapters.common import get
    r = parse(get(sys.argv[1], binary=True))
    print(json.dumps({k: v for k, v in r.items() if k != "contests"}))
    for c in r["contests"][: int(sys.argv[2]) if len(sys.argv) > 2 else 10**6]:
        print(c["name"], "|", c["precincts_reporting"], "of", c["precincts_total"], "| total", c["total"],
              "| sum", sum(x["votes"] for x in c["candidates"]))
        for x in c["candidates"]:
            print("   ", x["party"] or "-", x["name"], x["votes"], x["pct"])
