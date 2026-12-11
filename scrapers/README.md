# Scrapers

| File | Role |
|---|---|
| `luxscrape.py` | Collects the product catalogues of Luxembourg shops into a local SQLite database, with one price record per run, and exports the latest prices to CSV or JSON |
| `enseignes.toml` | Shop configuration, one section per shop |
| `freeze_snapshot.py` | Turns an export into a frozen snapshot in `data/snapshots/<date>/` |
| `freeze_offers.py` | Freezes the leaflet offers (`collecter biscuit`) into `data/snapshots/<date>/offres.csv` |
| `validate_snapshot.py` | Checks a snapshot before it is committed (issues #12 and #24) |

Requirements: Python ≥ 3.11 (`tomllib`), `requests` and `beautifulsoup4` for the scraper, `pandas` for the validation. All are in the root `requirements.txt`. Aldi pages are rendered in a browser: it also needs `playwright install chromium`, and reads its category pages from `aldi_rayons.txt` (one URL per line) when the site menu is not in the HTML.

## Collecting

| Command | What it does |
|---|---|
| `sonder <shop>` | Diagnoses a shop: robots.txt, sitemaps, test extraction |
| `tester-url` | Runs the extraction on a single product page |
| `collecter <shop>` | Collects one shop (`toutes` for all of them) |
| `exporter` | Exports the latest prices to CSV or JSON |

```bash
python scrapers/luxscrape.py sonder auchan
python scrapers/luxscrape.py collecter auchan --config scrapers/enseignes.toml --base data/raw/produits.sqlite
python scrapers/luxscrape.py exporter --base data/raw/produits.sqlite --sortie data/raw/produits.csv
```

Behaviour:

- Reads `robots.txt` and pauses between two requests (`--delai`).
- Identifies itself with its own user agent.
- Stops when a site refuses access (HTTP 401 or 403) instead of working around it.
- The database stays in `data/raw/` and is not versioned. Only frozen snapshots are (see `data/README.md`).

## Freezing and validating a snapshot

```bash
python scrapers/freeze_snapshot.py --export data/raw/produits.csv --base data/raw/produits.sqlite \
    --shops Auchan Luxcaddy --date <YYYY-MM-DD>
python scrapers/validate_snapshot.py data/snapshots/<YYYY-MM-DD>/auchan.csv data/snapshots/<YYYY-MM-DD>/luxcaddy.csv
```

`freeze_snapshot.py` writes one CSV per shop and `promos.csv`, and stops if the folder already exists. `validate_snapshot.py` prints a Markdown report for the pull request (fill rate per field, price checks, duplicates) and exits with code 1 when names or prices are missing. If a column is not recognised, name it explicitly, for example `--map price=prix_ttc`.
