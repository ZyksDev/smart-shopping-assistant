from baselines.product_matching import (
    normalize_product_name,
    match_products,
    match_products_levenshtein
)

def test_normalize_product_name():
    assert normalize_product_name(
        "Coca-Cola ZERO 1.5L"
    ) == "coca cola zero 1 5l"


def test_normalize_accents():
    assert normalize_product_name(
        "Crème Brûlée"
    ) == "creme brulee"


def test_match_products_returns_results():
    candidates = [
        "Coca Cola Zero 1.5L",
        "Pepsi Max 1.5L"
    ]

    results = match_products(
        "Coca Cola Zero 1.5L",
        candidates
    )

    assert len(results) == 2
    assert results[0]["product"] == "Coca Cola Zero 1.5L"


def test_match_products_empty_candidates():
    results = match_products(
        "Coca Cola Zero 1.5L",
        []
    )

    assert results == []

def test_match_products_levenshtein():
    candidates = [
        "Coca Cola Zero 1.5L",
        "Pepsi Max 1.5L"
    ]

    results = match_products_levenshtein(
        "Coca Cola Zero 1.5L",
        candidates
    )

    assert len(results) == 2
    assert results[0]["product"] == "Coca Cola Zero 1.5L"
    assert results[0]["score"] == 100