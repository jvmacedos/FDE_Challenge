"""Run extraction + matching on every RFQ in rfqs/ and write outputs/<rfq file name>.json.

Usage: python run_pipeline.py [rfq_01_email rfq_02_clearwater ...]   (default: all RFQs)
"""
import json
import sys

from src import config, llm
from src.extract import extract_rfq
from src.match.matcher import Matcher


def discover_rfqs() -> list:
    files = {}
    for path in sorted(config.RFQ_DIR.glob("rfq_*.*")):
        files.setdefault(path.stem, path)
    return list(files.values())


def talking_points(rfqs, stubs, lines, accepted, usage) -> str:
    review = lines - accepted
    calls = usage.calls
    avg_latency = usage.latency_ms / calls / 1000 if calls else 0.0
    total_cost = (usage.input_tokens * config.INPUT_PRICE_PER_M + usage.output_tokens * config.OUTPUT_PRICE_PER_M) / 1e6
    per_call = total_cost / calls if calls else 0.0
    return "\n".join([
        "TALKING POINTS",
        f"- We processed {rfqs} RFQs, and {stubs} of them {'is a stub' if stubs == 1 else 'are stubs'} "
        "(the photo, which needs a vision model).",
        f"- Across them there are {lines} lines: {accepted} were auto-accepted and {review} need a human review.",
        f"- We made {calls} Bedrock calls using {usage.input_tokens} input tokens and {usage.output_tokens} output tokens, "
        f"with an average latency of {avg_latency:.2f} seconds per call.",
        f"- Assuming ${config.INPUT_PRICE_PER_M:.2f} per million input tokens and ${config.OUTPUT_PRICE_PER_M:.2f} per million "
        f"output tokens (these prices are assumptions, not real billing), that is about ${per_call:.5f} per model call "
        f"and ${total_cost:.5f} in total.",
    ])


def main(names: list[str]) -> int:
    config.OUTPUT_DIR.mkdir(exist_ok=True)
    config.EVAL_DIR.mkdir(exist_ok=True)
    files = [p for p in discover_rfqs() if not names or p.stem in names]
    matcher = Matcher()
    failures = processed = stubs = lines = accepted = 0
    per_file = {}
    for path in files:
        before = llm.USAGE.snapshot()
        try:
            result = matcher.match_rfq(extract_rfq(path))
        except Exception as exc:  # report the error type and message only
            failures += 1
            print(f"{path.stem}: FAILED ({type(exc).__name__}: {exc})")
            continue
        out_path = config.OUTPUT_DIR / f"{path.stem}.json"
        out_path.write_text(json.dumps(result.model_dump(mode="json"), indent=2, ensure_ascii=False) + "\n",
                            encoding="utf-8")
        per_file[path.stem] = llm.USAGE.minus(before).as_dict()
        processed += 1
        stubs += any("stub" in ln.flags for ln in result.lines)
        lines += len(result.lines)
        ok = sum(1 for ln in result.lines if not ln.needs_review)
        accepted += ok
        print(f"{path.stem}: {len(result.lines)} lines, {ok} auto-accepted, customer={result.customer_id} "
              f"-> {out_path.relative_to(config.ROOT)}")

    usage = llm.USAGE
    (config.EVAL_DIR / "run_usage.json").write_text(
        json.dumps({"total": usage.as_dict(), "per_rfq": per_file}, indent=2) + "\n", encoding="utf-8")
    print()
    print(talking_points(processed, stubs, lines, accepted, usage))
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
