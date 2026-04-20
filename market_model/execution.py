from __future__ import annotations

from collections import defaultdict
from dataclasses import asdict
from typing import Any

from .types import Cancellation, ExecutionBatchResult, Fill, OrderIntent, QuoteState, Rejection, RestingOrder


class OrderBook:
    def __init__(self, min_tick: float, price_floor: float, last_trade_price: float):
        self.min_tick = min_tick
        self.price_floor = price_floor
        self.last_trade_price = last_trade_price
        self._bids: dict[float, list[RestingOrder]] = defaultdict(list)
        self._asks: dict[float, list[RestingOrder]] = defaultdict(list)
        self._order_index: dict[str, RestingOrder] = {}
        self._arrival_seq = 0
        self._trade_seq = 0

    def _round_price(self, price: float) -> float:
        ticks = round(price / self.min_tick)
        rounded = round(ticks * self.min_tick, 10)
        return max(self.price_floor, rounded)

    def _valid_increment(self, price: float) -> bool:
        scaled = price / self.min_tick
        return abs(scaled - round(scaled)) < 1e-9

    def _book_for_side(self, side: str) -> dict[float, list[RestingOrder]]:
        return self._bids if side == "buy" else self._asks

    def _opposite_book(self, side: str) -> dict[float, list[RestingOrder]]:
        return self._asks if side == "buy" else self._bids

    def _price_levels(self, side: str) -> list[float]:
        book = self._book_for_side(side)
        prices = list(book.keys())
        return sorted(prices, reverse=(side == "buy"))

    def _best_price(self, side: str) -> float | None:
        prices = self._price_levels(side)
        return prices[0] if prices else None

    @staticmethod
    def _queue_quantity(queue: list[RestingOrder]) -> int:
        return sum(order.remaining_quantity for order in queue)

    @staticmethod
    def _is_ephemeral(order: RestingOrder | OrderIntent) -> bool:
        metadata = dict(order.metadata or {})
        return bool(metadata.get("ephemeral") or metadata.get("non_persistent"))

    def _emit_level_opened(self, transitions: list[dict[str, Any]], order: RestingOrder, queue: list[RestingOrder], tick: int) -> None:
        transitions.append(
            {
                "event": "opened",
                "tick": tick,
                "side": order.side,
                "price": order.limit_price,
                "quantity": self._queue_quantity(queue),
                "bootstrap": bool(order.metadata.get("bootstrap")),
            }
        )

    def _emit_level_closed(self, transitions: list[dict[str, Any]], order: RestingOrder, tick: int, reason: str) -> None:
        transitions.append(
            {
                "event": "closed",
                "tick": tick,
                "side": order.side,
                "price": order.limit_price,
                "quantity": order.remaining_quantity,
                "reason": reason,
                "bootstrap": bool(order.metadata.get("bootstrap")),
            }
        )

    def get_quote(self) -> QuoteState:
        best_bid = self._best_price("buy")
        best_ask = self._best_price("sell")
        mid = None
        spread = None
        if best_bid is not None and best_ask is not None:
            mid = round((best_bid + best_ask) / 2.0, 10)
            spread = round(best_ask - best_bid, 10)
        return QuoteState(
            best_bid=best_bid,
            best_ask=best_ask,
            midprice=mid,
            spread=spread,
            last_trade_price=self.last_trade_price,
        )

    def _serialize_resting_order(self, order: RestingOrder, current_tick: int | None, queue_position: int) -> dict[str, Any]:
        filled_quantity = max(0, order.original_quantity - order.remaining_quantity)
        adaptive_state = dict(order.metadata.get("adaptive_state", {}) or {})
        lifecycle_original_quantity = int(adaptive_state.get("original_quantity", order.original_quantity) or order.original_quantity)
        lifecycle_filled_quantity = max(0, lifecycle_original_quantity - order.remaining_quantity)
        return {
            "order_id": order.order_id,
            "owner_id": order.owner_id,
            "side": order.side,
            "order_type": order.order_type,
            "price": order.limit_price,
            "working_price": order.limit_price,
            "original_quantity": lifecycle_original_quantity,
            "remaining_quantity": order.remaining_quantity,
            "filled_quantity": lifecycle_filled_quantity if order.order_type == "adaptive" else filled_quantity,
            "created_tick": order.created_tick,
            "age_ticks": None if current_tick is None else max(0, current_tick - order.created_tick),
            "lifecycle_age_ticks": None
            if current_tick is None
            else max(0, current_tick - int(adaptive_state.get("submission_tick", order.created_tick) or order.created_tick)),
            "queue_position": queue_position,
            "anchor_price": adaptive_state.get("anchor_price"),
            "live_desired_price": adaptive_state.get("live_desired_price"),
            "freeze_active": adaptive_state.get("freeze_active"),
            "escalation_stage": adaptive_state.get("escalation_stage"),
            "repricing_count": adaptive_state.get("repricing_count"),
            "adaptive_state": adaptive_state or None,
            "metadata": dict(order.metadata),
        }

    def snapshot_book(self, depth: int = 12, current_tick: int | None = None) -> dict[str, Any]:
        def serialize(side: str) -> list[dict[str, Any]]:
            rows: list[dict[str, Any]] = []
            cumulative_quantity = 0
            for price in self._price_levels(side)[:depth]:
                queue = self._book_for_side(side)[price]
                total_qty = sum(order.remaining_quantity for order in queue)
                cumulative_quantity += total_qty
                rows.append(
                    {
                        "price": price,
                        "quantity": total_qty,
                        "order_count": len(queue),
                        "cumulative_quantity": cumulative_quantity,
                    }
                )
            return rows

        def serialize_levels(side: str) -> list[dict[str, Any]]:
            rows: list[dict[str, Any]] = []
            cumulative_quantity = 0
            for price in self._price_levels(side)[:depth]:
                queue = self._book_for_side(side)[price]
                total_qty = sum(order.remaining_quantity for order in queue)
                cumulative_quantity += total_qty
                rows.append(
                    {
                        "price": price,
                        "quantity": total_qty,
                        "order_count": len(queue),
                        "cumulative_quantity": cumulative_quantity,
                        "orders": [
                            self._serialize_resting_order(order, current_tick=current_tick, queue_position=queue_position)
                            for queue_position, order in enumerate(queue, start=1)
                        ],
                    }
                )
            return rows

        return {
            "bids": serialize("buy"),
            "asks": serialize("sell"),
            "bid_levels": serialize_levels("buy"),
            "ask_levels": serialize_levels("sell"),
            "total_bid_orders": sum(len(queue) for queue in self._bids.values()),
            "total_ask_orders": sum(len(queue) for queue in self._asks.values()),
        }

    def snapshot_level_quantities(self) -> dict[tuple[str, float], int]:
        quantities: dict[tuple[str, float], int] = {}
        for side, book in (("buy", self._bids), ("sell", self._asks)):
            for price, queue in book.items():
                quantities[(side, price)] = self._queue_quantity(queue)
        return quantities

    def _rest_order(self, intent: OrderIntent, remaining_quantity: int) -> RestingOrder:
        assert intent.limit_price is not None
        resting = RestingOrder(
            order_id=intent.order_id,
            owner_id=intent.owner_id,
            side=intent.side,
            order_type=intent.order_type,
            original_quantity=intent.quantity,
            remaining_quantity=remaining_quantity,
            limit_price=self._round_price(intent.limit_price),
            created_tick=intent.created_tick,
            arrival_seq=self._arrival_seq,
            metadata=dict(intent.metadata),
        )
        self._arrival_seq += 1
        book = self._book_for_side(intent.side)
        book[resting.limit_price].append(resting)
        self._order_index[resting.order_id] = resting
        return resting

    def _rest_order_with_transitions(self, intent: OrderIntent, remaining_quantity: int, tick: int, transitions: list[dict[str, Any]]) -> RestingOrder:
        book = self._book_for_side(intent.side)
        price = self._round_price(intent.limit_price if intent.limit_price is not None else self.price_floor)
        queue_was_empty = len(book.get(price, [])) == 0
        resting = self._rest_order(intent, remaining_quantity)
        if queue_was_empty and not self._is_ephemeral(resting):
            self._emit_level_opened(transitions, resting, book[resting.limit_price], tick)
        return resting

    def _purge_ephemeral_orders(self) -> list[RestingOrder]:
        removed: list[RestingOrder] = []
        for book in (self._bids, self._asks):
            for price in list(book.keys()):
                queue = book[price]
                persistent_orders: list[RestingOrder] = []
                for order in queue:
                    if self._is_ephemeral(order):
                        removed.append(order)
                        self._order_index.pop(order.order_id, None)
                    else:
                        persistent_orders.append(order)
                if persistent_orders:
                    book[price] = persistent_orders
                else:
                    del book[price]
        return removed

    def cancel_order(self, order_id: str, owner_id: str | None = None) -> RestingOrder | None:
        resting = self._order_index.get(order_id)
        if resting is None:
            return None
        if owner_id is not None and resting.owner_id != owner_id:
            return None
        book = self._book_for_side(resting.side)
        queue = book[resting.limit_price]
        queue[:] = [order for order in queue if order.order_id != order_id]
        if not queue:
            del book[resting.limit_price]
        del self._order_index[order_id]
        return resting

    def submit_orders(self, orders: list[OrderIntent], tick: int) -> ExecutionBatchResult:
        fills: list[Fill] = []
        rejections: list[Rejection] = []
        cancelled_order_ids: list[str] = []
        cancelled_orders: list[Cancellation] = []
        accepted_resting_orders: list[RestingOrder] = []
        level_transitions: list[dict[str, Any]] = []

        cancel_orders = [order for order in orders if order.order_type == "cancel"]
        active_orders = [order for order in orders if order.order_type != "cancel"]

        for intent in cancel_orders:
            cancelled = self.cancel_order(intent.order_id, owner_id=intent.owner_id)
            if cancelled is not None:
                cancelled_order_ids.append(intent.order_id)
                cancelled_orders.append(
                    Cancellation(
                        order_id=cancelled.order_id,
                        tick=tick,
                        owner_id=cancelled.owner_id,
                        side=cancelled.side,
                        price=cancelled.limit_price,
                        quantity=cancelled.remaining_quantity,
                        metadata=dict(cancelled.metadata),
                    )
                )
                if not self._book_for_side(cancelled.side).get(cancelled.limit_price) and not self._is_ephemeral(cancelled):
                    self._emit_level_closed(level_transitions, cancelled, tick=tick, reason="cancel")
            else:
                rejections.append(Rejection(order_id=intent.order_id, tick=tick, reason="cancel_target_not_found"))

        for intent in active_orders:
            validation_error = self._validate_intent(intent)
            if validation_error is not None:
                rejections.append(Rejection(order_id=intent.order_id, tick=tick, reason=validation_error))
                continue

            remaining_quantity = intent.quantity
            opposite_book = self._opposite_book(intent.side)

            while remaining_quantity > 0:
                best_opp_price = self._best_price("sell" if intent.side == "buy" else "buy")
                if best_opp_price is None:
                    break

                crosses = False
                if intent.order_type == "market":
                    crosses = True
                elif intent.side == "buy":
                    crosses = intent.limit_price is not None and intent.limit_price >= best_opp_price
                else:
                    crosses = intent.limit_price is not None and intent.limit_price <= best_opp_price

                if not crosses:
                    break

                queue = opposite_book[best_opp_price]
                passive = queue[0]
                fill_quantity = min(remaining_quantity, passive.remaining_quantity)
                passive.remaining_quantity -= fill_quantity
                remaining_quantity -= fill_quantity
                execution_price = passive.limit_price
                self.last_trade_price = execution_price
                trade_id = f"T{self._trade_seq:08d}"
                self._trade_seq += 1

                if intent.side == "buy":
                    buy_order_id, sell_order_id = intent.order_id, passive.order_id
                    buyer_id, seller_id = intent.owner_id, passive.owner_id
                else:
                    buy_order_id, sell_order_id = passive.order_id, intent.order_id
                    buyer_id, seller_id = passive.owner_id, intent.owner_id

                fills.append(
                    Fill(
                        trade_id=trade_id,
                        tick=tick,
                        price=execution_price,
                        quantity=fill_quantity,
                        buy_order_id=buy_order_id,
                        sell_order_id=sell_order_id,
                        buyer_id=buyer_id,
                        seller_id=seller_id,
                        aggressor_order_id=intent.order_id,
                        passive_order_id=passive.order_id,
                    )
                )

                if passive.remaining_quantity == 0:
                    queue.pop(0)
                    del self._order_index[passive.order_id]
                    if not queue:
                        del opposite_book[best_opp_price]
                        if not self._is_ephemeral(passive):
                            self._emit_level_closed(level_transitions, passive, tick=tick, reason="fill")

            if remaining_quantity > 0:
                if intent.order_type == "market":
                    rejections.append(
                        Rejection(
                            order_id=intent.order_id,
                            tick=tick,
                            reason="market_order_unfilled_remainder_rejected",
                        )
                    )
                else:
                    resting = self._rest_order_with_transitions(intent, remaining_quantity, tick=tick, transitions=level_transitions)
                    if not self._is_ephemeral(resting):
                        accepted_resting_orders.append(resting)

        self._purge_ephemeral_orders()

        return ExecutionBatchResult(
            fills=fills,
            rejections=rejections,
            cancelled_order_ids=cancelled_order_ids,
            cancelled_orders=cancelled_orders,
            accepted_resting_orders=accepted_resting_orders,
            level_transitions=level_transitions,
            quote=self.get_quote(),
            book_snapshot=self.snapshot_book(current_tick=tick),
        )

    def _validate_intent(self, intent: OrderIntent) -> str | None:
        if intent.side not in {"buy", "sell"}:
            return "invalid_side"
        if intent.quantity <= 0:
            return "quantity_must_be_positive"
        if intent.order_id in self._order_index:
            return "duplicate_order_id"
        if intent.order_type not in {"market", "limit", "adaptive"}:
            return "invalid_order_type"
        if intent.order_type in {"limit", "adaptive"}:
            if intent.limit_price is None:
                return "missing_limit_price"
            if intent.limit_price < self.price_floor:
                return "price_below_floor"
            rounded = self._round_price(intent.limit_price)
            if not self._valid_increment(rounded):
                return "invalid_price_increment"
        return None
