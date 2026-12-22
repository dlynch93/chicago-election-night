"""Download candidate headshots from Wikipedia / Wikimedia Commons.

Only freely licensed Commons files are used (public domain, CC0, CC BY, CC BY-SA),
and each one's author and license are saved for the credit line on the page.
Photos picked by hand (an empty "license" in candidates.json) are left alone.
Candidates without any photo keep the Chicago municipal device.
Usage: python scripts/fetch_photos.py     (standard library only)
"""
import json
import os
import re
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "docs" / "data" / "candidates.json"
IMG = ROOT / "docs" / "img"
UA = "chicago-election-night-dashboard/1.0 (https://github.com/%s)" % os.environ.get("GITHUB_REPOSITORY", "")
FREE = re.compile(r"^(public domain|pd|cc0|cc[ -]by)", re.I)


def api(host, **params):
    params.update(format="json", formatversion="2")
    url = "https://%s/w/api.php?%s" % (host, urllib.parse.urlencode(params))
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)


def lead_image(title):
    q = api("en.wikipedia.org", action="query", prop="pageimages|description", piprop="name", titles=title, redirects=1)
    page = q["query"]["pages"][0]
    if page.get("missing") or "pageimage" not in page:
        return None, ""
    return page["pageimage"], page.get("description", "")


def commons_info(filename):
    q = api("commons.wikimedia.org", action="query", prop="imageinfo", titles="File:" + filename,
            iiprop="url|extmetadata", iiurlwidth=320)
    page = q["query"]["pages"][0]
    if page.get("missing") or not page.get("imageinfo"):
        return None  # not on Commons (e.g. a non-free local file): skip
    ii = page["imageinfo"][0]
    meta = ii.get("extmetadata", {})
    lic = meta.get("LicenseShortName", {}).get("value", "")
    artist = re.sub(r"<[^>]+>", "", meta.get("Artist", {}).get("value", "")).strip() or "Unknown"
    return {"thumb": ii.get("thumburl") or ii["url"], "page": ii.get("descriptionurl"), "license": lic, "artist": artist[:120]}


def main():
    data = json.loads(DATA.read_text())
    IMG.mkdir(parents=True, exist_ok=True)
    photos = data.get("photos", {})
    people = {c["id"]: c for year in ("2023", "2027") for c in data.get(year, [])}
    for cid, c in people.items():
        if photos.get(cid, {}).get("license") == "":
            print("%s: photo picked by hand, left alone" % cid)
            continue
        got = None
        for title in c.get("wiki", []):
            name, desc = lead_image(title)
            if not name:
                continue
            if not re.search(r"chicago|illinois|politic|alderman|mayor|congress|activist|business|candidate", desc + " " + title, re.I):
                print("skip %s: %r does not look like the candidate (%s)" % (cid, title, desc))
                continue
            info = commons_info(name)
            if info and FREE.match(info["license"]):
                got = info
                break
            print("skip %s: %s is not a free Commons file (%s)" % (cid, name, info and info["license"]))
        if not got:
            photos.pop(cid, None)
            print("%s: no free photo, using the municipal device" % cid)
            continue
        req = urllib.request.Request(got["thumb"], headers={"User-Agent": UA})
        with urllib.request.urlopen(req, timeout=60) as r:
            body = r.read()
        ext = "png" if body[:4] == b"\x89PNG" else "jpg"
        for old in IMG.glob(cid + ".*"):
            old.unlink()
        (IMG / ("%s.%s" % (cid, ext))).write_bytes(body)
        photos[cid] = {"file": "img/%s.%s" % (cid, ext), "name": c["name"], "artist": got["artist"], "license": got["license"], "source": got["page"]}
        print("%s: %s (%s)" % (cid, got["license"], got["artist"]))
    data["photos"] = photos
    DATA.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    main()
