import pandas as pd

from sklearn.metrics import (
    accuracy_score,
    precision_score,
    recall_score,
    f1_score
)

from baselines.product_matching import (
    match_products,
    match_products_levenshtein
)

from baselines.product_matching_tfidf import match_products_tfidf


DATA_PATH = "data/product_matching_tuning.csv"

data = pd.read_csv(DATA_PATH)


def get_similarity(query, candidate, method):

    if method == "RapidFuzz":
        results = match_products(query, [candidate])

    elif method == "Levenshtein":
        results = match_products_levenshtein(query, [candidate])

    elif method == "TF-IDF":
        results = match_products_tfidf(query, [candidate])

    else:
        raise ValueError("Unknown method")

    return results[0]["score"] if results else 0


def evaluate_threshold(scores, y_true, threshold):

    y_pred = [
        1 if score >= threshold else 0
        for score in scores
    ]

    return {
        "Threshold": threshold,
        "Accuracy": accuracy_score(y_true, y_pred),
        "Precision": precision_score(y_true, y_pred, zero_division=0),
        "Recall": recall_score(y_true, y_pred, zero_division=0),
        "F1-score": f1_score(y_true, y_pred, zero_division=0)
    }


if __name__ == "__main__":

    methods = {
        "RapidFuzz": range(50, 101, 5),
        "Levenshtein": range(50, 101, 5),
        "TF-IDF": range(20, 81, 5)
    }

    # Labels 1 and 2 are valid matches
    y_true = (data["label"] != 0).astype(int).tolist()

    all_results = []

    for method, thresholds in methods.items():

        scores = [
            get_similarity(row["query"], row["candidate"], method)
            for _, row in data.iterrows()
        ]

        results = [
            evaluate_threshold(scores, y_true, threshold)
            for threshold in thresholds
        ]

        results_df = pd.DataFrame(results)
        results_df["Method"] = method

        all_results.append(results_df)

        print(f"\n--- {method} ---")
        print(results_df.round(3).to_string(index=False))

        best = results_df.loc[results_df["F1-score"].idxmax()]

        print("\nBest threshold by F1-score:")
        print(best.to_string())

    final_results = pd.concat(all_results, ignore_index=True)

    final_results.to_csv(
        "evaluation/threshold_results.csv",
        index=False
    )

    print("\nResults saved to evaluation/threshold_results.csv")