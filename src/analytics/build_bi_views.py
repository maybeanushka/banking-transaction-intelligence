"""Build and validate the read-only PostgreSQL `bi` schema for Power BI.

Leaves public.transactions, public.accounts, and public.fraud_detection_results
completely untouched. Creates compact, pre-aggregated materialized views and
standalone summary tables so Power BI Import mode refreshes rapidly and renders
visuals in milliseconds.
"""

from __future__ import annotations

from pathlib import Path
import sys
import time

import psycopg2

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.database.config import load_database_config

SQL_PATH = ROOT / "database" / "power_bi_views.sql"


def build_bi_schema() -> None:
    cfg = load_database_config(env_path=ROOT / ".env")
    t0 = time.perf_counter()

    conn = psycopg2.connect(**cfg.to_psycopg2_kwargs())
    conn.autocommit = True
    try:
        with conn.cursor() as cur:
            print("1/3 Executing database/power_bi_views.sql (KPI, time, band, fraud MVs)...", flush=True)
            cur.execute(SQL_PATH.read_text(encoding="utf-8"))
            print(f"    Step 1/3 complete ({time.perf_counter() - t0:.1f}s)", flush=True)

            print("2/3 Building compact account BI tables via unlogged TEMP TABLE...", flush=True)
            t2 = time.perf_counter()
            cur.execute("DROP TABLE IF EXISTS tmp_acct_bi_stage;")
            cur.execute(
                """
                CREATE TEMP TABLE tmp_acct_bi_stage AS
                WITH acct_events AS (
                    SELECT
                        name_orig AS account_id,
                        'CUSTOMER'::varchar(16) AS account_prefix_type,
                        1 AS is_out, 0 AS is_in, amount,
                        name_dest AS counterparty, type, step
                    FROM public.transactions
                    UNION ALL
                    SELECT
                        name_dest AS account_id,
                        (CASE WHEN dest_is_merchant THEN 'MERCHANT' ELSE 'CUSTOMER' END)::varchar(16),
                        0 AS is_out, 1 AS is_in, amount,
                        name_orig AS counterparty, type, step
                    FROM public.transactions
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
                        ROUND(AVG(amount), 2) AS avg_amount,
                        MAX(amount) AS max_amount,
                        COUNT(DISTINCT counterparty) AS distinct_counterparties,
                        COUNT(DISTINCT type) AS distinct_types,
                        COUNT(DISTINCT step) AS active_steps
                    FROM acct_events
                    GROUP BY account_id
                ),
                tx_flags AS (
                    SELECT
                        t.name_orig, t.name_dest, t.is_fraud_source,
                        (f.result_id IS NOT NULL) AS flagged_any,
                        (COALESCE(f.risk_score, 0) >= 25) AS flagged_med_plus,
                        (f.risk_category = 'CRITICAL') AS flagged_critical
                    FROM public.transactions t
                    LEFT JOIN public.fraud_detection_results f
                        ON f.transaction_id = t.transaction_id
                       AND f.detection_version = 'rules_v1.1'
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
                    a.account_id, a.account_prefix_type, a.tx_total, a.tx_sent, a.tx_recv,
                    a.amt_total, a.amt_sent, a.amt_recv, a.avg_amount, a.max_amount,
                    a.distinct_counterparties, a.distinct_types, a.active_steps,
                    (a.amt_total >= 4800000.00) AS seg_high_value,
                    (a.tx_total >= 16) AS seg_high_frequency,
                    (a.tx_total <= 1) AS seg_low_activity,
                    (a.tx_total >= 2 AND (a.distinct_counterparties = 1 OR a.tx_total::numeric / NULLIF(a.distinct_counterparties, 0) >= 2.0)) AS seg_concentrated_cp,
                    (a.tx_recv::numeric / a.tx_total >= 0.80) AS seg_predom_inbound,
                    (a.tx_sent::numeric / a.tx_total >= 0.80) AS seg_predom_outbound,
                    (a.distinct_types >= 2) AS seg_diverse_type,
                    COALESCE(m.rule_flagged_any_tx, 0) AS rule_flagged_any_tx,
                    COALESCE(m.rule_flagged_med_plus_tx, 0) AS rule_flagged_med_plus_tx,
                    COALESCE(m.rule_critical_tx, 0) AS rule_critical_tx,
                    COALESCE(m.source_fraud_tx, 0) AS source_fraud_tx
                FROM acct_metrics a
                LEFT JOIN monitoring_overlay m USING (account_id);
                """
            )
            cur.execute("ANALYZE tmp_acct_bi_stage;")
            print(f"    Temp account summary built ({time.perf_counter() - t2:.1f}s)", flush=True)

            # Standalone compact tables (zero dependency on temp staging table!)
            cur.execute("DROP TABLE IF EXISTS bi.account_segment_summary;")
            cur.execute(
                """
                CREATE TABLE bi.account_segment_summary AS
                SELECT
                    seg.segment_name,
                    s.account_prefix_type,
                    COUNT(*) AS accounts,
                    SUM(s.tx_total) AS tx_participations,
                    ROUND(SUM(s.amt_total), 2) AS total_value,
                    ROUND(AVG(s.amt_total), 2) AS avg_account_value,
                    SUM(s.rule_flagged_any_tx) AS rules_v1_1_flagged_any_tx,
                    SUM(s.rule_flagged_med_plus_tx) AS rules_v1_1_flagged_med_plus_tx,
                    SUM(s.rule_critical_tx) AS rules_v1_1_critical_tx,
                    SUM(s.source_fraud_tx) AS source_fraud_tx
                FROM tmp_acct_bi_stage s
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
                """
            )

            cur.execute("DROP TABLE IF EXISTS bi.account_freq_value_bands;")
            cur.execute(
                """
                CREATE TABLE bi.account_freq_value_bands AS
                SELECT
                    CASE
                        WHEN tx_total = 1 THEN '1 tx'
                        WHEN tx_total <= 3 THEN '2-3 tx'
                        WHEN tx_total <= 10 THEN '4-10 tx'
                        WHEN tx_total <= 15 THEN '11-15 tx'
                        WHEN tx_total <= 30 THEN '16-30 tx'
                        ELSE '31+ tx'
                    END AS freq_band,
                    MIN(tx_total) AS band_sort_order,
                    COUNT(*) AS accounts,
                    SUM(tx_total) AS tx_participations,
                    ROUND(AVG(amt_total), 2) AS avg_total_value,
                    ROUND((PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY amt_total))::numeric, 2) AS median_total_value,
                    ROUND(SUM(rule_flagged_any_tx)::numeric / NULLIF(SUM(tx_total), 0), 6) AS flagged_any_rate,
                    ROUND(SUM(source_fraud_tx)::numeric / NULLIF(SUM(tx_total), 0), 6) AS source_fraud_rate
                FROM tmp_acct_bi_stage
                WHERE account_prefix_type = 'CUSTOMER'
                GROUP BY 1
                ORDER BY band_sort_order;
                """
            )

            cur.execute("DROP TABLE IF EXISTS bi.account_direction_roles;")
            cur.execute(
                """
                CREATE TABLE bi.account_direction_roles AS
                SELECT
                    account_prefix_type,
                    CASE
                        WHEN tx_sent > 0 AND tx_recv > 0 THEN 'Dual-role'
                        WHEN tx_sent > 0 THEN 'Outbound-only'
                        ELSE 'Inbound-only'
                    END AS direction_role,
                    COUNT(*) AS accounts,
                    SUM(tx_total) AS tx_participations,
                    ROUND(SUM(amt_total), 2) AS total_value
                FROM tmp_acct_bi_stage
                GROUP BY account_prefix_type, 2
                ORDER BY account_prefix_type, 2;
                """
            )

            cur.execute("DROP TABLE IF EXISTS bi.account_top_detail;")
            cur.execute(
                """
                CREATE TABLE bi.account_top_detail AS
                (
                    SELECT
                        'TOP_BY_VALUE'::varchar(24) AS list_type,
                        account_id, account_prefix_type, tx_total, tx_sent, tx_recv,
                        amt_total, avg_amount, max_amount, distinct_counterparties,
                        distinct_types, active_steps, seg_high_value, seg_high_frequency,
                        seg_predom_inbound, seg_predom_outbound, seg_diverse_type,
                        rule_flagged_any_tx, rule_critical_tx, source_fraud_tx
                    FROM tmp_acct_bi_stage
                    ORDER BY amt_total DESC
                    LIMIT 250
                )
                UNION ALL
                (
                    SELECT
                        'TOP_BY_FREQUENCY'::varchar(24) AS list_type,
                        account_id, account_prefix_type, tx_total, tx_sent, tx_recv,
                        amt_total, avg_amount, max_amount, distinct_counterparties,
                        distinct_types, active_steps, seg_high_value, seg_high_frequency,
                        seg_predom_inbound, seg_predom_outbound, seg_diverse_type,
                        rule_flagged_any_tx, rule_critical_tx, source_fraud_tx
                    FROM tmp_acct_bi_stage
                    ORDER BY tx_total DESC, amt_total DESC
                    LIMIT 250
                );
                """
            )

            cur.execute("DROP TABLE tmp_acct_bi_stage;")

            print("3/3 Validating all `bi` materialized views & tables...", flush=True)
            cur.execute("SELECT matviewname FROM pg_matviews WHERE schemaname='bi' ORDER BY 1;")
            for (mv,) in cur.fetchall():
                cur.execute(f"SELECT COUNT(*), pg_size_pretty(pg_total_relation_size('bi.{mv}')) FROM bi.{mv};")
                cnt, sz = cur.fetchone()
                print(f"  MV  bi.{mv:30s}: {cnt:>8,} rows | {sz:>10s}", flush=True)

            cur.execute("SELECT table_name FROM information_schema.tables WHERE table_schema='bi' AND table_type='BASE TABLE' ORDER BY 1;")
            for (tb,) in cur.fetchall():
                cur.execute(f"SELECT COUNT(*), pg_size_pretty(pg_total_relation_size('bi.{tb}')) FROM bi.{tb};")
                cnt, sz = cur.fetchone()
                print(f"  TBL bi.{tb:30s}: {cnt:>8,} rows | {sz:>10s}", flush=True)

            cur.execute(
                """
                SELECT total_transactions, total_transaction_value, median_transaction_amount,
                       rules_v1_1_flagged_any_count, rules_v1_1_flagged_med_plus_count,
                       rules_v1_1_critical_count, source_fraud_label_count
                FROM bi.mv_kpi_overview;
                """
            )
            kpi = cur.fetchone()
            assert int(kpi[0]) == 6_362_620
            assert int(kpi[3]) == 765_587
            assert int(kpi[4]) == 469_650
            assert int(kpi[5]) == 12_953
            assert int(kpi[6]) == 8_213

            cur.execute("SELECT SUM(tx_count), SUM(rule_flagged_any_count), SUM(source_fraud_count) FROM bi.mv_step_type_metrics;")
            st = cur.fetchone()
            assert int(st[0]) == 6_362_620
            assert int(st[1]) == 765_587
            assert int(st[2]) == 8_213

            cur.execute("SELECT SUM(accounts) FROM bi.account_direction_roles;")
            tot_accts = int(cur.fetchone()[0])
            assert tot_accts == 9_073_900

            print("\nALL BI RECONCILIATION ASSERTIONS PASSED!", flush=True)
            print("  KPI:", kpi, flush=True)
            print(f"  Total unique accounts: {tot_accts:,}", flush=True)
    finally:
        conn.close()

    print(f"Completed BI schema build in {time.perf_counter() - t0:.2f}s", flush=True)


if __name__ == "__main__":
    build_bi_schema()
