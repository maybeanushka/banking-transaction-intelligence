"""Chronological streaming runner & post-hoc evaluator for rule-based fraud monitoring.

Key guarantees:
- Reads ONLY non-label columns from `transactions` during rule evaluation.
- Processes transactions strictly in chronological order (`step`, `transaction_id`)
  in small step-window batches (uses `idx_transactions_step`).
- Persists only rows with `risk_score > 0` (>= 1 triggered rule) into
  `fraud_detection_results` via idempotent temp-table COPY + ON CONFLICT DO NOTHING.
- Evaluates against `is_fraud_source` ONLY AFTER rule generation completes.
"""

from __future__ import annotations

import argparse
import csv
import io
import json
from pathlib import Path
import time
from typing import Any

import psycopg2

from src.database.config import DatabaseConfig, load_database_config
from src.fraud.risk_scoring import RiskScoringConfig, score_rule_results
from src.fraud.rules import DestinationHistory, RuleConfig, evaluate_transaction

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_EVAL_REPORT = PROJECT_ROOT / "reports" / "fraud_rules_v1_1_eval.json"

CREATE_TEMP_SQL = """
CREATE TEMP TABLE tmp_fraud_results (
    transaction_id    CHAR(64)      NOT NULL,
    detection_version VARCHAR(32)   NOT NULL,
    risk_score        NUMERIC(6, 2) NOT NULL,
    risk_category     VARCHAR(16)   NOT NULL,
    triggered_rules   JSONB         NOT NULL,
    review_status     VARCHAR(24)   NOT NULL
) ON COMMIT DROP;
"""

COPY_SQL = """
COPY tmp_fraud_results (
    transaction_id, detection_version, risk_score,
    risk_category, triggered_rules, review_status
) FROM STDIN WITH (FORMAT CSV)
"""

INSERT_SQL = """
INSERT INTO fraud_detection_results (
    transaction_id, detection_version, risk_score,
    risk_category, triggered_rules, review_status
)
SELECT
    transaction_id, detection_version, risk_score,
    risk_category, triggered_rules, review_status
FROM tmp_fraud_results
ON CONFLICT (transaction_id, detection_version) DO NOTHING;
"""

# Explicitly excludes is_fraud_source and is_flagged_fraud_source!
FETCH_STEP_WINDOW_SQL = """
SELECT
    transaction_id, step, type, amount::double precision,
    name_orig, old_balance_org::double precision, new_balance_orig::double precision,
    name_dest, old_balance_dest::double precision, new_balance_dest::double precision,
    is_zero_amount, dest_is_merchant
FROM transactions
WHERE step BETWEEN %s AND %s
ORDER BY step ASC, transaction_id ASC;
"""


def insert_results_idempotent(conn: Any, rows: list[tuple[Any, ...]]) -> int:
    """Persist a batch of detection results idempotently inside one transaction."""
    if not rows:
        return 0

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerows(rows)
    buf.seek(0)

    try:
        with conn.cursor() as cur:
            cur.execute(CREATE_TEMP_SQL)
            cur.copy_expert(COPY_SQL, buf)
            cur.execute(INSERT_SQL)
            inserted = int(cur.rowcount) if cur.rowcount is not None else 0
        conn.commit()
        return inserted
    except Exception:
        conn.rollback()
        raise


def evaluate_step_batch(
    batch: list[tuple[Any, ...]],
    history: DestinationHistory,
    r_cfg: RuleConfig,
    s_cfg: RiskScoringConfig,
) -> tuple[list[tuple[Any, ...]], dict[str, int], dict[str, int], int]:
    """Evaluate a chronological batch of rows with strict step-level history isolation.

    All transactions sharing the same `step` are scored strictly against history
    from EARLIER steps (`< step`). Account history updates are buffered and
    applied only AFTER the entire step has finished scoring.
    """
    current_step: int | None = None
    step_updates: list[tuple[str, int, float]] = []
    out_rows: list[tuple[Any, ...]] = []
    category_counts: dict[str, int] = {}
    rule_counts: dict[str, int] = {}
    flagged = 0

    for row in batch:
        tx_step = int(row[1])
        # Flush completed previous step's updates before scoring any row in the new step
        if current_step is not None and tx_step != current_step:
            for dest, st, amt in step_updates:
                history.record(dest, st, amt, r_cfg.velocity_window_steps)
            step_updates.clear()
        current_step = tx_step

        tx = {
            "transaction_id": row[0],
            "step": tx_step,
            "type": row[2],
            "amount": row[3],
            "name_orig": row[4],
            "old_balance_org": row[5],
            "new_balance_orig": row[6],
            "name_dest": row[7],
            "old_balance_dest": row[8],
            "new_balance_dest": row[9],
            "is_zero_amount": row[10],
            "dest_is_merchant": row[11],
        }
        # update_history=False guarantees zero same-step leakage
        rule_results = evaluate_transaction(
            tx, history=history, cfg=r_cfg, update_history=False
        )
        if not bool(tx["dest_is_merchant"]):
            step_updates.append((str(tx["name_dest"]), tx_step, float(tx["amount"])))

        triggered_any = False
        for rr in rule_results:
            if rr.triggered:
                triggered_any = True
                rule_counts[rr.rule_id] = rule_counts.get(rr.rule_id, 0) + 1

        if not triggered_any:
            continue

        assessment = score_rule_results(tx["transaction_id"], rule_results, cfg=s_cfg)
        flagged += 1
        category_counts[assessment.risk_category] = (
            category_counts.get(assessment.risk_category, 0) + 1
        )
        out_rows.append(
            (
                assessment.transaction_id,
                assessment.detection_version,
                f"{assessment.risk_score:.2f}",
                assessment.risk_category,
                json.dumps(assessment.triggered_rules, separators=(",", ":")),
                "PENDING_REVIEW",
            )
        )

    # Flush the final step contained in this batch (callers pass non-overlapping whole steps)
    for dest, st, amt in step_updates:
        history.record(dest, st, amt, r_cfg.velocity_window_steps)

    return out_rows, category_counts, rule_counts, flagged


def run_monitoring(
    rule_cfg: RuleConfig | None = None,
    score_cfg: RiskScoringConfig | None = None,
    step_batch_size: int = 10,
    db_flush_size: int = 25_000,
    max_step: int | None = None,
    db_config: DatabaseConfig | None = None,
) -> dict[str, Any]:
    """Stream all transactions chronologically, score rules, and persist flagged rows."""
    r_cfg = rule_cfg or RuleConfig()
    s_cfg = score_cfg or RiskScoringConfig()
    cfg = db_config or load_database_config(env_path=PROJECT_ROOT / ".env")

    start_time = time.perf_counter()
    history = DestinationHistory()
    pending_rows: list[tuple[Any, ...]] = []

    tx_evaluated = 0
    tx_flagged_any = 0
    rows_inserted = 0
    category_counts: dict[str, int] = {"MEDIUM": 0, "HIGH": 0, "CRITICAL": 0, "LOW": 0}
    rule_trigger_counts: dict[str, int] = {}

    read_conn = psycopg2.connect(**cfg.to_psycopg2_kwargs())
    write_conn = psycopg2.connect(**cfg.to_psycopg2_kwargs())
    try:
        with read_conn.cursor() as cur:
            cur.execute("SELECT MIN(step), MAX(step) FROM transactions;")
            min_step, db_max_step = cur.fetchone()
        end_step = min(int(db_max_step), int(max_step)) if max_step else int(db_max_step)

        for lo in range(int(min_step), end_step + 1, step_batch_size):
            hi = min(lo + step_batch_size - 1, end_step)
            with read_conn.cursor() as cur:
                cur.execute(FETCH_STEP_WINDOW_SQL, (lo, hi))
                batch = cur.fetchall()

            batch_rows, batch_cats, batch_rules, batch_flagged = evaluate_step_batch(
                batch, history=history, r_cfg=r_cfg, s_cfg=s_cfg
            )
            tx_evaluated += len(batch)
            tx_flagged_any += batch_flagged
            for k, v in batch_cats.items():
                category_counts[k] = category_counts.get(k, 0) + v
            for k, v in batch_rules.items():
                rule_trigger_counts[k] = rule_trigger_counts.get(k, 0) + v
            pending_rows.extend(batch_rows)

            if len(pending_rows) >= db_flush_size:
                rows_inserted += insert_results_idempotent(write_conn, pending_rows)
                pending_rows.clear()

            if lo == int(min_step) or (lo // step_batch_size) % 10 == 0 or hi == end_step:
                print(
                    f"Steps {lo:>3}-{hi:>3} | evaluated={tx_evaluated:>9,} | "
                    f"flagged_any={tx_flagged_any:>8,} | inserted={rows_inserted:>8,}",
                    flush=True,
                )

        if pending_rows:
            rows_inserted += insert_results_idempotent(write_conn, pending_rows)
            pending_rows.clear()

        with write_conn.cursor() as cur:
            cur.execute(
                "SELECT COUNT(*) FROM fraud_detection_results WHERE detection_version = %s;",
                (s_cfg.detection_version,),
            )
            db_version_rows = int(cur.fetchone()[0])
    finally:
        read_conn.close()
        write_conn.close()

    duration_s = round(time.perf_counter() - start_time, 2)
    return {
        "detection_version": s_cfg.detection_version,
        "duration_seconds": duration_s,
        "transactions_evaluated": tx_evaluated,
        "transactions_flagged_any_rule": tx_flagged_any,
        "rows_inserted": rows_inserted,
        "rows_skipped": tx_flagged_any - rows_inserted,
        "db_rows_for_version": db_version_rows,
        "flagged_category_counts": category_counts,
        "rule_trigger_counts": rule_trigger_counts,
    }


def _metrics_from_counts(tp: int, fp: int, tn: int, fn: int) -> dict[str, Any]:
    precision = tp / (tp + fp) if (tp + fp) > 0 else 0.0
    recall = tp / (tp + fn) if (tp + fn) > 0 else 0.0
    f1 = (2 * precision * recall / (precision + recall)) if (precision + recall) > 0 else 0.0
    return {
        "tp": tp,
        "fp": fp,
        "tn": tn,
        "fn": fn,
        "precision": round(precision, 6),
        "recall": round(recall, 6),
        "f1": round(f1, 6),
        "flagged_total": tp + fp,
    }


def evaluate_against_source_labels(
    detection_version: str = "rules_v1.1",
    db_config: DatabaseConfig | None = None,
) -> dict[str, Any]:
    """Post-hoc exploratory evaluation of stored flags against PaySim source labels.

    Called strictly AFTER rule generation and persistence complete.
    """
    cfg = db_config or load_database_config(env_path=PROJECT_ROOT / ".env")
    with psycopg2.connect(**cfg.to_psycopg2_kwargs()) as conn:
        with conn.cursor() as cur:
            # 1. Threshold evaluations across ALL transactions
            threshold_metrics: dict[str, Any] = {}
            for label, cond in [
                ("any_rule_score_gt_0", "COALESCE(f.risk_score, 0) > 0"),
                ("medium_plus_score_gte_25", "COALESCE(f.risk_score, 0) >= 25"),
                ("high_plus_score_gte_50", "COALESCE(f.risk_score, 0) >= 50"),
                ("critical_score_gte_75", "COALESCE(f.risk_score, 0) >= 75"),
            ]:
                cur.execute(
                    f"""
                    SELECT
                        COUNT(*) FILTER (WHERE {cond} AND t.is_fraud_source) AS tp,
                        COUNT(*) FILTER (WHERE {cond} AND NOT t.is_fraud_source) AS fp,
                        COUNT(*) FILTER (WHERE NOT ({cond}) AND NOT t.is_fraud_source) AS tn,
                        COUNT(*) FILTER (WHERE NOT ({cond}) AND t.is_fraud_source) AS fn
                    FROM transactions t
                    LEFT JOIN fraud_detection_results f
                        ON f.transaction_id = t.transaction_id
                       AND f.detection_version = %s;
                    """,
                    (detection_version,),
                )
                tp, fp, tn, fn = (int(x) for x in cur.fetchone())
                threshold_metrics[label] = _metrics_from_counts(tp, fp, tn, fn)

            # 2. Detection rate by transaction type (at risk_score >= 25 and any rule > 0)
            cur.execute(
                """
                SELECT
                    t.type,
                    COUNT(*) AS total_tx,
                    COUNT(*) FILTER (WHERE t.is_fraud_source) AS actual_fraud,
                    COUNT(*) FILTER (WHERE f.result_id IS NOT NULL) AS flagged_any,
                    COUNT(*) FILTER (WHERE f.result_id IS NOT NULL AND t.is_fraud_source) AS tp_any,
                    COUNT(*) FILTER (WHERE COALESCE(f.risk_score, 0) >= 25) AS flagged_gte25,
                    COUNT(*) FILTER (WHERE COALESCE(f.risk_score, 0) >= 25 AND t.is_fraud_source) AS tp_gte25
                FROM transactions t
                LEFT JOIN fraud_detection_results f
                    ON f.transaction_id = t.transaction_id
                   AND f.detection_version = %s
                GROUP BY t.type
                ORDER BY actual_fraud DESC, t.type;
                """,
                (detection_version,),
            )
            by_type = [
                {
                    "type": r[0],
                    "total_tx": int(r[1]),
                    "actual_fraud": int(r[2]),
                    "flagged_any": int(r[3]),
                    "tp_any": int(r[4]),
                    "recall_any": round(int(r[4]) / int(r[2]), 6) if int(r[2]) > 0 else None,
                    "flagged_gte25": int(r[5]),
                    "tp_gte25": int(r[6]),
                    "recall_gte25": round(int(r[6]) / int(r[2]), 6) if int(r[2]) > 0 else None,
                }
                for r in cur.fetchall()
            ]

            # 3. Per-rule standalone performance (extracted from triggered_rules JSONB)
            cur.execute(
                """
                SELECT
                    rule_obj->>'rule_id' AS rule_id,
                    COUNT(*) AS triggered_total,
                    COUNT(*) FILTER (WHERE t.is_fraud_source) AS tp,
                    COUNT(*) FILTER (WHERE NOT t.is_fraud_source) AS fp
                FROM fraud_detection_results f
                INNER JOIN transactions t
                    ON t.transaction_id = f.transaction_id
                CROSS JOIN LATERAL jsonb_array_elements(f.triggered_rules) AS rule_obj
                WHERE f.detection_version = %s
                GROUP BY rule_obj->>'rule_id'
                ORDER BY rule_id;
                """,
                (detection_version,),
            )
            total_rows_info = threshold_metrics["any_rule_score_gt_0"]
            total_actual_fraud = total_rows_info["tp"] + total_rows_info["fn"]
            total_nonfraud = total_rows_info["tn"] + total_rows_info["fp"]
            per_rule = []
            for rule_id, trig, tp, fp in cur.fetchall():
                tp, fp = int(tp), int(fp)
                fn = total_actual_fraud - tp
                tn = total_nonfraud - fp
                m = _metrics_from_counts(tp, fp, tn, fn)
                m["rule_id"] = rule_id
                m["triggered_total"] = int(trig)
                per_rule.append(m)

            # 4. Risk category distribution vs source labels
            cur.execute(
                """
                SELECT
                    risk_category,
                    COUNT(*) AS tx_count,
                    COUNT(*) FILTER (WHERE t.is_fraud_source) AS source_fraud_count,
                    ROUND(100.0 * COUNT(*) FILTER (WHERE t.is_fraud_source) / COUNT(*), 4) AS source_fraud_rate_pct
                FROM fraud_detection_results f
                INNER JOIN transactions t ON t.transaction_id = f.transaction_id
                WHERE f.detection_version = %s
                GROUP BY risk_category
                ORDER BY risk_category;
                """,
                (detection_version,),
            )
            by_category = [
                {
                    "risk_category": r[0],
                    "tx_count": int(r[1]),
                    "source_fraud_count": int(r[2]),
                    "source_fraud_rate_pct": float(r[3]),
                }
                for r in cur.fetchall()
            ]

    return {
        "detection_version": detection_version,
        "threshold_metrics": threshold_metrics,
        "by_transaction_type": by_type,
        "per_rule_metrics": per_rule,
        "by_risk_category": by_category,
    }


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run explainable fraud rules and evaluate.")
    parser.add_argument("--version", default="rules_v1.1")
    parser.add_argument("--step-batch-size", type=int, default=10)
    parser.add_argument("--max-step", type=int, default=None)
    parser.add_argument("--eval-only", action="store_true")
    parser.add_argument("--report", type=Path, default=DEFAULT_EVAL_REPORT)
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    s_cfg = RiskScoringConfig(detection_version=args.version)

    payload: dict[str, Any] = {}
    if not args.eval_only:
        payload["run_summary"] = run_monitoring(
            score_cfg=s_cfg,
            step_batch_size=args.step_batch_size,
            max_step=args.max_step,
        )
        print("\nRun summary:", json.dumps(payload["run_summary"], indent=2), flush=True)

    payload["evaluation"] = evaluate_against_source_labels(detection_version=args.version)
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    print(f"\nSaved evaluation report to {args.report}")
    print(json.dumps(payload["evaluation"], indent=2))


if __name__ == "__main__":
    main()
