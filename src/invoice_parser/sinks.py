"""Where results go: an expense sheet with two tabs, and an alert channel."""

import json
import logging
import os
from collections.abc import Sequence
from decimal import Decimal
from pathlib import Path
from typing import Protocol

import gspread
import httpx
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font
from openpyxl.utils import get_column_letter

from invoice_parser.config import Settings

logger = logging.getLogger(__name__)

APPROVED_TAB = "Approved_Expenses"
REVIEW_TAB = "Needs_Review"

SHEET_COLUMNS = {
    APPROVED_TAB: (
        "processed_at",
        "vendor_name",
        "invoice_number",
        "invoice_date",
        "currency",
        "subtotal",
        "tax",
        "total_amount",
        "source_file",
        "dedupe_key",
    ),
    REVIEW_TAB: (
        "processed_at",
        "source_file",
        "status_reason",
        "raw_vendor",
        "raw_invoice_no",
        "raw_total",
    ),
}

Cell = str | Decimal | None


class SheetSink(Protocol):
    def append(self, tab: str, row: Sequence[Cell]) -> None: ...


class AlertSink(Protocol):
    def send(self, source_file: str, reasons: list[str], occurred_at: str) -> None: ...


class ExcelSheet:
    """Local workbook. Callers must serialize appends, see Ledger.transaction."""

    def __init__(self, path: Path):
        self._path = path
        path.parent.mkdir(parents=True, exist_ok=True)

    def append(self, tab: str, row: Sequence[Cell]) -> None:
        workbook = load_workbook(self._path) if self._path.exists() else self._new_workbook()
        sheet = workbook[tab]
        row_number = sheet.max_row + 1
        for column, value in enumerate(row, start=1):
            cell = sheet.cell(row_number, column, value)
            if isinstance(value, str):
                cell.data_type = "s"  # Invoice text such as "=HYPERLINK(...)" stays text.
            elif isinstance(value, Decimal):
                cell.number_format = "#,##0.00"

        # Replace the file in one step so a crash cannot leave a half-written workbook.
        temporary = self._path.with_suffix(".tmp")
        workbook.save(temporary)
        os.replace(temporary, self._path)

    @staticmethod
    def _new_workbook() -> Workbook:
        workbook = Workbook()
        workbook.remove(workbook.active)
        for tab, columns in SHEET_COLUMNS.items():
            sheet = workbook.create_sheet(tab)
            sheet.append(columns)
            sheet.freeze_panes = "A2"
            for index, name in enumerate(columns, start=1):
                sheet.cell(1, index).font = Font(bold=True)
                width = 60 if name == "status_reason" else 26
                sheet.column_dimensions[get_column_letter(index)].width = width
        return workbook


class GoogleSheet:
    REQUEST_TIMEOUT_SECONDS = 30

    def __init__(self, sheet_id: str, service_account_file: Path):
        client = gspread.service_account(filename=service_account_file)
        client.set_timeout(self.REQUEST_TIMEOUT_SECONDS)
        self._spreadsheet = client.open_by_key(sheet_id)
        existing = {worksheet.title for worksheet in self._spreadsheet.worksheets()}
        for tab, columns in SHEET_COLUMNS.items():
            if tab not in existing:
                worksheet = self._spreadsheet.add_worksheet(tab, rows=1000, cols=len(columns))
                worksheet.append_row(list(columns), value_input_option="RAW")

    def append(self, tab: str, row: Sequence[Cell]) -> None:
        values = [float(value) if isinstance(value, Decimal) else value for value in row]
        # RAW stores the text as typed, so a leading "=" is never evaluated.
        self._spreadsheet.worksheet(tab).append_row(values, value_input_option="RAW")


class JsonlAlerts:
    def __init__(self, path: Path):
        self._path = path
        path.parent.mkdir(parents=True, exist_ok=True)

    def send(self, source_file: str, reasons: list[str], occurred_at: str) -> None:
        alert = {"occurred_at": occurred_at, "source_file": source_file, "reasons": reasons}
        with self._path.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(alert) + "\n")


class SlackAlerts:
    def __init__(self, webhook_url: str, client: httpx.Client | None = None):
        self._webhook_url = webhook_url
        self._client = client or httpx.Client(timeout=10)

    def send(self, source_file: str, reasons: list[str], occurred_at: str) -> None:
        text = f"Invoice needs review: {source_file}\n" + "\n".join(f"- {r}" for r in reasons)
        for character, escaped in (("&", "&amp;"), ("<", "&lt;"), (">", "&gt;")):
            text = text.replace(character, escaped)
        try:
            self._client.post(self._webhook_url, json={"text": text}).raise_for_status()
        except httpx.HTTPError as error:
            # The review row is already saved. The error text would expose the webhook URL.
            logger.error("Slack alert failed for %s: %s", source_file, type(error).__name__)


def build_sheet(settings: Settings) -> SheetSink:
    if settings.mode == "mock":
        return ExcelSheet(settings.output_dir / "expenses_sheet.xlsx")
    return GoogleSheet(settings.google_sheet_id, settings.google_service_account_file)


def build_alerts(settings: Settings) -> AlertSink:
    if settings.mode == "live" and settings.slack_webhook_url:
        return SlackAlerts(settings.slack_webhook_url.get_secret_value())
    return JsonlAlerts(settings.output_dir / "alerts.jsonl")
