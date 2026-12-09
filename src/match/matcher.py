"""Match extracted lines to Ridgeline catalog parts.

Order: (1) a Ridgeline part number already in the line, (2) cross-reference lookup
(exact, then normalized), (3) rapidfuzz description fallback. A part number is only ever
taken from the catalog or the cross-reference; nothing is invented.
"""
import re
from typing import Optional

from rapidfuzz import fuzz, process

from src import config
from src.match.catalog import load_cross_reference, load_products
from src.models import Line, RfqOutput

_RL = re.compile(r"\bRL\d{6}\b", re.I)
_COMPETITOR_CODE = re.compile(r"^[A-Za-z]{2,4}-[A-Za-z0-9-]*\d[A-Za-z0-9-]*$")
_SPLIT = re.compile(r"[\s,;()]+")
_STRIP = ".:;,()[]"
# Words that describe the order, not the product: dropped from the description query only.
_QUERY_STOP = {"x", "qty", "ea", "each", "pc", "pcs", "box", "boxes", "bx", "case", "cases", "cs",
               "pr", "pair", "pairs", "pk", "pack", "packs"}


def _stem(token: str) -> str:
    return token[:-1] if len(token) > 3 and token.endswith("s") and not token.endswith("ss") else token


def _prep(text: str, drop_stop: bool = False) -> str:
    """Lowercase alphanumeric tokens with simple plural stemming (bearings -> bearing)."""
    tokens = [_stem(t) for t in re.findall(r"[a-z0-9]+", text.lower())]
    if drop_stop:
        tokens = [t for t in tokens if t not in {_stem(w) for w in _QUERY_STOP}]
    return " ".join(tokens)


def _norm(text: str) -> str:
    """Case, hyphens, spaces and other punctuation removed."""
    return re.sub(r"[^A-Z0-9]", "", text.upper())


class Matcher:
    def __init__(self):
        self.products = {p["part_number"]: p for p in load_products()}
        self.xref_exact: dict[str, list[dict]] = {}
        self.xref_norm: dict[str, list[dict]] = {}
        for row in load_cross_reference():
            code = row["competitor_part_number"].strip()
            self.xref_exact.setdefault(code, []).append(row)
            self.xref_norm.setdefault(_norm(code), []).append(row)
        # Description fallback only suggests active parts.
        self.descriptions = {pn: p["description"] for pn, p in self.products.items() if p["status"] == "active"}

    # ---- the three steps --------------------------------------------------
    def _by_part_number(self, text: str) -> tuple[Optional[str], list[str]]:
        unknown = []
        for token in _RL.findall(text):
            pn = token.upper()
            if pn in self.products:
                return pn, unknown
            unknown.append(f"unknown_part_number: {pn}")
        return None, unknown

    def _xref_hit(self, text: str):
        """Return (rows, kind) for the first competitor code found, kind in exact / normalized."""
        tokens = [t.strip(_STRIP) for t in _SPLIT.split(text) if t.strip(_STRIP)]
        for token in tokens:
            if token in self.xref_exact:
                return self.xref_exact[token], "exact"
        for size in (1, 2, 3):  # normalized: also catches 'NF 778812' written with a space
            for i in range(len(tokens) - size + 1):
                key = _norm("".join(tokens[i:i + size]))
                if len(key) >= 5 and any(ch.isdigit() for ch in key) and key in self.xref_norm:
                    return self.xref_norm[key], "normalized"
        return None, None

    def _fuzzy(self, text: str):
        query = _prep(" ".join(t for t in text.split() if not _COMPETITOR_CODE.match(t.strip(_STRIP))), drop_stop=True)
        words = query.split()
        if len(words) < 2 or not any(w.isalpha() and len(w) >= 3 for w in words):
            return []  # nothing descriptive left (e.g. 'NF-778812 x 4'): do not guess
        results = process.extract(query, self.descriptions, scorer=fuzz.token_set_ratio, processor=_prep,
                                  limit=5, score_cutoff=config.DESCRIPTION_MIN_SCORE)
        # token_set_ratio ignores order and repeats ('2 in' vs '1-1/2 in'); break score ties with plain ratio.
        results.sort(key=lambda r: (int(r[1]), fuzz.ratio(query, _prep(r[0]))), reverse=True)
        return results  # [(description, score, part_number), ...]

    # ---- one line ---------------------------------------------------------
    def match_line(self, line: Line) -> Line:
        flags, notes = list(line.flags), []
        pn = method = confidence = None

        if not (set(line.flags) & config.NO_MATCH_FLAGS):
            text = line.match_text or line.as_written
            pn, unknown = self._by_part_number(text)
            flags += unknown
            if pn:
                method, confidence = "ridgeline_part_number", config.CONFIDENCE["ridgeline_part_number"]
            else:
                rows, kind = self._xref_hit(text)
                if rows:
                    targets = sorted({r["ridgeline_part_number"] for r in rows})
                    if len(targets) > 1:  # same competitor code points to different parts: do not pick
                        flags.append("xref_ambiguous: " + " / ".join(targets))
                        notes.append("Cross-reference candidates: " + "; ".join(
                            f"{t} ({self.products[t]['description']})" for t in targets))
                    else:
                        pn, method = targets[0], "cross_reference"
                        confidence = config.CONFIDENCE[f"cross_reference_{kind}"]
                        first = rows[0]
                        notes.append(f"Cross-reference ({kind}): {first['competitor']} "
                                     f"{first['competitor_part_number']} -> {pn}")
                        for xnote in dict.fromkeys(r["notes"].strip() for r in rows if r["notes"].strip()):
                            flags.append(f"xref_note: {xnote}")
                else:
                    results = self._fuzzy(text)
                    if results:
                        description, score, pn = results[0]
                        method = "description"
                        confidence = round(min(score / 100, config.CONFIDENCE["description_fuzzy_cap"]), 2)
                        notes.append(f"Closest catalog description: {pn} - {description}")
                        if len(results) > 1 and results[1][1] >= score - 1:
                            flags.append("description_tie: " + " / ".join(r[2] for r in results[:2]))
                    else:
                        flags.append("no_match")

            if pn:
                product = self.products[pn]
                if product["status"] != "active":  # keep the match, never swap silently
                    replacement = product["replaced_by"] or "none"
                    flags.append(f"{product['status']}, replaced_by {replacement}")
                    notes.append(f"{pn} is {product['status']}; listed replacement {replacement} was not applied")

        flags = list(dict.fromkeys(flags))
        note = " | ".join(n for n in [line.note, *notes] if n) or None
        needs_review = (line.needs_review or confidence is None
                        or confidence < config.REVIEW_THRESHOLD or bool(flags))
        return line.model_copy(update=dict(ridgeline_part_number=pn, match_method=method,
                                           confidence=confidence, flags=flags, note=note,
                                           needs_review=needs_review))

    def match_rfq(self, rfq: RfqOutput) -> RfqOutput:
        lines = [self.match_line(ln) for ln in rfq.lines]
        return RfqOutput.model_validate({**rfq.model_dump(), "lines": [ln.model_dump() for ln in lines]})
