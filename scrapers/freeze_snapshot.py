#!/usr/bin/env python3
"""Freeze a luxscrape collection into data/snapshots/<date>/ (issues #2 and #19).

Usage:
    python scrapers/freeze_snapshot.py --export data/raw/produits.csv \
        --base data/raw/produits.sqlite --shops Auchan Luxcaddy --date 2026-11-29

What it writes:
    data/snapshots/<date>/<shop>.csv   one file per shop, columns of the luxscrape export
    data/snapshots/<date>/promos.csv   the promotions table of the database (all shops)

A snapshot is never modified: the script stops if the folder already exists.
It uses only the standard library.
"""
from __future__ import annotations

import argparse
import csv
import sqlite3
import sys
from collections import Counter
from datetime import date
from pathlib import Path

SHOP_COLUMNS = ("enseigne", "shop")

PROMOS_QUERY = """
SELECT p.enseigne, p.reference, p.nom, p.url,
       pr.prix_normal, pr.prix_promo, pr.mention, pr.releve_le,
       (SELECT r.prix FROM releves r
         WHERE r.produit_id = pr.produit_id
           AND substr(r.releve_le, 1, 10) = substr(pr.releve_le, 1, 10)
         ORDER BY r.releve_le DESC LIMIT 1) AS prix_releve
FROM promos pr
JOIN produits p ON p.id = pr.produit_id
ORDER BY p.enseigne, p.nom
"""
PROMOS_HEADER = ["enseigne", "reference", "nom", "url", "prix_normal", "prix_promo",
                 "mention", "releve_le", "prix_releve"]


def to_float(value) -> float | None:
    if value is None:
        return None
    try:
        return float(str(value).replace(",", ".").replace("€", "").strip())
    except ValueError:
        return None


def read_export(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    with path.open(newline="", encoding="utf-8-sig") as f:
        sample = f.read(8192)
        f.seek(0)
        try:
            dialect = csv.Sniffer().sniff(sample, delimiters=",;\t")
        except csv.Error:
            dialect = csv.excel
        reader = csv.DictReader(f, dialect=dialect)
        return list(reader.fieldnames or []), list(reader)


def write_csv(path: Path, header: list[str], rows: list) -> None:
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(header)
        writer.writerows(rows)


def export_promos(base: Path, target: Path) -> None:
    db = sqlite3.connect(f"file:{base}?mode=ro", uri=True)
    tables = {name for (name,) in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if "promos" not in tables:
        print("No promos table in the database: promos.csv not written.")
        return
    rows = db.execute(PROMOS_QUERY).fetchall()
    if not rows:
        print("The promos table is empty: promos.csv not written.")
        return
    write_csv(target, PROMOS_HEADER, rows)
    per_shop = Counter(row[0] for row in rows)
    print(f"{target}: {len(rows)} promotions ("
          + ", ".join(f"{shop} {n}" for shop, n in per_shop.most_common()) + ")")

    # Does the price of the product files already include the promotion?
    as_promo = as_normal = other = 0
    for row in rows:
        normal, promo, recorded = to_float(row[4]), to_float(row[5]), to_float(row[8])
        if recorded is None:
            continue
        if promo is not None and abs(recorded - promo) < 0.005:
            as_promo += 1
        elif normal is not None and abs(recorded - normal) < 0.005:
            as_normal += 1
        else:
            other += 1
    print(f"  price recorded in the product files = promotional price for {as_promo}, "
          f"normal price for {as_normal}, other for {other}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Freeze a luxscrape collection into a dated snapshot.")
    parser.add_argument("--export", required=True, type=Path, help="CSV written by `luxscrape.py exporter`")
    parser.add_argument("--base", type=Path, help="luxscrape SQLite database, to export the promotions")
    parser.add_argument("--shops", required=True, nargs="+", help="shops to keep, as in the enseigne column")
    parser.add_argument("--date", required=True, help="snapshot date, YYYY-MM-DD")
    parser.add_argument("--root", type=Path, default=Path("data/snapshots"), help="default: data/snapshots")
    args = parser.parse_args(argv)

    try:
        date.fromisoformat(args.date)
    except ValueError:
        parser.error(f"--date {args.date!r}: expected YYYY-MM-DD")
    for path in [args.export] + ([args.base] if args.base else []):
        if not path.is_file():
            parser.error(f"{path}: file not found")

    header, rows = read_export(args.export)
    shop_col = next((c for c in header if c.lower() in SHOP_COLUMNS), None)
    if shop_col is None:
        parser.error(f"no shop column ({' or '.join(SHOP_COLUMNS)}) in {args.export}")

    available = Counter(r[shop_col] for r in rows)
    selected: dict[str, list[dict[str, str]]] = {}
    for shop in args.shops:
        match = next((s for s in available if s.lower() == shop.lower()), None)
        if match is None:
            parser.error(f"shop {shop!r} not found; available: {dict(available)}")
        selected[match] = [r for r in rows if r[shop_col] == match]

    folder = args.root / args.date
    if folder.exists():
        print(f"{folder} already exists. A snapshot is never modified: use a new date.", file=sys.stderr)
        return 1
    folder.mkdir(parents=True)

    for shop, shop_rows in selected.items():
        target = folder / f"{shop.lower()}.csv"
        write_csv(target, header, ([r[c] for c in header] for r in shop_rows))
        print(f"{target}: {len(shop_rows)} products")
    left_out = {s: n for s, n in available.items() if s not in selected}
    if left_out:
        print("Not included: " + ", ".join(f"{s} ({n})" for s, n in left_out.items()))

    if args.base:
        export_promos(args.base, folder / "promos.csv")
    return 0


if __name__ == "__main__":
    sys.exit(main())
