"""Precinct results from the Board's results pages, chicagoelections.gov/elections/results/<id>.

The page is a Drupal form (contest, ward, precinct). Choosing a contest and pressing
Submit sends an AJAX POST that returns the results table as HTML inside a JSON list
of Drupal commands. This module replays that exchange with the standard library.
"""
import html
import http.cookiejar
import json
import re
import urllib.parse
import urllib.request

BASE = "https://chicagoelections.gov"
UA = "Mozilla/5.0 (chicago-election-night-dashboard)"


class Session:
    def __init__(self, election_id, timeout=40):
        self.election_id = str(election_id)
        self.timeout = timeout
        self.op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
        self.url = "%s/elections/results/%s" % (BASE, self.election_id)
        self.form = None

    def _open(self, url, data=None, ajax=False):
        h = {"User-Agent": UA}
        if ajax:
            h.update({"X-Requested-With": "XMLHttpRequest", "Accept": "application/json, text/javascript, */*; q=0.01"})
        req = urllib.request.Request(url, data=urllib.parse.urlencode(data).encode() if data is not None else None, headers=h)
        with self.op.open(req, timeout=self.timeout) as r:
            return r.read().decode("utf-8", "replace")

    def load(self):
        page = self._open(self.url)
        self._read_form(page)
        return page

    def _read_form(self, page):
        m = re.search(r'<form[^>]*id="election-results-form".*?</form>', page, re.S)
        if not m:
            raise RuntimeError("results form not found on %s" % self.url)
        f = m.group(0)
        self.form = {n: v for n, v in re.findall(r'<input[^>]*type="hidden"[^>]*name="([^"]+)"[^>]*value="([^"]*)"', f)}
        self.selects = {}
        for name, body in re.findall(r'<select[^>]*name="([^"]+)"[^>]*>(.*?)</select>', f, re.S):
            self.selects[name] = [(v, html.unescape(t).strip()) for v, t in re.findall(r'<option value="([^"]*)"[^>]*>([^<]*)', body)]

    def contests(self):
        return self.selects.get("contest", [])

    def post(self, trigger, contest="", ward="", precinct=""):
        data = dict(self.form)
        data.update({"contest": contest, "ward": ward, "precinct": precinct, "homepage": "",
                     "_triggering_element_name": trigger, "_drupal_ajax": "1"})
        if trigger == "submit":
            data["_triggering_element_value"] = "Submit"
        raw = self._open(self.url + "?ajax_form=1", data, ajax=True)
        cmds = json.loads(raw)
        out = "".join(c.get("data") or "" for c in cmds if isinstance(c, dict) and isinstance(c.get("data"), str))
        # a rebuilt form carries a new build id and new select options
        if 'id="election-results-form"' in out:
            self._read_form(out)
        else:
            m = re.search(r'name="form_build_id" value="([^"]+)"', out)
            if m:
                self.form["form_build_id"] = m.group(1)
        return out, raw


def tables(fragment):
    """Every <table> in an HTML fragment as a list of rows of cell text."""
    out = []
    for t in re.findall(r"<table.*?</table>", fragment, re.S | re.I):
        rows = []
        for tr in re.findall(r"<tr.*?</tr>", t, re.S | re.I):
            cells = [re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", c))).strip()
                     for c in re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", tr, re.S | re.I)]
            if cells:
                rows.append(cells)
        out.append(rows)
    return out


def find_election(match):
    """Election id from the results index, by a label such as "2027 Municipal General"."""
    s = Session(0)
    page = s._open(BASE + "/elections/results")
    for eid, label in re.findall(r'<option value="/elections/results/(\d+)"[^>]*>([^<]*)', page):
        if match.lower() in html.unescape(label).lower():
            return eid
    raise LookupError("no election matching %r on the results index yet" % match)


def parse_ward_tables(fragment):
    """Results for every ward from the 'ALL wards' response.

    Returns (citywide, precincts) where citywide is [(name, votes)] from the first
    table, and precincts maps (ward, precinct) -> {"votes": {name: votes}, "total": n}.
    """
    city, prec = [], {}
    parts = re.split(r"<h\d[^>]*>\s*Ward\s+(\d+)\s*</h\d>", fragment)
    for i, part in enumerate(parts):
        ward = int(parts[i - 1]) if i % 2 == 0 and i > 0 else None
        if i % 2 == 1:
            continue
        for t in tables(part):
            if not t:
                continue
            head = t[0]
            names = [(j, h) for j, h in enumerate(head) if h and h != "%" and h.lower() not in ("precinct", "total votes", "total voters", "ward")]
            if ward is None:
                if head and head[0].lower().startswith("total") and len(t) > 1 and not city:
                    city = [(h, _num(t[1][j])) for j, h in names if j < len(t[1])]
                continue
            for r in t[1:]:
                if not r or not r[0].strip().isdigit():
                    continue
                prec[(ward, int(r[0]))] = {"votes": {h: _num(r[j]) for j, h in names if j < len(r)},
                                           "total": _num(r[1]) if len(r) > 1 else 0}
    return city, prec


def _num(s):
    s = (s or "").replace(",", "").strip()
    return int(s) if s.isdigit() else 0


def fetch(src, cfg):
    """Adapter: {"type": "board_site", "election_id": "241" or "election_match": "2027 Municipal General",
    "contest_id": "11" (optional; found by contest_match otherwise)}. Precinct results for every ward,
    from one request. "file" reads a saved AJAX response instead (tests)."""
    from .common import pick_contest, snapshot
    want = src.get("contest_match") or cfg.get("contest_match", "MAYOR")
    if src.get("file"):
        raw = open(src["file"], encoding="utf-8").read()
        name = src.get("contest_name", want.title())
    else:
        eid = src.get("election_id") or find_election(src["election_match"])
        s = Session(eid)
        s.load()
        contests = s.contests()
        cid = src.get("contest_id")
        if not cid:
            i = pick_contest([t for _, t in contests], want)
            if i is None:
                raise LookupError("no contest matching %r on %s" % (want, s.url))
            cid = contests[i][0]
        name = next((t for v, t in contests if v == str(cid)), want)
        s.post("contest", contest=str(cid))
        _, raw = s.post("submit", contest=str(cid))
    cmds = json.loads(raw)
    frag = "".join(c.get("data") for c in cmds if isinstance(c, dict) and isinstance(c.get("data"), str))
    city, prec = parse_ward_tables(frag)
    if not prec:
        raise LookupError("no precinct tables in the results page response")
    if not city:  # sum the precincts if the citywide table is missing
        order = list(next(iter(prec.values()))["votes"])
        city = [(n, sum(p["votes"].get(n, 0) for p in prec.values())) for n in order]
    precincts = {k: {"votes": v["votes"], "reported": v["total"] > 0} for k, v in prec.items()}
    cands = [{"name": n, "votes": v, "number": i + 1} for i, (n, v) in enumerate(city)]
    return snapshot(name, cands, sum(1 for p in precincts.values() if p["reported"]), len(precincts), None, None, precincts)


if __name__ == "__main__":  # probe: python scripts/adapters/board_site.py 241 [contest] [ward]
    import sys
    from pathlib import Path
    out = Path("probe-out")
    out.mkdir(exist_ok=True)
    s = Session(sys.argv[1])
    s.load()
    print("contests:", s.contests()[:8])
    contest = sys.argv[2] if len(sys.argv) > 2 else s.contests()[1][0]
    frag, raw = s.post("contest", contest=contest)
    (out / ("site-%s-contest-%s.json" % (sys.argv[1], contest))).write_text(raw)
    print("wards:", s.selects.get("ward", [])[:5], len(s.selects.get("ward", [])))
    for ward in ["", (sys.argv[3] if len(sys.argv) > 3 else "1")]:
        if ward:
            frag, raw = s.post("ward", contest=contest, ward=ward)
            (out / ("site-%s-%s-w%s-rebuild.json" % (sys.argv[1], contest, ward))).write_text(raw)
            print("precincts:", s.selects.get("precinct", [])[:5], len(s.selects.get("precinct", [])))
        frag, raw = s.post("submit", contest=contest, ward=ward)
        (out / ("site-%s-%s-w%s.json" % (sys.argv[1], contest, ward or "ALL"))).write_text(raw)
        for t in tables(frag):
            print("table rows %d" % len(t), *t[:6], "...", *t[-3:], sep="\n  ")
