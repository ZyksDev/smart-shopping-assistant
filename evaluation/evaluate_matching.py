import pandas as pd

from sklearn.metrics import (
    accuracy_score,
    precision_score,
    recall_score,
    f1_score
)

from rapidfuzz import fuzz

from baselines.product_matching import normalize_product_name
from baselines.product_matching_tfidf import match_products_tfidf


data = pd.read_csv("data/product_matching_ground_truth.csv")


def evaluate_rapidfuzz(data, threshold=80):

    y_true = data["is_match"].tolist()
    y_pred = []

    for _, row in data.iterrows():

        query = normalize_product_name(row["query"])
        candidate = normalize_product_name(row["candidate"])

        score = fuzz.token_sort_ratio(query, candidate)

        y_pred.append(1 if score >= threshold else 0)

    return calculate_metrics(y_true, y_pred)


def evaluate_tfidf(data, threshold=45):

    y_true = data["is_match"].tolist()
    y_pred = []

    for _, row in data.iterrows():

        results = match_products_tfidf(
            row["query"],
            [row["candidate"]]
        )

        score = results[0]["score"] if results else 0

        y_pred.append(1 if score >= threshold else 0)

    return calculate_metrics(y_true, y_pred)


def calculate_metrics(y_true, y_pred):

    return {
        "Accuracy": accuracy_score(y_true, y_pred),
        "Precision": precision_score(y_true, y_pred, zero_division=0),
        "Recall": recall_score(y_true, y_pred, zero_division=0),
        "F1-score": f1_score(y_true, y_pred, zero_division=0)
    }


if __name__ == "__main__":

    rapidfuzz_metrics = evaluate_rapidfuzz(data)
    tfidf_metrics = evaluate_tfidf(data)

    results = pd.DataFrame({
        "RapidFuzz": rapidfuzz_metrics,
        "TF-IDF": tfidf_metrics
    })

    print("\nProduct Matching Evaluation")
    print("---------------------------")
    print(results.round(3))