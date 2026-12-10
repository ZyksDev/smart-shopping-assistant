
import pandas as pd

INPUT_PATH = "data/product_matching_pairs_to_annotate.csv"
OUTPUT_PATH = "data/product_matching_annotation_sample.csv"

df = pd.read_csv(INPUT_PATH)

# Define similarity score intervals
bins = [0, 65, 70, 80, 90, 100]
labels = ["65_or_less", "65_to_70", "70_to_80", "80_to_90", "90_to_100"]

df["score_group"] = pd.cut(
    df["similarity_score"],
    bins=bins,
    labels=labels,
    include_lowest=True
)

# Select up to 30 pairs from each interval
samples = []

for group in labels:
    group_df = df[df["score_group"] == group]

    selected = group_df.sample(
        n=min(30, len(group_df)),
        random_state=42
    )

    samples.append(selected)

sample = pd.concat(samples, ignore_index=True)

# Remove auxiliary column
sample = sample.drop(columns=["score_group"])

# Save annotation sample
sample.to_csv(OUTPUT_PATH, index=False)

print("Annotation sample generated:", len(sample))
print("Saved to:", OUTPUT_PATH)

print("\nPairs per similarity interval:")
print(
    pd.cut(sample["similarity_score"], bins=bins, include_lowest=True)
    .value_counts()
    .sort_index()
)
