import pandas as pd

from sklearn.metrics import (
    accuracy_score,
    precision_score,
    recall_score,
    f1_score,
    confusion_matrix
)

from baselines.product_matching import (
    match_products,
    match_products_levenshtein
)

from baselines.product_matching_tfidf import match_products_tfidf


DATA_PATH = "data/product_matching_test.csv"

data = pd.read_csv(DATA_PATH)


def calculate_metrics(y_true, y_pred):

    return {
        "Accuracy": accuracy_score(y_true, y_pred),
        "Precision": precision_score(y_true, y_pred, zero_division=0),
        "Recall": recall_score(y_true, y_pred, zero_division=0),
        "F1-score": f1_score(y_true, y_pred, zero_division=0)
    }


def evaluate_matching(data, method, threshold):

    # Labels 1 and 2 are considered valid matches.
    y_true = (data["label"] != 0).astype(int).tolist()

    y_pred = []

    for _, row in data.iterrows():

        if method == "RapidFuzz":
            results = match_products(
                row["query"],
                [row["candidate"]]
            )

        elif method == "Levenshtein":
            results = match_products_levenshtein(
                row["query"],
                [row["candidate"]]
            )

        elif method == "TF-IDF":
            results = match_products_tfidf(
                row["query"],
                [row["candidate"]]
            )

        else:
            raise ValueError("Unknown matching method")

        score = results[0]["score"] if results else 0

        y_pred.append(1 if score >= threshold else 0)

    metrics = calculate_metrics(y_true, y_pred)

    matrix = confusion_matrix(y_true, y_pred, labels=[0, 1])

    return metrics, matrix


if __name__ == "__main__":

    # Thresholds selected using the 50 tuning pairs
    methods = {
        "RapidFuzz": 65,
        "Levenshtein": 70,
        "TF-IDF": 40
    }

    results = {}

    print("Dataset size:", len(data))
    print("Annotated labels:", data["label"].value_counts().sort_index().to_dict())

    for method, threshold in methods.items():

        metrics, matrix = evaluate_matching(
            data,
            method,
            threshold
        )

        results[method] = metrics

        print(f"\n--- {method} (Threshold: {threshold}) ---")
        print("Confusion Matrix:")
        print(matrix)

    results_df = pd.DataFrame(results)

    print("\nFinal Product Matching Evaluation")
    print("---------------------------------")
    print(results_df.round(3))

    results_df.to_csv(
        "evaluation/final_matching_results.csv"
        , index=True
    )

    print("\nResults saved to evaluation/final_matching_results.csv")