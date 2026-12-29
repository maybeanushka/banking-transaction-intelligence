"""Unit tests for account behaviour metrics and multi-label segmentation."""

from __future__ import annotations

import pytest

from src.analytics.account_behaviour import (
    compute_account_metrics,
    infer_account_prefix_type,
    safe_ratio,
)
from src.analytics.account_segmentation import (
    SEG_CONCENTRATED_COUNTERPARTY,
    SEG_DIVERSE_TX_PATTERN,
    SEG_HIGH_FREQUENCY,
    SEG_HIGH_VALUE,
    SEG_LOW_ACTIVITY,
    SEG_PREDOMINANTLY_INBOUND,
    SEG_PREDOMINANTLY_OUTBOUND,
    SEG_ZERO_ACTIVITY,
    SegmentationThresholds,
    assign_segments,
)


def _tx(orig: str | None, dest: str | None, amount: float, tx_type: str = "TRANSFER", step: int = 1) -> dict:
    return {
        "name_orig": orig,
        "name_dest": dest,
        "amount": amount,
        "type": tx_type,
        "step": step,
    }


def test_safe_ratio_and_prefix_inference():
    assert safe_ratio(10, 4) == 2.5
    assert safe_ratio(10, 0) is None
    assert safe_ratio(0, -1) is None
    assert infer_account_prefix_type("C123") == "CUSTOMER"
    assert infer_account_prefix_type("M999") == "MERCHANT"
    assert infer_account_prefix_type("X1") == "UNKNOWN"
    assert infer_account_prefix_type(None) == "UNKNOWN"
    assert infer_account_prefix_type("   ") == "UNKNOWN"


def test_missing_and_zero_activity_accounts():
    missing = compute_account_metrics(None, [_tx("C1", "C2", 100.0)])
    assert missing.account_id == ""
    assert missing.account_prefix_type == "UNKNOWN"
    assert missing.tx_total == 0
    assert missing.avg_amount is None
    assert missing.inbound_tx_ratio is None
    assert assign_segments(missing) == [SEG_ZERO_ACTIVITY]

    zero = compute_account_metrics("C_IDLE", [])
    assert zero.account_id == "C_IDLE"
    assert zero.account_prefix_type == "CUSTOMER"
    assert zero.tx_total == 0
    assert zero.median_amount is None
    assert zero.top_counterparty_share is None
    assert assign_segments(zero) == [SEG_ZERO_ACTIVITY]


def test_forbidden_source_labels_and_monitoring_fields_rejected():
    for bad_key in ("is_fraud_source", "is_flagged_fraud_source", "isFraud", "isFlaggedFraud", "risk_score", "risk_category"):
        tx = _tx("C1", "C2", 50.0)
        tx[bad_key] = True
        with pytest.raises(ValueError, match="Forbidden label"):
            compute_account_metrics("C1", [tx])


def test_outbound_only_and_inbound_only_accounts():
    out_m = compute_account_metrics("C_OUT", [_tx("C_OUT", "M_1", 250.0, "PAYMENT", step=5)])
    assert out_m.tx_sent == 1
    assert out_m.tx_recv == 0
    assert out_m.outbound_tx_ratio == 1.0
    assert out_m.inbound_tx_ratio == 0.0
    assert out_m.avg_amount == 250.0
    assert out_m.median_amount == 250.0
    assert out_m.max_amount == 250.0
    assert assign_segments(out_m) == sorted([SEG_LOW_ACTIVITY, SEG_PREDOMINANTLY_OUTBOUND])

    in_m = compute_account_metrics("M_DEST", [_tx("C_1", "M_DEST", 0.0, "PAYMENT", step=2)])
    assert in_m.account_prefix_type == "MERCHANT"
    assert in_m.tx_sent == 0
    assert in_m.tx_recv == 1
    assert in_m.inbound_tx_ratio == 1.0
    # Zero-amount tx keeps amt_ratio safely None (no division by zero!)
    assert in_m.inbound_amt_ratio is None
    assert in_m.outbound_amt_ratio is None
    assert assign_segments(in_m) == sorted([SEG_LOW_ACTIVITY, SEG_PREDOMINANTLY_INBOUND])


def test_duplicate_and_missing_counterparties_and_concentration():
    txs = [
        _tx("C_SAME", "C_HUB", 100.0, "TRANSFER", step=1),
        _tx("C_SAME", "C_HUB", 200.0, "CASH_OUT", step=1),
        _tx("C_SAME", "C_HUB", 300.0, "TRANSFER", step=2),
        _tx(None, "C_HUB", 400.0, "CASH_IN", step=2),  # missing counterparty
    ]
    m = compute_account_metrics("C_HUB", txs)
    assert m.tx_total == 4
    assert m.tx_recv == 4
    assert m.distinct_counterparties == 1
    assert m.missing_counterparty_events == 1
    assert m.top_counterparty_share == 1.0
    assert m.counterparty_tx_ratio == 4.0
    assert m.active_steps == 2
    assert m.max_tx_in_single_step == 2
    assert m.step_concentration_ratio == 0.5
    assert m.avg_amount == 250.0
    assert m.median_amount == 250.0
    assert m.max_amount == 400.0
    assert m.distinct_types == 3
    assert m.type_counts == {"CASH_IN": 1, "CASH_OUT": 1, "TRANSFER": 2}

    segs = assign_segments(m)
    assert SEG_CONCENTRATED_COUNTERPARTY in segs
    assert SEG_PREDOMINANTLY_INBOUND in segs
    assert SEG_DIVERSE_TX_PATTERN in segs
    assert SEG_LOW_ACTIVITY not in segs


def test_threshold_boundaries_multi_label_assignment():
    cfg = SegmentationThresholds(
        high_value_total_amt=4_800_000.0,
        high_frequency_tx_count=16,
        low_activity_max_tx_count=1,
        concentrated_min_tx_count=2,
        direction_dominant_ratio=0.80,
        diverse_min_distinct_types=2,
    )
    # Build an account right below HIGH_VALUE (4,799,999.99) and HIGH_FREQUENCY (15 tx)
    below_txs = [_tx(f"C_O{i}", "C_EDGE", 300_000.0, "TRANSFER", step=i) for i in range(14)]
    below_txs.append(_tx("C_O14", "C_EDGE", 599_999.99, "TRANSFER", step=15))
    m_below = compute_account_metrics("C_EDGE", below_txs)
    assert m_below.tx_total == 15
    assert m_below.amt_total == 4_799_999.99
    segs_below = assign_segments(m_below, cfg)
    assert SEG_HIGH_VALUE not in segs_below
    assert SEG_HIGH_FREQUENCY not in segs_below
    assert SEG_DIVERSE_TX_PATTERN not in segs_below

    # Adding 0.01 as 16th tx (different type) crosses ALL THREE thresholds simultaneously
    at_txs = below_txs + [_tx("C_O15", "C_EDGE", 0.01, "CASH_OUT", step=16)]
    m_at = compute_account_metrics("C_EDGE", at_txs)
    assert m_at.tx_total == 16
    assert m_at.amt_total == 4_800_000.00
    segs_at = assign_segments(m_at, cfg)
    assert SEG_HIGH_VALUE in segs_at
    assert SEG_HIGH_FREQUENCY in segs_at
    assert SEG_DIVERSE_TX_PATTERN in segs_at
    assert SEG_PREDOMINANTLY_INBOUND in segs_at
