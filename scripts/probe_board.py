"""Print what the Chicago Board of Elections' results addresses answer, to find
the election-night results files, and save every response under probe-out/ so
the workflow can keep them as a downloadable artifact.
Usage: python scripts/probe_board.py [extra URLs]"""
import re
import sys
import urllib.parse
import urllib.request
from pathlib import Path

R = "https://results.chicagoelections.gov/results/"
URLS = [
    "https://chicagoelections.gov/ap",
    "https://chicagoelections.gov/ap/",
    "https://chicagoelections.gov/ap/summary.txt",
    "https://chicagoelections.gov/results/ap/summary.txt",
    "https://results.chicagoelections.gov/",
    R,
    R + "Summary%20Report%20%282%20Column%29.pdf",
    R + "Summary%20Report.pdf",
    R + "Summary%20Report%20%281%20Column%29.pdf",
    R + "Statement%20of%20Votes%20Cast.pdf",
    R + "Statement%20of%20Votes%20Cast%20Report.pdf",
    R + "Precinct%20Report.pdf",
    R + "Precinct%20Summary.pdf",
    R + "Precinct%20Report%20%282%20Column%29.pdf",
    R + "summary.txt",
    R + "ap/summary.txt",
    "https://chicagoelections.gov/election-results",
    "https://chicagoelections.gov/elections/results",
    "https://chicagoelections.gov/elections/results/208",
] + sys.argv[1:]

OUT = Path("probe-out")
OUT.mkdir(exist_ok=True)
seen = set()


def save(url, body):
    name = re.sub(r"[^A-Za-z0-9._-]+", "_", urllib.parse.unquote(url.split("://", 1)[1]))[:150]
    (OUT / name).write_bytes(body)


def probe(url, depth=0):
    if url in seen:
        return
    seen.add(url)
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (chicago-election-night-dashboard)"})
        with urllib.request.urlopen(req, timeout=40) as r:
            body = r.read()
            ctype = r.headers.get("Content-Type") or ""
            print("\n== %s -> %s %s %d bytes (final %s, modified %s)" % (url, r.status, ctype, len(body), r.url, r.headers.get("Last-Modified")))
            save(url, body)
            text = body.decode("utf-8", "replace")
            if "html" in ctype:
                links = sorted(set(re.findall(r'(?:href|src|action|data-[a-z-]+)="([^"#]+)"', text)))
                print("links:", *links[:200], sep="\n  ")
                for m in re.findall(r'["\']([^"\']*(?:ajax|api|json|\.pdf|\.csv|\.xlsx?|\.txt)[^"\']*)["\']', text)[:60]:
                    print("  interesting:", m)
                # follow downloadable files one level deep
                if depth == 0:
                    for l in links:
                        if re.search(r"\.(pdf|csv|txt|xlsx?|json|zip)(\?|$)", l, re.I):
                            probe(urllib.parse.urljoin(r.url, l), 1)
            elif "pdf" not in ctype:
                print(text[:1500])
    except Exception as e:
        print("\n== %s -> %s" % (url, e))


for u in URLS:
    probe(u)
