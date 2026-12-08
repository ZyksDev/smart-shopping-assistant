from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity

from baselines.product_matching import normalize_product_name


def match_products_tfidf(product_name, candidates, limit=5):
    """
    Find similar products using TF-IDF and cosine similarity.
    """

    if not candidates:
        return []

    normalized_query = normalize_product_name(product_name)

    normalized_candidates = [
        normalize_product_name(candidate)
        for candidate in candidates
    ]

    all_products = [normalized_query] + normalized_candidates

    vectorizer = TfidfVectorizer(
        analyzer="char",
        ngram_range=(3, 5)
    )

    tfidf_matrix = vectorizer.fit_transform(all_products)

    similarities = cosine_similarity(
        tfidf_matrix[0:1],
        tfidf_matrix[1:]
    ).flatten()

    results = []

    for index, score in enumerate(similarities):
        results.append({
            "product": candidates[index],
            "score": float(score * 100)
        })

    results.sort(
        key=lambda item: item["score"],
        reverse=True
    )

    return results[:limit]


if __name__ == "__main__":

    product = "Coca Cola Zero 1.5L"

    candidates = [
        "Coca-Cola Zero Sugar 1.5 L",
        "Coca Cola Original 1.5L",
        "Pepsi Max 1.5L",
        "Coca Cola Zero 500ml",
        "Orange Juice 1L"
    ]

    results = match_products_tfidf(product, candidates)

    print("Original product:", product)
    print("\nTF-IDF Matching results:")

    for result in results:
        print(
            f"{result['product']} -> "
            f"{result['score']:.2f}%"
        )