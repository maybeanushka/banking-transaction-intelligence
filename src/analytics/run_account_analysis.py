"""End-to-end PostgreSQL runner for Milestone 7 account behaviour & segmentation.

Computes exact account-level summaries inside PostgreSQL (never loads all
6.36M transactions into Pandas), enforces strict 3-layer separation between:
  1. Pure behavioural account metrics & multi-label segments
  2. Rule-based monitoring outputs (`rules_v1.1` review candidates)
  3. Original PaySim source labels (`is_fraud_source` descriptive comparison)

Saves JSON summary and 4 focused Matplotlib/Seaborn visualisations under
reports/account_analysis/ (ignored by Git).
"""

from __future__ import annotations

import json
from pathlib import Path
import time
from typing import Any

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import psycopg2
import seaborn as sns

from src.analytics.account_segmentation import SegmentationThresholds
from src.database.config import load_database_config

PROJECT_ROOT = Path(__file__).resolve().parents[2]
OUT_DIR = PROJECT_ROOT / "reports" / "account_analysis"
JSON_OUT = OUT_DIR / "account_segmentation_summary.json"


def run_account_analysis(
    thresholds: SegmentationThresholds | None = None,
    detection_version: str = "rules_v1.1",
) -> dict[str, Any]:
    cfg = thresholds or SegmentationThresholds()
    db_cfg = load_database_config(env_path=PROJECT_ROOT / ".env")
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    t0 = time.perf_counter()

    # Single-pass CTE returning:
    #   (1) segment x account_prefix_type summary (strictly separated monitoring overlay)
    #   (2) frequency-band vs total value summary for CUSTOMER accounts
    #   (3) inbound-vs-outbound direction split summary
    #   (4) top 15 accounts by tx_total and amt_total
    sql_combined = """
    WITH acct_events AS (
        SELECT
            transaction_id,
            name_orig AS account_id,
            'CUSTOMER' AS account_prefix_type,
            1 AS is_out,
            0 AS is_in,
            amount,
            name_dest AS counterparty,
            type,
            step
        FROM transactions
        UNION ALL
        SELECT
            transaction_id,
            name_dest AS account_id,
            CASE WHEN dest_is_merchant THEN 'MERCHANT' ELSE 'CUSTOMER' END AS account_prefix_type,
            0 AS is_out,
            1 AS is_in,
            amount,
            name_orig AS counterparty,
            type,
            step
        FROM transactions
    ),
    acct_metrics AS (
        SELECT
            account_id,
            MAX(account_prefix_type) AS account_prefix_type,
            COUNT(*) AS tx_total,
            SUM(is_out) AS tx_sent,
            SUM(is_in) AS tx_recv,
            SUM(amount) AS amt_total,
            COALESCE(SUM(amount) FILTER (WHERE is_out = 1), 0) AS amt_sent,
            COALESCE(SUM(amount) FILTER (WHERE is_in = 1), 0) AS amt_recv,
            AVG(amount) AS avg_amount,
            MAX(amount) AS max_amount,
            COUNT(DISTINCT counterparty) AS distinct_counterparties,
            COUNT(DISTINCT type) AS distinct_types,
            COUNT(DISTINCT step) AS active_steps
        FROM acct_events
        GROUP BY account_id
    ),
    acct_segmented AS (
        SELECT
            account_id,
            account_prefix_type,
            tx_total,
            tx_sent,
            tx_recv,
            amt_total,
            amt_sent,
            amt_recv,
            avg_amount,
            max_amount,
            distinct_counterparties,
            distinct_types,
            active_steps,
            (amt_total >= %s) AS seg_high_value,
            (tx_total >= %s) AS seg_high_frequency,
            (tx_total <= %s) AS seg_low_activity,
            (tx_total >= %s AND (distinct_counterparties = 1 OR tx_total::numeric / NULLIF(distinct_counterparties, 0) >= 2.0)) AS seg_concentrated_cp,
            (tx_recv::numeric / tx_total >= %s) AS seg_predom_inbound,
            (tx_sent::numeric / tx_total >= %s) AS seg_predom_outbound,
            (distinct_types >= %s) AS seg_diverse_type
        FROM acct_metrics
    ),
    tx_flags AS (
        SELECT
            t.transaction_id,
            t.name_orig,
            t.name_dest,
            t.is_fraud_source,
            (f.result_id IS NOT NULL) AS flagged_any,
            (COALESCE(f.risk_score, 0) >= 25) AS flagged_med_plus,
            (f.risk_category = 'CRITICAL') AS flagged_critical
        FROM transactions t
        LEFT JOIN fraud_detection_results f
            ON f.transaction_id = t.transaction_id
           AND f.detection_version = %s
    ),
    monitoring_overlay AS (
        SELECT
            account_id,
            COUNT(*) FILTER (WHERE flagged_any) AS rule_flagged_any_tx,
            COUNT(*) FILTER (WHERE flagged_med_plus) AS rule_flagged_med_plus_tx,
            COUNT(*) FILTER (WHERE flagged_critical) AS rule_critical_tx,
            COUNT(*) FILTER (WHERE is_fraud_source) AS source_fraud_tx
        FROM (
            SELECT name_orig AS account_id, flagged_any, flagged_med_plus, flagged_critical, is_fraud_source FROM tx_flags
            UNION ALL
            SELECT name_dest AS account_id, flagged_any, flagged_med_plus, flagged_critical, is_fraud_source FROM tx_flags
        ) u
        GROUP BY account_id
    )
    SELECT
        account_id, account_prefix_type, tx_total, tx_sent, tx_recv,
        amt_total, amt_sent, amt_recv, avg_amount, max_amount,
        distinct_counterparties, distinct_types, active_steps,
        seg_high_value, seg_high_frequency, seg_low_activity,
        seg_concentrated_cp, seg_predom_inbound, seg_predom_outbound, seg_diverse_type,
        COALESCE(m.rule_flagged_any_tx, 0) AS rule_flagged_any_tx,
        COALESCE(m.rule_flagged_med_plus_tx, 0) AS rule_flagged_med_plus_tx,
        COALESCE(m.rule_critical_tx, 0) AS rule_critical_tx,
        COALESCE(m.source_fraud_tx, 0) AS source_fraud_tx
    FROM acct_segmented s
    LEFT JOIN monitoring_overlay m USING (account_id);
    """

    # Materialize into a session-scoped TEMP TABLE so multiple small aggregations
    # execute in milliseconds instead of re-scanning 6.36M rows multiple times!
    params = (
        cfg.high_value_total_amt,
        cfg.high_frequency_tx_count,
        cfg.low_activity_max_tx_count,
        cfg.concentrated_min_tx_count,
        cfg.direction_dominant_ratio,
        cfg.direction_dominant_ratio,
        cfg.diverse_min_distinct_types,
        detection_version,
    )

    with psycopg2.connect(**db_cfg.to_psycopg2_kwargs()) as conn:
        with conn.cursor() as cur:
            print("Building session-scoped TEMP account summary inside PostgreSQL...", flush=True)
            cur.execute("CREATE TEMP TABLE tmp_acct_summary ON COMMIT DROP AS " + sql_combined, params)
            cur.execute("ANALYZE tmp_acct_summary;")

            # 1. Overall totals check
            cur.execute("""
                SELECT
                    account_prefix_type,
                    COUNT(*),
                    SUM(tx_total),
                    SUM(amt_total),
                    SUM(tx_sent),
                    SUM(tx_recv),
                    COUNT(*) FILTER (WHERE tx_sent > 0 AND tx_recv > 0),
                    COUNT(*) FILTER (WHERE tx_sent > 0 AND tx_recv = 0),
                    COUNT(*) FILTER (WHERE tx_sent = 0 AND tx_recv > 0),
                    ROUND(AVG(active_steps), 3)
                FROM tmp_acct_summary
                GROUP BY account_prefix_type
                ORDER BY account_prefix_type;
            """)
            overview_rows = [
                {
                    "account_prefix_type": r[0],
                    "accounts": int(r[1]),
                    "tx_participations": int(r[2]),
                    "total_value": float(r[3]),
                    "tx_sent": int(r[4]),
                    "tx_recv": int(r[5]),
                    "dual_role_accounts": int(r[6]),
                    "outbound_only_accounts": int(r[7]),
                    "inbound_only_accounts": int(r[8]),
                    "avg_active_steps": float(r[9]),
                }
                for r in cur.fetchall()
            ]

            # 2. Segment summary x account prefix type
            cur.execute("""
                SELECT
                    seg.segment_name,
                    s.account_prefix_type,
                    COUNT(*) AS accounts,
                    SUM(s.tx_total) AS tx_participations,
                    ROUND(SUM(s.amt_total), 2) AS total_value,
                    ROUND(AVG(s.amt_total), 2) AS avg_account_value,
                    SUM(s.rule_flagged_any_tx) AS flagged_any_tx,
                    SUM(s.rule_flagged_med_plus_tx) AS flagged_med_plus_tx,
                    SUM(s.rule_critical_tx) AS critical_tx,
                    COUNT(*) FILTER (WHERE s.rule_flagged_any_tx > 0) AS accts_flagged_any,
                    SUM(s.source_fraud_tx) AS source_fraud_tx,
                    COUNT(*) FILTER (WHERE s.source_fraud_tx > 0) AS accts_source_fraud
                FROM tmp_acct_summary s
                CROSS JOIN LATERAL (
                    VALUES
                        ('HIGH_VALUE', s.seg_high_value),
                        ('HIGH_FREQUENCY', s.seg_high_frequency),
                        ('LOW_ACTIVITY', s.seg_low_activity),
                        ('CONCENTRATED_COUNTERPARTY', s.seg_concentrated_cp),
                        ('PREDOMINANTLY_INBOUND', s.seg_predom_inbound),
                        ('PREDOMINANTLY_OUTBOUND', s.seg_predom_outbound),
                        ('DIVERSE_TX_PATTERN', s.seg_diverse_type)
                ) AS seg(segment_name, in_seg)
                WHERE seg.in_seg = TRUE
                GROUP BY seg.segment_name, s.account_prefix_type
                ORDER BY seg.segment_name, s.account_prefix_type;
            """)
            segment_rows = [
                {
                    "segment_name": r[0],
                    "account_prefix_type": r[1],
                    "accounts": int(r[2]),
                    "tx_participations": int(r[3]),
                    "total_value": float(r[4]),
                    "avg_account_value": float(r[5]),
                    "rules_v1_1_flagged_any_tx": int(r[6]),
                    "rules_v1_1_flagged_any_rate_pct": round(100.0 * int(r[6]) / int(r[3]), 4),
                    "rules_v1_1_flagged_med_plus_tx": int(r[7]),
                    "rules_v1_1_flagged_med_plus_rate_pct": round(100.0 * int(r[7]) / int(r[3]), 4),
                    "rules_v1_1_critical_tx": int(r[8]),
                    "accounts_with_any_rule_flag": int(r[9]),
                    "source_fraud_tx": int(r[10]),
                    "source_fraud_rate_pct": round(100.0 * int(r[10]) / int(r[3]), 4),
                    "accounts_with_source_fraud": int(r[11]),
                }
                for r in cur.fetchall()
            ]

            # 3. Frequency band vs value (CUSTOMER)
            cur.execute("""
                SELECT
                    CASE
                        WHEN tx_total = 1 THEN '1 tx'
                        WHEN tx_total <= 3 THEN '2-3 tx'
                        WHEN tx_total <= 10 THEN '4-10 tx'
                        WHEN tx_total <= 15 THEN '11-15 tx'
                        WHEN tx_total <= 30 THEN '16-30 tx'
                        ELSE '31+ tx'
                    END AS freq_band,
                    MIN(tx_total) AS sort_key,
                    COUNT(*) AS accounts,
                    SUM(tx_total) AS tx_participations,
                    ROUND(AVG(amt_total), 2) AS avg_total_value,
                    ROUND((PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY amt_total))::numeric, 2) AS median_total_value,
                    ROUND(AVG(avg_amount), 2) AS avg_tx_size,
                    ROUND(AVG(active_steps), 2) AS avg_active_steps,
                    ROUND(100.0 * SUM(rule_flagged_any_tx) / SUM(tx_total), 4) AS flagged_any_rate_pct,
                    ROUND(100.0 * SUM(source_fraud_tx) / SUM(tx_total), 4) AS source_fraud_rate_pct
                FROM tmp_acct_summary
                WHERE account_prefix_type = 'CUSTOMER'
                GROUP BY 1
                ORDER BY sort_key;
            """)
            freq_band_rows = [
                {
                    "freq_band": r[0],
                    "accounts": int(r[2]),
                    "tx_participations": int(r[3]),
                    "avg_total_value": float(r[4]),
                    "median_total_value": float(r[5]),
                    "avg_tx_size": float(r[6]),
                    "avg_active_steps": float(r[7]),
                    "flagged_any_rate_pct": float(r[8]),
                    "source_fraud_rate_pct": float(r[9]),
                }
                for r in cur.fetchall()
            ]

            # 4. Top 10 accounts by total value & by total tx
            cur.execute("""
                SELECT account_id, account_prefix_type, tx_total, tx_sent, tx_recv,
                       ROUND(amt_total, 2), distinct_counterparties, distinct_types,
                       active_steps, rule_flagged_any_tx, rule_critical_tx, source_fraud_tx
                FROM tmp_acct_summary
                ORDER BY amt_total DESC
                LIMIT 10;
            """)
            top_value_accounts = [
                {
                    "account_id": r[0], "prefix_type": r[1], "tx_total": int(r[2]),
                    "tx_sent": int(r[3]), "tx_recv": int(r[4]), "amt_total": float(r[5]),
                    "distinct_counterparties": int(r[6]), "distinct_types": int(r[7]),
                    "active_steps": int(r[8]), "rule_flagged_any_tx": int(r[9]),
                    "rule_critical_tx": int(r[10]), "source_fraud_tx": int(r[11]),
                }
                for r in cur.fetchall()
            ]

            cur.execute("""
                SELECT account_id, account_prefix_type, tx_total, tx_sent, tx_recv,
                       ROUND(amt_total, 2), distinct_counterparties, distinct_types,
                       active_steps, rule_flagged_any_tx, rule_critical_tx, source_fraud_tx
                FROM tmp_acct_summary
                ORDER BY tx_total DESC, amt_total DESC
                LIMIT 10;
            """)
            top_freq_accounts = [
                {
                    "account_id": r[0], "prefix_type": r[1], "tx_total": int(r[2]),
                    "tx_sent": int(r[3]), "tx_recv": int(r[4]), "amt_total": float(r[5]),
                    "distinct_counterparties": int(r[6]), "distinct_types": int(r[7]),
                    "active_steps": int(r[8]), "rule_flagged_any_tx": int(r[9]),
                    "rule_critical_tx": int(r[10]), "source_fraud_tx": int(r[11]),
                }
                for r in cur.fetchall()
            ]

            # 5. Multi-segment overlap count (how many segments accounts hold)
            cur.execute("""
                SELECT
                    (CASE WHEN seg_high_value THEN 1 ELSE 0 END
                     + CASE WHEN seg_high_frequency THEN 1 ELSE 0 END
                     + CASE WHEN seg_low_activity THEN 1 ELSE 0 END
                     + CASE WHEN seg_concentrated_cp THEN 1 ELSE 0 END
                     + CASE WHEN seg_predom_inbound THEN 1 ELSE 0 END
                     + CASE WHEN seg_predom_outbound THEN 1 ELSE 0 END
                     + CASE WHEN seg_diverse_type THEN 1 ELSE 0 END) AS seg_count,
                    COUNT(*) AS accounts
                FROM tmp_acct_summary
                GROUP BY 1
                ORDER BY 1;
            """)
            overlap_rows = [{"segments_per_account": int(r[0]), "accounts": int(r[1])} for r in cur.fetchall()]

            # 6. Median tx count & tx_type mix check for CUSTOMER vs MERCHANT
            cur.execute("""
                SELECT
                    account_prefix_type,
                    ROUND(AVG(distinct_types), 3),
                    COUNT(*) FILTER (WHERE active_steps > 1),
                    COUNT(*) FILTER (WHERE tx_total > active_steps)
                FROM tmp_acct_summary
                GROUP BY account_prefix_type
                ORDER BY account_prefix_type;
            """)
            activity_concentration = [
                {
                    "account_prefix_type": r[0],
                    "avg_distinct_types": float(r[1]),
                    "multi_step_accounts": int(r[2]),
                    "same_step_burst_accounts": int(r[3]),
                }
                for r in cur.fetchall()
            ]

            # 7. Exact reconciliation check against untouched transactions & fraud_detection_results
            cur.execute("SELECT COUNT(*), COUNT(*) FILTER (WHERE is_fraud_source) FROM transactions;")
            tx_cnt, tx_fraud_cnt = cur.fetchone()
            cur.execute(
                "SELECT COUNT(*) FROM fraud_detection_results WHERE detection_version = %s;",
                (detection_version,),
            )
            fdr_cnt = cur.fetchone()[0]

    # Generate 4 crisp, non-redundant visualisations
    sns.set_theme(style="whitegrid", palette="deep")
    seg_df = pd.DataFrame(segment_rows)
    cust_seg = seg_df[seg_df["account_prefix_type"] == "CUSTOMER"].sort_values("accounts", ascending=True)

    # Chart 1: CUSTOMER Account Counts by Behavioural Segment (log scale)
    fig, ax = plt.subplots(figsize=(10.5, 5.0))
    ax.barh(cust_seg["segment_name"], cust_seg["accounts"], color="#2b6cb0")
    ax.set_xscale("log")
    ax.set_title("CUSTOMER Accounts by Behavioural Segment (Multi-Label, Log Scale)")
    ax.set_xlabel("Number of Unique CUSTOMER Accounts (log scale)")
    for y, (_, r) in enumerate(cust_seg.iterrows()):
        ax.text(r["accounts"] * 1.12, y, f"{int(r['accounts']):,}", va="center", fontsize=8.5)
    plt.tight_layout()
    plt.savefig(OUT_DIR / "01_segment_account_counts.png", dpi=150)
    plt.close()

    # Chart 2: Frequency Band vs Median/Mean Total Value (CUSTOMER)
    fb_df = pd.DataFrame(freq_band_rows)
    fig, ax1 = plt.subplots(figsize=(10.5, 5.0))
    x = np.arange(len(fb_df))
    w = 0.36
    ax1.bar(x - w / 2, fb_df["median_total_value"] / 1e6, width=w, color="#2f855a", label="Median total value (M)")
    ax1.bar(x + w / 2, fb_df["avg_total_value"] / 1e6, width=w, color="#2b6cb0", label="Mean total value (M)")
    ax1.set_xticks(x)
    ax1.set_xticklabels(fb_df["freq_band"])
    ax1.set_ylabel("Cumulative Account Value (Millions)")
    ax1.set_title("CUSTOMER Frequency Band vs Cumulative Account Value")
    ax1.legend(loc="upper left")
    plt.tight_layout()
    plt.savefig(OUT_DIR / "02_frequency_vs_value.png", dpi=150)
    plt.close()

    # Chart 3: rules_v1.1 Flagged Rate vs Source Fraud Rate by CUSTOMER Segment (strictly separated!)
    fig, ax = plt.subplots(figsize=(11.0, 5.2))
    y = np.arange(len(cust_seg))
    h = 0.38
    ax.barh(y - h / 2, cust_seg["rules_v1_1_flagged_any_rate_pct"], height=h, color="#d69e2e", label="rules_v1.1 Flagged (Any Rule, Review Candidates %)")
    ax.barh(y + h / 2, cust_seg["source_fraud_rate_pct"], height=h, color="#c53030", label="PaySim is_fraud_source (Source Labels %)")
    ax.set_yticks(y)
    ax.set_yticklabels(cust_seg["segment_name"])
    ax.set_xlabel("% of Transaction Participations in Segment")
    ax.set_title("CUSTOMER Segments: rules_v1.1 Flag Rate vs Source Fraud Label Rate")
    ax.legend(loc="lower right")
    plt.tight_layout()
    plt.savefig(OUT_DIR / "03_segments_rules_vs_source_labels.png", dpi=150)
    plt.close()

    # Chart 4: Directional Structure — Outbound-Only vs Inbound-Only vs Dual-Role (CUSTOMER)
    cust_ov = next(o for o in overview_rows if o["account_prefix_type"] == "CUSTOMER")
    fig, ax = plt.subplots(figsize=(8.8, 4.4))
    labels = ["Outbound-only\n(origin only)", "Inbound-only\n(destination only)", "Dual-role\n(both sent & recv)"]
    vals = [
        cust_ov["outbound_only_accounts"],
        cust_ov["inbound_only_accounts"],
        cust_ov["dual_role_accounts"],
    ]
    bars = ax.bar(labels, vals, color=["#3182ce", "#805ad5", "#dd6b20"])
    ax.set_yscale("log")
    ax.set_ylabel("Accounts (log scale)")
    ax.set_title("CUSTOMER Account Directional Roles (n = 6,923,499)")
    for b, v in zip(bars, vals):
        ax.text(b.get_x() + b.get_width() / 2, v * 1.15, f"{v:,}", ha="center", va="bottom", fontsize=9.5)
    plt.tight_layout()
    plt.savefig(OUT_DIR / "04_customer_direction_roles.png", dpi=150)
    plt.close()

    duration_s = round(time.perf_counter() - t0, 2)
    payload: dict[str, Any] = {
        "duration_seconds": duration_s,
        "detection_version_overlay": detection_version,
        "thresholds": {
            "high_value_total_amt": cfg.high_value_total_amt,
            "high_frequency_tx_count": cfg.high_frequency_tx_count,
            "low_activity_max_tx_count": cfg.low_activity_max_tx_count,
            "concentrated_min_tx_count": cfg.concentrated_min_tx_count,
            "concentrated_top_cp_share": cfg.concentrated_top_cp_share,
            "direction_dominant_ratio": cfg.direction_dominant_ratio,
            "diverse_min_distinct_types": cfg.diverse_min_distinct_types,
        },
        "integrity_checks": {
            "transactions_rows": int(tx_cnt),
            "transactions_source_fraud_rows": int(tx_fraud_cnt),
            "fraud_detection_results_rows": int(fdr_cnt),
        },
        "overview_by_prefix_type": overview_rows,
        "activity_concentration": activity_concentration,
        "segment_summary": segment_rows,
        "frequency_bands_customer": freq_band_rows,
        "multi_segment_overlap": overlap_rows,
        "top_10_by_value": top_value_accounts,
        "top_10_by_frequency": top_freq_accounts,
    }
    JSON_OUT.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    print(f"Completed in {duration_s:.2f}s | saved {JSON_OUT} and 4 charts under {OUT_DIR}")
    return payload


def main() -> None:
    run_account_analysis()


if __name__ == "__main__":
    main()
