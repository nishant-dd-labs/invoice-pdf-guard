"""Batch command: python -m invoice_parser.cli --input-dir ./samples"""

import argparse
import logging
import sys
from collections import Counter
from pathlib import Path

from pydantic import ValidationError

from invoice_parser.config import Settings
from invoice_parser.pipeline import InvoicePipeline
from invoice_parser.schemas import ProcessingOutcome, Status, clean_text

logger = logging.getLogger(__name__)

FAILED = "failed"
HEADERS = ("FILE", "STATUS", "VENDOR", "INVOICE", "TOTAL", "REASON")
RIGHT_ALIGNED = HEADERS.index("TOTAL")


def summary_row(outcome: ProcessingOutcome) -> tuple[str, ...]:
    invoice = outcome.invoice
    return (
        outcome.source_file,
        outcome.status,
        invoice.vendor_name if invoice else "-",
        invoice.invoice_number if invoice else "-",
        f"{invoice.total_amount:,.2f} {invoice.currency}" if invoice else "-",
        "; ".join(outcome.reasons) or "-",
    )


def format_table(rows: list[tuple[str, ...]]) -> str:
    table = [HEADERS, *rows]
    widths = [max(len(row[index]) for row in table) for index in range(len(HEADERS))]
    lines = [
        "  ".join(
            value.rjust(width) if index == RIGHT_ALIGNED else value.ljust(width)
            for index, (value, width) in enumerate(zip(row, widths, strict=True))
        ).rstrip()
        for row in table
    ]
    lines.insert(1, "  ".join("-" * width for width in widths))
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="invoice_parser.cli", description="Process every PDF invoice in a directory."
    )
    parser.add_argument("--input-dir", type=Path, required=True, help="directory holding the PDFs")
    parser.add_argument("--verbose", action="store_true", help="log each step to stderr")
    arguments = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO if arguments.verbose else logging.ERROR)

    if not arguments.input_dir.is_dir():
        parser.error(f"not a directory: {arguments.input_dir}")
    paths = sorted(p for p in arguments.input_dir.iterdir() if p.suffix.lower() == ".pdf")
    if not paths:
        parser.error(f"no PDF files in {arguments.input_dir}")
    try:
        settings = Settings()
    except ValidationError as error:
        parser.error("; ".join(issue["msg"].removeprefix("Value error, ") for issue in error.errors()))

    pipeline = InvoicePipeline.from_settings(settings)
    rows = []
    for path in paths:
        try:
            rows.append(summary_row(pipeline.process(path.read_bytes(), path.name)))
        except Exception as error:  # One bad write must not stop the rest of the batch.
            logger.error("%s could not be recorded", path.name, exc_info=arguments.verbose)
            rows.append((clean_text(path.name), FAILED, "-", "-", "-", type(error).__name__))

    counts = Counter(row[1] for row in rows)
    labels = [*Status, *([FAILED] if counts[FAILED] else [])]
    print(format_table(rows))
    print(f"\n{len(rows)} processed: " + ", ".join(f"{counts[name]} {name}" for name in labels))
    return 1 if counts[FAILED] else 0


if __name__ == "__main__":
    sys.exit(main())
