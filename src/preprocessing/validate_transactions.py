"""Validation checks for PaySim raw and cleaned transaction chunks."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pandas as pd

EXPECTED_RAW_COLUMNS = [
    "step",
    "type",
    "amount",
    "nameOrig",
    "oldbalanceOrg",
    "newbalanceOrig",
    "nameDest",
    "oldbalanceDest",
    "newbalanceDest",
    "isFraud",
    "isFlaggedFraud",
]

REQUIRED_CLEAN_COLUMNS = [
    "transaction_id",
    "step",
    "type",
    "amount",
    "name_orig",
    "old_balance_org",
    "new_balance_orig",
    "name_dest",
    "old_balance_dest",
    "new_balance_dest",
    "is_fraud_source",
    "is_flagged_fraud_source",
    "is_zero_amount",
    "dest_is_merchant",
]

RAW_MONETARY_COLUMNS = [
    "amount",
    "oldbalanceOrg",
    "newbalanceOrig",
    "oldbalanceDest",
    "newbalanceDest",
]

CLEAN_MONETARY_COLUMNS = [
    "amount",
    "old_balance_org",
    "new_balance_orig",
    "old_balance_dest",
    "new_balance_dest",
]

VALID_TRANSACTION_TYPES = frozenset(
    {"CASH_IN", "CASH_OUT", "DEBIT", "PAYMENT", "TRANSFER"}
)


class ValidationError(ValueError):
    """Raised when a critical data-quality or schema validation check fails."""


def validate_raw_columns(columns: list[str]) -> None:
    """Ensure the raw CSV contains all expected PaySim columns."""
    missing = [col for col in EXPECTED_RAW_COLUMNS if col not in columns]
    extra = [col for col in columns if col not in EXPECTED_RAW_COLUMNS]
    if missing or extra:
        raise ValidationError(
            f"Raw column mismatch. Missing: {missing}; Unexpected: {extra}."
        )


def validate_raw_chunk(df: pd.DataFrame, chunk_number: int = 1) -> dict[str, int]:
    """Validate a raw PaySim chunk without modifying source values.

    Returns summary counts useful for end-of-run reconciliation.
    """
    prefix = f"[Chunk {chunk_number}]"
    validate_raw_columns(list(df.columns))

    if df.empty:
        raise ValidationError(f"{prefix} Raw chunk is empty.")

    # Null check across all expected columns
    null_counts = df[EXPECTED_RAW_COLUMNS].isna().sum()
    cols_with_nulls = null_counts[null_counts > 0].to_dict()
    if cols_with_nulls:
        raise ValidationError(f"{prefix} Null values detected: {cols_with_nulls}")

    # Blank/whitespace string checks
    for col in ("type", "nameOrig", "nameDest"):
        blanks = int(df[col].astype(str).str.strip().eq("").sum())
        if blanks > 0:
            raise ValidationError(
                f"{prefix} Column '{col}' contains {blanks:,} blank/whitespace value(s)."
            )

    # Step validation: must be integer >= 1
    steps = pd.to_numeric(df["step"], errors="raise")
    if (steps % 1 != 0).any() or (steps < 1).any():
        bad_steps = int(((steps % 1 != 0) | (steps < 1)).sum())
        raise ValidationError(
            f"{prefix} Column 'step' has {bad_steps:,} invalid value(s) (must be integer >= 1)."
        )

    # Valid transaction types
    tx_types = df["type"].astype(str).str.strip()
    invalid_types = sorted(set(tx_types.unique()) - VALID_TRANSACTION_TYPES)
    if invalid_types:
        raise ValidationError(
            f"{prefix} Invalid transaction type(s) found: {invalid_types}"
        )

    # Monetary columns must be finite and non-negative
    for col in RAW_MONETARY_COLUMNS:
        vals = pd.to_numeric(df[col], errors="raise")
        if vals.isna().any() or not vals.map(lambda x: abs(x) != float("inf")).all():
            raise ValidationError(f"{prefix} Column '{col}' contains non-finite values.")
        neg_count = int((vals < 0).sum())
        if neg_count > 0:
            raise ValidationError(
                f"{prefix} Column '{col}' contains {neg_count:,} negative value(s)."
            )

    # Binary source labels must contain only 0 or 1
    for col in ("isFraud", "isFlaggedFraud"):
        labels = pd.to_numeric(df[col], errors="raise")
        invalid_labels = sorted(set(labels.unique()) - {0, 1})
        if invalid_labels:
            raise ValidationError(
                f"{prefix} Column '{col}' contains invalid label value(s): {invalid_labels}"
            )

    # Merchant destination check (PaySim stores 0/0 balances for M-prefixed destinations)
    merchant_mask = df["nameDest"].astype(str).str.strip().str.startswith("M")
    merchant_count = int(merchant_mask.sum())
    if merchant_count > 0:
        old_d = pd.to_numeric(df.loc[merchant_mask, "oldbalanceDest"], errors="raise")
        new_d = pd.to_numeric(df.loc[merchant_mask, "newbalanceDest"], errors="raise")
        nonzero_merchant_bal = int(((old_d != 0) | (new_d != 0)).sum())
    else:
        nonzero_merchant_bal = 0

    return {
        "rows": len(df),
        "fraud_count": int(pd.to_numeric(df["isFraud"], errors="raise").sum()),
        "flagged_count": int(pd.to_numeric(df["isFlaggedFraud"], errors="raise").sum()),
        "zero_amount_count": int((pd.to_numeric(df["amount"], errors="raise") == 0).sum()),
        "merchant_dest_count": merchant_count,
        "merchant_dest_nonzero_balance_count": nonzero_merchant_bal,
    }


def validate_unique_transaction_ids(
    df: pd.DataFrame,
    seen_digests: set[bytes] | None = None,
    chunk_number: int = 1,
) -> int:
    """Validate uniqueness of transaction_id and detect hash collisions.

    Checks:
      1. Intra-chunk duplicates: compares natural keys so a true hash collision
         (distinct natural keys yielding the same transaction_id) is reported
         separately from an exact duplicate natural key.
      2. Cross-chunk duplicates (when ``seen_digests`` is provided): tracks raw
         32-byte SHA-256 digests in memory for fast, low-overhead uniqueness checks.

    Returns the number of IDs validated in this chunk.
    """
    prefix = f"[Chunk {chunk_number}]"
    if "transaction_id" not in df.columns:
        raise ValidationError(f"{prefix} Missing 'transaction_id' column.")

    # Intra-chunk duplicate ID check with collision vs duplicate distinction
    dup_mask = df.duplicated(subset=["transaction_id"], keep=False)
    if dup_mask.any():
        dup_df = df.loc[dup_mask]
        natural_key_cols = ["step", "type", "amount", "name_orig", "name_dest"]
        for tx_id, group in dup_df.groupby("transaction_id"):
            distinct_keys = group[natural_key_cols].drop_duplicates()
            if len(distinct_keys) > 1:
                raise ValidationError(
                    f"{prefix} SHA-256 hash collision detected for transaction_id={tx_id!r} "
                    f"across {len(distinct_keys)} distinct natural keys."
                )
        raise ValidationError(
            f"{prefix} Duplicate natural-key transaction(s) detected: "
            f"{int(df.duplicated(subset=['transaction_id']).sum()):,} duplicate row(s)."
        )

    # Cross-chunk uniqueness check using compact raw 32-byte digests
    if seen_digests is not None:
        new_digests = [bytes.fromhex(tx_id) for tx_id in df["transaction_id"]]
        for tx_id, digest in zip(df["transaction_id"], new_digests):
            if digest in seen_digests:
                raise ValidationError(
                    f"{prefix} Cross-chunk duplicate transaction_id detected: {tx_id!r}"
                )
        seen_digests.update(new_digests)

    return len(df)


def validate_clean_chunk(
    df: pd.DataFrame,
    raw_stats: dict[str, int],
    chunk_number: int = 1,
) -> dict[str, int]:
    """Validate cleaned chunk integrity and reconciliation against raw chunk stats."""
    prefix = f"[Chunk {chunk_number}]"
    missing = [col for col in REQUIRED_CLEAN_COLUMNS if col not in df.columns]
    if missing:
        raise ValidationError(f"{prefix} Cleaned chunk missing column(s): {missing}")

    if len(df) != raw_stats["rows"]:
        raise ValidationError(
            f"{prefix} Row count mismatch: raw={raw_stats['rows']:,}, clean={len(df):,}"
        )

    null_counts = df[REQUIRED_CLEAN_COLUMNS].isna().sum()
    cols_with_nulls = null_counts[null_counts > 0].to_dict()
    if cols_with_nulls:
        raise ValidationError(
            f"{prefix} Null values found in cleaned chunk: {cols_with_nulls}"
        )

    # Verify non-negative monetary values
    for col in CLEAN_MONETARY_COLUMNS:
        if (df[col] < 0).any():
            raise ValidationError(
                f"{prefix} Negative value found in cleaned column '{col}'."
            )

    # Verify valid transaction_id format (64 lowercase hex characters)
    invalid_ids = int((~df["transaction_id"].str.fullmatch(r"[0-9a-f]{64}")).sum())
    if invalid_ids > 0:
        raise ValidationError(
            f"{prefix} Found {invalid_ids:,} malformed transaction_id value(s)."
        )

    # Verify derived indicators match underlying values
    zero_count = int(df["is_zero_amount"].sum())
    expected_zero_count = int((df["amount"] == 0).sum())
    if zero_count != expected_zero_count or zero_count != raw_stats["zero_amount_count"]:
        raise ValidationError(
            f"{prefix} Zero-amount indicator mismatch: flag={zero_count}, "
            f"amount==0={expected_zero_count}, raw={raw_stats['zero_amount_count']}."
        )

    merchant_count = int(df["dest_is_merchant"].sum())
    expected_merchant_count = int(df["name_dest"].str.startswith("M").sum())
    if (
        merchant_count != expected_merchant_count
        or merchant_count != raw_stats["merchant_dest_count"]
    ):
        raise ValidationError(
            f"{prefix} Merchant indicator mismatch: flag={merchant_count}, "
            f"prefix_M={expected_merchant_count}, raw={raw_stats['merchant_dest_count']}."
        )

    # Verify source labels preserved identically
    clean_fraud = int(df["is_fraud_source"].sum())
    clean_flagged = int(df["is_flagged_fraud_source"].sum())
    if clean_fraud != raw_stats["fraud_count"]:
        raise ValidationError(
            f"{prefix} Source isFraud count changed: raw={raw_stats['fraud_count']}, clean={clean_fraud}."
        )
    if clean_flagged != raw_stats["flagged_count"]:
        raise ValidationError(
            f"{prefix} Source isFlaggedFraud count changed: "
            f"raw={raw_stats['flagged_count']}, clean={clean_flagged}."
        )

    return {
        "rows": len(df),
        "fraud_count": clean_fraud,
        "flagged_count": clean_flagged,
        "zero_amount_count": zero_count,
        "merchant_dest_count": merchant_count,
    }


def write_validation_report(report: dict[str, Any], output_path: Path) -> None:
    """Persist validation summary JSON report."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
