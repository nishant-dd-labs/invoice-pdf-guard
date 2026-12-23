"""SQLite ledger of approved invoices. Its primary key is what blocks duplicates."""

import hashlib
import re
import sqlite3
import unicodedata
from collections.abc import Iterator
from contextlib import closing, contextmanager
from pathlib import Path
from typing import Any

from invoice_parser.schemas import InvoiceRecord

SCHEMA = """
CREATE TABLE IF NOT EXISTS processed_invoices (
    dedupe_key     TEXT PRIMARY KEY,
    vendor_name    TEXT NOT NULL,
    invoice_number TEXT NOT NULL,
    invoice_date   TEXT,
    currency       TEXT NOT NULL,
    total_amount   TEXT NOT NULL,
    source_file    TEXT NOT NULL,
    processed_at   TEXT NOT NULL
)
"""


def build_dedupe_key(invoice: InvoiceRecord) -> str:
    """Hash vendor, invoice number and total, ignoring case, spacing and vendor punctuation."""
    vendor = unicodedata.normalize("NFKC", invoice.vendor_name).casefold()
    vendor = " ".join(re.sub(r"[^\w\s]", " ", vendor).split())
    number = "".join(unicodedata.normalize("NFKC", invoice.invoice_number).upper().split())
    return hashlib.sha256(f"{vendor}|{number}|{invoice.total_amount:.2f}".encode()).hexdigest()


class Ledger:
    LOCK_TIMEOUT_SECONDS = 60

    def __init__(self, path: Path):
        self._path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self._connect()) as connection:
            connection.execute(SCHEMA)

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(
            self._path, timeout=self.LOCK_TIMEOUT_SECONDS, isolation_level=None
        )
        connection.row_factory = sqlite3.Row
        return connection

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        """Hold the write lock for the block, and roll back if the block raises.

        Sheet writes happen inside this block. That serializes them across
        processes, and a failed write leaves no ledger entry behind to block a retry.
        """
        with closing(self._connect()) as connection:
            connection.execute("BEGIN IMMEDIATE")
            try:
                yield connection
            except BaseException:
                connection.execute("ROLLBACK")
                raise
            connection.execute("COMMIT")

    @staticmethod
    def register(
        connection: sqlite3.Connection, invoice: InvoiceRecord, dedupe_key: str, processed_at: str
    ) -> bool:
        """Record the invoice. Returns False if its key is already present."""
        cursor = connection.execute(
            "INSERT INTO processed_invoices VALUES (?, ?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT (dedupe_key) DO NOTHING",
            (
                dedupe_key,
                invoice.vendor_name,
                invoice.invoice_number,
                invoice.invoice_date.isoformat() if invoice.invoice_date else None,
                invoice.currency,
                f"{invoice.total_amount:.2f}",
                invoice.source_file,
                processed_at,
            ),
        )
        return cursor.rowcount == 1

    def entries(self, limit: int = 100) -> list[dict[str, Any]]:
        """Return approved invoices, newest first."""
        with closing(self._connect()) as connection:
            rows = connection.execute(
                "SELECT * FROM processed_invoices ORDER BY rowid DESC LIMIT ?", (limit,)
            )
            return [dict(row) for row in rows]
