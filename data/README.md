# Data

All data comes from public product pages of Luxembourg shops. It contains no personal data.

## Layout

| Folder | Content | In git |
|---|---|---|
| `raw/` | Scraper working area: SQLite database and CSV exports, rewritten at every run. Never edited by hand. | No |
| `snapshots/<YYYY-MM-DD>/` | Frozen copy of one collection, one CSV per shop, plus the promotions. | Yes |
| `processed/` | Cleaned dataset built from a snapshot: `products_v1.parquet` (issue #4). | Yes |
| `annotations/` | Hand-labelled test sets: promotions, product pairs, shopping lists. | Yes |

Rules:

- A snapshot folder is **never modified**. A new collection goes into a new dated folder (`freeze_snapshot.py` refuses to overwrite one).
- Every experiment uses the same snapshot, so that results stay comparable.
- Cleaning never edits a snapshot: it reads it and writes to `processed/`.

## Snapshot `2026-11-29` (v1)

| File | Shop | Rows | Collected on | Source |
|---|---|---|---|---|
| `auchan.csv` | Auchan (Munsbach drive) | 12,146 | 12–13 Nov 2026 | Category pages of the online drive (product data embedded in the pages) |
| `luxcaddy.csv` | Luxcaddy | 6,946 | 29 Nov 2026 | Public JSON API |
| `promos.csv` | All collected shops | 168 | 29 Nov 2026 | `promos` table of the scraper database |

### Columns of the product files

| Column | Meaning |
|---|---|
| `enseigne` | Shop name |
| `magasin` | Store, for shops with several drives (`munsbach` for Auchan); empty otherwise |
| `nom` | Product name as displayed by the shop |
| `marque` | Brand, when the shop gives it |
| `unite` | Unit or package size as given by the shop |
| `prix` | Price at collection time |
| `devise` | Currency |
| `prix_unitaire` | Price per unit (kg, litre or piece) as given by the shop |
| `ean` | Barcode, when the shop publishes one |
| `reference` | The shop's own product reference |
| `releve_le` | Collection date |
| `url` | Product page |

### Columns of `promos.csv`

| Column | Meaning |
|---|---|
| `enseigne`, `reference`, `nom`, `url` | Product, as in the product files |
| `prix_normal`, `prix_promo` | Price without and with the promotion |
| `mention` | Promotion text as displayed by the shop |
| `releve_le` | Collection date |
| `prix_releve` | Price stored in the product files that day: tells whether `prix` already includes the promotion |

`promos.csv` keeps the promotions of every collected shop, Aldi included, because they are useful test data for promotion parsing.

## Why Luxcaddy and not Delhaize or Cactus

The proposal named Cactus, Delhaize and Auchan. Delhaize and Cactus publish no online catalogue with prices (showcase websites, and PDF leaflets for Cactus), so the second shop is Luxcaddy, an online grocery store whose public API returns prices and unit prices. Aldi was also tested, but its range is mostly private label, which leaves few identical products to match with Auchan. See issue #20.

## Limitations of v1

- The two shops were collected 16 days apart (Auchan on 12–13 Nov, Luxcaddy on 29 Nov 2026), so part of any price difference comes from timing.
- Luxcaddy was collected two days after Black Friday (27 Nov 2026): some of its prices may be temporary promotions.
- The Auchan collection predates promotion extraction, so Auchan has no promotion texts.

## Creating a new snapshot

```bash
python scrapers/luxscrape.py collecter auchan   --config scrapers/enseignes.toml --base data/raw/produits.sqlite
python scrapers/luxscrape.py collecter luxcaddy --config scrapers/enseignes.toml --base data/raw/produits.sqlite
python scrapers/luxscrape.py exporter --base data/raw/produits.sqlite --sortie data/raw/produits.csv
python scrapers/freeze_snapshot.py --export data/raw/produits.csv --base data/raw/produits.sqlite \
    --shops Auchan Luxcaddy --date <YYYY-MM-DD>
python scrapers/validate_snapshot.py data/snapshots/<YYYY-MM-DD>/auchan.csv data/snapshots/<YYYY-MM-DD>/luxcaddy.csv
```

Add the new folder in its own pull request, with the validation report.
