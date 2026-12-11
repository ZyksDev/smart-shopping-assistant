# Smart Shopping Assistant

Compares the price of a shopping list across Luxembourg supermarkets. You type a list such as `lait 1l, bananes, café moulu 250g`. For each item, the app finds the matching product in every shop and compares them at the same quantity through unit prices. It then tells you which shop gives the cheapest basket.

Big Data course project, Université du Luxembourg, group 4.

## How it works

```text
shopping list ─► parse items ─► FAISS search per shop ─► Mistral checks the candidates ─► unit-price comparison ─► cheapest shop
```

| Step | What happens | Code |
|---|---|---|
| Read the list | Split on commas and lines; `2x` sets a quantity, `1l` or `250g` a requested size | `llm/pipeline.py` |
| Find candidates | Multilingual sentence embeddings (`paraphrase-multilingual-MiniLM-L12-v2`), one FAISS index per shop, top-k on brand + name + size | `llm/retrieval.py` |
| Choose the product | With a GPU, Mistral 7B Instruct (4-bit) checks up to 3 candidates one by one, requested size first, using the few-shot prompt of our evaluation. It keeps the first one it accepts, otherwise "no match". Without a GPU, the most similar candidate wins, preferring the requested size | `llm/chooser.py` |
| Compare | Every shop is compared on the same quantity through unit prices (€/kg, €/l, €/piece). The basket only counts items found in every shop | `llm/pipeline.py` |
| Display | Streamlit table per item and per shop, totals, savings, and Mistral's kept and rejected candidates | `app/streamlit_app.py` |

Step by step, with the settings and the output of each step: [docs/how_the_app_works.md](docs/how_the_app_works.md).

## Run it

Python 3.11 or newer.

```bash
git clone https://github.com/ZyksDev/smart-shopping-assistant.git
cd smart-shopping-assistant
pip install -r requirements.txt
python -m llm.retrieval              # builds the FAISS indexes once, a few minutes on a CPU
streamlit run app/streamlit_app.py
```

For a quick try without downloading the embedding model (lower quality), use a TF-IDF stand-in:

```bash
EMBEDDER=tfidf streamlit run app/streamlit_app.py
```

### With Mistral (Google Colab, T4 GPU)

1. Open `app/app_demo.ipynb` in Colab and choose a T4 GPU runtime.
2. Run all cells. The notebook installs the dependencies, builds the indexes and starts the app with `LLM=mistral`, then prints a link that only works for your Google account.
3. Optional, to share it: add an ngrok authtoken as the Colab secret `NGROK_TOKEN` and run the ngrok cell. It prints a public link that stays valid while the session runs.

In the sidebar, the switch "Mistral chooses the products" turns the LLM off and on, for comparison.

Do not use Colab's "Save in GitHub": it commits the notebook with its outputs. Change the code with git instead.

## Data

All data comes from public product pages and leaflets. It contains no personal data. Details and column descriptions are in [`data/README.md`](data/README.md).

| Snapshot | Content |
|---|---|
| `data/snapshots/2026-12-10` (used by the app) | Auchan 12,146 products, Luxcaddy 6,946, Aldi 2,196 |
| `data/snapshots/2026-11-29` | Auchan and Luxcaddy, plus 168 Aldi price reductions |
| `data/snapshots/2026-12-09` | 3,149 leaflet offers from Cactus, Delhaize, Aldi, Lidl, Colruyt and Munhowen Drinx |

Snapshots are frozen: a new collection goes into a new dated folder. The scrapers and the commands to create one are in [`scrapers/README.md`](scrapers/README.md).

## Evaluation

Product matching was evaluated on 100 hand-labelled product pairs (`data/product_matching_test.csv`, guidelines in [`docs/annotation_guidelines.md`](docs/annotation_guidelines.md)). Thresholds and few-shot examples come from 50 separate tuning pairs. "Same product" and "equivalent product" both count as a match.

| Method | Accuracy | Precision | Recall | F1 |
|---|---|---|---|---|
| RapidFuzz (threshold 65) | 0.71 | 0.681 | 1.000 | 0.810 |
| Levenshtein (70) | 0.79 | 0.789 | 0.903 | 0.842 |
| TF-IDF (40) | **0.83** | 0.857 | 0.871 | **0.864** |
| Mistral 7B 4-bit, zero-shot | 0.73 | 0.889 | 0.645 | 0.748 |
| Mistral 7B 4-bit, few-shot | 0.76 | **0.932** | 0.661 | 0.774 |

Mistral is the most precise: when it accepts a pair, it is almost always right, which is why the app uses it to reject wrong candidates. It misses many "equivalent" pairs whose package sizes differ a lot, so its recall is lower than the classical baselines. Mistral few-shot takes about 2.5 s per pair on a T4.

Reproduce:

```bash
python -m evaluation.evaluate_matching       # classical baselines → evaluation/final_matching_results.csv
python -m evaluation.evaluate_promotions     # regex promotion parser
```

The Mistral runs are in `evaluation/llm_matching_eval.ipynb` (Colab, T4). Its outputs are `final_matching_results_with_llm.csv`, `llm_matching_details.csv` and `llm_matching_outputs.jsonl`.

## Tests

```bash
python -m pytest -q
```

## Repository layout

```text
app/          Streamlit app and the Colab demo notebook
llm/          catalogue loading, FAISS retrieval, comparison pipeline, Mistral chooser
baselines/    classical matching (RapidFuzz, Levenshtein, TF-IDF), keyword search, regex promotion parser
evaluation/   evaluation scripts, notebooks and result files
scrapers/     luxscrape collector and snapshot tools
data/         frozen snapshots and annotated test sets (data/raw/ is local only)
docs/         how the app works, annotation guidelines
tests/        unit tests
```

## Limitations

- Only Auchan, Luxcaddy and Aldi have full catalogues. Delhaize and Cactus publish no online catalogue with prices, so they only appear through leaflet offers.
- The shops were collected on different days (12–13 and 29 Nov 2026), and Luxcaddy two days after Black Friday. Part of a price difference can come from timing.
- Promotions are not applied to basket totals. Aldi prices already include its price reductions, and the leaflet offers belong to other chains.
- The shopping list is read with simple rules, not by the LLM.
- Only the 4-bit model was evaluated. The 8-bit and 16-bit comparison was not run.
- The promotion parser was evaluated on 7 examples only.
- No barcodes are available, so products are matched on their names.

## Team

- Gabriel
- Manuel
- Miguel

Developed for academic purposes.
