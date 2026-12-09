#!/usr/bin/env python3
"""Freeze the leaflet offers collected from Biscuit into data/snapshots/<date>/offres.csv.

Usage:
    python scrapers/freeze_offers.py --base data/raw/produits.sqlite --date 2026-12-09

The `offres` table is written as it is (one row per offer, all chains), then the
script prints what the file contains: offers per chain, how often the promotion
and description fields are filled, validity dates and the most frequent mentions.
An existing offres.csv is never overwritten. Standard library only.
"""
from __future__ import annotations

import argparse
import csv
import sqlite3
import sys
from collections import Counter
from datetime import date
from pathlib import Path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Freeze the Biscuit leaflet offers into a dated snapshot.")
    parser.add_argument("--base", required=True, type=Path, help="luxscrape SQLite database")
    parser.add_argument("--date", required=True, help="snapshot date, YYYY-MM-DD (day of the collection)")
    parser.add_argument("--root", type=Path, default=Path("data/snapshots"), help="default: data/snapshots")
    args = parser.parse_args(argv)

    try:
        date.fromisoformat(args.date)
    except ValueError:
        parser.error(f"--date {args.date!r}: expected YYYY-MM-DD")
    if not args.base.is_file():
        parser.error(f"{args.base}: file not found")

    db = sqlite3.connect(f"file:{args.base}?mode=ro", uri=True)
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='offres'").fetchone():
        parser.error("no offres table in the database: run `luxscrape.py collecter biscuit` first")
    cursor = db.execute("SELECT * FROM offres ORDER BY enseigne, catalogue, page, produit")
    header = [d[0] for d in cursor.description]
    rows = cursor.fetchall()

    target = args.root / args.date / "offres.csv"
    if target.exists():
        print(f"{target} already exists. A snapshot is never modified: use a new date.", file=sys.stderr)
        return 1
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(header)
        writer.writerows(rows)

    col = {name: i for i, name in enumerate(header)}
    def filled(name):
        return sum(1 for r in rows if r[col[name]] not in (None, "")) if name in col else 0

    print(f"{target}: {len(rows)} offers")
    print("  per chain: " + ", ".join(f"{s} {n}" for s, n in Counter(r[col['enseigne']] for r in rows).most_common()))
    for name in ("promo", "description", "prix", "prix_normal", "contenance", "prix_unitaire"):
        if name in col:
            print(f"  {name} filled: {filled(name)}/{len(rows)}")
    for name in ("debut", "fin", "vu_dernier"):
        values = sorted(str(r[col[name]])[:10] for r in rows if name in col and r[col[name]])
        if values:
            print(f"  {name}: {values[0]} → {values[-1]}")
    seen = sorted(str(r[col["vu_dernier"]])[:10] for r in rows if "vu_dernier" in col and r[col["vu_dernier"]])
    if seen and seen[-1] != args.date:
        print(f"  note: last collection day is {seen[-1]}, not {args.date}")
    if "promo" in col:
        mentions = Counter(str(r[col["promo"]]).strip() for r in rows if r[col["promo"]] not in (None, ""))
        print("  most frequent promo mentions:")
        for mention, n in mentions.most_common(12):
            print(f"    {n:5d}  {mention[:80]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
