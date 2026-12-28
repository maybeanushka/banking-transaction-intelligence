-- ============================================================================
-- 04_account_analysis.sql
-- Banking Transaction Analytics and Fraud Intelligence System (Milestone 4)
-- Note: Derived directly from transactions because accounts table is empty (0 rows).
--       Use account terminology (no customer demographics exist in PaySim).
-- ============================================================================

-- Query Q11: Most active origin accounts (repeat senders)
-- Business question: Which origin accounts initiate the most transactions?
-- SQL techniques: CTE, GROUP BY, HAVING, INNER JOIN, conditional aggregation
-- Note: In PaySim, origin accounts rarely repeat (max observed = 3 transactions).
--       STRING_AGG(DISTINCT ...) is computed only on the top 20 accounts to avoid
--       allocating per-group sort state across all 6.35M mostly single-row origins.
WITH top_repeat_origins AS (
    SELECT
        name_orig,
        COUNT(*)                                    AS tx_count,
        ROUND(SUM(amount), 2)                       AS total_sent,
        ROUND(AVG(amount), 2)                       AS avg_sent,
        MIN(step)                                   AS first_step,
        MAX(step)                                   AS last_step,
        COUNT(*) FILTER (WHERE is_fraud_source)     AS source_fraud_count
    FROM transactions
    GROUP BY name_orig
    HAVING COUNT(*) > 1
    ORDER BY tx_count DESC, total_sent DESC
    LIMIT 20
)
SELECT
    r.name_orig,
    r.tx_count,
    r.total_sent,
    r.avg_sent,
    r.first_step,
    r.last_step,
    STRING_AGG(DISTINCT t.type, ', ' ORDER BY t.type) AS tx_types,
    r.source_fraud_count
FROM top_repeat_origins r
INNER JOIN transactions t
    ON t.name_orig = r.name_orig
GROUP BY
    r.name_orig, r.tx_count, r.total_sent, r.avg_sent,
    r.first_step, r.last_step, r.source_fraud_count
ORDER BY r.tx_count DESC, r.total_sent DESC;


-- Query Q12: Most active destination accounts
-- Business question: Which destination accounts receive the highest number of transactions?
-- SQL techniques: GROUP BY, HAVING, conditional aggregation, ORDER BY / LIMIT
SELECT
    name_dest,
    BOOL_OR(dest_is_merchant)                   AS is_merchant,
    COUNT(*)                                    AS tx_count,
    ROUND(SUM(amount), 2)                       AS total_received,
    ROUND(AVG(amount), 2)                       AS avg_received,
    MIN(step)                                   AS first_step,
    MAX(step)                                   AS last_step,
    COUNT(*) FILTER (WHERE is_fraud_source)     AS source_fraud_count
FROM transactions
GROUP BY name_dest
HAVING COUNT(*) >= 50
ORDER BY tx_count DESC, total_received DESC
LIMIT 20;


-- Query Q13: Highest-value origin accounts
-- Business question: Which origin accounts account for the largest total outbound value?
-- SQL techniques: CTE, GROUP BY, INNER JOIN, aggregate functions, ORDER BY / LIMIT
WITH top_value_origins AS (
    SELECT
        name_orig,
        COUNT(*)                                    AS tx_count,
        ROUND(SUM(amount), 2)                       AS total_sent,
        ROUND(AVG(amount), 2)                       AS avg_sent,
        MAX(amount)                                 AS max_single_tx,
        COUNT(*) FILTER (WHERE is_fraud_source)     AS source_fraud_count
    FROM transactions
    GROUP BY name_orig
    ORDER BY total_sent DESC
    LIMIT 20
)
SELECT
    r.name_orig,
    r.tx_count,
    r.total_sent,
    r.avg_sent,
    r.max_single_tx,
    STRING_AGG(DISTINCT t.type, ', ' ORDER BY t.type) AS tx_types,
    r.source_fraud_count
FROM top_value_origins r
INNER JOIN transactions t
    ON t.name_orig = r.name_orig
GROUP BY
    r.name_orig, r.tx_count, r.total_sent, r.avg_sent,
    r.max_single_tx, r.source_fraud_count
ORDER BY r.total_sent DESC;


-- Query Q14: Highest-value destination accounts
-- Business question: Which destination accounts receive the largest cumulative value?
-- SQL techniques: GROUP BY, aggregate functions, ORDER BY / LIMIT
SELECT
    name_dest,
    BOOL_OR(dest_is_merchant)                   AS is_merchant,
    COUNT(*)                                    AS tx_count,
    ROUND(SUM(amount), 2)                       AS total_received,
    ROUND(AVG(amount), 2)                       AS avg_received,
    MAX(amount)                                 AS max_single_tx,
    COUNT(*) FILTER (WHERE is_fraud_source)     AS source_fraud_count
FROM transactions
GROUP BY name_dest
ORDER BY total_received DESC
LIMIT 20;


-- Query Q15: Accounts appearing in BOTH origin and destination roles
-- Business question: How many accounts both send and receive funds, and what is their net flow?
-- SQL techniques: Multiple CTEs, INNER JOIN, conditional aggregation
WITH orig_summary AS (
    SELECT
        name_orig                               AS account_id,
        COUNT(*)                                AS sent_tx_count,
        ROUND(SUM(amount), 2)                   AS total_sent,
        COUNT(*) FILTER (WHERE is_fraud_source) AS sent_fraud_count
    FROM transactions
    GROUP BY name_orig
),
dest_summary AS (
    SELECT
        name_dest                               AS account_id,
        COUNT(*)                                AS recv_tx_count,
        ROUND(SUM(amount), 2)                   AS total_received,
        COUNT(*) FILTER (WHERE is_fraud_source) AS recv_fraud_count
    FROM transactions
    GROUP BY name_dest
)
SELECT
    COUNT(*)                                                    AS dual_role_account_count,
    SUM(o.sent_tx_count)                                        AS total_sent_tx,
    SUM(d.recv_tx_count)                                        AS total_recv_tx,
    ROUND(SUM(o.total_sent), 2)                                 AS combined_sent_value,
    ROUND(SUM(d.total_received), 2)                             AS combined_received_value,
    ROUND(SUM(d.total_received - o.total_sent), 2)              AS net_inflow_across_pool,
    COUNT(*) FILTER (WHERE o.sent_fraud_count > 0)              AS accounts_with_sent_fraud,
    COUNT(*) FILTER (WHERE d.recv_fraud_count > 0)              AS accounts_with_recv_fraud
FROM orig_summary o
INNER JOIN dest_summary d
    ON o.account_id = d.account_id;


-- Query Q16: Value concentration among top destination accounts (Top 0.1%, 1%, 5%, 10%)
-- Business question: How heavily is inbound transaction value concentrated among top destination accounts?
-- SQL techniques: CTEs, PERCENT_RANK() / NTILE window ranking, conditional aggregation
WITH dest_totals AS (
    SELECT
        name_dest,
        COUNT(*)      AS tx_count,
        SUM(amount)   AS total_received
    FROM transactions
    GROUP BY name_dest
),
ranked_dest AS (
    SELECT
        name_dest,
        tx_count,
        total_received,
        ROW_NUMBER() OVER (ORDER BY total_received DESC) AS rn,
        COUNT(*) OVER ()                                 AS total_accounts,
        SUM(total_received) OVER ()                      AS grand_total_value,
        SUM(tx_count) OVER ()                            AS grand_total_tx
    FROM dest_totals
)
SELECT
    tier.label                                                                              AS destination_tier,
    COUNT(*)                                                                                AS accounts_in_tier,
    ROUND(SUM(r.total_received), 2)                                                         AS tier_value,
    ROUND(100.0 * SUM(r.total_received) / MAX(r.grand_total_value), 2)                      AS share_of_total_value_pct,
    SUM(r.tx_count)                                                                         AS tier_tx_count,
    ROUND(100.0 * SUM(r.tx_count) / MAX(r.grand_total_tx), 2)                               AS share_of_total_tx_pct
FROM ranked_dest r
CROSS JOIN (
    VALUES
        (1, 'Top 0.1%', 0.001),
        (2, 'Top 1%',   0.010),
        (3, 'Top 5%',   0.050),
        (4, 'Top 10%',  0.100),
        (5, 'All 100%', 1.000)
) AS tier(sort_order, label, pct_cutoff)
WHERE r.rn <= CEIL(r.total_accounts * tier.pct_cutoff)
GROUP BY tier.sort_order, tier.label
ORDER BY tier.sort_order;
