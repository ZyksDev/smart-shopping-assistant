# Data

All data comes from public product pages and leaflets of Luxembourg shops. It contains no personal data.

## Layout

| Path | Content | In git |
|---|---|---|
| `raw/` | Scraper working area: SQLite database and CSV exports, rewritten at every run. Never edited by hand. | No |
| `snapshots/<YYYY-MM-DD>/` | Frozen copy of one collection: one CSV per shop, the promotions, or the leaflet offers. | Yes |
| `product_matching_*.csv` | Product pairs: candidates generated for annotation (`pairs_to_annotate`), the 150 hand-labelled pairs (`annotation_sample`), split into 50 tuning and 100 test pairs (`tuning`, `test`). Labels follow `docs/annotation_guidelines.md` | Yes |
| `promotion_ground_truth.csv` | Hand-labelled promotion texts for the regex parser | Yes |
| `index/` | FAISS indexes built by `python -m llm.retrieval` | No |

Rules:

- A snapshot folder is **never modified**. A new collection goes into a new dated folder (`freeze_snapshot.py` refuses to overwrite one).
- Every experiment uses the same snapshot, so that results stay comparable.
- Code never edits a snapshot: `llm/catalog.py` reads the most recent one and parses prices and sizes in memory.

## Snapshot `2026-11-29` (v1)

| File | Shop | Rows | Collected on | Source |
|---|---|---|---|---|
| `auchan.csv` | Auchan (Munsbach drive) | 12,146 | 12–13 Nov 2026 | Category pages of the online drive (product data embedded in the pages) |
| `luxcaddy.csv` | Luxcaddy | 6,946 | 29 Nov 2026 | Public JSON API |
| `promos.csv` | Aldi | 168 | 29 Nov 2026 | `promos` table of the scraper database |

### Columns of the product files

| Column | Meaning |
|---|---|
| `enseigne` | Shop name |
| `magasin` | Store, for shops with several drives (`munsbach` for Auchan); empty otherwise |
| `nom` | Product name as displayed by the shop |
| `marque` | Brand, when the shop gives it |
| `unite` | Package size as displayed: `250g`, `75cl` at Auchan; `250 g`, `1 pce` at Luxcaddy. Empty for 14 % of Auchan products |
| `prix` | Price in euros at collection time |
| `devise` | Currency (`EUR` for every product) |
| `prix_unitaire` | Unit price with its unit, as displayed: `19.80 €/kg`, `58.53 €/l`, `0.99 €/pce` |
| `ean` | Barcode. Empty for every product in v1: the shops do not publish it |
| `reference` | The shop's own product reference |
| `releve_le` | Collection date and time |
| `url` | Product page. Auchan URLs contain the category: `/munsbach/<category>/<id>-<name>-<reference>.html` (922 categories). Luxcaddy URLs do not (`/fr/products/<id>/<name>`) |

### Columns of `promos.csv`

| Column | Meaning |
|---|---|
| `enseigne`, `reference`, `nom`, `url` | Product, as in the product files |
| `prix_normal`, `prix_promo` | Price without and with the promotion |
| `mention` | Promotion text as displayed by the shop (empty in v1) |
| `releve_le` | Collection date and time |
| `prix_releve` | Price stored in the product files that day: tells whether `prix` already includes the promotion |

All 168 rows are Aldi price reductions, from `prix_normal` to `prix_promo`. No promotion text was captured (`mention` is empty), and no promotion was recorded for Auchan or Luxcaddy. In every row `prix_releve` equals `prix_promo`: the recorded Aldi price already includes the reduction.

## Snapshot `2026-12-10` (v2)

Same `auchan.csv`, `luxcaddy.csv` and `promos.csv` as v1, plus `aldi.csv`: 2,196 Aldi products collected on 29 Nov 2026. Aldi prices already include its price reductions (see `promos.csv` of v1). The app loads every shop of the most recent snapshot, so v2 is what it compares.

## Snapshot `2026-12-09`: leaflet offers

| File | Chains | Rows | Source |
|---|---|---|---|
| `offres.csv` | Cactus 1,418 · Delhaize 584 · Aldi 424 · Lidl 387 · Colruyt 274 · Munhowen Drinx 62 | 3,149 | Weekly leaflets, through the Biscuit aggregator (`luxscrape.py collecter biscuit`) |

These are the promotion texts of the project: what promotion parsing (LLM against the regex baseline) is evaluated on. None of these chains is Auchan or Luxcaddy, so the offers cannot be applied to the v1 baskets. Most leaflets change every week (Cactus about every two weeks), so a new collection goes into a new dated folder.

| Column | Meaning |
|---|---|
| `source`, `offre_id` | Aggregator and its offer identifier |
| `enseigne` | Chain, as written by the aggregator (`CACTUS`, `ALDI Luxembourg`, …) |
| `catalogue_id`, `catalogue`, `page` | Leaflet and page of the offer |
| `produit` | Product name |
| `description` | Offer text: sizes, conditions, unit price (`Prix pour 2 produits`, `Soit 7,39€/kg`) |
| `prix`, `prix_normal` | Offer price and price before the offer |
| `contenance`, `prix_unitaire` | Package size and unit price, when given |
| `promo` | Promotion mention shown on the leaflet |
| `debut`, `fin` | Validity of the offer |
| `image`, `url` | Picture and link of the offer |
| `vu_premier`, `vu_dernier` | First and last time the offer was seen |

## Why Luxcaddy and not Delhaize or Cactus

The proposal named Cactus, Delhaize and Auchan. Delhaize and Cactus publish no online catalogue with prices (showcase websites, and PDF leaflets for Cactus), so the second shop is Luxcaddy, an online grocery store whose public API returns prices and unit prices. Aldi was also tested, but its range is mostly private label, which leaves few identical products to match with Auchan. See issue #20.

## Limitations of v1

- The two shops were collected 16 days apart (Auchan on 12–13 Nov, Luxcaddy on 29 Nov 2026), so part of any price difference comes from timing.
- Luxcaddy was collected two days after Black Friday (27 Nov 2026): some of its prices may be temporary promotions.
- v1 contains no promotion text: the Auchan collection predates promotion extraction, Luxcaddy recorded no promotion, and the Aldi promotions are price reductions without text. Promotion texts come from the leaflet offers of 2026-12-09, for other chains.
- No barcode is available, so matching products across shops relies on their names and on hand-labelled pairs.
- Categories: Auchan's can be read from the URL; Luxcaddy's are not in the export (issue #7).
- The catalogues include non-food products (garden, toys). They are not filtered yet: the planned `in_scope` column (issue #4) was not built.

## Creating a new snapshot

```bash
python scrapers/luxscrape.py collecter auchan   --config scrapers/enseignes.toml --base data/raw/produits.sqlite
python scrapers/luxscrape.py collecter luxcaddy --config scrapers/enseignes.toml --base data/raw/produits.sqlite
python scrapers/luxscrape.py exporter --base data/raw/produits.sqlite --sortie data/raw/produits.csv
python scrapers/freeze_snapshot.py --export data/raw/produits.csv --base data/raw/produits.sqlite \
    --shops Auchan Luxcaddy --date <YYYY-MM-DD>
python scrapers/validate_snapshot.py data/snapshots/<YYYY-MM-DD>/auchan.csv data/snapshots/<YYYY-MM-DD>/luxcaddy.csv

# leaflet offers
python scrapers/luxscrape.py collecter biscuit --config scrapers/enseignes.toml --base data/raw/produits.sqlite
python scrapers/freeze_offers.py --base data/raw/produits.sqlite --date <YYYY-MM-DD>
```

Add the new folder in its own pull request, with the validation report.
