from __future__ import annotations

import json

import numpy as np
import pytest

from app import SimulationController
from market_model import MarketHierarchy, MarketHierarchyConfig, MarketSimulation
from market_model.adaptive import AdaptiveOrderState, adaptive_metadata
from market_model.config import DistributionSpec
from market_model.distributions import sample
from market_model.events import ActiveEventState
from market_model.execution import OrderBook
from market_model.participants import RandomParticipantPool
from market_model.types import OrderIntent


def extract_price_path(config: dict) -> list[float]:
    sim = MarketSimulation(config)
    sim.run()
    return [row["last_price"] for row in sim.current_state()["history"]]


def test_fixed_seed_replay_is_identical():
    config = {"rng_seed": 123, "n_ticks": 100}
    path_a = extract_price_path(config)
    path_b = extract_price_path(config)
    assert path_a == path_b


def test_price_floor_holds_under_unbounded_inventory():
    sim = MarketSimulation({"rng_seed": 9, "n_ticks": 120, "bootstrap_book_levels": 0})
    sim.run()
    state = sim.current_state()
    for row in state["history"]:
        assert row["last_price"] >= 1.0


def test_higher_action_probability_increases_average_volume():
    low = MarketSimulation({"rng_seed": 17, "n_ticks": 150, "action_probability": 0.05})
    high = MarketSimulation({"rng_seed": 17, "n_ticks": 150, "action_probability": 0.35})
    low.run()
    high.run()
    low_avg = sum(row["volume"] for row in low.current_state()["history"]) / 150
    high_avg = sum(row["volume"] for row in high.current_state()["history"]) / 150
    assert high_avg > low_avg


def test_zero_tick_limit_runs_continuously_when_steps_are_supplied():
    sim = MarketSimulation({"rng_seed": 21, "n_ticks": 0})
    state = sim.run(steps=5)
    assert state["tick"] == 5
    assert state["done"] is False
    assert sim.current_state()["remaining_ticks"] is None


def test_market_config_drops_trend_and_mean_reversion_controls():
    config = MarketSimulation({"rng_seed": 7, "n_ticks": 1}).config.to_dict()
    assert "trend_strength" not in config
    assert "mean_reversion_strength" not in config
    assert "event_model" in config


def test_legacy_config_builds_default_single_asset_hierarchy():
    config = MarketSimulation({"rng_seed": 7, "starting_price": 123.0, "n_ticks": 0}).config
    hierarchy = config.hierarchy
    node_map = hierarchy.node_by_id()

    assert hierarchy.primary_asset_id == "asset.mock"
    assert [node.type for node in hierarchy.nodes] == ["market", "sector", "industry", "asset"]
    assert node_map["asset.mock"].initial_value == 123.0
    assert node_map["market.default"].initial_value == 123.0


def test_hierarchy_traversal_helpers_and_membership_mapping_cover_custom_tree():
    hierarchy = MarketHierarchy(
        MarketHierarchyConfig.from_dict(
            {
                "primary_asset_id": "asset.alpha",
                "nodes": [
                    {"id": "market.us", "name": "US Market", "type": "market"},
                    {"id": "sector.tech", "name": "Technology", "type": "sector", "parent_id": "market.us"},
                    {"id": "industry.software", "name": "Software", "type": "industry", "parent_id": "sector.tech"},
                    {"id": "asset.alpha", "name": "Alpha", "type": "asset", "parent_id": "industry.software", "initial_value": 110.0},
                    {"id": "asset.beta", "name": "Beta", "type": "asset", "parent_id": "industry.software", "initial_value": 95.0},
                ],
            }
        )
    )

    assert hierarchy.get_parent("sector.tech").id == "market.us"
    assert [node.id for node in hierarchy.get_children("industry.software")] == ["asset.alpha", "asset.beta"]
    assert [node.id for node in hierarchy.get_ancestors("asset.alpha")] == ["industry.software", "sector.tech", "market.us"]
    assert [node.id for node in hierarchy.get_descendants("market.us")] == [
        "sector.tech",
        "industry.software",
        "asset.alpha",
        "asset.beta",
    ]
    assert [node.id for node in hierarchy.get_assets_under_node("sector.tech")] == ["asset.alpha", "asset.beta"]
    assert hierarchy.asset_membership["asset.alpha"] == {
        "asset_id": "asset.alpha",
        "industry_id": "industry.software",
        "sector_id": "sector.tech",
        "market_id": "market.us",
    }


def test_order_book_snapshot_includes_depth_and_fill_progress():
    book = OrderBook(min_tick=0.05, price_floor=1.0, last_trade_price=100.0)
    book.submit_orders(
        [
            OrderIntent(
                order_id="B1",
                owner_id="buyer",
                side="buy",
                quantity=10,
                order_type="limit",
                limit_price=100.0,
                created_tick=1,
            )
        ],
        tick=1,
    )
    result = book.submit_orders(
        [
            OrderIntent(
                order_id="S1",
                owner_id="seller",
                side="sell",
                quantity=4,
                order_type="market",
                created_tick=2,
            )
        ],
        tick=2,
    )

    assert result.book_snapshot["bids"][0]["quantity"] == 6
    assert result.book_snapshot["bids"][0]["cumulative_quantity"] == 6
    resting = result.book_snapshot["bid_levels"][0]["orders"][0]
    assert resting["order_id"] == "B1"
    assert resting["order_type"] == "limit"
    assert resting["original_quantity"] == 10
    assert resting["filled_quantity"] == 4
    assert resting["remaining_quantity"] == 6
    assert resting["queue_position"] == 1
    assert result.level_transitions == []


def test_order_book_snapshot_preserves_adaptive_style_and_state():
    book = OrderBook(min_tick=0.05, price_floor=1.0, last_trade_price=100.0)
    adaptive_state = AdaptiveOrderState(
        order_id="A1",
        trader_id="buyer",
        side="buy",
        execution_style="adaptive",
        original_quantity=12,
        remaining_quantity=12,
        submission_tick=1,
        reference_price_at_submission=100.0,
        anchor_price=99.0,
        current_working_price=99.0,
        live_desired_price=99.4,
        initial_offset=0.01,
        current_offset=0.009,
        last_reprice_tick=1,
        repricing_count=2,
        escalation_stage=1,
    )
    result = book.submit_orders(
        [
            OrderIntent(
                order_id="A1",
                owner_id="buyer",
                side="buy",
                quantity=12,
                order_type="adaptive",
                limit_price=99.0,
                created_tick=1,
                metadata=adaptive_metadata(adaptive_state, {"generated_by": "test", "execution_style": "adaptive"}),
            )
        ],
        tick=1,
    )

    resting = result.book_snapshot["bid_levels"][0]["orders"][0]
    assert resting["order_type"] == "adaptive"
    assert resting["anchor_price"] == 99.0
    assert resting["live_desired_price"] == 99.4
    assert resting["repricing_count"] == 2
    assert resting["adaptive_state"]["execution_style"] == "adaptive"


def test_bootstrap_refresh_keeps_two_sided_book_available():
    sim = MarketSimulation({"rng_seed": 7, "n_ticks": 0, "bootstrap_book_levels": 8})
    for _ in range(120):
        state = sim.world_step()
        assert state["book"]["bids"]
        assert state["book"]["asks"]


def test_bootstrap_free_market_runs_with_unbounded_positions():
    sim = MarketSimulation({"rng_seed": 7, "n_ticks": 0, "bootstrap_book_levels": 0})
    for _ in range(120):
        sim.world_step()
    state = sim.current_state(history_limit=120)
    recent_orders = state["recent_orders"]
    assert any(row["side"] == "sell" and row["order_type"] == "limit" for row in recent_orders)
    assert any(row["side"] == "buy" and row["order_type"] == "limit" for row in recent_orders)
    assert any(row["side"] == "sell" and row["order_type"] == "market" for row in recent_orders)
    assert any(row["side"] == "buy" and row["order_type"] == "market" for row in recent_orders)


def test_adaptive_style_is_selected_through_same_submission_path_when_enabled():
    sim = MarketSimulation(
        {
            "rng_seed": 7,
            "n_ticks": 0,
            "market_order_ratio": 0.0,
            "adaptive_order_ratio": 1.0,
            "action_probability": 0.35,
            "bootstrap_book_levels": 6,
        }
    )
    for _ in range(12):
        sim.world_step()

    state = sim.current_state(history_limit=80)
    assert any(row["order_type"] == "adaptive" for row in state["recent_orders"])
    assert "adaptive_orders" in state["participant_state"]


def test_adaptive_orders_reprice_statefully_with_cancel_replace():
    pool = RandomParticipantPool(
        config=MarketSimulation(
            {
                "rng_seed": 9,
                "n_ticks": 0,
                "action_probability": 0.0,
                "cancellation_probability": 0.0,
                "market_order_ratio": 0.0,
                "adaptive_order_ratio": 1.0,
                "adaptive_execution": {
                    "cooldown_ticks": 1,
                    "hysteresis_ticks": 0.0,
                    "hysteresis_spread_weight": 0.0,
                    "hysteresis_volatility_weight": 0.0,
                    "freeze_distance_ticks": 0.5,
                    "marketable_stage": 3,
                    "hard_cancel_age": 0,
                },
            }
        ).config,
        rng=np.random.default_rng(9),
        participant_id="adaptive_pool",
    )
    state = AdaptiveOrderState(
        order_id="A1",
        trader_id="adaptive_pool",
        side="buy",
        execution_style="adaptive",
        original_quantity=10,
        remaining_quantity=10,
        submission_tick=1,
        reference_price_at_submission=100.0,
        anchor_price=99.0,
        current_working_price=99.0,
        live_desired_price=99.0,
        initial_offset=0.01,
        current_offset=0.01,
        last_reprice_tick=1,
    )
    pool.outstanding_orders["A1"] = {
        "side": "buy",
        "order_type": "adaptive",
        "remaining_quantity": 10,
        "limit_price": 99.0,
        "metadata": adaptive_metadata(state, {"generated_by": "test", "execution_style": "adaptive"}),
    }

    intents, diagnostics = pool.decide_action(
        {
            "tick": 4,
            "quote": {
                "best_bid": 99.7,
                "best_ask": 100.7,
                "midprice": 100.2,
                "spread": 1.0,
                "last_trade_price": 100.1,
            },
            "last_price": 100.1,
            "statistics": {"realized_volatility": 0.0},
            "event_state": {"net_bias": 0.0},
        }
    )

    adaptive_replacements = [intent for intent in intents if intent.order_type == "adaptive"]
    adaptive_cancels = [intent for intent in intents if intent.order_type == "cancel"]
    assert len(adaptive_cancels) == 1
    assert len(adaptive_replacements) == 1
    assert adaptive_cancels[0].order_id == "A1"
    assert adaptive_replacements[0].order_id == "A1"
    assert adaptive_replacements[0].limit_price > 99.0
    assert diagnostics["adaptive_reprice_count"] == 1


def test_adaptive_freeze_blocks_repricing_away_from_execution():
    pool = RandomParticipantPool(
        config=MarketSimulation(
            {
                "rng_seed": 11,
                "n_ticks": 0,
                "action_probability": 0.0,
                "cancellation_probability": 0.0,
                "market_order_ratio": 0.0,
                "adaptive_order_ratio": 1.0,
                "adaptive_execution": {
                    "cooldown_ticks": 1,
                    "hysteresis_ticks": 0.0,
                    "hysteresis_spread_weight": 0.0,
                    "hysteresis_volatility_weight": 0.0,
                    "freeze_distance_ticks": 2.0,
                    "freeze_min_ticks": 0,
                    "marketable_stage": 5,
                    "hard_cancel_age": 0,
                },
            }
        ).config,
        rng=np.random.default_rng(11),
        participant_id="adaptive_pool",
    )
    state = AdaptiveOrderState(
        order_id="A2",
        trader_id="adaptive_pool",
        side="buy",
        execution_style="adaptive",
        original_quantity=8,
        remaining_quantity=8,
        submission_tick=1,
        reference_price_at_submission=100.0,
        anchor_price=100.0,
        current_working_price=100.0,
        live_desired_price=100.0,
        initial_offset=0.01,
        current_offset=0.01,
        last_reprice_tick=1,
    )
    pool.outstanding_orders["A2"] = {
        "side": "buy",
        "order_type": "adaptive",
        "remaining_quantity": 8,
        "limit_price": 100.0,
        "metadata": adaptive_metadata(state, {"generated_by": "test", "execution_style": "adaptive"}),
    }

    intents, diagnostics = pool.decide_action(
        {
            "tick": 4,
            "quote": {
                "best_bid": 99.95,
                "best_ask": 100.05,
                "midprice": 99.0,
                "spread": 0.10,
                "last_trade_price": 99.0,
            },
            "last_price": 99.0,
            "statistics": {"realized_volatility": 0.0},
            "event_state": {"net_bias": 0.0},
        }
    )

    assert intents == []
    assert diagnostics["adaptive_frozen_count"] == 1
    assert pool.end_of_tick()["adaptive_orders"][0]["freeze_active"] is True


def test_fully_filled_same_tick_resting_orders_do_not_linger_in_outstanding_registry():
    sim = MarketSimulation({"rng_seed": 7, "n_ticks": 0})
    for _ in range(5):
        sim.world_step()
    assert all(meta["remaining_quantity"] > 0 for meta in sim.participants.outstanding_orders.values())


def test_delta_state_includes_focused_recent_cancellations_channel():
    sim = MarketSimulation({"rng_seed": 7, "n_ticks": 0})
    sim.world_step()
    delta = sim.delta_state(since_tick=0, focus_asset_id="asset.mock")
    assert "focused_recent_cancellations" in delta
    assert isinstance(delta["focused_recent_cancellations"], list)


def test_buy_probability_skews_offset_distribution_by_side_for_weibull():
    rng = np.random.default_rng(19)
    spec = DistributionSpec(
        kind="weibull_float",
        params={"low": 0.05, "scale": 0.4, "shape": 1.2, "max": 3.0, "buy_probability_skew": 2.0},
    )
    buy_samples = [sample(spec, rng, context={"side": "buy", "buy_probability": 0.8}) for _ in range(2500)]
    sell_samples = [sample(spec, rng, context={"side": "sell", "buy_probability": 0.8}) for _ in range(2500)]
    assert float(np.mean(buy_samples)) < float(np.mean(sell_samples))


def test_level_transitions_mark_first_open_and_last_cancel():
    book = OrderBook(min_tick=0.05, price_floor=1.0, last_trade_price=100.0)
    opened = book.submit_orders(
        [
            OrderIntent(
                order_id="S-L1",
                owner_id="seller",
                side="sell",
                quantity=7,
                order_type="limit",
                limit_price=101.0,
                created_tick=1,
            )
        ],
        tick=1,
    )
    assert opened.level_transitions == [
        {
            "event": "opened",
            "tick": 1,
            "side": "sell",
            "price": 101.0,
            "quantity": 7,
            "bootstrap": False,
        }
    ]

    closed = book.submit_orders(
        [
            OrderIntent(
                order_id="S-L1",
                owner_id="seller",
                side="sell",
                quantity=0,
                order_type="cancel",
                created_tick=2,
            )
        ],
        tick=2,
    )
    assert closed.level_transitions == [
        {
            "event": "closed",
            "tick": 2,
            "side": "sell",
            "price": 101.0,
            "quantity": 7,
            "reason": "cancel",
            "bootstrap": False,
        }
    ]


def test_current_state_exposes_recent_level_sessions():
    sim = MarketSimulation({"rng_seed": 7, "n_ticks": 0})
    for _ in range(15):
        sim.world_step()
    state = sim.current_state(history_limit=15)
    assert "level_sessions" in state
    assert isinstance(state["level_sessions"], list)
    assert "order_sessions_by_asset" in state
    assert isinstance(state["order_sessions_by_asset"], dict)
    assert "recent_orders" in state
    assert isinstance(state["recent_orders"], list)
    assert "event_state" in state
    assert "current_value" in state["event_state"]


def test_order_sessions_close_on_full_fill_and_track_partial_fill_until_terminal():
    sim = MarketSimulation({"rng_seed": 7, "n_ticks": 0})
    asset_context = sim.asset.public_snapshot()
    base_context = {
        "asset_id": asset_context["asset_id"],
        "display_name": asset_context["display_name"],
        "node_id": asset_context["node_id"],
        "market_id": asset_context["market_id"],
        "sector_id": asset_context["sector_id"],
        "industry_id": asset_context["industry_id"],
    }

    sim.tick = 7
    sim.logger.order_log = [
        {
            "tick": 1,
            "order_id": "L1",
            "owner_id": "buyer",
            "side": "buy",
            "quantity": 10,
            "order_type": "limit",
            "limit_price": 100.0,
            "metadata": {},
            **base_context,
        },
        {
            "tick": 2,
            "order_id": "A1",
            "owner_id": "seller",
            "side": "sell",
            "quantity": 8,
            "order_type": "adaptive",
            "limit_price": 101.0,
            "metadata": {},
            **base_context,
        },
    ]
    sim.logger.trade_log = [
        {
            "tick": 3,
            "trade_id": "T1",
            "price": 100.0,
            "quantity": 4,
            "buy_order_id": "L1",
            "sell_order_id": "X1",
            "buyer_id": "buyer",
            "seller_id": "seller_a",
            "aggressor_order_id": "X1",
            "passive_order_id": "L1",
            **base_context,
        },
        {
            "tick": 5,
            "trade_id": "T2",
            "price": 100.0,
            "quantity": 6,
            "buy_order_id": "L1",
            "sell_order_id": "X2",
            "buyer_id": "buyer",
            "seller_id": "seller_b",
            "aggressor_order_id": "X2",
            "passive_order_id": "L1",
            **base_context,
        },
        {
            "tick": 4,
            "trade_id": "T3",
            "price": 101.0,
            "quantity": 3,
            "buy_order_id": "Y1",
            "sell_order_id": "A1",
            "buyer_id": "buyer_c",
            "seller_id": "seller",
            "aggressor_order_id": "Y1",
            "passive_order_id": "A1",
            **base_context,
        },
    ]

    sessions = sim._visible_order_sessions_for_asset("asset.mock", min_visible_tick=0)
    by_order_id = {session["order_id"]: session for session in sessions}

    assert by_order_id["L1"]["status"] == "filled"
    assert by_order_id["L1"]["start_tick"] == 1
    assert by_order_id["L1"]["end_tick"] == 5
    assert by_order_id["L1"]["filled_quantity"] == 10
    assert by_order_id["L1"]["remaining_quantity"] == 0

    assert by_order_id["A1"]["status"] == "active"
    assert by_order_id["A1"]["start_tick"] == 2
    assert by_order_id["A1"]["end_tick"] is None
    assert by_order_id["A1"]["filled_quantity"] == 3
    assert by_order_id["A1"]["remaining_quantity"] == 5


def test_order_sessions_split_repriced_adaptive_reuse_into_cancel_and_replacement_segments():
    sim = MarketSimulation({"rng_seed": 7, "n_ticks": 0})
    asset_context = sim.asset.public_snapshot()
    base_context = {
        "asset_id": asset_context["asset_id"],
        "display_name": asset_context["display_name"],
        "node_id": asset_context["node_id"],
        "market_id": asset_context["market_id"],
        "sector_id": asset_context["sector_id"],
        "industry_id": asset_context["industry_id"],
    }

    sim.tick = 8
    sim.logger.order_log = [
        {
            "tick": 2,
            "order_id": "A1",
            "owner_id": "buyer",
            "side": "buy",
            "quantity": 10,
            "order_type": "adaptive",
            "limit_price": 99.0,
            "metadata": {},
            **base_context,
        },
        {
            "tick": 5,
            "order_id": "A1",
            "owner_id": "buyer",
            "side": "buy",
            "quantity": 10,
            "order_type": "adaptive",
            "limit_price": 99.5,
            "metadata": {},
            **base_context,
        },
    ]
    sim.logger.cancel_log = [
        {
            "tick": 5,
            "order_id": "A1",
            "owner_id": "buyer",
            "side": "buy",
            "price": 99.0,
            "quantity": 10,
            "metadata": {"reason": "adaptive_reprice"},
            **base_context,
        }
    ]

    sessions = sim._visible_order_sessions_for_asset("asset.mock", min_visible_tick=0)

    assert len(sessions) == 2
    assert sessions[0]["order_id"] == "A1"
    assert sessions[0]["price"] == 99.0
    assert sessions[0]["start_tick"] == 2
    assert sessions[0]["end_tick"] == 5
    assert sessions[0]["status"] == "replaced"

    assert sessions[1]["order_id"] == "A1"
    assert sessions[1]["price"] == 99.5
    assert sessions[1]["start_tick"] == 5
    assert sessions[1]["end_tick"] is None
    assert sessions[1]["status"] == "active"


def test_current_state_exposes_hierarchy_nodes_and_primary_asset_membership():
    sim = MarketSimulation({"rng_seed": 7, "n_ticks": 0})
    for _ in range(5):
        sim.world_step()

    state = sim.current_state(history_limit=5)
    hierarchy = state["hierarchy"]
    nodes = {node["id"]: node for node in hierarchy["nodes"]}
    node_event_states = state["event_state"]["node_event_states"]

    assert hierarchy["primary_asset_id"] == "asset.mock"
    assert state["snapshot"]["asset"]["node_id"] == "asset.mock"
    assert nodes["asset.mock"]["simulation_state"]["current_value"] == state["snapshot"]["last_price"]
    assert nodes["market.default"]["simulation_state"]["current_value"] == state["snapshot"]["last_price"]
    assert (
        nodes["market.default"]["simulation_state"]["active_modifier_summary"]["event_anchor_value"]
        == node_event_states["market.default"]["current_value"]
    )
    assert "modifier_state" in state
    assert hierarchy["asset_membership"]["asset.mock"]["industry_id"] == "industry.default"


def test_history_rows_include_node_series_modifier_components_and_event_counts():
    sim = MarketSimulation({"rng_seed": 7, "n_ticks": 0})
    for _ in range(4):
        sim.world_step()

    state = sim.current_state(history_limit=4)
    row = state["history"][-1]
    asset_point = row["node_series"]["asset.mock"]
    market_point = row["node_series"]["market.default"]

    assert row["system_metrics"]["active_transient_event_count"] >= 0
    assert row["system_metrics"]["active_persistent_event_count"] >= 0
    assert isinstance(asset_point["modifier"]["transient_term"], float)
    assert isinstance(asset_point["modifier"]["propagated_event_term"], float)
    assert "return_feedback_term" in asset_point["modifier"]
    assert market_point["node_type"] == "market"
    assert "persistent_state_effect" in market_point


def test_current_state_exposes_hierarchy_health_diagnostics():
    sim = MarketSimulation({"rng_seed": 7, "n_ticks": 0})
    for _ in range(3):
        sim.world_step()

    state = sim.current_state(history_limit=3)
    health = state["hierarchy_health"]

    assert health["active_transient_event_count"] >= 0
    assert health["active_persistent_event_count"] >= 0
    assert len(health["markets"]) == 1
    assert len(health["assets"]) == 1
    assert health["markets"][0]["node_id"] == "market.default"
    assert health["assets"][0]["node_id"] == "asset.mock"
    assert "modifier" in health["assets"][0]


def test_multi_asset_hierarchy_config_runs_multi_asset_trading_and_aggregation():
    sim = MarketSimulation(
        {
            "rng_seed": 7,
            "n_ticks": 0,
            "starting_price": 140.0,
            "hierarchy": {
                "primary_asset_id": "asset.alpha",
                "nodes": [
                    {"id": "market.us", "name": "US Market", "type": "market", "initial_value": 140.0},
                    {"id": "sector.tech", "name": "Technology", "type": "sector", "parent_id": "market.us"},
                    {"id": "industry.software", "name": "Software", "type": "industry", "parent_id": "sector.tech"},
                    {
                        "id": "asset.alpha",
                        "name": "Alpha Systems",
                        "type": "asset",
                        "parent_id": "industry.software",
                        "initial_value": 140.0,
                        "metadata": {"asset_id": "ALPHA"},
                    },
                    {
                        "id": "asset.beta",
                        "name": "Beta Systems",
                        "type": "asset",
                        "parent_id": "industry.software",
                        "initial_value": 90.0,
                        "metadata": {"asset_id": "BETA"},
                    },
                ],
            },
        }
    )

    state = sim.run(steps=3)
    hierarchy = state["hierarchy"]
    nodes = {node["id"]: node for node in hierarchy["nodes"]}

    assert state["snapshot"]["asset"]["asset_id"] == "ALPHA"
    assert hierarchy["asset_ids"] == ["asset.alpha", "asset.beta"]
    assert nodes["asset.alpha"]["simulation_state"]["current_value"] == state["snapshot"]["last_price"]
    assert "asset.beta" in state["modifier_state"]["asset_modifiers_by_id"]
    assert nodes["asset.beta"]["simulation_state"]["current_value"] > 0
    assert isinstance(nodes["asset.beta"]["simulation_state"]["current_return"], float)


def test_default_multi_asset_event_definitions_target_every_asset():
    sim = MarketSimulation(
        {
            "rng_seed": 11,
            "n_ticks": 0,
            "hierarchy": {
                "primary_asset_id": "asset.alpha",
                "nodes": [
                    {"id": "market.us", "name": "US Market", "type": "market", "initial_value": 100.0},
                    {"id": "sector.tech", "name": "Technology", "type": "sector", "parent_id": "market.us"},
                    {"id": "industry.software", "name": "Software", "type": "industry", "parent_id": "sector.tech"},
                    {"id": "asset.alpha", "name": "Alpha", "type": "asset", "parent_id": "industry.software", "initial_value": 100.0},
                    {"id": "asset.beta", "name": "Beta", "type": "asset", "parent_id": "industry.software", "initial_value": 102.0},
                ],
            },
        }
    )

    targets_by_definition = {definition.id: definition.target_node_ids for definition in sim.events.event_definitions}

    assert targets_by_definition["legacy_random_primary_asset"] == ["asset.alpha", "asset.beta"]
    assert targets_by_definition["legacy_periodic_primary_asset"] == ["asset.alpha", "asset.beta"]


def test_default_multi_asset_random_events_publish_direct_state_for_each_asset():
    sim = MarketSimulation(
        {
            "rng_seed": 13,
            "n_ticks": 0,
            "event_model": {
                "random_event_probability": 1.0,
                "random_change_mean": 5.0,
                "random_change_std": 0.0,
            },
            "hierarchy": {
                "primary_asset_id": "asset.alpha",
                "nodes": [
                    {"id": "market.us", "name": "US Market", "type": "market", "initial_value": 100.0},
                    {"id": "sector.tech", "name": "Technology", "type": "sector", "parent_id": "market.us"},
                    {"id": "industry.software", "name": "Software", "type": "industry", "parent_id": "sector.tech"},
                    {"id": "asset.alpha", "name": "Alpha", "type": "asset", "parent_id": "industry.software", "initial_value": 100.0},
                    {"id": "asset.beta", "name": "Beta", "type": "asset", "parent_id": "industry.software", "initial_value": 102.0},
                ],
            },
        }
    )

    state = sim.world_step()
    node_states = state["event_state"]["node_event_states"]

    assert node_states["asset.alpha"]["active_transient_count"] == 1
    assert node_states["asset.beta"]["active_transient_count"] == 1
    assert node_states["asset.alpha"]["current_value"] == pytest.approx(105.0)
    assert node_states["asset.beta"]["current_value"] == pytest.approx(107.0)
    assert {row["node_id"] for row in state["event_state"]["recent_events"]} == {"asset.alpha", "asset.beta"}


def test_asset_scoped_definition_without_explicit_targets_expands_to_all_assets():
    sim = MarketSimulation(
        {
            "rng_seed": 17,
            "n_ticks": 0,
            "event_model": {
                "random_event_probability": 0.0,
                "event_definitions": [
                    {
                        "id": "all_asset_news",
                        "name": "All Asset News",
                        "event_type_id": "transient_shock",
                        "mode": "transient_probabilistic",
                        "probability": 1.0,
                        "start_tick": 1,
                        "end_tick": 1,
                        "realized_value_rules": {"mode": "fixed_delta", "value": 3.0},
                    }
                ],
            },
            "hierarchy": {
                "primary_asset_id": "asset.alpha",
                "nodes": [
                    {"id": "market.us", "name": "US Market", "type": "market", "initial_value": 100.0},
                    {"id": "sector.tech", "name": "Technology", "type": "sector", "parent_id": "market.us"},
                    {"id": "industry.software", "name": "Software", "type": "industry", "parent_id": "sector.tech"},
                    {"id": "asset.alpha", "name": "Alpha", "type": "asset", "parent_id": "industry.software", "initial_value": 100.0},
                    {"id": "asset.beta", "name": "Beta", "type": "asset", "parent_id": "industry.software", "initial_value": 102.0},
                ],
            },
        }
    )

    definition = sim.events.event_definitions_by_id["all_asset_news"]
    state = sim.world_step()
    node_states = state["event_state"]["node_event_states"]

    assert definition.target_node_ids == ["asset.alpha", "asset.beta"]
    assert node_states["asset.alpha"]["active_transient_count"] == 1
    assert node_states["asset.beta"]["active_transient_count"] == 1


def test_periodic_event_posts_expectation_before_release():
    sim = MarketSimulation(
        {
            "rng_seed": 5,
            "n_ticks": 0,
            "event_model": {
                "random_event_probability": 0.0,
                "periodic_interval_mean": 5,
                "periodic_interval_std": 0.0,
                "periodic_expected_lead_mean": 2,
                "periodic_expected_lead_std": 0.0,
                "periodic_change_mean": 7.0,
                "periodic_change_std": 0.0,
                "random_change_mean": 0.0,
                "random_change_std": 0.0,
            },
        }
    )
    for _ in range(3):
        sim.world_step()
    state = sim.current_state()
    assert state["event_state"]["expected_current_value"] == 107.0
    assert state["event_state"]["expected_release_tick"] == 5
    scheduled = state["event_state"]["scheduled_upcoming_events"]
    assert scheduled[0]["expected_value"] == 107.0
    assert scheduled[0]["release_tick"] == 5

    for _ in range(2):
        sim.world_step()
    released = sim.current_state()
    assert released["event_state"]["current_value"] == 107.0
    assert released["event_state"]["expected_current_value"] is None
    assert any(row.get("surprise") == 0.0 for row in released["event_state"]["active_transient_events"])
    assert any(row["event_type"] == "periodic_expected" for row in released["event_state"]["recent_events"])
    assert any(row["event_type"] == "periodic_current_value" for row in released["event_state"]["recent_events"])


def test_sector_scoped_events_propagate_into_descendant_asset_modifiers():
    sim = MarketSimulation(
        {
            "rng_seed": 11,
            "n_ticks": 0,
            "event_model": {
                "random_event_probability": 0.0,
                "event_definitions": [
                    {
                        "id": "sector_shock",
                        "name": "Sector Shock",
                        "event_type_id": "transient_shock",
                        "mode": "transient_probabilistic",
                        "target_node_ids": ["sector.default"],
                        "probability": 1.0,
                        "realized_value_rules": {"mode": "fixed_delta", "value": 5.0},
                        "source_label": "sector",
                    }
                ],
            },
        }
    )

    state = sim.world_step()
    node_states = state["event_state"]["node_event_states"]
    hierarchy_nodes = {node["id"]: node for node in state["hierarchy"]["nodes"]}
    asset_modifier = state["modifier_state"]["asset_modifiers_by_id"]["asset.mock"]

    assert state["event_state"]["net_bias"] == 0.0
    assert node_states["sector.default"]["active_transient_count"] == 1
    assert node_states["sector.default"]["current_value"] == 105.0
    assert node_states["asset.mock"]["active_transient_count"] == 0
    assert asset_modifier["event_term"] > 0.0
    assert any(row["source_node_id"] == "sector.default" for row in asset_modifier["event_contributions"])
    assert hierarchy_nodes["asset.mock"]["simulation_state"]["active_modifier_summary"]["propagated_event_term"] > 0.0


def test_event_sensitivity_scales_propagated_effects_across_assets():
    sim = MarketSimulation(
        {
            "rng_seed": 17,
            "n_ticks": 0,
            "event_model": {
                "random_event_probability": 0.0,
                "event_definitions": [
                    {
                        "id": "sector_shock",
                        "name": "Sector Shock",
                        "event_type_id": "transient_shock",
                        "mode": "transient_probabilistic",
                        "target_node_ids": ["sector.tech"],
                        "probability": 1.0,
                        "realized_value_rules": {"mode": "fixed_delta", "value": 5.0},
                    }
                ],
            },
            "hierarchy": {
                "primary_asset_id": "asset.alpha",
                "nodes": [
                    {"id": "market.us", "name": "US Market", "type": "market", "initial_value": 100.0},
                    {"id": "sector.tech", "name": "Technology", "type": "sector", "parent_id": "market.us"},
                    {"id": "industry.software", "name": "Software", "type": "industry", "parent_id": "sector.tech"},
                    {
                        "id": "asset.alpha",
                        "name": "Alpha",
                        "type": "asset",
                        "parent_id": "industry.software",
                        "initial_value": 105.0,
                        "event_sensitivity": {"transient_shock": 1.6},
                    },
                    {
                        "id": "asset.beta",
                        "name": "Beta",
                        "type": "asset",
                        "parent_id": "industry.software",
                        "initial_value": 95.0,
                        "event_sensitivity": {"transient_shock": 0.35},
                    },
                ],
            },
        }
    )

    state = sim.world_step()
    modifiers = state["modifier_state"]["asset_modifiers_by_id"]
    assert modifiers["asset.alpha"]["event_term"] > modifiers["asset.beta"]["event_term"] > 0.0


def test_upward_return_aggregation_is_market_cap_weighted():
    sim = MarketSimulation(
        {
            "rng_seed": 3,
            "n_ticks": 0,
            "hierarchy": {
                "primary_asset_id": "asset.alpha",
                "nodes": [
                    {"id": "market.us", "name": "US Market", "type": "market", "initial_value": 100.0},
                    {"id": "sector.tech", "name": "Technology", "type": "sector", "parent_id": "market.us"},
                    {"id": "industry.software", "name": "Software", "type": "industry", "parent_id": "sector.tech"},
                    {"id": "asset.alpha", "name": "Alpha", "type": "asset", "parent_id": "industry.software", "weight": 2.0, "initial_value": 120.0},
                    {"id": "asset.beta", "name": "Beta", "type": "asset", "parent_id": "industry.software", "weight": 1.0, "initial_value": 90.0},
                ],
            },
        }
    )

    metrics = sim._aggregate_node_metrics({"asset.alpha": 0.10, "asset.beta": -0.05})
    expected_current_value = ((120.0 * (1.0 + 0.10)) * 2.0 + (90.0 * (1.0 - 0.05)) * 1.0) / 3.0
    expected = (expected_current_value - 110.0) / 110.0

    assert metrics["industry.software"]["current_value"] == pytest.approx(expected_current_value)
    assert metrics["industry.software"]["current_return"] == pytest.approx(expected)
    assert metrics["sector.tech"]["current_return"] == pytest.approx(expected)
    assert metrics["market.us"]["current_return"] == pytest.approx(expected)


def test_lagged_parent_returns_feed_child_distribution_modifiers():
    sim = MarketSimulation(
        {
            "rng_seed": 7,
            "n_ticks": 0,
            "hierarchy": {
                "primary_asset_id": "asset.alpha",
                "nodes": [
                    {"id": "market.us", "name": "US Market", "type": "market", "initial_value": 100.0},
                    {"id": "sector.tech", "name": "Technology", "type": "sector", "parent_id": "market.us"},
                    {"id": "industry.software", "name": "Software", "type": "industry", "parent_id": "sector.tech"},
                    {"id": "asset.alpha", "name": "Alpha", "type": "asset", "parent_id": "industry.software", "initial_value": 100.0},
                    {"id": "asset.beta", "name": "Beta", "type": "asset", "parent_id": "industry.software", "initial_value": 100.0},
                ],
            },
        }
    )
    sim.node_states["asset.alpha"]["previous_value"] = 100.0
    sim.node_states["asset.alpha"]["current_value"] = 110.0
    sim.node_states["asset.alpha"]["current_return"] = 0.10
    sim.node_states["asset.beta"]["previous_value"] = 100.0
    sim.node_states["asset.beta"]["current_value"] = 100.0
    sim.node_states["asset.beta"]["current_return"] = 0.0

    modifier_state = sim._compute_modifier_state(sim._raw_event_state())
    asset_modifier = modifier_state["asset_modifiers_by_id"]["asset.beta"]

    assert asset_modifier["return_feedback_term"] > 0.0
    assert any(row["source_node_id"] == "industry.software" for row in asset_modifier["return_feedback_contributions"])


def test_feedback_can_emerge_without_any_fresh_event_activity():
    sim = MarketSimulation(
        {
            "rng_seed": 606,
            "n_ticks": 0,
            "participant_slots": 140,
            "action_probability": 0.34,
            "buy_probability": 0.6,
            "market_order_ratio": 0.52,
            "bootstrap_book_levels": 10,
            "event_model": {
                "random_event_probability": 0.0,
                "event_definitions": [],
                "event_types": [],
                "return_feedback_strength": 18.0,
            },
            "hierarchy": {
                "primary_asset_id": "asset.alpha",
                "nodes": [
                    {"id": "market.us", "name": "US Market", "type": "market", "initial_value": 100.0},
                    {"id": "sector.tech", "name": "Technology", "type": "sector", "parent_id": "market.us"},
                    {"id": "industry.software", "name": "Software", "type": "industry", "parent_id": "sector.tech"},
                    {"id": "sector.energy", "name": "Energy", "type": "sector", "parent_id": "market.us"},
                    {"id": "industry.integrated", "name": "Integrated Energy", "type": "industry", "parent_id": "sector.energy"},
                    {"id": "asset.alpha", "name": "Alpha", "type": "asset", "parent_id": "industry.software", "initial_value": 100.0},
                    {"id": "asset.beta", "name": "Beta", "type": "asset", "parent_id": "industry.software", "initial_value": 104.0},
                    {"id": "asset.gamma", "name": "Gamma", "type": "asset", "parent_id": "industry.integrated", "initial_value": 97.0},
                    {"id": "asset.delta", "name": "Delta", "type": "asset", "parent_id": "industry.integrated", "initial_value": 93.0},
                ],
            },
        }
    )

    for _ in range(18):
        sim.world_step()

    state = sim.current_state(history_limit=18)
    history = state["history"]
    assert history
    assert all(row["system_metrics"]["active_transient_event_count"] == 0 for row in history)
    assert all(row["system_metrics"]["active_persistent_event_count"] == 0 for row in history)
    assert any(abs(row["node_series"]["asset.alpha"]["modifier"]["return_feedback_term"]) > 0.005 for row in history)


def test_feedback_damping_reduces_large_ancestor_reinforcement():
    def build_sim(return_feedback_damping: float) -> MarketSimulation:
        sim = MarketSimulation(
            {
                "rng_seed": 31,
                "n_ticks": 0,
                "event_model": {
                    "random_event_probability": 0.0,
                    "event_definitions": [],
                    "return_feedback_strength": 18.0,
                    "return_feedback_damping": return_feedback_damping,
                    "flow_skew_damping": 0.0,
                    "stability_zscore_strength": 0.0,
                    "bias_reversal_damping": 0.0,
                },
                "hierarchy": {
                    "primary_asset_id": "asset.alpha",
                    "nodes": [
                        {"id": "market.us", "name": "US Market", "type": "market", "initial_value": 100.0},
                        {"id": "sector.tech", "name": "Technology", "type": "sector", "parent_id": "market.us"},
                        {"id": "industry.software", "name": "Software", "type": "industry", "parent_id": "sector.tech"},
                        {"id": "asset.alpha", "name": "Alpha", "type": "asset", "parent_id": "industry.software", "initial_value": 100.0},
                        {"id": "asset.beta", "name": "Beta", "type": "asset", "parent_id": "industry.software", "initial_value": 100.0},
                    ],
                },
            }
        )
        sim.node_states["asset.alpha"]["previous_value"] = 100.0
        sim.node_states["asset.alpha"]["current_value"] = 112.0
        sim.node_states["asset.alpha"]["current_return"] = 0.12
        sim.node_states["asset.beta"]["previous_value"] = 100.0
        sim.node_states["asset.beta"]["current_value"] = 100.0
        sim.node_states["asset.beta"]["current_return"] = 0.0
        for node_id in ("industry.software", "sector.tech", "market.us"):
            sim.node_states[node_id]["previous_value"] = 100.0
            sim.node_states[node_id]["current_value"] = 106.0
            sim.node_states[node_id]["current_return"] = 0.06
        return sim

    undamped_sim = build_sim(0.0)
    undamped_modifier = undamped_sim._compute_modifier_state(undamped_sim._raw_event_state())["asset_modifiers_by_id"]["asset.beta"]
    damped_sim = build_sim(0.6)
    damped_modifier = damped_sim._compute_modifier_state(damped_sim._raw_event_state())["asset_modifiers_by_id"]["asset.beta"]

    assert damped_modifier["return_feedback_term"] > 0.0
    assert damped_modifier["feedback_damping_scale"] < 1.0
    assert damped_modifier["return_feedback_contributions"][0]["feedback_effect"] < undamped_modifier["return_feedback_contributions"][0]["feedback_effect"]


def test_flow_skew_damping_suppresses_reversal_bias_after_large_move():
    def build_sim(flow_skew_damping: float, stability_zscore_strength: float, bias_reversal_damping: float) -> MarketSimulation:
        sim = MarketSimulation(
            {
                "rng_seed": 37,
                "n_ticks": 0,
                "event_model": {
                    "random_event_probability": 0.0,
                    "event_definitions": [],
                    "flow_skew_damping": flow_skew_damping,
                    "stability_zscore_strength": stability_zscore_strength,
                    "bias_reversal_damping": bias_reversal_damping,
                },
            }
        )
        sim.node_states["asset.mock"]["current_return"] = 0.08
        sim.node_states["asset.mock"]["lagged_return"] = -0.06
        sim.node_states["asset.mock"]["active_modifier_summary"] = {
            **sim._empty_modifier_summary("asset.mock"),
            "net_bias": 0.65,
        }
        sim.node_states["asset.mock"]["rolling_stats"] = {
            "window_length": sim.config.rolling_window,
            "recent_return": 0.08,
            "realized_volatility": 0.012,
            "average_volume": 0.0,
            "placeholder": False,
        }
        return sim

    event_terms = {"transient": -0.75, "expected": 0.0, "surprise": 0.0, "persistent": 0.0}
    undamped = build_sim(0.0, 0.0, 0.0)._compose_distribution_channels(
        "asset.mock",
        event_terms=event_terms,
        return_feedback_term=0.45,
    )
    damped = build_sim(0.55, 0.3, 0.45)._compose_distribution_channels(
        "asset.mock",
        event_terms=event_terms,
        return_feedback_term=0.45,
    )

    assert damped["flow_damping_scale"] < 1.0
    assert abs(damped["net_bias"]) < abs(undamped["net_bias"])
    assert abs(damped["distribution"]["buy_probability_shift"]) < abs(undamped["distribution"]["buy_probability_shift"])
    assert damped["distribution"]["action_probability_scale"] < undamped["distribution"]["action_probability_scale"]


def relationship_test_config(
    *,
    event_definitions: list[dict[str, object]] | None = None,
    relationship_overrides: dict[str, object] | None = None,
) -> dict[str, object]:
    config: dict[str, object] = {
        "rng_seed": 404,
        "n_ticks": 0,
        "event_model": {
            "random_event_probability": 0.0,
            "event_definitions": list(event_definitions or []),
            "return_feedback_damping": 0.0,
            "flow_skew_damping": 0.0,
            "stability_zscore_strength": 0.0,
            "bias_reversal_damping": 0.0,
        },
        "relationships": {
            "peer_max_connections": 4,
            "stress_regime_threshold": 0.38,
            "stress_volatility_threshold": 0.02,
            "dispersion_regime_threshold": 0.025,
            **dict(relationship_overrides or {}),
        },
        "hierarchy": {
            "primary_asset_id": "asset.alpha",
            "nodes": [
                {"id": "market.us", "name": "US Market", "type": "market", "initial_value": 100.0},
                {"id": "sector.tech", "name": "Technology", "type": "sector", "parent_id": "market.us"},
                {"id": "industry.software", "name": "Software", "type": "industry", "parent_id": "sector.tech"},
                {"id": "industry.hardware", "name": "Hardware", "type": "industry", "parent_id": "sector.tech"},
                {"id": "sector.consumer", "name": "Consumer", "type": "sector", "parent_id": "market.us"},
                {"id": "industry.retail", "name": "Retail", "type": "industry", "parent_id": "sector.consumer"},
                {
                    "id": "asset.alpha",
                    "name": "Alpha",
                    "type": "asset",
                    "parent_id": "industry.software",
                    "initial_value": 140.0,
                    "weight": 4.0,
                    "metadata": {"asset_id": "ALPHA", "prominence": 4.0},
                },
                {
                    "id": "asset.beta",
                    "name": "Beta",
                    "type": "asset",
                    "parent_id": "industry.software",
                    "initial_value": 95.0,
                    "weight": 1.0,
                    "metadata": {"asset_id": "BETA", "prominence": 1.0},
                },
                {
                    "id": "asset.delta",
                    "name": "Delta",
                    "type": "asset",
                    "parent_id": "industry.hardware",
                    "initial_value": 110.0,
                    "weight": 1.4,
                    "metadata": {"asset_id": "DELTA", "prominence": 1.4},
                },
                {
                    "id": "asset.gamma",
                    "name": "Gamma",
                    "type": "asset",
                    "parent_id": "industry.retail",
                    "initial_value": 90.0,
                    "weight": 1.1,
                    "metadata": {"asset_id": "GAMMA", "prominence": 1.1},
                },
            ],
        },
    }
    return config


def set_asset_return(sim: MarketSimulation, asset_id: str, return_value: float) -> None:
    previous_value = float(sim.asset_runtimes[asset_id].last_price)
    current_value = previous_value * (1.0 + float(return_value))
    sim.node_states[asset_id]["previous_value"] = previous_value
    sim.node_states[asset_id]["current_value"] = current_value
    sim.node_states[asset_id]["current_return"] = float(return_value)
    sim.node_states[asset_id]["lagged_return"] = float(return_value)
    sim.node_states[asset_id]["rolling_stats"] = {
        "window_length": sim.config.rolling_window,
        "recent_return": float(return_value),
        "realized_volatility": 0.012,
        "average_volume": 0.0,
        "placeholder": False,
    }


def set_regime_microstructure(
    sim: MarketSimulation,
    *,
    short_stress: float = 0.0,
    long_stress: float = 0.0,
    recent_volatility: float = 0.0,
    fragility: float = 0.0,
) -> None:
    for runtime in sim.asset_runtimes.values():
        runtime.microstructure_state.short_stress = float(short_stress)
        runtime.microstructure_state.long_stress = float(long_stress)
        runtime.microstructure_state.recent_volatility = float(recent_volatility)
        runtime.microstructure_state.liquidity_fragility = float(fragility)


def alpha_event_definition(value: float = 8.0) -> dict[str, object]:
    return {
        "id": "alpha_news",
        "name": "Alpha News",
        "event_type_id": "transient_shock",
        "mode": "transient_probabilistic",
        "target_node_ids": ["asset.alpha"],
        "probability": 1.0,
        "realized_value_rules": {"mode": "fixed_delta", "value": float(value)},
    }


def test_same_industry_assets_receive_stronger_common_and_peer_pull_than_unrelated_names():
    sim = MarketSimulation(relationship_test_config())
    set_asset_return(sim, "asset.alpha", 0.10)
    set_asset_return(sim, "asset.beta", 0.00)
    set_asset_return(sim, "asset.delta", 0.03)
    set_asset_return(sim, "asset.gamma", 0.01)

    modifier_state = sim._compute_modifier_state(sim._raw_event_state())
    beta = modifier_state["asset_modifiers_by_id"]["asset.beta"]
    gamma = modifier_state["asset_modifiers_by_id"]["asset.gamma"]

    assert beta["factor_terms"]["industry"] > 0.0
    assert beta["peer_term"] > 0.0
    assert (beta["return_feedback_term"] + beta["peer_term"]) > (gamma["return_feedback_term"] + gamma["peer_term"])


def test_prominent_asset_peer_spillover_is_directionally_stronger_than_reverse():
    leader_first = MarketSimulation(relationship_test_config())
    set_asset_return(leader_first, "asset.alpha", 0.10)
    set_asset_return(leader_first, "asset.beta", 0.00)
    set_asset_return(leader_first, "asset.delta", 0.00)
    set_asset_return(leader_first, "asset.gamma", 0.00)
    leader_beta_peer = leader_first._compute_modifier_state(leader_first._raw_event_state())["asset_modifiers_by_id"]["asset.beta"]["peer_term"]

    follower_first = MarketSimulation(relationship_test_config())
    set_asset_return(follower_first, "asset.alpha", 0.00)
    set_asset_return(follower_first, "asset.beta", 0.10)
    set_asset_return(follower_first, "asset.delta", 0.00)
    set_asset_return(follower_first, "asset.gamma", 0.00)
    follower_alpha_peer = follower_first._compute_modifier_state(follower_first._raw_event_state())["asset_modifiers_by_id"]["asset.alpha"]["peer_term"]

    assert leader_beta_peer > follower_alpha_peer > 0.0


def test_asset_specific_event_temporarily_decouples_focal_asset_from_group_factors():
    base_sim = MarketSimulation(relationship_test_config())
    set_asset_return(base_sim, "asset.alpha", 0.00)
    set_asset_return(base_sim, "asset.beta", 0.08)
    set_asset_return(base_sim, "asset.delta", 0.04)
    set_asset_return(base_sim, "asset.gamma", -0.01)
    base_modifier = base_sim._compute_modifier_state(base_sim._raw_event_state())["asset_modifiers_by_id"]["asset.alpha"]

    event_sim = MarketSimulation(relationship_test_config(event_definitions=[alpha_event_definition(8.0)]))
    set_asset_return(event_sim, "asset.alpha", 0.00)
    set_asset_return(event_sim, "asset.beta", 0.08)
    set_asset_return(event_sim, "asset.delta", 0.04)
    set_asset_return(event_sim, "asset.gamma", -0.01)
    raw_initial = event_sim.events.trigger_definition("alpha_news", tick=0)
    initial_modifier = event_sim._compute_modifier_state(raw_initial)["asset_modifiers_by_id"]["asset.alpha"]
    aged_raw = event_sim.events.public_state(
        tick=12,
        reference_price=event_sim._primary_runtime().last_price,
        reference_prices=event_sim._event_reference_prices(),
    )
    aged_modifier = event_sim._compute_modifier_state(aged_raw)["asset_modifiers_by_id"]["asset.alpha"]

    assert initial_modifier["decoupling_intensity"] > 0.0
    assert abs(initial_modifier["return_feedback_term"]) < abs(base_modifier["return_feedback_term"])
    assert aged_modifier["decoupling_intensity"] < initial_modifier["decoupling_intensity"]
    assert abs(base_modifier["return_feedback_term"] - aged_modifier["return_feedback_term"]) < abs(
        base_modifier["return_feedback_term"] - initial_modifier["return_feedback_term"]
    )


def test_asset_shock_reads_through_to_related_peers_without_same_tick_double_counting():
    sim = MarketSimulation(relationship_test_config(event_definitions=[alpha_event_definition(8.0)]))
    raw_event_state = sim.events.trigger_definition("alpha_news", tick=0)
    modifier_state = sim._compute_modifier_state(raw_event_state)
    beta = modifier_state["asset_modifiers_by_id"]["asset.beta"]
    delta = modifier_state["asset_modifiers_by_id"]["asset.delta"]
    gamma = modifier_state["asset_modifiers_by_id"]["asset.gamma"]

    assert beta["peer_event_term"] > delta["peer_event_term"] >= 0.0
    assert gamma["peer_event_term"] == pytest.approx(0.0)
    assert beta["return_feedback_term"] == pytest.approx(0.0)
    assert beta["peer_term"] == pytest.approx(0.0)


def test_stress_regime_strengthens_factor_and_peer_linkages():
    baseline_config = relationship_test_config(relationship_overrides={"dispersion_regime_threshold": 0.2})
    normal_sim = MarketSimulation(baseline_config)
    set_asset_return(normal_sim, "asset.alpha", 0.10)
    set_asset_return(normal_sim, "asset.beta", 0.00)
    set_asset_return(normal_sim, "asset.delta", 0.04)
    set_asset_return(normal_sim, "asset.gamma", 0.00)
    normal_modifier = normal_sim._compute_modifier_state(normal_sim._raw_event_state())["asset_modifiers_by_id"]["asset.beta"]

    stress_sim = MarketSimulation(baseline_config)
    set_asset_return(stress_sim, "asset.alpha", 0.10)
    set_asset_return(stress_sim, "asset.beta", 0.00)
    set_asset_return(stress_sim, "asset.delta", 0.04)
    set_asset_return(stress_sim, "asset.gamma", 0.00)
    set_regime_microstructure(stress_sim, short_stress=0.7, long_stress=0.65, recent_volatility=0.03, fragility=0.45)
    stress_modifier_state = stress_sim._compute_modifier_state(stress_sim._raw_event_state())
    stress_modifier = stress_modifier_state["asset_modifiers_by_id"]["asset.beta"]

    assert stress_modifier_state["relationship_state"]["regime_id"] == "stress"
    assert stress_modifier["peer_term"] > normal_modifier["peer_term"]
    assert stress_modifier["factor_terms"]["industry"] > normal_modifier["factor_terms"]["industry"]


def test_dispersion_regime_weakens_factor_and_peer_linkages():
    normal_sim = MarketSimulation(relationship_test_config(relationship_overrides={"dispersion_regime_threshold": 0.2}))
    set_asset_return(normal_sim, "asset.alpha", 0.10)
    set_asset_return(normal_sim, "asset.beta", 0.00)
    set_asset_return(normal_sim, "asset.delta", 0.04)
    set_asset_return(normal_sim, "asset.gamma", 0.00)
    normal_modifier = normal_sim._compute_modifier_state(normal_sim._raw_event_state())["asset_modifiers_by_id"]["asset.beta"]

    dispersion_sim = MarketSimulation(relationship_test_config())
    set_asset_return(dispersion_sim, "asset.alpha", 0.10)
    set_asset_return(dispersion_sim, "asset.beta", 0.00)
    set_asset_return(dispersion_sim, "asset.delta", 0.04)
    set_asset_return(dispersion_sim, "asset.gamma", -0.18)
    set_regime_microstructure(dispersion_sim, short_stress=0.0, long_stress=0.0, recent_volatility=0.0, fragility=0.0)
    dispersion_modifier_state = dispersion_sim._compute_modifier_state(dispersion_sim._raw_event_state())
    dispersion_modifier = dispersion_modifier_state["asset_modifiers_by_id"]["asset.beta"]

    assert dispersion_modifier_state["relationship_state"]["regime_id"] == "dispersion"
    assert dispersion_modifier["peer_term"] < normal_modifier["peer_term"]
    assert dispersion_modifier["factor_terms"]["industry"] < normal_modifier["factor_terms"]["industry"]


def test_relationship_terms_remain_bounded_under_large_moves_and_event_readthrough():
    sim = MarketSimulation(
        relationship_test_config(
            event_definitions=[alpha_event_definition(14.0)],
            relationship_overrides={"peer_spillover_strength": 18.0},
        )
    )
    set_asset_return(sim, "asset.alpha", 0.45)
    set_asset_return(sim, "asset.beta", 0.00)
    set_asset_return(sim, "asset.delta", 0.22)
    set_asset_return(sim, "asset.gamma", -0.28)
    set_regime_microstructure(sim, short_stress=0.75, long_stress=0.7, recent_volatility=0.035, fragility=0.5)
    raw_event_state = sim.events.trigger_definition("alpha_news", tick=0)
    modifier = sim._compute_modifier_state(raw_event_state)["asset_modifiers_by_id"]["asset.beta"]

    assert abs(modifier["event_term"]) <= 1.0
    assert abs(modifier["peer_event_term"]) <= 1.0
    assert abs(modifier["return_feedback_term"]) <= 1.0
    assert abs(modifier["peer_term"]) <= 1.0
    assert abs(modifier["net_bias"]) <= 1.0


def test_persistent_events_stay_active_until_deactivation_then_unwind():
    sim = MarketSimulation(
        {
            "rng_seed": 13,
            "n_ticks": 0,
            "event_model": {
                "random_event_probability": 0.0,
                "event_definitions": [
                    {
                        "id": "war_on",
                        "name": "War Declared",
                        "event_type_id": "persistent_condition",
                        "mode": "persistent_activation",
                        "target_node_ids": ["market.default"],
                        "probability": 1.0,
                        "start_tick": 1,
                        "end_tick": 1,
                        "persistent_key": "war",
                        "realized_value_rules": {"mode": "fixed_delta", "value": 10.0},
                        "source_label": "war",
                    },
                    {
                        "id": "war_off",
                        "name": "War Ends",
                        "event_type_id": "persistent_condition",
                        "mode": "persistent_deactivation",
                        "target_node_ids": ["market.default"],
                        "probability": 1.0,
                        "start_tick": 2,
                        "end_tick": 2,
                        "persistent_key": "war",
                        "persistent_unwind_behavior": {"mode": "proportional", "ticks": 2},
                        "source_label": "peace",
                    },
                ],
            },
        }
    )

    tick1 = sim.world_step()["event_state"]["node_event_states"]["market.default"]
    assert tick1["current_value"] == 110.0
    assert tick1["active_persistent_events"][0]["status"] == "active"

    tick2 = sim.world_step()["event_state"]["node_event_states"]["market.default"]
    assert tick2["active_persistent_events"][0]["status"] == "unwinding"
    assert tick2["active_persistent_events"][0]["unwind_ticks"] == 2

    tick3 = sim.world_step()["event_state"]["node_event_states"]["market.default"]
    assert tick3["current_value"] == 105.0
    assert tick3["active_persistent_events"][0]["current_multiplier"] == 0.5

    tick4 = sim.world_step()["event_state"]["node_event_states"]["market.default"]
    assert tick4["current_value"] == 100.0
    assert tick4["active_persistent_events"] == []


def test_positive_event_signal_increases_effective_buy_probability():
    sim = MarketSimulation(
        {
            "rng_seed": 5,
            "n_ticks": 0,
            "event_model": {
                "random_event_probability": 1.0,
                "periodic_interval_mean": 500,
                "periodic_interval_std": 0.0,
                "periodic_expected_lead_mean": 1,
                "periodic_expected_lead_std": 0.0,
                "periodic_change_mean": 0.0,
                "periodic_change_std": 0.0,
                "random_change_mean": 12.0,
                "random_change_std": 0.0,
                "time_decay_coefficient": 0.0,
                "squared_error_coefficient": 120.0,
                "squared_error_exponent": 1.0,
                "intercept": 0.0,
                "no_effect_window_pct": 0.0,
                "buy_probability_sensitivity": 0.45,
            },
        }
    )
    state = sim.world_step()
    assert state["diagnostics"]["event_bias"] > 0
    assert state["diagnostics"]["effective_buy_probability"] > sim.config.buy_probability


def test_delta_state_returns_incremental_history_and_focus_scoped_runtime_slices():
    sim = MarketSimulation({"rng_seed": 7, "n_ticks": 0})
    for _ in range(6):
        sim.world_step()

    delta = sim.delta_state(
        since_tick=2,
        history_limit=4,
        focus_node_id="asset.mock",
        focus_asset_id="asset.mock",
        requested_node_ids={"asset.mock", "industry.default"},
    )
    assert [row["tick"] for row in delta["history_delta"]] == [3, 4, 5, 6]
    assert delta["history_window_limit"] == 4
    assert delta["focused_asset_id"] == "asset.mock"
    assert "focused_recent_orders" in delta
    assert "focused_recent_fills" in delta
    assert "focused_order_sessions" in delta
    assert "books_by_asset" not in delta
    assert "hierarchy" not in delta
    assert "hierarchy_health" not in delta
    assert all(set(row["node_series"]) <= {"asset.mock", "industry.default"} for row in delta["history_delta"])

    later = sim.delta_state(since_tick=sim.tick, history_limit=4)
    assert later["history_delta"] == []


def test_feedback_excludes_target_branch_self_contribution_from_ancestor_returns():
    sim = MarketSimulation(
        {
            "rng_seed": 17,
            "n_ticks": 0,
            "event_model": {
                "random_event_probability": 0.0,
                "return_feedback_strength": 18.0,
                "event_definitions": [],
            },
            "hierarchy": {
                "primary_asset_id": "asset.alpha",
                "nodes": [
                    {"id": "market.us", "name": "US Market", "type": "market", "initial_value": 100.0},
                    {"id": "sector.tech", "name": "Technology", "type": "sector", "parent_id": "market.us"},
                    {"id": "industry.software", "name": "Software", "type": "industry", "parent_id": "sector.tech"},
                    {"id": "asset.alpha", "name": "Alpha", "type": "asset", "parent_id": "industry.software", "initial_value": 100.0},
                    {"id": "asset.beta", "name": "Beta", "type": "asset", "parent_id": "industry.software", "initial_value": 100.0},
                ],
            },
        }
    )

    sim.node_states["asset.alpha"]["previous_value"] = 100.0
    sim.node_states["asset.alpha"]["current_value"] = 112.0
    sim.node_states["asset.alpha"]["current_return"] = 0.12
    sim.node_states["asset.beta"]["previous_value"] = 100.0
    sim.node_states["asset.beta"]["current_value"] = 100.0
    sim.node_states["asset.beta"]["current_return"] = 0.0
    for node_id in ("industry.software", "sector.tech", "market.us"):
        sim.node_states[node_id]["previous_value"] = 100.0
        sim.node_states[node_id]["current_value"] = 106.0
        sim.node_states[node_id]["current_return"] = 0.06

    modifier_state = sim._compute_modifier_state(sim._raw_event_state())
    modifiers = modifier_state["asset_modifiers_by_id"]

    assert abs(modifiers["asset.alpha"]["return_feedback_term"]) < 1e-9
    assert modifiers["asset.beta"]["return_feedback_term"] > 0.1


def test_controller_delta_includes_runtime_and_session_id():
    controller = SimulationController()
    try:
        state = controller.step(3)
        delta = controller.delta(1)
        assert state["session_id"] == delta["session_id"]
        assert "runtime" in delta
        assert delta["runtime"]["mode"] in {"bounded", "continuous"}
        assert "performance" in delta
        assert "performance" in delta["runtime"]
        assert [row["tick"] for row in delta["history_delta"]] == [2, 3]
    finally:
        controller.pause()


def test_manual_persistent_trigger_updates_state_without_advancing_tick():
    controller = SimulationController()
    try:
        state = controller.reset(
            {
                "rng_seed": 23,
                "n_ticks": 0,
                "event_model": {
                    "random_event_probability": 0.0,
                    "event_definitions": [
                        {
                            "id": "war_on",
                            "name": "War On",
                            "event_type_id": "persistent_condition",
                            "mode": "persistent_activation",
                            "target_node_ids": ["market.default"],
                            "persistent_key": "war",
                            "realized_value_rules": {"mode": "fixed_delta", "value": 12.0},
                        },
                        {
                            "id": "war_off",
                            "name": "War Off",
                            "event_type_id": "persistent_condition",
                            "mode": "persistent_deactivation",
                            "target_node_ids": ["market.default"],
                            "persistent_key": "war",
                            "persistent_unwind_behavior": {"mode": "instant"},
                        },
                    ],
                },
            }
        )
        controls = state["event_state"]["persistent_controls"]
        assert {row["definition_id"] for row in controls} == {"war_on", "war_off"}

        triggered = controller.trigger_event("war_on", "market.default")
        market_state = triggered["event_state"]["node_event_states"]["market.default"]
        assert triggered["tick"] == 0
        assert market_state["current_value"] == 112.0
        assert market_state["active_persistent_count"] == 1

        cleared = controller.trigger_event("war_off", "market.default")
        market_state = cleared["event_state"]["node_event_states"]["market.default"]
        assert cleared["tick"] == 0
        assert market_state["current_value"] == 100.0
        assert market_state["active_persistent_events"] == []
    finally:
        controller.pause()


def test_hybrid_transient_aging_widens_band_and_reduces_pull_strength():
    sim = MarketSimulation(
        {
            "rng_seed": 29,
            "n_ticks": 0,
            "event_model": {
                "random_event_probability": 0.0,
                "event_types": [
                    {
                        "id": "short_news",
                        "name": "Short News",
                        "default_scope": "asset",
                        "default_decay_mode": "time_decay",
                        "default_indifference_range_behavior": {
                            "kind": "linear_age_pct",
                            "initial_pct": 0.2,
                            "growth_pct": 0.25,
                        },
                        "default_pull_strength_behavior": {
                            "kind": "exponential_decay",
                            "initial_strength": 1.25,
                            "decay_rate": 0.35,
                        },
                        "default_distance_response_behavior": {"kind": "linear", "scale": 90.0},
                    }
                ],
                "event_definitions": [
                    {
                        "id": "one_shot_news",
                        "name": "One Shot News",
                        "event_type_id": "short_news",
                        "mode": "transient_probabilistic",
                        "target_node_ids": ["asset.mock"],
                        "probability": 1.0,
                        "start_tick": 1,
                        "end_tick": 1,
                        "realized_value_rules": {"mode": "fixed_delta", "value": 10.0},
                    }
                ],
            },
        }
    )

    sim.world_step()
    event_state = next(iter(sim.events.active_event_states.values()))
    fresh = sim.events.get_raw_event_influence(event_state, tick=1, reference_price=100.0)
    aged = sim.events.get_raw_event_influence(event_state, tick=8, reference_price=100.0)

    assert fresh["indifference_range_pct"] < aged["indifference_range_pct"]
    assert fresh["pull_strength"] > aged["pull_strength"]
    assert fresh["signed_response"] > aged["signed_response"]


def test_distance_response_shapes_and_asymmetry_are_configurable():
    sim = MarketSimulation({"rng_seed": 31, "n_ticks": 0, "event_model": {"random_event_probability": 0.0}})

    common_kwargs = {
        "instance_id": "shape",
        "definition_id": "shape_def",
        "event_type_id": "shape_type",
        "origin_node_id": "asset.mock",
        "activation_tick": 1,
        "signal_kind": "current_value",
        "phase": "transient",
        "value_delta": 0.0,
        "decay_mode": "time_decay",
        "indifference_range_behavior": {"kind": "fixed_pct", "base_pct": 0.0},
        "pull_strength_behavior": {"kind": "constant", "base_strength": 1.0},
        "sensitivity_mapping_key": "shape",
        "source": "shape",
    }

    concave = ActiveEventState(
        **common_kwargs,
        fair_value=110.0,
        distance_response_behavior={"kind": "concave", "scale": 20.0, "exponent": 0.5},
    )
    linear = ActiveEventState(
        **common_kwargs,
        fair_value=110.0,
        distance_response_behavior={"kind": "linear", "scale": 20.0},
    )
    convex = ActiveEventState(
        **common_kwargs,
        fair_value=110.0,
        distance_response_behavior={"kind": "convex", "scale": 20.0, "exponent": 2.0},
    )

    concave_effect = sim.events.get_raw_event_influence(concave, tick=1, reference_price=100.0)
    linear_effect = sim.events.get_raw_event_influence(linear, tick=1, reference_price=100.0)
    convex_effect = sim.events.get_raw_event_influence(convex, tick=1, reference_price=100.0)
    assert concave_effect["raw_magnitude"] > linear_effect["raw_magnitude"] > convex_effect["raw_magnitude"]

    asymmetric_up = ActiveEventState(
        **common_kwargs,
        fair_value=110.0,
        distance_response_behavior={"kind": "linear", "scale": 40.0},
        asymmetry_behavior={"positive_response_scale": 1.6, "negative_response_scale": 0.45},
    )
    asymmetric_down = ActiveEventState(
        **common_kwargs,
        fair_value=90.0,
        distance_response_behavior={"kind": "linear", "scale": 40.0},
        asymmetry_behavior={"positive_response_scale": 1.6, "negative_response_scale": 0.45},
    )
    up_effect = sim.events.get_raw_event_influence(asymmetric_up, tick=1, reference_price=100.0)
    down_effect = sim.events.get_raw_event_influence(asymmetric_down, tick=1, reference_price=100.0)
    assert abs(up_effect["signed_response"]) > abs(down_effect["signed_response"])


def test_persistent_deactivation_condition_can_use_opposing_event_cancellation():
    sim = MarketSimulation(
        {
            "rng_seed": 37,
            "n_ticks": 0,
            "event_model": {
                "random_event_probability": 0.0,
                "event_definitions": [
                    {
                        "id": "war_on",
                        "name": "War On",
                        "event_type_id": "persistent_condition",
                        "mode": "persistent_activation",
                        "target_node_ids": ["market.default"],
                        "probability": 1.0,
                        "start_tick": 1,
                        "end_tick": 1,
                        "persistent_key": "war",
                        "realized_value_rules": {"mode": "fixed_delta", "value": 10.0},
                    },
                    {
                        "id": "peace_partial",
                        "name": "Peace Partial",
                        "event_type_id": "persistent_condition",
                        "mode": "persistent_deactivation",
                        "target_node_ids": ["market.default"],
                        "probability": 1.0,
                        "start_tick": 2,
                        "end_tick": 3,
                        "persistent_key": "war",
                        "trigger_condition": {
                            "kind": "effective_value_gte",
                            "node_id": "market.default",
                            "value": 108.0,
                        },
                        "realized_value_rules": {"mode": "fixed_delta", "value": -6.0},
                        "persistent_unwind_behavior": {"mode": "opposing_event"},
                    },
                ],
            },
        }
    )

    tick1 = sim.world_step()["event_state"]["node_event_states"]["market.default"]
    assert tick1["current_value"] == 110.0

    tick2 = sim.world_step()["event_state"]["node_event_states"]["market.default"]
    assert tick2["current_value"] == pytest.approx(104.0)
    assert tick2["active_persistent_events"][0]["status"] == "active"
    assert tick2["active_persistent_events"][0]["current_multiplier"] == pytest.approx(0.4)

    tick3 = sim.world_step()["event_state"]["node_event_states"]["market.default"]
    assert tick3["current_value"] == pytest.approx(104.0)
    assert tick3["active_persistent_events"][0]["current_multiplier"] == pytest.approx(0.4)


def test_multi_asset_state_exposes_books_participants_and_grouped_tails():
    sim = MarketSimulation(
        {
            "rng_seed": 41,
            "n_ticks": 0,
            "participant_slots": 40,
            "hierarchy": {
                "primary_asset_id": "asset.alpha",
                "nodes": [
                    {"id": "market.us", "name": "US Market", "type": "market", "initial_value": 100.0},
                    {"id": "sector.tech", "name": "Technology", "type": "sector", "parent_id": "market.us"},
                    {"id": "industry.software", "name": "Software", "type": "industry", "parent_id": "sector.tech"},
                    {"id": "asset.alpha", "name": "Alpha", "type": "asset", "parent_id": "industry.software", "initial_value": 100.0},
                    {"id": "asset.beta", "name": "Beta", "type": "asset", "parent_id": "industry.software", "initial_value": 102.0},
                ],
            },
        }
    )

    for _ in range(3):
        sim.world_step()

    state = sim.current_state(history_limit=3)
    assert set(state["books_by_asset"]) == {"asset.alpha", "asset.beta"}
    assert set(state["participant_state_by_asset"]) == {"asset.alpha", "asset.beta"}
    assert set(state["recent_orders_by_asset"]) == {"asset.alpha", "asset.beta"}
    assert set(state["recent_fills_by_asset"]) == {"asset.alpha", "asset.beta"}

    for asset_id, rows in state["recent_orders_by_asset"].items():
        assert all(row["node_id"] == asset_id for row in rows)


def test_asset_node_series_contains_per_asset_ohlc_fields():
    sim = MarketSimulation({"rng_seed": 43, "n_ticks": 0})
    sim.world_step()
    state = sim.current_state(history_limit=2)
    asset_id = state["hierarchy"]["primary_asset_id"]
    point = state["history"][-1]["node_series"][asset_id]

    assert point["open_price"] > 0
    assert point["high_price"] >= point["low_price"]
    assert point["low_price"] <= point["close_price"] <= point["high_price"]


def test_microstructure_config_round_trips_and_legacy_configs_pick_up_defaults():
    legacy = MarketSimulation({"rng_seed": 47, "n_ticks": 0}).config
    assert "microstructure" in legacy.to_dict()
    assert legacy.microstructure.enabled is True
    assert legacy.performance_tracking_enabled is False

    rebuilt = MarketSimulation(legacy.to_dict()).config
    assert rebuilt.microstructure.long_term_window == legacy.microstructure.long_term_window
    assert rebuilt.microstructure.reserve_base_depth == legacy.microstructure.reserve_base_depth
    assert rebuilt.performance_history_length == legacy.performance_history_length


def test_performance_tracking_exposes_stage_timings_and_runtime_metrics():
    sim = MarketSimulation({"rng_seed": 53, "n_ticks": 0, "performance_tracking_enabled": True})
    state = sim.world_step()

    performance = state["performance"]
    assert performance["enabled"] is True
    assert performance["sample_count"] == 1
    latest = performance["latest"]
    assert latest["tick"] == 1
    assert latest["total_ms"] >= 0.0
    assert "asset_loop" in latest["stage_timings_ms"]
    assert "prepare_decision" in latest["asset_stage_totals_ms"]
    assert latest["bottleneck_stage"]

    controller = SimulationController()
    try:
        tracked = controller.reset({"performance_tracking_enabled": True, "n_ticks": 0})
        assert tracked["runtime"]["performance"]["enabled"] is True
        assert tracked["performance"]["enabled"] is True
    finally:
        controller.pause()


def test_current_state_expands_compact_event_state_after_runner_step():
    sim = MarketSimulation({"rng_seed": 71, "n_ticks": 0, "performance_tracking_enabled": True})

    step_state = sim.world_step(return_state=False)

    assert step_state["tick"] == 1
    assert sim._latest_raw_event_state["detail_level"] == "compact"

    state = sim.current_state()

    assert state["event_state"]["detail_level"] == "full"
    assert "recent_events" in state["event_state"]
    assert "persistent_controls" in state["event_state"]


def test_performance_tracking_exports_trace_and_flamegraph_artifacts(tmp_path):
    sim = MarketSimulation({"rng_seed": 61, "n_ticks": 0, "performance_tracking_enabled": True})
    for _ in range(3):
        sim.world_step()

    export_dir = sim.export_run(tmp_path)
    assert (export_dir / "performance.csv").exists()
    assert (export_dir / "performance_profiles.json").exists()
    assert (export_dir / "performance_flamegraph.json").exists()
    assert (export_dir / "performance_trace.json").exists()

    profiles = json.loads((export_dir / "performance_profiles.json").read_text(encoding="utf-8"))
    flamegraph = json.loads((export_dir / "performance_flamegraph.json").read_text(encoding="utf-8"))
    trace = json.loads((export_dir / "performance_trace.json").read_text(encoding="utf-8"))

    assert len(profiles) >= 3
    assert flamegraph
    assert flamegraph[0]["name"].startswith("tick ")
    assert any(child["name"] == "asset_loop" for child in flamegraph[0]["children"])
    assert "traceEvents" in trace
    assert any(event.get("cat") == "stage" and event.get("name") == "asset_loop" for event in trace["traceEvents"])
    assert any(event.get("cat") == "asset_stage" for event in trace["traceEvents"])


def test_current_state_exposes_microstructure_diagnostics_and_distribution_pipeline():
    sim = MarketSimulation({"rng_seed": 49, "n_ticks": 0, "participant_slots": 50})
    for _ in range(4):
        sim.world_step()

    state = sim.current_state(history_limit=2)
    asset_id = state["hierarchy"]["primary_asset_id"]
    modifier = state["modifier_state"]["asset_modifiers_by_id"][asset_id]
    history_point = state["history"][-1]["node_series"][asset_id]
    health_point = next(row for row in state["hierarchy_health"]["assets"] if row["node_id"] == asset_id)

    assert "distribution_pipeline" in modifier
    assert "microstructure" in modifier
    assert "momentum_component" in modifier["distribution_pipeline"]
    assert "final" in modifier["distribution_pipeline"]
    assert "reserve_activation_intensity" in modifier["microstructure"]
    assert "short_squeeze_risk" in modifier["microstructure"]
    assert "distribution_pipeline" in history_point
    assert "microstructure" in history_point
    assert "microstructure" in health_point


def test_disabled_microstructure_keeps_final_distribution_at_event_only_and_reserve_inactive():
    sim = MarketSimulation({"rng_seed": 51, "n_ticks": 0, "microstructure": {"enabled": False}})
    sim.world_step()
    state = sim.current_state(history_limit=1)
    asset_id = state["hierarchy"]["primary_asset_id"]
    modifier = state["modifier_state"]["asset_modifiers_by_id"][asset_id]

    assert modifier["distribution"] == modifier["event_distribution"]
    assert modifier["distribution_pipeline"]["after_event"] == modifier["distribution_pipeline"]["final"]
    assert modifier["microstructure"]["reserve_activation_intensity"] == 0.0
    assert all(fill["buyer_id"] != "__reserve__" and fill["seller_id"] != "__reserve__" for fill in state["recent_fills"])


def test_hidden_reserve_liquidity_can_activate_and_does_not_persist_in_visible_book():
    sim = MarketSimulation({"rng_seed": 53, "n_ticks": 0, "bootstrap_book_levels": 0})
    runtime = sim.asset_runtimes["asset.mock"]
    runtime.microstructure_state.liquidity_fragility = 0.95
    runtime.microstructure_state.buy_flow_persistence = 0.92
    runtime.microstructure_state.short_squeeze_risk = 0.88
    runtime.microstructure_state.available_sell_reserve = 80.0
    runtime.microstructure_state.reserve_distance_sell = 1.0

    runtime.execution_engine.submit_orders(
        [
            OrderIntent(
                order_id="ASK_VISIBLE",
                owner_id="visible_seller",
                side="sell",
                quantity=2,
                order_type="limit",
                limit_price=100.05,
                created_tick=0,
            )
        ],
        tick=0,
    )
    participant_orders = [
        OrderIntent(
            order_id="BUY_SWEEP",
            owner_id="buyer",
            side="buy",
            quantity=24,
            order_type="market",
            created_tick=1,
        )
    ]
    quote = runtime.execution_engine.get_quote().to_dict()
    book = runtime.execution_engine.snapshot_book(depth=sim.BOOK_SNAPSHOT_DEPTH, current_tick=sim.tick)
    reserve_orders, diagnostics = sim._build_reserve_intents("asset.mock", participant_orders, pretrade_quote=quote, pretrade_book=book)
    result = runtime.execution_engine.submit_orders([*reserve_orders, *participant_orders], tick=1)

    assert reserve_orders
    assert diagnostics["reserve_offered_sell"] > 0
    assert any(fill["seller_id"] == "__reserve__" if isinstance(fill, dict) else fill.seller_id == "__reserve__" for fill in result.fills)
    assert not any(order["owner_id"] == "__reserve__" for level in result.book_snapshot["ask_levels"] for order in level["orders"])


def test_market_order_ratio_shift_changes_execution_style_sampling_when_present():
    config = MarketSimulation(
        {
            "rng_seed": 59,
            "n_ticks": 0,
            "market_order_ratio": 0.0,
            "adaptive_order_ratio": 0.0,
        }
    ).config
    base_pool = RandomParticipantPool(config=config, rng=np.random.default_rng(59), participant_id="base_pool")
    shifted_pool = RandomParticipantPool(config=config, rng=np.random.default_rng(59), participant_id="shifted_pool")
    quote = {"best_bid": 99.95, "best_ask": 100.05, "midprice": 100.0, "spread": 0.1, "last_trade_price": 100.0}

    base_market_count = sum(
        1 for _ in range(300) if base_pool._sample_execution_style("buy", quote, {}) == "market"
    )
    shifted_market_count = sum(
        1
        for _ in range(300)
        if shifted_pool._sample_execution_style("buy", quote, {"market_order_ratio_shift": 0.7}) == "market"
    )

    assert shifted_market_count > base_market_count
