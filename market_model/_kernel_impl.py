from __future__ import annotations

import math
import time
from collections import defaultdict, deque
from copy import deepcopy
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np

from .asset import SyntheticEquityAsset
from .config import MarketConfig
from .events import EventEngine
from .execution import OrderBook
from .hierarchy import MarketHierarchy, make_node_state
from .logging import RunLogger
from .microstructure import (
    AssetMicrostructureState,
    MicrostructureUpdateInput,
    compose_microstructure_overlay,
    initial_microstructure_state,
    order_flow_summary,
    reserve_activation_profile,
    update_microstructure_state,
)
from .participants import RandomParticipantPool
from .relationships import CrossAssetRelationshipEngine
from .stubs import FlatFundamentalModel, NullHumanAdminLayer, NullMacroEngine, NullNewsEngine
from .types import MarketSnapshot, OrderIntent, QuoteState


@dataclass(slots=True)
class _AssetRuntime:
    asset: SyntheticEquityAsset
    execution_engine: OrderBook
    participants: RandomParticipantPool
    last_price: float
    return_window: deque[float]
    volume_window: deque[int]
    microstructure_state: AssetMicrostructureState


class MarketSimulation:
    BOOK_SNAPSHOT_DEPTH = 64
    EVENT_TAIL_LENGTH = 120
    LEVEL_SESSION_TAIL_LENGTH = 320
    STAGE_DETAIL_SEQUENCE = [
        "events_and_inputs.events_step",
        "events_and_inputs.fundamentals_step",
        "events_and_inputs.news_step",
        "events_and_inputs.macro_step",
        "events_and_inputs.admin_step",
        "raw_event_state.event_reference_prices",
        "raw_event_state.events_public_state",
        "modifier_state.collect_origin_effects",
        "modifier_state.propagate_origin_effects",
        "modifier_state.lagged_parent_feedback",
        "modifier_state.compose_distribution_channels",
        "modifier_state.finalize_modifier_rows",
        "modifier_state.microstructure_overlay",
        "aggregate_state.sync_primary_aliases",
        "aggregate_state.aggregate_node_metrics",
        "aggregate_state.aggregate_node_metrics.seed_asset_metrics",
        "aggregate_state.aggregate_node_metrics.rollup_parent_nodes",
        "aggregate_state.update_node_modifier_metrics",
        "aggregate_state.update_asset_modifier_metrics",
        "aggregate_state.refresh_hierarchy_states.build_modifier_summary",
        "aggregate_state.refresh_hierarchy_states.rolling_stats",
        "aggregate_state.refresh_hierarchy_states.set_node_state",
        "history_record.primary_modifier_copy",
        "history_record.history_node_series_snapshot",
        "history_record.node_series_point.current_node_volume",
        "history_record.node_series_point.current_node_trade_count",
        "history_record.node_series_point.asset_quote",
        "history_record.build_row",
        "history_record.append_history",
    ]
    ASSET_DETAIL_SEQUENCE = [
        "prepare_decision.build_asset_observation.get_quote",
        "prepare_decision.build_asset_observation.asset_statistics",
        "prepare_decision.build_asset_observation.asset_event_view",
        "prepare_decision.build_asset_observation.compact_modifier_payload",
        "prepare_decision.build_asset_observation.observe_market",
        "prepare_decision.snapshot_book",
        "prepare_decision.decide_action",
        "reserve_build.build_reserve_intents",
        "execution.log_orders",
        "execution.submit_orders",
        "execution.log_execution",
        "post_trade.update_last_price",
        "post_trade.update_after_execution",
        "post_trade.ingest_level_transitions",
        "post_trade.refresh_bootstrap_book",
        "post_trade.sync_active_level_session_quantities",
        "post_trade.end_of_tick",
        "post_trade.decorate_participant_state",
        "post_trade.compute_ohlcv",
        "post_trade.update_asset_microstructure.reserve_fill_summary",
        "post_trade.update_asset_microstructure.build_update_input",
        "post_trade.update_asset_microstructure.apply_state",
        "post_trade.microstructure_to_dict",
        "logging.market_snapshot",
        "logging.log_quote",
        "logging.log_microstructure",
    ]

    DEFAULT_PROPAGATION_MATRIX: dict[str, dict[str, float]] = {
        "market": {"market": 1.0, "sector": 0.94, "industry": 0.82, "asset": 0.72},
        "sector": {"sector": 1.0, "industry": 0.9, "asset": 0.8},
        "industry": {"industry": 1.0, "asset": 0.88},
        "asset": {"asset": 1.0},
    }
    DEFAULT_RETURN_FEEDBACK_MATRIX: dict[str, dict[str, float]] = {
        "market": {"sector": 0.85, "industry": 0.7, "asset": 0.58},
        "sector": {"industry": 0.9, "asset": 0.78},
        "industry": {"asset": 0.95},
    }
    DEFAULT_COMPONENT_MULTIPLIERS: dict[str, float] = {
        "transient": 1.0,
        "expected": 0.82,
        "surprise": 1.08,
        "persistent": 0.95,
    }

    def __init__(self, config: MarketConfig | dict[str, Any] | None = None):
        self.config = MarketConfig.from_dict(config if isinstance(config, dict) or config is None else config.to_dict())
        self.hierarchy = MarketHierarchy(self.config.hierarchy)
        self.primary_asset_node = self.hierarchy.get_node(self.hierarchy.primary_asset_id)
        self.asset_membership = {asset_id: dict(membership) for asset_id, membership in self.hierarchy.asset_membership.items()}
        self._asset_ids_under_node = {
            node.id: [asset.id for asset in self.hierarchy.get_assets_under_node(node.id)]
            for node in self.config.hierarchy.nodes
        }
        self._asset_weights_within_node = self._build_asset_weights_within_node()
        self.relationship_engine = CrossAssetRelationshipEngine(
            self.config.relationships,
            self.hierarchy,
            self._initial_node_value_map(),
        )

        self.seed_sequence = np.random.SeedSequence(self.config.rng_seed)
        spawned_seeds = self.seed_sequence.spawn(len(self.hierarchy.asset_ids) + 1)
        participant_seeds = spawned_seeds[:-1]
        event_seed = spawned_seeds[-1]
        self.event_rng = np.random.default_rng(event_seed)

        self.tick = 0
        self.history: list[dict[str, Any]] = []
        self._history_limit = None if self.config.n_ticks > 0 else max(240, self.config.history_tail_length * 24)
        self._level_session_seq = 0
        self._active_level_sessions: dict[tuple[str, float], dict[str, Any]] = {}
        self._closed_level_sessions: list[dict[str, Any]] = []
        self._performance_history: deque[dict[str, Any]] = deque(maxlen=max(1, int(self.config.performance_history_length)))
        self._latest_performance_profile: dict[str, Any] | None = None

        self.asset_runtimes = self._build_asset_runtimes(participant_seeds)
        self._sync_primary_aliases()

        self.node_states = self._initialize_hierarchy_states()
        self.events = EventEngine(
            config=self.config.event_model,
            rng=self.event_rng,
            hierarchy=self.hierarchy,
            initial_node_values=self._initial_node_value_map(),
            primary_node_id=self.hierarchy.primary_asset_id,
        )
        self.logger = RunLogger(self.config)

        self.fundamentals = FlatFundamentalModel()
        self.news = NullNewsEngine()
        self.macro = NullMacroEngine()
        self.admin = NullHumanAdminLayer()

        for runtime in self.asset_runtimes.values():
            self._refresh_bootstrap_book(runtime=runtime, reference_price=runtime.last_price)

        self._latest_raw_event_state: dict[str, Any] | None = None
        self._latest_modifier_state: dict[str, Any] | None = None
        self._recompute_live_state(force_reset=True)

    def _build_asset_runtimes(self, participant_seeds: list[np.random.SeedSequence]) -> dict[str, _AssetRuntime]:
        runtimes: dict[str, _AssetRuntime] = {}
        return_window_length = max(self.config.rolling_window, self.config.microstructure.long_term_window)
        for asset_id, participant_seed in zip(self.hierarchy.asset_ids, participant_seeds, strict=True):
            node = self.hierarchy.get_node(asset_id)
            membership = self.asset_membership[asset_id]
            start_price = self._resolve_initial_node_value(asset_id)
            asset = SyntheticEquityAsset(
                asset_id=str(node.metadata.get("asset_id") or node.metadata.get("symbol") or node.id),
                display_name=str(node.metadata.get("display_name") or node.name),
                price_floor=self.config.price_floor,
                min_tick=self.config.min_tick,
                node_id=node.id,
                market_id=membership["market_id"],
                sector_id=membership["sector_id"],
                industry_id=membership["industry_id"],
                asset_class=str(node.metadata.get("asset_class") or "equity"),
            )
            runtimes[asset_id] = _AssetRuntime(
                asset=asset,
                execution_engine=OrderBook(
                    min_tick=self.config.min_tick,
                    price_floor=self.config.price_floor,
                    last_trade_price=start_price,
                ),
                participants=RandomParticipantPool(
                    config=self.config,
                    rng=np.random.default_rng(participant_seed),
                    participant_id=f"group_{asset_id.replace('.', '_')}",
                ),
                last_price=float(start_price),
                return_window=deque(maxlen=return_window_length),
                volume_window=deque(maxlen=self.config.rolling_window),
                microstructure_state=initial_microstructure_state(self.config.microstructure),
            )
        return runtimes

    def _primary_runtime(self) -> _AssetRuntime:
        return self.asset_runtimes[self.hierarchy.primary_asset_id]

    def _sync_primary_aliases(self) -> None:
        primary = self._primary_runtime()
        self.asset = primary.asset
        self.execution_engine = primary.execution_engine
        self.participants = primary.participants
        self.last_price = primary.last_price
        self.return_window = primary.return_window
        self.volume_window = primary.volume_window

    def _has_tick_limit(self) -> bool:
        return self.config.n_ticks > 0

    def _is_done(self) -> bool:
        return self._has_tick_limit() and self.tick >= self.config.n_ticks

    def _remaining_ticks(self) -> int | None:
        if not self._has_tick_limit():
            return None
        return max(0, self.config.n_ticks - self.tick)

    @staticmethod
    def _elapsed_ms(start_time: float, end_time: float | None = None) -> float:
        stop = time.perf_counter() if end_time is None else end_time
        return max(0.0, (stop - start_time) * 1000.0)

    @staticmethod
    def _accumulate_timing(
        timings: dict[str, float] | None,
        name: str,
        start_time: float,
        end_time: float | None = None,
    ) -> None:
        if timings is None:
            return
        stop = time.perf_counter() if end_time is None else end_time
        timings[name] = float(timings.get(name, 0.0) or 0.0) + MarketSimulation._elapsed_ms(start_time, stop)

    def _record_performance_profile(self, profile: dict[str, Any]) -> None:
        if not self.config.performance_tracking_enabled:
            self._latest_performance_profile = None
            return
        stored = deepcopy(profile)
        self._latest_performance_profile = stored
        self._performance_history.append(stored)
        self.logger.log_performance(int(stored.get("tick", self.tick) or self.tick), stored)

    @staticmethod
    def _world_step_breakdown_line(label: str, count: int | str, depth: int = 0) -> str:
        return f'{"  " * max(0, depth)}{label} ({count})'

    def _world_step_breakdown(self) -> dict[str, Any]:
        asset_count = len(self.hierarchy.asset_ids)
        node_count = len(self.config.hierarchy.nodes)
        non_asset_node_ids = [node.id for node in self.config.hierarchy.nodes if node.type != "asset"]
        non_asset_node_count = len(non_asset_node_ids)
        ancestor_link_count = sum(len(self.hierarchy.get_ancestors(node.id)) for node in self.config.hierarchy.nodes)
        descendant_asset_reference_count = sum(len(self._asset_ids_under_node[node_id]) for node_id in non_asset_node_ids)
        history_recursive_lookup_count = node_count + descendant_asset_reference_count
        latest_origin_signal_count = (
            len(self._collect_origin_effects(self._latest_raw_event_state))
            if self._latest_raw_event_state is not None
            else 0
        )
        reserve_curve_levels = max(1, int(self.config.microstructure.reserve_curve_levels))
        max_reserve_curve_builds = asset_count * 2
        max_reserve_order_id_calls = max_reserve_curve_builds * reserve_curve_levels
        function_hierarchy = [
            self._world_step_breakdown_line("Asset Loop", f"{asset_count} assets"),
            self._world_step_breakdown_line("Prepare Decision", asset_count, depth=1),
            self._world_step_breakdown_line("Build observation / _build_asset_observation", asset_count, depth=2),
            self._world_step_breakdown_line("execution_engine.get_quote", asset_count, depth=3),
            self._world_step_breakdown_line("_asset_statistics", asset_count, depth=3),
            self._world_step_breakdown_line("_asset_event_view", asset_count, depth=3),
            self._world_step_breakdown_line("_compact_modifier_payload", asset_count, depth=3),
            self._world_step_breakdown_line("runtime.participants.observe_market", asset_count, depth=3),
            self._world_step_breakdown_line("runtime.execution_engine.snapshot_book", asset_count, depth=2),
            self._world_step_breakdown_line("Decide participant action / runtime.participants.decide_action", asset_count, depth=2),
            self._world_step_breakdown_line("Reserve Build", asset_count, depth=1),
            self._world_step_breakdown_line("Build reserve intents / _build_reserve_intents", asset_count, depth=2),
            self._world_step_breakdown_line("order_flow_summary", asset_count, depth=3),
            self._world_step_breakdown_line("reserve_activation_profile", asset_count, depth=3),
            self._world_step_breakdown_line("Build reserve curves", f"0-{max_reserve_curve_builds}", depth=3),
            self._world_step_breakdown_line("_reserve_reference_price", f"0-{max_reserve_curve_builds}", depth=4),
            self._world_step_breakdown_line("_reserve_order_id", f"0-{max_reserve_order_id_calls}", depth=4),
            self._world_step_breakdown_line("Execution", asset_count, depth=1),
            self._world_step_breakdown_line("logger.log_orders", asset_count, depth=2),
            self._world_step_breakdown_line("Submit orders / runtime.execution_engine.submit_orders", asset_count, depth=2),
            self._world_step_breakdown_line("logger.log_execution", asset_count, depth=2),
            self._world_step_breakdown_line("Post Trade", asset_count, depth=1),
            self._world_step_breakdown_line("runtime.participants.update_after_execution", asset_count, depth=2),
            self._world_step_breakdown_line("_refresh_bootstrap_book", asset_count, depth=2),
            self._world_step_breakdown_line("runtime.participants.end_of_tick", asset_count, depth=2),
            self._world_step_breakdown_line("_asset_event_view", asset_count, depth=2),
            self._world_step_breakdown_line("_compact_modifier_payload", asset_count, depth=2),
            self._world_step_breakdown_line("Update runtime and microstructure / _update_asset_microstructure", asset_count, depth=2),
            self._world_step_breakdown_line("_reserve_fill_summary", asset_count, depth=3),
            self._world_step_breakdown_line("update_microstructure_state", asset_count, depth=3),
            self._world_step_breakdown_line("order_flow_summary", asset_count, depth=4),
            self._world_step_breakdown_line("Logging", asset_count, depth=1),
            self._world_step_breakdown_line("execution_engine.get_quote", asset_count, depth=2),
            self._world_step_breakdown_line("_asset_statistics", asset_count, depth=2),
            self._world_step_breakdown_line("Log quote / logger.log_quote", asset_count, depth=2),
            self._world_step_breakdown_line("Log microstructure / logger.log_microstructure", asset_count, depth=2),
            self._world_step_breakdown_line("Aggregate State", 1),
            self._world_step_breakdown_line("_sync_primary_aliases", 1, depth=1),
            self._world_step_breakdown_line("_aggregate_node_metrics", 1, depth=1),
            self._world_step_breakdown_line("Seed asset metrics", asset_count, depth=2),
            self._world_step_breakdown_line("Roll up parent nodes", non_asset_node_count, depth=2),
            self._world_step_breakdown_line("_refresh_hierarchy_states", 1, depth=1),
            self._world_step_breakdown_line("_rolling_stats_for_node", node_count, depth=2),
            self._world_step_breakdown_line("_asset_statistics", asset_count, depth=3),
            self._world_step_breakdown_line("_set_node_state", node_count, depth=2),
            self._world_step_breakdown_line("History Record", 1),
            self._world_step_breakdown_line("_record_tick", 1, depth=1),
            self._world_step_breakdown_line("_history_node_series_snapshot", 1, depth=2),
            self._world_step_breakdown_line("_node_series_point", node_count, depth=3),
            self._world_step_breakdown_line("_current_node_volume", history_recursive_lookup_count, depth=4),
            self._world_step_breakdown_line("_current_node_trade_count", history_recursive_lookup_count, depth=4),
            self._world_step_breakdown_line("execution_engine.get_quote", asset_count, depth=4),
            self._world_step_breakdown_line("Modifier State", 1),
            self._world_step_breakdown_line("_compute_modifier_state", 1, depth=1),
            self._world_step_breakdown_line("_collect_origin_effects", 1, depth=2),
            self._world_step_breakdown_line(
                "Propagate origin effects across hierarchy",
                f"{latest_origin_signal_count} latest signals x {node_count} nodes",
                depth=2,
            ),
            self._world_step_breakdown_line(
                "Compute lagged parent return feedback",
                f"{ancestor_link_count} ancestor links",
                depth=2,
            ),
            self._world_step_breakdown_line("_compose_distribution_channels", node_count, depth=2),
            self._world_step_breakdown_line("_microstructure_overlay", asset_count, depth=2),
            self._world_step_breakdown_line("compose_microstructure_overlay", asset_count, depth=3),
            self._world_step_breakdown_line("Raw Event State", 1),
            self._world_step_breakdown_line("_raw_event_state", 1, depth=1),
            self._world_step_breakdown_line("_event_reference_prices", 1, depth=2),
            self._world_step_breakdown_line("events.public_state", 1, depth=2),
            self._world_step_breakdown_line("Events and Inputs", 1),
            self._world_step_breakdown_line("events.step", 1, depth=1),
            self._world_step_breakdown_line("fundamentals.step", 1, depth=1),
            self._world_step_breakdown_line("news.step", 1, depth=1),
            self._world_step_breakdown_line("macro.step", 1, depth=1),
            self._world_step_breakdown_line("admin.step", 1, depth=1),
            self._world_step_breakdown_line("State Payload", "0-1"),
            self._world_step_breakdown_line("_snapshot", "0-1", depth=1),
            self._world_step_breakdown_line("_books_by_asset", "0-1", depth=1),
            self._world_step_breakdown_line("_hierarchy_health", "0-1", depth=1),
        ]
        function_calls = [
            self._world_step_breakdown_line("_build_asset_observation", asset_count),
            self._world_step_breakdown_line("runtime.participants.observe_market", asset_count),
            self._world_step_breakdown_line("runtime.execution_engine.snapshot_book", asset_count),
            self._world_step_breakdown_line("runtime.participants.decide_action", asset_count),
            self._world_step_breakdown_line("_build_reserve_intents", asset_count),
            self._world_step_breakdown_line("order_flow_summary", asset_count * 2),
            self._world_step_breakdown_line("reserve_activation_profile", asset_count),
            self._world_step_breakdown_line("_reserve_reference_price", f"0-{max_reserve_curve_builds}"),
            self._world_step_breakdown_line("_reserve_order_id", f"0-{max_reserve_order_id_calls}"),
            self._world_step_breakdown_line("logger.log_orders", asset_count),
            self._world_step_breakdown_line("runtime.execution_engine.submit_orders", asset_count),
            self._world_step_breakdown_line("logger.log_execution", asset_count),
            self._world_step_breakdown_line("runtime.participants.update_after_execution", asset_count),
            self._world_step_breakdown_line("_refresh_bootstrap_book", asset_count),
            self._world_step_breakdown_line("runtime.participants.end_of_tick", asset_count),
            self._world_step_breakdown_line("_update_asset_microstructure", asset_count),
            self._world_step_breakdown_line("_reserve_fill_summary", asset_count),
            self._world_step_breakdown_line("update_microstructure_state", asset_count),
            self._world_step_breakdown_line("logger.log_quote", asset_count),
            self._world_step_breakdown_line("logger.log_microstructure", asset_count),
            self._world_step_breakdown_line("_asset_event_view", asset_count * 2),
            self._world_step_breakdown_line("_compact_modifier_payload", asset_count * 2 + 1),
            self._world_step_breakdown_line("_asset_statistics", asset_count * 3),
            self._world_step_breakdown_line("execution_engine.get_quote", asset_count * 3 + 1),
            self._world_step_breakdown_line("_sync_primary_aliases", 1),
            self._world_step_breakdown_line("_compute_modifier_state", 1),
            self._world_step_breakdown_line("_collect_origin_effects", 1),
            self._world_step_breakdown_line("_compose_distribution_channels", node_count),
            self._world_step_breakdown_line("_microstructure_overlay", asset_count),
            self._world_step_breakdown_line("compose_microstructure_overlay", asset_count),
            self._world_step_breakdown_line("_raw_event_state", 1),
            self._world_step_breakdown_line("_event_reference_prices", 1),
            self._world_step_breakdown_line("events.public_state", 1),
            self._world_step_breakdown_line("_aggregate_node_metrics", 1),
            self._world_step_breakdown_line("_refresh_hierarchy_states", 1),
            self._world_step_breakdown_line("_rolling_stats_for_node", node_count),
            self._world_step_breakdown_line("_set_node_state", node_count),
            self._world_step_breakdown_line("_record_tick", 1),
            self._world_step_breakdown_line("_history_node_series_snapshot", 1),
            self._world_step_breakdown_line("_node_series_point", node_count),
            self._world_step_breakdown_line("_current_node_volume", history_recursive_lookup_count),
            self._world_step_breakdown_line("_current_node_trade_count", history_recursive_lookup_count),
        ]
        return {
            "asset_count": asset_count,
            "hierarchy_node_count": node_count,
            "non_asset_node_count": non_asset_node_count,
            "history_recursive_lookup_count": history_recursive_lookup_count,
            "latest_origin_signal_count": latest_origin_signal_count,
            "ancestor_link_count": ancestor_link_count,
            "reserve_curve_levels": reserve_curve_levels,
            "function_hierarchy": function_hierarchy,
            "function_calls": function_calls,
        }

    def performance_state(self) -> dict[str, Any]:
        breakdown = self._world_step_breakdown()
        if not self.config.performance_tracking_enabled:
            return {"enabled": False, "sample_count": 0, "latest": None, "summary": None, "breakdown": breakdown}

        history = list(self._performance_history)
        latest = deepcopy(self._latest_performance_profile) if self._latest_performance_profile is not None else None
        if latest is None and history:
            latest = deepcopy(history[-1])

        if not history:
            return {"enabled": True, "sample_count": 0, "latest": latest, "summary": None, "breakdown": breakdown}

        def average(values: list[float]) -> float:
            return float(sum(values) / len(values)) if values else 0.0

        stage_names = list((history[-1].get("stage_timings_ms", {}) or {}).keys())
        stage_detail_names = list((history[-1].get("stage_detail_timings_ms", {}) or {}).keys())
        asset_stage_names = list((history[-1].get("asset_stage_totals_ms", {}) or {}).keys())
        asset_detail_names = list((history[-1].get("asset_detail_totals_ms", {}) or {}).keys())
        average_stage_timings = {
            name: average([float((row.get("stage_timings_ms", {}) or {}).get(name, 0.0) or 0.0) for row in history])
            for name in stage_names
        }
        average_stage_detail_timings = {
            name: average([float((row.get("stage_detail_timings_ms", {}) or {}).get(name, 0.0) or 0.0) for row in history])
            for name in stage_detail_names
        }
        average_asset_stage_timings = {
            name: average([float((row.get("asset_stage_totals_ms", {}) or {}).get(name, 0.0) or 0.0) for row in history])
            for name in asset_stage_names
        }
        average_asset_detail_timings = {
            name: average([float((row.get("asset_detail_totals_ms", {}) or {}).get(name, 0.0) or 0.0) for row in history])
            for name in asset_detail_names
        }
        bottleneck_candidates = {
            **average_stage_timings,
            **{f"asset.{name}": value for name, value in average_asset_stage_timings.items()},
        }
        bottleneck_stage, bottleneck_ms = max(
            bottleneck_candidates.items(),
            key=lambda item: item[1],
            default=("unknown", 0.0),
        )
        summary = {
            "average_total_ms": average([float(row.get("total_ms", 0.0) or 0.0) for row in history]),
            "max_total_ms": max(float(row.get("total_ms", 0.0) or 0.0) for row in history),
            "average_mean_asset_ms": average([float(row.get("mean_asset_ms", 0.0) or 0.0) for row in history]),
            "average_stage_timings_ms": average_stage_timings,
            "average_stage_detail_timings_ms": average_stage_detail_timings,
            "average_asset_stage_timings_ms": average_asset_stage_timings,
            "average_asset_detail_timings_ms": average_asset_detail_timings,
            "bottleneck_stage": bottleneck_stage,
            "bottleneck_ms": float(bottleneck_ms),
        }
        return {
            "enabled": True,
            "sample_count": len(history),
            "latest": latest,
            "summary": summary,
            "breakdown": breakdown,
        }

    def _next_level_session_id(self) -> str:
        session_id = f"LS{self._level_session_seq:08d}"
        self._level_session_seq += 1
        return session_id

    def _trim_level_sessions(self) -> None:
        if len(self._closed_level_sessions) > self.LEVEL_SESSION_TAIL_LENGTH:
            del self._closed_level_sessions[:-self.LEVEL_SESSION_TAIL_LENGTH]

    def _ingest_level_transitions(self, transitions: list[dict[str, Any]]) -> None:
        for transition in transitions:
            if transition.get("bootstrap"):
                continue

            key = (str(transition["side"]), float(transition["price"]))
            event = str(transition.get("event"))
            tick = int(transition["tick"])

            if event == "opened":
                if key in self._active_level_sessions:
                    continue
                quantity = int(transition.get("quantity", 0) or 0)
                self._active_level_sessions[key] = {
                    "session_id": self._next_level_session_id(),
                    "side": key[0],
                    "price": key[1],
                    "start_tick": tick,
                    "end_tick": None,
                    "status": "active",
                    "marker": None,
                    "initial_quantity": quantity,
                    "current_quantity": quantity,
                }
                continue

            if event == "closed":
                session = self._active_level_sessions.pop(key, None)
                if session is None:
                    continue
                reason = str(transition.get("reason", "fill"))
                session["end_tick"] = tick
                session["status"] = reason
                session["marker"] = "circle" if reason == "fill" else "x"
                session["current_quantity"] = 0
                self._closed_level_sessions.append(session)
                self._trim_level_sessions()

    def _sync_active_level_session_quantities(self) -> None:
        quantities = self.execution_engine.snapshot_level_quantities()
        for key, session in list(self._active_level_sessions.items()):
            session["current_quantity"] = int(quantities.get(key, 0) or 0)

    @staticmethod
    def _copy_rows(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        return [row.copy() for row in rows]

    def _copy_history_rows(
        self,
        rows: list[dict[str, Any]],
        *,
        requested_node_ids: set[str] | None = None,
    ) -> list[dict[str, Any]]:
        copied_rows: list[dict[str, Any]] = []
        for row in rows:
            payload = row.copy()
            node_series = row.get("node_series")
            if isinstance(node_series, dict):
                if requested_node_ids is None:
                    payload["node_series"] = {key: dict(value) for key, value in node_series.items()}
                else:
                    payload["node_series"] = {
                        key: dict(value)
                        for key, value in node_series.items()
                        if key in requested_node_ids
                    }
            copied_rows.append(payload)
        return copied_rows

    def _visible_level_sessions(self, min_visible_tick: int) -> list[dict[str, Any]]:
        visible: list[dict[str, Any]] = []
        for session in self._closed_level_sessions:
            end_tick = int(session.get("end_tick") or 0)
            if end_tick >= min_visible_tick:
                visible.append(dict(session))
        for session in self._active_level_sessions.values():
            visible.append(dict(session))
        visible.sort(key=lambda item: (float(item["price"]), int(item["start_tick"]), str(item["side"])))
        return visible

    def _visible_order_sessions_for_asset(self, asset_id: str, min_visible_tick: int) -> list[dict[str, Any]]:
        submissions: list[dict[str, Any]] = []
        for sequence, row in enumerate(self.logger.order_log):
            if row.get("node_id") != asset_id:
                continue
            if row.get("order_type") not in {"limit", "adaptive"}:
                continue
            if row.get("limit_price") is None:
                continue
            submissions.append({**dict(row), "_submission_sequence": sequence})

        if not submissions:
            return []

        fills_by_order_id: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for row in self.logger.trade_log:
            if row.get("node_id") != asset_id:
                continue
            tick = int(row.get("tick") or 0)
            quantity = int(row.get("quantity") or 0)
            fill_event = {"tick": tick, "quantity": quantity}
            buy_order_id = row.get("buy_order_id")
            sell_order_id = row.get("sell_order_id")
            if buy_order_id:
                fills_by_order_id[str(buy_order_id)].append(dict(fill_event))
            if sell_order_id:
                fills_by_order_id[str(sell_order_id)].append(dict(fill_event))

        cancellations_by_order_id: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for row in self.logger.cancel_log:
            if row.get("node_id") != asset_id:
                continue
            order_id = row.get("order_id")
            if order_id:
                cancellations_by_order_id[str(order_id)].append(dict(row))

        rejections_by_order_id: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for row in self.logger.warning_log:
            if row.get("node_id") != asset_id:
                continue
            order_id = row.get("order_id")
            if order_id:
                rejections_by_order_id[str(order_id)].append(dict(row))

        submission_positions_by_order_id: dict[str, list[int]] = defaultdict(list)
        for position, submission in enumerate(submissions):
            submission_positions_by_order_id[str(submission["order_id"])].append(position)

        next_submission_tick_by_position: dict[int, int] = {}
        previous_submission_tick_by_position: dict[int, int] = {}
        for positions in submission_positions_by_order_id.values():
            for current_position, next_position in zip(positions, positions[1:], strict=False):
                next_submission_tick_by_position[current_position] = int(submissions[next_position]["tick"])
                previous_submission_tick_by_position[next_position] = int(submissions[current_position]["tick"])

        segments: list[dict[str, Any]] = []
        for position, submission in enumerate(submissions):
            order_id = str(submission["order_id"])
            start_tick = int(submission["tick"])
            next_submission_tick = next_submission_tick_by_position.get(position)
            previous_submission_tick = previous_submission_tick_by_position.get(position)
            quantity = int(submission.get("quantity") or 0)
            is_reused_submission = previous_submission_tick is not None

            cancellation = next(
                (
                    row
                    for row in cancellations_by_order_id.get(order_id, [])
                    if (
                        int(row.get("tick") or 0) > start_tick
                        or (int(row.get("tick") or 0) == start_tick and not is_reused_submission)
                    )
                    and (next_submission_tick is None or int(row.get("tick") or 0) <= next_submission_tick)
                ),
                None,
            )
            rejection = next(
                (
                    row
                    for row in rejections_by_order_id.get(order_id, [])
                    if int(row.get("tick") or 0) >= start_tick
                    and (next_submission_tick is None or int(row.get("tick") or 0) <= next_submission_tick)
                ),
                None,
            )

            filled_quantity = 0
            full_fill_tick: int | None = None
            for fill in fills_by_order_id.get(order_id, []):
                fill_tick = int(fill["tick"])
                if fill_tick < start_tick:
                    continue
                if next_submission_tick is not None and fill_tick >= next_submission_tick:
                    continue
                filled_quantity += int(fill["quantity"] or 0)
                if full_fill_tick is None and filled_quantity >= quantity:
                    filled_quantity = quantity
                    full_fill_tick = fill_tick
                    break

            terminal_candidates: list[tuple[int, int, str]] = []
            if full_fill_tick is not None:
                terminal_candidates.append((full_fill_tick, 0, "filled"))
            if cancellation is not None:
                cancellation_tick = int(cancellation.get("tick") or 0)
                cancellation_status = "replaced" if next_submission_tick == cancellation_tick else "cancelled"
                terminal_candidates.append((cancellation_tick, 1, cancellation_status))
            if rejection is not None:
                terminal_candidates.append((int(rejection.get("tick") or 0), 2, "rejected"))
            if next_submission_tick is not None:
                terminal_candidates.append((next_submission_tick, 3, "replaced"))

            if terminal_candidates:
                end_tick, _, status = min(terminal_candidates, key=lambda item: (item[0], item[1]))
            else:
                end_tick = None
                status = "active"

            visible_end_tick = self.tick if end_tick is None else end_tick
            if visible_end_tick < min_visible_tick:
                continue

            if end_tick is not None and end_tick < start_tick:
                continue

            segments.append(
                {
                    "session_id": f"OS{submission['_submission_sequence']:08d}",
                    "order_id": order_id,
                    "owner_id": submission.get("owner_id"),
                    "side": str(submission["side"]),
                    "order_type": str(submission["order_type"]),
                    "price": float(submission["limit_price"]),
                    "start_tick": start_tick,
                    "end_tick": end_tick,
                    "status": status,
                    "quantity": quantity,
                    "filled_quantity": min(quantity, filled_quantity),
                    "remaining_quantity": max(0, quantity - min(quantity, filled_quantity)),
                }
            )

        segments.sort(key=lambda item: (int(item["start_tick"]), float(item["price"]), str(item["side"]), str(item["order_id"])))
        return segments

    def _order_sessions_by_asset(self, min_visible_tick: int) -> dict[str, list[dict[str, Any]]]:
        return {
            asset_id: self._visible_order_sessions_for_asset(asset_id, min_visible_tick)
            for asset_id in self.hierarchy.asset_ids
        }

    def _bootstrap_order_id(self, side: str, level: int, asset_id: str) -> str:
        prefix = "BID" if side == "buy" else "ASK"
        asset_token = asset_id.replace(".", "_")
        return f"BOOT_{asset_token}_{prefix}_{level}"

    def _refresh_bootstrap_book(self, runtime: _AssetRuntime | None = None, reference_price: float | None = None) -> None:
        runtime = runtime or self._primary_runtime()
        levels = self.config.bootstrap_book_levels
        asset_id = runtime.asset.node_id
        for level in range(1, levels + 1):
            runtime.execution_engine.cancel_order(self._bootstrap_order_id("buy", level, asset_id), owner_id="__bootstrap__")
            runtime.execution_engine.cancel_order(self._bootstrap_order_id("sell", level, asset_id), owner_id="__bootstrap__")

        if levels <= 0 or self.config.bootstrap_level_size <= 0:
            return

        quote = runtime.execution_engine.get_quote()
        reference = reference_price or quote.midprice or quote.last_trade_price or runtime.last_price

        orders: list[OrderIntent] = []
        for level in range(1, levels + 1):
            bid_price = max(self.config.price_floor, reference - level * self.config.bootstrap_price_step)
            ask_price = max(self.config.price_floor, reference + level * self.config.bootstrap_price_step)
            orders.append(
                OrderIntent(
                    order_id=self._bootstrap_order_id("buy", level, asset_id),
                    owner_id="__bootstrap__",
                    side="buy",
                    quantity=self.config.bootstrap_level_size,
                    order_type="limit",
                    limit_price=bid_price,
                    created_tick=self.tick,
                    metadata={"bootstrap": True, "level": level, "asset_id": asset_id},
                )
            )
            orders.append(
                OrderIntent(
                    order_id=self._bootstrap_order_id("sell", level, asset_id),
                    owner_id="__bootstrap__",
                    side="sell",
                    quantity=self.config.bootstrap_level_size,
                    order_type="limit",
                    limit_price=ask_price,
                    created_tick=self.tick,
                    metadata={"bootstrap": True, "level": level, "asset_id": asset_id},
                )
            )

        runtime.execution_engine.submit_orders(orders, tick=self.tick)

    def _history_tail(self) -> list[dict[str, Any]]:
        return self.history[-self.config.history_tail_length :]

    def _history_window(self, history_limit: int | None = None) -> list[dict[str, Any]]:
        if history_limit is None:
            return self.history
        return self.history[-history_limit:]

    def _min_visible_tick(self, history_rows: list[dict[str, Any]]) -> int:
        if history_rows:
            return int(history_rows[0]["tick"])
        return max(0, self.tick - self.config.history_tail_length + 1)

    def _state_event_tails(self) -> dict[str, Any]:
        recent_orders = self._copy_rows(self.logger.order_log[-self.EVENT_TAIL_LENGTH :])
        recent_fills = self._copy_rows(self.logger.trade_log[-self.EVENT_TAIL_LENGTH :])
        recent_cancellations = self._copy_rows(self.logger.cancel_log[-self.EVENT_TAIL_LENGTH :])
        recent_rejections = self._copy_rows(self.logger.warning_log[-self.EVENT_TAIL_LENGTH :])
        return {
            "recent_orders": recent_orders,
            "recent_fills": recent_fills,
            "recent_cancellations": recent_cancellations,
            "recent_rejections": recent_rejections,
            "recent_orders_by_asset": self._rows_by_asset(self.logger.order_log, limit=self.EVENT_TAIL_LENGTH),
            "recent_fills_by_asset": self._rows_by_asset(self.logger.trade_log, limit=self.EVENT_TAIL_LENGTH),
            "recent_cancellations_by_asset": self._rows_by_asset(self.logger.cancel_log, limit=self.EVENT_TAIL_LENGTH),
            "recent_rejections_by_asset": self._rows_by_asset(self.logger.warning_log, limit=self.EVENT_TAIL_LENGTH),
        }

    def _asset_statistics(self, asset_id: str) -> dict[str, Any]:
        runtime = self.asset_runtimes[asset_id]
        recent_return = runtime.return_window[-1] if runtime.return_window else 0.0
        realized_vol = float(np.std(runtime.return_window)) if runtime.return_window else 0.0
        avg_volume = float(np.mean(runtime.volume_window)) if runtime.volume_window else 0.0
        microstructure = runtime.microstructure_state
        return {
            "recent_return": recent_return,
            "realized_volatility": realized_vol,
            "average_volume": avg_volume,
            "short_term_momentum": float(microstructure.short_term_momentum),
            "mid_term_momentum": float(microstructure.mid_term_momentum),
            "long_term_momentum": float(microstructure.long_term_momentum),
            "liquidity_fragility": float(microstructure.liquidity_fragility),
            "short_squeeze_risk": float(microstructure.short_squeeze_risk),
            "long_squeeze_risk": float(microstructure.long_squeeze_risk),
        }

    def _statistics(self) -> dict[str, Any]:
        primary_stats = self._asset_statistics(self.hierarchy.primary_asset_id)
        return {
            **primary_stats,
            "history_length": len(self.history),
        }

    def _resolve_initial_node_value(self, node_id: str) -> float:
        node = self.hierarchy.get_node(node_id)
        if node.initial_value is not None:
            return float(node.initial_value)

        asset_nodes = self.hierarchy.get_assets_under_node(node_id)
        weighted_sum = 0.0
        total_weight = 0.0
        for asset_node in asset_nodes:
            initial_value = asset_node.initial_value
            if initial_value is None and asset_node.id == self.hierarchy.primary_asset_id:
                initial_value = self.config.starting_price
            if initial_value is None:
                continue
            weighted_sum += float(initial_value) * asset_node.weight
            total_weight += asset_node.weight

        if total_weight > 0:
            return weighted_sum / total_weight
        return float(self.config.starting_price)

    def _initial_node_value_map(self) -> dict[str, float]:
        return {node.id: self._resolve_initial_node_value(node.id) for node in self.config.hierarchy.nodes}

    def _build_asset_weights_within_node(self) -> dict[str, dict[str, float]]:
        weights_by_node: dict[str, dict[str, float]] = {}
        for node in self.config.hierarchy.nodes:
            asset_weights: dict[str, float] = {}
            for asset_id in self._asset_ids_under_node[node.id]:
                weight = 1.0
                current = self.hierarchy.get_node(asset_id)
                while current.id != node.id:
                    weight *= float(current.weight)
                    parent = self.hierarchy.get_parent(current.id)
                    assert parent is not None
                    current = parent
                asset_weights[asset_id] = weight
            weights_by_node[node.id] = asset_weights
        return weights_by_node

    def _controlled_ancestor_return(self, source_node_id: str, excluded_node_id: str) -> float:
        source_assets = self._asset_weights_within_node.get(source_node_id, {})
        excluded_assets = set(self._asset_ids_under_node.get(excluded_node_id, []))
        if not source_assets:
            return 0.0
        if not excluded_assets:
            return float(self.node_states.get(source_node_id, {}).get("current_return", 0.0) or 0.0)

        current_total = 0.0
        previous_total = 0.0
        included_weight = 0.0
        for asset_id, weight in source_assets.items():
            if asset_id in excluded_assets:
                continue
            state = self.node_states.get(asset_id, {})
            current_value = state.get("current_value")
            previous_value = state.get("previous_value", current_value)
            if current_value is None or previous_value is None:
                continue
            current_total += float(current_value) * weight
            previous_total += float(previous_value) * weight
            included_weight += weight

        if included_weight <= 0.0 or abs(previous_total) < 1e-12:
            return 0.0
        return (current_total - previous_total) / previous_total

    def _event_reference_prices(self) -> dict[str, float]:
        reference_prices: dict[str, float] = {}
        for node in self.config.hierarchy.nodes:
            if node.type == "asset":
                reference_prices[node.id] = float(self.asset_runtimes[node.id].last_price)
                continue
            state_value = self.node_states.get(node.id, {}).get("current_value")
            if state_value is None:
                state_value = self._resolve_initial_node_value(node.id)
            reference_prices[node.id] = float(state_value)
        return reference_prices

    def _initialize_hierarchy_states(self) -> dict[str, dict[str, Any]]:
        node_states: dict[str, dict[str, Any]] = {}
        for node in self.config.hierarchy.nodes:
            state = make_node_state(self._resolve_initial_node_value(node.id))
            state["active_modifier_summary"] = self._empty_modifier_summary(node.id)
            state["rolling_stats"] = {
                "window_length": self.config.rolling_window,
                "recent_return": 0.0,
                "realized_volatility": 0.0,
                "average_volume": 0.0,
            }
            node_states[node.id] = state
        return node_states

    def _empty_modifier_summary(self, node_id: str) -> dict[str, Any]:
        node = self.hierarchy.get_node(node_id)
        return {
            "mode": "modifier_placeholder",
            "node_type": node.type,
            "raw_net_bias": 0.0,
            "net_bias": 0.0,
            "direct_event_term": 0.0,
            "propagated_event_term": 0.0,
            "peer_event_term": 0.0,
            "return_feedback_term": 0.0,
            "peer_term": 0.0,
            "market_factor_term": 0.0,
            "sector_factor_term": 0.0,
            "industry_factor_term": 0.0,
            "transient_term": 0.0,
            "expected_term": 0.0,
            "surprise_term": 0.0,
            "persistent_term": 0.0,
            "flow_damping_scale": 1.0,
            "feedback_damping_scale": 1.0,
            "stability_zscore": 0.0,
            "decoupling_intensity": 0.0,
            "regime_id": "normal",
            "buy_probability_shift": 0.0,
            "price_offset_bias": 0.0,
            "market_order_ratio_shift": 0.0,
            "action_probability_scale": 1.0,
            "quantity_scale": 1.0,
            "source_count": 0,
            "feedback_source_count": 0,
            "peer_source_count": 0,
            "peer_event_source_count": 0,
            "active_transient_count": 0,
            "active_persistent_count": 0,
            "scheduled_count": 0,
            "event_contributions": [],
            "return_feedback_contributions": [],
            "peer_event_contributions": [],
            "peer_contributions": [],
            "distribution_pipeline": {},
            "microstructure": {},
        }

    def _set_node_state(
        self,
        node_id: str,
        *,
        current_value: float | None,
        current_return: float,
        aggregated_child_return: float,
        active_modifier_summary: dict[str, Any],
        rolling_stats: dict[str, Any],
        force_reset: bool = False,
    ) -> None:
        state = self.node_states[node_id]
        previous_value = current_value if force_reset else state.get("current_value", current_value)
        previous_return = 0.0 if force_reset else float(state.get("current_return", 0.0) or 0.0)
        state["previous_value"] = previous_value
        state["current_value"] = current_value
        state["index_proxy"] = current_value
        state["previous_return"] = previous_return
        state["lagged_return"] = previous_return
        state["current_return"] = current_return
        state["aggregated_child_return"] = aggregated_child_return
        state["active_modifier_summary"] = active_modifier_summary
        state["rolling_stats"] = rolling_stats

    def _matrix_value(
        self,
        override_matrix: dict[str, Any],
        default_matrix: dict[str, dict[str, float]],
        source_type: str,
        target_type: str,
    ) -> float:
        override_row = dict(override_matrix.get(source_type, {}) or {})
        if target_type in override_row:
            return float(override_row[target_type])
        return float(default_matrix.get(source_type, {}).get(target_type, 0.0))

    @staticmethod
    def _clip(value: float, low: float, high: float) -> float:
        return max(low, min(high, value))

    def _node_stability_profile(self, node_id: str) -> dict[str, float]:
        state = self.node_states.get(node_id, {})
        rolling_stats = dict(state.get("rolling_stats", {}) or {})
        active_modifier_summary = dict(state.get("active_modifier_summary", {}) or {})
        volatility_floor = max(float(self.config.event_model.stability_volatility_floor), 1e-9)
        current_return = float(state.get("current_return", 0.0) or 0.0)
        lagged_return = float(state.get("lagged_return", 0.0) or 0.0)
        recent_return = float(rolling_stats.get("recent_return", current_return) or current_return)
        realized_volatility = float(rolling_stats.get("realized_volatility", 0.0) or 0.0)
        volatility_scale = max(realized_volatility, volatility_floor)
        return {
            "current_return": current_return,
            "lagged_return": lagged_return,
            "recent_return": recent_return,
            "realized_volatility": realized_volatility,
            "volatility_scale": volatility_scale,
            "current_zscore": abs(current_return) / volatility_scale,
            "recent_zscore": abs(recent_return) / volatility_scale,
            "lagged_zscore": abs(lagged_return) / volatility_scale,
            "return_change_zscore": abs(current_return - lagged_return) / volatility_scale,
            "previous_net_bias": float(active_modifier_summary.get("net_bias", 0.0) or 0.0),
        }

    @staticmethod
    def _zscore_penalty(zscore: float, strength: float) -> float:
        if strength <= 0.0 or zscore <= 1.0:
            return 0.0
        return strength * math.log1p(zscore - 1.0)

    def _feedback_damping_state(self, node_id: str, source_node_id: str, lagged_return: float) -> dict[str, float]:
        strength = float(self.config.event_model.return_feedback_damping)
        target_profile = self._node_stability_profile(node_id)
        source_profile = self._node_stability_profile(source_node_id)
        shared_volatility = max(
            target_profile["volatility_scale"],
            source_profile["volatility_scale"],
            float(self.config.event_model.stability_volatility_floor),
            1e-9,
        )
        source_zscore = abs(lagged_return) / shared_volatility
        target_zscore = target_profile["current_zscore"]
        source_penalty = self._zscore_penalty(source_zscore, 0.55)
        target_penalty = self._zscore_penalty(target_zscore, 0.45)
        directional_penalty = 0.0
        if target_profile["current_return"] * lagged_return > 0.0:
            directional_penalty = 0.35 * math.log1p(max(target_zscore - 1.0, 0.0))
        oscillation_penalty = 0.25 if target_profile["current_return"] * target_profile["lagged_return"] < 0.0 else 0.0
        denominator = 1.0 + strength * (
            source_penalty + target_penalty + directional_penalty + oscillation_penalty
        )
        return {
            "scale": self._clip(1.0 / denominator, 0.08, 1.0),
            "source_zscore": source_zscore,
            "target_zscore": target_zscore,
            "shared_volatility": shared_volatility,
        }

    def _flow_stability_state(
        self,
        node_id: str,
        *,
        raw_net_bias: float,
        clipped_event_term: float,
        clipped_feedback_term: float,
    ) -> dict[str, float]:
        profile = self._node_stability_profile(node_id)
        flow_penalty = float(self.config.event_model.flow_skew_damping) * (
            abs(clipped_event_term) + 0.6 * abs(clipped_feedback_term)
        )
        zscore_penalty = self._zscore_penalty(
            max(profile["current_zscore"], profile["recent_zscore"]),
            float(self.config.event_model.stability_zscore_strength),
        )
        reinforcement_penalty = 0.0
        if profile["current_return"] * raw_net_bias > 0.0:
            reinforcement_penalty = 0.5 * zscore_penalty
        reversal_penalty = 0.0
        if profile["previous_net_bias"] * raw_net_bias < 0.0:
            reversal_penalty = float(self.config.event_model.bias_reversal_damping) * (
                1.0 + 0.5 * min(abs(profile["previous_net_bias"]) + abs(raw_net_bias), 2.0)
            )
        oscillation_penalty = 0.0
        if profile["current_return"] * profile["lagged_return"] < 0.0 and abs(raw_net_bias) > 1e-12:
            oscillation_penalty = 0.5 * float(self.config.event_model.bias_reversal_damping)
        denominator = 1.0 + flow_penalty + zscore_penalty + reinforcement_penalty + reversal_penalty + oscillation_penalty
        return {
            "scale": self._clip(1.0 / denominator, 0.1, 1.0),
            "current_zscore": profile["current_zscore"],
            "recent_zscore": profile["recent_zscore"],
            "previous_net_bias": profile["previous_net_bias"],
        }

    def _extract_numeric_weight(self, value: Any, *, type_key: str | None = None) -> float | None:
        if isinstance(value, (int, float)):
            return float(value)
        if not isinstance(value, dict):
            return None

        if type_key is not None and type_key in value:
            nested = self._extract_numeric_weight(value[type_key], type_key=type_key)
            if nested is not None:
                return nested

        for key in ("weight", "sensitivity", "value", "strength", "multiplier", "default"):
            if key in value:
                nested = self._extract_numeric_weight(value[key], type_key=type_key)
                if nested is not None:
                    return nested
        return None

    def _component_multiplier(self, component: str) -> float:
        override = dict(self.config.event_model.component_multipliers or {})
        if component in override:
            return float(override[component])
        return float(self.DEFAULT_COMPONENT_MULTIPLIERS.get(component, 1.0))

    def _path_distance(self, origin_node_id: str, target_node_id: str) -> int | None:
        if origin_node_id == target_node_id:
            return 0
        current = self.hierarchy.get_parent(target_node_id)
        distance = 1
        while current is not None:
            if current.id == origin_node_id:
                return distance
            current = self.hierarchy.get_parent(current.id)
            distance += 1
        return None

    def _resolve_event_sensitivity(self, node_id: str, signal: dict[str, Any]) -> float:
        node = self.hierarchy.get_node(node_id)
        sensitivity_map = dict(node.event_sensitivity or {})
        origin_type = str(signal["origin_type"])
        for key in (
            str(signal.get("event_type_id") or ""),
            str(signal.get("sensitivity_mapping_key") or ""),
            f"{origin_type}:{signal.get('event_type_id')}",
            "default",
        ):
            if not key or key not in sensitivity_map:
                continue
            value = self._extract_numeric_weight(sensitivity_map[key], type_key=origin_type)
            if value is not None:
                return float(value)
        return 1.0

    def _resolve_return_feedback_sensitivity(self, node_id: str, parent_type: str) -> float:
        node = self.hierarchy.get_node(node_id)
        modifiers = dict(node.distribution_modifiers or {})
        payload = modifiers.get("return_feedback_sensitivity", modifiers.get("returnFeedbackSensitivity"))
        if payload is None:
            return 1.0
        weight = self._extract_numeric_weight(payload, type_key=parent_type)
        return 1.0 if weight is None else float(weight)

    def _resolve_peer_sensitivity(self, node_id: str) -> float:
        node = self.hierarchy.get_node(node_id)
        modifiers = dict(node.distribution_modifiers or {})
        payload = modifiers.get("peer_sensitivity", modifiers.get("peerSensitivity", 1.0))
        weight = self._extract_numeric_weight(payload)
        return 1.0 if weight is None else float(weight)

    def _factor_exposure_overrides(self, node_id: str) -> dict[str, float]:
        node = self.hierarchy.get_node(node_id)
        modifiers = dict(node.distribution_modifiers or {})
        payload = dict(modifiers.get("factor_exposures", modifiers.get("factorExposures", {})) or {})
        resolved: dict[str, float] = {}
        for factor_level in ("market", "sector", "industry"):
            if factor_level in payload:
                resolved[factor_level] = float(payload[factor_level])
        return resolved

    def _base_factor_exposure(self, node_id: str, factor_level: str) -> float:
        explicit = self._factor_exposure_overrides(node_id)
        if factor_level in explicit:
            return float(explicit[factor_level])
        if factor_level == "market":
            base = float(self.config.relationships.market_beta_base)
        elif factor_level == "sector":
            base = float(self.config.relationships.sector_beta_base)
        elif factor_level == "industry":
            base = float(self.config.relationships.industry_beta_base)
        else:
            raise ValueError(f"unknown factor level {factor_level!r}")
        return base * self._resolve_return_feedback_sensitivity(node_id, factor_level)

    def _factor_decoupling_scale(
        self,
        factor_level: str,
        *,
        decoupling_intensity: float,
    ) -> float:
        if decoupling_intensity <= 0.0:
            return 1.0
        decoupling_weight = {
            "market": 0.35,
            "sector": 0.75,
            "industry": 1.0,
        }[factor_level]
        floor = {
            "market": 0.2,
            "sector": 0.12,
            "industry": 0.08,
        }[factor_level]
        reduction = float(self.config.relationships.event_decoupling_strength) * decoupling_intensity * decoupling_weight
        return self._clip(1.0 - reduction, floor, 1.0)

    def _asset_decoupling_intensity(
        self,
        asset_id: str,
        raw_event_state: dict[str, Any],
        regime_snapshot: dict[str, Any],
    ) -> float:
        node_event_state = (raw_event_state.get("node_event_states", {}) or {}).get(asset_id, {})
        if not node_event_state:
            return 0.0
        regime_profile = dict(regime_snapshot.get("profile", {}) or {})
        half_life_multiplier = float(regime_profile.get("decoupling_half_life_multiplier", 1.0) or 1.0)
        half_life = max(
            float(self.config.relationships.event_decoupling_half_life) * max(half_life_multiplier, 1e-6),
            1e-6,
        )
        reference_value = max(
            abs(float(self.asset_runtimes[asset_id].last_price)),
            abs(float(self.node_states.get(asset_id, {}).get("current_value", 0.0) or 0.0)),
            1.0,
        )
        shock_score = 0.0

        for row in node_event_state.get("active_transient_events", []) or []:
            if row.get("origin_node_id") != asset_id:
                continue
            if str(row.get("phase", "")).lower() == "lead_in":
                continue
            surprise = row.get("surprise")
            base_magnitude = row.get("value_delta", 0.0) if surprise is None else surprise
            magnitude = abs(float(base_magnitude or 0.0))
            normalized_magnitude = magnitude / reference_value
            surprise_boost = 1.0 + min(abs(float(row.get("surprise", 0.0) or 0.0)) / reference_value, 1.5)
            age_ticks = max(0, int(row.get("age_ticks", 0) or 0))
            decay = 0.5 ** (age_ticks / half_life)
            shock_score += min(1.0, normalized_magnitude * 10.0 * surprise_boost) * decay

        for row in node_event_state.get("active_persistent_events", []) or []:
            if row.get("origin_node_id") != asset_id:
                continue
            magnitude = abs(float(row.get("current_contribution", row.get("active_delta", 0.0)) or 0.0))
            normalized_magnitude = magnitude / reference_value
            age_ticks = max(0, int(row.get("age_ticks", 0) or 0))
            decay = 0.5 ** (age_ticks / half_life)
            shock_score += min(1.0, normalized_magnitude * 8.0) * decay

        return self._clip(shock_score, 0.0, 1.0)

    def _event_shock_response(self, row: dict[str, Any], raw_effect: dict[str, Any], *, persistent: bool = False) -> float:
        signed_response = float(raw_effect.get("signed_response", 0.0) or 0.0)
        if abs(signed_response) > 1e-12:
            return signed_response
        reference_price = max(abs(float(raw_effect.get("reference_price", 0.0) or 0.0)), 1.0)
        if persistent:
            base_value = float(row.get("current_contribution", row.get("active_delta", 0.0)) or 0.0)
        else:
            surprise = row.get("surprise")
            base_value = float((row.get("value_delta", 0.0) if surprise is None else surprise) or 0.0)
        return self._clip(base_value / reference_price, -1.0, 1.0)

    def _relationship_factor_effects(
        self,
        asset_id: str,
        raw_event_state: dict[str, Any],
        regime_snapshot: dict[str, Any],
    ) -> tuple[dict[str, float], list[dict[str, Any]], float]:
        membership = self.asset_membership[asset_id]
        regime_profile = dict(regime_snapshot.get("profile", {}) or {})
        factor_definitions = (
            (
                "market",
                membership["market_id"],
                membership["sector_id"],
                float(regime_profile.get("market_beta_multiplier", 1.0) or 1.0),
            ),
            (
                "sector",
                membership["sector_id"],
                membership["industry_id"],
                float(regime_profile.get("sector_beta_multiplier", 1.0) or 1.0),
            ),
            (
                "industry",
                membership["industry_id"],
                asset_id,
                float(regime_profile.get("industry_beta_multiplier", 1.0) or 1.0),
            ),
        )
        factor_terms = {"market": 0.0, "sector": 0.0, "industry": 0.0}
        factor_contributions: list[dict[str, Any]] = []
        decoupling_intensity = self._asset_decoupling_intensity(asset_id, raw_event_state, regime_snapshot)

        for factor_level, source_node_id, excluded_node_id, regime_multiplier in factor_definitions:
            source_return = self._controlled_ancestor_return(source_node_id, excluded_node_id)
            if abs(source_return) < 1e-12:
                continue
            base_exposure = self._base_factor_exposure(asset_id, factor_level)
            decoupling_scale = self._factor_decoupling_scale(
                factor_level,
                decoupling_intensity=decoupling_intensity,
            )
            effective_exposure = base_exposure * regime_multiplier * decoupling_scale
            raw_feedback = source_return * float(self.config.event_model.return_feedback_strength) * effective_exposure
            damping_state = self._feedback_damping_state(asset_id, source_node_id, source_return)
            damped_feedback = raw_feedback * float(damping_state["scale"])
            feedback_effect = math.tanh(damped_feedback)
            if abs(feedback_effect) < 1e-12:
                continue
            factor_terms[factor_level] = feedback_effect
            factor_contributions.append(
                {
                    "factor_level": factor_level,
                    "source_node_id": source_node_id,
                    "source_node_type": factor_level,
                    "target_node_id": asset_id,
                    "lagged_return": float(source_return),
                    "base_exposure": float(base_exposure),
                    "regime_multiplier": float(regime_multiplier),
                    "decoupling_scale": float(decoupling_scale),
                    "effective_exposure": float(effective_exposure),
                    "raw_feedback": float(raw_feedback),
                    "damping_scale": float(damping_state["scale"]),
                    "damped_feedback": float(damped_feedback),
                    "source_zscore": float(damping_state["source_zscore"]),
                    "target_zscore": float(damping_state["target_zscore"]),
                    "feedback_effect": float(feedback_effect),
                }
            )

        return factor_terms, factor_contributions, float(decoupling_intensity)

    def _relationship_peer_effects(
        self,
        asset_id: str,
        regime_snapshot: dict[str, Any],
    ) -> tuple[float, list[dict[str, Any]]]:
        peer_rows = self.relationship_engine.incoming_peers(asset_id)
        if not peer_rows:
            return 0.0, []
        regime_profile = dict(regime_snapshot.get("profile", {}) or {})
        peer_multiplier = float(regime_profile.get("peer_multiplier", 1.0) or 1.0)
        peer_sensitivity = self._resolve_peer_sensitivity(asset_id)
        peer_term = 0.0
        peer_contributions: list[dict[str, Any]] = []

        for row in peer_rows:
            source_id = str(row["source_id"])
            source_return = float(self.node_states.get(source_id, {}).get("current_return", 0.0) or 0.0)
            if abs(source_return) < 1e-12:
                continue
            raw_feedback = (
                source_return
                * float(self.config.relationships.peer_spillover_strength)
                * float(row.get("weight", 0.0) or 0.0)
                * peer_sensitivity
                * peer_multiplier
            )
            damping_state = self._feedback_damping_state(asset_id, source_id, source_return)
            damped_feedback = raw_feedback * float(damping_state["scale"])
            feedback_effect = math.tanh(damped_feedback)
            if abs(feedback_effect) < 1e-12:
                continue
            peer_term += feedback_effect
            peer_contributions.append(
                {
                    "source_node_id": source_id,
                    "source_node_type": "asset",
                    "target_node_id": asset_id,
                    "weight": float(row.get("weight", 0.0) or 0.0),
                    "raw_weight": float(row.get("raw_weight", 0.0) or 0.0),
                    "asymmetry": float(row.get("asymmetry", 1.0) or 1.0),
                    "channels": list(row.get("channels", []) or []),
                    "lagged_return": float(source_return),
                    "peer_sensitivity": float(peer_sensitivity),
                    "peer_multiplier": float(peer_multiplier),
                    "raw_feedback": float(raw_feedback),
                    "damping_scale": float(damping_state["scale"]),
                    "damped_feedback": float(damped_feedback),
                    "feedback_effect": float(feedback_effect),
                }
            )

        return self._clip(float(peer_term), -1.0, 1.0), peer_contributions

    def _resolve_event_spillover_profile(self, signal: dict[str, Any]) -> dict[str, float]:
        base_fraction = float(self.config.relationships.event_readthrough_fraction)
        default_profile = {
            "fraction": base_fraction,
            "sign": 1.0,
        }

        def normalize_profile(payload: dict[str, Any]) -> dict[str, float]:
            absolute_fraction = payload.get("absolute_fraction", payload.get("absoluteFraction"))
            if absolute_fraction is not None:
                fraction = float(absolute_fraction)
            else:
                fraction_multiplier = float(payload.get("fraction", payload.get("fraction_multiplier", 1.0)) or 1.0)
                fraction = base_fraction * fraction_multiplier
            return {
                "fraction": float(fraction),
                "sign": float(payload.get("sign", 1.0) or 1.0),
            }

        definition = self.events.event_definitions_by_id.get(str(signal.get("definition_id")))
        if definition is not None:
            metadata_profile = dict(
                definition.metadata.get(
                    "peer_spillover_profile",
                    definition.metadata.get("peerSpilloverProfile", {}),
                )
                or {}
            )
            if metadata_profile:
                return normalize_profile(metadata_profile)
            profile_key = definition.metadata.get("peer_spillover_profile_id", definition.metadata.get("peerSpilloverProfileId"))
            if profile_key:
                configured = dict(self.config.relationships.event_spillover_profiles.get(str(profile_key), {}) or {})
                if configured:
                    return normalize_profile(configured)
        configured = dict(
            self.config.relationships.event_spillover_profiles.get(str(signal.get("event_type_id")), {})
            or self.config.relationships.event_spillover_profiles.get("default", {})
            or {}
        )
        if configured:
            return normalize_profile(configured)
        return default_profile

    def _relationship_event_readthrough(
        self,
        origin_signals: list[dict[str, Any]],
        regime_snapshot: dict[str, Any],
    ) -> tuple[dict[str, float], dict[str, list[dict[str, Any]]]]:
        peer_event_terms = {asset_id: 0.0 for asset_id in self.hierarchy.asset_ids}
        peer_event_contributions = {asset_id: [] for asset_id in self.hierarchy.asset_ids}
        regime_profile = dict(regime_snapshot.get("profile", {}) or {})
        peer_multiplier = float(regime_profile.get("peer_multiplier", 1.0) or 1.0)

        for signal in origin_signals:
            if str(signal.get("origin_type")) != "asset":
                continue
            if str(signal.get("signal_kind")) == "expected_current_value" or str(signal.get("phase")) == "lead_in":
                continue
            source_id = str(signal["origin_node_id"])
            outgoing_rows = self.relationship_engine.outgoing_peers(source_id)
            if not outgoing_rows:
                continue
            spillover_profile = self._resolve_event_spillover_profile(signal)
            event_fraction = float(spillover_profile["fraction"]) * peer_multiplier
            event_sign = float(spillover_profile["sign"])
            if abs(event_fraction) < 1e-12 or abs(event_sign) < 1e-12:
                continue
            raw_effect = float(
                signal.get(
                    "shock_signed_response",
                    signal.get("raw_signed_response", 0.0),
                )
                or 0.0
            )
            if abs(raw_effect) < 1e-12:
                continue

            for row in outgoing_rows:
                target_id = str(row["target_id"])
                propagated = raw_effect * event_fraction * event_sign * float(row.get("weight", 0.0) or 0.0)
                if abs(propagated) < 1e-12:
                    continue
                peer_event_terms[target_id] += propagated
                peer_event_contributions[target_id].append(
                    {
                        "source_node_id": source_id,
                        "source_node_type": "asset",
                        "target_node_id": target_id,
                        "definition_id": signal.get("definition_id"),
                        "event_type_id": signal.get("event_type_id"),
                        "component": signal.get("component"),
                        "weight": float(row.get("weight", 0.0) or 0.0),
                        "asymmetry": float(row.get("asymmetry", 1.0) or 1.0),
                        "channels": list(row.get("channels", []) or []),
                        "fraction": float(event_fraction),
                        "sign": float(event_sign),
                        "raw_effect": float(raw_effect),
                        "propagated_effect": float(propagated),
                    }
                )

        clipped_terms = {
            asset_id: self._clip(float(value), -1.0, 1.0)
            for asset_id, value in peer_event_terms.items()
        }
        return clipped_terms, peer_event_contributions

    def _distribution_channel_weights(self, node_id: str) -> dict[str, float]:
        node = self.hierarchy.get_node(node_id)
        modifiers = dict(node.distribution_modifiers or {})
        return {
            "event_weight": float(modifiers.get("event_weight", modifiers.get("eventWeight", 1.0)) or 1.0),
            "return_feedback_weight": float(
                modifiers.get("return_feedback_weight", modifiers.get("returnFeedbackWeight", 1.0)) or 1.0
            ),
            "peer_weight": float(modifiers.get("peer_weight", modifiers.get("peerWeight", 1.0)) or 1.0),
            "buy_probability_weight": float(
                modifiers.get(
                    "buy_probability_weight",
                    modifiers.get("buyProbabilityWeight", self.config.event_model.buy_probability_sensitivity),
                )
                or self.config.event_model.buy_probability_sensitivity
            ),
            "price_offset_weight": float(
                modifiers.get("price_offset_weight", modifiers.get("priceOffsetWeight", 1.0)) or 1.0
            ),
            "action_intensity_weight": float(
                modifiers.get(
                    "action_intensity_weight",
                    modifiers.get("actionIntensityWeight", self.config.event_model.action_intensity_modifier_strength),
                )
                or self.config.event_model.action_intensity_modifier_strength
            ),
            "quantity_weight": float(
                modifiers.get(
                    "quantity_weight",
                    modifiers.get("quantityWeight", self.config.event_model.quantity_modifier_strength),
                )
                or self.config.event_model.quantity_modifier_strength
            ),
        }

    def _compose_distribution_channels(
        self,
        node_id: str,
        *,
        event_terms: dict[str, float],
        return_feedback_term: float,
        peer_term: float = 0.0,
        peer_event_term: float = 0.0,
    ) -> dict[str, Any]:
        weights = self._distribution_channel_weights(node_id)
        direct_event_term = self._clip(sum(event_terms.values()), -1.0, 1.0)
        clipped_peer_event_term = self._clip(peer_event_term, -1.0, 1.0)
        clipped_event_term = self._clip(direct_event_term + clipped_peer_event_term, -1.0, 1.0)
        clipped_feedback_term = self._clip(return_feedback_term, -1.0, 1.0)
        clipped_peer_term = self._clip(peer_term, -1.0, 1.0)
        raw_net_bias = self._clip(
            clipped_event_term * weights["event_weight"]
            + clipped_feedback_term * weights["return_feedback_weight"],
            -1.0,
            1.0,
        )
        raw_net_bias = self._clip(
            raw_net_bias + clipped_peer_term * weights["peer_weight"],
            -1.0,
            1.0,
        )
        flow_stability = self._flow_stability_state(
            node_id,
            raw_net_bias=raw_net_bias,
            clipped_event_term=clipped_event_term,
            clipped_feedback_term=clipped_feedback_term,
        )
        net_bias = self._clip(raw_net_bias * flow_stability["scale"], -1.0, 1.0)
        intensity = (abs(clipped_event_term) + 0.6 * abs(clipped_feedback_term) + 0.55 * abs(clipped_peer_term)) * (
            0.55 + 0.45 * flow_stability["scale"]
        )
        skew_bias = math.tanh(net_bias)
        activity_scale = 0.55 + 0.45 * flow_stability["scale"]
        distribution = {
            "buy_probability_shift": skew_bias * weights["buy_probability_weight"],
            "price_offset_bias": math.tanh(net_bias * 1.1) * weights["price_offset_weight"],
            "action_probability_scale": self._clip(
                1.0 + intensity * weights["action_intensity_weight"] * activity_scale,
                0.05,
                3.0,
            ),
            "quantity_scale": self._clip(
                1.0 + intensity * weights["quantity_weight"] * activity_scale,
                0.25,
                2.5,
            ),
        }
        return {
            "direct_event_term": direct_event_term,
            "event_term": clipped_event_term,
            "peer_event_term": clipped_peer_event_term,
            "return_feedback_term": clipped_feedback_term,
            "peer_term": clipped_peer_term,
            "raw_net_bias": raw_net_bias,
            "net_bias": net_bias,
            "flow_damping_scale": flow_stability["scale"],
            "stability_zscore": flow_stability["current_zscore"],
            "distribution": distribution,
        }

    def _microstructure_overlay(self, asset_id: str, event_distribution: dict[str, Any]) -> dict[str, Any]:
        runtime = self.asset_runtimes[asset_id]
        return compose_microstructure_overlay(
            runtime.microstructure_state,
            event_distribution=event_distribution,
            config=self.config.microstructure,
        )

    def _collect_origin_effects(self, raw_event_state: dict[str, Any]) -> list[dict[str, Any]]:
        node_event_states = raw_event_state.get("node_event_states", {}) or {}
        signals: list[dict[str, Any]] = []

        for node_id, node_state in node_event_states.items():
            origin_type = self.hierarchy.get_node(node_id).type

            for row in node_state.get("active_transient_events", []) or []:
                raw_effect = dict(row.get("raw_effect", {}) or {})
                signals.append(
                    {
                        "origin_node_id": node_id,
                        "origin_type": origin_type,
                        "source_family": row.get("source_family", "transient"),
                        "component": "surprise" if row.get("surprise") is not None else "transient",
                        "definition_id": row.get("definition_id"),
                        "event_type_id": row.get("event_type_id"),
                        "event_type_name": row.get("event_type_name"),
                        "phase": row.get("phase"),
                        "signal_kind": row.get("signal_kind"),
                        "source": row.get("source"),
                        "sensitivity_mapping_key": row.get("sensitivity_mapping_key"),
                        "raw_signed_response": float(raw_effect.get("signed_response", 0.0) or 0.0),
                        "shock_signed_response": self._event_shock_response(row, raw_effect),
                        "raw_effect": raw_effect,
                        "surprise": row.get("surprise"),
                    }
                )

            for row in node_state.get("active_lead_in_events", []) or []:
                raw_effect = dict(row.get("raw_effect", {}) or {})
                signals.append(
                    {
                        "origin_node_id": node_id,
                        "origin_type": origin_type,
                        "source_family": row.get("source_family", "transient"),
                        "component": "expected",
                        "definition_id": row.get("definition_id"),
                        "event_type_id": row.get("event_type_id"),
                        "event_type_name": row.get("event_type_name"),
                        "phase": row.get("phase"),
                        "signal_kind": row.get("signal_kind"),
                        "source": row.get("source"),
                        "sensitivity_mapping_key": row.get("sensitivity_mapping_key"),
                        "raw_signed_response": float(raw_effect.get("signed_response", 0.0) or 0.0),
                        "shock_signed_response": self._event_shock_response(row, raw_effect),
                        "raw_effect": raw_effect,
                        "surprise": row.get("surprise"),
                    }
                )

            for row in node_state.get("active_persistent_events", []) or []:
                raw_effect = dict(row.get("raw_effect", {}) or {})
                signals.append(
                    {
                        "origin_node_id": node_id,
                        "origin_type": origin_type,
                        "source_family": row.get("source_family", "persistent"),
                        "component": "persistent",
                        "definition_id": row.get("definition_id"),
                        "event_type_id": row.get("event_type_id"),
                        "event_type_name": row.get("event_type_name"),
                        "phase": row.get("status"),
                        "signal_kind": "current_value",
                        "source": row.get("source"),
                        "sensitivity_mapping_key": row.get("sensitivity_mapping_key"),
                        "raw_signed_response": float(raw_effect.get("signed_response", 0.0) or 0.0),
                        "shock_signed_response": self._event_shock_response(row, raw_effect, persistent=True),
                        "raw_effect": raw_effect,
                        "surprise": None,
                    }
                )

        return signals

    def _compute_modifier_state(
        self,
        raw_event_state: dict[str, Any],
        profile_timings: dict[str, float] | None = None,
    ) -> dict[str, Any]:
        node_entries: dict[str, dict[str, Any]] = {
            node.id: {
                "node_id": node.id,
                "node_type": node.type,
                "node_name": node.name,
                "event_terms": {"transient": 0.0, "expected": 0.0, "surprise": 0.0, "persistent": 0.0},
                "event_contributions": [],
                "direct_event_term": 0.0,
                "peer_event_term": 0.0,
                "peer_event_contributions": [],
                "return_feedback_term": 0.0,
                "factor_terms": {"market": 0.0, "sector": 0.0, "industry": 0.0},
                "return_feedback_contributions": [],
                "peer_term": 0.0,
                "peer_contributions": [],
                "decoupling_intensity": 0.0,
                "regime_id": "normal",
                "feedback_damping_scales": [],
            }
            for node in self.config.hierarchy.nodes
        }

        detail_started_at = time.perf_counter()
        origin_signals = self._collect_origin_effects(raw_event_state)
        self._accumulate_timing(profile_timings, "modifier_state.collect_origin_effects", detail_started_at)
        relationships_enabled = bool(self.config.relationships.enabled)
        regime_snapshot = (
            self.relationship_engine.regime_snapshot(
                node_states=self.node_states,
                asset_runtimes=self.asset_runtimes,
            )
            if relationships_enabled
            else {
                "regime_id": "normal",
                "stress_score": 0.0,
                "dispersion_score": 0.0,
                "volatility_score": 0.0,
                "profile": self.relationship_engine.regime_profile("normal"),
                "peer_edge_count": 0,
            }
        )

        detail_started_at = time.perf_counter()
        for signal in origin_signals:
            if abs(float(signal["raw_signed_response"])) < 1e-12:
                continue
            component_multiplier = self._component_multiplier(str(signal["component"]))
            origin_id = str(signal["origin_node_id"])
            origin_type = str(signal["origin_type"])

            for node in self.config.hierarchy.nodes:
                distance = self._path_distance(origin_id, node.id)
                if distance is None:
                    continue
                path_weight = self._matrix_value(
                    self.config.event_model.propagation_matrix,
                    self.DEFAULT_PROPAGATION_MATRIX,
                    origin_type,
                    node.type,
                )
                if path_weight <= 0:
                    continue
                sensitivity = self._resolve_event_sensitivity(node.id, signal)
                propagated = (
                    float(signal["raw_signed_response"])
                    * float(self.config.event_model.propagation_strength)
                    * path_weight
                    * (float(self.config.event_model.propagation_distance_decay) ** distance)
                    * component_multiplier
                    * sensitivity
                )
                if abs(propagated) < 1e-12:
                    continue
                entry = node_entries[node.id]
                entry["event_terms"][str(signal["component"])] += propagated
                entry["event_contributions"].append(
                    {
                        "source_node_id": origin_id,
                        "source_node_type": origin_type,
                        "target_node_id": node.id,
                        "component": signal["component"],
                        "source_family": signal.get("source_family"),
                        "definition_id": signal.get("definition_id"),
                        "event_type_id": signal.get("event_type_id"),
                        "event_type_name": signal.get("event_type_name"),
                        "phase": signal.get("phase"),
                        "source": signal.get("source"),
                        "distance": distance,
                        "path_weight": path_weight,
                        "component_multiplier": component_multiplier,
                        "sensitivity": sensitivity,
                        "raw_effect": float(signal["raw_signed_response"]),
                        "propagated_effect": propagated,
                    }
                )
        self._accumulate_timing(profile_timings, "modifier_state.propagate_origin_effects", detail_started_at)

        detail_started_at = time.perf_counter()
        for node in self.config.hierarchy.nodes:
            if relationships_enabled and node.type == "asset":
                continue
            entry = node_entries[node.id]
            for ancestor in self.hierarchy.get_ancestors(node.id):
                lagged_return = self._controlled_ancestor_return(ancestor.id, node.id)
                if abs(lagged_return) < 1e-12:
                    continue
                distance = self._path_distance(ancestor.id, node.id)
                if distance is None or distance <= 0:
                    continue
                path_weight = self._matrix_value(
                    self.config.event_model.return_feedback_matrix,
                    self.DEFAULT_RETURN_FEEDBACK_MATRIX,
                    ancestor.type,
                    node.type,
                )
                if path_weight <= 0:
                    continue
                sensitivity = self._resolve_return_feedback_sensitivity(node.id, ancestor.type)
                raw_feedback = (
                    lagged_return
                    * float(self.config.event_model.return_feedback_strength)
                    * path_weight
                    * (float(self.config.event_model.return_feedback_distance_decay) ** (distance - 1))
                    * sensitivity
                )
                damping_state = self._feedback_damping_state(node.id, ancestor.id, lagged_return)
                damped_feedback = raw_feedback * damping_state["scale"]
                feedback_effect = math.tanh(damped_feedback)
                if abs(feedback_effect) < 1e-12:
                    continue
                entry["return_feedback_term"] += feedback_effect
                entry["feedback_damping_scales"].append(float(damping_state["scale"]))
                entry["return_feedback_contributions"].append(
                    {
                        "source_node_id": ancestor.id,
                        "source_node_type": ancestor.type,
                        "target_node_id": node.id,
                        "distance": distance,
                        "lagged_return": lagged_return,
                        "path_weight": path_weight,
                        "sensitivity": sensitivity,
                        "raw_feedback": raw_feedback,
                        "damping_scale": float(damping_state["scale"]),
                        "damped_feedback": damped_feedback,
                        "source_zscore": float(damping_state["source_zscore"]),
                        "target_zscore": float(damping_state["target_zscore"]),
                        "feedback_effect": feedback_effect,
                    }
                )

        if relationships_enabled:
            peer_event_terms, peer_event_contributions = self._relationship_event_readthrough(
                origin_signals,
                regime_snapshot,
            )

            for asset_id in self.hierarchy.asset_ids:
                entry = node_entries[asset_id]
                factor_terms, factor_contributions, decoupling_intensity = self._relationship_factor_effects(
                    asset_id,
                    raw_event_state,
                    regime_snapshot,
                )
                peer_term, peer_contributions = self._relationship_peer_effects(asset_id, regime_snapshot)
                entry["factor_terms"] = dict(factor_terms)
                entry["return_feedback_term"] = sum(float(value) for value in factor_terms.values())
                entry["return_feedback_contributions"] = factor_contributions
                entry["peer_term"] = float(peer_term)
                entry["peer_contributions"] = peer_contributions
                entry["peer_event_term"] = float(peer_event_terms.get(asset_id, 0.0) or 0.0)
                entry["peer_event_contributions"] = list(peer_event_contributions.get(asset_id, []) or [])
                entry["decoupling_intensity"] = float(decoupling_intensity)
                entry["regime_id"] = str(regime_snapshot.get("regime_id", "normal"))
                entry["feedback_damping_scales"].extend(
                    float(row.get("damping_scale", 1.0) or 1.0)
                    for row in factor_contributions
                )
                entry["feedback_damping_scales"].extend(
                    float(row.get("damping_scale", 1.0) or 1.0)
                    for row in peer_contributions
                )
        else:
            peer_event_terms = {asset_id: 0.0 for asset_id in self.hierarchy.asset_ids}
        self._accumulate_timing(profile_timings, "modifier_state.lagged_parent_feedback", detail_started_at)

        asset_rows: list[dict[str, Any]] = []
        for node in self.config.hierarchy.nodes:
            entry = node_entries[node.id]
            event_terms = dict(entry["event_terms"])
            return_feedback_term = self._clip(float(entry["return_feedback_term"]), -1.0, 1.0)
            peer_term = self._clip(float(entry.get("peer_term", 0.0) or 0.0), -1.0, 1.0)
            peer_event_term = self._clip(float(entry.get("peer_event_term", 0.0) or 0.0), -1.0, 1.0)
            feedback_damping_scales = list(entry.pop("feedback_damping_scales", []) or [])
            detail_started_at = time.perf_counter()
            composition = self._compose_distribution_channels(
                node.id,
                event_terms=event_terms,
                return_feedback_term=return_feedback_term,
                peer_term=peer_term,
                peer_event_term=peer_event_term,
            )
            self._accumulate_timing(profile_timings, "modifier_state.compose_distribution_channels", detail_started_at)

            detail_started_at = time.perf_counter()
            raw_node_event_state = (raw_event_state.get("node_event_states", {}) or {}).get(node.id, {})
            entry.update(
                {
                    "direct_event_term": composition["direct_event_term"],
                    "event_term": composition["event_term"],
                    "peer_event_term": composition["peer_event_term"],
                    "return_feedback_term": composition["return_feedback_term"],
                    "peer_term": composition["peer_term"],
                    "raw_net_bias": composition["raw_net_bias"],
                    "net_bias": composition["net_bias"],
                    "flow_damping_scale": composition["flow_damping_scale"],
                    "feedback_damping_scale": float(np.mean(feedback_damping_scales)) if feedback_damping_scales else 1.0,
                    "stability_zscore": composition["stability_zscore"],
                    "distribution": composition["distribution"],
                    "event_terms_total": sum(event_terms.values()) + float(peer_event_term),
                    "event_contributions": sorted(
                        entry["event_contributions"],
                        key=lambda item: abs(float(item["propagated_effect"])),
                        reverse=True,
                    ),
                    "return_feedback_contributions": sorted(
                        entry["return_feedback_contributions"],
                        key=lambda item: abs(float(item["feedback_effect"])),
                        reverse=True,
                    ),
                    "peer_event_contributions": sorted(
                        entry.get("peer_event_contributions", []),
                        key=lambda item: abs(float(item["propagated_effect"])),
                        reverse=True,
                    ),
                    "peer_contributions": sorted(
                        entry.get("peer_contributions", []),
                        key=lambda item: abs(float(item["feedback_effect"])),
                        reverse=True,
                    ),
                    "event_anchor_value": raw_node_event_state.get("current_value"),
                    "expected_event_value": raw_node_event_state.get("expected_value"),
                    "raw_event_bias": float(raw_node_event_state.get("net_bias", 0.0) or 0.0),
                    "current_value": self.node_states[node.id].get("current_value"),
                    "current_return": float(self.node_states[node.id].get("current_return", 0.0) or 0.0),
                    "lagged_return": float(self.node_states[node.id].get("previous_return", 0.0) or 0.0),
                    "regime_id": str(entry.get("regime_id", regime_snapshot.get("regime_id", "normal"))),
                }
            )
            self._accumulate_timing(profile_timings, "modifier_state.finalize_modifier_rows", detail_started_at)

            if node.type == "asset":
                runtime = self.asset_runtimes[node.id]
                detail_started_at = time.perf_counter()
                overlay = self._microstructure_overlay(node.id, composition["distribution"])
                self._accumulate_timing(profile_timings, "modifier_state.microstructure_overlay", detail_started_at)
                asset_row = entry
                asset_row.update(
                    {
                        "asset_id": runtime.asset.asset_id,
                        "display_name": runtime.asset.display_name,
                        "market_id": runtime.asset.market_id,
                        "sector_id": runtime.asset.sector_id,
                        "industry_id": runtime.asset.industry_id,
                        "current_price": runtime.last_price,
                        "event_distribution": dict(overlay["distribution_pipeline"]["event_component"]),
                        "distribution": dict(overlay["distribution"]),
                        "distribution_pipeline": deepcopy(overlay["distribution_pipeline"]),
                        "microstructure": dict(overlay["microstructure"]),
                        "peer_links_in": self.relationship_engine.incoming_peers(node.id),
                        "peer_links_out": self.relationship_engine.outgoing_peers(node.id),
                    }
                )
                asset_rows.append(asset_row)

        asset_rows.sort(key=lambda item: str(item["node_id"]))
        asset_by_id = {row["node_id"]: row for row in asset_rows}
        primary_asset_modifier = asset_by_id[self.hierarchy.primary_asset_id]

        return {
            "tick": self.tick,
            "timestep_order": [
                "update_event_states",
                "compute_origin_event_effects",
                "propagate_event_effects_downward",
                "compute_lagged_parent_return_feedback",
                "compose_event_distribution_modifiers",
                "compose_momentum_overlays",
                "compose_crowding_and_holding_cost_overlays",
                "compose_squeeze_overlays",
                "compose_reserve_and_fragility_overlays",
                "compose_asset_distribution_modifiers",
                "generate_orders",
                "activate_hidden_reserve_liquidity",
                "match_and_update_prices",
                "compute_asset_returns",
                "update_microstructure_states",
                "aggregate_returns_upward",
                "store_parent_returns_for_next_step",
            ],
            "asset_modifiers": asset_rows,
            "asset_modifiers_by_id": asset_by_id,
            "node_modifiers_by_id": node_entries,
            "primary_asset_modifier": primary_asset_modifier,
            "relationship_state": dict(regime_snapshot),
        }

    def _aggregate_node_metrics(
        self,
        asset_returns: dict[str, float] | None = None,
        profile_timings: dict[str, float] | None = None,
    ) -> dict[str, dict[str, Any]]:
        explicit_asset_returns = asset_returns is not None
        asset_returns = asset_returns or {
            asset_id: float(self.node_states.get(asset_id, {}).get("current_return", 0.0) or 0.0)
            for asset_id in self.hierarchy.asset_ids
        }

        metrics: dict[str, dict[str, Any]] = {}
        detail_started_at = time.perf_counter()
        for asset_id, runtime in self.asset_runtimes.items():
            node = self.hierarchy.get_node(asset_id)
            state = self.node_states.get(asset_id, {})
            current_return = float(asset_returns.get(asset_id, 0.0) or 0.0)
            if explicit_asset_returns:
                previous_value = float(state.get("current_value", runtime.last_price) or runtime.last_price)
                current_value = previous_value * (1.0 + current_return)
            else:
                current_value = float(runtime.last_price)
                previous_value = state.get("previous_value", state.get("current_value", current_value))
                previous_value = current_value if previous_value is None else float(previous_value)
            metrics[asset_id] = {
                "current_value": current_value,
                "previous_value": previous_value,
                "current_return": current_return,
                "aggregated_child_return": 0.0,
                "child_count": 0,
                "descendant_asset_count": 1,
                "capital_units": float(node.weight),
            }
        self._accumulate_timing(
            profile_timings,
            "aggregate_state.aggregate_node_metrics.seed_asset_metrics",
            detail_started_at,
        )

        detail_started_at = time.perf_counter()
        for node in reversed(self.config.hierarchy.nodes):
            if node.type == "asset":
                continue
            children = self.hierarchy.get_children(node.id)
            total_capital_units = 0.0
            current_value = 0.0
            previous_value = 0.0
            for child in children:
                child_metrics = metrics[child.id]
                capital_units = float(child_metrics.get("capital_units", 0.0) or 0.0)
                if capital_units <= 0:
                    continue
                total_capital_units += capital_units
                current_value += float(child_metrics["current_value"]) * capital_units
                previous_value += float(child_metrics.get("previous_value", child_metrics["current_value"])) * capital_units

            if total_capital_units <= 0:
                metrics[node.id] = {
                    "current_value": float(self._resolve_initial_node_value(node.id)),
                    "previous_value": float(self._resolve_initial_node_value(node.id)),
                    "current_return": 0.0,
                    "aggregated_child_return": 0.0,
                    "child_count": len(children),
                    "descendant_asset_count": len(self.hierarchy.get_assets_under_node(node.id)),
                    "capital_units": 0.0,
                }
                continue

            current_value /= total_capital_units
            previous_value /= total_capital_units
            current_return = 0.0 if abs(previous_value) < 1e-12 else (current_value - previous_value) / previous_value
            metrics[node.id] = {
                "current_value": current_value,
                "previous_value": previous_value,
                "current_return": current_return,
                "aggregated_child_return": current_return,
                "child_count": len(children),
                "descendant_asset_count": len(self.hierarchy.get_assets_under_node(node.id)),
                "capital_units": float(node.weight) * total_capital_units,
            }
        self._accumulate_timing(
            profile_timings,
            "aggregate_state.aggregate_node_metrics.rollup_parent_nodes",
            detail_started_at,
        )

        return metrics

    def _rolling_stats_for_node(self, node_id: str, aggregate_metrics: dict[str, dict[str, Any]]) -> dict[str, Any]:
        node = self.hierarchy.get_node(node_id)
        if node.type == "asset":
            asset_stats = self._asset_statistics(node_id)
            return {
                "window_length": self.config.rolling_window,
                "recent_return": float(aggregate_metrics[node_id]["current_return"]),
                "realized_volatility": float(asset_stats["realized_volatility"]),
                "average_volume": float(asset_stats["average_volume"]),
                "placeholder": False,
            }

        asset_ids = [asset.id for asset in self.hierarchy.get_assets_under_node(node_id)]
        asset_returns = [float(aggregate_metrics[asset_id]["current_return"]) for asset_id in asset_ids]
        avg_volumes = [
            float(np.mean(self.asset_runtimes[asset_id].volume_window)) if self.asset_runtimes[asset_id].volume_window else 0.0
            for asset_id in asset_ids
        ]
        return {
            "window_length": self.config.rolling_window,
            "recent_return": float(aggregate_metrics[node_id]["current_return"]),
            "realized_volatility": float(np.std(asset_returns)) if asset_returns else 0.0,
            "average_volume": float(np.mean(avg_volumes)) if avg_volumes else 0.0,
            "descendant_asset_count": len(asset_ids),
            "placeholder": False,
        }

    def _refresh_hierarchy_states(
        self,
        event_state: dict[str, Any] | None = None,
        modifier_state: dict[str, Any] | None = None,
        *,
        aggregate_metrics: dict[str, dict[str, Any]] | None = None,
        force_reset: bool = False,
        profile_timings: dict[str, float] | None = None,
    ) -> None:
        event_state = event_state or self._latest_raw_event_state or self._raw_event_state()
        modifier_state = modifier_state or self._latest_modifier_state or self._compute_modifier_state(event_state)
        aggregate_metrics = aggregate_metrics or self._aggregate_node_metrics()
        node_event_states = event_state.get("node_event_states", {}) or {}
        node_modifiers = modifier_state.get("node_modifiers_by_id", {}) or {}

        for node in self.config.hierarchy.nodes:
            metrics = aggregate_metrics[node.id]
            node_event_state = node_event_states.get(node.id, {})
            modifier_entry = node_modifiers.get(node.id, {})
            distribution = dict(modifier_entry.get("distribution", {}) or {})
            detail_started_at = time.perf_counter()
            active_modifier_summary = {
                "mode": "asset_modifier" if node.type == "asset" else "aggregate_modifier",
                "node_type": node.type,
                "raw_net_bias": float(modifier_entry.get("raw_net_bias", 0.0) or 0.0),
                "net_bias": float(modifier_entry.get("net_bias", 0.0) or 0.0),
                "raw_event_bias": float(modifier_entry.get("raw_event_bias", 0.0) or 0.0),
                "direct_event_term": float(modifier_entry.get("direct_event_term", 0.0) or 0.0),
                "propagated_event_term": float(modifier_entry.get("event_term", 0.0) or 0.0),
                "peer_event_term": float(modifier_entry.get("peer_event_term", 0.0) or 0.0),
                "return_feedback_term": float(modifier_entry.get("return_feedback_term", 0.0) or 0.0),
                "peer_term": float(modifier_entry.get("peer_term", 0.0) or 0.0),
                "market_factor_term": float((modifier_entry.get("factor_terms") or {}).get("market", 0.0) or 0.0),
                "sector_factor_term": float((modifier_entry.get("factor_terms") or {}).get("sector", 0.0) or 0.0),
                "industry_factor_term": float((modifier_entry.get("factor_terms") or {}).get("industry", 0.0) or 0.0),
                "transient_term": float((modifier_entry.get("event_terms") or {}).get("transient", 0.0) or 0.0),
                "expected_term": float((modifier_entry.get("event_terms") or {}).get("expected", 0.0) or 0.0),
                "surprise_term": float((modifier_entry.get("event_terms") or {}).get("surprise", 0.0) or 0.0),
                "persistent_term": float((modifier_entry.get("event_terms") or {}).get("persistent", 0.0) or 0.0),
                "flow_damping_scale": float(modifier_entry.get("flow_damping_scale", 1.0) or 1.0),
                "feedback_damping_scale": float(modifier_entry.get("feedback_damping_scale", 1.0) or 1.0),
                "stability_zscore": float(modifier_entry.get("stability_zscore", 0.0) or 0.0),
                "decoupling_intensity": float(modifier_entry.get("decoupling_intensity", 0.0) or 0.0),
                "regime_id": str(modifier_entry.get("regime_id", "normal") or "normal"),
                "buy_probability_shift": float(distribution.get("buy_probability_shift", 0.0) or 0.0),
                "price_offset_bias": float(distribution.get("price_offset_bias", 0.0) or 0.0),
                "market_order_ratio_shift": float(distribution.get("market_order_ratio_shift", 0.0) or 0.0),
                "action_probability_scale": float(distribution.get("action_probability_scale", 1.0) or 1.0),
                "quantity_scale": float(distribution.get("quantity_scale", 1.0) or 1.0),
                "source_count": len(modifier_entry.get("event_contributions", []) or []),
                "feedback_source_count": len(modifier_entry.get("return_feedback_contributions", []) or []),
                "peer_source_count": len(modifier_entry.get("peer_contributions", []) or []),
                "peer_event_source_count": len(modifier_entry.get("peer_event_contributions", []) or []),
                "active_transient_count": int(node_event_state.get("active_transient_count", 0) or 0),
                "active_persistent_count": int(node_event_state.get("active_persistent_count", 0) or 0),
                "scheduled_count": len(node_event_state.get("upcoming_scheduled_events", []) or []),
                "event_anchor_value": node_event_state.get("current_value"),
                "expected_event_value": node_event_state.get("expected_value"),
                "event_contributions": [dict(row) for row in modifier_entry.get("event_contributions", []) or []],
                "return_feedback_contributions": [
                    dict(row) for row in modifier_entry.get("return_feedback_contributions", []) or []
                ],
                "peer_event_contributions": [dict(row) for row in modifier_entry.get("peer_event_contributions", []) or []],
                "peer_contributions": [dict(row) for row in modifier_entry.get("peer_contributions", []) or []],
                "distribution_pipeline": deepcopy(modifier_entry.get("distribution_pipeline", {}) or {}),
                "microstructure": deepcopy(modifier_entry.get("microstructure", {}) or {}),
            }
            self._accumulate_timing(
                profile_timings,
                "aggregate_state.refresh_hierarchy_states.build_modifier_summary",
                detail_started_at,
            )
            detail_started_at = time.perf_counter()
            rolling_stats = self._rolling_stats_for_node(node.id, aggregate_metrics)
            self._accumulate_timing(
                profile_timings,
                "aggregate_state.refresh_hierarchy_states.rolling_stats",
                detail_started_at,
            )
            detail_started_at = time.perf_counter()
            self._set_node_state(
                node.id,
                current_value=float(metrics["current_value"]),
                current_return=float(metrics["current_return"]),
                aggregated_child_return=float(metrics["aggregated_child_return"]),
                active_modifier_summary=active_modifier_summary,
                rolling_stats=rolling_stats,
                force_reset=force_reset,
            )
            self._accumulate_timing(
                profile_timings,
                "aggregate_state.refresh_hierarchy_states.set_node_state",
                detail_started_at,
            )

    def _raw_event_state(
        self,
        profile_timings: dict[str, float] | None = None,
        *,
        include_ui_details: bool = True,
    ) -> dict[str, Any]:
        detail_started_at = time.perf_counter()
        reference_prices = self._event_reference_prices()
        self._accumulate_timing(profile_timings, "raw_event_state.event_reference_prices", detail_started_at)
        detail_started_at = time.perf_counter()
        payload = self.events.public_state(
            tick=self.tick,
            reference_price=self._primary_runtime().last_price,
            reference_prices=reference_prices,
            include_ui_details=include_ui_details,
        )
        self._accumulate_timing(profile_timings, "raw_event_state.events_public_state", detail_started_at)
        return payload

    @staticmethod
    def _event_state_is_full(event_state: dict[str, Any] | None) -> bool:
        if not event_state:
            return False
        return str(event_state.get("detail_level", "full")).lower() == "full"

    def _ensure_full_raw_event_state(self) -> dict[str, Any]:
        if not self._event_state_is_full(self._latest_raw_event_state):
            self._latest_raw_event_state = self._raw_event_state(include_ui_details=True)
        return self._latest_raw_event_state

    def _recompute_live_state(self, *, force_reset: bool = False) -> None:
        raw_event_state = self._raw_event_state()
        modifier_state = self._compute_modifier_state(raw_event_state)
        self._latest_raw_event_state = raw_event_state
        self._latest_modifier_state = modifier_state
        self._refresh_hierarchy_states(
            event_state=raw_event_state,
            modifier_state=modifier_state,
            aggregate_metrics=self._aggregate_node_metrics(),
            force_reset=force_reset,
        )

    def trigger_event(self, definition_id: str, node_id: str | None = None) -> dict[str, Any]:
        raw_event_state = self.events.trigger_definition(definition_id, tick=self.tick, node_id=node_id)
        modifier_state = self._compute_modifier_state(raw_event_state)
        self._latest_raw_event_state = raw_event_state
        self._latest_modifier_state = modifier_state
        self._refresh_hierarchy_states(
            event_state=raw_event_state,
            modifier_state=modifier_state,
            aggregate_metrics=self._aggregate_node_metrics(),
        )
        return self.current_state(history_limit=self.config.history_tail_length)

    def _hierarchy_state(self) -> dict[str, Any]:
        nodes: list[dict[str, Any]] = []
        for node in self.config.hierarchy.nodes:
            node_payload = node.to_dict(
                child_ids=self.hierarchy.child_ids(node.id),
                include_child_ids=True,
                include_aliases=True,
            )
            node_payload["simulation_state"] = deepcopy(self.node_states[node.id])
            if node.type == "asset":
                node_payload["membership"] = dict(self.asset_membership[node.id])
            node_payload["is_primary_asset"] = node.id == self.hierarchy.primary_asset_id
            nodes.append(node_payload)

        return {
            "primary_asset_id": self.hierarchy.primary_asset_id,
            "primaryAssetId": self.hierarchy.primary_asset_id,
            "root_ids": list(self.hierarchy.root_ids),
            "rootIds": list(self.hierarchy.root_ids),
            "asset_ids": list(self.hierarchy.asset_ids),
            "assetIds": list(self.hierarchy.asset_ids),
            "asset_membership": {key: dict(value) for key, value in self.asset_membership.items()},
            "nodes": nodes,
        }

    def _snapshot(self, include_history_tail: bool = True) -> MarketSnapshot:
        quote = self.execution_engine.get_quote()
        event_state = deepcopy(self._ensure_full_raw_event_state())
        return MarketSnapshot(
            tick=self.tick,
            asset=self.asset.public_snapshot(),
            quote=quote,
            last_price=self.last_price,
            history_tail=self._copy_rows(self._history_tail()) if include_history_tail else [],
            statistics=self._statistics(),
            event_state=event_state,
        )

    def _compact_modifier_payload(self, modifier_entry: dict[str, Any]) -> dict[str, Any]:
        return {
            "node_id": modifier_entry.get("node_id"),
            "direct_event_term": float(modifier_entry.get("direct_event_term", 0.0) or 0.0),
            "event_term": float(modifier_entry.get("event_term", 0.0) or 0.0),
            "peer_event_term": float(modifier_entry.get("peer_event_term", 0.0) or 0.0),
            "return_feedback_term": float(modifier_entry.get("return_feedback_term", 0.0) or 0.0),
            "peer_term": float(modifier_entry.get("peer_term", 0.0) or 0.0),
            "raw_net_bias": float(modifier_entry.get("raw_net_bias", 0.0) or 0.0),
            "net_bias": float(modifier_entry.get("net_bias", 0.0) or 0.0),
            "flow_damping_scale": float(modifier_entry.get("flow_damping_scale", 1.0) or 1.0),
            "feedback_damping_scale": float(modifier_entry.get("feedback_damping_scale", 1.0) or 1.0),
            "stability_zscore": float(modifier_entry.get("stability_zscore", 0.0) or 0.0),
            "decoupling_intensity": float(modifier_entry.get("decoupling_intensity", 0.0) or 0.0),
            "regime_id": str(modifier_entry.get("regime_id", "normal") or "normal"),
            "factor_terms": dict(modifier_entry.get("factor_terms", {}) or {}),
            "distribution": dict(modifier_entry.get("distribution", {}) or {}),
        }

    def _current_node_volume(self, node_id: str) -> int:
        node = self.hierarchy.get_node(node_id)
        if node.type == "asset":
            runtime = self.asset_runtimes[node_id]
            return int(runtime.volume_window[-1]) if runtime.volume_window else 0
        return sum(self._current_node_volume(asset.id) for asset in self.hierarchy.get_assets_under_node(node_id))

    def _current_node_trade_count(self, node_id: str) -> int:
        entry = ((self._latest_modifier_state or {}).get("node_modifiers_by_id", {}) or {}).get(node_id, {})
        trade_count = entry.get("trade_count")
        if trade_count is not None:
            return int(trade_count)
        node = self.hierarchy.get_node(node_id)
        if node.type == "asset":
            return 0
        return sum(self._current_node_trade_count(asset.id) for asset in self.hierarchy.get_assets_under_node(node_id))

    def _books_by_asset(self) -> dict[str, dict[str, Any]]:
        rows: dict[str, dict[str, Any]] = {}
        for asset_id, runtime in self.asset_runtimes.items():
            rows[asset_id] = {
                "asset": runtime.asset.public_snapshot(),
                "quote": runtime.execution_engine.get_quote().to_dict(),
                "book": runtime.execution_engine.snapshot_book(depth=self.BOOK_SNAPSHOT_DEPTH, current_tick=self.tick),
                "statistics": self._asset_statistics(asset_id),
                "last_price": float(runtime.last_price),
            }
        return rows

    def _focused_book_view(self, asset_id: str) -> dict[str, Any]:
        runtime = self.asset_runtimes[asset_id]
        return {
            "asset": runtime.asset.public_snapshot(),
            "quote": runtime.execution_engine.get_quote().to_dict(),
            "book": runtime.execution_engine.snapshot_book(depth=self.BOOK_SNAPSHOT_DEPTH, current_tick=self.tick),
            "statistics": self._asset_statistics(asset_id),
            "last_price": float(runtime.last_price),
        }

    def _reserve_order_id(self, asset_id: str, side: str, level: int) -> str:
        asset_token = asset_id.replace(".", "_")
        return f"RESERVE_{asset_token}_{side.upper()}_{self.tick:08d}_{level}"

    @staticmethod
    def _reserve_reference_price(side: str, quote: dict[str, Any], last_price: float) -> float:
        if side == "buy":
            return float(quote.get("best_bid") or quote.get("midprice") or quote.get("last_trade_price") or last_price)
        return float(quote.get("best_ask") or quote.get("midprice") or quote.get("last_trade_price") or last_price)

    def _build_reserve_intents(
        self,
        asset_id: str,
        participant_intents: list[OrderIntent],
        *,
        pretrade_quote: dict[str, Any],
        pretrade_book: dict[str, Any],
    ) -> tuple[list[OrderIntent], dict[str, Any]]:
        diagnostics = {
            "reserve_activation_buy": 0.0,
            "reserve_activation_sell": 0.0,
            "reserve_activation_intensity": 0.0,
            "reserve_offered_buy": 0,
            "reserve_offered_sell": 0,
            "near_buy_depth": 0.0,
            "near_sell_depth": 0.0,
            "flow_summary": None,
        }
        if not self.config.microstructure.enabled:
            return [], diagnostics

        runtime = self.asset_runtimes[asset_id]
        flow_summary = order_flow_summary(participant_intents, pretrade_quote)
        activation = reserve_activation_profile(
            runtime.microstructure_state,
            book_snapshot=pretrade_book,
            quote=pretrade_quote,
            flow_summary=flow_summary,
            config=self.config.microstructure,
        )
        diagnostics.update(
            {
                "reserve_activation_buy": float(activation["buy_activation"]),
                "reserve_activation_sell": float(activation["sell_activation"]),
                "reserve_activation_intensity": float(activation["reserve_activation_intensity"]),
                "near_buy_depth": float(activation["near_buy_depth"]),
                "near_sell_depth": float(activation["near_sell_depth"]),
                "flow_summary": dict(flow_summary),
            }
        )

        reserve_orders: list[OrderIntent] = []
        curve_levels = max(1, int(self.config.microstructure.reserve_curve_levels))
        weights = [curve_levels - idx for idx in range(curve_levels)]
        total_weight = float(sum(weights))

        def build_curve(side: str, total_quantity: int, distance_ticks: float) -> None:
            if total_quantity <= 0:
                return
            reference_price = self._reserve_reference_price(side, pretrade_quote, runtime.last_price)
            direction = -1.0 if side == "buy" else 1.0
            remaining = total_quantity
            for level, weight in enumerate(weights):
                level_quantity = remaining if level == curve_levels - 1 else int(round(total_quantity * (weight / total_weight)))
                level_quantity = min(level_quantity, remaining)
                if level_quantity <= 0:
                    continue
                offset_ticks = max(0.0, distance_ticks) + level
                price = max(
                    self.config.price_floor,
                    reference_price + direction * offset_ticks * self.config.min_tick,
                )
                reserve_orders.append(
                    OrderIntent(
                        order_id=self._reserve_order_id(asset_id, side, level),
                        owner_id="__reserve__",
                        side=side,
                        quantity=level_quantity,
                        order_type="limit",
                        limit_price=price,
                        created_tick=self.tick,
                        metadata={
                            "reserve": True,
                            "ephemeral": True,
                            "non_persistent": True,
                            "level": level,
                            "asset_id": asset_id,
                            "activation_intensity": diagnostics["reserve_activation_intensity"],
                        },
                    )
                )
                remaining -= level_quantity
                if remaining <= 0:
                    break

        aggressive_buy_quantity = float(flow_summary.get("aggressive_buy_quantity", 0.0) or 0.0)
        aggressive_sell_quantity = float(flow_summary.get("aggressive_sell_quantity", 0.0) or 0.0)

        if diagnostics["reserve_activation_sell"] > 0.0 and aggressive_buy_quantity > 0.0:
            max_offer = float(runtime.microstructure_state.available_sell_reserve) * float(self.config.microstructure.reserve_max_order_fraction)
            desired = aggressive_buy_quantity * float(self.config.microstructure.reserve_participation_rate)
            offered = int(round(min(max_offer, desired * diagnostics["reserve_activation_sell"])))
            diagnostics["reserve_offered_sell"] = max(0, offered)
            build_curve("sell", diagnostics["reserve_offered_sell"], runtime.microstructure_state.reserve_distance_sell)

        if diagnostics["reserve_activation_buy"] > 0.0 and aggressive_sell_quantity > 0.0:
            max_offer = float(runtime.microstructure_state.available_buy_reserve) * float(self.config.microstructure.reserve_max_order_fraction)
            desired = aggressive_sell_quantity * float(self.config.microstructure.reserve_participation_rate)
            offered = int(round(min(max_offer, desired * diagnostics["reserve_activation_buy"])))
            diagnostics["reserve_offered_buy"] = max(0, offered)
            build_curve("buy", diagnostics["reserve_offered_buy"], runtime.microstructure_state.reserve_distance_buy)

        return reserve_orders, diagnostics

    @staticmethod
    def _reserve_fill_summary(result: Any) -> dict[str, int]:
        reserve_buy_filled = 0
        reserve_sell_filled = 0
        for fill in result.fills:
            if fill.buyer_id == "__reserve__":
                reserve_buy_filled += int(fill.quantity)
            if fill.seller_id == "__reserve__":
                reserve_sell_filled += int(fill.quantity)
        return {
            "reserve_buy_filled": reserve_buy_filled,
            "reserve_sell_filled": reserve_sell_filled,
        }

    def _update_asset_microstructure(
        self,
        asset_id: str,
        participant_intents: list[OrderIntent],
        *,
        pretrade_quote: dict[str, Any],
        pretrade_book: dict[str, Any],
        result: Any,
        volume: int,
        trade_count: int,
        reserve_diagnostics: dict[str, Any],
        profile_timings: dict[str, float] | None = None,
    ) -> dict[str, int]:
        runtime = self.asset_runtimes[asset_id]
        detail_started_at = time.perf_counter()
        reserve_fills = self._reserve_fill_summary(result)
        self._accumulate_timing(
            profile_timings,
            "post_trade.update_asset_microstructure.reserve_fill_summary",
            detail_started_at,
        )
        detail_started_at = time.perf_counter()
        update_payload = MicrostructureUpdateInput(
            current_price=float(runtime.last_price),
            current_return=float(runtime.return_window[-1] if runtime.return_window else 0.0),
            return_history=runtime.return_window,
            submitted_orders=participant_intents,
            pretrade_quote=pretrade_quote,
            pretrade_book=pretrade_book,
            posttrade_book=result.book_snapshot,
            volume=int(volume),
            trade_count=int(trade_count),
            flow_summary=dict(reserve_diagnostics.get("flow_summary", {}) or {}),
            reserve_buy_filled=int(reserve_fills["reserve_buy_filled"]),
            reserve_sell_filled=int(reserve_fills["reserve_sell_filled"]),
            reserve_activation_buy=float(reserve_diagnostics.get("reserve_activation_buy", 0.0) or 0.0),
            reserve_activation_sell=float(reserve_diagnostics.get("reserve_activation_sell", 0.0) or 0.0),
            reserve_offered_buy=int(reserve_diagnostics.get("reserve_offered_buy", 0) or 0),
            reserve_offered_sell=int(reserve_diagnostics.get("reserve_offered_sell", 0) or 0),
        )
        self._accumulate_timing(
            profile_timings,
            "post_trade.update_asset_microstructure.build_update_input",
            detail_started_at,
        )
        detail_started_at = time.perf_counter()
        runtime.microstructure_state = update_microstructure_state(
            runtime.microstructure_state,
            update=update_payload,
            config=self.config.microstructure,
        )
        self._accumulate_timing(
            profile_timings,
            "post_trade.update_asset_microstructure.apply_state",
            detail_started_at,
        )
        return reserve_fills

    def _participant_states_by_asset(
        self,
        *,
        raw_event_state: dict[str, Any] | None = None,
        modifier_state: dict[str, Any] | None = None,
    ) -> dict[str, dict[str, Any]]:
        raw_event_state = raw_event_state or self._latest_raw_event_state or self._raw_event_state()
        modifier_state = modifier_state or self._latest_modifier_state or self._compute_modifier_state(raw_event_state)
        asset_modifiers = (modifier_state.get("asset_modifiers_by_id", {}) or {})
        rows: dict[str, dict[str, Any]] = {}
        for asset_id, runtime in self.asset_runtimes.items():
            participant_state = deepcopy(runtime.participants.end_of_tick())
            participant_state["event_state"] = self._asset_event_view(asset_id, raw_event_state)
            participant_state["distribution_modifiers"] = self._compact_modifier_payload(asset_modifiers.get(asset_id, {}))
            rows[asset_id] = participant_state
        return rows

    def _focused_participant_state(
        self,
        asset_id: str,
        *,
        raw_event_state: dict[str, Any] | None = None,
        modifier_state: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        raw_event_state = raw_event_state or self._latest_raw_event_state or self._raw_event_state()
        modifier_state = modifier_state or self._latest_modifier_state or self._compute_modifier_state(raw_event_state)
        asset_modifiers = (modifier_state.get("asset_modifiers_by_id", {}) or {})
        runtime = self.asset_runtimes[asset_id]
        participant_state = deepcopy(runtime.participants.end_of_tick())
        participant_state["event_state"] = self._asset_event_view(asset_id, raw_event_state)
        participant_state["distribution_modifiers"] = self._compact_modifier_payload(asset_modifiers.get(asset_id, {}))
        return participant_state

    def _rows_by_asset(self, rows: list[dict[str, Any]], *, limit: int | None = None) -> dict[str, list[dict[str, Any]]]:
        grouped: dict[str, list[dict[str, Any]]] = {asset_id: [] for asset_id in self.hierarchy.asset_ids}
        for row in rows:
            node_id = row.get("node_id")
            if node_id not in grouped:
                continue
            grouped[str(node_id)].append(dict(row))
        if limit is not None:
            grouped = {
                asset_id: asset_rows[-limit:]
                for asset_id, asset_rows in grouped.items()
            }
        return grouped

    def _focused_asset_id(self, focus_node_id: str | None = None, focus_asset_id: str | None = None) -> str | None:
        if focus_asset_id in self.asset_runtimes:
            return str(focus_asset_id)
        if focus_node_id in self.asset_runtimes:
            return str(focus_node_id)
        if focus_node_id in self._asset_ids_under_node:
            asset_ids = self._asset_ids_under_node[focus_node_id]
            return asset_ids[0] if asset_ids else None
        return None

    def _focus_rows(
        self,
        rows: list[dict[str, Any]],
        *,
        focus_node_id: str | None = None,
        limit: int | None = None,
    ) -> list[dict[str, Any]]:
        if focus_node_id in self._asset_ids_under_node:
            target_asset_ids = set(self._asset_ids_under_node[focus_node_id])
        else:
            target_asset_ids = set(self.hierarchy.asset_ids)
        filtered = [dict(row) for row in rows if row.get("node_id") in target_asset_ids]
        return filtered[-limit:] if limit is not None else filtered

    def _node_runtime_state(self) -> dict[str, dict[str, Any]]:
        runtime_rows: dict[str, dict[str, Any]] = {}
        for node in self.config.hierarchy.nodes:
            point = self._node_series_point(
                node.id,
                raw_event_state=self._latest_raw_event_state,
                modifier_state=self._latest_modifier_state,
            )
            if node.type == "asset":
                for key in (
                    "asset_id",
                    "display_name",
                    "current_price",
                    "market_id",
                    "sector_id",
                    "industry_id",
                    "open_price",
                    "high_price",
                    "low_price",
                    "close_price",
                    "quote",
                ):
                    point.pop(key, None)
            runtime_rows[node.id] = point
        return runtime_rows

    def _node_series_point(
        self,
        node_id: str,
        *,
        raw_event_state: dict[str, Any] | None = None,
        modifier_state: dict[str, Any] | None = None,
        profile_timings: dict[str, float] | None = None,
    ) -> dict[str, Any]:
        raw_event_state = raw_event_state or self._latest_raw_event_state or self._raw_event_state()
        modifier_state = modifier_state or self._latest_modifier_state or self._compute_modifier_state(raw_event_state)

        node = self.hierarchy.get_node(node_id)
        simulation_state = self.node_states[node_id]
        node_event_state = (raw_event_state.get("node_event_states", {}) or {}).get(node_id, {})
        modifier_entry = (modifier_state.get("node_modifiers_by_id", {}) or {}).get(node_id, {})
        event_terms = dict(modifier_entry.get("event_terms", {}) or {})
        distribution = dict(modifier_entry.get("distribution", {}) or {})
        persistent_rows = node_event_state.get("active_persistent_events", []) or []
        persistent_state_effect = sum(float(row.get("current_contribution", 0.0) or 0.0) for row in persistent_rows)
        detail_started_at = time.perf_counter()
        node_volume = self._current_node_volume(node_id)
        self._accumulate_timing(profile_timings, "history_record.node_series_point.current_node_volume", detail_started_at)
        detail_started_at = time.perf_counter()
        node_trade_count = self._current_node_trade_count(node_id)
        self._accumulate_timing(
            profile_timings,
            "history_record.node_series_point.current_node_trade_count",
            detail_started_at,
        )

        payload = {
            "node_id": node.id,
            "node_name": node.name,
            "node_type": node.type,
            "current_value": float(simulation_state.get("current_value", 0.0) or 0.0),
            "current_return": float(simulation_state.get("current_return", 0.0) or 0.0),
            "lagged_return": float(simulation_state.get("lagged_return", 0.0) or 0.0),
            "aggregated_child_return": float(simulation_state.get("aggregated_child_return", 0.0) or 0.0),
            "volume": node_volume,
            "trade_count": node_trade_count,
            "event_current_value": node_event_state.get("current_value"),
            "expected_event_value": node_event_state.get("expected_value"),
            "expected_release_tick": node_event_state.get("expected_release_tick"),
            "event_net_bias": float(node_event_state.get("net_bias", 0.0) or 0.0),
            "active_signal_count": int(
                node_event_state.get("active_signal_count", len(node_event_state.get("signals", []) or [])) or 0
            ),
            "active_transient_count": int(node_event_state.get("active_transient_count", 0) or 0),
            "active_persistent_count": int(node_event_state.get("active_persistent_count", 0) or 0),
            "scheduled_count": int(
                node_event_state.get("scheduled_count", len(node_event_state.get("upcoming_scheduled_events", []) or [])) or 0
            ),
            "persistent_state_effect": persistent_state_effect,
            "modifier": {
                "transient_term": float(event_terms.get("transient", 0.0) or 0.0),
                "expected_term": float(event_terms.get("expected", 0.0) or 0.0),
                "surprise_term": float(event_terms.get("surprise", 0.0) or 0.0),
                "persistent_term": float(event_terms.get("persistent", 0.0) or 0.0),
                "direct_event_term": float(modifier_entry.get("direct_event_term", 0.0) or 0.0),
                "propagated_event_term": float(modifier_entry.get("event_term", 0.0) or 0.0),
                "peer_event_term": float(modifier_entry.get("peer_event_term", 0.0) or 0.0),
                "return_feedback_term": float(modifier_entry.get("return_feedback_term", 0.0) or 0.0),
                "peer_term": float(modifier_entry.get("peer_term", 0.0) or 0.0),
                "market_factor_term": float((modifier_entry.get("factor_terms") or {}).get("market", 0.0) or 0.0),
                "sector_factor_term": float((modifier_entry.get("factor_terms") or {}).get("sector", 0.0) or 0.0),
                "industry_factor_term": float((modifier_entry.get("factor_terms") or {}).get("industry", 0.0) or 0.0),
                "raw_net_bias": float(modifier_entry.get("raw_net_bias", 0.0) or 0.0),
                "net_bias": float(modifier_entry.get("net_bias", 0.0) or 0.0),
                "flow_damping_scale": float(modifier_entry.get("flow_damping_scale", 1.0) or 1.0),
                "feedback_damping_scale": float(modifier_entry.get("feedback_damping_scale", 1.0) or 1.0),
                "stability_zscore": float(modifier_entry.get("stability_zscore", 0.0) or 0.0),
                "decoupling_intensity": float(modifier_entry.get("decoupling_intensity", 0.0) or 0.0),
                "regime_id": str(modifier_entry.get("regime_id", "normal") or "normal"),
                "buy_probability_shift": float(distribution.get("buy_probability_shift", 0.0) or 0.0),
                "price_offset_bias": float(distribution.get("price_offset_bias", 0.0) or 0.0),
                "market_order_ratio_shift": float(distribution.get("market_order_ratio_shift", 0.0) or 0.0),
                "action_probability_scale": float(distribution.get("action_probability_scale", 1.0) or 1.0),
                "quantity_scale": float(distribution.get("quantity_scale", 1.0) or 1.0),
                "source_count": len(modifier_entry.get("event_contributions", []) or []),
                "feedback_source_count": len(modifier_entry.get("return_feedback_contributions", []) or []),
                "peer_source_count": len(modifier_entry.get("peer_contributions", []) or []),
                "peer_event_source_count": len(modifier_entry.get("peer_event_contributions", []) or []),
            },
        }

        if node.type == "asset":
            runtime = self.asset_runtimes[node_id]
            detail_started_at = time.perf_counter()
            quote = runtime.execution_engine.get_quote().to_dict()
            self._accumulate_timing(profile_timings, "history_record.node_series_point.asset_quote", detail_started_at)
            payload.update(
                {
                    "asset_id": runtime.asset.asset_id,
                    "display_name": runtime.asset.display_name,
                    "current_price": float(runtime.last_price),
                    "market_id": runtime.asset.market_id,
                    "sector_id": runtime.asset.sector_id,
                    "industry_id": runtime.asset.industry_id,
                    "open_price": float(modifier_entry.get("open_price", runtime.last_price) or runtime.last_price),
                    "high_price": float(modifier_entry.get("high_price", runtime.last_price) or runtime.last_price),
                    "low_price": float(modifier_entry.get("low_price", runtime.last_price) or runtime.last_price),
                    "close_price": float(modifier_entry.get("close_price", runtime.last_price) or runtime.last_price),
                    "quote": quote,
                    "microstructure": deepcopy(modifier_entry.get("microstructure", {}) or {}),
                    "distribution_pipeline": deepcopy(modifier_entry.get("distribution_pipeline", {}) or {}),
                }
            )

        return payload

    def _history_node_series_snapshot(
        self,
        *,
        raw_event_state: dict[str, Any] | None = None,
        modifier_state: dict[str, Any] | None = None,
        profile_timings: dict[str, float] | None = None,
    ) -> dict[str, dict[str, Any]]:
        raw_event_state = raw_event_state or self._latest_raw_event_state or self._raw_event_state()
        modifier_state = modifier_state or self._latest_modifier_state or self._compute_modifier_state(raw_event_state)
        return {
            node.id: self._node_series_point(
                node.id,
                raw_event_state=raw_event_state,
                modifier_state=modifier_state,
                profile_timings=profile_timings,
            )
            for node in self.config.hierarchy.nodes
        }

    def _hierarchy_health(
        self,
        *,
        raw_event_state: dict[str, Any] | None = None,
        modifier_state: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        raw_event_state = raw_event_state or self._latest_raw_event_state or self._raw_event_state()
        modifier_state = modifier_state or self._latest_modifier_state or self._compute_modifier_state(raw_event_state)
        node_points = self._history_node_series_snapshot(raw_event_state=raw_event_state, modifier_state=modifier_state)

        def rows_for_type(node_type: str) -> list[dict[str, Any]]:
            rows = [dict(point) for point in node_points.values() if point["node_type"] == node_type]
            rows.sort(key=lambda row: (str(row.get("node_name", "")), str(row.get("node_id", ""))))
            return rows

        return {
            "active_transient_event_count": int(
                raw_event_state.get("active_transient_event_count", len(raw_event_state.get("active_transient_events", []) or [])) or 0
            ),
            "active_persistent_event_count": int(
                raw_event_state.get("active_persistent_event_count", len(raw_event_state.get("active_persistent_events", []) or [])) or 0
            ),
            "scheduled_event_count": int(
                raw_event_state.get("scheduled_event_count", len(raw_event_state.get("scheduled_upcoming_events", []) or [])) or 0
            ),
            "active_signal_count": int(
                raw_event_state.get("active_signal_count", len(raw_event_state.get("signals", []) or [])) or 0
            ),
            "markets": rows_for_type("market"),
            "sectors": rows_for_type("sector"),
            "industries": rows_for_type("industry"),
            "assets": rows_for_type("asset"),
        }

    def _asset_event_view(self, asset_id: str, raw_event_state: dict[str, Any]) -> dict[str, Any]:
        node_state = (raw_event_state.get("node_event_states", {}) or {}).get(asset_id, {})
        return {
            "node_id": asset_id,
            "current_value": node_state.get("current_value"),
            "expected_current_value": node_state.get("expected_value"),
            "net_bias": float(node_state.get("net_bias", 0.0) or 0.0),
            "signals": [dict(row) for row in node_state.get("signals", []) or []],
            "active_signal_count": int(
                node_state.get("active_signal_count", len(node_state.get("signals", []) or [])) or 0
            ),
            "active_transient_count": int(node_state.get("active_transient_count", 0) or 0),
            "active_persistent_count": int(node_state.get("active_persistent_count", 0) or 0),
        }

    def _build_asset_observation(
        self,
        asset_id: str,
        modifier_entry: dict[str, Any],
        raw_event_state: dict[str, Any],
        profile_timings: dict[str, float] | None = None,
    ) -> dict[str, Any]:
        runtime = self.asset_runtimes[asset_id]
        detail_started_at = time.perf_counter()
        quote = runtime.execution_engine.get_quote().to_dict()
        self._accumulate_timing(profile_timings, "prepare_decision.build_asset_observation.get_quote", detail_started_at)
        detail_started_at = time.perf_counter()
        statistics = self._asset_statistics(asset_id)
        self._accumulate_timing(
            profile_timings,
            "prepare_decision.build_asset_observation.asset_statistics",
            detail_started_at,
        )
        detail_started_at = time.perf_counter()
        event_state = self._asset_event_view(asset_id, raw_event_state)
        self._accumulate_timing(
            profile_timings,
            "prepare_decision.build_asset_observation.asset_event_view",
            detail_started_at,
        )
        detail_started_at = time.perf_counter()
        distribution_modifiers = self._compact_modifier_payload(modifier_entry)
        self._accumulate_timing(
            profile_timings,
            "prepare_decision.build_asset_observation.compact_modifier_payload",
            detail_started_at,
        )
        detail_started_at = time.perf_counter()
        observation = runtime.participants.observe_market(
            {
                "tick": self.tick,
                "quote": quote,
                "last_price": runtime.last_price,
                "statistics": statistics,
                "event_state": event_state,
            },
            distribution_modifiers=distribution_modifiers,
        )
        self._accumulate_timing(
            profile_timings,
            "prepare_decision.build_asset_observation.observe_market",
            detail_started_at,
        )
        return observation

    def _record_tick(
        self,
        quote: QuoteState,
        volume: int,
        trade_count: int,
        diagnostics: dict[str, Any],
        participant_state: dict[str, Any],
        open_price: float,
        high_price: float,
        low_price: float,
        *,
        raw_event_state: dict[str, Any],
        modifier_state: dict[str, Any],
        profile_timings: dict[str, float] | None = None,
    ) -> None:
        detail_started_at = time.perf_counter()
        primary_modifier = dict(participant_state.get("distribution_modifiers", {}) or {})
        self._accumulate_timing(profile_timings, "history_record.primary_modifier_copy", detail_started_at)
        detail_started_at = time.perf_counter()
        history_node_series = self._history_node_series_snapshot(
            raw_event_state=raw_event_state,
            modifier_state=modifier_state,
            profile_timings=profile_timings,
        )
        self._accumulate_timing(profile_timings, "history_record.history_node_series_snapshot", detail_started_at)
        detail_started_at = time.perf_counter()
        row = {
            "tick": self.tick,
            "open_price": open_price,
            "high_price": high_price,
            "low_price": low_price,
            "close_price": self.last_price,
            "last_price": self.last_price,
            "best_bid": quote.best_bid,
            "best_ask": quote.best_ask,
            "midprice": quote.midprice,
            "spread": quote.spread,
            "volume": volume,
            "trade_count": trade_count,
            "held_shares": participant_state["held_shares"],
            "outstanding_orders": participant_state["outstanding_order_count"],
            "available_slots": participant_state["available_slots"],
            "current_value": participant_state["event_state"]["current_value"],
            "expected_current_value": participant_state["event_state"]["expected_current_value"],
            "event_bias": primary_modifier.get("net_bias", 0.0),
            "propagated_event_term": primary_modifier.get("event_term", 0.0),
            "return_feedback_term": primary_modifier.get("return_feedback_term", 0.0),
            "diagnostics": diagnostics,
            "system_metrics": {
                "active_transient_event_count": int(
                    raw_event_state.get("active_transient_event_count", len(raw_event_state.get("active_transient_events", []) or [])) or 0
                ),
                "active_persistent_event_count": int(
                    raw_event_state.get("active_persistent_event_count", len(raw_event_state.get("active_persistent_events", []) or [])) or 0
                ),
                "scheduled_event_count": int(
                    raw_event_state.get("scheduled_event_count", len(raw_event_state.get("scheduled_upcoming_events", []) or [])) or 0
                ),
                "active_signal_count": int(
                    raw_event_state.get("active_signal_count", len(raw_event_state.get("signals", []) or [])) or 0
                ),
            },
            "node_series": history_node_series,
        }
        self._accumulate_timing(profile_timings, "history_record.build_row", detail_started_at)
        detail_started_at = time.perf_counter()
        self.history.append(row)
        if self._history_limit is not None and len(self.history) > self._history_limit:
            del self.history[:-self._history_limit]
        self._accumulate_timing(profile_timings, "history_record.append_history", detail_started_at)

    def world_step(self, return_state: bool = True) -> dict[str, Any]:
        if self._is_done():
            return self.current_state() if return_state else {
                "tick": self.tick,
                "done": True,
                "performance": self.performance_state(),
            }

        step_started_at = time.perf_counter()
        stage_timings_ms: dict[str, float] = {}
        stage_detail_timings_ms: dict[str, float] = {name: 0.0 for name in self.STAGE_DETAIL_SEQUENCE}
        asset_stage_totals_ms: dict[str, float] = {
            "prepare_decision": 0.0,
            "reserve_build": 0.0,
            "execution": 0.0,
            "post_trade": 0.0,
            "logging": 0.0,
        }
        asset_detail_totals_ms: dict[str, float] = {name: 0.0 for name in self.ASSET_DETAIL_SEQUENCE}
        asset_profiles: list[dict[str, Any]] = []

        self.tick += 1
        primary_runtime = self._primary_runtime()
        open_price = primary_runtime.last_price

        stage_started_at = time.perf_counter()
        detail_started_at = time.perf_counter()
        self.events.step(self.tick, build_public_state=False)
        self._accumulate_timing(stage_detail_timings_ms, "events_and_inputs.events_step", detail_started_at)
        detail_started_at = time.perf_counter()
        _ = self.fundamentals.step(self.tick)
        self._accumulate_timing(stage_detail_timings_ms, "events_and_inputs.fundamentals_step", detail_started_at)
        detail_started_at = time.perf_counter()
        _ = self.news.step(self.tick)
        self._accumulate_timing(stage_detail_timings_ms, "events_and_inputs.news_step", detail_started_at)
        detail_started_at = time.perf_counter()
        _ = self.macro.step(self.tick)
        self._accumulate_timing(stage_detail_timings_ms, "events_and_inputs.macro_step", detail_started_at)
        detail_started_at = time.perf_counter()
        _ = self.admin.step(self.tick)
        self._accumulate_timing(stage_detail_timings_ms, "events_and_inputs.admin_step", detail_started_at)
        stage_timings_ms["events_and_inputs"] = self._elapsed_ms(stage_started_at)

        stage_started_at = time.perf_counter()
        raw_event_state = self._raw_event_state(
            profile_timings=stage_detail_timings_ms,
            include_ui_details=return_state,
        )
        stage_timings_ms["raw_event_state"] = self._elapsed_ms(stage_started_at)

        stage_started_at = time.perf_counter()
        modifier_state = self._compute_modifier_state(raw_event_state, profile_timings=stage_detail_timings_ms)
        stage_timings_ms["modifier_state"] = self._elapsed_ms(stage_started_at)

        asset_results: dict[str, dict[str, Any]] = {}
        primary_result = None
        primary_diagnostics: dict[str, Any] = {}
        primary_participant_state: dict[str, Any] | None = None

        stage_started_at = time.perf_counter()
        for asset_id in self.hierarchy.asset_ids:
            asset_started_at = time.perf_counter()
            asset_stage_breakdown = {
                "prepare_decision": 0.0,
                "reserve_build": 0.0,
                "execution": 0.0,
                "post_trade": 0.0,
                "logging": 0.0,
            }
            asset_detail_breakdown = {name: 0.0 for name in self.ASSET_DETAIL_SEQUENCE}
            runtime = self.asset_runtimes[asset_id]
            modifier_entry = modifier_state["asset_modifiers_by_id"][asset_id]

            asset_stage_started_at = time.perf_counter()
            observation = self._build_asset_observation(
                asset_id,
                modifier_entry,
                raw_event_state,
                profile_timings=asset_detail_breakdown,
            )
            pretrade_quote = dict(observation["quote"])
            detail_started_at = time.perf_counter()
            pretrade_book = runtime.execution_engine.snapshot_book(depth=self.BOOK_SNAPSHOT_DEPTH, current_tick=self.tick)
            self._accumulate_timing(asset_detail_breakdown, "prepare_decision.snapshot_book", detail_started_at)
            detail_started_at = time.perf_counter()
            intents, diagnostics = runtime.participants.decide_action(observation)
            self._accumulate_timing(asset_detail_breakdown, "prepare_decision.decide_action", detail_started_at)
            asset_stage_breakdown["prepare_decision"] = self._elapsed_ms(asset_stage_started_at)

            asset_stage_started_at = time.perf_counter()
            detail_started_at = time.perf_counter()
            reserve_intents, reserve_diagnostics = self._build_reserve_intents(
                asset_id,
                intents,
                pretrade_quote=pretrade_quote,
                pretrade_book=pretrade_book,
            )
            self._accumulate_timing(asset_detail_breakdown, "reserve_build.build_reserve_intents", detail_started_at)
            diagnostics["reserve"] = dict(reserve_diagnostics)
            asset_stage_breakdown["reserve_build"] = self._elapsed_ms(asset_stage_started_at)

            asset_snapshot = runtime.asset.public_snapshot()

            asset_stage_started_at = time.perf_counter()
            detail_started_at = time.perf_counter()
            self.logger.log_orders(self.tick, intents, asset_snapshot=asset_snapshot)
            self._accumulate_timing(asset_detail_breakdown, "execution.log_orders", detail_started_at)
            detail_started_at = time.perf_counter()
            result = runtime.execution_engine.submit_orders([*reserve_intents, *intents], tick=self.tick)
            self._accumulate_timing(asset_detail_breakdown, "execution.submit_orders", detail_started_at)
            detail_started_at = time.perf_counter()
            self.logger.log_execution(self.tick, result, asset_snapshot=asset_snapshot)
            self._accumulate_timing(asset_detail_breakdown, "execution.log_execution", detail_started_at)
            asset_stage_breakdown["execution"] = self._elapsed_ms(asset_stage_started_at)

            asset_stage_started_at = time.perf_counter()
            previous_price = runtime.last_price
            detail_started_at = time.perf_counter()
            if result.fills:
                runtime.last_price = result.fills[-1].price
            else:
                quote = result.quote
                runtime.last_price = quote.midprice or quote.last_trade_price or runtime.last_price
            self._accumulate_timing(asset_detail_breakdown, "post_trade.update_last_price", detail_started_at)

            detail_started_at = time.perf_counter()
            runtime.participants.update_after_execution(result)
            self._accumulate_timing(asset_detail_breakdown, "post_trade.update_after_execution", detail_started_at)
            if asset_id == self.hierarchy.primary_asset_id:
                detail_started_at = time.perf_counter()
                self._ingest_level_transitions(result.level_transitions)
                self._accumulate_timing(asset_detail_breakdown, "post_trade.ingest_level_transitions", detail_started_at)

            detail_started_at = time.perf_counter()
            self._refresh_bootstrap_book(runtime=runtime, reference_price=runtime.last_price)
            self._accumulate_timing(asset_detail_breakdown, "post_trade.refresh_bootstrap_book", detail_started_at)
            if asset_id == self.hierarchy.primary_asset_id:
                detail_started_at = time.perf_counter()
                self._sync_active_level_session_quantities()
                self._accumulate_timing(
                    asset_detail_breakdown,
                    "post_trade.sync_active_level_session_quantities",
                    detail_started_at,
                )

            detail_started_at = time.perf_counter()
            participant_state = runtime.participants.end_of_tick()
            self._accumulate_timing(asset_detail_breakdown, "post_trade.end_of_tick", detail_started_at)
            detail_started_at = time.perf_counter()
            participant_state["event_state"] = self._asset_event_view(asset_id, raw_event_state)
            participant_state["distribution_modifiers"] = self._compact_modifier_payload(modifier_entry)
            self._accumulate_timing(asset_detail_breakdown, "post_trade.decorate_participant_state", detail_started_at)
            detail_started_at = time.perf_counter()
            asset_prices = [previous_price, runtime.last_price, *(fill.price for fill in result.fills)]
            asset_high_price = max(asset_prices)
            asset_low_price = min(asset_prices)

            volume = sum(fill.quantity for fill in result.fills)
            trade_count = len(result.fills)
            asset_return = 0.0 if previous_price == 0 else (runtime.last_price - previous_price) / previous_price
            runtime.return_window.append(asset_return)
            runtime.volume_window.append(volume)
            self._accumulate_timing(asset_detail_breakdown, "post_trade.compute_ohlcv", detail_started_at)
            reserve_fills = self._update_asset_microstructure(
                asset_id,
                intents,
                pretrade_quote=pretrade_quote,
                pretrade_book=pretrade_book,
                result=result,
                volume=volume,
                trade_count=trade_count,
                reserve_diagnostics=reserve_diagnostics,
                profile_timings=asset_detail_breakdown,
            )
            diagnostics["reserve"].update(reserve_fills)
            detail_started_at = time.perf_counter()
            modifier_entry["microstructure"] = runtime.microstructure_state.to_dict()
            self._accumulate_timing(asset_detail_breakdown, "post_trade.microstructure_to_dict", detail_started_at)
            asset_stage_breakdown["post_trade"] = self._elapsed_ms(asset_stage_started_at)

            asset_stage_started_at = time.perf_counter()
            detail_started_at = time.perf_counter()
            log_snapshot = MarketSnapshot(
                tick=self.tick,
                asset=asset_snapshot,
                quote=runtime.execution_engine.get_quote(),
                last_price=float(runtime.last_price),
                history_tail=[],
                statistics=self._asset_statistics(asset_id),
                event_state=participant_state["event_state"],
            )
            self._accumulate_timing(asset_detail_breakdown, "logging.market_snapshot", detail_started_at)
            detail_started_at = time.perf_counter()
            self.logger.log_quote(
                self.tick,
                log_snapshot,
                participant_state,
            )
            self._accumulate_timing(asset_detail_breakdown, "logging.log_quote", detail_started_at)
            detail_started_at = time.perf_counter()
            self.logger.log_microstructure(
                self.tick,
                asset_snapshot=asset_snapshot,
                modifier_entry=modifier_entry,
            )
            self._accumulate_timing(asset_detail_breakdown, "logging.log_microstructure", detail_started_at)
            asset_stage_breakdown["logging"] = self._elapsed_ms(asset_stage_started_at)

            for stage_name, stage_value in asset_stage_breakdown.items():
                asset_stage_totals_ms[stage_name] += float(stage_value)
            for stage_name, stage_value in asset_detail_breakdown.items():
                asset_detail_totals_ms[stage_name] += float(stage_value)
            asset_profiles.append(
                {
                    "asset_id": asset_id,
                    "total_ms": self._elapsed_ms(asset_started_at),
                    **{f"{stage_name}_ms": float(stage_value) for stage_name, stage_value in asset_stage_breakdown.items()},
                    "detail_timings_ms": {name: float(value) for name, value in asset_detail_breakdown.items()},
                }
            )

            asset_results[asset_id] = {
                "result": result,
                "diagnostics": diagnostics,
                "participant_state": participant_state,
                "volume": volume,
                "trade_count": trade_count,
                "return": asset_return,
                "open_price": float(previous_price),
                "high_price": float(asset_high_price),
                "low_price": float(asset_low_price),
                "close_price": float(runtime.last_price),
            }

            if asset_id == self.hierarchy.primary_asset_id:
                primary_result = result
                primary_diagnostics = diagnostics
                primary_participant_state = participant_state
        stage_timings_ms["asset_loop"] = self._elapsed_ms(stage_started_at)

        assert primary_result is not None
        assert primary_participant_state is not None

        stage_started_at = time.perf_counter()
        detail_started_at = time.perf_counter()
        self._sync_primary_aliases()
        self._accumulate_timing(stage_detail_timings_ms, "aggregate_state.sync_primary_aliases", detail_started_at)

        detail_started_at = time.perf_counter()
        aggregate_metrics = self._aggregate_node_metrics(
            {asset_id: float(payload["return"]) for asset_id, payload in asset_results.items()},
            profile_timings=stage_detail_timings_ms,
        )
        self._accumulate_timing(stage_detail_timings_ms, "aggregate_state.aggregate_node_metrics", detail_started_at)
        detail_started_at = time.perf_counter()
        for node_id, entry in modifier_state["node_modifiers_by_id"].items():
            if node_id in aggregate_metrics:
                entry["current_value"] = float(aggregate_metrics[node_id]["current_value"])
                entry["current_return"] = float(aggregate_metrics[node_id]["current_return"])
                entry["lagged_return"] = float(self.node_states[node_id].get("current_return", 0.0) or 0.0)
        self._accumulate_timing(stage_detail_timings_ms, "aggregate_state.update_node_modifier_metrics", detail_started_at)
        detail_started_at = time.perf_counter()
        for asset_id, payload in asset_results.items():
            modifier_entry = modifier_state["asset_modifiers_by_id"][asset_id]
            modifier_entry["current_price"] = float(self.asset_runtimes[asset_id].last_price)
            modifier_entry["current_return"] = float(payload["return"])
            modifier_entry["volume"] = int(payload["volume"])
            modifier_entry["trade_count"] = int(payload["trade_count"])
            modifier_entry["open_price"] = float(payload["open_price"])
            modifier_entry["high_price"] = float(payload["high_price"])
            modifier_entry["low_price"] = float(payload["low_price"])
            modifier_entry["close_price"] = float(payload["close_price"])
        self._accumulate_timing(stage_detail_timings_ms, "aggregate_state.update_asset_modifier_metrics", detail_started_at)

        self._latest_raw_event_state = raw_event_state
        self._latest_modifier_state = modifier_state
        detail_started_at = time.perf_counter()
        self._refresh_hierarchy_states(
            event_state=raw_event_state,
            modifier_state=modifier_state,
            aggregate_metrics=aggregate_metrics,
            profile_timings=stage_detail_timings_ms,
        )
        self._accumulate_timing(stage_detail_timings_ms, "aggregate_state.refresh_hierarchy_states", detail_started_at)
        stage_timings_ms["aggregate_state"] = self._elapsed_ms(stage_started_at)

        primary_participant_state["event_state"] = deepcopy(raw_event_state)
        primary_participant_state["distribution_modifiers"] = self._compact_modifier_payload(
            modifier_state["primary_asset_modifier"]
        )

        prices = [open_price, self.last_price, *(fill.price for fill in primary_result.fills)]
        high_price = max(prices)
        low_price = min(prices)
        post_quote = self.execution_engine.get_quote()

        stage_started_at = time.perf_counter()
        volume = int(asset_results[self.hierarchy.primary_asset_id]["volume"])
        trade_count = int(asset_results[self.hierarchy.primary_asset_id]["trade_count"])
        self._record_tick(
            post_quote,
            volume,
            trade_count,
            primary_diagnostics,
            primary_participant_state,
            open_price,
            high_price,
            low_price,
            raw_event_state=raw_event_state,
            modifier_state=modifier_state,
            profile_timings=stage_detail_timings_ms,
        )
        stage_timings_ms["history_record"] = self._elapsed_ms(stage_started_at)

        response: dict[str, Any] | None = None
        stage_started_at = time.perf_counter()
        if return_state:
            post_snapshot = self._snapshot(include_history_tail=False)
            participant_state_by_asset = {
                asset_id: deepcopy(payload["participant_state"])
                for asset_id, payload in asset_results.items()
            }

            min_visible_tick = max(0, self.tick - self.config.history_tail_length + 1)
            response = {
                "tick": self.tick,
                "snapshot": post_snapshot.to_dict(),
                "participant_state": primary_participant_state,
                "participant_state_by_asset": participant_state_by_asset,
                "event_state": post_snapshot.event_state,
                "modifier_state": deepcopy(self._latest_modifier_state),
                "diagnostics": primary_diagnostics,
                "book": self.execution_engine.snapshot_book(depth=self.BOOK_SNAPSHOT_DEPTH, current_tick=self.tick),
                "books_by_asset": self._books_by_asset(),
                "level_sessions": self._visible_level_sessions(min_visible_tick=min_visible_tick),
                "order_sessions_by_asset": self._order_sessions_by_asset(min_visible_tick=min_visible_tick),
                "hierarchy": self._hierarchy_state(),
                "hierarchy_health": self._hierarchy_health(raw_event_state=raw_event_state, modifier_state=modifier_state),
                **self._state_event_tails(),
                "done": self._is_done(),
            }
        stage_timings_ms["state_payload"] = self._elapsed_ms(stage_started_at) if return_state else 0.0

        total_ms = self._elapsed_ms(step_started_at)
        slowest_asset = max(asset_profiles, key=lambda row: row["total_ms"], default=None)
        asset_bottleneck_stage, asset_bottleneck_ms = max(
            asset_stage_totals_ms.items(),
            key=lambda item: item[1],
            default=("prepare_decision", 0.0),
        )
        overall_bottleneck_candidates = {
            **stage_timings_ms,
            **{f"asset.{stage_name}": value for stage_name, value in asset_stage_totals_ms.items()},
        }
        overall_bottleneck_stage, overall_bottleneck_ms = max(
            overall_bottleneck_candidates.items(),
            key=lambda item: item[1],
            default=("unknown", 0.0),
        )
        performance_profile = {
            "tick": self.tick,
            "total_ms": float(total_ms),
            "asset_count": len(self.hierarchy.asset_ids),
            "mean_asset_ms": float((stage_timings_ms["asset_loop"] / len(self.hierarchy.asset_ids)) if self.hierarchy.asset_ids else 0.0),
            "max_asset_ms": float(slowest_asset["total_ms"]) if slowest_asset is not None else 0.0,
            "slowest_asset": slowest_asset,
            "stage_sequence": [
                "events_and_inputs",
                "raw_event_state",
                "modifier_state",
                "asset_loop",
                "aggregate_state",
                "history_record",
                "state_payload",
            ],
            "asset_stage_sequence": [
                "prepare_decision",
                "reserve_build",
                "execution",
                "post_trade",
                "logging",
            ],
            "stage_detail_sequence": list(self.STAGE_DETAIL_SEQUENCE),
            "asset_detail_sequence": list(self.ASSET_DETAIL_SEQUENCE),
            "stage_timings_ms": {key: float(value) for key, value in stage_timings_ms.items()},
            "stage_detail_timings_ms": {key: float(value) for key, value in stage_detail_timings_ms.items()},
            "asset_stage_totals_ms": {key: float(value) for key, value in asset_stage_totals_ms.items()},
            "asset_detail_totals_ms": {key: float(value) for key, value in asset_detail_totals_ms.items()},
            "asset_profiles": asset_profiles,
            "asset_bottleneck_stage": f"asset.{asset_bottleneck_stage}",
            "asset_bottleneck_ms": float(asset_bottleneck_ms),
            "bottleneck_stage": overall_bottleneck_stage,
            "bottleneck_ms": float(overall_bottleneck_ms),
        }
        self._record_performance_profile(performance_profile)

        if response is not None:
            response["performance"] = self.performance_state()
            return response

        return {
            "tick": self.tick,
            "done": self._is_done(),
        }

    def run(self, steps: int | None = None) -> dict[str, Any]:
        if steps is None:
            remaining = self._remaining_ticks()
            if remaining is None:
                raise ValueError("steps must be provided when n_ticks is 0")
            target = remaining
        else:
            target = max(0, int(steps))
            remaining = self._remaining_ticks()
            if remaining is not None:
                target = min(target, remaining)

        if target == 0:
            return self.current_state(history_limit=self.config.history_tail_length)

        last_state: dict[str, Any] | None = None
        for _ in range(target):
            last_state = self.world_step()
        assert last_state is not None
        return last_state

    def current_state(self, history_limit: int | None = None) -> dict[str, Any]:
        if self._latest_raw_event_state is None or self._latest_modifier_state is None:
            self._recompute_live_state(force_reset=(self.tick == 0))
        full_event_state = self._ensure_full_raw_event_state()

        snapshot = self._snapshot().to_dict()
        participant_state = self.participants.end_of_tick()
        participant_state["event_state"] = deepcopy(full_event_state)
        participant_state["distribution_modifiers"] = self._compact_modifier_payload(
            self._latest_modifier_state["primary_asset_modifier"]
        )
        history_window = self._history_window(history_limit)
        history = self._copy_rows(history_window)
        min_visible_tick = self._min_visible_tick(history_window)
        return {
            "tick": self.tick,
            "snapshot": snapshot,
            "participant_state": participant_state,
            "participant_state_by_asset": self._participant_states_by_asset(
                raw_event_state=full_event_state,
                modifier_state=self._latest_modifier_state,
            ),
            "event_state": snapshot["event_state"],
            "modifier_state": deepcopy(self._latest_modifier_state),
            "history": history,
            "history_total_length": self.tick,
            "history_window_limit": history_limit if history_limit is not None else len(history),
            "remaining_ticks": self._remaining_ticks(),
            "book": self.execution_engine.snapshot_book(depth=self.BOOK_SNAPSHOT_DEPTH, current_tick=self.tick),
            "books_by_asset": self._books_by_asset(),
            "level_sessions": self._visible_level_sessions(min_visible_tick=min_visible_tick),
            "order_sessions_by_asset": self._order_sessions_by_asset(min_visible_tick=min_visible_tick),
            "hierarchy": self._hierarchy_state(),
            "hierarchy_health": self._hierarchy_health(
                raw_event_state=full_event_state,
                modifier_state=self._latest_modifier_state,
            ),
            "performance": self.performance_state(),
            **self._state_event_tails(),
            "config": self.config.to_dict(),
            "done": self._is_done(),
            "consistency": self.logger.validate_consistency(),
        }

    def generate_option_surfaces(
        self,
        assets: list[str] | tuple[str, ...] | None = None,
        maturities: list[float] | tuple[float, ...] | None = None,
        strikes: list[float] | tuple[float, ...] | None = None,
        models: tuple[str, ...] = ("event_mixture", "parametric_surface", "flat"),
        config: dict[str, Any] | None = None,
        history_limit: int | None = None,
    ) -> dict[str, dict[str, Any]]:
        from options.surface_engine import generate_option_surfaces

        snapshot = self.current_state(
            history_limit=self.config.history_tail_length if history_limit is None else int(history_limit)
        )
        return generate_option_surfaces(
            snapshot,
            assets=assets,
            maturities=maturities,
            strikes=strikes,
            models=models,
            config=config,
        )

    def delta_state(
        self,
        since_tick: int,
        history_limit: int | None = None,
        *,
        focus_node_id: str | None = None,
        focus_asset_id: str | None = None,
        requested_node_ids: set[str] | None = None,
    ) -> dict[str, Any]:
        if self._latest_raw_event_state is None or self._latest_modifier_state is None:
            self._recompute_live_state(force_reset=(self.tick == 0))
        full_event_state = self._ensure_full_raw_event_state()

        history_window = self._history_window(history_limit)
        history_delta = self._copy_history_rows(
            [row for row in history_window if int(row["tick"]) > since_tick],
            requested_node_ids=requested_node_ids,
        )
        min_visible_tick = self._min_visible_tick(history_window)
        resolved_focus_asset_id = self._focused_asset_id(focus_node_id=focus_node_id, focus_asset_id=focus_asset_id)
        focused_participant_state = None
        focused_book = None
        focused_order_sessions = None
        if resolved_focus_asset_id is not None:
            focused_participant_state = self._focused_participant_state(
                resolved_focus_asset_id,
                raw_event_state=full_event_state,
                modifier_state=self._latest_modifier_state,
            )
            focused_book = self._focused_book_view(resolved_focus_asset_id)
            focused_order_sessions = self._visible_order_sessions_for_asset(
                resolved_focus_asset_id,
                min_visible_tick=min_visible_tick,
            )
        return {
            "tick": self.tick,
            "snapshot": self._snapshot(include_history_tail=False).to_dict(),
            "participant_state": {
                **self.participants.end_of_tick(),
                "event_state": deepcopy(full_event_state),
                "distribution_modifiers": self._compact_modifier_payload(
                    self._latest_modifier_state["primary_asset_modifier"]
                ),
            },
            "event_state": deepcopy(full_event_state),
            "modifier_state": deepcopy(self._latest_modifier_state),
            "node_runtime_state": self._node_runtime_state(),
            "history_delta": history_delta,
            "history_total_length": self.tick,
            "history_window_limit": history_limit if history_limit is not None else len(history_window),
            "remaining_ticks": self._remaining_ticks(),
            "book": self.execution_engine.snapshot_book(depth=self.BOOK_SNAPSHOT_DEPTH, current_tick=self.tick),
            "level_sessions": self._visible_level_sessions(min_visible_tick=min_visible_tick),
            "focused_asset_id": resolved_focus_asset_id,
            "focused_participant_state": focused_participant_state,
            "focused_book": focused_book,
            "focused_order_sessions": focused_order_sessions,
            "focused_recent_orders": self._focus_rows(self.logger.order_log, focus_node_id=focus_node_id, limit=self.EVENT_TAIL_LENGTH),
            "focused_recent_fills": self._focus_rows(self.logger.trade_log, focus_node_id=focus_node_id, limit=self.EVENT_TAIL_LENGTH),
            "focused_recent_cancellations": self._focus_rows(
                self.logger.cancel_log,
                focus_node_id=focus_node_id,
                limit=self.EVENT_TAIL_LENGTH,
            ),
            "focused_recent_rejections": self._focus_rows(self.logger.warning_log, focus_node_id=focus_node_id, limit=self.EVENT_TAIL_LENGTH),
            "performance": self.performance_state(),
            "done": self._is_done(),
            "consistency": self.logger.validate_consistency(),
        }

    def export_run(self, base_directory: str | Path | None = None) -> Path:
        if base_directory is None:
            base_directory = Path.cwd() / "outputs"
        base_directory = Path(base_directory)
        stamp = datetime.now(UTC).strftime("run_%Y%m%dT%H%M%SZ")
        target = base_directory / stamp
        self.logger.export(target)
        return target
