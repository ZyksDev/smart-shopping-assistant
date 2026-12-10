"""Streamlit front end (issues #126 to #133). Run from the repository root:

    streamlit run app/streamlit_app.py

The first start builds the FAISS indexes (a few minutes); later starts reuse them.
Set EMBEDDER=tfidf to run without downloading the embedding model.
Set LLM=mistral to let Mistral choose the products (needs a GPU: see app/app_demo.ipynb).
"""
import os
import sys
from pathlib import Path

import pandas as pd
import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from llm.catalog import latest_snapshot, load_catalog, shop_files  # noqa: E402
from llm.pipeline import compare  # noqa: E402
from llm.retrieval import ProductIndex, default_embedder  # noqa: E402

EXAMPLE = "lait demi-écrémé 1l\nbeurre doux 250g\n2x spaghetti 500g\ncafé moulu\nbananes"

st.set_page_config(page_title="Smart Shopping Assistant", page_icon="🛒", layout="wide")


@st.cache_resource(show_spinner="Loading the catalogue and the search indexes…")
def get_index() -> ProductIndex:
    return ProductIndex.load_or_build(load_catalog(), default_embedder())


USE_LLM = os.environ.get("LLM", "").lower() == "mistral"


@st.cache_resource(show_spinner="Loading Mistral 7B (4-bit)…")
def get_chooser():
    from llm.chooser import MistralChooser
    return MistralChooser()


st.title("Smart Shopping Assistant")
SNAPSHOT = latest_snapshot()
st.caption(f"Compare a shopping list across Luxembourg shops · snapshot {SNAPSHOT.name} ("
           + ", ".join(f.stem.capitalize() for f in shop_files(SNAPSHOT)) + ")")

with st.sidebar:
    st.header("Settings")
    k = st.slider("Candidates per shop", 1, 20, 5)
    min_score = st.slider("Minimum similarity", 0.0, 1.0, 0.3, 0.05,
                          help="Below this score an item counts as not found in that shop.")
    if USE_LLM:
        use_llm = st.toggle("Mistral chooses the products", value=True,
                            help="Off: the most similar product is taken, as without a GPU.")
        st.info("FAISS finds the candidates of each shop. Mistral 7B (4-bit) then checks them one by "
                "one (up to 3) with the few-shot prompt of our evaluation, and keeps the first it "
                "accepts; if it rejects them all, the item counts as not found. Prices are compared "
                "per kg, litre or piece.")
    else:
        use_llm = False
        st.info("Without a GPU: FAISS finds the candidates of each shop and the most similar one is "
                "taken, preferring the size you ask for. Run with LLM=mistral on a GPU to let "
                "Mistral choose.")

shopping_list = st.text_area("Shopping list", EXAMPLE, height=160,
                             help="One item per line or separated by commas. '2x' sets a quantity.")

if st.button("Compare prices", type="primary") and shopping_list.strip():
    index = get_index()
    chooser = get_chooser() if use_llm else None
    with st.spinner("Mistral is checking the candidates (about 3 s per product)…" if chooser else "Searching…"):
        result = compare(shopping_list, index, k=k, min_score=min_score, chooser=chooser)
    st.caption(f"Products chosen by: **{result['chosen_by']}**")
    shops = list(result["totals"])

    if result["cheapest"]:
        st.success(f"Cheapest: **{result['cheapest'].capitalize()}** · saves "
                   f"{result['savings_eur']:.2f} € ({result['savings_pct']:.1f} %) on "
                   f"{result['compared_items']} items found in every shop")
        for column, shop in zip(st.columns(len(shops)), shops):
            delta = round(result["totals"][shop] - result["totals"][result["cheapest"]], 2)
            label = f"{shop.capitalize()} ✓ cheapest" if shop == result["cheapest"] else shop.capitalize()
            column.metric(label, f"{result['totals'][shop]:.2f} €",
                          delta=f"+{delta:.2f} €" if delta else None, delta_color="inverse")
    else:
        st.warning("No item was found in every shop: nothing to compare. "
                   "Try a lower minimum similarity in the sidebar.")

    def label(choice: dict) -> str:
        """Product name, plus the size when the name does not already contain it."""
        name, size = choice["name"], choice["size"]
        if size and size.replace(" ", "").lower() not in name.replace(" ", "").lower():
            return f"{name} {size}"
        return name

    def basis(line: dict) -> str:
        """Quantity the item is compared on, e.g. '1 l', '250 g', '2 pce'."""
        if not line["basis"]:
            return "pack price ⚠"
        quantity, unit = line["basis"]
        quantity *= line["quantity"]
        if unit == "kg" and quantity < 1:
            return f"{quantity * 1000:g} g"
        if unit == "l" and quantity < 1:
            return f"{quantity * 100:g} cl"
        return f"{quantity:g} {unit}"

    def pack(choice: dict) -> str:
        """'Eau minérale 1 l · 0.33 € (0.33 €/l)'."""
        text = f"{label(choice)} · {choice['price']:.2f} €"
        if choice.get("unit_price") and choice.get("unit"):
            text += f" ({choice['unit_price']:.2f} €/{choice['unit']})"
        return text

    rows = []
    for line in result["lines"]:
        row = {"Item": line["item"], "Compared on": basis(line)}
        for shop in shops:
            choice = line["shops"][shop]
            rejected = bool(line.get("checks", {}).get(shop))
            row[f"{shop.capitalize()} product"] = pack(choice) if choice else ("✗ no match (Mistral)" if rejected else "—")
            row[f"{shop.capitalize()} €"] = choice["line_cost"] if choice else float("nan")
        rows.append(row)
    st.subheader("Selected products")
    euro = {f"{s.capitalize()} €": st.column_config.NumberColumn(format="%.2f €") for s in shops}
    st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch", column_config=euro)
    st.caption("Every item is compared on the same quantity in every shop: the size you ask for, otherwise "
               "the median pack size, priced with each shop's price per kg, litre or piece. "
               "'pack price ⚠' means the shops do not share a unit, so their pack prices are compared as they are.")

    if result["unmatched"]:
        st.warning("Not found in every shop (left out of the totals): " + ", ".join(result["unmatched"]))

    with st.expander("Search candidates per item"):
        for line in result["lines"]:
            st.markdown(f"**{line['item']}**")
            for column, shop in zip(st.columns(len(shops)), shops):
                choice = line["shops"][shop]
                column.caption(shop.capitalize())
                for check in line.get("checks", {}).get(shop, []):
                    mark = "✓ kept" if check["kept"] else "✗ rejected"
                    column.write(f"Mistral {mark} ({check['answer']}): {check['product']}")
                if choice:
                    column.dataframe(pd.DataFrame(choice["candidates"]), hide_index=True)
                else:
                    column.write("no candidate above the threshold")
