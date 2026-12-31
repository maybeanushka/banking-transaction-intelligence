"""CLI entrypoint for automated CSV & Excel banking intelligence reporting.

Usage:
    python -m src.reporting.generate_reports

Returns exit code 0 on success, or non-zero (1) if database access fails or
any critical reconciliation check fails.
"""

from __future__ import annotations

import argparse
from pathlib import Path
import sys
import time

from sqlalchemy import create_engine

from src.database.config import load_database_config
from src.reporting.csv_exporter import export_csv_reports
from src.reporting.excel_exporter import export_excel_workbook
from src.reporting.report_queries import (
    fetch_direct_validation_totals,
    fetch_report_datasets,
)
from src.reporting.validation import (
    has_critical_failures,
    run_reconciliation_checks,
)

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_OUTPUT_DIR = PROJECT_ROOT / "reports" / "automated_reporting"
EXCEL_FILENAME = "banking_intelligence_report.xlsx"


def generate_all_reports(
    output_dir: Path = DEFAULT_OUTPUT_DIR,
    detection_version: str = "rules_v1.1",
    skip_excel: bool = False,
) -> int:
    t0 = time.perf_counter()
    output_dir.mkdir(parents=True, exist_ok=True)

    try:
        db_cfg = load_database_config(env_path=PROJECT_ROOT / ".env")
        engine = create_engine(db_cfg.to_sqlalchemy_url())
    except Exception as exc:
        print(f"ERROR: Database configuration failed: {exc}", file=sys.stderr)
        return 1

    try:
        print(f"Fetching compact reporting datasets from PostgreSQL ({detection_version})...", flush=True)
        datasets = fetch_report_datasets(engine, detection_version=detection_version)
        print("Running direct PostgreSQL reconciliation queries...", flush=True)
        direct_totals = fetch_direct_validation_totals(engine, detection_version=detection_version)
    except Exception as exc:
        print(f"ERROR: Failed querying PostgreSQL: {exc}", file=sys.stderr)
        return 1
    finally:
        engine.dispose()

    validation_df, checks = run_reconciliation_checks(datasets, direct_totals)
    datasets["validation_summary"] = validation_df

    try:
        csv_paths = export_csv_reports(datasets, output_dir=output_dir)
        excel_path = None
        if not skip_excel:
            excel_path = export_excel_workbook(
                datasets,
                output_path=output_dir / EXCEL_FILENAME,
                detection_version=detection_version,
            )
    except Exception as exc:
        print(f"ERROR: Report export failed: {exc}", file=sys.stderr)
        return 1

    passed = sum(1 for c in checks if c.status == "PASS")
    failed = sum(1 for c in checks if c.status != "PASS")
    critical_failed = has_critical_failures(checks)
    elapsed = time.perf_counter() - t0

    print(f"\n=== Automated Reporting Summary ({elapsed:.2f}s) ===")
    print(f"  Output directory : {output_dir}")
    print(f"  CSV files written: {len(csv_paths)}")
    if excel_path is not None:
        print(f"  Excel workbook   : {excel_path.name} ({excel_path.stat().st_size:,} bytes)")
    print(f"  Validation checks: {passed} PASS | {failed} FAIL (total {len(checks)})")

    if critical_failed:
        print("\nCRITICAL VALIDATION FAILURES:", file=sys.stderr)
        for c in checks:
            if c.critical and c.status != "PASS":
                print(
                    f"  - {c.check_name}: expected={c.expected_value}, actual={c.actual_value}, diff={c.difference}",
                    file=sys.stderr,
                )
        return 1

    return 0


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Generate CSV and Excel banking reports.")
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    parser.add_argument("--detection-version", default="rules_v1.1")
    parser.add_argument("--skip-excel", action="store_true")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    sys.exit(
        generate_all_reports(
            output_dir=args.output_dir,
            detection_version=args.detection_version,
            skip_excel=args.skip_excel,
        )
    )


if __name__ == "__main__":
    main()
