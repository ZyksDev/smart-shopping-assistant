"""Load a frozen snapshot into one product table.

This is a provisional cleaning step for the MVP: it parses prices, unit prices
and package sizes so that the pipeline can run. Issue #4 replaces it with the
full cleaning (`data/processed/products_v1.parquet`, `in_scope`, duplicates).
"""
from __future__ import annotations

import re
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_SNAPSHOT = ROOT / "data" / "snapshots" / "2026-11-29"
SHOPS = ("auchan", "luxcaddy")

# "19.80 €/kg", "58.53 €/l", "0.99 €/pce"
_UNIT_PRICE = re.compile(r"(\d+(?:[.,]\d+)?)\s*€\s*/\s*(kg|l|pce)\b", re.I)
# "250g", "2.5kg", "75cl", "1 pce", "750 ml"
_SIZE = re.compile(r"(\d+(?:[.,]\d+)?)\s*(kg|g|l|cl|ml|pce)\b", re.I)
# unit -> (base unit, factor to the base unit)
_TO_BASE = {"kg": ("kg", 1.0), "g": ("kg", 0.001), "l": ("l", 1.0), "cl": ("l", 0.01),
            "ml": ("l", 0.001), "pce": ("pce", 1.0)}


def _number(text: str) -> float:
    return float(text.replace(",", "."))


def parse_unit_price(text: str) -> tuple[float | None, str | None]:
    """'19.80 €/kg' -> (19.8, 'kg')."""
    match = _UNIT_PRICE.search(text or "")
    if not match:
        return None, None
    return _number(match.group(1)), match.group(2).lower()


def parse_size(text: str) -> tuple[float | None, str | None]:
    """'250g' -> (0.25, 'kg'); '75cl' -> (0.75, 'l'); '1 pce' -> (1.0, 'pce')."""
    match = _SIZE.search(text or "")
    if not match:
        return None, None
    base, factor = _TO_BASE[match.group(2).lower()]
    return _number(match.group(1)) * factor, base


def load_catalog(snapshot: Path = DEFAULT_SNAPSHOT, shops: tuple[str, ...] = SHOPS) -> pd.DataFrame:
    """One row per product with numeric price, unit price and size."""
    frames = []
    for shop in shops:
        raw = pd.read_csv(Path(snapshot) / f"{shop}.csv", dtype=str).fillna("")
        raw["shop"] = shop
        frames.append(raw)
    raw = pd.concat(frames, ignore_index=True)

    catalog = pd.DataFrame({
        "product_id": raw["shop"] + "-" + raw["reference"],
        "shop": raw["shop"],
        "name": raw["nom"],
        "brand": raw["marque"],
        "size": raw["unite"],
        "price": pd.to_numeric(raw["prix"], errors="coerce"),
        "url": raw["url"],
    })
    unit_prices = raw["prix_unitaire"].map(parse_unit_price)
    catalog["unit_price"] = [value for value, _ in unit_prices]
    catalog["unit"] = [unit for _, unit in unit_prices]

    # When the shop gives no unit price, compute it from the package size.
    sizes = raw["unite"].where(raw["unite"] != "", raw["nom"]).map(parse_size)
    missing = catalog["unit_price"].isna()
    for row in catalog.index[missing]:
        quantity, unit = sizes[row]
        if quantity:
            catalog.at[row, "unit_price"] = round(catalog.at[row, "price"] / quantity, 2)
            catalog.at[row, "unit"] = unit

    return catalog.dropna(subset=["price"]).drop_duplicates("product_id").reset_index(drop=True)
