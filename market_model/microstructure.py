from __future__ import annotations

from dataclasses import asdict, dataclass
import math
from typing import Any, Sequence

import numpy as np

from .config import MicrostructureConfig
from .types import OrderIntent


ADDITIVE_DISTRIBUTION_KEYS = (
    "buy_probability_shift",
    "price_offset_bias",
    "market_order_ratio_shift",
)
MULTIPLICATIVE_DISTRIBUTION_KEYS = (
    "action_probability_scale",
    "quantity_scale",
)


@dataclass(slots=True)
class AssetMicrostructureState:
    short_term_momentum: float = 0.0
    mid_term_momentum: float = 0.0
    long_term_momentum: float = 0.0
    short_term_drawup: float = 0.0
    short_term_drawdown: float = 0.0
    mid_term_drawup: float = 0.0
    mid_term_drawdown: float = 0.0
    recent_volatility: float = 0.0
    trend_acceleration: float = 0.0
    trend_deceleration: float = 0.0
    short_crowding: float = 0.0
    long_crowding: float = 0.0
    short_stress: float = 0.0
    long_stress: float = 0.0
    short_holding_cost: float = 0.0
    long_holding_cost: float = 0.0
    liquidity_fragility: float = 0.0
    reserve_depth_buy: float = 0.0
    reserve_depth_sell: float = 0.0
    reserve_distance_buy: float = 0.0
    reserve_distance_sell: float = 0.0
    reserve_replenishment_buy: float = 0.0
    reserve_replenishment_sell: float = 0.0
    available_buy_reserve: float = 0.0
    available_sell_reserve: float = 0.0
    reserve_activation_buy: float = 0.0
    reserve_activation_sell: float = 0.0
    reserve_activation_intensity: float = 0.0
    short_squeeze_risk: float = 0.0
    long_squeeze_risk: float = 0.0
    aggressive_buy_flow_ewma: float = 0.0
    aggressive_sell_flow_ewma: float = 0.0
    directional_flow_ewma: float = 0.0
    buy_flow_persistence: float = 0.0
    sell_flow_persistence: float = 0.0
    visible_near_depth_buy: float = 0.0
    visible_near_depth_sell: float = 0.0
    flow_imbalance: float = 0.0
    aggressive_flow_imbalance: float = 0.0
    reserve_buy_support: float = 0.0
    reserve_sell_support: float = 0.0
    trend_pressure: float = 0.0
    crowding_pressure: float = 0.0
    squeeze_pressure: float = 0.0
    reserve_pressure: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(slots=True)
class MicrostructureUpdateInput:
    current_price: float
    current_return: float
    return_history: Sequence[float]
    submitted_orders: Sequence[OrderIntent]
    pretrade_quote: dict[str, Any]
    pretrade_book: dict[str, Any]
    posttrade_book: dict[str, Any]
    volume: int
    trade_count: int
    flow_summary: dict[str, float] | None = None
    reserve_buy_filled: int = 0
    reserve_sell_filled: int = 0
    reserve_activation_buy: float = 0.0
    reserve_activation_sell: float = 0.0
    reserve_offered_buy: int = 0
    reserve_offered_sell: int = 0


def clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def smoothstep(value: float, start: float, end: float) -> float:
    if end <= start:
        return 1.0 if value >= end else 0.0
    scaled = clamp((value - start) / (end - start), 0.0, 1.0)
    return scaled * scaled * (3.0 - 2.0 * scaled)


def bounded_signal(value: float, scale: float, *, cap: float = 1.0) -> float:
    denominator = max(scale, 1e-9)
    return cap * math.tanh(value / denominator)


def ewma(previous: float, target: float, rate: float) -> float:
    return previous + clamp(rate, 0.0, 1.0) * (target - previous)


def neutral_distribution() -> dict[str, float]:
    return {
        "buy_probability_shift": 0.0,
        "price_offset_bias": 0.0,
        "market_order_ratio_shift": 0.0,
        "action_probability_scale": 1.0,
        "quantity_scale": 1.0,
    }


def initial_microstructure_state(config: MicrostructureConfig) -> AssetMicrostructureState:
    return AssetMicrostructureState(
        reserve_depth_buy=float(config.reserve_base_depth),
        reserve_depth_sell=float(config.reserve_base_depth),
        reserve_distance_buy=float(config.reserve_base_distance_ticks),
        reserve_distance_sell=float(config.reserve_base_distance_ticks),
        reserve_replenishment_buy=float(config.reserve_base_replenishment_rate),
        reserve_replenishment_sell=float(config.reserve_base_replenishment_rate),
        available_buy_reserve=float(config.reserve_base_depth),
        available_sell_reserve=float(config.reserve_base_depth),
        visible_near_depth_buy=float(config.reserve_base_depth),
        visible_near_depth_sell=float(config.reserve_base_depth),
    )


def normalize_distribution_payload(distribution: dict[str, Any] | None) -> dict[str, float]:
    normalized = neutral_distribution()
    payload = dict(distribution or {})
    for key in ADDITIVE_DISTRIBUTION_KEYS + MULTIPLICATIVE_DISTRIBUTION_KEYS:
        if key in payload:
            normalized[key] = float(payload[key] or 0.0) if key in ADDITIVE_DISTRIBUTION_KEYS else float(payload[key] or 1.0)
    return normalized


def merge_distribution(
    base: dict[str, float],
    component: dict[str, float],
    config: MicrostructureConfig,
) -> dict[str, float]:
    merged = dict(base)
    buy_cap = max(float(config.max_buy_probability_shift), 1e-9)
    offset_cap = max(float(config.max_price_offset_bias), 1e-9)
    market_cap = max(float(config.max_market_order_ratio_shift), 1e-9)

    for key, cap in (
        ("buy_probability_shift", buy_cap),
        ("price_offset_bias", offset_cap),
        ("market_order_ratio_shift", market_cap),
    ):
        merged[key] = cap * math.tanh((merged.get(key, 0.0) + float(component.get(key, 0.0) or 0.0)) / cap)

    merged["action_probability_scale"] = clamp(
        float(merged.get("action_probability_scale", 1.0) or 1.0)
        * float(component.get("action_probability_scale", 1.0) or 1.0),
        float(config.min_action_scale),
        float(config.max_action_scale),
    )
    merged["quantity_scale"] = clamp(
        float(merged.get("quantity_scale", 1.0) or 1.0)
        * float(component.get("quantity_scale", 1.0) or 1.0),
        float(config.min_quantity_scale),
        float(config.max_quantity_scale),
    )
    return merged


def compose_distribution_pipeline(
    event_distribution: dict[str, Any] | None,
    *,
    momentum_component: dict[str, float],
    crowding_component: dict[str, float],
    squeeze_component: dict[str, float],
    reserve_component: dict[str, float],
    config: MicrostructureConfig,
) -> dict[str, dict[str, float]]:
    base = neutral_distribution()
    event_component = normalize_distribution_payload(event_distribution)
    after_event = merge_distribution(base, event_component, config)
    after_momentum = merge_distribution(after_event, momentum_component, config)
    after_crowding = merge_distribution(after_momentum, crowding_component, config)
    after_squeeze = merge_distribution(after_crowding, squeeze_component, config)
    final_distribution = merge_distribution(after_squeeze, reserve_component, config)
    return {
        "base": base,
        "event_component": event_component,
        "momentum_component": dict(momentum_component),
        "crowding_component": dict(crowding_component),
        "squeeze_component": dict(squeeze_component),
        "reserve_component": dict(reserve_component),
        "after_event": after_event,
        "after_momentum": after_momentum,
        "after_crowding": after_crowding,
        "after_squeeze": after_squeeze,
        "final": final_distribution,
    }


def near_visible_depth(book_snapshot: dict[str, Any], side: str, levels: int) -> float:
    rows = book_snapshot.get("bids" if side == "buy" else "asks", []) or []
    return float(sum(float(row.get("quantity", 0.0) or 0.0) for row in rows[: max(1, levels)]))


def order_flow_summary(intents: list[OrderIntent], quote: dict[str, Any]) -> dict[str, float]:
    totals = {
        "buy_quantity": 0.0,
        "sell_quantity": 0.0,
        "aggressive_buy_quantity": 0.0,
        "aggressive_sell_quantity": 0.0,
    }
    best_bid = quote.get("best_bid")
    best_ask = quote.get("best_ask")

    for intent in intents:
        if intent.order_type == "cancel":
            continue
        quantity = float(intent.quantity)
        if intent.side == "buy":
            totals["buy_quantity"] += quantity
        else:
            totals["sell_quantity"] += quantity

        is_aggressive = False
        if intent.order_type == "market":
            is_aggressive = True
        elif intent.limit_price is not None:
            if intent.side == "buy" and best_ask is not None and float(intent.limit_price) >= float(best_ask):
                is_aggressive = True
            if intent.side == "sell" and best_bid is not None and float(intent.limit_price) <= float(best_bid):
                is_aggressive = True

        if not is_aggressive:
            continue
        if intent.side == "buy":
            totals["aggressive_buy_quantity"] += quantity
        else:
            totals["aggressive_sell_quantity"] += quantity

    total_quantity = totals["buy_quantity"] + totals["sell_quantity"]
    total_aggressive = totals["aggressive_buy_quantity"] + totals["aggressive_sell_quantity"]
    totals["signed_flow"] = 0.0 if total_quantity <= 0.0 else (totals["buy_quantity"] - totals["sell_quantity"]) / total_quantity
    totals["signed_aggressive_flow"] = (
        0.0
        if total_aggressive <= 0.0
        else (totals["aggressive_buy_quantity"] - totals["aggressive_sell_quantity"]) / total_aggressive
    )
    totals["aggressive_buy_share"] = 0.0 if total_aggressive <= 0.0 else totals["aggressive_buy_quantity"] / total_aggressive
    totals["aggressive_sell_share"] = 0.0 if total_aggressive <= 0.0 else totals["aggressive_sell_quantity"] / total_aggressive
    return totals


def reserve_activation_profile(
    state: AssetMicrostructureState,
    *,
    book_snapshot: dict[str, Any],
    quote: dict[str, Any],
    flow_summary: dict[str, float],
    config: MicrostructureConfig,
) -> dict[str, float]:
    del quote  # The current quote is already reflected in the book shape.
    near_buy_depth = near_visible_depth(book_snapshot, "buy", config.visible_depth_levels)
    near_sell_depth = near_visible_depth(book_snapshot, "sell", config.visible_depth_levels)
    depth_scale = max(float(config.reserve_base_depth), 1.0)
    thin_buy = 1.0 - clamp(near_buy_depth / depth_scale, 0.0, 1.0)
    thin_sell = 1.0 - clamp(near_sell_depth / depth_scale, 0.0, 1.0)

    fragility_gate = smoothstep(
        state.liquidity_fragility,
        float(config.reserve_activation_fragility_threshold) * 0.55,
        float(config.reserve_activation_fragility_threshold),
    )
    buy_persistence = max(float(flow_summary.get("aggressive_buy_share", 0.0) or 0.0), state.buy_flow_persistence)
    sell_persistence = max(float(flow_summary.get("aggressive_sell_share", 0.0) or 0.0), state.sell_flow_persistence)

    sell_activation = fragility_gate
    sell_activation *= smoothstep(
        buy_persistence,
        float(config.reserve_activation_flow_threshold) * 0.55,
        float(config.reserve_activation_flow_threshold),
    )
    sell_activation *= smoothstep(
        thin_sell,
        float(config.reserve_activation_depth_threshold) * 0.55,
        float(config.reserve_activation_depth_threshold),
    )
    sell_activation *= 0.65 + 0.35 * max(state.short_squeeze_risk, state.liquidity_fragility)

    buy_activation = fragility_gate
    buy_activation *= smoothstep(
        sell_persistence,
        float(config.reserve_activation_flow_threshold) * 0.55,
        float(config.reserve_activation_flow_threshold),
    )
    buy_activation *= smoothstep(
        thin_buy,
        float(config.reserve_activation_depth_threshold) * 0.55,
        float(config.reserve_activation_depth_threshold),
    )
    buy_activation *= 0.65 + 0.35 * max(state.long_squeeze_risk, state.liquidity_fragility)

    return {
        "buy_activation": clamp(buy_activation, 0.0, 1.0),
        "sell_activation": clamp(sell_activation, 0.0, 1.0),
        "reserve_activation_intensity": clamp(max(buy_activation, sell_activation), 0.0, 1.0),
        "near_buy_depth": near_buy_depth,
        "near_sell_depth": near_sell_depth,
        "thin_buy": thin_buy,
        "thin_sell": thin_sell,
    }


def compose_microstructure_overlay(
    state: AssetMicrostructureState,
    *,
    event_distribution: dict[str, Any] | None,
    config: MicrostructureConfig,
) -> dict[str, Any]:
    if not config.enabled:
        pipeline = compose_distribution_pipeline(
            event_distribution,
            momentum_component=neutral_distribution(),
            crowding_component=neutral_distribution(),
            squeeze_component=neutral_distribution(),
            reserve_component=neutral_distribution(),
            config=config,
        )
        return {
            "distribution": pipeline["final"],
            "distribution_pipeline": pipeline,
            "microstructure": state.to_dict(),
        }

    trend_pressure = bounded_signal(
        0.9 * state.short_term_momentum
        + 0.6 * state.mid_term_momentum
        + 0.35 * state.long_term_momentum
        + 0.25 * (state.trend_acceleration - state.trend_deceleration),
        1.0,
    )
    momentum_intensity = clamp(
        abs(trend_pressure) + 0.35 * state.recent_volatility + 0.2 * abs(state.trend_acceleration - state.trend_deceleration),
        0.0,
        1.6,
    )
    momentum_component = {
        "buy_probability_shift": trend_pressure * float(config.momentum_buy_shift_weight),
        "price_offset_bias": bounded_signal(trend_pressure + 0.45 * (state.trend_acceleration - state.trend_deceleration), 1.0)
        * float(config.momentum_price_offset_weight),
        "market_order_ratio_shift": trend_pressure * float(config.momentum_market_order_weight),
        "action_probability_scale": 1.0 + momentum_intensity * float(config.momentum_action_scale_weight),
        "quantity_scale": 1.0 + momentum_intensity * float(config.momentum_quantity_weight),
    }

    crowding_pressure = bounded_signal(state.short_holding_cost - state.long_holding_cost, 1.0)
    crowding_intensity = clamp(
        max(state.short_holding_cost, state.long_holding_cost)
        + 0.55 * max(state.short_stress, state.long_stress)
        + 0.25 * (state.short_crowding + state.long_crowding),
        0.0,
        1.7,
    )
    crowding_component = {
        "buy_probability_shift": crowding_pressure * float(config.crowding_buy_shift_weight),
        "price_offset_bias": crowding_pressure * float(config.crowding_price_offset_weight),
        "market_order_ratio_shift": crowding_pressure * float(config.crowding_market_order_weight),
        "action_probability_scale": 1.0 + crowding_intensity * float(config.crowding_action_scale_weight),
        "quantity_scale": 1.0 + crowding_intensity * float(config.crowding_quantity_weight),
    }

    squeeze_pressure = bounded_signal(state.short_squeeze_risk - state.long_squeeze_risk, 1.0)
    squeeze_intensity = clamp(
        max(state.short_squeeze_risk, state.long_squeeze_risk) + 0.35 * state.reserve_activation_intensity,
        0.0,
        1.8,
    )
    squeeze_component = {
        "buy_probability_shift": squeeze_pressure * float(config.squeeze_buy_shift_weight),
        "price_offset_bias": squeeze_pressure * float(config.squeeze_price_offset_weight),
        "market_order_ratio_shift": squeeze_pressure * float(config.squeeze_market_order_weight),
        "action_probability_scale": 1.0 + squeeze_intensity * float(config.squeeze_action_scale_weight),
        "quantity_scale": 1.0 + squeeze_intensity * float(config.squeeze_quantity_weight),
    }

    reserve_pressure = bounded_signal(
        (state.reserve_buy_support - state.reserve_sell_support)
        + 0.4 * (state.reserve_activation_buy - state.reserve_activation_sell),
        1.0,
    )
    reserve_intensity = clamp(
        max(state.reserve_buy_support, state.reserve_sell_support) + 0.4 * state.reserve_activation_intensity,
        0.0,
        1.5,
    )
    reserve_component = {
        "buy_probability_shift": reserve_pressure * float(config.reserve_buy_shift_weight),
        "price_offset_bias": reserve_pressure * float(config.reserve_price_offset_weight),
        "market_order_ratio_shift": reserve_pressure * float(config.reserve_market_order_weight),
        "action_probability_scale": 1.0 + reserve_intensity * float(config.reserve_action_scale_weight),
        "quantity_scale": 1.0 + reserve_intensity * float(config.reserve_quantity_weight),
    }

    pipeline = compose_distribution_pipeline(
        event_distribution,
        momentum_component=momentum_component,
        crowding_component=crowding_component,
        squeeze_component=squeeze_component,
        reserve_component=reserve_component,
        config=config,
    )
    payload = state.to_dict()
    payload["trend_pressure"] = trend_pressure
    payload["crowding_pressure"] = crowding_pressure
    payload["squeeze_pressure"] = squeeze_pressure
    payload["reserve_pressure"] = reserve_pressure
    return {
        "distribution": pipeline["final"],
        "distribution_pipeline": pipeline,
        "microstructure": payload,
    }


def update_microstructure_state(
    previous: AssetMicrostructureState,
    *,
    update: MicrostructureUpdateInput,
    config: MicrostructureConfig,
) -> AssetMicrostructureState:
    if not config.enabled:
        neutral = initial_microstructure_state(config)
        neutral.visible_near_depth_buy = near_visible_depth(update.posttrade_book, "buy", config.visible_depth_levels)
        neutral.visible_near_depth_sell = near_visible_depth(update.posttrade_book, "sell", config.visible_depth_levels)
        return neutral

    returns = list(update.return_history)
    short_window = returns[-config.short_term_window :]
    mid_window = returns[-config.mid_term_window :]
    long_window = returns[-config.long_term_window :]
    short_momentum = bounded_signal(float(np.mean(short_window)) if short_window else 0.0, config.momentum_normalization_scale)
    mid_momentum = bounded_signal(float(np.mean(mid_window)) if mid_window else 0.0, config.momentum_normalization_scale)
    long_momentum = bounded_signal(float(np.mean(long_window)) if long_window else 0.0, config.momentum_normalization_scale)
    short_drawup = bounded_signal(sum(max(value, 0.0) for value in short_window), config.momentum_normalization_scale * config.short_term_window)
    short_drawdown = bounded_signal(sum(max(-value, 0.0) for value in short_window), config.momentum_normalization_scale * config.short_term_window)
    mid_drawup = bounded_signal(sum(max(value, 0.0) for value in mid_window), config.momentum_normalization_scale * config.mid_term_window)
    mid_drawdown = bounded_signal(sum(max(-value, 0.0) for value in mid_window), config.momentum_normalization_scale * config.mid_term_window)
    recent_volatility = bounded_signal(
        float(np.std(mid_window if mid_window else returns)) if returns else 0.0,
        config.volatility_normalization_scale,
    )
    trend_acceleration = clamp(short_momentum - mid_momentum, 0.0, 1.0)
    trend_deceleration = clamp(mid_momentum - short_momentum, 0.0, 1.0)

    flow_summary = dict(update.flow_summary or order_flow_summary(list(update.submitted_orders), update.pretrade_quote))
    directional_flow_ewma = ewma(previous.directional_flow_ewma, float(flow_summary["signed_flow"]), config.flow_persistence_rate)
    aggressive_buy_flow_ewma = ewma(
        previous.aggressive_buy_flow_ewma,
        float(flow_summary["aggressive_buy_share"]),
        config.flow_persistence_rate,
    )
    aggressive_sell_flow_ewma = ewma(
        previous.aggressive_sell_flow_ewma,
        float(flow_summary["aggressive_sell_share"]),
        config.flow_persistence_rate,
    )
    buy_flow_persistence = ewma(
        previous.buy_flow_persistence,
        max(float(flow_summary["signed_aggressive_flow"]), 0.0),
        config.flow_persistence_rate,
    )
    sell_flow_persistence = ewma(
        previous.sell_flow_persistence,
        max(-float(flow_summary["signed_aggressive_flow"]), 0.0),
        config.flow_persistence_rate,
    )

    stabilization = clamp(
        1.0 - abs(short_momentum) / max(float(config.stabilization_band), 1e-9),
        0.0,
        1.0,
    )
    volatility_contraction = clamp(previous.recent_volatility - recent_volatility, 0.0, 1.0)
    quiet_resolution = clamp(
        0.45 * stabilization
        + 0.35 * (1.0 - recent_volatility)
        + 0.2 * volatility_contraction * (1.0 + float(config.volatility_contraction_weight)),
        0.0,
        1.4,
    )

    long_crowding_target = clamp(
        float(config.crowding_flow_weight) * max(directional_flow_ewma, 0.0)
        + float(config.crowding_trend_weight) * max(0.7 * short_momentum + 0.3 * mid_momentum, 0.0),
        0.0,
        1.0,
    )
    short_crowding_target = clamp(
        float(config.crowding_flow_weight) * max(-directional_flow_ewma, 0.0)
        + float(config.crowding_trend_weight) * max(-(0.7 * short_momentum + 0.3 * mid_momentum), 0.0),
        0.0,
        1.0,
    )
    long_crowding = clamp(
        ewma(previous.long_crowding, long_crowding_target, config.crowding_build_rate)
        - float(config.crowding_decay_rate)
        * (1.0 + quiet_resolution + trend_deceleration * (1.0 + float(config.trend_exhaustion_weight)))
        * previous.long_crowding,
        0.0,
        1.0,
    )
    short_crowding = clamp(
        ewma(previous.short_crowding, short_crowding_target, config.crowding_build_rate)
        - float(config.crowding_decay_rate)
        * (1.0 + quiet_resolution + trend_acceleration * (1.0 + float(config.trend_exhaustion_weight)))
        * previous.short_crowding,
        0.0,
        1.0,
    )

    short_adverse = clamp(
        float(config.stress_momentum_weight) * max(0.75 * short_momentum + 0.45 * mid_momentum, 0.0)
        + float(config.stress_draw_weight) * (0.65 * short_drawup + 0.35 * mid_drawup)
        + float(config.stress_volatility_weight) * recent_volatility,
        0.0,
        1.5,
    )
    long_adverse = clamp(
        float(config.stress_momentum_weight) * max(-(0.75 * short_momentum + 0.45 * mid_momentum), 0.0)
        + float(config.stress_draw_weight) * (0.65 * short_drawdown + 0.35 * mid_drawdown)
        + float(config.stress_volatility_weight) * recent_volatility,
        0.0,
        1.5,
    )
    short_stress_target = clamp(short_crowding * short_adverse, 0.0, 1.0)
    long_stress_target = clamp(long_crowding * long_adverse, 0.0, 1.0)
    short_stress = clamp(
        ewma(previous.short_stress, short_stress_target, config.stress_build_rate)
        - float(config.stress_decay_rate) * (1.0 + quiet_resolution) * previous.short_stress,
        0.0,
        1.0,
    )
    long_stress = clamp(
        ewma(previous.long_stress, long_stress_target, config.stress_build_rate)
        - float(config.stress_decay_rate) * (1.0 + quiet_resolution) * previous.long_stress,
        0.0,
        1.0,
    )

    short_holding_cost = clamp(
        math.tanh(
            float(config.holding_cost_scale)
            * (
                float(config.holding_cost_crowding_weight) * short_crowding
                + float(config.holding_cost_stress_weight) * short_stress
                + float(config.holding_cost_adverse_weight) * short_adverse
            )
        ),
        0.0,
        1.0,
    )
    long_holding_cost = clamp(
        math.tanh(
            float(config.holding_cost_scale)
            * (
                float(config.holding_cost_crowding_weight) * long_crowding
                + float(config.holding_cost_stress_weight) * long_stress
                + float(config.holding_cost_adverse_weight) * long_adverse
            )
        ),
        0.0,
        1.0,
    )

    near_buy_depth = near_visible_depth(update.posttrade_book, "buy", config.visible_depth_levels)
    near_sell_depth = near_visible_depth(update.posttrade_book, "sell", config.visible_depth_levels)
    depth_scale = max(float(config.reserve_base_depth), 1.0)
    thin_buy = 1.0 - clamp(near_buy_depth / depth_scale, 0.0, 1.0)
    thin_sell = 1.0 - clamp(near_sell_depth / depth_scale, 0.0, 1.0)
    one_sided_flow = clamp(
        0.6 * abs(float(flow_summary["signed_aggressive_flow"])) + 0.4 * abs(directional_flow_ewma),
        0.0,
        1.0,
    )
    thin_opposite = max(
        max(float(flow_summary["signed_aggressive_flow"]), 0.0) * thin_sell,
        max(-float(flow_summary["signed_aggressive_flow"]), 0.0) * thin_buy,
    )
    fragility_target = clamp(
        float(config.fragility_crowding_weight) * 0.5 * (long_crowding + short_crowding)
        + float(config.fragility_holding_cost_weight) * 0.5 * (long_holding_cost + short_holding_cost)
        + float(config.fragility_flow_weight) * one_sided_flow
        + float(config.fragility_depth_weight) * thin_opposite
        + float(config.fragility_volatility_weight) * recent_volatility,
        0.0,
        1.0,
    )
    fragility_decay_multiplier = 1.0 + quiet_resolution + volatility_contraction * float(config.volatility_contraction_weight)
    liquidity_fragility = clamp(
        ewma(previous.liquidity_fragility, fragility_target, config.fragility_build_rate)
        - float(config.fragility_decay_rate) * fragility_decay_multiplier * previous.liquidity_fragility,
        0.0,
        1.0,
    )

    short_squeeze_score = (
        float(config.squeeze_crowding_weight) * short_crowding
        + float(config.squeeze_stress_weight) * short_stress
        + float(config.squeeze_momentum_weight) * max(0.75 * short_momentum + 0.25 * mid_momentum, 0.0)
        + float(config.squeeze_flow_weight) * buy_flow_persistence
        + float(config.squeeze_depth_weight) * thin_sell
    )
    long_squeeze_score = (
        float(config.squeeze_crowding_weight) * long_crowding
        + float(config.squeeze_stress_weight) * long_stress
        + float(config.squeeze_momentum_weight) * max(-(0.75 * short_momentum + 0.25 * mid_momentum), 0.0)
        + float(config.squeeze_flow_weight) * sell_flow_persistence
        + float(config.squeeze_depth_weight) * thin_buy
    )
    short_squeeze_risk = smoothstep(short_squeeze_score, float(config.squeeze_threshold) * 0.72, float(config.squeeze_threshold))
    long_squeeze_risk = smoothstep(long_squeeze_score, float(config.squeeze_threshold) * 0.72, float(config.squeeze_threshold))

    buy_recovery = clamp(
        0.6 * quiet_resolution
        + 1.15 * float(config.reversal_response_weight) * max(-short_momentum, 0.0) * long_crowding,
        0.0,
        1.8,
    )
    sell_recovery = clamp(
        0.6 * quiet_resolution
        + 1.15 * float(config.reversal_response_weight) * max(short_momentum, 0.0) * short_crowding,
        0.0,
        1.8,
    )
    buy_side_fragility = clamp(
        liquidity_fragility + max(-directional_flow_ewma, 0.0) * 0.45 + long_squeeze_risk * 0.35 - buy_recovery * 0.45,
        0.0,
        1.5,
    )
    sell_side_fragility = clamp(
        liquidity_fragility + max(directional_flow_ewma, 0.0) * 0.45 + short_squeeze_risk * 0.35 - sell_recovery * 0.45,
        0.0,
        1.5,
    )

    reserve_distance_buy_target = clamp(
        float(config.reserve_base_distance_ticks)
        + buy_side_fragility * float(config.reserve_fragile_distance_widening_ticks)
        - buy_recovery * float(config.reserve_recovery_closeness_ticks),
        float(config.reserve_min_distance_ticks),
        float(config.reserve_base_distance_ticks) + float(config.reserve_fragile_distance_widening_ticks),
    )
    reserve_distance_sell_target = clamp(
        float(config.reserve_base_distance_ticks)
        + sell_side_fragility * float(config.reserve_fragile_distance_widening_ticks)
        - sell_recovery * float(config.reserve_recovery_closeness_ticks),
        float(config.reserve_min_distance_ticks),
        float(config.reserve_base_distance_ticks) + float(config.reserve_fragile_distance_widening_ticks),
    )
    reserve_depth_buy_target = clamp(
        float(config.reserve_base_depth)
        - buy_side_fragility * float(config.reserve_fragile_depth_thinning)
        + buy_recovery * float(config.reserve_recovery_depth_bonus),
        float(config.reserve_depth_min),
        float(config.reserve_depth_max),
    )
    reserve_depth_sell_target = clamp(
        float(config.reserve_base_depth)
        - sell_side_fragility * float(config.reserve_fragile_depth_thinning)
        + sell_recovery * float(config.reserve_recovery_depth_bonus),
        float(config.reserve_depth_min),
        float(config.reserve_depth_max),
    )
    reserve_replenishment_buy = clamp(
        float(config.reserve_base_replenishment_rate) + buy_recovery * float(config.reserve_reversal_replenishment_bonus),
        0.0,
        1.0,
    )
    reserve_replenishment_sell = clamp(
        float(config.reserve_base_replenishment_rate) + sell_recovery * float(config.reserve_reversal_replenishment_bonus),
        0.0,
        1.0,
    )

    reserve_depth_buy = ewma(previous.reserve_depth_buy, reserve_depth_buy_target, config.reserve_depth_adjustment_rate)
    reserve_depth_sell = ewma(previous.reserve_depth_sell, reserve_depth_sell_target, config.reserve_depth_adjustment_rate)
    reserve_distance_buy = ewma(previous.reserve_distance_buy, reserve_distance_buy_target, config.reserve_distance_adjustment_rate)
    reserve_distance_sell = ewma(previous.reserve_distance_sell, reserve_distance_sell_target, config.reserve_distance_adjustment_rate)

    available_buy_after_fills = max(previous.available_buy_reserve - float(update.reserve_buy_filled), 0.0)
    available_sell_after_fills = max(previous.available_sell_reserve - float(update.reserve_sell_filled), 0.0)
    available_buy_reserve = clamp(
        available_buy_after_fills + reserve_replenishment_buy * max(reserve_depth_buy - available_buy_after_fills, 0.0),
        0.0,
        reserve_depth_buy,
    )
    available_sell_reserve = clamp(
        available_sell_after_fills + reserve_replenishment_sell * max(reserve_depth_sell - available_sell_after_fills, 0.0),
        0.0,
        reserve_depth_sell,
    )

    distance_scale = max(
        float(config.reserve_base_distance_ticks) + float(config.reserve_fragile_distance_widening_ticks),
        1.0,
    )
    reserve_buy_support = clamp(
        (available_buy_reserve / max(float(config.reserve_depth_max), 1.0))
        * (1.0 - clamp(reserve_distance_buy / distance_scale, 0.0, 1.0)),
        0.0,
        1.0,
    )
    reserve_sell_support = clamp(
        (available_sell_reserve / max(float(config.reserve_depth_max), 1.0))
        * (1.0 - clamp(reserve_distance_sell / distance_scale, 0.0, 1.0)),
        0.0,
        1.0,
    )

    reserve_activation_buy = ewma(previous.reserve_activation_buy, float(update.reserve_activation_buy), config.reserve_activation_memory)
    reserve_activation_sell = ewma(previous.reserve_activation_sell, float(update.reserve_activation_sell), config.reserve_activation_memory)
    reserve_activation_intensity = clamp(max(reserve_activation_buy, reserve_activation_sell), 0.0, 1.0)

    trend_pressure = bounded_signal(
        0.9 * short_momentum + 0.6 * mid_momentum + 0.35 * long_momentum + 0.25 * (trend_acceleration - trend_deceleration),
        1.0,
    )
    crowding_pressure = bounded_signal(short_holding_cost - long_holding_cost, 1.0)
    squeeze_pressure = bounded_signal(short_squeeze_risk - long_squeeze_risk, 1.0)
    reserve_pressure = bounded_signal(
        (reserve_buy_support - reserve_sell_support) + 0.4 * (reserve_activation_buy - reserve_activation_sell),
        1.0,
    )

    return AssetMicrostructureState(
        short_term_momentum=short_momentum,
        mid_term_momentum=mid_momentum,
        long_term_momentum=long_momentum,
        short_term_drawup=short_drawup,
        short_term_drawdown=short_drawdown,
        mid_term_drawup=mid_drawup,
        mid_term_drawdown=mid_drawdown,
        recent_volatility=recent_volatility,
        trend_acceleration=trend_acceleration,
        trend_deceleration=trend_deceleration,
        short_crowding=short_crowding,
        long_crowding=long_crowding,
        short_stress=short_stress,
        long_stress=long_stress,
        short_holding_cost=short_holding_cost,
        long_holding_cost=long_holding_cost,
        liquidity_fragility=liquidity_fragility,
        reserve_depth_buy=reserve_depth_buy,
        reserve_depth_sell=reserve_depth_sell,
        reserve_distance_buy=reserve_distance_buy,
        reserve_distance_sell=reserve_distance_sell,
        reserve_replenishment_buy=reserve_replenishment_buy,
        reserve_replenishment_sell=reserve_replenishment_sell,
        available_buy_reserve=available_buy_reserve,
        available_sell_reserve=available_sell_reserve,
        reserve_activation_buy=reserve_activation_buy,
        reserve_activation_sell=reserve_activation_sell,
        reserve_activation_intensity=reserve_activation_intensity,
        short_squeeze_risk=short_squeeze_risk,
        long_squeeze_risk=long_squeeze_risk,
        aggressive_buy_flow_ewma=aggressive_buy_flow_ewma,
        aggressive_sell_flow_ewma=aggressive_sell_flow_ewma,
        directional_flow_ewma=directional_flow_ewma,
        buy_flow_persistence=buy_flow_persistence,
        sell_flow_persistence=sell_flow_persistence,
        visible_near_depth_buy=near_buy_depth,
        visible_near_depth_sell=near_sell_depth,
        flow_imbalance=float(flow_summary["signed_flow"]),
        aggressive_flow_imbalance=float(flow_summary["signed_aggressive_flow"]),
        reserve_buy_support=reserve_buy_support,
        reserve_sell_support=reserve_sell_support,
        trend_pressure=trend_pressure,
        crowding_pressure=crowding_pressure,
        squeeze_pressure=squeeze_pressure,
        reserve_pressure=reserve_pressure,
    )
