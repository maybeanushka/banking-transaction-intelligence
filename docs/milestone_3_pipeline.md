# Milestone 3 — Data Cleaning, Validation, and Ingestion Pipeline

> **Status:** **COMPLETE.** Preprocessing, validation, unit tests, schema initialization, full PostgreSQL ingestion (`6,362,620` rows), count reconciliation, idempotent rerun verification, and live rollback verification all passed.

---

## 1. Design Decisions

- **Immutable raw input:** `data/raw/PS_20174392719_1491204439457_log.csv` is read in chunks and never modified.
- **Monetary precision check:** Scanning raw string values revealed scientific-notation strings (e.g., `1.0E7`, `1.010284203E7`) representing exact 2-decimal-place currency amounts (`10000000.00`, `10102842.03`). All monetary columns are therefore safely mapped to `NUMERIC(18, 2)` in PostgreSQL and formatted to `%.2f` in cleaned outputs.
- **Deterministic surrogate `transaction_id`:** Lowercase 64-character SHA-256 hex digest of the canonical natural key:
  ```text
  sha256(f"{step}|{type}|{amount:.2f}|{nameOrig}|{nameDest}")
  ```
  Normalising `amount` to `2` decimal places guarantees `"1.0E7"` and `"10000000.00"` hash identically.
- **Collision & duplicate detection:** `validate_unique_transaction_ids()` checks both intra-chunk uniqueness (distinguishing true SHA-256 hash collisions across different natural keys from exact duplicate natural keys) and cross-chunk uniqueness using compact 32-byte raw digests.
- **No row drops & label independence:** All `16` zero-amount `CASH_OUT` rows are retained and flagged with `is_zero_amount = True`. Merchant destinations (`M`-prefixed `name_dest`) are flagged with `dest_is_merchant = True`. Source fraud labels (`is_fraud_source`, `is_flagged_fraud_source`) are preserved identically and never used to decide cleaning or filtering.
- **Schema separation:** In `database/schema.sql`, source labels live on `transactions` (`is_fraud_source`, `is_flagged_fraud_source`), while future project-generated rule outputs and risk scores live separately in `fraud_detection_results`.
- **Fast, idempotent PostgreSQL loading:** `src/ingestion/load_transactions.py` reads the cleaned CSV in batches, loads each batch into a transaction-scoped `TEMP TABLE` via PostgreSQL `COPY`, and executes `INSERT ... ON CONFLICT (transaction_id) DO NOTHING`. Each batch commits atomically and rolls back on error.

---

## 2. Files Added

- `database/schema.sql` — Idempotent DDL for `transactions`, `accounts`, and `fraud_detection_results`.
- `src/database/config.py` — Environment-variable PostgreSQL config loader (`python-dotenv`, zero hardcoded credentials).
- `src/preprocessing/validate_transactions.py` — Critical schema, null/blank, type, step, non-negativity, label-preservation, merchant, ID uniqueness/collision, and reconciliation validators.
- `src/preprocessing/clean_transactions.py` — Chunked cleaning + validation pipeline producing `data/processed/transactions_clean.csv` and `data/processed/validation_report.json`.
- `src/ingestion/load_transactions.py` — Batched, transactional, idempotent PostgreSQL loader (`COPY` + staging table + `ON CONFLICT DO NOTHING`).
- `tests/test_preprocessing.py` — Unit and sample end-to-end preprocessing/validation tests.
- `tests/test_ingestion.py` — Config, schema, batch validation, and mocked idempotent DB ingestion tests.

---

## 3. Commands to Run

### Run unit tests
```powershell
.\.venv\Scripts\python.exe -m pytest -v
```

### Run preprocessing & validation
Quick sample test:
```powershell
.\.venv\Scripts\python.exe -m src.preprocessing.clean_transactions --max-rows 10000 --chunksize 5000 --output data\processed\_sample_check.csv --report data\processed\_sample_report.json
```

Full dataset:
```powershell
.\.venv\Scripts\python.exe -m src.preprocessing.clean_transactions --chunksize 250000
```

### Configure PostgreSQL & run ingestion (requires `.env`)
1. Copy `.env.example` to `.env` and fill in your local PostgreSQL password (never commit `.env`).
2. Ensure the `banking_intelligence` database exists:
   ```powershell
   psql -U postgres -c "CREATE DATABASE banking_intelligence;"
   ```
3. Run ingestion (initialises schema on first run):
   ```powershell
   .\.venv\Scripts\python.exe -m src.ingestion.load_transactions --init-schema --batch-size 100000
   ```
4. Re-run ingestion to verify idempotency (should report `inserted: 0`, `skipped: 6,362,620`):
   ```powershell
   .\.venv\Scripts\python.exe -m src.ingestion.load_transactions --batch-size 100000
   ```

---

## 4. Actual Verified Results

### Unit Tests
- `pytest -v`: **18 passed in 1.07s**.

### Full Preprocessing & Validation (`validation_report.json`)
- **Status:** `PASSED`
- **Duration:** `97.48s` (`26` chunks of `250,000` rows)
- **Raw rows / clean rows:** `6,362,620` / `6,362,620`
- **Unique `transaction_id`s:** `6,362,620` (`0` duplicates, `0` collisions)
- **Source `is_fraud_source = True`:** `8,213` (raw: `8,213`)
- **Source `is_flagged_fraud_source = True`:** `16` (raw: `16`)
- **Zero-amount rows retained (`is_zero_amount = True`):** `16` (raw: `16`)
- **Merchant destination rows (`dest_is_merchant = True`):** `2,151,495` (`0` nonzero merchant balances)
- **Output file:** `data/processed/transactions_clean.csv` (`1,053,022,240` bytes, ignored by Git)

### Live PostgreSQL Ingestion (`banking_intelligence`, PostgreSQL 19.0 on `localhost:5432`)

**Run 1 — Schema init + full load (`--init-schema --batch-size 100000`):**
- **Batches:** `64` (`63 × 100,000` + `1 × 62,620`)
- **Duration:** `609.84s` (~`10m 10s`)
- **Rows read:** `6,362,620` | **Inserted:** `6,362,620` | **Skipped:** `0`
- **Database total:** `6,362,620`

**Reconciliation vs `validation_report.json`:**
| Metric | PostgreSQL | Validation Report | Match |
|---|---:|---:|---|
| `total_rows` | `6,362,620` | `6,362,620` | `True` |
| `is_fraud_source` | `8,213` | `8,213` | `True` |
| `is_flagged_fraud_source` | `16` | `16` | `True` |
| `is_zero_amount` | `16` | `16` | `True` |
| `dest_is_merchant` | `2,151,495` | `2,151,495` | `True` |
| `merchant_nonzero_bal` | `0` | `0` | `True` |

- `step` range: `1 .. 743`
- `amount` range: `0.00 .. 92,445,516.64` | Total sum: `1,144,392,944,759.77`
- `accounts` table rows: `0` (not yet populated)
- `fraud_detection_results` table rows: `0` (kept strictly separate from source labels)

**Run 2 — Idempotency check (`--batch-size 100000`):**
- **Duration:** `329.92s` (~`5m 30s`)
- **Rows read:** `6,362,620` | **Inserted:** `0` | **Skipped:** `6,362,620`
- **Database total:** `6,362,620` (zero duplicates created)

**Live Rollback Verification:**
- Passed a synthetic 2-row batch containing 1 valid row and 1 invalid row (`amount = -1.00`) to `load_batch_idempotent()`.
- Raised `CheckViolation: new row for relation "transactions" violates check constraint "transactions_amount_check"`.
- Leftover synthetic rows in `transactions`: **`0`**.
- Total rows in `transactions` after rollback: **`6,362,620`**.

> **Performance note:** With random SHA-256 `CHAR(64)` primary keys and default local PostgreSQL `shared_buffers`, `INSERT ... ON CONFLICT` performs random B-tree lookups during loading (~10m initial load, ~5.5m idempotent re-check). Analytical query performance indexes will be added in Milestone 4 (`database/indexes.sql`).
