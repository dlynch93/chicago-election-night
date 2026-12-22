# Chicago election night

A results dashboard for the Feb 23, 2027 Chicago mayoral election (runoff Apr 6, 2027 if no one wins a majority).

- **Site:** everything in `docs/` is published by GitHub Pages.
- **Before election night** the page counts down to 7 p.m. on Feb 23, lists the candidates, and links to the final Feb 28, 2023 first-round results.
- **At 7 p.m.** it says the polls are closed and waits for results.
- **On election night** the *Election night results* workflow starts on a schedule (first run 5:17 p.m. Chicago time on Feb 23, then through the evening of Feb 24; you can also start it by hand). It reads the Chicago Board of Election Commissioners' published results every minute and writes `docs/results.json`. Open pages switch to the citywide count by themselves once there are votes.
- **When precinct results arrive** from the Board's results page, the map, wards and coalitions appear.
- GitHub turns scheduled workflows off after 60 days without a commit, so check on Feb 22 that the workflow is still enabled in the Actions tab.

## Where the numbers come from

The Board offers no live data API, so the workflow reads what it publishes:

1. **Citywide totals:** the Board's media page, `chicagoelections.gov/ap`. The Board says it returns shortly before Feb 23 with test "zero files" in PDF, TXT and HTML, and real results from about 7:15 p.m. The reader finds the files on that page and tries TXT (the Board's fixed-width layout), then PDF, then HTML. If /ap can't be read, the *Summary Report* PDF at `results.chicagoelections.gov/results/Summary Report (2 Column).pdf` is next.
2. **Precincts and wards:** the Board's results page (`chicagoelections.gov/elections/results/<id>`). One request returns every precinct; it is checked every 5 minutes. The Board says precinct results come some time after election night, so until then the page shows the citywide count. The 2027 page is found by name ("2027 Municipal General") once the Board creates it.
3. **If no citywide file can be read,** citywide totals are the sum of the precincts.
4. **If nothing can be read,** run *Enter results by hand* (Actions tab, also works in the GitHub phone app) with the latest numbers, e.g. `Johnson 81234, Giannoulias 79012`. They replace the Board's citywide numbers until you run it again with *off* ticked.

Sources live in `config.json` under `sources`, in order of preference. If the Board ever provides a real feed, add it there instead of changing code: `summary_txt` reads the Board's old fixed-width file, and `feed` reads any CSV, JSON or delimited text, with its column names given in config (examples at the top of `scripts/adapters/feed.py`).

To check the scrapers against the Board's servers today, run *Check results sources*: it reads the current Summary Report PDF and every precinct of the 2023 mayoral race from the Board's results page. *Election night results* in `board-2023` mode does the same through the whole pipeline.

| File | What it does |
|---|---|
| `docs/index.html` | The dashboard |
| `docs/data/replay-2023.json` | 2023 precinct results and boundaries ([DataMade](https://github.com/datamade/chicago-municipal-elections)) |
| `docs/data/candidates.json` | Candidate list, ballot order, photo credits |
| `docs/data/precincts-2025.json` | Current precinct boundaries (made by the setup workflow) |
| `config.json` | Results sources (in order of preference) and expected turnout |
| `scripts/fetch_results.py` | Reads the sources and writes `docs/results.json` |
| `scripts/adapters/` | One reader per source type: `board_ap`, `board_pdf`, `board_site`, `summary_txt`, `feed`, `manual` |
| `scripts/enter_results.py` | Saves hand-entered totals to `manual-results.json` |
| `tests/` | Checks the readers against real Board files (`python -m unittest discover tests`) |
| `scripts/fetch_photos.py` | Freely licensed headshots from Wikimedia Commons |
| `scripts/build_precincts.py` | Downloads and simplifies the City's precinct map |
| `scripts/build_wards.py` | Merges precincts into ward outlines (`docs/data/wards-2023.json`, `wards-2025.json`) |

Test locally: `pip install -r requirements.txt`, then `python scripts/fetch_results.py --mode simulate --minutes 120`, then `python -m http.server -d docs` and open http://localhost:8000.

Results are unofficial until the Board proclaims them.
