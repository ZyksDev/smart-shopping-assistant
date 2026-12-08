import pandas as pd

from sklearn.metrics import accuracy_score

from baselines.promotion_parser import parse_promotion


def evaluate_promotions():

    data = pd.read_csv(
        "data/promotion_ground_truth.csv"
    ).astype(object).fillna("")
    
    y_true = []
    y_pred = []

    for _, row in data.iterrows():

        result = parse_promotion(row["promotion"])

        y_true.append(row["expected_type"])
        y_pred.append(result["type"])

    accuracy = accuracy_score(y_true, y_pred)

    print("\nPromotion Parser Evaluation")
    print("---------------------------")
    print(f"Total promotions: {len(data)}")
    print(f"Correct predictions: {sum(a == b for a, b in zip(y_true, y_pred))}")
    print(f"Accuracy: {accuracy:.3f}")


if __name__ == "__main__":
    evaluate_promotions()