import pandas as pd
from sklearn.model_selection import train_test_split

DATA_PATH = "data/product_matching_annotation_sample.csv"

data = pd.read_csv(DATA_PATH)

# Split: 50 pairs for threshold tuning, 100 for final testing
tuning_data, test_data = train_test_split(
    data,
    train_size=50,
    random_state=10,
    stratify=data["label"]
)

tuning_data.to_csv(
    "data/product_matching_tuning.csv",
    index=False
)

test_data.to_csv(
    "data/product_matching_test.csv",
    index=False
)

print("Data split completed.")
print(f"Tuning samples: {len(tuning_data)}")
print(f"Test samples: {len(test_data)}")

print("\nTuning label distribution:")
print(tuning_data["label"].value_counts().sort_index())

print("\nTest label distribution:")
print(test_data["label"].value_counts().sort_index())