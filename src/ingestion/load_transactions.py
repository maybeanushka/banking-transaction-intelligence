"""Idempotent batch loader from cleaned CSV into PostgreSQL.

Uses a transaction-scoped temporary staging table, PostgreSQL COPY for fast
batch loading, and INSERT ... ON CONFLICT (transaction_id) DO NOTHING so
rerunning the loader never creates duplicate records.
"""

from __future__ import annotations

import argparse
import io
from pathlib import Path
import time
from typing import Any

import pandas as pd
import psycopg2

from src.database.config import DatabaseConfig, load_database_config
from src.preprocessing.validate_transactions import (
    REQUIRED_CLEAN_COLUMNS,
    ValidationError,
)

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CLEAN_PATH = PROJECT_ROOT / "data" / "processed" / "transactions_clean.csv"
DEFAULT_SCHEMA_PATH = PROJECT_ROOT / "database" / "schema.sql"

COPY_COLUMNS = ", ".join(REQUIRED_CLEAN_COLUMNS)
CREATE_TEMP_SQL = """
CREATE TEMP TABLE tmp_transactions (
    LIKE transactions INCLUDING DEFAULTS
) ON COMMIT DROP;
"""
COPY_SQL = f"COPY tmp_transactions ({COPY_COLUMNS}) FROM STDIN WITH (FORMAT CSV)"
INSERT_SQL = f"""
INSERT INTO transactions ({COPY_COLUMNS})
SELECT {COPY_COLUMNS}
FROM tmp_transactions
ON CONFLICT (transaction_id) DO NOTHING;
"""


def validate_batch_for_load(df: pd.DataFrame, batch_number: int = 1) -> None:
    """Perform lightweight safety checks on a cleaned batch before DB load."""
    prefix = f"[Batch {batch_number}]"
    missing = [col for col in REQUIRED_CLEAN_COLUMNS if col not in df.columns]
    if missing:
        raise ValidationError(f"{prefix} Missing column(s) for DB load: {missing}")
    if df.empty:
        raise ValidationError(f"{prefix} Empty batch.")
    if df[REQUIRED_CLEAN_COLUMNS].isna().any().any():
        nulls = df[REQUIRED_CLEAN_COLUMNS].isna().sum()
        raise ValidationError(
            f"{prefix} Null values found before DB load: {nulls[nulls > 0].to_dict()}"
        )
    dup_count = int(df.duplicated(subset=["transaction_id"]).sum())
    if dup_count > 0:
        raise ValidationError(
            f"{prefix} Duplicate transaction_id(s) inside batch: {dup_count:,}"
        )


def init_schema(conn: Any, schema_path: Path = DEFAULT_SCHEMA_PATH) -> None:
    """Execute database/schema.sql idempotently inside a transaction."""
    if not schema_path.exists():
        raise FileNotFoundError(f"Schema SQL file not found: {schema_path}")
    ddl = schema_path.read_text(encoding="utf-8")
    with conn:
        with conn.cursor() as cur:
            cur.execute(ddl)


def load_batch_idempotent(conn: Any, batch_df: pd.DataFrame) -> int:
    """Load one cleaned DataFrame batch idempotently inside a single transaction.

    Returns the number of newly inserted rows (existing IDs are skipped cleanly).
    """
    buffer = io.StringIO()
    batch_df[REQUIRED_CLEAN_COLUMNS].to_csv(
        buffer,
        index=False,
        header=False,
        float_format="%.2f",
    )
    buffer.seek(0)

    try:
        with conn.cursor() as cur:
            cur.execute(CREATE_TEMP_SQL)
            cur.copy_expert(COPY_SQL, buffer)
            cur.execute(INSERT_SQL)
            inserted = int(cur.rowcount) if cur.rowcount is not None else 0
        conn.commit()
        return inserted
    except Exception:
        conn.rollback()
        raise


def load_transactions_to_postgres(
    input_path: Path = DEFAULT_CLEAN_PATH,
    schema_path: Path = DEFAULT_SCHEMA_PATH,
    batch_size: int = 100_000,
    run_init_schema: bool = False,
    db_config: DatabaseConfig | None = None,
    conn: Any | None = None,
) -> dict[str, Any]:
    """Read cleaned CSV in batches and load idempotently into PostgreSQL."""
    if not input_path.exists():
        raise FileNotFoundError(f"Cleaned CSV not found: {input_path}")
    if batch_size <= 0:
        raise ValueError(f"batch_size must be positive, got: {batch_size}")

    owns_conn = conn is None
    if owns_conn:
        cfg = db_config or load_database_config()
        conn = psycopg2.connect(**cfg.to_psycopg2_kwargs())

    start_time = time.perf_counter()
    rows_read = 0
    rows_inserted = 0
    batches_processed = 0

    try:
        if run_init_schema:
            init_schema(conn, schema_path=schema_path)

        reader = pd.read_csv(
            input_path,
            chunksize=batch_size,
            dtype={
                "transaction_id": "str",
                "step": "int64",
                "type": "str",
                "amount": "float64",
                "name_orig": "str",
                "old_balance_org": "float64",
                "new_balance_orig": "float64",
                "name_dest": "str",
                "old_balance_dest": "float64",
                "new_balance_dest": "float64",
                "is_fraud_source": "bool",
                "is_flagged_fraud_source": "bool",
                "is_zero_amount": "bool",
                "dest_is_merchant": "bool",
            },
        )

        for batch_num, batch_df in enumerate(reader, start=1):
            validate_batch_for_load(batch_df, batch_number=batch_num)
            inserted = load_batch_idempotent(conn, batch_df)
            rows_read += len(batch_df)
            rows_inserted += inserted
            batches_processed += 1
            skipped = len(batch_df) - inserted
            print(
                f"Batch {batch_num}: read={len(batch_df):,}, "
                f"inserted={inserted:,}, skipped={skipped:,} "
                f"(cumulative inserted: {rows_inserted:,})"
            )

        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT
                    COUNT(*),
                    COALESCE(SUM(CASE WHEN is_fraud_source THEN 1 ELSE 0 END), 0),
                    COALESCE(SUM(CASE WHEN is_flagged_fraud_source THEN 1 ELSE 0 END), 0),
                    COALESCE(SUM(CASE WHEN is_zero_amount THEN 1 ELSE 0 END), 0),
                    COALESCE(SUM(CASE WHEN dest_is_merchant THEN 1 ELSE 0 END), 0)
                FROM transactions;
                """
            )
            db_total, db_fraud, db_flagged, db_zero, db_merchant = cur.fetchone()
    finally:
        if owns_conn and conn is not None:
            conn.close()

    duration_seconds = round(time.perf_counter() - start_time, 2)
    return {
        "batches_processed": batches_processed,
        "rows_read": rows_read,
        "rows_inserted": rows_inserted,
        "rows_skipped": rows_read - rows_inserted,
        "duration_seconds": duration_seconds,
        "db_total_rows": int(db_total),
        "db_fraud_count": int(db_fraud),
        "db_flagged_count": int(db_flagged),
        "db_zero_amount_count": int(db_zero),
        "db_merchant_dest_count": int(db_merchant),
    }


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Idempotently load cleaned transactions CSV into PostgreSQL."
    )
    parser.add_argument("--input", type=Path, default=DEFAULT_CLEAN_PATH)
    parser.add_argument("--schema", type=Path, default=DEFAULT_SCHEMA_PATH)
    parser.add_argument("--batch-size", type=int, default=100_000)
    parser.add_argument(
        "--init-schema",
        action="store_true",
        help="Run database/schema.sql before loading batches.",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    summary = load_transactions_to_postgres(
        input_path=args.input,
        schema_path=args.schema,
        batch_size=args.batch_size,
        run_init_schema=args.init_schema,
    )
    print(
        f"\nIngestion complete in {summary['duration_seconds']:.2f}s | "
        f"read: {summary['rows_read']:,} | inserted: {summary['rows_inserted']:,} | "
        f"skipped: {summary['rows_skipped']:,} | "
        f"db_total: {summary['db_total_rows']:,} | "
        f"is_fraud_source: {summary['db_fraud_count']:,} | "
        f"is_flagged_fraud_source: {summary['db_flagged_count']:,}"
    )


if __name__ == "__main__":
    main()
