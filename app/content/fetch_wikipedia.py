"""Fetch the opening section of each species' English Wikipedia article.

    python -m app.content.fetch_wikipedia                 # species in the app's species list
    python -m app.content.fetch_wikipedia --csv other.csv # any CSV with a scientific_name column

This is the SOURCE for the species descriptions and fun facts. Those were
then written in our own words (app/content/species_text.csv); the raw
Wikipedia text is only kept locally in data/raw/ and never goes in git.

How it asks Wikipedia (and why):
  - 20 species per request, the most Wikipedia's "extracts" API allows,
    so ~1,400 species take ~70 requests instead of 1,400.
  - looks up the scientific name; Wikipedia redirects it to the article,
    which is usually under the common name.
  - waits between requests and sends a plain client name, as Wikimedia's
    rules for automated clients ask.
"""
from __future__ import annotations

import argparse
import csv
import json
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from app.config import load_config

API = "https://en.wikipedia.org/w/api.php"
OUT = Path(__file__).resolve().parents[2] / "data" / "raw" / "wikipedia_extracts.json"
BATCH = 20
PAUSE_SECONDS = 2
HEADERS = {"User-Agent": "TexDex-class-project/1.0 (student wildlife app)"}


def _get(request, tries: int = 6) -> dict:
    """GET JSON. If Wikipedia says "too many requests" (429), wait as long as
    it asks (Retry-After), or longer each time, then try again."""
    for attempt in range(tries):
        try:
            with urllib.request.urlopen(request, timeout=60) as response:
                return json.load(response)
        except urllib.error.HTTPError as error:
            if error.code != 429 or attempt == tries - 1:
                raise
            time.sleep(int(error.headers.get("Retry-After") or 0) or 15 * (attempt + 1))
    raise RuntimeError("unreachable")


def fetch_batch(names: list[str]) -> dict:
    """{scientific name: {"title", "url", "extract"}} for those that have an article."""
    params = {"action": "query", "format": "json", "prop": "extracts|info", "inprop": "url",
              "exintro": 1, "explaintext": 1, "redirects": 1, "titles": "|".join(names)}
    request = urllib.request.Request(API + "?" + urllib.parse.urlencode(params), headers=HEADERS)
    data = _get(request)["query"]
    # Follow the name changes Wikipedia made (normalised spelling, then
    # redirects) so each answer can be matched back to the name we asked for.
    renamed = {}
    for step in ("normalized", "redirects"):
        for change in data.get(step, []):
            renamed[change["from"]] = change["to"]
    pages = {page["title"]: page for page in data["pages"].values() if "missing" not in page}
    found = {}
    for name in names:
        title = name
        while title in renamed:
            title = renamed[title]
        page = pages.get(title)
        if page and page.get("extract"):
            found[name] = {"title": page["title"], "url": page["fullurl"], "extract": page["extract"]}
    return found


def fetch_all(names: list[str], out_path: Path = OUT) -> dict:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    results = json.loads(out_path.read_text(encoding="utf-8")) if out_path.is_file() else {}
    todo = [n for n in names if n not in results]  # safe to re-run: only fetches what's missing
    for start in range(0, len(todo), BATCH):
        results.update(fetch_batch(todo[start:start + BATCH]))
        out_path.write_text(json.dumps(results, indent=1, ensure_ascii=False), encoding="utf-8")
        time.sleep(PAUSE_SECONDS)
    return results


def main() -> None:
    parser = argparse.ArgumentParser(description="Fetch Wikipedia intros for species.")
    parser.add_argument("--csv", help="CSV with a scientific_name column (default: the app's species list)")
    args = parser.parse_args()
    path = args.csv or load_config()["species_csv"]
    with open(path, newline="", encoding="utf-8") as f:
        names = [row["scientific_name"] for row in csv.DictReader(f)]
    results = fetch_all(names)
    print(f"{sum(1 for n in names if n in results)} of {len(names)} species have a Wikipedia article. Saved to {OUT}")


if __name__ == "__main__":
    main()
