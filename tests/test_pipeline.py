"""Tests of the MVP pipeline. They use the offline TF-IDF embedder: no model download."""
import pandas as pd
import pytest

from llm.catalog import parse_size, parse_unit_price
from llm.pipeline import compare, parse_list
from llm.retrieval import ProductIndex, TfidfEmbedder


def make_catalog():
    rows = [
        ("auchan", "A1", "Lait UHT demi écrémé 1l", "Auchan", "1l", 1.25),
        ("auchan", "A2", "Lait UHT demi écrémé 50cl", "Auchan", "50cl", 0.80),
        ("auchan", "A3", "Beurre Doux 250g", "Président", "250g", 2.59),
        ("auchan", "A4", "Spaghetti n°5 500g", "Barilla", "500g", 1.99),
        ("luxcaddy", "L1", "Lait demi-écrémé", "Luxlait", "1 l", 1.10),
        ("luxcaddy", "L2", "Beurre doux pasteurisé", "Luxlait", "250 g", 2.90),
        ("luxcaddy", "L3", "Spaghetti N°5", "Barilla", "500 g", 2.29),
        ("luxcaddy", "L4", "Café moulu", "Lavazza", "250 g", 4.50),
    ]
    catalog = pd.DataFrame(rows, columns=["shop", "reference", "name", "brand", "size", "price"])
    catalog["product_id"] = catalog["shop"] + "-" + catalog["reference"]
    catalog["url"] = ""
    catalog["unit_price"], catalog["unit"] = None, None
    return catalog


@pytest.fixture(scope="module")
def index():
    return ProductIndex.build(make_catalog(), TfidfEmbedder(dims=16))


def test_parse_unit_price():
    assert parse_unit_price("19.80 €/kg") == (19.8, "kg")
    assert parse_unit_price("0,99 €/pce") == (0.99, "pce")
    assert parse_unit_price("") == (None, None)


def test_parse_size():
    assert parse_size("250g") == (0.25, "kg")
    assert parse_size("75cl") == (0.75, "l")
    assert parse_size("1 pce") == (1.0, "pce")
    assert parse_size("bananes") == (None, None)
    assert parse_size("6x1l") == (6.0, "l")
    assert parse_size("Crème dessert 4 x 125 g") == (0.5, "kg")
    assert parse_size("5x100g")[0] == pytest.approx(0.5)


def test_parse_list():
    items = parse_list("2x lait 1l, beurre\n- spaghetti x3\n\n")
    assert [(i.text, i.quantity) for i in items] == [("lait 1l", 2), ("beurre", 1), ("spaghetti", 3)]


def test_search_returns_the_same_product_first(index):
    assert index.search("spaghetti 500g", "luxcaddy", k=2).iloc[0]["product_id"] == "luxcaddy-L3"


def test_compare_prefers_the_requested_size(index):
    result = compare("lait demi-écrémé 1l", index, k=2, min_score=0.0)
    assert result["lines"][0]["shops"]["auchan"]["product_id"] == "auchan-A1"


def test_compare_totals_and_savings(index):
    result = compare("2x spaghetti 500g\nbeurre doux 250g", index, k=1, min_score=0.0)
    assert result["totals"] == {"auchan": round(2 * 1.99 + 2.59, 2), "luxcaddy": round(2 * 2.29 + 2.90, 2)}
    assert result["cheapest"] == "auchan"
    assert result["savings_eur"] == round(7.48 - 6.57, 2)


def test_items_missing_in_a_shop_are_left_out_of_the_totals(index):
    # Auchan sells no coffee here: pick a threshold between its best coffee score and the spaghetti scores.
    spaghetti = min(index.search("spaghetti 500g", shop, k=1).iloc[0]["score"] for shop in ("auchan", "luxcaddy"))
    coffee = index.search("café moulu", "auchan", k=1).iloc[0]["score"]
    assert coffee < spaghetti
    result = compare("spaghetti 500g\ncafé moulu", index, k=1, min_score=(coffee + spaghetti) / 2)
    assert "café moulu" in result["unmatched"]
    assert result["compared_items"] == 1


def test_same_size_flags_different_packages():
    from llm.pipeline import same_size
    assert same_size([{"size": "1l", "name": ""}, {"size": "1000 ml", "name": ""}]) is True
    assert same_size([{"size": "250g", "name": ""}, {"size": "500 g", "name": ""}]) is False
    assert same_size([{"size": "", "name": "Bananes 5 doigts"}, {"size": "1000 g", "name": ""}]) is None


def test_items_are_compared_on_the_same_quantity():
    """1 l at 0.33 € must beat 8 l at 5.49 € per litre only if it is cheaper per litre."""
    rows = [("auchan", "E1", "Eau minérale 8l", "", "8l", 5.49, 0.69, "l"),
            ("aldi", "E2", "Eau minérale 1 l", "", "1 l", 0.33, 0.33, "l")]
    catalog = pd.DataFrame(rows, columns=["shop", "reference", "name", "brand", "size", "price", "unit_price", "unit"])
    catalog["product_id"], catalog["url"] = catalog["shop"] + "-" + catalog["reference"], ""
    index = ProductIndex.build(catalog, TfidfEmbedder(dims=4))
    result = compare("eau minérale 6l", index, k=1, min_score=0.0)
    assert result["lines"][0]["basis"] == (6.0, "l")
    assert result["totals"] == {"auchan": round(0.69 * 6, 2), "aldi": round(0.33 * 6, 2)}
    assert result["cheapest"] == "aldi"
