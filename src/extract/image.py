"""Photo RFQs: stub until a vision model is wired in."""
from src.models import Line, RfqOutput


def extract_image_stub(rfq_id: str) -> RfqOutput:
    line = Line(line=1, as_written="entire RFQ", quantity=None, unit=None, needs_review=True,
                flags=["stub"], note="photo source: needs a vision model")
    return RfqOutput(rfq_id=rfq_id, customer_id=None, customer_name=None, non_item_rows=[], lines=[line])
