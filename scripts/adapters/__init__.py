"""Results sources. Each adapter reads one kind of publication and returns a
Snapshot (see common.py). fetch_results.py picks adapters from config.json, so a
new Board format is a new entry in config, or at most a new module here."""
from . import board_ap, board_pdf, board_site, feed, manual, summary_txt

ADAPTERS = {
    "board_ap": board_ap.fetch,        # chicagoelections.gov/ap media page (TXT, PDF or HTML; citywide)
    "board_pdf": board_pdf.fetch,      # Summary Report PDF (citywide)
    "board_site": board_site.fetch,    # chicagoelections.gov/elections/results/<id> (precincts)
    "summary_txt": summary_txt.fetch,  # the Board's old fixed-width AP file
    "feed": feed.fetch,                # any CSV / JSON / delimited text, mapped in config
    "manual": manual.fetch,            # hand-entered totals (manual-results.json)
}
