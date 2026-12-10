"""`compare(shopping_list)`: from a free-text list to one basket total per shop (issue #108).

- the list is split on commas and new lines (Mistral list parsing: #100, #109);
- FAISS returns the k most similar products of each shop; then either Mistral
  checks them one by one and keeps the first it accepts (`chooser`, #101, #111)
  or, without a GPU, the most similar product is taken, preferring the package
  size the item asks for;
- every item is compared on the same quantity in every shop, through the price per
  kg, litre or piece (the basket calculator with promotions comes with #6, #114).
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


def unit_price_of(choice: dict) -> tuple[float | None, str | None]:
    """Price per kg, litre or piece: the shop's own figure, else computed from the pack size."""
    if choice["unit_price"] and choice["unit"]:
        return choice["unit_price"], choice["unit"]
    size, unit = parse_size(choice["size"] or choice["name"])
    if size:
        return round(choice["price"] / size, 4), unit
    return None, None


def normalise(line: dict, item: Item) -> None:
    """Cost of the same quantity in every shop.

    The quantity is the size the item asks for ('lait 1l' -> 1 l), else the median pack
    size of the chosen products. When the shops do not share a unit (kg against piece)
    or a unit price is missing, the line falls back to pack prices and says so.
    """
    choices = {shop: c for shop, c in line["shops"].items() if c}
    prices = {shop: unit_price_of(c) for shop, c in choices.items()}
    units = {unit for _, unit in prices.values()}
    if not choices or any(p is None for p, _ in prices.values()) or len(units) != 1:
        line["basis"] = None
        for c in choices.values():
            c["line_cost"] = c["line_total"]
        return
    unit = units.pop()
    wanted, wanted_unit = parse_size(item.text)
    if wanted and wanted_unit == unit:
        basis = wanted
    else:
        sizes = sorted(q for q, u in (parse_size(c["size"] or c["name"]) for c in choices.values()) if q and u == unit)
        basis = sizes[len(sizes) // 2] if sizes else 1.0
    line["basis"] = (basis, unit)
    for shop, c in choices.items():
        c["unit_price"], c["unit"] = prices[shop]
        c["line_cost"] = round(prices[shop][0] * basis * item.quantity, 2)


def compare(shopping_list: str, index: ProductIndex, k: int = 5, min_score: float = 0.3,
            chooser=None) -> dict:
    """Match every item in every shop, then total the items found in all shops.

    `chooser`: an object with `choose(item_text, candidates) -> position or None`
    and an optional `trace` of what it checked, e.g. `llm.chooser.MistralChooser`.
    None keeps the similarity rule.
    """
    shops = list(index.indexes)
    lines, unmatched = [], []
    for item in parse_list(shopping_list):
        line = {"item": item.text, "quantity": item.quantity, "shops": {}, "checks": {}}
        for shop in shops:
            candidates = index.search(item.text, shop, k)
            candidates = candidates[candidates["score"] >= min_score]
            if chooser is not None:
                position = chooser.choose(item.text, candidates)
                best = None if position is None else candidates.iloc[position]
                line["checks"][shop] = list(getattr(chooser, "trace", []))
            else:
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
        normalise(line, item)
        lines.append(line)

    comparable = [line for line in lines if all(line["shops"].values())]
    totals = {shop: round(sum(line["shops"][shop]["line_cost"] for line in comparable), 2) for shop in shops}
    result = {"lines": lines, "unmatched": unmatched, "compared_items": len(comparable),
              "chosen_by": getattr(chooser, "name", "similarity") if chooser is not None else "similarity",
              "totals": totals, "cheapest": None, "savings_eur": 0.0, "savings_pct": 0.0}
    if comparable:
        cheapest = min(totals, key=totals.get)
        dearest = max(totals.values())
        result["cheapest"] = cheapest
        result["savings_eur"] = round(dearest - totals[cheapest], 2)
        result["savings_pct"] = round(100 * result["savings_eur"] / dearest, 1) if dearest else 0.0
    return result
