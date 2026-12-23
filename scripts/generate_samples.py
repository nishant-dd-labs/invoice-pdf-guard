"""Write the five sample PDFs used by the demo and the tests."""

from pathlib import Path

from reportlab.lib.colors import HexColor
from reportlab.lib.pagesizes import LETTER
from reportlab.pdfgen.canvas import Canvas

SAMPLES_DIR = Path(__file__).resolve().parent.parent / "samples"
PAGE_WIDTH, PAGE_HEIGHT = LETTER
LEFT, RIGHT = 60, PAGE_WIDTH - 60
QUANTITY_X, PRICE_X = 370, 460
INK, RULE = HexColor("#1f2933"), HexColor("#9aa5b1")

Rows = list[tuple[str, str]]
Items = list[tuple[str, str, str, str]]


def new_canvas(name: str) -> Canvas:
    # invariant=1 drops timestamps, so regenerating does not change the files.
    canvas = Canvas(str(SAMPLES_DIR / name), pagesize=LETTER, invariant=1)
    canvas.setFillColor(INK)
    canvas.setStrokeColor(RULE)
    return canvas


def draw_invoice(name: str, details: Rows, items: Items, totals: Rows) -> None:
    canvas = new_canvas(name)
    canvas.setFont("Helvetica-Bold", 22)
    canvas.drawString(LEFT, 710, "INVOICE")

    canvas.setFont("Helvetica", 11)
    y = 670
    for label, value in details:
        canvas.drawString(LEFT, y, f"{label} {value}")
        y -= 18

    y -= 24
    canvas.setFont("Helvetica-Bold", 10)
    canvas.drawString(LEFT, y, "Description")
    for x, heading in ((QUANTITY_X, "Qty"), (PRICE_X, "Unit price"), (RIGHT, "Amount")):
        canvas.drawRightString(x, y, heading)
    canvas.line(LEFT, y - 7, RIGHT, y - 7)

    canvas.setFont("Helvetica", 10)
    for description, quantity, price, amount in items:
        y -= 24
        canvas.drawString(LEFT, y, description)
        for x, value in ((QUANTITY_X, quantity), (PRICE_X, price), (RIGHT, amount)):
            canvas.drawRightString(x, y, value)
    canvas.line(LEFT, y - 12, RIGHT, y - 12)

    y -= 16
    for label, value in totals:
        y -= 20
        canvas.setFont("Helvetica-Bold" if label == totals[-1][0] else "Helvetica", 11)
        canvas.drawRightString(PRICE_X, y, label)
        canvas.drawRightString(RIGHT, y, value)
    canvas.save()


def draw_scan(name: str) -> None:
    """Draw shapes only, which leaves no text layer, like a photographed page."""
    canvas = new_canvas(name)
    canvas.setFillColor(HexColor("#e4e7eb"))
    canvas.rect(40, 40, PAGE_WIDTH - 80, PAGE_HEIGHT - 80, fill=1)
    canvas.setFillColor(RULE)
    canvas.rect(LEFT, 690, 150, 24, stroke=0, fill=1)
    for y in range(180, 650, 28):
        canvas.rect(LEFT, y, 420 if y % 3 else 300, 9, stroke=0, fill=1)
    canvas.save()


def main() -> None:
    SAMPLES_DIR.mkdir(exist_ok=True)
    cloud_items = [
        ("Compute instances", "4", "$150.00", "$600.00"),
        ("Object storage", "10", "$25.00", "$250.00"),
        ("Support plan", "1", "$150.00", "$150.00"),
    ]
    cloud_totals = [("Subtotal:", "$1,000.00"), ("Tax (8%):", "$80.00")]
    draw_invoice(
        "inv_001_clean.pdf",
        [
            ("Vendor:", "Acme Cloud Inc"),
            ("Invoice Number:", "INV-2026-101"),
            ("Invoice Date:", "2026-12-01"),
        ],
        cloud_items,
        [*cloud_totals, ("Total:", "$1,080.00")],
    )
    draw_invoice(
        "inv_001_duplicate.pdf",
        [
            ("Bill From:", "ACME CLOUD INC."),
            ("Invoice #", "inv-2026-101"),
            ("Date:", "12/01/2026"),
        ],
        cloud_items,
        [*cloud_totals, ("Amount Due:", "1080.00")],
    )
    draw_invoice(
        "inv_002_messy.pdf",
        [
            ("FROM :", "  Bluepeak   Logistics LLC"),
            ("Inv #:", "bpl-7734"),
            ("Issued:", "23-Dec-2026"),
        ],
        [
            ("Freight consolidation", "1", "$890.95", "$890.95"),
            ("Customs handling", "2", "$150.00", "$300.00"),
        ],
        [("Sub-Total", "$1,190.95"), ("Sales Tax (5%)", "$59.55"), ("Balance Due", "$1,250.50")],
    )
    draw_invoice(
        "inv_003_math_mismatch.pdf",
        [
            ("Vendor:", "Corvid Print Studio"),
            ("Invoice Number:", "CPS-0419"),
            ("Invoice Date:", "2026-12-10"),
        ],
        [
            ("Brochure design", "1", "$300.00", "$300.00"),
            ("Print run", "2", "$100.00", "$200.00"),
        ],
        [("Subtotal:", "$500.00"), ("Tax:", "$0.00"), ("Total:", "$750.00")],
    )
    draw_scan("inv_004_scanned_blank.pdf")


if __name__ == "__main__":
    main()
