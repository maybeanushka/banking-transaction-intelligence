-- ============================================================================
-- database/power_bi_views.sql
-- Banking Transaction Analytics and Fraud Intelligence System (Milestone 8)
--
-- Dedicated read-only `bi` schema for Microsoft Power BI Desktop.
-- Leaves public.transactions, public.accounts, and public.fraud_detection_results
-- completely untouched.
--
-- Performance strategy:
--   Instead of importing 6.36M transactions and 9.07M accounts into Power BI,
--   expose compact, pre-aggregated materialized views (`bi.mv_*`) and views
--   (`bi.vw_*`) so Power BI Import mode refreshes rapidly and renders visuals
--   in milliseconds.
--
-- Separation guarantee:
--   Rule-based alerts (`rules_v1.1` review candidates) are strictly separated
--   from PaySim original source labels (`is_fraud_source`, `is_flagged_fraud_source`).
-- ============================================================================

CREATE SCHEMA IF NOT EXISTS bi;

-- 1. Executive KPI Overview (1 row — exact population metrics including median)
DROP MATERIALIZED VIEW IF EXISTS bi.mv_kpi_overview;
CREATE MATERIALIZED VIEW bi.mv_kpi_overview AS
SELECT
    COUNT(*)                                                                    AS total_transactions,
    ROUND(SUM(t.amount), 2)                                                     AS total_transaction_value,
    ROUND(AVG(t.amount), 2)                                                     AS avg_transaction_amount,
    ROUND((PERCENTILE_CONT(0.50) WITHIN GROUP (ORDER BY t.amount))::numeric, 2) AS median_transaction_amount,
    ROUND((PERCENTILE_CONT(0.99) WITHIN GROUP (ORDER BY t.amount))::numeric, 2) AS p99_transaction_amount,
    MIN(t.step)                                                                 AS min_step,
    MAX(t.step)                                                                 AS max_step,
    COUNT(DISTINCT t.step)                                                      AS unique_steps,
    COUNT(*) FILTER (WHERE t.dest_is_merchant)                                  AS merchant_dest_transactions,
    COUNT(*) FILTER (WHERE t.is_zero_amount)                                    AS zero_amount_transactions,
    -- Source dataset labels (NOT project-generated flags)
    COUNT(*) FILTER (WHERE t.is_fraud_source)                                   AS source_fraud_label_count,
    COUNT(*) FILTER (WHERE t.is_flagged_fraud_source)                           AS source_flagged_label_count,
    -- Project rule-based monitoring outputs (rules_v1.1 review candidates)
    COUNT(*) FILTER (WHERE f.result_id IS NOT NULL)                             AS rules_v1_1_flagged_any_count,
    COUNT(*) FILTER (WHERE COALESCE(f.risk_score, 0) >= 25)                     AS rules_v1_1_flagged_med_plus_count,
    COUNT(*) FILTER (WHERE f.risk_category = 'CRITICAL')                        AS rules_v1_1_critical_count
FROM public.transactions t
LEFT JOIN public.fraud_detection_results f
    ON f.transaction_id = t.transaction_id
   AND f.detection_version = 'rules_v1.1';

-- 2. Fact-level Time & Channel Grain: step x type (~3,700 rows instead of 6.36M!)
--    Powers Page 1, Page 2, and Page 3 slicers & trend visuals interactively.
DROP MATERIALIZED VIEW IF EXISTS bi.mv_step_type_metrics;
CREATE MATERIALIZED VIEW bi.mv_step_type_metrics AS
SELECT
    t.step,
    ((t.step - 1) / 24) + 1                                                     AS sim_day,
    (t.step % 24)                                                               AS sim_hour,
    t.type                                                                      AS tx_type,
    COUNT(*)                                                                    AS tx_count,
    ROUND(SUM(t.amount), 2)                                                     AS total_value,
    ROUND(AVG(t.amount), 2)                                                     AS avg_amount,
    MIN(t.amount)                                                               AS min_amount,
    MAX(t.amount)                                                               AS max_amount,
    COUNT(*) FILTER (WHERE t.amount >= 1000000)                                 AS high_value_tx_1m,
    ROUND(COALESCE(SUM(t.amount) FILTER (WHERE t.amount >= 1000000), 0), 2)     AS high_value_total_1m,
    COUNT(*) FILTER (WHERE t.is_fraud_source)                                   AS source_fraud_count,
    COUNT(*) FILTER (WHERE t.is_flagged_fraud_source)                           AS source_flagged_count,
    COUNT(*) FILTER (WHERE f.result_id IS NOT NULL)                             AS rule_flagged_any_count,
    COUNT(*) FILTER (WHERE COALESCE(f.risk_score, 0) >= 25)                     AS rule_flagged_med_plus_count,
    COUNT(*) FILTER (WHERE f.risk_category = 'CRITICAL')                        AS rule_critical_count,
    COUNT(*) FILTER (WHERE f.result_id IS NOT NULL AND t.is_fraud_source)       AS tp_any_count,
    COUNT(*) FILTER (WHERE f.result_id IS NOT NULL AND NOT t.is_fraud_source)   AS fp_any_count,
    COUNT(*) FILTER (WHERE f.result_id IS NULL AND t.is_fraud_source)           AS fn_any_count,
    COUNT(*) FILTER (WHERE f.result_id IS NULL AND NOT t.is_fraud_source)       AS tn_any_count
FROM public.transactions t
LEFT JOIN public.fraud_detection_results f
    ON f.transaction_id = t.transaction_id
   AND f.detection_version = 'rules_v1.1'
GROUP BY t.step, t.type;

CREATE UNIQUE INDEX IF NOT EXISTS idx_bi_step_type_pk
    ON bi.mv_step_type_metrics (step, tx_type);

-- 3. Amount Band x Transaction Type Distribution (Page 2)
DROP MATERIALIZED VIEW IF EXISTS bi.mv_amount_band_summary;
CREATE MATERIALIZED VIEW bi.mv_amount_band_summary AS
WITH banded AS (
    SELECT
        type AS tx_type,
        CASE
            WHEN amount = 0         THEN '0. Zero (0.00)'
            WHEN amount < 1000      THEN '1. Micro (<1K)'
            WHEN amount < 10000     THEN '2. Small (1K-10K)'
            WHEN amount < 100000    THEN '3. Medium (10K-100K)'
            WHEN amount < 500000    THEN '4. Large (100K-500K)'
            WHEN amount < 1000000   THEN '5. Very Large (500K-1M)'
            WHEN amount < 10000000  THEN '6. High-Value (1M-10M)'
            ELSE                         '7. Extreme (>=10M)'
        END AS amount_band,
        CASE
            WHEN amount = 0         THEN 0
            WHEN amount < 1000      THEN 1
            WHEN amount < 10000     THEN 2
            WHEN amount < 100000    THEN 3
            WHEN amount < 500000    THEN 4
            WHEN amount < 1000000   THEN 5
            WHEN amount < 10000000  THEN 6
            ELSE                         7
        END AS band_sort_order,
        amount,
        is_fraud_source
    FROM public.transactions
)
SELECT
    band_sort_order,
    amount_band,
    tx_type,
    COUNT(*)                                        AS tx_count,
    ROUND(SUM(amount), 2)                           AS total_value,
    COUNT(*) FILTER (WHERE is_fraud_source)         AS source_fraud_count
FROM banded
GROUP BY band_sort_order, amount_band, tx_type;

-- 4. Fraud Monitoring Risk Distribution (rules_v1.1) — Page 3
DROP MATERIALIZED VIEW IF EXISTS bi.mv_fraud_risk_distribution;
CREATE MATERIALIZED VIEW bi.mv_fraud_risk_distribution AS
SELECT
    f.detection_version,
    f.risk_category,
    CASE f.risk_category
        WHEN 'LOW'      THEN 1
        WHEN 'MEDIUM'   THEN 2
        WHEN 'HIGH'     THEN 3
        WHEN 'CRITICAL' THEN 4
    END                                                     AS risk_sort_order,
    (FLOOR(f.risk_score / 5) * 5)::integer                  AS score_bucket_low,
    t.type                                                  AS tx_type,
    COUNT(*)                                                AS flagged_tx_count,
    ROUND(SUM(t.amount), 2)                                 AS flagged_total_value,
    COUNT(*) FILTER (WHERE t.is_fraud_source)               AS source_fraud_count,
    COUNT(*) FILTER (WHERE NOT t.is_fraud_source)           AS non_fraud_source_count
FROM public.fraud_detection_results f
INNER JOIN public.transactions t
    ON t.transaction_id = f.transaction_id
WHERE f.detection_version = 'rules_v1.1'
GROUP BY f.detection_version, f.risk_category, (FLOOR(f.risk_score / 5) * 5)::integer, t.type;

-- 5. Fraud Rule-Wise Trigger & Evaluation Metrics (rules_v1.1) — Page 3
DROP MATERIALIZED VIEW IF EXISTS bi.mv_fraud_rule_metrics;
CREATE MATERIALIZED VIEW bi.mv_fraud_rule_metrics AS
WITH totals AS (
    SELECT
        COUNT(*)                                    AS total_tx,
        COUNT(*) FILTER (WHERE is_fraud_source)     AS total_fraud,
        COUNT(*) FILTER (WHERE NOT is_fraud_source) AS total_nonfraud
    FROM public.transactions
),
rule_hits AS (
    SELECT
        rule_obj->>'rule_id'                            AS rule_id,
        MAX(rule_obj->>'severity')                      AS severity,
        MAX(rule_obj->>'group')                         AS rule_group,
        COUNT(*)                                        AS triggered_total,
        COUNT(*) FILTER (WHERE t.is_fraud_source)       AS tp,
        COUNT(*) FILTER (WHERE NOT t.is_fraud_source)   AS fp
    FROM public.fraud_detection_results f
    INNER JOIN public.transactions t
        ON t.transaction_id = f.transaction_id
    CROSS JOIN LATERAL jsonb_array_elements(f.triggered_rules) AS rule_obj
    WHERE f.detection_version = 'rules_v1.1'
    GROUP BY rule_obj->>'rule_id'
)
SELECT
    r.rule_id,
    r.severity,
    r.rule_group,
    r.triggered_total,
    r.tp,
    r.fp,
    (tot.total_nonfraud - r.fp)                         AS tn,
    (tot.total_fraud - r.tp)                            AS fn,
    ROUND(r.tp::numeric / NULLIF(r.tp + r.fp, 0), 6)    AS precision_val,
    ROUND(r.tp::numeric / NULLIF(r.tp + (tot.total_fraud - r.tp), 0), 6) AS recall_val
FROM rule_hits r
CROSS JOIN totals tot
ORDER BY r.rule_id;

-- 6. Fraud Threshold Evaluation Summary (rules_v1.1) — Page 3
DROP MATERIALIZED VIEW IF EXISTS bi.mv_fraud_threshold_eval;
CREATE MATERIALIZED VIEW bi.mv_fraud_threshold_eval AS
WITH scored AS (
    SELECT
        t.is_fraud_source,
        COALESCE(f.risk_score, 0) AS risk_score
    FROM public.transactions t
    LEFT JOIN public.fraud_detection_results f
        ON f.transaction_id = t.transaction_id
       AND f.detection_version = 'rules_v1.1'
),
thresholds(sort_order, threshold_label, min_score) AS (
    VALUES
        (1, 'Any rule (>0)',     0.01),
        (2, 'MEDIUM+ (>=25)',   25.00),
        (3, 'HIGH+ (>=50)',     50.00),
        (4, 'CRITICAL (>=75)',  75.00)
)
SELECT
    th.sort_order,
    th.threshold_label,
    th.min_score,
    COUNT(*) FILTER (WHERE s.risk_score >= th.min_score)                                AS flagged_total,
    COUNT(*) FILTER (WHERE s.risk_score >= th.min_score AND s.is_fraud_source)          AS tp,
    COUNT(*) FILTER (WHERE s.risk_score >= th.min_score AND NOT s.is_fraud_source)      AS fp,
    COUNT(*) FILTER (WHERE s.risk_score < th.min_score AND NOT s.is_fraud_source)       AS tn,
    COUNT(*) FILTER (WHERE s.risk_score < th.min_score AND s.is_fraud_source)           AS fn
FROM thresholds th
CROSS JOIN scored s
GROUP BY th.sort_order, th.threshold_label, th.min_score
ORDER BY th.sort_order;

-- 7. Account Behaviour, Segments, Direction Roles & Top-Account Details (Pages 4 & 5)
--    Built via session-scoped TEMP TABLE in src/analytics/build_bi_views.py
--    (no WAL bloat, zero persistent 9M-row staging table) into 4 compact
--    standalone Power BI tables:
--      - bi.account_segment_summary
--      - bi.account_freq_value_bands
--      - bi.account_direction_roles
--      - bi.account_top_detail

-- 8. Compact Rule-Triggered Transaction Detail View (Page 5 drill-through)
--    Top 25,000 highest-risk review candidates with flattened rule explanations.
DROP MATERIALIZED VIEW IF EXISTS bi.mv_flagged_tx_detail;
CREATE MATERIALIZED VIEW bi.mv_flagged_tx_detail AS
SELECT
    f.transaction_id,
    t.step,
    ((t.step - 1) / 24) + 1                     AS sim_day,
    t.type                                      AS tx_type,
    t.amount,
    t.name_orig,
    t.name_dest,
    CASE WHEN t.dest_is_merchant THEN 'MERCHANT' ELSE 'CUSTOMER' END AS dest_prefix_type,
    t.old_balance_org,
    t.new_balance_orig,
    f.detection_version,
    f.risk_score,
    f.risk_category,
    f.review_status,
    jsonb_array_length(f.triggered_rules)       AS triggered_rule_count,
    (
        SELECT STRING_AGG(r->>'rule_id', ', ' ORDER BY r->>'rule_id')
        FROM jsonb_array_elements(f.triggered_rules) r
    )                                           AS triggered_rule_ids,
    (
        SELECT STRING_AGG(r->>'reason', ' | ' ORDER BY r->>'rule_id')
        FROM jsonb_array_elements(f.triggered_rules) r
    )                                           AS rule_explanations,
    -- Source dataset label kept clearly named and separate
    t.is_fraud_source,
    t.is_flagged_fraud_source
FROM public.fraud_detection_results f
INNER JOIN public.transactions t
    ON t.transaction_id = f.transaction_id
WHERE f.detection_version = 'rules_v1.1'
  AND f.risk_category IN ('CRITICAL', 'HIGH')
ORDER BY f.risk_score DESC, t.amount DESC
LIMIT 25000;
