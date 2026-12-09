"""Extraction entry point: picks the extractor from the file type."""
from pathlib import Path

from src.extract.excel import extract_excel
from src.extract.image import extract_image_stub
from src.extract.pdf import extract_pdf
from src.extract.text import extract_text_rfq
from src.models import RfqOutput


def extract_rfq(path: Path) -> RfqOutput:
    rfq_id = path.stem
    suffix = path.suffix.lower()
    if suffix == ".txt":
        return extract_text_rfq(rfq_id, path.read_text(encoding="utf-8"))
    if suffix == ".pdf":
        return extract_pdf(path, rfq_id)
    if suffix == ".xlsx":
        return extract_excel(path, rfq_id)
    if suffix in {".png", ".jpg", ".jpeg"}:
        return extract_image_stub(rfq_id)
    raise NotImplementedError(f"no extractor for {suffix} files yet")
