-- ============================================================================
-- 01_transaction_overview.sql
-- Banking Transaction Analytics and Fraud Intelligence System (Milestone 4)
-- Caveat: PaySim is synthetic; steps are 1-hour simulation units, not real dates.
-- ============================================================================

-- Query Q01: Total transaction count, total value, averages, and core coverage
-- Business question: What is the overall scale, value, and coverage of the dataset?
-- SQL techniques: Aggregate functions, FILTER clause, COUNT(DISTINCT)
SELECT
    COUNT(*)                                                AS total_transactions,
    ROUND(SUM(amount), 2)                                   AS total_value,
    ROUND(AVG(amount), 2)                                   AS avg_amount,
    MIN(amount)                                             AS min_amount,
    MAX(amount)                                             AS max_amount,
    MIN(step)                                               AS min_step,
    MAX(step)                                               AS max_step,
    COUNT(DISTINCT step)                                    AS unique_steps,
    COUNT(*) FILTER (WHERE is_zero_amount)                  AS zero_amount_tx,
    COUNT(*) FILTER (WHERE dest_is_merchant)                AS merchant_dest_tx,
    ROUND(100.0 * COUNT(*) FILTER (WHERE dest_is_merchant)
          / COUNT(*), 2)                                    AS merchant_dest_pct
FROM transactions;


-- Query Q02: Exact median and percentile distribution of transaction amounts
-- Business question: What does a typical transaction look like vs extreme outliers?
-- SQL techniques: Ordered-set aggregates (PERCENTILE_CONT), aggregate statistics
SELECT
    ROUND(MIN(amount)::numeric, 2)                                                AS min_amount,
    ROUND((PERCENTILE_CONT(0.01) WITHIN GROUP (ORDER BY amount))::numeric, 2)     AS p01_amount,
    ROUND((PERCENTILE_CONT(0.05) WITHIN GROUP (ORDER BY amount))::numeric, 2)     AS p05_amount,
    ROUND((PERCENTILE_CONT(0.25) WITHIN GROUP (ORDER BY amount))::numeric, 2)     AS p25_amount,
    ROUND((PERCENTILE_CONT(0.50) WITHIN GROUP (ORDER BY amount))::numeric, 2)     AS median_amount,
    ROUND(AVG(amount)::numeric, 2)                                                AS mean_amount,
    ROUND((PERCENTILE_CONT(0.75) WITHIN GROUP (ORDER BY amount))::numeric, 2)     AS p75_amount,
    ROUND((PERCENTILE_CONT(0.90) WITHIN GROUP (ORDER BY amount))::numeric, 2)     AS p90_amount,
    ROUND((PERCENTILE_CONT(0.95) WITHIN GROUP (ORDER BY amount))::numeric, 2)     AS p95_amount,
    ROUND((PERCENTILE_CONT(0.99) WITHIN GROUP (ORDER BY amount))::numeric, 2)     AS p99_amount,
    ROUND((PERCENTILE_CONT(0.999) WITHIN GROUP (ORDER BY amount))::numeric, 2)    AS p999_amount,
    ROUND(MAX(amount)::numeric, 2)                                                AS max_amount,
    ROUND(STDDEV_SAMP(amount)::numeric, 2)                                        AS stddev_amount
FROM transactions;


-- Query Q03: Top 20 highest-value transactions
-- Business question: Which individual transactions carry the largest monetary exposure?
-- SQL techniques: Window function (ROW_NUMBER), CASE WHEN, ORDER BY / LIMIT
-- Note: is_fraud_source is a source dataset label, NOT a project-generated detection flag.
SELECT
    ROW_NUMBER() OVER (ORDER BY amount DESC, step ASC, transaction_id ASC) AS value_rank,
    transaction_id,
    step,
    type,
    amount,
    name_orig,
    name_dest,
    old_balance_org,
    new_balance_orig,
    CASE WHEN dest_is_merchant THEN 'MERCHANT' ELSE 'CUSTOMER' END AS dest_entity_type,
    is_fraud_source,
    is_flagged_fraud_source
FROM transactions
ORDER BY amount DESC, step ASC, transaction_id ASC
LIMIT 20;


-- Query Q04: Transaction volume and value distribution by amount band
-- Business question: How are transactions distributed across value tiers?
-- SQL techniques: CTE, CASE WHEN bucketing, GROUP BY, SUM OVER ()
WITH banded AS (
    SELECT
        CASE
            WHEN amount = 0                  THEN '0. Zero (0.00)'
            WHEN amount < 1000               THEN '1. Micro (< 1K)'
            WHEN amount < 10000              THEN '2. Small (1K - 10K)'
            WHEN amount < 100000             THEN '3. Medium (10K - 100K)'
            WHEN amount < 500000             THEN '4. Large (100K - 500K)'
            WHEN amount < 1000000            THEN '5. Very Large (500K - 1M)'
            WHEN amount < 10000000           THEN '6. High-Value (1M - 10M)'
            ELSE                                  '7. Extreme (>= 10M)'
        END AS amount_band,
        amount,
        is_fraud_source
    FROM transactions
)
SELECT
    amount_band,
    COUNT(*)                                                                AS tx_count,
    ROUND(100.0 * COUNT(*) / SUM(COUNT(*)) OVER (), 4)                      AS volume_pct,
    ROUND(SUM(amount), 2)                                                   AS total_value,
    ROUND(100.0 * SUM(amount) / SUM(SUM(amount)) OVER (), 4)                AS value_pct,
    COUNT(*) FILTER (WHERE is_fraud_source)                                 AS source_fraud_count,
    ROUND(100.0 * COUNT(*) FILTER (WHERE is_fraud_source) / COUNT(*), 4)    AS source_fraud_rate_pct
FROM banded
GROUP BY amount_band
ORDER BY amount_band;


-- Query Q05: Zero-amount and balance-consistency audit summary by destination type
-- Business question: How often do balances reconcile arithmetically across customer vs merchant flows?
-- SQL techniques: CTE, CASE WHEN, GROUP BY, conditional aggregation
-- Note: Merchant destination balances are always 0 in PaySim by design (not data corruption).
WITH balance_checks AS (
    SELECT
        type,
        dest_is_merchant,
        is_zero_amount,
        CASE
            WHEN type = 'CASH_IN'
                THEN ABS((old_balance_org + amount) - new_balance_orig) > 0.01
            ELSE
                ABS((old_balance_org - amount) - new_balance_orig) > 0.01
        END AS orig_balance_mismatch,
        CASE
            WHEN type = 'CASH_IN'
                THEN ABS((old_balance_dest - amount) - new_balance_dest) > 0.01
            ELSE
                ABS((old_balance_dest + amount) - new_balance_dest) > 0.01
        END AS dest_balance_mismatch,
        (old_balance_dest = 0 AND new_balance_dest = 0) AS dest_both_zero
    FROM transactions
)
SELECT
    type,
    dest_is_merchant,
    COUNT(*)                                                                            AS tx_count,
    COUNT(*) FILTER (WHERE is_zero_amount)                                              AS zero_amount_count,
    ROUND(100.0 * COUNT(*) FILTER (WHERE orig_balance_mismatch) / COUNT(*), 2)          AS orig_mismatch_pct,
    ROUND(100.0 * COUNT(*) FILTER (WHERE dest_balance_mismatch) / COUNT(*), 2)          AS dest_mismatch_pct,
    ROUND(100.0 * COUNT(*) FILTER (WHERE dest_both_zero) / COUNT(*), 2)                 AS dest_both_zero_pct
FROM balance_checks
GROUP BY type, dest_is_merchant
ORDER BY type, dest_is_merchant;
