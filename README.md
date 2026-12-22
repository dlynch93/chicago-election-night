# Chicago election night

A results dashboard for the Feb 23, 2027 Chicago mayoral election (runoff Apr 6, 2027 if no one wins a majority).

- **Site:** everything in `docs/` is published by GitHub Pages.
- **Before election night** the page counts down to 7 p.m. on Feb 23, lists the candidates, and links to the final Feb 28, 2023 first-round results.
- **At 7 p.m.** it says the polls are closed and waits for results.
- **On election night** the *Election night results* workflow starts on a schedule (first run 5:17 p.m. Chicago time on Feb 23, then through the evening of Feb 24; you can also start it by hand). It reads the Chicago Board of Election Commissioners' results file every minute and writes `docs/results.json`. Open pages switch to the citywide count by themselves once there are votes.
- **When precinct results arrive** in the same file, the map, wards and coalitions appear.
- GitHub turns scheduled workflows off after 60 days without a commit, so check on Feb 22 that the workflow is still enabled in the Actions tab.

| File | What it does |
|---|---|
| `docs/index.html` | The dashboard |
| `docs/data/replay-2023.json` | 2023 precinct results and boundaries ([DataMade](https://github.com/datamade/chicago-municipal-elections)) |
| `docs/data/candidates.json` | Candidate list, ballot order, photo credits |
| `docs/data/precincts-2025.json` | Current precinct boundaries (made by the setup workflow) |
| `config.json` | Results file addresses and expected turnout |
| `scripts/fetch_results.py` | Reads the Board's results file and writes `docs/results.json` |
| `scripts/fetch_photos.py` | Freely licensed headshots from Wikimedia Commons |
| `scripts/build_precincts.py` | Downloads and simplifies the City's precinct map |
| `scripts/build_wards.py` | Merges precincts into ward outlines (`docs/data/wards-2023.json`, `wards-2025.json`) |

Test locally: `python scripts/fetch_results.py --mode simulate --minutes 120`, then `python -m http.server -d docs` and open http://localhost:8000.

Results are unofficial until the Board proclaims them.
