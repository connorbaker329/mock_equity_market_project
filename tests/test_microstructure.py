from __future__ import annotations

from market_model.config import MicrostructureConfig
from market_model.microstructure import (
    MicrostructureUpdateInput,
    compose_distribution_pipeline,
    initial_microstructure_state,
    reserve_activation_profile,
    update_microstructure_state,
)


def simple_book(bid_qty: float, ask_qty: float) -> dict:
    return {
        "bids": [{"price": 99.95, "quantity": bid_qty}],
        "asks": [{"price": 100.05, "quantity": ask_qty}],
    }


def simple_quote() -> dict:
    return {
        "best_bid": 99.95,
        "best_ask": 100.05,
        "midprice": 100.0,
        "last_trade_price": 100.0,
    }


def test_distribution_pipeline_soft_clips_additive_channels_and_preserves_stage_breakdown():
    config = MicrostructureConfig()
    pipeline = compose_distribution_pipeline(
        {"buy_probability_shift": 0.35, "price_offset_bias": 0.4, "action_probability_scale": 1.2, "quantity_scale": 1.1},
        momentum_component={
            "buy_probability_shift": 0.4,
            "price_offset_bias": 0.6,
            "market_order_ratio_shift": 0.5,
            "action_probability_scale": 1.5,
            "quantity_scale": 1.2,
        },
        crowding_component={
            "buy_probability_shift": 0.4,
            "price_offset_bias": 0.6,
            "market_order_ratio_shift": 0.4,
            "action_probability_scale": 1.5,
            "quantity_scale": 1.2,
        },
        squeeze_component={
            "buy_probability_shift": 0.4,
            "price_offset_bias": 0.6,
            "market_order_ratio_shift": 0.4,
            "action_probability_scale": 1.5,
            "quantity_scale": 1.2,
        },
        reserve_component={
            "buy_probability_shift": 0.4,
            "price_offset_bias": 0.6,
            "market_order_ratio_shift": 0.4,
            "action_probability_scale": 1.5,
            "quantity_scale": 1.2,
        },
        config=config,
    )

    assert set(pipeline) == {
        "base",
        "event_component",
        "momentum_component",
        "crowding_component",
        "squeeze_component",
        "reserve_component",
        "after_event",
        "after_momentum",
        "after_crowding",
        "after_squeeze",
        "final",
    }
    assert abs(pipeline["final"]["buy_probability_shift"]) <= config.max_buy_probability_shift
    assert abs(pipeline["final"]["price_offset_bias"]) <= config.max_price_offset_bias
    assert abs(pipeline["final"]["market_order_ratio_shift"]) <= config.max_market_order_ratio_shift
    assert pipeline["final"]["action_probability_scale"] <= config.max_action_scale
    assert pipeline["final"]["quantity_scale"] <= config.max_quantity_scale


def test_quiet_resolution_reduces_crowding_and_fragility_without_triggering_squeeze():
    config = MicrostructureConfig()
    previous = initial_microstructure_state(config)
    previous.short_crowding = 0.92
    previous.short_stress = 0.88
    previous.short_holding_cost = 0.9
    previous.liquidity_fragility = 0.82
    previous.reserve_distance_sell = 10.0
    previous.reserve_depth_sell = 24.0
    previous.available_sell_reserve = 14.0
    previous.recent_volatility = 0.95

    book = simple_book(160.0, 160.0)
    updated = update_microstructure_state(
        previous,
        update=MicrostructureUpdateInput(
            current_price=100.0,
            current_return=0.0,
            return_history=[0.0] * config.long_term_window,
            submitted_orders=[],
            pretrade_quote=simple_quote(),
            pretrade_book=book,
            posttrade_book=book,
            volume=0,
            trade_count=0,
        ),
        config=config,
    )

    assert updated.short_crowding < previous.short_crowding
    assert updated.short_stress < previous.short_stress
    assert updated.liquidity_fragility < previous.liquidity_fragility
    assert updated.reserve_distance_sell < previous.reserve_distance_sell
    assert updated.available_sell_reserve > previous.available_sell_reserve
    assert updated.short_squeeze_risk < 0.5


def test_reversal_recovers_opposite_side_reserve_faster_than_simple_stabilization():
    config = MicrostructureConfig()
    previous = initial_microstructure_state(config)
    previous.short_crowding = 0.9
    previous.short_stress = 0.82
    previous.short_holding_cost = 0.85
    previous.liquidity_fragility = 0.86
    previous.reserve_distance_sell = 11.0
    previous.reserve_depth_sell = 22.0
    previous.available_sell_reserve = 10.0

    book = simple_book(120.0, 100.0)
    stabilization = update_microstructure_state(
        previous,
        update=MicrostructureUpdateInput(
            current_price=100.0,
            current_return=0.0,
            return_history=[0.0] * config.long_term_window,
            submitted_orders=[],
            pretrade_quote=simple_quote(),
            pretrade_book=book,
            posttrade_book=book,
            volume=0,
            trade_count=0,
        ),
        config=config,
    )
    reversal = update_microstructure_state(
        previous,
        update=MicrostructureUpdateInput(
            current_price=102.0,
            current_return=0.02,
            return_history=[0.0] * (config.long_term_window - config.short_term_window) + [0.02] * config.short_term_window,
            submitted_orders=[],
            pretrade_quote=simple_quote(),
            pretrade_book=book,
            posttrade_book=book,
            volume=0,
            trade_count=0,
        ),
        config=config,
    )

    assert reversal.available_sell_reserve > stabilization.available_sell_reserve
    assert reversal.reserve_replenishment_sell > stabilization.reserve_replenishment_sell


def test_reserve_activation_requires_fragility_and_thin_opposite_depth_not_just_one_sided_flow():
    config = MicrostructureConfig()
    fragile = initial_microstructure_state(config)
    fragile.liquidity_fragility = 0.9
    fragile.buy_flow_persistence = 0.85
    fragile.short_squeeze_risk = 0.7

    calm = initial_microstructure_state(config)
    calm.liquidity_fragility = 0.1
    calm.buy_flow_persistence = 0.85
    calm.short_squeeze_risk = 0.7

    flow_summary = {
        "aggressive_buy_quantity": 100.0,
        "aggressive_sell_quantity": 0.0,
        "aggressive_buy_share": 1.0,
        "aggressive_sell_share": 0.0,
        "signed_aggressive_flow": 1.0,
    }

    thin_book = simple_book(120.0, 4.0)
    fragile_activation = reserve_activation_profile(
        fragile,
        book_snapshot=thin_book,
        quote=simple_quote(),
        flow_summary=flow_summary,
        config=config,
    )
    calm_activation = reserve_activation_profile(
        calm,
        book_snapshot=thin_book,
        quote=simple_quote(),
        flow_summary=flow_summary,
        config=config,
    )

    assert fragile_activation["sell_activation"] > 0.2
    assert calm_activation["sell_activation"] < 0.05
    assert fragile_activation["reserve_activation_intensity"] > calm_activation["reserve_activation_intensity"]
