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
SNAPSHOTS = ROOT / "data" / "snapshots"
NOT_SHOPS = {"promos", "offres"}  # files of a snapshot that are not shop catalogues


def shop_files(snapshot: Path) -> list[Path]:
    """Catalogue files of a snapshot: one CSV per shop, whatever the shops are."""
    return sorted(f for f in Path(snapshot).glob("*.csv") if f.stem not in NOT_SHOPS)


def latest_snapshot(root: Path = SNAPSHOTS) -> Path:
    """Most recent snapshot folder that contains shop catalogues (not only leaflet offers)."""
    folders = sorted((d for d in root.iterdir() if d.is_dir() and shop_files(d)), reverse=True)
    if not folders:
        raise FileNotFoundError(f"no snapshot with shop catalogues in {root}")
    return folders[0]

# "19.80 €/kg", "58.53 €/l", "0.99 €/pce"
_UNIT_PRICE = re.compile(r"(\d+(?:[.,]\d+)?)\s*€\s*/\s*(kg|l|pce)\b", re.I)
# "250g", "2.5kg", "75cl", "1 pce", "750 ml"
_SIZE = re.compile(r"(\d+(?:[.,]\d+)?)\s*(kg|g|l|cl|ml|pce)\b", re.I)
# multipacks: "6x1l", "4 x 125 g", "5x100g"
_MULTIPACK = re.compile(r"(\d+)\s*[x×]\s*(\d+(?:[.,]\d+)?)\s*(kg|g|l|cl|ml|pce)\b", re.I)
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
    """'250g' -> (0.25, 'kg'); '75cl' -> (0.75, 'l'); '1 pce' -> (1.0, 'pce'); '6x1l' -> (6.0, 'l')."""
    multipack = _MULTIPACK.search(text or "")
    if multipack:
        base, factor = _TO_BASE[multipack.group(3).lower()]
        return int(multipack.group(1)) * _number(multipack.group(2)) * factor, base
    match = _SIZE.search(text or "")
    if not match:
        return None, None
    base, factor = _TO_BASE[match.group(2).lower()]
    return _number(match.group(1)) * factor, base


def load_catalog(snapshot: Path | None = None, shops: tuple[str, ...] | None = None) -> pd.DataFrame:
    """One row per product with numeric price, unit price and size.

    By default: every shop of the most recent snapshot, so a new shop needs no code change.
    """
    snapshot = Path(snapshot) if snapshot else latest_snapshot()
    files = shop_files(snapshot)
    if shops:
        files = [f for f in files if f.stem in shops]
    frames = []
    for file in files:
        raw = pd.read_csv(file, dtype=str).fillna("")
        raw["shop"] = file.stem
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
