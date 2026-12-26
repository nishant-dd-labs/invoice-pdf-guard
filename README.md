# invoice-pdf-guard

Reads PDF invoices into an expense sheet, and stops the ones that should not be paid without a second look.

Typing invoices into a spreadsheet is slow. Automating it carelessly is worse, because a misread total or an invoice submitted twice becomes a wrong payment. This service approves an invoice only when its numbers add up and it has not been seen before. Everything else lands in a review tab with the reason, and problem files raise an alert.

![CLI summary and the two sheet tabs after processing the sample invoices](docs/output_preview.png)

The preview shows a real run on the five PDFs in `samples/`, in mock mode with the offline label reader. A few columns are left out or shortened to fit.

## Quickstart

Requires Python 3.11 or newer. The default mock mode runs offline and needs no accounts or keys.

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
python -m invoice_parser.cli --input-dir ./samples
```

Results are written to `output/expenses_sheet.xlsx` and `output/alerts.jsonl`. The ledger remembers approved invoices, so a second run reports them as duplicates. Delete `output/` to start over.

Run the tests with `pytest`.

## How it works

![Processing flow from PDF to approved, duplicate or review](docs/architecture.png)

| Outcome | When | What is written |
| --- | --- | --- |
| `approved` | All checks pass and the invoice is new | Row in `Approved_Expenses`, ledger entry |
| `duplicate_skipped` | Same vendor, invoice number and total as an approved invoice | Nothing |
| `needs_review` | Unreadable file, missing or invalid fields, or totals that do not reconcile | Row in `Needs_Review`, alert |

| Module | Responsibility |
| --- | --- |
| `extractor.py` | PDF text, then fields through the offline parser or an LLM API |
| `schemas.py` | Typed records, amount and date normalization |
| `validator.py` | Required fields and arithmetic checks |
| `ledger.py` | SQLite ledger and duplicate key |
| `sinks.py` | Excel or Google Sheets, Slack or a local alert file |
| `pipeline.py` | The flow above, shared by the CLI and the API |

The diagram source is `docs/architecture.mmd`.

## Safeguards

- **Arithmetic is checked in code, not by the model.** Line items must sum to the subtotal, and subtotal plus tax must equal the total, each within 0.02.
- **Duplicates are caught despite formatting.** The key is a SHA-256 hash of vendor, invoice number and total after normalizing case, spacing and vendor punctuation, so `Acme Cloud Inc` and `ACME CLOUD INC.` match.
- **A failed sheet write does not lose an invoice.** The ledger entry and the sheet row share one transaction. If the write fails, the ledger rolls back and the file can be processed again.
- **Parallel runs do not collide.** Writes are serialized through the ledger lock.
- **Ambiguous values are not guessed.** An amount such as `1.250` goes to review, since it could mean 1.25 or 1,250.
- **Invoice text cannot run as a formula.** Text starting with `=` is stored as plain text in both Excel and Google Sheets.

## API

```bash
uvicorn invoice_parser.api:create_app --factory --port 8000
curl -F "file=@samples/inv_001_clean.pdf" http://localhost:8000/process-invoice
```

| Endpoint | Purpose |
| --- | --- |
| `POST /process-invoice` | Process one PDF, up to 10 MB, sent as form field `file` |
| `GET /ledger?limit=100` | Approved invoices, newest first |
| `GET /health` | Status and current mode |

Interactive documentation is served at `/docs`.

## Going live

1. Copy `.env.example` to `.env` and set `MODE=live`. Startup fails with a list of anything missing.
2. Set `LLM_API_URL`, `LLM_API_KEY` and `LLM_MODEL` for any chat completions endpoint that supports JSON output. Invoice text is sent to that provider.
3. Create a Google service account, share the spreadsheet with it as an editor, then set `GOOGLE_SHEET_ID` and `GOOGLE_SERVICE_ACCOUNT_FILE`. Missing tabs are created on startup.
4. Set `SLACK_WEBHOOK_URL` to send alerts to a Slack channel.
5. To watch a Drive folder, import `workflows/n8n_drive_trigger.json` into n8n, connect a Google Drive credential, and set the folder ID and API address. To use the service account from step 3, share the folder with it and set the credential type to Service Account in both Drive nodes.

The API has no authentication of its own. Keep it on a private network or behind a gateway that adds it.

## Run on real services

Run on 25 December 2026 with `openai/gpt-oss-120b` on Groq, a real Google Sheet and Slack. The five samples gave the same result as in mock mode: 2 approved, 1 duplicate, 2 to review.

On ten more made-up invoices with other layouts, 62 of 63 fields were read correctly, all ten got the expected status, and no invoice with a wrong amount was approved. The tenth is only a picture, so it has no fields to count. The one miss was a vendor name written as a formula, `=HYPERLINK("x")`. The model left it out, and the invoice went to review.

The invoices and the expected answers are in `demo/`.

The n8n Drive workflow was run on 26 December 2026 with n8n 3.7.5 and a service account. The five samples, dropped into a real Drive folder together, gave the same result, and the next check did not process them again. Signing in to Drive with OAuth has not been tested.

## Known limits

- Scanned PDFs are sent to review. OCR is not included.
- Slash dates are read month first, so `03/04/2026` is March 4.
- The offline parser reads labelled fields like those in the samples. Varied real-world layouts need live mode.
- If Google Sheets saves a row but its response is lost, a retry can add that row twice. The `dedupe_key` column makes such rows easy to find.
