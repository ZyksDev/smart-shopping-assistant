#!/usr/bin/env python3
"""Validate product snapshots before freezing them (issues #12 and #24).

Usage:
    python scrapers/validate_snapshot.py data/snapshots/2026-11-29/*.csv
    python scrapers/validate_snapshot.py FILE --map price=prix_ttc --map name=libelle

The script recognises the usual columns (name, price, brand, ...) from their
French or English names, then prints a Markdown report to paste into the pull
request: row count, fill rate per field, price checks and duplicates.

Exit code 1 when a required field (name or price) is missing or filled for
less than 95 % of the rows, so the script can also guard a CI job.
"""
from __future__ import annotations

import argparse
import re
import sys
import unicodedata
from pathlib import Path

import pandas as pd

# Logical field -> (exact column names, pattern searched in the column name).
# Exact names win over patterns, so "url" is preferred to "image_url".
FIELDS: dict[str, tuple[set[str], str]] = {
    "unit_price": ({"prix_unitaire", "unit_price", "prix_kg", "prix_au_kg", "prix_litre"},
                   r"(prix|price).*(unit|kg|litre)|unit.*price|prix_au"),
    "promo": ({"promo", "promotion", "promo_text", "offre"},
              r"promo|offre|offer|discount|remise|reduction"),
    "date": ({"date", "date_releve", "snapshot_date", "scraped_at", "collected_at"},
             r"date|releve|collect|snapshot|scrap|timestamp|vu_le"),
    "url": ({"url", "lien", "link", "product_url"}, r"url|lien|link"),
    "shop": ({"enseigne", "shop", "magasin", "store"},
             r"enseigne|shop|magasin|store|chain|retailer"),
    "reference": ({"reference", "ref", "sku", "id", "product_id"},
                  r"^ref|reference|sku|product_id"),
    "brand": ({"marque", "brand"}, r"marque|brand"),
    "category": ({"categorie", "category", "rayon"},
                 r"categ|rayon|famille|family|department"),
    "size": ({"unite", "unit", "contenance", "size", "package_size", "quantite"},
             r"unite|unit|contenance|taille|size|quantit|condition|poids|volume|format"),
    "price": ({"prix", "price", "prix_eur", "price_eur"}, r"prix|price"),
    "name": ({"nom", "name", "titre", "title", "libelle", "product_name"},
             r"^nom|name|titre|title|libelle|designation"),
}
# Specific fields first: "prix_unitaire" must become unit_price, not price.
MATCH_ORDER = ["unit_price", "promo", "date", "url", "shop", "reference",
               "brand", "category", "size", "price", "name"]
REPORT_ORDER = ["name", "price", "brand", "category", "size", "unit_price",
                "promo", "shop", "date", "url", "reference"]
REQUIRED = ("name", "price")
MIN_FILL = 0.95
EMPTY = {"", "nan", "none", "null", "n/a", "-"}


def normalise(column: str) -> str:
    """'Prix unitaire (€/kg)' -> 'prix_unitaire_kg'."""
    text = unicodedata.normalize("NFKD", str(column))
    text = "".join(ch for ch in text if not unicodedata.combining(ch)).lower()
    return re.sub(r"[^a-z0-9]+", "_", text).strip("_")


def map_columns(columns: list[str], overrides: dict[str, str]) -> dict[str, str]:
    """Return {field: column} for every field found in the file."""
    mapping = {field: col for field, col in overrides.items() if col in columns}
    free = [c for c in columns if c not in mapping.values()]
    for field in MATCH_ORDER:
        if field in mapping:
            continue
        exact, pattern = FIELDS[field]
        hit = next((c for c in free if normalise(c) in exact), None)
        if hit is None:
            hit = next((c for c in free if re.search(pattern, normalise(c))), None)
        if hit is not None:
            mapping[field] = hit
            free.remove(hit)
    return mapping


def filled(series: pd.Series) -> pd.Series:
    """True where the cell holds a real value."""
    return series.notna() & ~series.astype(str).str.strip().str.lower().isin(EMPTY)


def to_number(value) -> float | None:
    """'2,99 €' -> 2.99 ; '1.234,50' -> 1234.5 ; '1,234.50' -> 1234.5."""
    if pd.isna(value):
        return None
    text = re.sub(r"[\s €]|EUR", "", str(value))
    if "," in text and "." in text:
        if text.rfind(",") > text.rfind("."):
            text = text.replace(".", "").replace(",", ".")
        else:
            text = text.replace(",", "")
    else:
        text = text.replace(",", ".")
    match = re.search(r"-?\d+(?:\.\d+)?", text)
    return float(match.group()) if match else None


def read_table(path: Path) -> pd.DataFrame:
    if path.suffix.lower() == ".json":
        return pd.read_json(path)
    # sep=None lets pandas detect "," ";" or tab; utf-8-sig drops a BOM.
    return pd.read_csv(path, sep=None, engine="python", encoding="utf-8-sig", dtype=str)


def pct(part: int, total: int) -> str:
    return f"{100 * part / total:.1f} %" if total else "—"


def plural(count: int, word: str) -> str:
    return f"{count:,} {word}{'' if count == 1 else 's'}"


def validate(path: Path, overrides: dict[str, str]) -> tuple[str, bool]:
    """Return (Markdown report, passed)."""
    df = read_table(path)
    rows = len(df)
    mapping = map_columns(list(df.columns), overrides)
    problems: list[str] = []
    body = ["| Field | Column | Filled |", "|---|---|---|"]

    for field in REPORT_ORDER:
        col = mapping.get(field)
        if col is None:
            body.append(f"| {field} | — | not found |")
            if field in REQUIRED:
                problems.append(f"required field `{field}` not found")
            continue
        share = int(filled(df[col]).sum())
        body.append(f"| {field} | `{col}` | {pct(share, rows)} |")
        if field in REQUIRED and rows and share / rows < MIN_FILL:
            problems.append(f"`{field}` filled for {pct(share, rows)} of rows "
                            f"(minimum {MIN_FILL:.0%})")
    body.append("")

    if "price" in mapping:
        col = mapping["price"]
        prices = df.loc[filled(df[col]), col].map(to_number)
        numeric = prices.dropna()
        bad = int(prices.isna().sum())
        if len(numeric):
            body.append(f"- Prices: {len(numeric):,} numeric, {bad} not parseable, "
                        f"{int((numeric <= 0).sum())} ≤ 0 € · min {numeric.min():.2f} € · "
                        f"median {numeric.median():.2f} € · max {numeric.max():.2f} €")
        else:
            body.append(f"- Prices: none parseable ({bad} values)")
            problems.append("no parseable price")

    key = next((mapping[f] for f in ("url", "reference") if f in mapping), None)
    duplicates = f"- Duplicates: {plural(int(df.duplicated().sum()), 'identical row')}"
    if key:
        keyed = df[filled(df[key])]
        repeated = int(keyed.duplicated(subset=[key]).sum())
        duplicates += f" · {plural(repeated, 'repeated value')} in `{key}`"
    body.append(duplicates)

    if "shop" in mapping:
        counts = df[mapping["shop"]].value_counts().head(5)
        body.append("- Shop: " + ", ".join(f"`{v}` ({n:,})" for v, n in counts.items()))
    if "date" in mapping:
        col = mapping["date"]
        days = df.loc[filled(df[col]), col].astype(str).str[:10]  # keep YYYY-MM-DD
        if len(days):
            body.append(f"- Date: {days.min()} → {days.max()} "
                        f"({plural(days.nunique(), 'distinct day')})")

    unmapped = [c for c in df.columns if c not in mapping.values()]
    if unmapped:
        body.append("- Other columns: " + ", ".join(f"`{c}`" for c in unmapped))

    verdict = "OK" if not problems else "FAILED: " + "; ".join(problems)
    header = [f"### `{path.name}`", "",
              f"**{rows:,} rows · {len(df.columns)} columns** — verdict: {verdict}", ""]
    return "\n".join(header + body) + "\n", not problems


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Validate product snapshots and print a Markdown report.")
    parser.add_argument("files", nargs="+", type=Path, help="CSV or JSON snapshots")
    parser.add_argument("--map", action="append", default=[], metavar="FIELD=COLUMN",
                        help="force the column used for a field, e.g. price=prix_ttc")
    args = parser.parse_args(argv)

    overrides = {}
    for item in args.map:
        field, _, column = item.partition("=")
        if field not in FIELDS or not column:
            parser.error(f"--map {item!r}: expected FIELD=COLUMN, FIELD in {sorted(FIELDS)}")
        overrides[field] = column

    passed_all = True
    for path in args.files:
        if not path.is_file():
            print(f"{path}: file not found", file=sys.stderr)
            passed_all = False
            continue
        report, passed = validate(path, overrides)
        print(report)
        passed_all &= passed
    return 0 if passed_all else 1


if __name__ == "__main__":
    sys.exit(main())
