"""Excel RFQs: plain code (openpyxl). Relative lines are resolved by a small Bedrock call."""
import re
from pathlib import Path

import openpyxl

from src.extract.common import build_line, clean, map_columns, resolve_customer
from src.extract.relative import resolve_relative
from src.models import RfqOutput

_RELATIVE = re.compile(r"\bsame as\b|\bas above\b|\bsame but\b", re.I)


def extract_excel(path: Path, rfq_id: str) -> RfqOutput:
    wb = openpyxl.load_workbook(path, data_only=True)
    ws = wb["RFQ"] if "RFQ" in wb.sheetnames else wb.worksheets[0]
    rows = [[c.value for c in r] for r in ws.iter_rows()]

    header_idx = next((i for i, r in enumerate(rows)
                       if {"qty", "desc"} <= set(map_columns(r))), None)
    if header_idx is None:
        raise ValueError("header row (Item #, Desc., Qty, UOM) not found")
    cols = map_columns(rows[header_idx])

    title = next((clean(c) for r in rows[:header_idx] for c in r if clean(c)), None)
    name = re.sub(r"\s*[-–—]\s*request for quotation.*$", "", title or "", flags=re.I).strip() or None

    lines, non_items, resolved_desc = [], [], {}
    for row in rows[header_idx + 1:]:
        cell = {role: clean(row[i]) if i < len(row) else None for role, i in cols.items()}
        raw_qty = row[cols["qty"]] if "qty" in cols and cols["qty"] < len(row) else None
        if not any(cell.values()):
            continue
        if not cell.get("part") and raw_qty is None and not cell.get("uom"):
            non_items.append(" ".join(v for v in (cell.get("desc"), cell.get("notes")) if v))
            continue

        idx = len(lines) + 1
        flags, note, match_text = [], cell.get("notes"), None
        desc = cell.get("desc")
        if not cell.get("part") and desc and _RELATIVE.search(desc):
            flags.append("relative_line")
            if lines:
                prev = resolved_desc[idx - 1]
                resolved = resolve_relative(prev, desc)
                resolved_desc[idx] = match_text = resolved
                note = f"Resolved from line {idx - 1}: {resolved}" + (f". Sheet note: {note}" if note else "")
            else:
                flags.append("relative_unresolved")
        resolved_desc.setdefault(idx, desc or cell.get("part") or "")

        written = " ".join(str(v) for v in (cell.get("part"), desc, clean(raw_qty), cell.get("uom")) if v)
        lines.append(build_line(idx, written, raw_qty, cell.get("uom"), flags, note, match_text=match_text))

    return RfqOutput(rfq_id=rfq_id, customer_id=resolve_customer(name), customer_name=name,
                     non_item_rows=non_items, lines=lines)
