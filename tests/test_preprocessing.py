"""Tests for PaySim preprocessing, deterministic IDs, and validation."""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd
import pytest

from src.preprocessing.clean_transactions import (
    clean_chunk,
    compute_transaction_id,
    run_preprocessing,
)
from src.preprocessing.validate_transactions import (
    ValidationError,
    validate_clean_chunk,
    validate_raw_chunk,
    validate_unique_transaction_ids,
)


def _sample_raw_df() -> pd.DataFrame:
    return pd.DataFrame(
        [
            {
                "step": 1,
                "type": "PAYMENT",
                "amount": 9839.64,
                "nameOrig": "C1231006815",
                "oldbalanceOrg": 170136.00,
                "newbalanceOrig": 160296.36,
                "nameDest": "M1979787155",
                "oldbalanceDest": 0.00,
                "newbalanceDest": 0.00,
                "isFraud": 0,
                "isFlaggedFraud": 0,
            },
            {
                "step": 1,
                "type": "TRANSFER",
                "amount": 181.00,
                "nameOrig": "C1305486145",
                "oldbalanceOrg": 181.00,
                "newbalanceOrig": 0.00,
                "nameDest": "C553264065",
                "oldbalanceDest": 0.00,
                "newbalanceDest": 0.00,
                "isFraud": 1,
                "isFlaggedFraud": 0,
            },
            {
                "step": 2,
                "type": "CASH_OUT",
                "amount": 0.00,
                "nameOrig": "C840083671",
                "oldbalanceOrg": 0.00,
                "newbalanceOrig": 0.00,
                "nameDest": "C38997010",
                "oldbalanceDest": 21182.00,
                "newbalanceDest": 21182.00,
                "isFraud": 1,
                "isFlaggedFraud": 1,
            },
        ]
    )


def test_deterministic_transaction_id_and_sensitivity():
    id_a = compute_transaction_id(1, "TRANSFER", 1.0e7, "C1", "C2")
    id_b = compute_transaction_id(1, "TRANSFER", 10_000_000.00, "C1", "C2")
    id_c = compute_transaction_id(1, "TRANSFER", 10_000_000.01, "C1", "C2")
    id_d = compute_transaction_id(2, "TRANSFER", 10_000_000.00, "C1", "C2")

    assert len(id_a) == 64
    assert id_a == id_b  # scientific notation vs fixed decimal matches
    assert id_a != id_c
    assert id_a != id_d


def test_clean_preserves_zero_amount_merchant_and_source_labels():
    raw_df = _sample_raw_df()
    raw_stats = validate_raw_chunk(raw_df, chunk_number=1)
    cleaned = clean_chunk(raw_df)
    clean_stats = validate_clean_chunk(cleaned, raw_stats=raw_stats, chunk_number=1)

    assert len(cleaned) == 3
    assert clean_stats["zero_amount_count"] == 1
    assert clean_stats["merchant_dest_count"] == 1
    assert clean_stats["fraud_count"] == 2
    assert clean_stats["flagged_count"] == 1

    # Zero-amount row is retained and flagged
    zero_rows = cleaned[cleaned["amount"] == 0]
    assert len(zero_rows) == 1
    assert bool(zero_rows.iloc[0]["is_zero_amount"]) is True

    # Merchant indicator matches M-prefixed destination only
    assert cleaned["dest_is_merchant"].tolist() == [True, False, False]


def test_detects_hash_collision_vs_duplicate_natural_key():
    raw_df = _sample_raw_df().iloc[:2].copy()
    cleaned = clean_chunk(raw_df)

    # Simulate a hash collision: two distinct natural keys share the same ID
    collided = cleaned.copy()
    collided.loc[1, "transaction_id"] = collided.loc[0, "transaction_id"]
    with pytest.raises(ValidationError, match="collision"):
        validate_unique_transaction_ids(collided)

    # Duplicate exact natural key raises duplicate error
    dup_df = pd.concat([cleaned.iloc[:1], cleaned.iloc[:1]], ignore_index=True)
    with pytest.raises(ValidationError, match="Duplicate natural-key"):
        validate_unique_transaction_ids(dup_df)


def test_detects_cross_chunk_duplicate_ids():
    cleaned = clean_chunk(_sample_raw_df())
    seen: set[bytes] = set()
    validate_unique_transaction_ids(cleaned, seen_digests=seen, chunk_number=1)
    with pytest.raises(ValidationError, match="Cross-chunk duplicate"):
        validate_unique_transaction_ids(cleaned.iloc[:1], seen_digests=seen, chunk_number=2)


@pytest.mark.parametrize(
    "mutator,expected_msg",
    [
        (lambda df: df.drop(columns=["amount"]), "column mismatch"),
        (lambda df: df.assign(amount=df["amount"].mask(df.index == 0, None)), "Null"),
        (lambda df: df.assign(nameOrig=df["nameOrig"].mask(df.index == 0, "   ")), "blank"),
        (lambda df: df.assign(step=0), "step"),
        (lambda df: df.assign(type="WIRE"), "Invalid transaction type"),
        (lambda df: df.assign(amount=-5.0), "negative"),
        (lambda df: df.assign(oldbalanceOrg=-1.0), "negative"),
        (lambda df: df.assign(isFraud=2), "invalid label"),
    ],
)
def test_validate_raw_chunk_rejects_invalid_data(mutator, expected_msg):
    bad_df = mutator(_sample_raw_df().copy())
    with pytest.raises(ValidationError, match=expected_msg):
        validate_raw_chunk(bad_df)


def test_run_preprocessing_end_to_end_sample(tmp_path: Path):
    raw_path = tmp_path / "sample_raw.csv"
    clean_path = tmp_path / "sample_clean.csv"
    report_path = tmp_path / "validation_report.json"

    _sample_raw_df().to_csv(raw_path, index=False)

    report = run_preprocessing(
        input_path=raw_path,
        output_path=clean_path,
        report_path=report_path,
        chunksize=2,
    )

    assert report["status"] == "PASSED"
    assert report["chunks_processed"] == 2
    assert report["raw_rows"] == 3
    assert report["clean_rows"] == 3
    assert report["unique_transaction_ids"] == 3
    assert report["clean_fraud_count"] == 2
    assert report["clean_flagged_count"] == 1
    assert report["clean_zero_amount_count"] == 1
    assert report["clean_merchant_dest_count"] == 1

    saved_report = json.loads(report_path.read_text(encoding="utf-8"))
    assert saved_report["status"] == "PASSED"
    out_df = pd.read_csv(clean_path)
    assert len(out_df) == 3
