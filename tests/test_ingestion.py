"""Tests for PostgreSQL configuration, schema, and idempotent batch ingestion."""

from __future__ import annotations

import csv
import io
from pathlib import Path

import pandas as pd
import pytest

from src.database.config import load_database_config
from src.ingestion.load_transactions import (
    load_batch_idempotent,
    load_transactions_to_postgres,
    validate_batch_for_load,
)
from src.preprocessing.clean_transactions import clean_chunk
from src.preprocessing.validate_transactions import ValidationError

PROJECT_ROOT = Path(__file__).resolve().parents[1]
SCHEMA_PATH = PROJECT_ROOT / "database" / "schema.sql"


class FakeCursor:
    """Minimal in-memory cursor emulating temp staging + COPY + ON CONFLICT."""

    def __init__(self, store: dict[str, tuple[str, ...]], fail_on_insert: bool = False):
        self.store = store
        self.staged: list[tuple[str, ...]] = []
        self.rowcount = 0
        self.executed: list[str] = []
        self.fail_on_insert = fail_on_insert

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def execute(self, sql: str):
        self.executed.append(sql)
        if "INSERT INTO transactions" in sql:
            if self.fail_on_insert:
                raise RuntimeError("Simulated DB insert failure")
            inserted = 0
            for row in self.staged:
                tx_id = row[0]
                if tx_id not in self.store:
                    self.store[tx_id] = row
                    inserted += 1
            self.rowcount = inserted
        elif "SELECT" in sql and "FROM transactions" in sql:
            rows = list(self.store.values())
            self._fetchone = (
                len(rows),
                sum(1 for r in rows if r[10] == "True"),
                sum(1 for r in rows if r[11] == "True"),
                sum(1 for r in rows if r[12] == "True"),
                sum(1 for r in rows if r[13] == "True"),
            )

    def copy_expert(self, sql: str, file_obj: io.StringIO):
        self.executed.append(sql)
        reader = csv.reader(file_obj)
        self.staged = [tuple(row) for row in reader]

    def fetchone(self):
        return self._fetchone


class FakeConnection:
    def __init__(self, fail_on_insert: bool = False):
        self.store: dict[str, tuple[str, ...]] = {}
        self.committed = 0
        self.rolled_back = 0
        self.fail_on_insert = fail_on_insert

    def cursor(self):
        return FakeCursor(self.store, fail_on_insert=self.fail_on_insert)

    def commit(self):
        self.committed += 1

    def rollback(self):
        self.rolled_back += 1


def _sample_clean_df() -> pd.DataFrame:
    raw = pd.DataFrame(
        [
            {
                "step": 1,
                "type": "PAYMENT",
                "amount": 500.25,
                "nameOrig": "C100",
                "oldbalanceOrg": 1000.00,
                "newbalanceOrig": 499.75,
                "nameDest": "M200",
                "oldbalanceDest": 0.00,
                "newbalanceDest": 0.00,
                "isFraud": 0,
                "isFlaggedFraud": 0,
            },
            {
                "step": 2,
                "type": "TRANSFER",
                "amount": 250.00,
                "nameOrig": "C101",
                "oldbalanceOrg": 250.00,
                "newbalanceOrig": 0.00,
                "nameDest": "C202",
                "oldbalanceDest": 10.00,
                "newbalanceDest": 260.00,
                "isFraud": 1,
                "isFlaggedFraud": 0,
            },
        ]
    )
    return clean_chunk(raw)


def test_load_database_config_missing_and_valid():
    with pytest.raises(ValueError, match="Missing required database"):
        load_database_config(environ={"DB_HOST": "localhost"})

    cfg = load_database_config(
        environ={
            "DB_HOST": "localhost",
            "DB_PORT": "5432",
            "DB_NAME": "banking_intelligence",
            "DB_USER": "postgres",
            "DB_PASSWORD": "p@ss/word",
        }
    )
    assert cfg.port == 5432
    assert cfg.dbname == "banking_intelligence"
    assert cfg.to_sqlalchemy_url().password == "p@ss/word"


def test_schema_sql_uses_numeric_18_2_and_separates_fraud_results():
    sql = SCHEMA_PATH.read_text(encoding="utf-8")
    assert "NUMERIC(18, 2)" in sql
    assert "transaction_id          CHAR(64)       PRIMARY KEY" in sql
    assert "is_fraud_source         BOOLEAN        NOT NULL" in sql
    assert "is_flagged_fraud_source BOOLEAN        NOT NULL" in sql
    assert "CREATE TABLE IF NOT EXISTS fraud_detection_results" in sql
    assert "REFERENCES transactions(transaction_id)" in sql


def test_validate_batch_for_load_rejects_bad_batches():
    df = _sample_clean_df()
    validate_batch_for_load(df, batch_number=1)

    with pytest.raises(ValidationError, match="Missing column"):
        validate_batch_for_load(df.drop(columns=["transaction_id"]))

    dup_df = pd.concat([df.iloc[:1], df.iloc[:1]], ignore_index=True)
    with pytest.raises(ValidationError, match="Duplicate transaction_id"):
        validate_batch_for_load(dup_df)


def test_load_batch_idempotent_commits_and_rolls_back_on_error():
    df = _sample_clean_df()
    conn = FakeConnection()

    first = load_batch_idempotent(conn, df)
    second = load_batch_idempotent(conn, df)
    assert first == 2
    assert second == 0
    assert conn.committed == 2
    assert conn.rolled_back == 0

    failing_conn = FakeConnection(fail_on_insert=True)
    with pytest.raises(RuntimeError, match="Simulated DB insert failure"):
        load_batch_idempotent(failing_conn, df)
    assert failing_conn.rolled_back == 1
    assert failing_conn.committed == 0


def test_load_transactions_to_postgres_idempotent_rerun(tmp_path: Path):
    clean_csv = tmp_path / "clean.csv"
    _sample_clean_df().to_csv(clean_csv, index=False, float_format="%.2f")
    conn = FakeConnection()

    run1 = load_transactions_to_postgres(input_path=clean_csv, batch_size=1, conn=conn)
    run2 = load_transactions_to_postgres(input_path=clean_csv, batch_size=1, conn=conn)

    assert run1["rows_read"] == 2
    assert run1["rows_inserted"] == 2
    assert run1["rows_skipped"] == 0
    assert run1["db_total_rows"] == 2
    assert run1["db_fraud_count"] == 1
    assert run1["db_merchant_dest_count"] == 1

    assert run2["rows_read"] == 2
    assert run2["rows_inserted"] == 0
    assert run2["rows_skipped"] == 2
    assert run2["db_total_rows"] == 2
