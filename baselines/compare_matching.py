from baselines.product_matching import (
    match_products,
    match_products_levenshtein
)
from baselines.product_matching_tfidf import match_products_tfidf

product = "Coca Cola Zero 1.5L"

candidates = [
    "Coca-Cola Zero Sugar 1.5 L",
    "Coca Cola Original 1.5L",
    "Pepsi Max 1.5L",
    "Coca Cola Zero 500ml",
    "Orange Juice 1L"
]


rapidfuzz_results = match_products(product, candidates)
tfidf_results = match_products_tfidf(product, candidates)

levenshtein_results = match_products_levenshtein(
    product, candidates
)

print("Original product:", product)
print("\n--- RAPIDFUZZ ---")

for result in rapidfuzz_results:
    print(f"{result['product']}: {result['score']:.2f}%")


print("\n--- TF-IDF ---")

for result in tfidf_results:
    print(f"{result['product']}: {result['score']:.2f}%")

print("\n--- LEVENSHTEIN ---")

for result in levenshtein_results:
    print(f"{result['product']}: {result['score']:.2f}%")

print("\n--- TOP MATCH COMPARISON ---")

print("RapidFuzz:", rapidfuzz_results[0]["product"])
print("TF-IDF:", tfidf_results[0]["product"])
print("Levenshtein:", levenshtein_results[0]["product"])