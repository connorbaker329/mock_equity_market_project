from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(slots=True)
class OrderIntent:
    order_id: str
    owner_id: str
    side: str
    quantity: int
    order_type: str
    limit_price: float | None = None
    created_tick: int = 0
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class RestingOrder:
    order_id: str
    owner_id: str
    side: str
    order_type: str
    original_quantity: int
    remaining_quantity: int
    limit_price: float
    created_tick: int
    arrival_seq: int
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class Fill:
    trade_id: str
    tick: int
    price: float
    quantity: int
    buy_order_id: str
    sell_order_id: str
    buyer_id: str
    seller_id: str
    aggressor_order_id: str
    passive_order_id: str


@dataclass(slots=True)
class Rejection:
    order_id: str
    tick: int
    reason: str


@dataclass(slots=True)
class Cancellation:
    order_id: str
    tick: int
    owner_id: str
    side: str
    price: float
    quantity: int
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class QuoteState:
    best_bid: float | None
    best_ask: float | None
    midprice: float | None
    spread: float | None
    last_trade_price: float | None

    def to_dict(self) -> dict[str, float | None]:
        return {
            "best_bid": self.best_bid,
            "best_ask": self.best_ask,
            "midprice": self.midprice,
            "spread": self.spread,
            "last_trade_price": self.last_trade_price,
        }


@dataclass(slots=True)
class ExecutionBatchResult:
    fills: list[Fill]
    rejections: list[Rejection]
    cancelled_order_ids: list[str]
    cancelled_orders: list[Cancellation]
    accepted_resting_orders: list[RestingOrder]
    level_transitions: list[dict[str, Any]]
    quote: QuoteState
    book_snapshot: dict[str, Any]


@dataclass(slots=True)
class MarketSnapshot:
    tick: int
    asset: dict[str, Any]
    quote: QuoteState
    last_price: float
    history_tail: list[dict[str, Any]]
    statistics: dict[str, Any]
    event_state: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "tick": self.tick,
            "asset": self.asset,
            "quote": self.quote.to_dict(),
            "last_price": self.last_price,
            "history_tail": self.history_tail,
            "statistics": self.statistics,
            "event_state": self.event_state,
        }
