-- ============================================================================
-- 05_fraud_label_analysis.sql
-- Banking Transaction Analytics and Fraud Intelligence System (Milestone 4)
-- IMPORTANT: is_fraud_source and is_flagged_fraud_source are ORIGINAL SOURCE
--            DATASET LABELS, NOT project-generated fraud detection outputs.
-- ============================================================================

-- Query Q17: Source-labelled fraud and source-flagged counts, shares, and value
-- Business question: What is the overall prevalence and monetary value of source-labelled fraud?
-- SQL techniques: Aggregate functions, FILTER clause, ratio calculations
SELECT
    COUNT(*)                                                                        AS total_transactions,
    COUNT(*) FILTER (WHERE is_fraud_source)                                         AS is_fraud_source_count,
    ROUND(100.0 * COUNT(*) FILTER (WHERE is_fraud_source) / COUNT(*), 4)            AS is_fraud_source_pct,
    ROUND(SUM(amount) FILTER (WHERE is_fraud_source), 2)                            AS is_fraud_source_value,
    ROUND(100.0 * SUM(amount) FILTER (WHERE is_fraud_source) / SUM(amount), 4)      AS is_fraud_value_share_pct,
    COUNT(*) FILTER (WHERE is_flagged_fraud_source)                                 AS is_flagged_source_count,
    ROUND(100.0 * COUNT(*) FILTER (WHERE is_flagged_fraud_source) / COUNT(*), 6)    AS is_flagged_source_pct,
    ROUND(SUM(amount) FILTER (WHERE is_flagged_fraud_source), 2)                    AS is_flagged_source_value
FROM transactions;


-- Query Q18: Fraud rate by transaction type & comparison vs is_flagged_fraud_source
-- Business question: Which transaction types carry source-labelled fraud, and how does
--                    the dataset's built-in flag compare against is_fraud_source?
-- SQL techniques: GROUP BY, conditional aggregation, CASE WHEN matrix (2nd statement)
SELECT
    type,
    COUNT(*)                                                                        AS total_tx,
    COUNT(*) FILTER (WHERE is_fraud_source)                                         AS fraud_count,
    ROUND(100.0 * COUNT(*) FILTER (WHERE is_fraud_source) / COUNT(*), 4)            AS fraud_rate_pct,
    ROUND(100.0 * COUNT(*) FILTER (WHERE is_fraud_source)
          / NULLIF(SUM(COUNT(*) FILTER (WHERE is_fraud_source)) OVER (), 0), 2)     AS share_of_all_fraud_pct,
    COUNT(*) FILTER (WHERE is_flagged_fraud_source)                                 AS flagged_count,
    ROUND(COALESCE(SUM(amount) FILTER (WHERE is_fraud_source), 0), 2)               AS fraud_total_value
FROM transactions
GROUP BY type
ORDER BY fraud_count DESC, type;

-- Comparison matrix: is_fraud_source vs is_flagged_fraud_source
SELECT
    is_fraud_source,
    is_flagged_fraud_source,
    COUNT(*)                                            AS tx_count,
    ROUND(100.0 * COUNT(*) / SUM(COUNT(*)) OVER (), 6)  AS pct_of_all_tx,
    ROUND(MIN(amount), 2)                               AS min_amount,
    ROUND(AVG(amount), 2)                               AS avg_amount,
    ROUND(MAX(amount), 2)                               AS max_amount
FROM transactions
GROUP BY is_fraud_source, is_flagged_fraud_source
ORDER BY is_fraud_source, is_flagged_fraud_source;


-- Query Q19: Amount statistics & balance-drain patterns (source fraud vs non-fraud)
-- Business question: How do transaction amounts and balance movements differ between
--                    source-labelled fraud and non-fraud within TRANSFER & CASH_OUT?
-- SQL techniques: GROUP BY, PERCENTILE_CONT, WHERE filter, CASE WHEN pattern flags
SELECT
    type,
    is_fraud_source,
    COUNT(*)                                                                        AS tx_count,
    ROUND(MIN(amount)::numeric, 2)                                                  AS min_amount,
    ROUND((PERCENTILE_CONT(0.25) WITHIN GROUP (ORDER BY amount))::numeric, 2)       AS p25_amount,
    ROUND((PERCENTILE_CONT(0.50) WITHIN GROUP (ORDER BY amount))::numeric, 2)       AS median_amount,
    ROUND(AVG(amount)::numeric, 2)                                                  AS mean_amount,
    ROUND((PERCENTILE_CONT(0.75) WITHIN GROUP (ORDER BY amount))::numeric, 2)       AS p75_amount,
    ROUND((PERCENTILE_CONT(0.95) WITHIN GROUP (ORDER BY amount))::numeric, 2)       AS p95_amount,
    ROUND(MAX(amount)::numeric, 2)                                                  AS max_amount,
    ROUND(100.0 * COUNT(*) FILTER (
        WHERE old_balance_org = amount AND new_balance_orig = 0 AND amount > 0
    ) / COUNT(*), 2)                                                                AS exact_origin_drain_pct,
    ROUND(100.0 * COUNT(*) FILTER (
        WHERE old_balance_dest = 0 AND new_balance_dest = 0 AND amount > 0
    ) / COUNT(*), 2)                                                                AS dest_both_zero_pct
FROM transactions
WHERE type IN ('TRANSFER', 'CASH_OUT')
GROUP BY type, is_fraud_source
ORDER BY type, is_fraud_source;


-- Query Q20: Peak fraud steps & small-sample rate caveat across simulation steps
-- Business question: Which simulation steps record the highest source-labelled fraud
--                    counts, and where do small denominators inflate fraud rates?
-- SQL techniques: GROUP BY, HAVING, CASE WHEN sample-size warning
WITH step_fraud AS (
    SELECT
        step,
        COUNT(*)                                                                    AS total_tx,
        COUNT(*) FILTER (WHERE is_fraud_source)                                     AS fraud_count,
        ROUND(100.0 * COUNT(*) FILTER (WHERE is_fraud_source) / COUNT(*), 2)        AS fraud_rate_pct,
        ROUND(COALESCE(SUM(amount) FILTER (WHERE is_fraud_source), 0), 2)           AS fraud_value
    FROM transactions
    GROUP BY step
    HAVING COUNT(*) FILTER (WHERE is_fraud_source) > 0
)
SELECT
    step,
    ((step - 1) / 24) + 1                                                           AS sim_day,
    total_tx,
    fraud_count,
    fraud_rate_pct,
    fraud_value,
    CASE WHEN total_tx < 100 THEN 'SMALL_SAMPLE (<100 tx)' ELSE 'NORMAL' END        AS sample_note
FROM step_fraud
ORDER BY fraud_count DESC, fraud_rate_pct DESC
LIMIT 20;
