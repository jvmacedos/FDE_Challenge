"""Text PDFs with a table: plain code (pdfplumber). Falls back to the LLM path if no table is found."""
from pathlib import Path

import pdfplumber

from src.extract.common import build_line, clean, map_columns, resolve_customer
from src.extract.text import extract_text_rfq
from src.models import RfqOutput


def extract_pdf(path: Path, rfq_id: str) -> RfqOutput:
    with pdfplumber.open(path) as pdf:
        text_lines = [ln for page in pdf.pages for ln in (page.extract_text() or "").splitlines() if ln.strip()]
        tables = [t for page in pdf.pages for t in page.extract_tables()]

    table = next((t for t in tables if t and "qty" in " ".join(clean(c) or "" for c in t[0]).lower()), None)
    if table is None:
        return extract_text_rfq(rfq_id, "\n".join(text_lines))

    cols = map_columns(table[0])
    lines = []
    for row in table[1:]:
        cells = {role: clean(row[i]) if i < len(row) else None for role, i in cols.items()}
        if not any(cells.values()):
            continue
        written = " ".join(c for c in (cells.get("part"), cells.get("desc"), cells.get("qty"), cells.get("uom")) if c)
        lines.append(build_line(len(lines) + 1, written, cells.get("qty"), cells.get("uom"),
                                note=cells.get("notes")))

    # Non-item text below the table (ship-to / terms), joined because the PDF wraps it.
    start = next((i for i, ln in enumerate(text_lines) if ln.lower().startswith("ship to")), None)
    non_items = [clean(" ".join(text_lines[start:]))] if start is not None else []

    name = clean(text_lines[0]) if text_lines else None  # letterhead
    return RfqOutput(rfq_id=rfq_id, customer_id=resolve_customer(name), customer_name=name,
                     non_item_rows=non_items, lines=lines)
