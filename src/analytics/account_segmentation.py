"""Explainable, multi-label rule-based account behavioural segmentation.

Important:
- Segments describe OBSERVED transaction behaviour only—not customer identities,
  demographics, intentions, or fraud risk levels.
- Thresholds are grounded in actual verified PostgreSQL CUSTOMER percentiles
  (see docs/account_behaviour_segmentation.md).
- An account may belong to multiple segments simultaneously.
- Source fraud labels and rule-based fraud outputs are NEVER used as inputs.
"""

from __future__ import annotations

from dataclasses import dataclass

from src.analytics.account_behaviour import AccountMetrics

SEG_HIGH_VALUE = "HIGH_VALUE"
SEG_HIGH_FREQUENCY = "HIGH_FREQUENCY"
SEG_LOW_ACTIVITY = "LOW_ACTIVITY"
SEG_CONCENTRATED_COUNTERPARTY = "CONCENTRATED_COUNTERPARTY"
SEG_PREDOMINANTLY_INBOUND = "PREDOMINANTLY_INBOUND"
SEG_PREDOMINANTLY_OUTBOUND = "PREDOMINANTLY_OUTBOUND"
SEG_DIVERSE_TX_PATTERN = "DIVERSE_TX_PATTERN"
SEG_ZERO_ACTIVITY = "ZERO_ACTIVITY"


@dataclass(frozen=True)
class SegmentationThresholds:
    """Dataset-grounded thresholds derived from CUSTOMER account percentiles.

    Verified against PostgreSQL (6,923,499 CUSTOMER accounts):
      - p99(amt_total) = 4,811,121.61 -> rounded cleanly to 4,800,000.00
      - p99(tx_total)  = 16.0
      - single-tx      = 93.24% of CUSTOMER, 99.95% of MERCHANT
    """

    high_value_total_amt: float = 4_800_000.00
    high_frequency_tx_count: int = 16
    low_activity_max_tx_count: int = 1
    concentrated_min_tx_count: int = 2
    concentrated_top_cp_share: float = 0.80
    direction_dominant_ratio: float = 0.80
    diverse_min_distinct_types: int = 2


def assign_segments(
    metrics: AccountMetrics,
    thresholds: SegmentationThresholds | None = None,
) -> list[str]:
    """Assign zero or more behavioural segment labels to an account."""
    cfg = thresholds or SegmentationThresholds()

    if metrics.tx_total <= 0:
        return [SEG_ZERO_ACTIVITY]

    segments: list[str] = []

    if metrics.amt_total >= cfg.high_value_total_amt:
        segments.append(SEG_HIGH_VALUE)

    if metrics.tx_total >= cfg.high_frequency_tx_count:
        segments.append(SEG_HIGH_FREQUENCY)

    if metrics.tx_total <= cfg.low_activity_max_tx_count:
        segments.append(SEG_LOW_ACTIVITY)

    # Requires repeat activity and valid counterparty observations
    is_concentrated = False
    if metrics.tx_total >= cfg.concentrated_min_tx_count and metrics.distinct_counterparties > 0:
        if metrics.distinct_counterparties == 1:
            is_concentrated = True
        elif (
            metrics.top_counterparty_share is not None
            and metrics.top_counterparty_share >= cfg.concentrated_top_cp_share
        ):
            is_concentrated = True
        elif (
            metrics.counterparty_tx_ratio is not None
            and metrics.counterparty_tx_ratio >= 2.0
        ):
            is_concentrated = True
    if is_concentrated:
        segments.append(SEG_CONCENTRATED_COUNTERPARTY)

    if (
        metrics.inbound_tx_ratio is not None
        and metrics.inbound_tx_ratio >= cfg.direction_dominant_ratio
    ):
        segments.append(SEG_PREDOMINANTLY_INBOUND)

    if (
        metrics.outbound_tx_ratio is not None
        and metrics.outbound_tx_ratio >= cfg.direction_dominant_ratio
    ):
        segments.append(SEG_PREDOMINANTLY_OUTBOUND)

    if metrics.distinct_types >= cfg.diverse_min_distinct_types:
        segments.append(SEG_DIVERSE_TX_PATTERN)

    return sorted(segments)
