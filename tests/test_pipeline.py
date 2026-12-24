"""End-to-end checks on the sample PDFs. Each test gets its own database and output."""

import json
from decimal import Decimal
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook

from invoice_parser.api import create_app
from invoice_parser.config import Settings
from invoice_parser.extractor import OpenAICompatExtractor
from invoice_parser.pipeline import InvoicePipeline
from invoice_parser.schemas import ProcessingOutcome, Status

SAMPLES_DIR = Path(__file__).resolve().parent.parent / "samples"


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return Settings(
        _env_file=None,
        mode="mock",
        output_dir=tmp_path / "output",
        db_path=tmp_path / "ledger.db",
    )


@pytest.fixture
def pipeline(settings: Settings) -> InvoicePipeline:
    return InvoicePipeline.from_settings(settings)


def process_sample(pipeline: InvoicePipeline, name: str) -> ProcessingOutcome:
    return pipeline.process((SAMPLES_DIR / name).read_bytes(), name)


def sheet_rows(settings: Settings, tab: str) -> list[dict]:
    sheet = load_workbook(settings.output_dir / "expenses_sheet.xlsx")[tab]
    header, *rows = sheet.iter_rows(values_only=True)
    return [dict(zip(header, row, strict=True)) for row in rows]


def alerts(settings: Settings) -> list[dict]:
    path = settings.output_dir / "alerts.jsonl"
    return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []


def test_clean_invoice_approved(pipeline, settings):
    outcome = process_sample(pipeline, "inv_001_clean.pdf")

    assert outcome.status is Status.APPROVED
    assert outcome.reasons == []
    assert len(outcome.invoice.line_items) == 3

    [row] = sheet_rows(settings, "Approved_Expenses")
    assert row["vendor_name"] == "Acme Cloud Inc"
    assert row["invoice_number"] == "INV-2026-101"
    assert (row["subtotal"], row["tax"], row["total_amount"]) == (1000, 80, 1080)
    assert row["dedupe_key"] == outcome.dedupe_key
    assert sheet_rows(settings, "Needs_Review") == []
    assert alerts(settings) == []


def test_messy_invoice_normalized(pipeline, settings):
    outcome = process_sample(pipeline, "inv_002_messy.pdf")

    assert outcome.status is Status.APPROVED
    assert outcome.invoice.vendor_name == "Bluepeak Logistics LLC"
    assert outcome.invoice.invoice_number == "BPL-7734"
    assert outcome.invoice.invoice_date.isoformat() == "2026-12-23"
    assert outcome.invoice.total_amount == Decimal("1250.50")

    [row] = sheet_rows(settings, "Approved_Expenses")
    assert row["invoice_date"] == "2026-12-23"
    assert row["total_amount"] == 1250.5


def test_composite_duplicate_blocked(pipeline, settings):
    original = process_sample(pipeline, "inv_001_clean.pdf")
    duplicate = process_sample(pipeline, "inv_001_duplicate.pdf")

    assert duplicate.status is Status.DUPLICATE_SKIPPED
    assert duplicate.invoice.vendor_name != original.invoice.vendor_name
    assert duplicate.dedupe_key == original.dedupe_key
    assert len(sheet_rows(settings, "Approved_Expenses")) == 1
    assert len(pipeline.ledger.entries()) == 1
    assert alerts(settings) == []


def test_math_mismatch_routed_to_needs_review(pipeline, settings):
    outcome = process_sample(pipeline, "inv_003_math_mismatch.pdf")

    assert outcome.status is Status.NEEDS_REVIEW
    assert outcome.reasons == ["total_mismatch: subtotal + tax 500.00 vs total 750.00"]

    [row] = sheet_rows(settings, "Needs_Review")
    assert row["raw_vendor"] == "Corvid Print Studio"
    assert row["raw_total"] == "750.00"
    assert sheet_rows(settings, "Approved_Expenses") == []
    assert pipeline.ledger.entries() == []
    [alert] = alerts(settings)
    assert alert["reasons"] == outcome.reasons


def test_unreadable_scan_routed_to_needs_review(pipeline, settings):
    outcome = process_sample(pipeline, "inv_004_scanned_blank.pdf")

    assert outcome.status is Status.NEEDS_REVIEW
    assert outcome.reasons == ["unreadable_or_scanned_pdf"]
    assert outcome.invoice is None

    [row] = sheet_rows(settings, "Needs_Review")
    assert row["source_file"] == "inv_004_scanned_blank.pdf"
    assert row["raw_vendor"] is None
    assert len(alerts(settings)) == 1


def test_fastapi_upload_e2e(settings):
    client = TestClient(create_app(settings))

    def upload(name: str, content: bytes):
        return client.post("/process-invoice", files={"file": (name, content, "application/pdf")})

    assert client.get("/health").json() == {"status": "ok", "mode": "mock"}

    first = upload("inv_001_clean.pdf", (SAMPLES_DIR / "inv_001_clean.pdf").read_bytes())
    assert first.status_code == 200
    assert first.json()["status"] == "approved"
    assert first.json()["invoice"]["total_amount"] == "1080.00"

    second = upload("inv_001_duplicate.pdf", (SAMPLES_DIR / "inv_001_duplicate.pdf").read_bytes())
    assert second.json()["status"] == "duplicate_skipped"

    [entry] = client.get("/ledger").json()
    assert entry["invoice_number"] == "INV-2026-101"
    assert upload("notes.txt", b"plain text").status_code == 415
    assert len(sheet_rows(settings, "Approved_Expenses")) == 1


def rate_limited_pipeline(
    settings: Settings, monkeypatch: pytest.MonkeyPatch, responses: list[httpx.Response]
) -> tuple[InvoicePipeline, list[float]]:
    """Pipeline whose model endpoint gives the responses in order. Also returns the waits."""
    waits: list[float] = []
    monkeypatch.setattr("invoice_parser.extractor.time.sleep", waits.append)
    remaining = iter(responses)
    client = httpx.Client(transport=httpx.MockTransport(lambda request: next(remaining)))
    pipeline = InvoicePipeline.from_settings(settings)
    pipeline._extractor = OpenAICompatExtractor("https://llm.test/v1", "key", "model", client)
    return pipeline, waits


def test_rate_limited_request_is_retried(settings, monkeypatch):
    fields = {
        "vendor_name": "Acme Cloud Inc",
        "invoice_number": "INV-2026-101",
        "invoice_date": "2026-12-01",
        "currency": "USD",
        "subtotal": 1000.00,
        "tax": 80.00,
        "total_amount": 1080.00,
        "line_items": [
            {"description": "Hosting", "quantity": 1, "unit_price": 1000.00, "line_total": 1000.00}
        ],
    }
    answer = {"choices": [{"message": {"content": json.dumps(fields)}}]}
    pipeline, waits = rate_limited_pipeline(
        settings,
        monkeypatch,
        [httpx.Response(429, headers={"retry-after": "1"}), httpx.Response(200, json=answer)],
    )

    outcome = process_sample(pipeline, "inv_001_clean.pdf")

    assert outcome.status is Status.APPROVED
    assert outcome.invoice.total_amount == Decimal("1080.00")
    assert waits == [1.0]


def test_persistent_rate_limit_routed_to_needs_review(settings, monkeypatch):
    pipeline, waits = rate_limited_pipeline(
        settings, monkeypatch, [httpx.Response(429) for _ in range(5)]
    )

    outcome = process_sample(pipeline, "inv_001_clean.pdf")

    assert outcome.status is Status.NEEDS_REVIEW
    assert outcome.reasons == ["extraction_failed: HTTP 429"]
    assert waits == [2.0, 4.0, 8.0, 16.0]
