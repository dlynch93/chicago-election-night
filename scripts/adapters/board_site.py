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
