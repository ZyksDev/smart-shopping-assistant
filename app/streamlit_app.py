"""Streamlit front end (issues #126 to #133). Run from the repository root:

    streamlit run app/streamlit_app.py

The first start builds the FAISS indexes (a few minutes); later starts reuse them.
Set EMBEDDER=tfidf to run without downloading the embedding model.
"""
import sys
from pathlib import Path

import pandas as pd
import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from llm.catalog import load_catalog  # noqa: E402
from llm.pipeline import compare  # noqa: E402
from llm.retrieval import ProductIndex, default_embedder  # noqa: E402

EXAMPLE = "lait demi-écrémé 1l\nbeurre doux 250g\n2x spaghetti 500g\ncafé moulu\nbananes"

st.set_page_config(page_title="Smart Shopping Assistant", page_icon="🛒", layout="wide")


@st.cache_resource(show_spinner="Loading the catalogue and the search indexes…")
def get_index() -> ProductIndex:
    return ProductIndex.load_or_build(load_catalog(), default_embedder())


st.title("Smart Shopping Assistant")
st.caption("Compare a shopping list across Luxembourg shops · snapshot of 29 Nov 2026 (Auchan, Luxcaddy)")

with st.sidebar:
    st.header("Settings")
    k = st.slider("Candidates per shop", 1, 20, 5)
    min_score = st.slider("Minimum similarity", 0.0, 1.0, 0.3, 0.05,
                          help="Below this score an item counts as not found in that shop.")
    st.info("Provisional pipeline: the list is split on commas and lines, and each item takes "
            "the most similar product, preferring the size you ask for. The Mistral steps will "
            "replace both.")

shopping_list = st.text_area("Shopping list", EXAMPLE, height=160,
                             help="One item per line or separated by commas. '2x' sets a quantity.")

if st.button("Compare prices", type="primary") and shopping_list.strip():
    index = get_index()
    result = compare(shopping_list, index, k=k, min_score=min_score)
    shops = list(result["totals"])

    if result["cheapest"]:
        st.success(f"Cheapest: **{result['cheapest'].capitalize()}** · saves "
                   f"{result['savings_eur']:.2f} € ({result['savings_pct']:.1f} %) on "
                   f"{result['compared_items']} items found in every shop")
    else:
        st.warning("No item was found in every shop: nothing to compare.")

    for column, shop in zip(st.columns(len(shops)), shops):
        delta = result["totals"][shop] - min(result["totals"].values())
        column.metric(shop.capitalize(), f"{result['totals'][shop]:.2f} €",
                      delta=f"+{delta:.2f} €" if delta else "cheapest", delta_color="inverse")

    rows = []
    for line in result["lines"]:
        row = {"Item": line["item"], "Qty": line["quantity"]}
        for shop in shops:
            choice = line["shops"][shop]
            row[f"{shop.capitalize()} product"] = f"{choice['name']} {choice['size']}".strip() if choice else "—"
            row[f"{shop.capitalize()} €"] = choice["line_total"] if choice else None
        rows.append(row)
    st.subheader("Selected products")
    st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")

    if result["unmatched"]:
        st.warning("Not found in every shop (left out of the totals): " + ", ".join(result["unmatched"]))

    with st.expander("Search candidates per item"):
        for line in result["lines"]:
            st.markdown(f"**{line['item']}**")
            for column, shop in zip(st.columns(len(shops)), shops):
                choice = line["shops"][shop]
                column.caption(shop.capitalize())
                if choice:
                    column.dataframe(pd.DataFrame(choice["candidates"]), hide_index=True)
                else:
                    column.write("no candidate above the threshold")
