# Demo

```bash
pip install -r requirements.txt
python -m llm.retrieval            # builds the FAISS indexes once (a few minutes on a CPU)
streamlit run app/streamlit_app.py
```

Without downloading the embedding model (quick try, lower quality):

```bash
EMBEDDER=tfidf streamlit run app/streamlit_app.py
```

## With Mistral (GPU)

Open `app/app_demo.ipynb` in Google Colab with a T4 GPU and run all cells: it builds the indexes, starts the app with `LLM=mistral` and prints a public link. Mistral then chooses the product among the FAISS candidates (`llm/chooser.py`); a sidebar switch turns it off for comparison.

## Pipeline

| Step | Now (MVP) | Next |
|---|---|---|
| Read the list | Split on commas and lines; `2x` sets a quantity (`llm/pipeline.py`) | Mistral returns item, quantity, unit (#100, #109) |
| Find candidates | FAISS top-k per shop on brand + name + size (`llm/retrieval.py`) | Same, with `in_scope` filtering (#97) |
| Choose the product | With a GPU: Mistral chooses among the candidates or answers "none" (`llm/chooser.py`). Without: most similar candidate, preferring the requested size | Few-shot prompt, combination with TF-IDF |
| Total | Same quantity in every shop through unit prices, items found in every shop only | Basket calculator with promotions (#6, #114) |

`compare(shopping_list, index)` keeps the same output when a step is replaced, so the front end does not change.
