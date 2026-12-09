# Annotation Guidelines

## 1. Objective

The objective of these guidelines is to ensure that all group members apply consistent rules when annotating product pairs and promotion texts.

## 2. Product Matching Labels

Each product pair must receive one of three labels:

| Label | Category | Definition |
|---|---|---|
| 0 | Not Equivalent | Different products or incompatible variants. |
| 1 | Same Product | Same brand, product variant and size. |
| 2 | Equivalent Product | Same product type and essential characteristics, but different brand and/or similar package size. |

### Label 0 — Not Equivalent

Assign label `0` when products are different or have incompatible variants.

Examples:
- Coca-Cola Original vs Coca-Cola Zero.
- Orange juice vs apple juice.
- Regular butter vs margarine.
- Whole milk vs skimmed milk.

Products from the same broad category are not automatically equivalent.

### Label 1 — Same Product

Assign label `1` when both entries refer to the same product, with the same brand, variant and size.

Minor differences in spelling, accents, punctuation or formatting do not change the classification.

Examples:
- Coca-Cola Zero 1.5L vs Coca Cola Zero 1.5 L.
- Galbani Mascarpone 500g vs Galbani Mascarpone 500gr.

A 1 L package is not the same product as a 6 × 1 L package.

### Label 2 — Equivalent Product

Assign label `2` when both products have the same essential characteristics but differ in brand and/or package size.

Examples:
- Twinings Earl Grey Tea vs Teekanne Earl Grey Tea.
- Store-brand grated cheese 200g vs branded grated cheese 200g.
- Sunflower Seeds 250g vs Sunflower Seeds 500g.

Different brands or sizes do not automatically mean different products. However, the products must retain the same essential characteristics.

## 3. Promotion Annotation Rules

Promotion texts must be classified using the following JSON formats:

| Promotion text | JSON output |
|---|---|
| `2+1 gratuit` | `{"type": "buy_n_get_m", "buy": 2, "free": 1}` |
| `-30%` | `{"type": "percent_off", "percent": 30}` |
| `-30% sur le 2e` | `{"type": "percent_off_nth", "nth": 2, "percent": 30}` |
| `3 pour 5€` | `{"type": "bundle_price", "quantity": 3, "price": 5.00}` |
| Text without a supported price rule | `{"type": "none"}` |

Extract the promotion type and all relevant numerical values. Use the exact JSON field names shown above.

## 4. Unsure Cases

- Do not guess when product information is insufficient.
- Do not assume products are identical based only on similar names.
- If a product pair or promotion text is unclear, mark it as `unsure` for manual review.
- Uncertain cases will be discussed and resolved together by the group.