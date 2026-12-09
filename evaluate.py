"""Evaluate outputs/ against the answer key (the only script that reads answer_key/).

Prints extraction accuracy, match precision/recall, the auto-accept rate, a threshold table,
the wrong lines and TALKING POINTS, and writes evaluation/results.json.
"""
import json
import sys

from src import config
from src.models import RfqOutput

ANSWER_DIR = config.ROOT / "answer_key"
THRESHOLDS = [round(0.50 + 0.05 * i, 2) for i in range(10)]  # 0.50 ... 0.95
TARGET_PRECISION = 0.95

# The answer key may name fields slightly differently; the first alias that exists is used.
ALIASES = {
    "line": ["line", "line_number", "line_no"],
    "quantity": ["quantity", "qty"],
    "unit": ["unit", "uom"],
    "part": ["ridgeline_part_number", "expected_part_number", "expected_ridgeline_part_number",
             "correct_part_number", "part_number"],
}


class KeyFormatError(Exception):
    pass


def pick(record: dict, field: str):
    """Return (found, value) for a canonical field using the aliases."""
    for name in ALIASES[field]:
        if name in record:
            return True, record[name]
    return False, None


def key_lines(data) -> list:
    if isinstance(data, list):
        return data
    for name in ("lines", "items", "expected_lines"):
        if isinstance(data.get(name), list):
            return data[name]
    raise KeyFormatError(f"no list of lines in the answer key; top-level keys: {sorted(data)}")


def same_number(a, b) -> bool:
    if a is None or b is None:
        return a is None and b is None
    try:
        return abs(float(a) - float(b)) < 1e-9
    except (TypeError, ValueError):
        return False


def same_text(a, b) -> bool:
    norm = lambda v: None if v is None or not str(v).strip() else str(v).strip().lower()
    return norm(a) == norm(b)


def part_ok(proposed, expected) -> bool:
    accepted = expected if isinstance(expected, list) else [expected]
    return proposed in accepted if proposed is not None else all(e is None for e in accepted)


def show(v) -> str:
    if isinstance(v, list):
        return " or ".join(str(x) for x in v)
    return "none" if v is None else str(v)


def pct(num, den) -> str:
    return "n/a" if den == 0 else f"{num / den:.1%}"


def ratio(num, den):
    return None if den == 0 else num / den


def load_pairs():
    """Pair every labeled expected line with the pipeline's output line for the same RFQ."""
    pairs, rfq_checks, schema = [], [], {}
    for key_path in sorted(ANSWER_DIR.glob("rfq_*.json")):
        rfq_id = key_path.stem
        out_path = config.OUTPUT_DIR / f"{rfq_id}.json"
        if not out_path.exists():
            raise FileNotFoundError(f"missing output for labeled RFQ: {out_path.name}")
        output = json.loads(out_path.read_text(encoding="utf-8"))
        schema[rfq_id] = RfqOutput.model_validate(output) is not None  # raises if invalid
        key = json.loads(key_path.read_text(encoding="utf-8"))
        expected_lines = key_lines(key)

        by_number = {ln["line"]: ln for ln in output["lines"]}
        use_numbers = all(pick(e, "line")[0] for e in expected_lines)
        for pos, exp in enumerate(expected_lines, start=1):
            number = pick(exp, "line")[1] if use_numbers else pos
            found = {f: pick(exp, f) for f in ("quantity", "unit", "part")}
            missing = [f for f, (ok, _) in found.items() if not ok]
            if missing:
                raise KeyFormatError(f"{rfq_id}: answer-key line has no field for {missing}; "
                                     f"line keys: {sorted(exp)}")
            pairs.append({
                "rfq": rfq_id, "line": number, "out": by_number.get(number),
                "exp": {f: v for f, (_, v) in found.items()},
            })
        if isinstance(key, dict) and "customer_id" in key:
            rfq_checks.append((rfq_id, output.get("customer_id") == key["customer_id"]))
    return pairs, rfq_checks, schema


def evaluate(pairs):
    for p in pairs:
        out, exp = p["out"], p["exp"]
        if out is None:  # the pipeline produced no such line
            p.update(qty_ok=False, unit_ok=False, part_ok=exp["part"] is None, proposed=None,
                     conf=None, flagged=True, auto=False, got={"quantity": None, "unit": None, "part": None})
            continue
        p["qty_ok"] = same_number(out["quantity"], exp["quantity"])
        p["unit_ok"] = same_text(out["unit"], exp["unit"])
        p["proposed"] = out["ridgeline_part_number"]
        p["part_ok"] = part_ok(p["proposed"], exp["part"])
        p["conf"] = out["confidence"]
        p["flagged"] = out["needs_review"]
        p["auto"] = not out["needs_review"]
        p["got"] = {"quantity": out["quantity"], "unit": out["unit"], "part": p["proposed"]}
        p["as_written"] = out["as_written"]
        p["flags"] = out["flags"]
        p["has_flags"] = bool(out["flags"])
    return pairs


def table_row(pairs, threshold):
    """Auto-accept at a threshold: confidence reaches it and the line carries no flags."""
    accepted = [p for p in pairs if p["out"] and p["conf"] is not None and p["conf"] >= threshold
                and not p["out"]["flags"]]
    correct = sum(1 for p in accepted if p["part_ok"])
    return {"threshold": threshold, "accepted": len(accepted), "correct": correct,
            "precision": ratio(correct, len(accepted)), "coverage": ratio(len(accepted), len(pairs))}


def main() -> int:
    if not ANSWER_DIR.exists():
        print("answer_key/ not found")
        return 1
    try:
        pairs, customer_checks, schema = load_pairs()
    except KeyFormatError as exc:
        print(f"Cannot read the answer key: {exc}")
        return 1
    evaluate(pairs)
    total = len(pairs)
    rfqs = sorted({p["rfq"] for p in pairs})

    # ---- extraction ------------------------------------------------------
    lines_ok = sum(1 for p in pairs if p["qty_ok"] and p["unit_ok"])
    fields_ok = sum(p["qty_ok"] for p in pairs) + sum(p["unit_ok"] for p in pairs)
    fields_total = 2 * total
    extraction_accuracy = fields_ok / fields_total

    # ---- matching --------------------------------------------------------
    proposed = [p for p in pairs if p["proposed"] is not None]
    correct = sum(1 for p in proposed if p["part_ok"])
    labeled_with_part = [p for p in pairs if p["exp"]["part"] is not None]
    recalled = sum(1 for p in labeled_with_part if p["proposed"] is not None and p["part_ok"])
    precision, recall = ratio(correct, len(proposed)), ratio(recalled, len(labeled_with_part))

    # ---- auto-accept at the current threshold -----------------------------
    auto = [p for p in pairs if p["auto"]]
    auto_correct = sum(1 for p in auto if p["part_ok"] and p["qty_ok"] and p["unit_ok"])
    auto_part_correct = sum(1 for p in auto if p["part_ok"])
    auto_precision = ratio(auto_part_correct, len(auto))
    table = [table_row(pairs, t) for t in THRESHOLDS]

    # ---- report ----------------------------------------------------------
    print(f"Labeled RFQs: {', '.join(rfqs)}  ({total} lines). Schema valid: {all(schema.values())}")
    print("\nEXTRACTION")
    print(f"  line level : {lines_ok}/{total} lines fully correct (quantity and unit) = {pct(lines_ok, total)}")
    print(f"  field level: {fields_ok}/{fields_total} fields correct = {pct(fields_ok, fields_total)}"
          f"  (quantity {pct(sum(p['qty_ok'] for p in pairs), total)}, unit {pct(sum(p['unit_ok'] for p in pairs), total)})")
    if customer_checks:
        print(f"  customer_id: {sum(ok for _, ok in customer_checks)}/{len(customer_checks)} RFQs correct")
    print("\nMATCHING")
    print(f"  precision: {correct}/{len(proposed)} proposed part numbers correct = {pct(correct, len(proposed))}")
    print(f"  recall   : {recalled}/{len(labeled_with_part)} labeled lines found = {pct(recalled, len(labeled_with_part))}")
    print(f"\nAUTO-ACCEPT at threshold {config.REVIEW_THRESHOLD:.2f}: {len(auto)}/{total} lines = {pct(len(auto), total)}; "
          f"precision among them {pct(auto_part_correct, len(auto))}")
    print("\nTHRESHOLD TABLE (flagged lines never auto-accept)")
    print("  threshold  accepted  precision  coverage")
    for r in table:
        p = "n/a" if r["precision"] is None else f"{r['precision']:.3f}"
        print(f"  {r['threshold']:.2f}       {r['accepted']:>3}/{total:<3}   {p:>7}    {r['coverage']:.3f}")

    wrong = [p for p in pairs if not (p["qty_ok"] and p["unit_ok"] and p["part_ok"])]
    print(f"\nWRONG LINES ({len(wrong)})")
    for p in wrong:
        bad = [name for name, ok in (("quantity", p["qty_ok"]), ("unit", p["unit_ok"]), ("part", p["part_ok"])) if not ok]
        print(f"  {p['rfq']} line {p['line']} [{', '.join(bad)}]: got qty={show(p['got']['quantity'])} "
              f"unit={show(p['got']['unit'])} part={show(p['got']['part'])} conf={show(p['conf'])}; "
              f"expected qty={show(p['exp']['quantity'])} unit={show(p['exp']['unit'])} part={show(p['exp']['part'])}; "
              f"{'flagged for review' if p['flagged'] else 'NOT flagged (auto-accepted)'}")

    # ---- decision rule ---------------------------------------------------
    at_current = table_row(pairs, config.REVIEW_THRESHOLD)
    if at_current["precision"] is not None and at_current["precision"] >= TARGET_PRECISION:
        decision = f"keep {config.REVIEW_THRESHOLD:.2f}"
        decision_sentence = (f"Threshold decision: precision of auto-accepted lines at {config.REVIEW_THRESHOLD:.2f} is "
                             f"{at_current['precision']:.1%}, which reaches {TARGET_PRECISION:.0%}, so keep {config.REVIEW_THRESHOLD:.2f}.")
        recommended = config.REVIEW_THRESHOLD
    else:
        reaching = [r for r in table if r["precision"] is not None and r["precision"] >= TARGET_PRECISION]
        have = "n/a" if at_current["precision"] is None else f"{at_current['precision']:.1%}"
        if reaching:
            best = reaching[0]
            decision = f"raise to {best['threshold']:.2f}"
            recommended = best["threshold"]
            decision_sentence = (f"Threshold decision: precision at {config.REVIEW_THRESHOLD:.2f} is {have}, below "
                                 f"{TARGET_PRECISION:.0%}; the lowest threshold in the table that reaches it is "
                                 f"{best['threshold']:.2f}, with coverage {best['coverage']:.1%} (config not changed).")
        else:
            decision, recommended = "no threshold reaches 0.95", None
            decision_sentence = (f"Threshold decision: precision at {config.REVIEW_THRESHOLD:.2f} is {have}, below "
                                 f"{TARGET_PRECISION:.0%}, and no threshold from 0.50 to 0.95 reaches it (config not changed).")

    print("\nTALKING POINTS")
    print(f"- Extraction: {lines_ok} of {total} labeled lines are fully correct, and field-level accuracy is "
          f"{pct(fields_ok, fields_total)} ({fields_ok} of {fields_total} quantity and unit fields).")
    print(f"- Matching: precision is {pct(correct, len(proposed))} ({correct} of {len(proposed)} proposed part numbers are "
          f"correct) and recall is {pct(recalled, len(labeled_with_part))} ({recalled} of {len(labeled_with_part)} expected matches found).")
    print(f"- At the current threshold of {config.REVIEW_THRESHOLD:.2f}, {pct(len(auto), total)} of lines "
          f"({len(auto)} of {total}) are auto-accepted, and the precision among them is {pct(auto_part_correct, len(auto))}.")
    print(f"- {decision_sentence}")
    for p in wrong:
        print(f"- Wrong line {p['rfq']} #{p['line']}: extracted qty {show(p['got']['quantity'])}, unit {show(p['got']['unit'])}, "
              f"part {show(p['got']['part'])}; expected qty {show(p['exp']['quantity'])}, unit {show(p['exp']['unit'])}, "
              f"part {show(p['exp']['part'])}; {'it was flagged for review' if p['flagged'] else 'it was NOT flagged for review'}.")
    print(f"- Only {len(rfqs)} RFQs are labeled ({total} lines), so this is a rough signal, not a reliable estimate.")

    results = {
        "threshold": config.REVIEW_THRESHOLD,
        "extraction_accuracy": round(extraction_accuracy, 4),
        "match_precision": round(precision, 4) if precision is not None else 0.0,
        "match_recall": round(recall, 4) if recall is not None else 0.0,
        "additional_metrics": {
            "labeled_rfqs": rfqs,
            "labeled_lines": total,
            "extraction_line_level_accuracy": round(lines_ok / total, 4),
            "quantity_accuracy": round(sum(p["qty_ok"] for p in pairs) / total, 4),
            "unit_accuracy": round(sum(p["unit_ok"] for p in pairs) / total, 4),
            "customer_id_correct": [rfq for rfq, ok in customer_checks if ok],
            "proposed_matches": len(proposed),
            "correct_matches": correct,
            "auto_accept_rate": round(len(auto) / total, 4),
            "auto_accept_precision": round(auto_precision, 4) if auto_precision is not None else None,
            "auto_accept_fully_correct_lines": auto_correct,
            "threshold_table": [{**r, "precision": None if r["precision"] is None else round(r["precision"], 4),
                                 "coverage": round(r["coverage"], 4)} for r in table],
            "threshold_decision": decision,
            "wrong_lines": [{"rfq": p["rfq"], "line": p["line"], "flagged_for_review": p["flagged"]} for p in wrong],
        },
    }
    config.EVAL_DIR.mkdir(exist_ok=True)
    (config.EVAL_DIR / "results.json").write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")
    print("\nWrote evaluation/results.json")
    return 0


if __name__ == "__main__":
    sys.exit(main())
