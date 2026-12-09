"""Single place for thresholds, confidence per match method, units and env settings."""
import os
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")

RFQ_DIR = ROOT / "rfqs"
OUTPUT_DIR = ROOT / "outputs"
EVAL_DIR = ROOT / "evaluation"
CUSTOMERS_CSV = ROOT / "customers.csv"
PRODUCTS_CSV = ROOT / "products.csv"
CROSS_REF_CSV = ROOT / "cross_reference.csv"

# ---- matching -------------------------------------------------------------
REVIEW_THRESHOLD = 0.80
CONFIDENCE = {
    "ridgeline_part_number": 0.98,
    "cross_reference_exact": 0.95,
    "cross_reference_normalized": 0.90,
    "description_fuzzy_cap": 0.75,  # fuzzy score is capped at this value
}
DESCRIPTION_MIN_SCORE = 60  # rapidfuzz token_set_ratio below this = no description match
# Lines carrying one of these flags are never matched (nothing to match, or history we do not have).
NO_MATCH_FLAGS = {"stub", "no_history", "parse_error", "validation_error"}

# ---- cost estimate (assumptions, dollars per million tokens) ---------------
INPUT_PRICE_PER_M = 1.0
OUTPUT_PRICE_PER_M = 5.0

# ---- extraction -----------------------------------------------------------
# Unit codes used by the catalog (products.csv "unit" column).
CATALOG_UNITS = {"EA", "BX", "CS", "PK", "PR", "RL", "FT"}
UNIT_MAP = {
    "ea": "EA", "each": "EA", "pc": "EA", "pcs": "EA", "piece": "EA", "pieces": "EA",
    "bx": "BX", "box": "BX", "boxes": "BX",
    "cs": "CS", "case": "CS", "cases": "CS",
    "pr": "PR", "pair": "PR", "pairs": "PR",
    "pk": "PK", "pack": "PK", "packs": "PK", "pkg": "PK", "package": "PK",
    "rl": "RL", "roll": "RL", "rolls": "RL",
    "ft": "FT", "foot": "FT", "feet": "FT",
}

# Flags that force needs_review = true at extraction time.
REVIEW_FLAGS = {
    "quantity_vague", "quantity_missing", "quantity_unreadable",
    "unit_missing", "unit_unclear", "no_history",
    "relative_unresolved", "validation_error", "parse_error",
}


# ---- AWS Bedrock (values come from environment / .env, never printed) -------
def aws_region() -> str:
    value = os.environ.get("AWS_REGION")
    if not value:
        raise RuntimeError("AWS_REGION is not set")
    return value


def bedrock_model_id() -> str:
    value = os.environ.get("BEDROCK_MODEL_ID")
    if not value:
        raise RuntimeError("BEDROCK_MODEL_ID is not set")
    return value
