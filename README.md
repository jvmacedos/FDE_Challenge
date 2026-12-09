# Ridgeline Quote Desk

## Repository

Code and data pack: <https://github.com/jvmacedos/FDE_Challenge>

- `src/`: `config.py` (threshold, confidences, units), `models.py` (pydantic output models), `llm.py` (Bedrock Converse wrapper with token and latency totals), `extract/` (one extractor per format), `match/` (catalog loader and matcher).
- `run_pipeline.py` runs extraction and matching on every RFQ; `evaluate.py` scores the output.
- `rfqs/`, `products.csv`, `cross_reference.csv`, `customers.csv`: the data pack. `answer_key/` is read only by `evaluate.py`.
- `outputs/`: one JSON per RFQ. `evaluation/`: `results.json` and `run_usage.json`.

## How to Run

```bash
python -m venv .venv
.venv\Scripts\activate          # Windows; on macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
aws configure                   # set the default region to us-east-1
python run_pipeline.py
python evaluate.py
```

- Copy `.env.example` to `.env` and set `AWS_REGION=us-east-1` and `BEDROCK_MODEL_ID=us.amazon.nova-2-lite-v1:0`. AWS credentials come from `aws configure`, not from `.env`. Neither is printed or logged.
- `python run_pipeline.py` writes `outputs/rfq_01_email.json` to `rfq_06_messy.json` and prints TALKING POINTS (line counts, review counts, Bedrock calls, tokens, latency, estimated cost). Pass RFQ names to run only some, for example `python run_pipeline.py rfq_01_email`.
- `python evaluate.py` compares the three labeled RFQs to the answer key and writes `evaluation/results.json`.

## Approach

The goal is to turn a customer RFQ (email, PDF, Excel or photo) into structured lines matched to Ridgeline catalog parts, with a confidence and a review flag, so a person can build the quote faster. In scope: extraction, customer lookup and part matching. Out of scope: prices, stock, building or sending the quote. No output file has a price field, and `list_price` is dropped when the catalog is loaded.

- Formats: Excel and text PDF use plain code (openpyxl, pdfplumber). Free-text emails use an LLM that must answer through a fixed tool schema, and every line is validated with pydantic. The photo (rfq_04) is a stub: one line flagged `stub`, because there is no vision model yet.
- Matching order, with the confidence of each method:
  1. A Ridgeline part number found in the line and present in the catalog: 0.98.
  2. Cross-reference lookup, exact: 0.95; after normalizing case, hyphens and spaces: 0.90.
  3. Description fallback with rapidfuzz `token_set_ratio` against active parts: score/100, capped at 0.75.
- Review threshold: 0.80, set in `src/config.py`. A line needs review if its confidence is below 0.80, it has no match, or it carries any flag (for example `unit_missing`, `quantity_vague`, `relative_line`, `chain_override`). So description matches always need review.
- The system never invents. A part number comes only from the catalog or the cross-reference; if nothing is found it stays null and the line is flagged. Vague quantities stay null. "Same as last order" has no history here, so it gets no part number and the flag `no_history`. A discontinued part is kept and flagged with its replacement, not swapped. A cross-reference note such as "close sub" is copied into the flags, and a code that maps to two parts is left unmatched.
- Provider: Amazon Bedrock (Converse API), region us-east-1, model `us.amazon.nova-2-lite-v1:0`.

## Evaluation

Measured by `python evaluate.py`: it compares `outputs/` to the answer key for the three labeled RFQs (rfq_01, rfq_02, rfq_03; 19 lines), aligning lines by line number. Extraction is scored on quantity and unit; matching on the part number. Numbers below are copied from `evaluation/results.json`.

- Extraction accuracy: 0.9211 at field level (35 of 38 fields); 0.8421 at line level (16 of 19 lines fully correct). Quantity 1.0, unit 0.8421. Customer id correct for 3 of 3 RFQs.
- Match precision: 0.9412 (16 of 17 proposed part numbers correct). Match recall: 0.9412 (16 of 17 expected matches found).
- At threshold 0.80: 8 of 19 lines (0.4211) are auto-accepted, and all 8 are correct (precision 1.0). Precision stays 1.0 for every threshold from 0.50 to 0.95; coverage is 0.5263 up to 0.75 and 0.4211 from 0.80. Decision: keep 0.80.
- Only three RFQs are labeled, so this is a rough signal. The other three have no key and are not scored, and `as_written` and `non_item_rows` are not scored.

Wrong lines, all four flagged for review:

- rfq_01 line 2 ("10 A42 v-belts") and line 3 ("RL159429 x 3"): no unit was written, so unit is null; the key expects EA and BX. Filling the unit from the matched catalog part would likely fix both.
- rfq_02 line 3: the cross-reference points to the discontinued RL150432, which we keep and flag; the key expects the replacement RL120374. This is by design.
- rfq_03 line 6: unit PAIL is not a catalog code, so it is kept as written and flagged; the key expects EA.

## Production

```mermaid
flowchart TD
    IN["Inbound RFQ: email, PDF, Excel or photo"] --> ROUTER{"Format router"}
    ROUTER -->|"Excel or text PDF"| X1["Plain-code extraction"]
    ROUTER -->|"Email or free text"| X2["LLM extraction with schema validation"]
    ROUTER -->|"Photo"| X3["Vision model extraction"]
    ROUTER -->|"New or unknown format"| FAIL["Flag with reason"]

    X1 --> VAL{"Output valid?"}
    X2 --> VAL
    X3 --> VAL
    VAL -->|"No"| FAIL
    VAL -->|"Yes"| CUST["Customer match"]

    CUST --> M1["1. Ridgeline part number in catalog"]
    M1 --> M2["2. Cross-reference: exact, then normalized"]
    M2 --> M3["3. Fuzzy description match"]
    M3 --> THR{"Confidence at or above threshold, no flags?"}
    M3 -.-> M4["Future: LLM rerank of top catalog candidates"]
    M4 -.-> THR

    THR -->|"Yes: pre-accepted, one-click confirm"| RQ["Review queue: a person approves every quote"]
    THR -->|"No: needs review"| RQ
    FAIL --> RQ
    FAIL --> ALERT["Alert to the team"]

    RQ --> DRAFT["Approved draft to the existing quote system"]
    PRICE["Existing systems supply prices and stock"] --> DRAFT

    RQ -->|"Reviewer corrections"| XREF["Cross-reference sheet"]
    RQ -->|"Reviewer corrections"| EVAL["Labeled evaluation set"]
    XREF -.->|"Better matches next time"| M2

    classDef future stroke-dasharray: 5 5,stroke:#888,color:#555
    class M4 future
```

Failure handling and new formats:

- A line that fails validation or cannot be parsed is flagged with a reason and goes to the review queue; it is never guessed.
- A new format shows up as a jump in flagged lines and triggers an alert.

Monitoring and alerts:

- Validation failures above 5% in a day.
- Review rate more than 15 points above its four-week average.
- The same format failing three times in a row.

Cost and latency per RFQ (assumptions, to be replaced by measured numbers in the first week):

- About 3,000 input and 800 output tokens per free-text RFQ.
- A small model at roughly $1 and $5 per million tokens, so under one cent per RFQ (about $0.007).
- Structured files (Excel, text PDF) do not call the model.
- Prices and stock come from the existing systems, and a person approves every quote.

How reviewer corrections feed back:

- A corrected match is added to the cross-reference sheet, so the same competitor code matches exactly next time.
- Every corrected RFQ is added to the labeled evaluation set, so the threshold is re-checked on real data.

With two more weeks:

- A vision model for photos (today they are a stub).
- Around 50 labeled RFQs for a more reliable evaluation.
- A one-click review screen for the queue.

