import pandas as pd
from rapidfuzz import process, fuzz

AUCHAN_PATH = "data/snapshots/2026-11-29/auchan.csv"
LUXCADDY_PATH = "data/snapshots/2026-11-29/luxcaddy.csv"

OUTPUT_PATH = "data/product_matching_pairs_to_annotate.csv"

# Load supermarket catalogues
auchan = pd.read_csv(AUCHAN_PATH)
luxcaddy = pd.read_csv(LUXCADDY_PATH)

# Keep products with a valid name
auchan = auchan.dropna(subset=["nom"]).copy()
luxcaddy = luxcaddy.dropna(subset=["nom"]).copy()

luxcaddy_names = luxcaddy["nom"].astype(str).tolist()

pairs = []

# Find similar products across the two supermarkets
for _, product in auchan.iterrows():
    query = str(product["nom"])

    matches = process.extract(
        query,
        luxcaddy_names,
        scorer=fuzz.token_sort_ratio,
        limit=3
    )

    for match_name, score, index in matches:
        if score >= 65:
            candidate = luxcaddy.iloc[index]

            pairs.append({
                "query": query,
                "query_brand": product["marque"],
                "query_unit": product["unite"],
                "candidate": match_name,
                "candidate_brand": candidate["marque"],
                "candidate_unit": candidate["unite"],
                "similarity_score": round(score, 2),
                "label": ""
            })

# Save pairs for manual annotation
result = pd.DataFrame(pairs)
result = result.drop_duplicates(subset=["query", "candidate"])

result.to_csv(OUTPUT_PATH, index=False)

print("Matching pairs generated:", len(result))
print("Saved to:", OUTPUT_PATH)
print(result.head(10).to_string(index=False))