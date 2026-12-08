"""Print what the Chicago Board of Elections' results addresses answer, to find
the election-night results files. Usage: python scripts/probe_board.py [extra URLs]"""
import re
import sys
import urllib.request

URLS = [
    "https://chicagoelections.gov/ap/summary.txt",
    "https://chicagoelections.gov/results/ap/summary.txt",
    "https://results.chicagoelections.gov/",
    "https://results.chicagoelections.gov/results/",
    "https://results.chicagoelections.gov/ap/summary.txt",
    "https://results.chicagoelections.gov/results/ap/summary.txt",
    "https://results.chicagoelections.gov/results/summary.txt",
    "https://chicagoelections.gov/election-results",
    "https://chicagoelections.gov/elections/results",
] + sys.argv[1:]

for url in URLS:
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (chicago-election-night-dashboard)"})
        with urllib.request.urlopen(req, timeout=30) as r:
            body = r.read()
            print("\n== %s -> %s %s %d bytes (final %s)" % (url, r.status, r.headers.get("Content-Type"), len(body), r.url))
            text = body.decode("utf-8", "replace")
            if "html" in (r.headers.get("Content-Type") or ""):
                links = sorted(set(re.findall(r'(?:href|src|action)="([^"#]+)"', text)))
                print("links:", *links[:120], sep="\n  ")
                for m in re.findall(r'(?:fetch|ajax|url)\s*\(?\s*["\']([^"\']+)["\']', text)[:30]:
                    print("  script url:", m)
            else:
                print(text[:1500])
    except Exception as e:
        print("\n== %s -> %s" % (url, e))
