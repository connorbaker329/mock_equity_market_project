from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field, replace
import math
from typing import Any

import numpy as np

from .adaptive import AdaptiveOrderState, adaptive_metadata, compute_reference_price, desired_price, is_move_toward_execution, load_adaptive_state
from .config import DistributionSpec, MarketConfig
from .distributions import sample, sample_int
from .types import ExecutionBatchResult, MarketSnapshot, OrderIntent


@dataclass(slots=True)
class RandomParticipantPool:
    config: MarketConfig
    rng: np.random.Generator
    participant_id: str = "group_a_random_pool"
    held_shares: int = 0
    reserved_sell_quantity: int = 0
    outstanding_orders: dict[str, dict[str, Any]] = field(default_factory=dict)
    current_cooldown_population: int = 0
    cooldown_releases: dict[int, int] = field(default_factory=lambda: defaultdict(int))
    current_tick: int = 0
    _sequence: int = 0

    def observe_market(
        self,
        snapshot: MarketSnapshot | dict[str, Any],
        distribution_modifiers: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        if isinstance(snapshot, MarketSnapshot):
            observation = {
                "tick": snapshot.tick,
                "quote": snapshot.quote.to_dict(),
                "last_price": snapshot.last_price,
                "statistics": snapshot.statistics,
                "event_state": dict(snapshot.event_state),
            }
        else:
            observation = dict(snapshot)
            observation["quote"] = dict(observation.get("quote", {}))
            observation["event_state"] = dict(observation.get("event_state", {}))

        if distribution_modifiers is not None:
            observation["distribution_modifiers"] = dict(distribution_modifiers)
        return observation

    def _release_cooldowns(self, tick: int) -> None:
        released = self.cooldown_releases.pop(tick, 0)
        self.current_cooldown_population = max(0, self.current_cooldown_population - released)

    def _available_slots(self) -> int:
        return max(0, self.config.participant_slots - self.current_cooldown_population)

    def _schedule_cooldown(self, tick: int) -> None:
        cooldown = sample_int(self.config.cooldown_distribution, self.rng, minimum=0)
        if cooldown <= 0:
            return
        release_tick = tick + cooldown
        self.cooldown_releases[release_tick] += 1
        self.current_cooldown_population += 1

    @staticmethod
    def _modifier_payload(observation: dict[str, Any]) -> dict[str, Any]:
        return dict(observation.get("distribution_modifiers", {}) or {})

    def _sample_buy_probability(self, observation: dict[str, Any]) -> float:
        base = self.config.buy_probability
        modifiers = self._modifier_payload(observation)
        distribution = dict(modifiers.get("distribution", {}) or {})
        if "buy_probability_shift" in distribution:
            adjusted = base + float(distribution.get("buy_probability_shift", 0.0) or 0.0)
        else:
            event_state = observation.get("event_state", {})
            event_bias = float(event_state.get("net_bias", 0.0) or 0.0)
            adjusted = base + self.config.event_model.buy_probability_sensitivity * event_bias
        return float(min(0.99, max(0.01, adjusted)))

    def _event_offset_spec(self, base_spec: DistributionSpec, side: str, event_bias: float) -> DistributionSpec:
        side_pressure = float(event_bias if side == "buy" else -event_bias)
        if abs(side_pressure) < 1e-9:
            return base_spec

        params = dict(base_spec.params)
        model = self.config.event_model

        def scaled_distance(key: str, sensitivity: float) -> None:
            if key not in params:
                return
            params[key] = max(1e-6, float(params[key]) * math.exp(-side_pressure * sensitivity))

        scaled_distance("low", model.offset_low_sensitivity)
        scaled_distance("high", model.offset_high_sensitivity)
        scaled_distance("scale", model.offset_scale_sensitivity)
        scaled_distance("max", model.offset_max_sensitivity)

        kind = str(base_spec.kind).lower()
        if "power" in kind:
            shape_key = "alpha" if "alpha" in params else "shape"
            if shape_key in params:
                params[shape_key] = max(0.05, min(25.0, float(params[shape_key]) * math.exp(-side_pressure * model.offset_shape_sensitivity)))
        elif "weibull" in kind or "webull" in kind:
            shape_key = "shape" if "shape" in params else "alpha"
            if shape_key in params:
                params[shape_key] = max(0.05, min(25.0, float(params[shape_key]) * math.exp(side_pressure * model.offset_shape_sensitivity)))

        if "high" in params and "low" in params:
            params["high"] = max(float(params["low"]), float(params["high"]))
        if "max" in params:
            low_bound = float(params.get("low", 0.0))
            params["max"] = max(low_bound, float(params["max"]))

        return DistributionSpec(kind=base_spec.kind, params=params)

    def _next_order_id(self) -> str:
        order_id = f"O{self._sequence:08d}"
        self._sequence += 1
        return order_id

    def _round_price(self, price: float) -> float:
        ticks = round(price / self.config.min_tick)
        rounded = round(ticks * self.config.min_tick, 10)
        return max(self.config.price_floor, rounded)

    @staticmethod
    def _base_order_metadata(order_type: str) -> dict[str, Any]:
        return {
            "generated_by": "RandomParticipantPool",
            "execution_style": order_type,
        }

    def _reference_price(self, observation: dict[str, Any], *, mode: str) -> float:
        return compute_reference_price(observation["quote"], float(observation["last_price"]), mode)

    def _sample_submission_side(self, buy_prob: float, quote: dict[str, Any]) -> str:
        sampled_side = "buy" if self.rng.random() < buy_prob else "sell"
        best_bid = quote.get("best_bid")
        best_ask = quote.get("best_ask")

        if best_bid is None and best_ask is None:
            return sampled_side
        if best_ask is None:
            return "sell" if self.rng.random() < 0.8 else sampled_side
        if best_bid is None:
            return "buy" if self.rng.random() < 0.8 else sampled_side
        return sampled_side

    def _sample_execution_style(self, side: str, quote: dict[str, Any], distribution: dict[str, Any] | None = None) -> str:
        distribution = dict(distribution or {})
        market_weight = float(self.config.market_order_ratio)
        adaptive_weight = float(self.config.adaptive_order_ratio)
        if "market_order_ratio_shift" in distribution:
            market_weight = max(
                0.0,
                min(1.0 - adaptive_weight, market_weight + float(distribution.get("market_order_ratio_shift", 0.0) or 0.0)),
            )
        limit_weight = max(0.0, 1.0 - market_weight - adaptive_weight)

        opposite_price = quote.get("best_ask") if side == "buy" else quote.get("best_bid")
        if opposite_price is None:
            market_weight = 0.0

        total_weight = market_weight + limit_weight + adaptive_weight
        if total_weight <= 0:
            return "limit"

        sample_point = self.rng.random() * total_weight
        if sample_point < market_weight:
            return "market"
        if sample_point < market_weight + adaptive_weight:
            return "adaptive"
        return "limit"

    def _sample_side_and_type(self, buy_prob: float, observation: dict[str, Any]) -> tuple[str, str]:
        quote = observation["quote"]
        side = self._sample_submission_side(buy_prob, quote)
        distribution = dict(self._modifier_payload(observation).get("distribution", {}) or {})
        return side, self._sample_execution_style(side, quote, distribution)

    def _limit_price_for_new_order(
        self,
        *,
        side: str,
        buy_prob: float,
        reference_price: float,
        placement_bias: float,
    ) -> float:
        offset_spec = self._event_offset_spec(self.config.limit_offset_distribution, side=side, event_bias=placement_bias)
        offset = float(
            sample(
                offset_spec,
                self.rng,
                context={"side": side, "buy_probability": buy_prob},
            )
        )
        if side == "buy":
            return max(self.config.price_floor, reference_price - offset)
        return max(self.config.price_floor, reference_price + offset)

    def _adaptive_initial_offset(self, *, side: str, buy_prob: float, placement_bias: float) -> float:
        spec = self._event_offset_spec(
            self.config.adaptive_execution.initial_offset_distribution,
            side=side,
            event_bias=placement_bias,
        )
        sampled_offset = float(sample(spec, self.rng, context={"side": side, "buy_probability": buy_prob}))
        return max(self.config.adaptive_execution.min_offset, sampled_offset)

    def _adaptive_stage(self, age_ticks: int) -> int:
        return sum(1 for threshold in self.config.adaptive_execution.escalation_age_thresholds if age_ticks >= threshold)

    def _adaptive_offset_for_age(self, state: AdaptiveOrderState, age_ticks: int, stage: int) -> float:
        decayed = state.initial_offset * math.exp(-self.config.adaptive_execution.offset_decay_rate * age_ticks)
        stage_multiplier = max(0.25, 1.0 - 0.18 * stage)
        return max(self.config.adaptive_execution.min_offset, decayed * stage_multiplier)

    def _adaptive_urgency(self, age_ticks: int, stage: int) -> float:
        thresholds = self.config.adaptive_execution.escalation_age_thresholds
        horizon = max(thresholds[-1] if thresholds else 1, 1)
        base = min(1.0, age_ticks / horizon)
        boosted = min(1.0, base + 0.18 * stage)
        return min(1.0, boosted * self.config.adaptive_execution.urgency_scale)

    def _adaptive_threshold(self, observation: dict[str, Any]) -> float:
        quote = observation["quote"]
        statistics = dict(observation.get("statistics", {}) or {})
        spread_component = float(quote.get("spread") or 0.0) * self.config.adaptive_execution.hysteresis_spread_weight
        realized_volatility = abs(float(statistics.get("realized_volatility", 0.0) or 0.0))
        volatility_component = float(observation["last_price"]) * realized_volatility * self.config.adaptive_execution.hysteresis_volatility_weight
        tick_component = self.config.min_tick * self.config.adaptive_execution.hysteresis_ticks
        return max(tick_component, spread_component, volatility_component)

    def _adaptive_freeze_distance(self) -> float:
        return self.config.min_tick * self.config.adaptive_execution.freeze_distance_ticks

    def _adaptive_near_market(self, state: AdaptiveOrderState, quote: dict[str, Any]) -> bool:
        distance = self._adaptive_freeze_distance()
        opposite_price = quote.get("best_ask") if state.side == "buy" else quote.get("best_bid")
        if opposite_price is None:
            return False
        if state.side == "buy":
            return float(opposite_price) <= state.current_working_price + distance
        return float(opposite_price) >= state.current_working_price - distance

    def _update_adaptive_freeze_state(self, state: AdaptiveOrderState, *, tick: int, quote: dict[str, Any]) -> None:
        if self._adaptive_near_market(state, quote):
            if state.proximity_since_tick is None:
                state.proximity_since_tick = tick
            if tick - state.proximity_since_tick >= self.config.adaptive_execution.freeze_min_ticks:
                state.freeze_active = True
                state.freeze_since_tick = state.freeze_since_tick if state.freeze_since_tick is not None else tick
                state.freeze_reason = "market_near_working_price"
            return

        state.proximity_since_tick = None
        state.freeze_active = False
        state.freeze_since_tick = None
        state.freeze_reason = None

    def _adaptive_desired_price(self, state: AdaptiveOrderState, observation: dict[str, Any], stage: int) -> float:
        quote = observation["quote"]
        reference_price = self._reference_price(observation, mode=state.reference_price_mode)
        state.last_reference_price = reference_price
        desired = desired_price(reference_price, state.side, state.current_offset)
        aggressive_cross = self.config.min_tick * self.config.adaptive_execution.aggressive_cross_ticks
        best_opp = quote.get("best_ask") if state.side == "buy" else quote.get("best_bid")
        if stage >= self.config.adaptive_execution.marketable_stage and best_opp is not None:
            if state.side == "buy":
                desired = max(desired, float(best_opp) + aggressive_cross)
            else:
                desired = min(desired, max(self.config.price_floor, float(best_opp) - aggressive_cross))
        state.live_desired_price = desired
        return desired

    def _adaptive_reprice_fraction(self, *, move_toward_execution: bool, stage: int) -> float:
        if move_toward_execution:
            return min(1.0, self.config.adaptive_execution.toward_reprice_fraction + stage * self.config.adaptive_execution.toward_stage_boost)
        return min(1.0, self.config.adaptive_execution.away_reprice_fraction + stage * self.config.adaptive_execution.toward_stage_boost * 0.25)

    def _adaptive_should_cancel(self, state: AdaptiveOrderState, *, age_ticks: int, observation: dict[str, Any]) -> bool:
        if self.config.adaptive_execution.hard_cancel_age > 0 and age_ticks >= self.config.adaptive_execution.hard_cancel_age:
            return True

        event_bias = float(observation.get("event_state", {}).get("net_bias", 0.0) or 0.0)
        if state.side == "buy" and event_bias < -0.4 and age_ticks >= max(1, self.config.adaptive_execution.cooldown_ticks):
            return True
        if state.side == "sell" and event_bias > 0.4 and age_ticks >= max(1, self.config.adaptive_execution.cooldown_ticks):
            return True
        return False

    def _hydrate_adaptive_state(self, order_id: str, meta: dict[str, Any]) -> AdaptiveOrderState | None:
        if meta.get("order_type") != "adaptive":
            return None
        state = meta.get("_adaptive_state")
        if not isinstance(state, AdaptiveOrderState):
            state = load_adaptive_state(meta.get("metadata", {}) or {})
            if state is None:
                return None
            meta["_adaptive_state"] = state
        if state is None:
            return None
        state.order_id = order_id
        state.trader_id = self.participant_id
        state.remaining_quantity = int(meta["remaining_quantity"])
        state.current_working_price = float(meta["limit_price"])
        return state

    def _adaptive_summary_rows(self, tick: int) -> tuple[list[dict[str, Any]], int]:
        rows: list[dict[str, Any]] = []
        frozen_count = 0
        for order_id, meta in sorted(self.outstanding_orders.items()):
            if meta.get("order_type") != "adaptive":
                continue
            state = self._hydrate_adaptive_state(order_id, meta)
            if state is not None:
                if state.freeze_active:
                    frozen_count += 1
                rows.append(state.summary(tick=tick))
        return rows, frozen_count

    def _adaptive_cancel_intent(self, order_id: str, side: str, tick: int, reason: str) -> OrderIntent:
        return OrderIntent(
            order_id=order_id,
            owner_id=self.participant_id,
            side=side,
            quantity=0,
            order_type="cancel",
            created_tick=tick,
            metadata={"reason": reason, "execution_style": "adaptive"},
        )

    def _adaptive_replace_intent(self, state: AdaptiveOrderState, *, tick: int) -> OrderIntent:
        return OrderIntent(
            order_id=state.order_id,
            owner_id=self.participant_id,
            side=state.side,
            quantity=state.remaining_quantity,
            order_type="adaptive",
            limit_price=state.current_working_price,
            created_tick=tick,
            metadata=adaptive_metadata(state, self._base_order_metadata("adaptive")),
        )

    def _manage_adaptive_orders(self, observation: dict[str, Any]) -> tuple[list[OrderIntent], dict[str, Any]]:
        tick = int(observation["tick"])
        intents: list[OrderIntent] = []
        diagnostics = {
            "adaptive_live_count": 0,
            "adaptive_reprice_count": 0,
            "adaptive_cancel_count": 0,
            "adaptive_frozen_count": 0,
            "adaptive_marketable_count": 0,
        }
        adaptive_threshold = self._adaptive_threshold(observation)
        cooldown_ticks = self.config.adaptive_execution.cooldown_ticks
        marketable_stage = self.config.adaptive_execution.marketable_stage
        max_reprice_count = self.config.adaptive_execution.max_reprice_count

        for order_id, meta in sorted(self.outstanding_orders.items()):
            if meta.get("order_type") != "adaptive":
                continue

            state = self._hydrate_adaptive_state(order_id, meta)
            if state is None:
                continue

            diagnostics["adaptive_live_count"] += 1
            age_ticks = max(0, tick - state.submission_tick)
            stage = self._adaptive_stage(age_ticks)
            state.escalation_stage = stage
            state.current_offset = self._adaptive_offset_for_age(state, age_ticks, stage)
            state.urgency_score = self._adaptive_urgency(age_ticks, stage)
            state.last_update_tick = tick
            self._update_adaptive_freeze_state(state, tick=tick, quote=observation["quote"])
            if state.freeze_active:
                diagnostics["adaptive_frozen_count"] += 1
            if stage >= marketable_stage:
                diagnostics["adaptive_marketable_count"] += 1

            state.live_desired_price = self._adaptive_desired_price(state, observation, stage)

            if self._adaptive_should_cancel(state, age_ticks=age_ticks, observation=observation):
                intents.append(self._adaptive_cancel_intent(order_id, state.side, tick, "adaptive_stale_cancel"))
                diagnostics["adaptive_cancel_count"] += 1
                continue

            price_delta = state.live_desired_price - state.current_working_price
            if abs(price_delta) < adaptive_threshold:
                continue
            if tick - state.last_reprice_tick < cooldown_ticks:
                continue

            move_toward_execution = is_move_toward_execution(state.side, price_delta)
            if state.freeze_active and not move_toward_execution:
                continue
            if state.repricing_count >= max_reprice_count and not move_toward_execution:
                continue

            reprice_fraction = self._adaptive_reprice_fraction(move_toward_execution=move_toward_execution, stage=stage)
            if stage >= marketable_stage and move_toward_execution:
                reprice_fraction = 1.0

            new_working_price = self._round_price(state.current_working_price + reprice_fraction * price_delta)
            if new_working_price == float(meta["limit_price"]):
                continue

            updated_state = replace(
                state,
                current_working_price=new_working_price,
                last_reprice_tick=tick,
                repricing_count=state.repricing_count + 1,
                last_update_tick=tick,
            )
            intents.append(self._adaptive_cancel_intent(order_id, state.side, tick, "adaptive_reprice"))
            intents.append(self._adaptive_replace_intent(updated_state, tick=tick))
            diagnostics["adaptive_reprice_count"] += 1

        return intents, diagnostics

    def _new_adaptive_order(
        self,
        *,
        order_id: str,
        side: str,
        quantity: int,
        tick: int,
        observation: dict[str, Any],
        buy_prob: float,
        placement_bias: float,
    ) -> OrderIntent:
        reference_price = self._reference_price(observation, mode=self.config.adaptive_execution.reference_price_mode)
        initial_offset = self._adaptive_initial_offset(side=side, buy_prob=buy_prob, placement_bias=placement_bias)
        working_price = self._round_price(desired_price(reference_price, side, initial_offset))
        state = AdaptiveOrderState(
            order_id=order_id,
            trader_id=self.participant_id,
            side=side,
            execution_style="adaptive",
            original_quantity=quantity,
            remaining_quantity=quantity,
            submission_tick=tick,
            reference_price_at_submission=reference_price,
            anchor_price=working_price,
            current_working_price=working_price,
            live_desired_price=working_price,
            initial_offset=initial_offset,
            current_offset=initial_offset,
            last_reprice_tick=tick,
            reference_price_mode=self.config.adaptive_execution.reference_price_mode,
            last_reference_price=reference_price,
            last_update_tick=tick,
        )
        return OrderIntent(
            order_id=order_id,
            owner_id=self.participant_id,
            side=side,
            quantity=quantity,
            order_type="adaptive",
            limit_price=working_price,
            created_tick=tick,
            metadata=adaptive_metadata(state, self._base_order_metadata("adaptive")),
        )

    def decide_action(self, observation: dict[str, Any]) -> tuple[list[OrderIntent], dict[str, Any]]:
        tick = int(observation["tick"])
        self.current_tick = tick
        self._release_cooldowns(tick)
        modifiers = self._modifier_payload(observation)
        distribution = dict(modifiers.get("distribution", {}) or {})

        intents: list[OrderIntent] = []
        diagnostics: dict[str, Any] = {
            "available_slots": self._available_slots(),
            "held_shares": self.held_shares,
            "reserved_sell_quantity": self.reserved_sell_quantity,
            "outstanding_order_count": len(self.outstanding_orders),
        }
        generated_cancel_count = 0

        adaptive_intents, adaptive_diagnostics = self._manage_adaptive_orders(observation)
        intents.extend(adaptive_intents)
        diagnostics.update(adaptive_diagnostics)
        generated_cancel_count += sum(1 for intent in adaptive_intents if intent.order_type == "cancel")

        if self.outstanding_orders and self.config.cancellation_probability > 0:
            owned_order_ids = sorted(
                order_id for order_id, meta in self.outstanding_orders.items() if meta.get("order_type") != "adaptive"
            )
            cancel_mask = self.rng.random(len(owned_order_ids)) < self.config.cancellation_probability if owned_order_ids else []
            for order_id, should_cancel in zip(owned_order_ids, cancel_mask, strict=True):
                if should_cancel:
                    meta = self.outstanding_orders[order_id]
                    intents.append(
                        OrderIntent(
                            order_id=order_id,
                            owner_id=self.participant_id,
                            side=meta["side"],
                            quantity=0,
                            order_type="cancel",
                            created_tick=tick,
                            metadata={"reason": "stochastic_cancel"},
                        )
                    )
                    generated_cancel_count += 1

        available_slots = self._available_slots()
        if available_slots <= 0:
            diagnostics["generated_cancel_count"] = generated_cancel_count
            diagnostics["generated_order_count"] = len(intents) - generated_cancel_count
            return intents, diagnostics

        action_probability_scale = float(distribution.get("action_probability_scale", 1.0) or 1.0)
        effective_action_probability = min(1.0, max(0.0, self.config.action_probability * action_probability_scale))
        action_count = int(self.rng.binomial(available_slots, effective_action_probability))
        buy_prob = self._sample_buy_probability(observation)
        event_state = observation.get("event_state", {})
        event_bias = float(modifiers.get("net_bias", event_state.get("net_bias", 0.0)) or 0.0)
        placement_bias = float(distribution.get("price_offset_bias", event_bias) or 0.0)
        quantity_scale = float(distribution.get("quantity_scale", 1.0) or 1.0)
        limit_reference_price = self._reference_price(observation, mode="mid_or_last")

        for _ in range(action_count):
            side, order_type = self._sample_side_and_type(buy_prob, observation)
            base_quantity = sample_int(self.config.order_size_distribution, self.rng, minimum=1)
            quantity = max(1, int(round(base_quantity * quantity_scale)))
            order_id = self._next_order_id()

            if order_type == "market":
                intent = OrderIntent(
                    order_id=order_id,
                    owner_id=self.participant_id,
                    side=side,
                    quantity=quantity,
                    order_type="market",
                    created_tick=tick,
                    metadata=self._base_order_metadata("market"),
                )
            elif order_type == "adaptive":
                intent = self._new_adaptive_order(
                    order_id=order_id,
                    side=side,
                    quantity=quantity,
                    tick=tick,
                    observation=observation,
                    buy_prob=buy_prob,
                    placement_bias=placement_bias,
                )
            else:
                limit_price = self._limit_price_for_new_order(
                    side=side,
                    buy_prob=buy_prob,
                    reference_price=limit_reference_price,
                    placement_bias=placement_bias,
                )
                intent = OrderIntent(
                    order_id=order_id,
                    owner_id=self.participant_id,
                    side=side,
                    quantity=quantity,
                    order_type="limit",
                    limit_price=limit_price,
                    created_tick=tick,
                    metadata=self._base_order_metadata("limit"),
                )

            intents.append(intent)
            self._schedule_cooldown(tick)

        diagnostics["generated_cancel_count"] = generated_cancel_count
        diagnostics["generated_order_count"] = len(intents) - generated_cancel_count
        diagnostics["effective_buy_probability"] = buy_prob
        diagnostics["effective_action_probability"] = effective_action_probability
        diagnostics["event_bias"] = event_bias
        diagnostics["price_offset_bias"] = placement_bias
        diagnostics["quantity_scale"] = quantity_scale
        diagnostics["modifier_terms"] = {
            "event_term": float(modifiers.get("event_term", 0.0) or 0.0),
            "return_feedback_term": float(modifiers.get("return_feedback_term", 0.0) or 0.0),
            "net_bias": event_bias,
        }
        diagnostics["current_value"] = event_state.get("current_value")
        diagnostics["expected_current_value"] = event_state.get("expected_current_value")
        return intents, diagnostics

    def update_after_execution(self, result: ExecutionBatchResult) -> None:
        for cancelled in result.cancelled_orders:
            self.outstanding_orders.pop(cancelled.order_id, None)
            if cancelled.side == "sell":
                self.reserved_sell_quantity = max(0, self.reserved_sell_quantity - int(cancelled.quantity))

        for rejection in result.rejections:
            self.outstanding_orders.pop(rejection.order_id, None)

        for fill in result.fills:
            if fill.buyer_id == self.participant_id:
                self.held_shares += fill.quantity
            if fill.seller_id == self.participant_id:
                self.held_shares -= fill.quantity

            passive_meta = self.outstanding_orders.get(fill.passive_order_id)
            if passive_meta is not None:
                passive_meta["remaining_quantity"] = max(0, int(passive_meta["remaining_quantity"]) - fill.quantity)
                if passive_meta["side"] == "sell":
                    self.reserved_sell_quantity = max(0, self.reserved_sell_quantity - fill.quantity)
                if passive_meta.get("order_type") == "adaptive":
                    state = self._hydrate_adaptive_state(fill.passive_order_id, passive_meta)
                else:
                    state = None
                if state is not None:
                    state.remaining_quantity = int(passive_meta["remaining_quantity"])
                    state.last_update_tick = fill.tick
                if passive_meta["remaining_quantity"] == 0:
                    self.outstanding_orders.pop(fill.passive_order_id, None)

        for resting in result.accepted_resting_orders:
            if resting.owner_id != self.participant_id:
                continue
            if resting.remaining_quantity <= 0:
                self.outstanding_orders.pop(resting.order_id, None)
                continue
            self.outstanding_orders[resting.order_id] = {
                "side": resting.side,
                "order_type": resting.order_type,
                "remaining_quantity": resting.remaining_quantity,
                "limit_price": resting.limit_price,
                "metadata": dict(resting.metadata),
            }
            if resting.order_type == "adaptive":
                state = load_adaptive_state(resting.metadata)
                if state is not None:
                    state.order_id = resting.order_id
                    state.trader_id = self.participant_id
                    state.remaining_quantity = int(resting.remaining_quantity)
                    state.current_working_price = float(resting.limit_price)
                    self.outstanding_orders[resting.order_id]["_adaptive_state"] = state
            if resting.side == "sell":
                self.reserved_sell_quantity += int(resting.remaining_quantity)

    def end_of_tick(self) -> dict[str, Any]:
        adaptive_orders, adaptive_frozen_count = self._adaptive_summary_rows(tick=self.current_tick)
        return {
            "held_shares": self.held_shares,
            "reserved_sell_quantity": self.reserved_sell_quantity,
            "outstanding_order_count": len(self.outstanding_orders),
            "cooldown_population": self.current_cooldown_population,
            "available_slots": self._available_slots(),
            "adaptive_order_count": len(adaptive_orders),
            "adaptive_frozen_count": adaptive_frozen_count,
            "adaptive_orders": adaptive_orders,
        }
