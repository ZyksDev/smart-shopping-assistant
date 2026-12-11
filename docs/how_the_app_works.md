# How the app works

This document follows one shopping list through the app, from the shop websites to the cheapest basket. For installation and run commands, see the [README](../README.md).

```mermaid
flowchart LR
    subgraph once["Prepared once"]
        A[1 Collect<br/>luxscrape → SQLite] --> B[Frozen snapshot<br/>data/snapshots/date/]
        B --> C[2 Prepare<br/>llm/catalog.py]
        C --> D[3 Index<br/>llm/retrieval.py<br/>one FAISS index per shop]
    end
    subgraph each["For every shopping list"]
        E[Parse the list] --> F[3 Search<br/>top k per shop]
        F --> G[4 Check<br/>llm/chooser.py<br/>Mistral 7B]
        G --> H[5 Compare<br/>llm/pipeline.py]
    end
    D --> F
    H --> I[6 App<br/>app/streamlit_app.py]
```

| Step | File | Runs |
|---|---|---|
| 1 Collect | `scrapers/luxscrape.py`, `scrapers/freeze_snapshot.py` | once per collection |
| 2 Prepare | `llm/catalog.py` | when the app starts |
| 3 Search | `llm/retrieval.py` | indexes built once, searched for every item |
| 4 Check | `llm/chooser.py` | for every item and shop, only with a GPU |
| 5 Compare | `llm/pipeline.py` | for every list |
| 6 App | `app/streamlit_app.py` | the front end |

## 1. Collect

`luxscrape.py` reads the public websites of the shops into a SQLite database (`data/raw/produits.sqlite`, not in git), with one price record per run. Each shop is configured in `scrapers/enseignes.toml`:

| Shop | How its products are read | Products |
|---|---|---|
| Auchan (Munsbach drive) | category pages, product data embedded in the HTML | 12,146 |
| Luxcaddy | the public JSON API that the website itself calls | 6,946 |
| Aldi | pages rendered in a headless browser (Playwright), because the products load with JavaScript | 2,196 |
| 6 chains, through their leaflets | Biscuit leaflet aggregator, mode `offres` | 3,149 offers |

The scraper reads `robots.txt`, waits between two requests and stops when a site refuses access (HTTP 401 or 403). Delhaize and Cactus publish no prices online. Leclerc's drive has bot protection, so it is not collected.

`freeze_snapshot.py` then copies the collection into a dated folder, `data/snapshots/<YYYY-MM-DD>/`, one CSV per shop. A snapshot is never edited afterwards, so every experiment uses the same data. `validate_snapshot.py` checks a snapshot before it is committed (fill rate per field, plausible prices, duplicates).

## 2. Prepare

When the app starts, `load_catalog()` reads every shop file of the most recent snapshot that has catalogues (today `2026-12-10`: Aldi, Auchan, Luxcaddy) into one table:

| Column | Example |
|---|---|
| `product_id` | `auchan-3082374` |
| `shop`, `name`, `brand`, `size` | `auchan`, `Lait UHT demi écrémé 1l`, `Auchan`, `1l` |
| `price` | `1.25` |
| `unit_price`, `unit` | `1.25`, `l` |

Sizes and unit prices are read from the raw text:

| Raw text | Parsed |
|---|---|
| `250g` | 0.25 kg |
| `75cl` | 0.75 l |
| `6x1l`, `4 x 125 g` | 6 l, 0.5 kg (multipacks) |
| `19.80 €/kg` | 19.80 € per kg |
| no unit price | price ÷ package size |

Rows without a price and duplicated products are dropped: 21,288 collected rows give 21,151 products.

## 3. Search

Each product is embedded as one text, brand + name + size (`Luxlait Lait demi-écrémé 1l`), with the multilingual sentence-transformer `paraphrase-multilingual-MiniLM-L12-v2`, because product names are in French and German. There is one exact FAISS index per shop (`IndexFlatIP` on normalised vectors, which is cosine similarity).

`python -m llm.retrieval` builds the indexes and caches them in `data/index/` (not in git). The app reuses the cache as long as the catalogue and the model have not changed, and rebuilds it otherwise.

For each item and each shop, the search returns the `k` most similar products (default 5), and candidates under the minimum similarity (default 0.30) are dropped. Both values can be changed in the app's sidebar. `EMBEDDER=tfidf` replaces the model with a character TF-IDF stand-in that needs no download. It is used by the tests and for quick local runs.

## 4. Check

Similar is not the same: for `lait demi-écrémé 1l`, skimmed milk also scores high. With a GPU (`LLM=mistral`), Mistral 7B Instruct v0.3 in 4-bit checks the candidates of each item and shop:

1. The candidates with the size written on the list (±10 %) come first, then the others by similarity.
2. Mistral judges them one at a time, at most 3. For each one it answers the question of our evaluation, with the same few-shot prompt: `0` not equivalent, `1` same product, `2` equivalent product. The three examples come from the tuning pairs (`data/product_matching_tuning.csv`).
3. The first candidate answered `1` or `2` is kept. If all checked candidates get `0`, the item counts as not found in that shop.

Every check is recorded (`chooser.trace`) and shown in the app, so you can see which candidates were kept or rejected and why the final product was chosen.

Why one candidate at a time: our first version gave Mistral the whole candidate list and asked it to pick one. It chose a hazelnut milk chocolate for milk and coffee capsules for ground coffee. Asking the question we actually evaluated (precision 0.93 on 100 test pairs, see the README) works far better.

Without a GPU, or with the sidebar switch off, the most similar candidate is taken, preferring the size written on the list.

## 5. Compare

Each item is priced on the same quantity in every shop, using the price per kg, litre or piece:

- the quantity is the size on the list (`lait 1l` → 1 l), otherwise the median pack size of the chosen products;
- a quantity such as `2x` multiplies it;
- if the shops do not share a unit (kg against piece) or a unit price is missing, the line falls back to pack prices and the app marks it `pack price ⚠`.

Example, `eau minérale 6l`:

| Shop | Product | Unit price | Cost for 6 l |
|---|---|---|---|
| A | 8 l pack at 5.49 € | 0.69 €/l | 4.14 € |
| B | 1 l bottle at 0.33 € | 0.33 €/l | **1.98 €** |

The basket total of a shop only counts items found in every shop, so all totals cover the same items. The cheapest shop is the one with the lowest total. The savings are the difference with the most expensive shop, in euros and percent.

`compare()` returns:

| Key | Content |
|---|---|
| `lines` | one entry per item: the product chosen in each shop, its price, unit price, line cost, the candidates and Mistral's checks |
| `totals` | total per shop |
| `cheapest`, `savings_eur`, `savings_pct` | the answer |
| `unmatched` | items not found in every shop, left out of the totals |
| `chosen_by` | `Mistral 7B 4-bit` or `similarity` |

## 6. App

`app/streamlit_app.py` is the front end:

1. Type a list, one item per line or separated by commas. `2x` sets a quantity.
2. Click **Compare prices**.
3. Read the cheapest shop and the totals, then the table: the quantity each item is compared on, and for every shop the product chosen, its pack price and its price per unit.
4. Open **Search candidates per item** to see the FAISS candidates with their scores and, with Mistral, each check (✓ kept or ✗ rejected, with the answer).

| Setting | Effect |
|---|---|
| Candidates per shop | how many FAISS candidates are searched (1 to 20, default 5) |
| Minimum similarity | under this score a candidate is ignored (default 0.30) |
| Mistral chooses the products | only with `LLM=mistral`: turns Mistral off to compare with plain similarity |

With a GPU, `app/app_demo.ipynb` runs everything on Google Colab: it installs the packages, builds the indexes, starts the app with Mistral and prints a link. That link only opens for the Google account running the notebook. To share the app, the optional ngrok cell opens a public link with an authtoken stored in Colab secrets. The first comparison loads Mistral into the GPU, which takes 1 to 3 minutes.

## Limitations

- Promotions are collected (leaflet offers) but not applied to the totals.
- The list is split with simple rules, not read by the LLM.
- Mistral is strict about package sizes: it rejects many equivalent products in another size (recall 0.66 on the test pairs).
- The shops were collected on different days, and no barcode is available, so products are matched on their names.
