
import pandas as pd

from baselines.product_matching import normalize_product_name


def search_cheapest_products(
    shopping_list: list[str],
    products: pd.DataFrame
) -> list[dict]:

    required_columns = {"nom", "prix", "in_scope"}
    missing_columns = required_columns - set(products.columns)

    if missing_columns:
        raise ValueError(
            f"Missing required columns: {missing_columns}"
        )

    # Keep only products within the project scope
    scoped_products = products[
        products["in_scope"].astype(str).str.lower().isin(
            ["true", "1", "yes"]
        )
    ].copy()

    # Convert prices to numeric values
    scoped_products["prix"] = pd.to_numeric(
        scoped_products["prix"].astype(str).str.replace(",", ".", regex=False),
        errors="coerce"
    )

    results = []

    for item in shopping_list:
        normalized_item = normalize_product_name(item)

        matches = scoped_products[
            scoped_products["nom"].apply(
                lambda name: normalized_item in normalize_product_name(name)
                if pd.notna(name) else False
            )
        ]

        matches = matches.dropna(subset=["prix"])

        if matches.empty:
            results.append({
                "query": item,
                "product": None,
                "price": None
            })
            continue

        cheapest = matches.loc[matches["prix"].idxmin()]

        results.append({
            "query": item,
            "product": cheapest["nom"],
            "price": float(cheapest["prix"])
        })

    return results
