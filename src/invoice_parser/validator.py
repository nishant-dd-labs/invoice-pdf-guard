"""Business checks an invoice must pass before it can be approved."""

from decimal import Decimal

from invoice_parser.schemas import InvoiceRecord

TOLERANCE = Decimal("0.02")


def validate_invoice(invoice: InvoiceRecord) -> list[str]:
    """Return every reason the invoice needs review. An empty list means it passed."""
    reasons = []
    if not any(char.isalnum() for char in invoice.vendor_name):
        reasons.append("missing_vendor_name")
    if not any(char.isalnum() for char in invoice.invoice_number):
        reasons.append("missing_invoice_number")
    if invoice.total_amount <= 0:
        reasons.append("total_not_positive")

    line_sum = sum((Decimal(str(item.line_total)) for item in invoice.line_items), Decimal(0))
    if not invoice.line_items:
        reasons.append("missing_line_items")
    elif abs(line_sum - invoice.subtotal) > TOLERANCE:
        reasons.append(
            f"line_items_mismatch: lines {line_sum:.2f} vs subtotal {invoice.subtotal:.2f}"
        )

    expected_total = invoice.subtotal + invoice.tax
    if abs(expected_total - invoice.total_amount) > TOLERANCE:
        reasons.append(
            f"total_mismatch: subtotal + tax {expected_total:.2f} "
            f"vs total {invoice.total_amount:.2f}"
        )
    return reasons
