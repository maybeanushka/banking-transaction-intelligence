"""Chunked preprocessing and validation pipeline for raw PaySim CSV data.

Reads the immutable raw CSV from data/raw/, applies explicit typing, generates a
deterministic SHA-256 surrogate transaction_id from the verified natural key
(step, type, amount, nameOrig, nameDest), adds entity/quality indicators without
dropping anomalous or zero-amount rows, validates every chunk, and writes the
cleaned CSV + JSON validation report to data/processed/.
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
from pathlib import Path
import time
from typing import Any

import numpy as np
import pandas as pd

from src.preprocessing.validate_transactions import (
    REQUIRED_CLEAN_COLUMNS,
    ValidationError,
    validate_clean_chunk,
    validate_raw_chunk,
    validate_unique_transaction_ids,
    write_validation_report,
)

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_RAW_PATH = PROJECT_ROOT / "data" / "raw" / "PS_20174392719_1491204439457_log.csv"
DEFAULT_CLEAN_PATH = PROJECT_ROOT / "data" / "processed" / "transactions_clean.csv"
DEFAULT_REPORT_PATH = PROJECT_ROOT / "data" / "processed" / "validation_report.json"

RAW_DTYPE_SPEC = {
    "step": "int64",
    "type": "str",
    "amount": "float64",
    "nameOrig": "str",
    "oldbalanceOrg": "float64",
    "newbalanceOrig": "float64",
    "nameDest": "str",
    "oldbalanceDest": "float64",
    "newbalanceDest": "float64",
    "isFraud": "int8",
    "isFlaggedFraud": "int8",
}


def compute_transaction_id(
    step: int,
    tx_type: str,
    amount: float,
    name_orig: str,
    name_dest: str,
) -> str:
    """Compute a deterministic lowercase SHA-256 hex ID from the natural key.

    Formatting ``amount`` to 2 decimal places ensures scientific-notation strings
    such as '1.0E7' and decimal strings such as '10000000.00' hash identically.
    """
    canonical = f"{int(step)}|{tx_type.strip()}|{float(amount):.2f}|{name_orig.strip()}|{name_dest.strip()}"
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def clean_chunk(raw_df: pd.DataFrame) -> pd.DataFrame:
    """Transform one validated raw PaySim chunk into the clean table schema.

    Never drops rows and never inspects source fraud labels to alter values.
    """
    steps = pd.to_numeric(raw_df["step"], errors="raise").astype("int32")
    tx_types = raw_df["type"].astype(str).str.strip()
    name_orig = raw_df["nameOrig"].astype(str).str.strip()
    name_dest = raw_df["nameDest"].astype(str).str.strip()

    # Preserve monetary values rounded to 2 decimal places to match NUMERIC(18,2)
    amount = np.round(pd.to_numeric(raw_df["amount"], errors="raise").astype("float64"), 2)
    old_balance_org = np.round(
        pd.to_numeric(raw_df["oldbalanceOrg"], errors="raise").astype("float64"), 2
    )
    new_balance_orig = np.round(
        pd.to_numeric(raw_df["newbalanceOrig"], errors="raise").astype("float64"), 2
    )
    old_balance_dest = np.round(
        pd.to_numeric(raw_df["oldbalanceDest"], errors="raise").astype("float64"), 2
    )
    new_balance_dest = np.round(
        pd.to_numeric(raw_df["newbalanceDest"], errors="raise").astype("float64"), 2
    )

    is_fraud_source = pd.to_numeric(raw_df["isFraud"], errors="raise").astype(bool)
    is_flagged_fraud_source = pd.to_numeric(
        raw_df["isFlaggedFraud"], errors="raise"
    ).astype(bool)

    # Deterministic SHA-256 IDs for every row in the chunk
    tx_ids = [
        hashlib.sha256(f"{s}|{t}|{a:.2f}|{o}|{d}".encode("utf-8")).hexdigest()
        for s, t, a, o, d in zip(
            steps.tolist(),
            tx_types.tolist(),
            amount.tolist(),
            name_orig.tolist(),
            name_dest.tolist(),
        )
    ]

    clean_df = pd.DataFrame(
        {
            "transaction_id": tx_ids,
            "step": steps.to_numpy(),
            "type": tx_types.to_numpy(),
            "amount": amount.to_numpy(),
            "name_orig": name_orig.to_numpy(),
            "old_balance_org": old_balance_org.to_numpy(),
            "new_balance_orig": new_balance_orig.to_numpy(),
            "name_dest": name_dest.to_numpy(),
            "old_balance_dest": old_balance_dest.to_numpy(),
            "new_balance_dest": new_balance_dest.to_numpy(),
            "is_fraud_source": is_fraud_source.to_numpy(),
            "is_flagged_fraud_source": is_flagged_fraud_source.to_numpy(),
            "is_zero_amount": (amount == 0).to_numpy(),
            "dest_is_merchant": name_dest.str.startswith("M").to_numpy(),
        }
    )
    return clean_df[REQUIRED_CLEAN_COLUMNS]


def run_preprocessing(
    input_path: Path = DEFAULT_RAW_PATH,
    output_path: Path = DEFAULT_CLEAN_PATH,
    report_path: Path = DEFAULT_REPORT_PATH,
    chunksize: int = 200_000,
    max_rows: int | None = None,
) -> dict[str, Any]:
    """Run the full chunked cleaning and validation pipeline."""
    if not input_path.exists():
        raise FileNotFoundError(f"Raw CSV not found: {input_path}")
    if chunksize <= 0:
        raise ValueError(f"chunksize must be positive, got: {chunksize}")

    output_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_output_path = output_path.with_suffix(".csv.tmp")
    if tmp_output_path.exists():
        tmp_output_path.unlink()

    start_time = time.perf_counter()
    seen_digests: set[bytes] = set()
    totals = {
        "raw_rows": 0,
        "clean_rows": 0,
        "chunks_processed": 0,
        "raw_fraud_count": 0,
        "clean_fraud_count": 0,
        "raw_flagged_count": 0,
        "clean_flagged_count": 0,
        "raw_zero_amount_count": 0,
        "clean_zero_amount_count": 0,
        "raw_merchant_dest_count": 0,
        "clean_merchant_dest_count": 0,
        "merchant_dest_nonzero_balance_count": 0,
    }

    try:
        reader = pd.read_csv(
            input_path,
            chunksize=chunksize,
            dtype=RAW_DTYPE_SPEC,
            nrows=max_rows,
            keep_default_na=True,
        )
        for chunk_num, raw_df in enumerate(reader, start=1):
            raw_stats = validate_raw_chunk(raw_df, chunk_number=chunk_num)
            clean_df = clean_chunk(raw_df)
            validate_unique_transaction_ids(
                clean_df, seen_digests=seen_digests, chunk_number=chunk_num
            )
            clean_stats = validate_clean_chunk(
                clean_df, raw_stats=raw_stats, chunk_number=chunk_num
            )

            clean_df.to_csv(
                tmp_output_path,
                mode="w" if chunk_num == 1 else "a",
                header=(chunk_num == 1),
                index=False,
                float_format="%.2f",
            )

            totals["chunks_processed"] += 1
            totals["raw_rows"] += raw_stats["rows"]
            totals["clean_rows"] += clean_stats["rows"]
            totals["raw_fraud_count"] += raw_stats["fraud_count"]
            totals["clean_fraud_count"] += clean_stats["fraud_count"]
            totals["raw_flagged_count"] += raw_stats["flagged_count"]
            totals["clean_flagged_count"] += clean_stats["flagged_count"]
            totals["raw_zero_amount_count"] += raw_stats["zero_amount_count"]
            totals["clean_zero_amount_count"] += clean_stats["zero_amount_count"]
            totals["raw_merchant_dest_count"] += raw_stats["merchant_dest_count"]
            totals["clean_merchant_dest_count"] += clean_stats["merchant_dest_count"]
            totals["merchant_dest_nonzero_balance_count"] += raw_stats[
                "merchant_dest_nonzero_balance_count"
            ]

            print(
                f"Processed chunk {chunk_num}: {raw_stats['rows']:,} rows "
                f"(cumulative: {totals['clean_rows']:,})"
            )

        if totals["raw_rows"] == 0:
            raise ValidationError("Input CSV contained zero data rows.")

        # Atomically replace output only after every chunk passes validation
        tmp_output_path.replace(output_path)
    except Exception:
        if tmp_output_path.exists():
            tmp_output_path.unlink()
        raise

    duration_seconds = round(time.perf_counter() - start_time, 2)
    report: dict[str, Any] = {
        "status": "PASSED",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "input_file": str(input_path),
        "output_file": str(output_path),
        "chunksize": chunksize,
        "max_rows": max_rows,
        "id_strategy": "sha256(step|type|amount_2dp|nameOrig|nameDest)",
        "duration_seconds": duration_seconds,
        "unique_transaction_ids": len(seen_digests),
        **totals,
    }
    write_validation_report(report, report_path)
    return report


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Clean and validate raw PaySim CSV in chunks."
    )
    parser.add_argument("--input", type=Path, default=DEFAULT_RAW_PATH)
    parser.add_argument("--output", type=Path, default=DEFAULT_CLEAN_PATH)
    parser.add_argument("--report", type=Path, default=DEFAULT_REPORT_PATH)
    parser.add_argument("--chunksize", type=int, default=200_000)
    parser.add_argument(
        "--max-rows",
        type=int,
        default=None,
        help="Optional row limit for quick sample testing.",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    report = run_preprocessing(
        input_path=args.input,
        output_path=args.output,
        report_path=args.report,
        chunksize=args.chunksize,
        max_rows=args.max_rows,
    )
    print(
        f"\nValidation {report['status']} in {report['duration_seconds']:.2f}s | "
        f"rows: {report['clean_rows']:,} | unique IDs: {report['unique_transaction_ids']:,} | "
        f"isFraud=1: {report['clean_fraud_count']:,} | "
        f"isFlaggedFraud=1: {report['clean_flagged_count']:,} | "
        f"zero-amount: {report['clean_zero_amount_count']:,} | "
        f"merchant dest: {report['clean_merchant_dest_count']:,}"
    )


if __name__ == "__main__":
    main()
