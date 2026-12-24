"""Typed records, plus the normalization applied to every extracted value."""

import re
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Annotated, Any

from pydantic import BaseModel, BeforeValidator, Field

AMOUNT_PATTERN = re.compile(r"-?(?:\d+|\d{1,3}(?:,\d{3})+)(?:\.\d+)?", re.ASCII)
MAX_AMOUNT = Decimal("1e12")
CENT = Decimal("0.01")

# Slash dates are read month first (US order). Anything unmatched goes to review.
DATE_FORMATS = (
    "%Y-%m-%d",
    "%d-%b-%Y",
    "%d %b %Y",
    "%d %B %Y",
    "%b %d, %Y",
    "%B %d, %Y",
    "%m/%d/%Y",
)


def clean_text(value: Any) -> str:
    """Collapse whitespace and drop control characters from untrusted text."""
    if value is None:
        return ""
    collapsed = " ".join(str(value).split())
    return "".join(char for char in collapsed if char.isprintable())


def parse_amount(value: Any) -> Decimal:
    """Read a number such as 1250.5, "$1,250.50" or "USD 1,250.50"."""
    if value is None or value == "":
        return Decimal(0)
    if isinstance(value, (float, Decimal)):
        text = format(Decimal(str(value)), "f")
    else:
        text = re.sub(r"[$€£\s]|\b[A-Z]{3}\b", "", str(value))
    if not AMOUNT_PATTERN.fullmatch(text):
        raise ValueError("not a recognized amount")
    amount = Decimal(text.replace(",", ""))
    if abs(amount) >= MAX_AMOUNT:
        raise ValueError("amount out of range")
    return amount


def parse_money(value: Any) -> Decimal:
    """Read a currency amount in whole cents.

    More than two printed decimals are rejected: "1.250" may be a European
    thousands separator, and guessing would be wrong by 1000x.
    """
    amount = parse_amount(value)
    if isinstance(value, (str, Decimal)) and amount.as_tuple().exponent < -2:
        raise ValueError("ambiguous decimal separator")
    return amount.quantize(CENT)


def parse_date(value: Any) -> date | None:
    if value is None or isinstance(value, date):
        return value
    text = clean_text(value)
    if not text:
        return None
    for date_format in DATE_FORMATS:
        try:
            return datetime.strptime(text, date_format).date()
        except ValueError:
            continue
    raise ValueError("not a recognized date")


Text = Annotated[str, BeforeValidator(clean_text)]
Money = Annotated[Decimal, BeforeValidator(parse_money)]
Number = Annotated[float, BeforeValidator(parse_amount)]


class LineItem(BaseModel):
    description: Text = ""
    quantity: Number = 0.0
    unit_price: Number = 0.0
    line_total: Number = 0.0


class InvoiceRecord(BaseModel):
    vendor_name: Text = ""
    invoice_number: Annotated[str, BeforeValidator(lambda value: clean_text(value).upper())] = ""
    invoice_date: Annotated[date | None, BeforeValidator(parse_date)] = None
    currency: Annotated[str, BeforeValidator(lambda value: clean_text(value).upper() or "USD")] = (
        "USD"
    )
    subtotal: Money = Decimal("0.00")
    tax: Money = Decimal("0.00")
    total_amount: Money = Decimal("0.00")
    line_items: list[LineItem] = Field(default_factory=list)
    source_file: str = ""


class Status(StrEnum):
    APPROVED = "approved"
    DUPLICATE_SKIPPED = "duplicate_skipped"
    NEEDS_REVIEW = "needs_review"


class ProcessingOutcome(BaseModel):
    source_file: str
    status: Status
    reasons: list[str] = Field(default_factory=list)
    dedupe_key: str | None = None
    invoice: InvoiceRecord | None = None
