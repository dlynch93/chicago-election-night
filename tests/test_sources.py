"""Checks for the results adapters, using real Board files saved in tests/fixtures.
Run: python -m unittest discover tests"""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FIX = ROOT / "tests" / "fixtures"
sys.path.insert(0, str(ROOT / "scripts"))

from adapters import board_ap, board_pdf, board_site, feed  # noqa: E402
from adapters.common import pick_contest  # noqa: E402


class BoardPdf(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.r = board_pdf.parse((FIX / "summary-report-2026-11-03.pdf").read_bytes())

    def test_header(self):
        self.assertEqual(self.r["registered"], 1536708)
        self.assertEqual(self.r["ballots"], 793400)
        self.assertEqual(self.r["refreshed"], "Tuesday, November 17, 2026 5:04 PM")

    def test_every_contest_adds_up(self):
        self.assertEqual(len(self.r["contests"]), 219)
        for c in self.r["contests"]:
            self.assertEqual(c["total"], sum(x["votes"] for x in c["candidates"]), c["name"])

    def test_contest(self):
        c = self.r["contests"][pick_contest([c["name"] for c in self.r["contests"]], "Senator, U.S.")]
        self.assertEqual((c["precincts_reporting"], c["precincts_total"]), (1291, 1291))
        self.assertEqual([(x["party"], x["name"], x["votes"]) for x in c["candidates"]],
                         [("REP", "Don Tracy", 93434), ("DEM", "Juliana Stratton", 675842), ("AMC", "Whitfield Harrington Jr", 11527)])

    def test_right_column_and_wrapped_title(self):
        names = [c["name"] for c in self.r["contests"]]
        self.assertIn("U.S. Representative, 8th District", names)
        self.assertIn("500+ employee corporate tax for social services W08 P23", names)

    def test_nonpartisan_mayor_lines(self):
        lines = ["Mayor", "( 412 of 1291 precincts reported )",
                 "BRANDON JOHNSON 81,234 35.10%", "ALEXI GIANNOULIAS 79,012 34.14%",
                 "JESUS \"CHUY\" GARCIA-SOMEBODY-WITH-A-VERY", "LONG NAME 1,000 0.43%",
                 "SUSANA A. MENDOZA 70,180 30.33%", "Total 231,426"]
        c = board_pdf.parse_lines(lines)["contests"][0]
        self.assertEqual(c["name"], "Mayor")
        self.assertEqual(c["precincts_reporting"], 412)
        self.assertEqual([x["name"] for x in c["candidates"]],
                         ["BRANDON JOHNSON", "ALEXI GIANNOULIAS", "JESUS \"CHUY\" GARCIA-SOMEBODY-WITH-A-VERY LONG NAME", "SUSANA A. MENDOZA"])
        self.assertEqual(c["total"], sum(x["votes"] for x in c["candidates"]))


class BoardSite(unittest.TestCase):
    def test_precincts(self):
        s = board_site.fetch({"file": str(FIX / "results-page-2023-mayor-wards-1-2.json"), "contest_name": "Mayor"}, {})
        self.assertEqual(s["precincts_total"], 51)  # 26 + 25 precincts in wards 1 and 2
        p = s["precincts"][(1, 1)]["votes"]
        self.assertEqual((p["BRANDON JOHNSON"], p["PAUL VALLAS"]), (315, 145))
        vallas = next(c for c in s["candidates"] if c["name"] == "PAUL VALLAS")
        self.assertEqual(vallas["votes"], 185743)  # the citywide table


class Feed(unittest.TestCase):
    def run_feed(self, text, src):
        with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False) as f:
            f.write(text)
        try:
            return feed.fetch(dict(src, url=f.name), {"contest_match": "MAYOR"})
        finally:
            os.unlink(f.name)

    def test_long_csv(self):
        s = self.run_feed("Contest,Ward,Precinct,Candidate,Votes\nMayor,1,1,Johnson,10\nMayor,1,1,Vallas,5\nMayor,1,2,Johnson,0\nMayor,1,2,Vallas,0\nClerk,1,1,X,9\n",
                          {"format": "csv", "fields": {"contest": "Contest", "ward": "Ward", "precinct": "Precinct", "candidate": "Candidate", "votes": "Votes"}})
        self.assertEqual([(c["name"], c["votes"]) for c in s["candidates"]], [("Johnson", 10), ("Vallas", 5)])
        self.assertEqual((s["precincts_reporting"], s["precincts_total"]), (1, 2))

    def test_wide_json(self):
        doc = {"asof": "9:40", "reporting": 3, "data": {"rows": [{"ward": 1, "precinct": 1, "Johnson": 7, "Vallas": 3}]}}
        s = self.run_feed(json.dumps(doc), {"format": "json", "rows": "data.rows", "wide": True,
                                            "fields": {"ward": "ward", "precinct": "precinct", "precincts_reporting": "reporting"}})
        self.assertEqual([(c["name"], c["votes"]) for c in s["candidates"]], [("Johnson", 7), ("Vallas", 3)])
        self.assertEqual(s["precincts_reporting"], 3)


def fixed_width(code, num, precincts, votes, done, contest, name):
    line = "%04d%03d%04d%07d%04d" % (code, num, precincts, votes, done)
    return (line + " " * 10).ljust(32) + contest.ljust(56) + name.ljust(38)


class BoardAp(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        Path(self.d, "summary.pdf").write_bytes((FIX / "summary-report-2026-11-03.pdf").read_bytes())
        Path(self.d, "index.html").write_text('<html><a href="summary.pdf">PDF</a> <a href="results.txt">TXT</a> <a href="/">home</a></html>')

    def test_txt_first(self):
        Path(self.d, "results.txt").write_text("\n".join([
            fixed_width(10, 1, 1291, 81234, 412, "Mayor", "BRANDON JOHNSON"),
            fixed_width(10, 2, 1291, 79012, 412, "Mayor", "ALEXI GIANNOULIAS")]) + "\n")
        s = board_ap.fetch({"url": str(Path(self.d, "index.html"))}, {"contest_match": "MAYOR"})
        self.assertTrue(s["url"].endswith("results.txt"))
        self.assertEqual([(c["name"], c["votes"]) for c in s["candidates"]], [("BRANDON JOHNSON", 81234), ("ALEXI GIANNOULIAS", 79012)])
        self.assertEqual(s["precincts_reporting"], 412)

    def test_falls_back_to_pdf(self):
        Path(self.d, "results.txt").write_text("not the fixed-width layout\n")
        s = board_ap.fetch({"url": str(Path(self.d, "index.html"))}, {"contest_match": "Senator, U.S."})
        self.assertTrue(s["url"].endswith("summary.pdf"))
        self.assertEqual(s["candidates"][1]["votes"], 675842)


class Pipeline(unittest.TestCase):
    def run_fetch(self, *args):
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / "r.json"
            p = subprocess.run([sys.executable, str(ROOT / "scripts" / "fetch_results.py"), "--out", str(out), *args],
                               capture_output=True, text=True)
            return p, (json.loads(out.read_text()) if out.exists() else None)

    def test_simulate(self):
        p, r = self.run_fetch("--mode", "simulate", "--minutes", "120")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(r["precincts_total"], 1291)

    def test_precincts_only_source_gives_citywide(self):
        p, r = self.run_fetch("--mode", "test", "--source", "board_site=" + str(FIX / "results-page-2023-mayor-wards-1-2.json"))
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(len(r["precincts"]), 51)
        self.assertEqual(r["candidates"][-1]["id"], "writein")
        johnson = [c["id"] for c in r["candidates"]].index("johnson")
        self.assertEqual(next(v for w, pr, rep, v in r["precincts"] if (w, pr) == (1, 1))[johnson], 315)

    def test_no_mayor_in_pdf_leaves_file_alone(self):
        p, r = self.run_fetch("--mode", "test", "--source", "board_pdf=" + str(FIX / "summary-report-2026-11-03.pdf"))
        self.assertNotEqual(p.returncode, 0)
        self.assertIsNone(r)


if __name__ == "__main__":
    unittest.main()
