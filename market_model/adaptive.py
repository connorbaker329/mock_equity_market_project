from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any


@dataclass(slots=True)
class AdaptiveOrderState:
    order_id: str
    trader_id: str
    side: str
    execution_style: str
    original_quantity: int
    remaining_quantity: int
    submission_tick: int
    reference_price_at_submission: float
    anchor_price: float
    current_working_price: float
    live_desired_price: float
    initial_offset: float
    current_offset: float
    last_reprice_tick: int
    freeze_active: bool = False
    freeze_since_tick: int | None = None
    freeze_reason: str | None = None
    escalation_stage: int = 0
    repricing_count: int = 0
    reference_price_mode: str = "mid_or_last"
    urgency_score: float = 0.0
    last_reference_price: float | None = None
    proximity_since_tick: int | None = None
    last_update_tick: int = 0

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "AdaptiveOrderState":
        payload = dict(raw)
        return cls(**payload)

    def summary(self, *, tick: int) -> dict[str, Any]:
        return {
            "order_id": self.order_id,
            "trader_id": self.trader_id,
            "side": self.side,
            "execution_style": self.execution_style,
            "original_quantity": self.original_quantity,
            "remaining_quantity": self.remaining_quantity,
            "submission_tick": self.submission_tick,
            "age_ticks": max(0, tick - self.submission_tick),
            "reference_price_at_submission": self.reference_price_at_submission,
            "anchor_price": self.anchor_price,
            "working_price": self.current_working_price,
            "live_desired_price": self.live_desired_price,
            "initial_offset": self.initial_offset,
            "current_offset": self.current_offset,
            "last_reprice_tick": self.last_reprice_tick,
            "freeze_active": self.freeze_active,
            "freeze_since_tick": self.freeze_since_tick,
            "freeze_reason": self.freeze_reason,
            "escalation_stage": self.escalation_stage,
            "repricing_count": self.repricing_count,
            "reference_price_mode": self.reference_price_mode,
            "urgency_score": self.urgency_score,
            "last_reference_price": self.last_reference_price,
            "proximity_since_tick": self.proximity_since_tick,
            "last_update_tick": self.last_update_tick,
        }


def adaptive_metadata(state: AdaptiveOrderState, base_metadata: dict[str, Any] | None = None) -> dict[str, Any]:
    payload = dict(base_metadata or {})
    payload["execution_style"] = "adaptive"
    payload["adaptive_state"] = state.to_dict()
    return payload


def load_adaptive_state(metadata: dict[str, Any]) -> AdaptiveOrderState | None:
    raw_state = dict(metadata.get("adaptive_state", {}) or {})
    if not raw_state:
        return None
    return AdaptiveOrderState.from_dict(raw_state)


def compute_reference_price(quote: dict[str, Any], last_price: float, mode: str) -> float:
    normalized = str(mode or "mid_or_last").strip().lower()
    if normalized in {"mid_or_last", "midprice_or_last"}:
        return float(quote.get("midprice") or quote.get("last_trade_price") or last_price)
    if normalized == "midprice":
        return float(quote.get("midprice") or quote.get("last_trade_price") or last_price)
    if normalized in {"last_trade", "last_trade_price"}:
        return float(quote.get("last_trade_price") or quote.get("midprice") or last_price)
    if normalized == "best_bid":
        return float(quote.get("best_bid") or quote.get("midprice") or quote.get("last_trade_price") or last_price)
    if normalized == "best_ask":
        return float(quote.get("best_ask") or quote.get("midprice") or quote.get("last_trade_price") or last_price)
    return float(last_price)


def desired_price(reference_price: float, side: str, offset: float) -> float:
    if side == "buy":
        return reference_price * (1.0 - offset)
    return reference_price * (1.0 + offset)


def is_move_toward_execution(side: str, delta: float) -> bool:
    if side == "buy":
        return delta > 0
    return delta < 0

