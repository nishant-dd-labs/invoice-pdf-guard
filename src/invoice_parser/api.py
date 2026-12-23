"""HTTP service. Run with: uvicorn invoice_parser.api:create_app --factory"""

import logging
from pathlib import PurePosixPath
from typing import Annotated, Any

from fastapi import FastAPI, HTTPException, Query, UploadFile

from invoice_parser.config import Settings
from invoice_parser.pipeline import InvoicePipeline
from invoice_parser.schemas import ProcessingOutcome

MAX_UPLOAD_BYTES = 10 * 1024 * 1024
PDF_SIGNATURE = b"%PDF-"


def create_app(settings: Settings | None = None) -> FastAPI:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s %(message)s")
    settings = settings or Settings()
    pipeline = InvoicePipeline.from_settings(settings)
    app = FastAPI(title="invoice-pdf-guard", version="1.0.0")

    @app.post("/process-invoice")
    def process_invoice(file: UploadFile) -> ProcessingOutcome:
        pdf = file.file.read(MAX_UPLOAD_BYTES + 1)
        if len(pdf) > MAX_UPLOAD_BYTES:
            raise HTTPException(413, "PDF exceeds the 10 MB limit")
        if not pdf.startswith(PDF_SIGNATURE):
            raise HTTPException(415, "Upload must be a PDF file")
        name = PurePosixPath((file.filename or "").replace("\\", "/")).name
        return pipeline.process(pdf, name or "upload.pdf")

    @app.get("/ledger")
    def ledger(limit: Annotated[int, Query(ge=1, le=1000)] = 100) -> list[dict[str, Any]]:
        return pipeline.ledger.entries(limit)

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "mode": settings.mode}

    return app
