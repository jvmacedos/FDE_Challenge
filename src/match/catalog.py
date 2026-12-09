"""Catalog loaders for matching. list_price is dropped on load so it can never reach an output."""
import csv

from src import config


def load_products() -> list[dict]:
    with open(config.PRODUCTS_CSV, newline="", encoding="utf-8-sig") as f:
        return [{k: v for k, v in row.items() if k != "list_price"} for row in csv.DictReader(f)]


def load_cross_reference() -> list[dict]:
    with open(config.CROSS_REF_CSV, newline="", encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))
