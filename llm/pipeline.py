"""`compare(shopping_list)`: from a free-text list to one basket total per shop (issue #108).

Provisional MVP version, without the LLM:
- the list is split on commas and new lines (Mistral will interpret it: #100, #109);
- each item takes the most similar product of each shop, preferring the package
  size the item asks for (Mistral will choose among the candidates: #101, #111);
- totals are plain sums (the basket calculator with promotions comes with #6, #114).
The output format stays the same when those steps are plugged in.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

import pandas as pd

from llm.catalog import parse_size
from llm.retrieval import ProductIndex

_QUANTITY = re.compile(r"^\s*(\d+)\s*[x×]\s+|\s+[x×]\s*(\d+)\s*$", re.I)


@dataclass
class Item:
    text: str
    quantity: int = 1


def parse_list(shopping_list: str) -> list[Item]:
    """'2x lait demi-écrémé 1l, beurre doux' -> [Item('lait demi-écrémé 1l', 2), Item('beurre doux', 1)]."""
    items = []
    for part in re.split(r"[,;\n]+", shopping_list):
        part = part.strip(" -•*\t")
        if not part:
            continue
        quantity = 1
        match = _QUANTITY.search(part)
        if match:
            quantity = int(match.group(1) or match.group(2))
            part = _QUANTITY.sub("", part).strip()
        items.append(Item(part, quantity))
    return items


def pick(candidates, item_text: str):
    """Most similar candidate, preferring one with the package size the item asks for.

    'lait 1l' takes the first 1 l candidate among the top k, even if a 500 ml one
    scores slightly higher; an item without a size takes the most similar product.
    """
    if not len(candidates):
        return None
    wanted, unit = parse_size(item_text)
    if wanted:
        for _, row in candidates.iterrows():
            size, size_unit = parse_size(row["size"] or row["name"])
            if size_unit == unit and size and abs(size - wanted) <= 0.1 * wanted:
                return row
    return candidates.iloc[0]


def same_size(choices: list[dict]) -> bool | None:
    """True when the chosen products have the same package size (±10 %), False when they
    differ, None when a size is unknown. A False line makes the totals less comparable."""
    sizes = [parse_size(c["size"] or c["name"]) for c in choices]
    if len(sizes) < 2 or any(q is None for q, _ in sizes):
        return None
    (first, unit), rest = sizes[0], sizes[1:]
    return all(u == unit and abs(q - first) <= 0.1 * first for q, u in rest)


def compare(shopping_list: str, index: ProductIndex, k: int = 5, min_score: float = 0.3) -> dict:
    """Match every item in every shop, then total the items found in all shops."""
    shops = list(index.indexes)
    lines, unmatched = [], []
    for item in parse_list(shopping_list):
        line = {"item": item.text, "quantity": item.quantity, "shops": {}}
        for shop in shops:
            candidates = index.search(item.text, shop, k)
            candidates = candidates[candidates["score"] >= min_score]
            best = pick(candidates, item.text)
            if best is None:
                line["shops"][shop] = None
                continue
            line["shops"][shop] = {
                "product_id": best["product_id"], "name": best["name"], "brand": best["brand"],
                "size": best["size"], "price": float(best["price"]),
                "unit_price": None if pd.isna(best["unit_price"]) else float(best["unit_price"]),
                "unit": best["unit"], "score": round(float(best["score"]), 3), "url": best["url"],
                "line_total": round(float(best["price"]) * item.quantity, 2),
                "candidates": candidates[["name", "size", "price", "score"]].to_dict("records"),
            }
        if any(choice is None for choice in line["shops"].values()):
            unmatched.append(item.text)
        line["same_size"] = same_size([c for c in line["shops"].values() if c])
        lines.append(line)

    comparable = [line for line in lines if all(line["shops"].values())]
    totals = {shop: round(sum(line["shops"][shop]["line_total"] for line in comparable), 2) for shop in shops}
    result = {"lines": lines, "unmatched": unmatched, "compared_items": len(comparable),
              "totals": totals, "cheapest": None, "savings_eur": 0.0, "savings_pct": 0.0}
    if comparable:
        cheapest = min(totals, key=totals.get)
        dearest = max(totals.values())
        result["cheapest"] = cheapest
        result["savings_eur"] = round(dearest - totals[cheapest], 2)
        result["savings_pct"] = round(100 * result["savings_eur"] / dearest, 1) if dearest else 0.0
    return result
