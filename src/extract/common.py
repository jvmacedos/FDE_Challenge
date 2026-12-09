"""Shared helpers: unit/quantity normalization, line building, customer lookup, column mapping."""
import csv
import re
from typing import Optional

from pydantic import ValidationError

from src import config
from src.models import Line


# ---- units and quantities -------------------------------------------------
def normalize_unit(raw) -> tuple[Optional[str], Optional[str]]:
    """Return (unit, flag). Catalog codes when known; unclear units are kept as written."""
    if raw is None or str(raw).strip().lower() in {"", "x", "×"}:  # a bare 'x' is 'RL123 x 3', not a unit
        return None, "unit_missing"
    text = str(raw).strip()
    key = re.sub(r"[.\s]", "", text).lower()
    if key in config.UNIT_MAP:
        return config.UNIT_MAP[key], None
    if text.upper() in config.CATALOG_UNITS:
        return text.upper(), None
    return text, "unit_unclear"


def parse_quantity(raw) -> tuple[Optional[float], Optional[str]]:
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        return None, "quantity_missing"
    if isinstance(raw, bool):
        return None, "quantity_unreadable"
    try:
        value = float(str(raw).strip().replace(",", "")) if isinstance(raw, str) else float(raw)
    except ValueError:
        return None, "quantity_unreadable"
    if value < 0:
        return None, "quantity_unreadable"
    return (int(value) if value.is_integer() else value), None


def build_line(idx: int, as_written, qty_raw, unit_raw, flags=(), note=None,
               quantity_vague: bool = False, match_text=None) -> Line:
    """Build one validated Line. Anything unreadable keeps as_written and is flagged, never guessed."""
    flags = list(dict.fromkeys(flags))
    if quantity_vague:
        quantity, qflag = None, "quantity_vague"
    else:
        quantity, qflag = parse_quantity(qty_raw)
    unit, uflag = normalize_unit(unit_raw)
    flags += [f for f in (qflag, uflag) if f and f not in flags]
    note = note.strip() if isinstance(note, str) and note.strip() else None
    try:
        return Line(line=idx, as_written=str(as_written).strip(), quantity=quantity, unit=unit,
                    ridgeline_part_number=None, match_method=None, confidence=None,
                    needs_review=any(f in config.REVIEW_FLAGS for f in flags),
                    flags=flags, note=note, match_text=clean(match_text))
    except (ValidationError, TypeError):
        text = str(as_written).strip() if as_written and str(as_written).strip() else "(unreadable line)"
        return Line(line=idx, as_written=text, quantity=None, unit=None, needs_review=True,
                    flags=list(dict.fromkeys(flags + ["validation_error"])), note=note)


def clean(value) -> Optional[str]:
    """Collapse whitespace; empty cells become None."""
    if value is None:
        return None
    text = re.sub(r"\s+", " ", str(value)).strip()
    return text or None


# ---- table headers --------------------------------------------------------
def map_columns(header: list) -> dict:
    """Map header cells to roles: part, desc, qty, uom, notes (the 'Line' column is ignored)."""
    cols = {}
    for i, cell in enumerate(header):
        h = (clean(cell) or "").lower()
        if h.startswith(("item", "supplier part", "part")):
            cols.setdefault("part", i)
        elif h.startswith("desc"):
            cols.setdefault("desc", i)
        elif h.startswith(("qty", "quantity")):
            cols.setdefault("qty", i)
        elif h.startswith(("uom", "unit")):
            cols.setdefault("uom", i)
        elif h.startswith("note"):
            cols.setdefault("notes", i)
    return cols


# ---- customers ------------------------------------------------------------
_SUFFIXES = {"co", "inc", "llc", "corp", "company", "ltd", "the"}


def _norm_name(name: str) -> str:
    words = [w for w in re.sub(r"[^a-z0-9 ]", " ", name.lower()).split() if w not in _SUFFIXES]
    return "".join(words)


def load_customers() -> list[dict]:
    with open(config.CUSTOMERS_CSV, newline="", encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def resolve_customer(name: Optional[str], sender_email: Optional[str] = None) -> Optional[str]:
    """customer_id from the company named in the RFQ (or the sender's domain); None if unsure."""
    customers = load_customers()
    hits = set()
    if name:
        written = _norm_name(name)
        for c in customers:
            cn = _norm_name(c["name"])
            if written and (written == cn or (min(len(written), len(cn)) >= 8 and (written in cn or cn in written))):
                hits.add(c["customer_id"])
    if not hits and sender_email and "@" in sender_email:
        domain = sender_email.split("@", 1)[1].split(".")[0].lower()
        hits = {c["customer_id"] for c in customers if _norm_name(c["name"]) == domain}
    return hits.pop() if len(hits) == 1 else None
