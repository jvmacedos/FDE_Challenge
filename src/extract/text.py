"""Free-text RFQs (email bodies, forwarded chains, phone notes): Bedrock Converse with a tool schema."""
import re
from typing import Optional

from src import llm
from src.extract.common import build_line, clean, resolve_customer
from src.models import RfqOutput

_SCHEMA = {
    "type": "object",
    "properties": {
        "customer_name": {"type": ["string", "null"],
                          "description": "Requesting company exactly as written in the text, else null."},
        "sender_email": {"type": ["string", "null"], "description": "Email address of the person asking for the quote."},
        "lines": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "as_written": {"type": "string", "description": "The line copied verbatim from the source, without bullet or dash."},
                    "quantity": {"type": ["number", "null"],
                                 "description": "FINAL quantity after any later override in a forwarded chain. null when vague or hedged ('a few', '300 (we usually get boxes)') or when none is written."},
                    "unit_as_written": {"type": ["string", "null"], "description": "Unit word exactly as written next to the quantity, else null."},
                    "quantity_vague": {"type": "boolean",
                                       "description": "true when the quantity is vague or hedged, e.g. 'a few', 'some', '300 (we usually get boxes)'; then quantity must be null."},
                    "relative_line": {"type": "boolean"},
                    "no_history": {"type": "boolean"},
                    "chain_override": {"type": "boolean"},
                    "note": {"type": ["string", "null"]},
                    "match_text": {"type": ["string", "null"],
                                   "description": "Only for relative lines and chain overrides: the item description after resolving/applying the change. Otherwise null."},
                },
                "required": ["as_written", "quantity", "unit_as_written", "quantity_vague",
                             "relative_line", "no_history", "chain_override", "note", "match_text"],
            },
        },
        "non_item_rows": {"type": "array", "items": {"type": "string"},
                          "description": "Short verbatim snippets that are not items: delivery, deadline or other instructions."},
    },
    "required": ["customer_name", "sender_email", "lines", "non_item_rows"],
}

_SYSTEM = """You extract request-for-quote line items from a customer's message for an industrial supply distributor.
Return ONLY through the tool. Rules:
- One entry per requested item, in the order they appear. Ignore greetings, signatures and forwarding headers.
- as_written: copy the whole line verbatim, including parentheticals and trailing remarks. Never invent, shorten or translate it.
- quantity: the number requested, or null. Never guess. 'a few', 'some', or hedged quantities such as
  '300 (we usually get boxes)' mean quantity null and quantity_vague true.
- unit_as_written: only a unit that is written next to the quantity (ea, boxes, cases, pairs, packs...). If none is written, null. Do not infer units from the product.
- relative_line: true for lines like 'same as above but 1/2 in'. Resolve them against the previous line and put
  'Resolved from line N: <full description>' in note and the full description in match_text.
- no_history: true when the line refers to a past order ('same as last order', 'the usual'). Nothing else is known, so do not fill in details.
- Forwarded chains: the most recent instructions override the older list. For every line a newer message changes:
  set quantity to the NEW quantity (never keep the old one), put the item description with the change applied in
  match_text (e.g. a 3 HP motor changed to 5 HP -> '5 HP TEFC motor, 1800 rpm, 3 phase'), set chain_override true,
  and write note 'Changed by <name>: <old> -> <new>'. as_written stays the original line verbatim.
  Lines the newer message confirms or leaves alone keep their original values (chain_override false).
- non_item_rows: delivery, deadline, site or other non-item instructions, as short verbatim snippets. Never greetings, thanks or sign-offs.
- customer_name: the company name only if it is written in the message text (signature, letterhead). Do not derive it from an email domain; else null."""


def extract_text_rfq(rfq_id: str, text: str) -> RfqOutput:
    data = llm.converse_tool(_SYSTEM, text, "record_rfq", "Record the extracted RFQ.", _SCHEMA)
    source = re.sub(r"\s+", " ", text).lower()
    raw_lines = data.get("lines", [])
    source_lines = [re.sub(r"^\s*(?:[-*•]|\d+[.)])\s+", "", ln).strip() for ln in text.splitlines() if ln.strip()]

    def full_source_line(written: str) -> str:
        """The model sometimes drops a trailing remark; restore the whole source line when that is unambiguous."""
        written = clean(written) or ""
        hits = [ln for ln in source_lines if written and written.lower() in ln.lower()]
        if len(hits) == 1 and len(hits[0]) > len(written):
            others = [(clean(r.get("as_written")) or "").lower() for r in raw_lines]
            claimed = sum(1 for o in others if o and o in hits[0].lower())
            if claimed == 1:
                return hits[0]
        return written

    lines = []
    for idx, raw in enumerate(raw_lines, start=1):
        flags = [name for name, key in (("relative_line", "relative_line"), ("no_history", "no_history"),
                                         ("chain_override", "chain_override")) if raw.get(key)]
        as_written = full_source_line(raw.get("as_written"))
        if as_written and as_written.lower() not in source:
            flags.append("as_written_edited")
        lines.append(build_line(idx, as_written, raw.get("quantity"), raw.get("unit_as_written"),
                                flags, raw.get("note"), bool(raw.get("quantity_vague")),
                                match_text=raw.get("match_text")))
    name: Optional[str] = clean(data.get("customer_name"))
    return RfqOutput(rfq_id=rfq_id, customer_id=resolve_customer(name, data.get("sender_email")),
                     customer_name=name,
                     non_item_rows=[s for s in (clean(r) for r in data.get("non_item_rows", [])) if s],
                     lines=lines)
