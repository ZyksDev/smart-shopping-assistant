import pandas as pd

from baselines.list_search import search_cheapest_products


def sample_products():
    return pd.DataFrame({
        "nom": [
            "Lait Luxlait 1L",
            "Lait Auchan 1L",
            "Pain complet",
            "Lait bio 1L"
        ],
        "prix": [1.50, 1.20, 2.00, 1.80],
        "in_scope": [True, True, True, False]
    })


def test_selects_cheapest_product():
    results = search_cheapest_products(["lait"], sample_products())

    assert results[0]["product"] == "Lait Auchan 1L"
    assert results[0]["price"] == 1.20


def test_ignores_out_of_scope_products():
    results = search_cheapest_products(["lait"], sample_products())

    assert results[0]["product"] != "Lait bio 1L"


def test_returns_none_when_no_match():
    results = search_cheapest_products(["yaourt"], sample_products())

    assert results[0]["product"] is None
    assert results[0]["price"] is None

def test_ignores_invalid_prices():
    products = sample_products()
    products["prix"] = products["prix"].astype(object)
    products.loc[0, "prix"] = "invalid"

    results = search_cheapest_products(["lait"], products)

    assert results[0]["product"] == "Lait Auchan 1L"