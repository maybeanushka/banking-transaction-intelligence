"""Reusable, pure account-level behavioural metric calculations.

Zero dependency on source fraud labels (is_fraud_source / is_flagged_fraud_source)
or project fraud detection outputs (rules_v1.1). All ratios handle zero-activity,
missing-counterparty, and single-direction edge cases cleanly.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import asdict, dataclass
from statistics import median
from typing import Any, Iterable, Mapping

FORBIDDEN_LABEL_FIELDS = frozenset(
    {
        "is_fraud_source",
        "is_flagged_fraud_source",
        "isFraud",
        "isFlaggedFraud",
        "risk_score",
        "risk_category",
        "triggered_rules",
    }
)


def assert_no_forbidden_fields(record: Mapping[str, Any]) -> None:
    """Reject records that mix source fraud labels or monitoring outputs into behaviour metrics."""
    leaked = FORBIDDEN_LABEL_FIELDS.intersection(record.keys())
    if leaked:
        raise ValueError(
            "Forbidden label/monitoring field(s) passed to account behaviour logic: "
            + ", ".join(sorted(leaked))
        )


def infer_account_prefix_type(account_id: str | None) -> str:
    """Infer PaySim account prefix type ('CUSTOMER', 'MERCHANT', or 'UNKNOWN')."""
    if not account_id or not str(account_id).strip():
        return "UNKNOWN"
    prefix = str(account_id).strip()[0].upper()
    if prefix == "M":
        return "MERCHANT"
    if prefix == "C":
        return "CUSTOMER"
    return "UNKNOWN"


def safe_ratio(numerator: float, denominator: float) -> float | None:
    """Return numerator / denominator, or None when denominator <= 0."""
    if denominator <= 0:
        return None
    return float(numerator) / float(denominator)


@dataclass(frozen=True)
class AccountMetrics:
    """Pure observed transaction behaviour summary for a single account."""

    account_id: str
    account_prefix_type: str
    tx_sent: int
    tx_recv: int
    tx_total: int
    amt_sent: float
    amt_recv: float
    amt_total: float
    avg_amount: float | None
    median_amount: float | None
    max_amount: float | None
    type_counts: dict[str, int]
    distinct_types: int
    distinct_counterparties: int
    distinct_out_counterparties: int
    distinct_in_counterparties: int
    missing_counterparty_events: int
    top_counterparty_share: float | None
    counterparty_tx_ratio: float | None
    active_steps: int
    max_tx_in_single_step: int
    step_concentration_ratio: float | None
    inbound_tx_ratio: float | None
    outbound_tx_ratio: float | None
    inbound_amt_ratio: float | None
    outbound_amt_ratio: float | None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def compute_account_metrics(
    account_id: str | None,
    transactions: Iterable[Mapping[str, Any]] | None,
) -> AccountMetrics:
    """Compute account-level behavioural metrics from raw transaction dicts.

    Accepts dicts containing:
      - ``name_orig``, ``name_dest``, ``amount``, ``type``, ``step``
    Handles:
      - Missing / empty ``account_id`` (returns zero-activity UNKNOWN profile)
      - Zero-activity accounts (``transactions`` empty or None)
      - Inbound-only and outbound-only accounts
      - Duplicate or missing counterparties (null/blank counterparties excluded
        from distinct counts and tracked via ``missing_counterparty_events``)
      - Safe division-by-zero ratios (returns ``None`` when undefined)
    """
    if account_id is None or not str(account_id).strip():
        return AccountMetrics(
            account_id="",
            account_prefix_type="UNKNOWN",
            tx_sent=0,
            tx_recv=0,
            tx_total=0,
            amt_sent=0.0,
            amt_recv=0.0,
            amt_total=0.0,
            avg_amount=None,
            median_amount=None,
            max_amount=None,
            type_counts={},
            distinct_types=0,
            distinct_counterparties=0,
            distinct_out_counterparties=0,
            distinct_in_counterparties=0,
            missing_counterparty_events=0,
            top_counterparty_share=None,
            counterparty_tx_ratio=None,
            active_steps=0,
            max_tx_in_single_step=0,
            step_concentration_ratio=None,
            inbound_tx_ratio=None,
            outbound_tx_ratio=None,
            inbound_amt_ratio=None,
            outbound_amt_ratio=None,
        )

    acct = str(account_id).strip()
    prefix_type = infer_account_prefix_type(acct)

    tx_sent = 0
    tx_recv = 0
    amt_sent = 0.0
    amt_recv = 0.0
    amounts: list[float] = []
    type_counter: Counter[str] = Counter()
    cp_counter: Counter[str] = Counter()
    out_cps: set[str] = set()
    in_cps: set[str] = set()
    missing_cps = 0
    step_counter: Counter[int] = Counter()

    for tx in transactions or []:
        assert_no_forbidden_fields(tx)
        orig = str(tx["name_orig"]).strip() if tx.get("name_orig") is not None else ""
        dest = str(tx["name_dest"]).strip() if tx.get("name_dest") is not None else ""
        is_out = orig == acct
        is_in = dest == acct
        if not is_out and not is_in:
            continue

        amt = float(tx["amount"])
        if amt < 0:
            raise ValueError(f"Negative transaction amount encountered: {amt}")
        tx_type = str(tx["type"]).strip()
        step = int(tx["step"])

        # Handle self-transfer carefully if ever present in external test fixtures
        if is_out:
            tx_sent += 1
            amt_sent += amt
            amounts.append(amt)
            type_counter[tx_type] += 1
            step_counter[step] += 1
            if dest:
                out_cps.add(dest)
                cp_counter[dest] += 1
            else:
                missing_cps += 1

        if is_in:
            tx_recv += 1
            amt_recv += amt
            amounts.append(amt)
            type_counter[tx_type] += 1
            step_counter[step] += 1
            if orig:
                in_cps.add(orig)
                cp_counter[orig] += 1
            else:
                missing_cps += 1

    tx_total = tx_sent + tx_recv
    amt_total = round(amt_sent + amt_recv, 2)
    amt_sent = round(amt_sent, 2)
    amt_recv = round(amt_recv, 2)

    distinct_cps = len(out_cps | in_cps)
    valid_cp_events = sum(cp_counter.values())
    top_cp_share = (
        round(cp_counter.most_common(1)[0][1] / valid_cp_events, 6)
        if valid_cp_events > 0
        else None
    )
    cp_tx_ratio = safe_ratio(tx_total, distinct_cps)

    active_steps = len(step_counter)
    max_step_tx = step_counter.most_common(1)[0][1] if active_steps > 0 else 0

    return AccountMetrics(
        account_id=acct,
        account_prefix_type=prefix_type,
        tx_sent=tx_sent,
        tx_recv=tx_recv,
        tx_total=tx_total,
        amt_sent=amt_sent,
        amt_recv=amt_recv,
        amt_total=amt_total,
        avg_amount=round(amt_total / tx_total, 2) if tx_total > 0 else None,
        median_amount=round(float(median(amounts)), 2) if amounts else None,
        max_amount=round(max(amounts), 2) if amounts else None,
        type_counts=dict(sorted(type_counter.items())),
        distinct_types=len(type_counter),
        distinct_counterparties=distinct_cps,
        distinct_out_counterparties=len(out_cps),
        distinct_in_counterparties=len(in_cps),
        missing_counterparty_events=missing_cps,
        top_counterparty_share=top_cp_share,
        counterparty_tx_ratio=round(cp_tx_ratio, 4) if cp_tx_ratio is not None else None,
        active_steps=active_steps,
        max_tx_in_single_step=max_step_tx,
        step_concentration_ratio=(
            round(max_step_tx / tx_total, 6) if tx_total > 0 else None
        ),
        inbound_tx_ratio=round(tx_recv / tx_total, 6) if tx_total > 0 else None,
        outbound_tx_ratio=round(tx_sent / tx_total, 6) if tx_total > 0 else None,
        inbound_amt_ratio=(
            round(amt_recv / amt_total, 6) if amt_total > 0 else None
        ),
        outbound_amt_ratio=(
            round(amt_sent / amt_total, 6) if amt_total > 0 else None
        ),
    )
