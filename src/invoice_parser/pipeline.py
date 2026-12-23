"""Processing flow for one PDF: extract, validate, deduplicate, record."""

import logging
from datetime import UTC, datetime
from typing import Any, Self

from pydantic import ValidationError

from invoice_parser.config import Settings
from invoice_parser.extractor import (
    ExtractionError,
    InvoiceExtractor,
    build_extractor,
    extract_text,
)
from invoice_parser.ledger import Ledger, build_dedupe_key
from invoice_parser.schemas import InvoiceRecord, ProcessingOutcome, Status, clean_text
from invoice_parser.sinks import (
    APPROVED_TAB,
    REVIEW_TAB,
    AlertSink,
    SheetSink,
    build_alerts,
    build_sheet,
)
from invoice_parser.validator import validate_invoice

logger = logging.getLogger(__name__)

MIN_TEXT_LENGTH = 30


class InvoicePipeline:
    def __init__(
        self, extractor: InvoiceExtractor, ledger: Ledger, sheet: SheetSink, alerts: AlertSink
    ):
        self._extractor = extractor
        self.ledger = ledger
        self._sheet = sheet
        self._alerts = alerts

    @classmethod
    def from_settings(cls, settings: Settings) -> Self:
        # HTTP client request logs would include the Slack webhook URL.
        logging.getLogger("httpx").setLevel(logging.WARNING)
        return cls(
            extractor=build_extractor(settings),
            ledger=Ledger(settings.db_path),
            sheet=build_sheet(settings),
            alerts=build_alerts(settings),
        )

    def process(self, pdf: bytes, source_file: str) -> ProcessingOutcome:
        source_file = clean_text(source_file)
        text = extract_text(pdf)
        if len(text) < MIN_TEXT_LENGTH:
            return self._needs_review(source_file, ["unreadable_or_scanned_pdf"])

        try:
            fields = self._extractor.extract(text)
        except ExtractionError as error:
            return self._needs_review(source_file, [f"extraction_failed: {error}"])

        try:
            invoice = InvoiceRecord.model_validate({**fields, "source_file": source_file})
        except ValidationError as error:
            reasons = [
                f"invalid_{'.'.join(str(part) for part in issue['loc'])}"
                for issue in error.errors()
            ]
            return self._needs_review(source_file, reasons, fields)

        reasons = validate_invoice(invoice)
        if reasons:
            return self._needs_review(source_file, reasons, fields, invoice)
        return self._approve_once(invoice)

    def _approve_once(self, invoice: InvoiceRecord) -> ProcessingOutcome:
        dedupe_key = build_dedupe_key(invoice)
        processed_at = _now()
        with self.ledger.transaction() as connection:
            is_new = self.ledger.register(connection, invoice, dedupe_key, processed_at)
            if is_new:
                self._sheet.append(
                    APPROVED_TAB,
                    [
                        processed_at,
                        invoice.vendor_name,
                        invoice.invoice_number,
                        invoice.invoice_date.isoformat() if invoice.invoice_date else None,
                        invoice.currency,
                        invoice.subtotal,
                        invoice.tax,
                        invoice.total_amount,
                        invoice.source_file,
                        dedupe_key,
                    ],
                )
        status = Status.APPROVED if is_new else Status.DUPLICATE_SKIPPED
        logger.info("%s: %s", invoice.source_file, status)
        return ProcessingOutcome(
            source_file=invoice.source_file,
            status=status,
            reasons=[] if is_new else ["duplicate_of_approved_invoice"],
            dedupe_key=dedupe_key,
            invoice=invoice,
        )

    def _needs_review(
        self,
        source_file: str,
        reasons: list[str],
        fields: dict[str, Any] | None = None,
        invoice: InvoiceRecord | None = None,
    ) -> ProcessingOutcome:
        fields = fields or {}
        processed_at = _now()
        with self.ledger.transaction():
            self._sheet.append(
                REVIEW_TAB,
                [
                    processed_at,
                    source_file,
                    "; ".join(reasons),
                    clean_text(fields.get("vendor_name")),
                    clean_text(fields.get("invoice_number")),
                    clean_text(fields.get("total_amount")),
                ],
            )
        self._alerts.send(source_file, reasons, processed_at)
        logger.info("%s: %s (%s)", source_file, Status.NEEDS_REVIEW, "; ".join(reasons))
        return ProcessingOutcome(
            source_file=source_file, status=Status.NEEDS_REVIEW, reasons=reasons, invoice=invoice
        )


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")
