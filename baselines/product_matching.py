import re
import unicodedata
from rapidfuzz import fuzz, process


def normalize_product_name(name):
    """Normalize a product name before comparison."""

    if not isinstance(name, str):
        return ""

    name = name.lower()

    # Remove accents
    name = unicodedata.normalize("NFKD", name)
    name = "".join(
        char for char in name
        if not unicodedata.combining(char)
    )

    # Remove punctuation
    name = re.sub(r"[^a-z0-9\s]", " ", name)

    # Remove extra spaces
    name = re.sub(r"\s+", " ", name).strip()

    return name


def match_products(product_name, candidates, limit=5):
    """Find similar products using RapidFuzz."""

    normalized_name = normalize_product_name(product_name)

    normalized_candidates = [
        normalize_product_name(candidate)
        for candidate in candidates
    ]

    results = process.extract(
        normalized_name,
        normalized_candidates,
        scorer=fuzz.token_sort_ratio,
        limit=limit
    )

    matches = []

    for normalized_candidate, score, index in results:
        matches.append({
            "product": candidates[index],
            "score": score
        })

    return matches

def match_products_levenshtein(product_name, candidates, limit=5):
    """Find similar products using Levenshtein similarity."""

    normalized_name = normalize_product_name(product_name)

    normalized_candidates = [
        normalize_product_name(candidate)
        for candidate in candidates
    ]

    results = process.extract(
        normalized_name,
        normalized_candidates,
        scorer=fuzz.ratio,
        limit=limit
    )

    matches = []

    for normalized_candidate, score, index in results:
        matches.append({
            "product": candidates[index],
            "score": score
        })

    return matches

if __name__ == "__main__":

    product = "Coca Cola Zero 1.5L"

    candidates = [
        "Coca-Cola Zero Sugar 1.5 L",
        "Coca Cola Original 1.5L",
        "Pepsi Max 1.5L",
        "Coca Cola Zero 500ml",
        "Orange Juice 1L"
    ]

    results = match_products(product, candidates)

    print("Original product:", product)
    print("\nMatching results:")

    for result in results:
        print(
            f"{result['product']} -> "
            f"{result['score']:.2f}%"
        )