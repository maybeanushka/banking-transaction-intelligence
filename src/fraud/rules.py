"""Explainable, leak-free rule-based fraud monitoring rules.

Design principles:
- Strictly NEVER reads source labels (is_fraud_source / is_flagged_fraud_source).
- Uses only transaction attributes and *prior* causal account history available
  at the moment the transaction is evaluated (zero future-data leakage).
- Treats every triggered rule as a review candidate signal, not proof of fraud.
- Preserves individual rule outcomes with threshold/comparison details and
  human-readable explanations.
"""

from __future__ import annotations

from collections import deque
from dataclasses import asdict, dataclass
from typing import Any, Mapping

SEVERITY_LOW = "LOW"
SEVERITY_MEDIUM = "MEDIUM"
SEVERITY_HIGH = "HIGH"

ALLOWED_INPUT_FIELDS = (
    "transaction_id",
    "step",
    "type",
    "amount",
    "name_orig",
    "old_balance_org",
    "new_balance_orig",
    "name_dest",
    "old_balance_dest",
    "new_balance_dest",
    "is_zero_amount",
    "dest_is_merchant",
)

FORBIDDEN_LABEL_FIELDS = frozenset(
    {"is_fraud_source", "is_flagged_fraud_source", "isFraud", "isFlaggedFraud"}
)


@dataclass(frozen=True)
class RuleConfig:
    """Configurable, documented rule thresholds (project design choices)."""

    # R01: Global high-amount threshold (near PaySim p99 ~ 1.62M)
    high_amount_threshold: float = 1_000_000.0

    # R02: Type-specific large-outflow thresholds (TRANSFER median ~ 486K; CASH_OUT non-fraud p95 ~ 426K)
    transfer_large_amount: float = 500_000.0
    cashout_large_amount: float = 400_000.0

    # R03: Destination inbound velocity within causal trailing window [step - window, step]
    velocity_window_steps: int = 24
    velocity_min_tx_in_window: int = 6

    # R04: Destination amount spike relative to prior mean (requires minimum prior observations)
    history_min_prior_tx: int = 3
    history_spike_multiplier: float = 3.0

    # R05: Exact origin balance depletion tolerance on TRANSFER / CASH_OUT
    drain_tolerance: float = 0.01


@dataclass(frozen=True)
class RuleResult:
    """Outcome of evaluating a single rule against one transaction."""

    rule_id: str
    triggered: bool
    severity: str
    reason: str
    metric_value: float | int | bool | None
    threshold: float | int | str | None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class DestinationHistory:
    """Lightweight causal state per CUSTOMER destination account.

    Only tracks strictly past/current step timestamps and strictly prior
    transaction counts/sums so evaluation never peeks into future records.
    """

    def __init__(self) -> None:
        # name_dest -> deque of recent integer steps (pruned lazily)
        self._recent_steps: dict[str, deque[int]] = {}
        # name_dest -> [prior_count, prior_amount_sum]
        self._totals: dict[str, list[float]] = {}

    def get_prior_stats(self, name_dest: str) -> tuple[int, float]:
        """Return (prior_tx_count, prior_mean_amount) BEFORE current tx."""
        entry = self._totals.get(name_dest)
        if entry is None or entry[0] == 0:
            return 0, 0.0
        cnt = int(entry[0])
        return cnt, entry[1] / cnt

    def get_trailing_window_count(
        self, name_dest: str, current_step: int, window_steps: int
    ) -> int:
        """Return inbound tx count in [current_step - window_steps, current_step] INCLUDING current tx."""
        dq = self._recent_steps.get(name_dest)
        if dq is None:
            return 1
        cutoff = current_step - window_steps
        while dq and dq[0] < cutoff:
            dq.popleft()
        return len(dq) + 1

    def record(self, name_dest: str, step: int, amount: float, window_steps: int) -> None:
        """Update history AFTER the transaction has been evaluated."""
        dq = self._recent_steps.get(name_dest)
        cutoff = step - window_steps
        if dq is None:
            dq = deque()
            self._recent_steps[name_dest] = dq
        else:
            while dq and dq[0] < cutoff:
                dq.popleft()
        dq.append(step)

        entry = self._totals.get(name_dest)
        if entry is None:
            self._totals[name_dest] = [1.0, float(amount)]
        else:
            entry[0] += 1.0
            entry[1] += float(amount)


def assert_no_label_leakage(tx: Mapping[str, Any]) -> None:
    """Reject input mappings that include forbidden source fraud label fields."""
    leaked = FORBIDDEN_LABEL_FIELDS.intersection(tx.keys())
    if leaked:
        raise ValueError(
            "Forbidden source fraud label field(s) passed to rule engine: "
            + ", ".join(sorted(leaked))
        )


def rule_r01_high_amount(tx: Mapping[str, Any], cfg: RuleConfig) -> RuleResult:
    amount = float(tx["amount"])
    triggered = amount >= cfg.high_amount_threshold
    reason = (
        f"Amount {amount:,.2f} meets or exceeds global high-amount threshold "
        f"{cfg.high_amount_threshold:,.2f}."
        if triggered
        else f"Amount {amount:,.2f} is below high-amount threshold {cfg.high_amount_threshold:,.2f}."
    )
    return RuleResult(
        rule_id="R01_HIGH_AMOUNT",
        triggered=triggered,
        severity=SEVERITY_MEDIUM,
        reason=reason,
        metric_value=round(amount, 2),
        threshold=cfg.high_amount_threshold,
    )


def rule_r02_high_risk_type_amount(tx: Mapping[str, Any], cfg: RuleConfig) -> RuleResult:
    tx_type = str(tx["type"])
    amount = float(tx["amount"])

    if tx_type == "TRANSFER":
        thresh = cfg.transfer_large_amount
        triggered = amount >= thresh
        reason = (
            f"TRANSFER amount {amount:,.2f} meets or exceeds channel threshold {thresh:,.2f}."
            if triggered
            else f"TRANSFER amount {amount:,.2f} is below channel threshold {thresh:,.2f}."
        )
    elif tx_type == "CASH_OUT":
        thresh = cfg.cashout_large_amount
        triggered = amount >= thresh
        reason = (
            f"CASH_OUT amount {amount:,.2f} meets or exceeds channel threshold {thresh:,.2f}."
            if triggered
            else f"CASH_OUT amount {amount:,.2f} is below channel threshold {thresh:,.2f}."
        )
    else:
        thresh = None
        triggered = False
        reason = f"Rule applies only to TRANSFER/CASH_OUT channels (got {tx_type})."

    return RuleResult(
        rule_id="R02_HIGH_RISK_TYPE_AMOUNT",
        triggered=triggered,
        severity=SEVERITY_HIGH,
        reason=reason,
        metric_value=round(amount, 2),
        threshold=thresh,
    )


def rule_r03_dest_velocity_window(
    tx: Mapping[str, Any], history: DestinationHistory, cfg: RuleConfig
) -> RuleResult:
    if bool(tx["dest_is_merchant"]):
        return RuleResult(
            rule_id="R03_DEST_VELOCITY_WINDOW",
            triggered=False,
            severity=SEVERITY_MEDIUM,
            reason="Skipped for merchant destination (M-prefixed account).",
            metric_value=None,
            threshold=cfg.velocity_min_tx_in_window,
        )

    count_in_window = history.get_trailing_window_count(
        str(tx["name_dest"]), int(tx["step"]), cfg.velocity_window_steps
    )
    triggered = count_in_window >= cfg.velocity_min_tx_in_window
    reason = (
        f"Destination received {count_in_window} transactions in trailing "
        f"{cfg.velocity_window_steps}-step window (threshold >= {cfg.velocity_min_tx_in_window})."
        if triggered
        else f"Destination trailing {cfg.velocity_window_steps}-step count is {count_in_window} "
        f"(below threshold {cfg.velocity_min_tx_in_window})."
    )
    return RuleResult(
        rule_id="R03_DEST_VELOCITY_WINDOW",
        triggered=triggered,
        severity=SEVERITY_MEDIUM,
        reason=reason,
        metric_value=count_in_window,
        threshold=cfg.velocity_min_tx_in_window,
    )


def rule_r04_dest_amount_vs_history(
    tx: Mapping[str, Any], history: DestinationHistory, cfg: RuleConfig
) -> RuleResult:
    if bool(tx["dest_is_merchant"]):
        return RuleResult(
            rule_id="R04_DEST_AMOUNT_VS_HISTORY",
            triggered=False,
            severity=SEVERITY_HIGH,
            reason="Skipped for merchant destination (M-prefixed account).",
            metric_value=None,
            threshold=cfg.history_spike_multiplier,
        )

    prior_count, prior_mean = history.get_prior_stats(str(tx["name_dest"]))
    if prior_count < cfg.history_min_prior_tx or prior_mean <= 0:
        return RuleResult(
            rule_id="R04_DEST_AMOUNT_VS_HISTORY",
            triggered=False,
            severity=SEVERITY_HIGH,
            reason=(
                f"Insufficient prior destination history ({prior_count} prior tx; "
                f"minimum required: {cfg.history_min_prior_tx})."
            ),
            metric_value=None,
            threshold=cfg.history_spike_multiplier,
        )

    amount = float(tx["amount"])
    ratio = amount / prior_mean
    triggered = ratio >= cfg.history_spike_multiplier
    reason = (
        f"Amount {amount:,.2f} is {ratio:.2f}x destination prior mean {prior_mean:,.2f} "
        f"(n={prior_count}; threshold >= {cfg.history_spike_multiplier:.2f}x)."
        if triggered
        else f"Amount ratio {ratio:.2f}x vs destination prior mean {prior_mean:,.2f} "
        f"(n={prior_count}) is below {cfg.history_spike_multiplier:.2f}x."
    )
    return RuleResult(
        rule_id="R04_DEST_AMOUNT_VS_HISTORY",
        triggered=triggered,
        severity=SEVERITY_HIGH,
        reason=reason,
        metric_value=round(ratio, 3),
        threshold=cfg.history_spike_multiplier,
    )


def rule_r05_origin_full_drain(tx: Mapping[str, Any], cfg: RuleConfig) -> RuleResult:
    tx_type = str(tx["type"])
    if tx_type not in ("TRANSFER", "CASH_OUT"):
        return RuleResult(
            rule_id="R05_ORIGIN_FULL_DRAIN",
            triggered=False,
            severity=SEVERITY_HIGH,
            reason=f"Rule applies only to TRANSFER/CASH_OUT outflows (got {tx_type}).",
            metric_value=False,
            threshold=cfg.drain_tolerance,
        )

    amount = float(tx["amount"])
    old_org = float(tx["old_balance_org"])
    new_org = float(tx["new_balance_orig"])
    diff = abs(amount - old_org)
    triggered = (
        amount > 0
        and old_org > 0
        and diff <= cfg.drain_tolerance
        and abs(new_org) <= cfg.drain_tolerance
    )
    reason = (
        f"{tx_type} depleted full positive origin balance ({old_org:,.2f} -> {new_org:,.2f}, "
        f"amount {amount:,.2f})."
        if triggered
        else f"No exact origin balance depletion ({old_org:,.2f} -> {new_org:,.2f}, amount {amount:,.2f})."
    )
    return RuleResult(
        rule_id="R05_ORIGIN_FULL_DRAIN",
        triggered=triggered,
        severity=SEVERITY_HIGH,
        reason=reason,
        metric_value=round(diff, 2),
        threshold=cfg.drain_tolerance,
    )


def evaluate_transaction(
    tx: Mapping[str, Any],
    history: DestinationHistory,
    cfg: RuleConfig | None = None,
    update_history: bool = True,
) -> list[RuleResult]:
    """Evaluate all enabled rules for one transaction using strictly causal history.

    Raises ValueError if any source fraud label field is present in ``tx``.
    """
    assert_no_label_leakage(tx)
    rule_cfg = cfg or RuleConfig()

    results = [
        rule_r01_high_amount(tx, rule_cfg),
        rule_r02_high_risk_type_amount(tx, rule_cfg),
        rule_r03_dest_velocity_window(tx, history, rule_cfg),
        rule_r04_dest_amount_vs_history(tx, history, rule_cfg),
        rule_r05_origin_full_drain(tx, rule_cfg),
    ]

    # Update history strictly AFTER evaluation so current tx never leaks into its own baseline
    if update_history and not bool(tx["dest_is_merchant"]):
        history.record(
            str(tx["name_dest"]),
            int(tx["step"]),
            float(tx["amount"]),
            rule_cfg.velocity_window_steps,
        )

    return results
