from __future__ import annotations

import csv
import json
from copy import deepcopy
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from .config import MarketConfig
from .types import ExecutionBatchResult, MarketSnapshot, OrderIntent


class RunLogger:
    def __init__(self, config: MarketConfig):
        self.config = config
        self._rolling_limit = None if config.n_ticks > 0 else max(2000, config.history_tail_length * 50)
        self.configuration_log: dict[str, Any] = {
            "created_at_utc": datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z"),
            "config": config.to_dict(),
            "placeholder_flags": [
                "flat_fundamental_model",
                "null_news_engine",
                "null_macro_engine",
                "null_human_admin_layer",
            ],
        }
        self.order_log: list[dict[str, Any]] = []
        self.trade_log: list[dict[str, Any]] = []
        self.cancel_log: list[dict[str, Any]] = []
        self.quote_log: list[dict[str, Any]] = []
        self.microstructure_log: list[dict[str, Any]] = []
        self.performance_log: list[dict[str, Any]] = []
        self.performance_profile_log: list[dict[str, Any]] = []
        self.warning_log: list[dict[str, Any]] = []
        self.tick_log: list[dict[str, Any]] = []

    def _trim(self, rows: list[dict[str, Any]]) -> None:
        if self._rolling_limit is not None and len(rows) > self._rolling_limit:
            del rows[:-self._rolling_limit]

    @staticmethod
    def _asset_context(asset_snapshot: dict[str, Any]) -> dict[str, Any]:
        return {
            "asset_id": asset_snapshot.get("asset_id"),
            "display_name": asset_snapshot.get("display_name"),
            "node_id": asset_snapshot.get("node_id"),
            "market_id": asset_snapshot.get("market_id"),
            "sector_id": asset_snapshot.get("sector_id"),
            "industry_id": asset_snapshot.get("industry_id"),
        }

    def log_orders(self, tick: int, orders: list[OrderIntent], *, asset_snapshot: dict[str, Any]) -> None:
        asset_context = self._asset_context(asset_snapshot)
        for order in orders:
            self.order_log.append(
                {
                    "tick": tick,
                    "order_id": order.order_id,
                    "owner_id": order.owner_id,
                    "side": order.side,
                    "quantity": order.quantity,
                    "order_type": order.order_type,
                    "limit_price": order.limit_price,
                    "metadata": dict(order.metadata),
                    **asset_context,
                }
            )
        self._trim(self.order_log)

    def log_execution(self, tick: int, result: ExecutionBatchResult, *, asset_snapshot: dict[str, Any]) -> None:
        asset_context = self._asset_context(asset_snapshot)
        for fill in result.fills:
            self.trade_log.append({**asdict(fill), **asset_context})
        for cancellation in result.cancelled_orders:
            self.cancel_log.append({**asdict(cancellation), **asset_context})
        for rejection in result.rejections:
            self.warning_log.append(
                {
                    "tick": tick,
                    "order_id": rejection.order_id,
                    "reason": rejection.reason,
                    "kind": "rejection",
                    **asset_context,
                }
            )
        self._trim(self.trade_log)
        self._trim(self.cancel_log)
        self._trim(self.warning_log)

    def log_quote(self, tick: int, snapshot: MarketSnapshot, participant_state: dict[str, Any]) -> None:
        quote = snapshot.quote.to_dict()
        asset_context = self._asset_context(snapshot.asset)
        self.quote_log.append(
            {
                "tick": tick,
                "last_price": snapshot.last_price,
                "best_bid": quote["best_bid"],
                "best_ask": quote["best_ask"],
                "midprice": quote["midprice"],
                "spread": quote["spread"],
                "participant_held_shares": participant_state["held_shares"],
                "participant_outstanding_orders": participant_state["outstanding_order_count"],
                **asset_context,
            }
        )
        self.tick_log.append(
            {
                "tick": tick,
                "statistics": snapshot.statistics,
                "participant_state": participant_state,
                **asset_context,
            }
        )
        self._trim(self.quote_log)
        self._trim(self.tick_log)

    def log_microstructure(self, tick: int, *, asset_snapshot: dict[str, Any], modifier_entry: dict[str, Any]) -> None:
        asset_context = self._asset_context(asset_snapshot)
        distribution = dict(modifier_entry.get("distribution", {}) or {})
        microstructure = dict(modifier_entry.get("microstructure", {}) or {})
        pipeline = dict(modifier_entry.get("distribution_pipeline", {}) or {})
        self.microstructure_log.append(
            {
                "tick": tick,
                "node_id": modifier_entry.get("node_id"),
                "buy_probability_shift": float(distribution.get("buy_probability_shift", 0.0) or 0.0),
                "price_offset_bias": float(distribution.get("price_offset_bias", 0.0) or 0.0),
                "market_order_ratio_shift": float(distribution.get("market_order_ratio_shift", 0.0) or 0.0),
                "action_probability_scale": float(distribution.get("action_probability_scale", 1.0) or 1.0),
                "quantity_scale": float(distribution.get("quantity_scale", 1.0) or 1.0),
                "short_crowding": float(microstructure.get("short_crowding", 0.0) or 0.0),
                "long_crowding": float(microstructure.get("long_crowding", 0.0) or 0.0),
                "short_stress": float(microstructure.get("short_stress", 0.0) or 0.0),
                "long_stress": float(microstructure.get("long_stress", 0.0) or 0.0),
                "short_holding_cost": float(microstructure.get("short_holding_cost", 0.0) or 0.0),
                "long_holding_cost": float(microstructure.get("long_holding_cost", 0.0) or 0.0),
                "liquidity_fragility": float(microstructure.get("liquidity_fragility", 0.0) or 0.0),
                "reserve_depth_buy": float(microstructure.get("reserve_depth_buy", 0.0) or 0.0),
                "reserve_depth_sell": float(microstructure.get("reserve_depth_sell", 0.0) or 0.0),
                "reserve_distance_buy": float(microstructure.get("reserve_distance_buy", 0.0) or 0.0),
                "reserve_distance_sell": float(microstructure.get("reserve_distance_sell", 0.0) or 0.0),
                "reserve_activation_intensity": float(microstructure.get("reserve_activation_intensity", 0.0) or 0.0),
                "short_squeeze_risk": float(microstructure.get("short_squeeze_risk", 0.0) or 0.0),
                "long_squeeze_risk": float(microstructure.get("long_squeeze_risk", 0.0) or 0.0),
                "distribution_pipeline_json": json.dumps(pipeline, default=str),
                **asset_context,
            }
        )
        self._trim(self.microstructure_log)

    def log_performance(self, tick: int, profile: dict[str, Any]) -> None:
        stage_timings = dict(profile.get("stage_timings_ms", {}) or {})
        asset_stage_timings = dict(profile.get("asset_stage_totals_ms", {}) or {})
        slowest_asset = dict(profile.get("slowest_asset", {}) or {})
        self.performance_profile_log.append(deepcopy(profile))
        self.performance_log.append(
            {
                "tick": tick,
                "total_ms": float(profile.get("total_ms", 0.0) or 0.0),
                "events_and_inputs_ms": float(stage_timings.get("events_and_inputs", 0.0) or 0.0),
                "raw_event_state_ms": float(stage_timings.get("raw_event_state", 0.0) or 0.0),
                "modifier_state_ms": float(stage_timings.get("modifier_state", 0.0) or 0.0),
                "asset_loop_ms": float(stage_timings.get("asset_loop", 0.0) or 0.0),
                "aggregate_state_ms": float(stage_timings.get("aggregate_state", 0.0) or 0.0),
                "history_record_ms": float(stage_timings.get("history_record", 0.0) or 0.0),
                "state_payload_ms": float(stage_timings.get("state_payload", 0.0) or 0.0),
                "asset_prepare_decision_ms": float(asset_stage_timings.get("prepare_decision", 0.0) or 0.0),
                "asset_reserve_build_ms": float(asset_stage_timings.get("reserve_build", 0.0) or 0.0),
                "asset_execution_ms": float(asset_stage_timings.get("execution", 0.0) or 0.0),
                "asset_post_trade_ms": float(asset_stage_timings.get("post_trade", 0.0) or 0.0),
                "asset_logging_ms": float(asset_stage_timings.get("logging", 0.0) or 0.0),
                "asset_count": int(profile.get("asset_count", 0) or 0),
                "mean_asset_ms": float(profile.get("mean_asset_ms", 0.0) or 0.0),
                "max_asset_ms": float(profile.get("max_asset_ms", 0.0) or 0.0),
                "slowest_asset_id": slowest_asset.get("asset_id"),
                "slowest_asset_ms": float(slowest_asset.get("total_ms", 0.0) or 0.0),
                "bottleneck_stage": profile.get("bottleneck_stage"),
                "bottleneck_ms": float(profile.get("bottleneck_ms", 0.0) or 0.0),
            }
        )
        self._trim(self.performance_profile_log)
        self._trim(self.performance_log)

    @staticmethod
    def _write_json(path: Path, payload: Any) -> None:
        path.write_text(json.dumps(payload, indent=2, default=str))

    def _performance_flamegraph_payload(self) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        for profile in self.performance_profile_log:
            stage_sequence = list(profile.get("stage_sequence", []) or [])
            asset_stage_sequence = list(profile.get("asset_stage_sequence", []) or [])
            stage_timings = dict(profile.get("stage_timings_ms", {}) or {})
            asset_profiles = list(profile.get("asset_profiles", []) or [])
            row = {
                "name": f"tick {profile.get('tick')}",
                "tick": int(profile.get("tick", 0) or 0),
                "value_ms": float(profile.get("total_ms", 0.0) or 0.0),
                "children": [],
            }
            for stage_name in stage_sequence:
                stage_value = float(stage_timings.get(stage_name, 0.0) or 0.0)
                child: dict[str, Any] = {"name": stage_name, "value_ms": stage_value, "children": []}
                if stage_name == "asset_loop":
                    for asset_profile in asset_profiles:
                        asset_child = {
                            "name": f"asset {asset_profile.get('asset_id', '--')}",
                            "asset_id": asset_profile.get("asset_id"),
                            "value_ms": float(asset_profile.get("total_ms", 0.0) or 0.0),
                            "children": [],
                        }
                        for sub_stage in asset_stage_sequence:
                            asset_child["children"].append(
                                {
                                    "name": sub_stage,
                                    "value_ms": float(asset_profile.get(f"{sub_stage}_ms", 0.0) or 0.0),
                                }
                            )
                        child["children"].append(asset_child)
                row["children"].append(child)
            rows.append(row)
        return rows

    def _performance_trace_payload(self) -> dict[str, Any]:
        trace_events: list[dict[str, Any]] = [
            {"name": "process_name", "ph": "M", "pid": 1, "tid": 1, "args": {"name": "Mock Equity Market Kernel"}},
            {"name": "thread_name", "ph": "M", "pid": 1, "tid": 1, "args": {"name": "simulation"}},
        ]
        current_ts_us = 0.0
        for profile in self.performance_profile_log:
            tick = int(profile.get("tick", 0) or 0)
            total_us = float(profile.get("total_ms", 0.0) or 0.0) * 1000.0
            stage_sequence = list(profile.get("stage_sequence", []) or [])
            asset_stage_sequence = list(profile.get("asset_stage_sequence", []) or [])
            stage_timings = dict(profile.get("stage_timings_ms", {}) or {})
            asset_profiles = list(profile.get("asset_profiles", []) or [])
            tick_ts = current_ts_us
            trace_events.append(
                {
                    "name": f"tick {tick}",
                    "cat": "tick",
                    "ph": "X",
                    "pid": 1,
                    "tid": 1,
                    "ts": int(round(tick_ts)),
                    "dur": int(round(total_us)),
                    "args": {"tick": tick},
                }
            )
            stage_cursor_us = tick_ts
            for stage_name in stage_sequence:
                stage_us = float(stage_timings.get(stage_name, 0.0) or 0.0) * 1000.0
                if stage_us > 0.0:
                    trace_events.append(
                        {
                            "name": stage_name,
                            "cat": "stage",
                            "ph": "X",
                            "pid": 1,
                            "tid": 1,
                            "ts": int(round(stage_cursor_us)),
                            "dur": int(round(stage_us)),
                            "args": {"tick": tick},
                        }
                    )
                if stage_name == "asset_loop":
                    asset_cursor_us = stage_cursor_us
                    for asset_profile in asset_profiles:
                        asset_total_us = float(asset_profile.get("total_ms", 0.0) or 0.0) * 1000.0
                        trace_events.append(
                            {
                                "name": f"asset {asset_profile.get('asset_id', '--')}",
                                "cat": "asset",
                                "ph": "X",
                                "pid": 1,
                                "tid": 1,
                                "ts": int(round(asset_cursor_us)),
                                "dur": int(round(asset_total_us)),
                                "args": {"tick": tick, "asset_id": asset_profile.get("asset_id")},
                            }
                        )
                        sub_cursor_us = asset_cursor_us
                        for sub_stage in asset_stage_sequence:
                            sub_us = float(asset_profile.get(f"{sub_stage}_ms", 0.0) or 0.0) * 1000.0
                            if sub_us > 0.0:
                                trace_events.append(
                                    {
                                        "name": sub_stage,
                                        "cat": "asset_stage",
                                        "ph": "X",
                                        "pid": 1,
                                        "tid": 1,
                                        "ts": int(round(sub_cursor_us)),
                                        "dur": int(round(sub_us)),
                                        "args": {"tick": tick, "asset_id": asset_profile.get("asset_id")},
                                    }
                                )
                            sub_cursor_us += sub_us
                        asset_cursor_us += asset_total_us
                stage_cursor_us += stage_us
            current_ts_us += max(total_us, 1.0)
        return {
            "displayTimeUnit": "ms",
            "traceEvents": trace_events,
        }

    def validate_consistency(self) -> dict[str, Any]:
        trade_ticks = {row["tick"] for row in self.trade_log}
        quote_ticks = {row["tick"] for row in self.quote_log}
        missing_quote_ticks = sorted(trade_ticks - quote_ticks)
        return {
            "is_consistent": len(missing_quote_ticks) == 0,
            "missing_quote_ticks": missing_quote_ticks,
            "order_count": len(self.order_log),
            "trade_count": len(self.trade_log),
            "cancel_count": len(self.cancel_log),
            "quote_count": len(self.quote_log),
            "warning_count": len(self.warning_log),
        }

    def export(self, directory: str | Path) -> Path:
        directory = Path(directory)
        directory.mkdir(parents=True, exist_ok=True)

        (directory / "configuration.json").write_text(json.dumps(self.configuration_log, indent=2))
        (directory / "consistency.json").write_text(json.dumps(self.validate_consistency(), indent=2))
        (directory / "tick_log.json").write_text(json.dumps(self.tick_log, indent=2, default=str))
        self._write_json(directory / "performance_profiles.json", self.performance_profile_log)
        self._write_json(directory / "performance_flamegraph.json", self._performance_flamegraph_payload())
        self._write_json(directory / "performance_trace.json", self._performance_trace_payload())

        self._write_csv(directory / "orders.csv", self.order_log)
        self._write_csv(directory / "trades.csv", self.trade_log)
        self._write_csv(directory / "cancels.csv", self.cancel_log)
        self._write_csv(directory / "quotes.csv", self.quote_log)
        self._write_csv(directory / "microstructure.csv", self.microstructure_log)
        self._write_csv(directory / "performance.csv", self.performance_log)
        self._write_csv(directory / "warnings.csv", self.warning_log)
        return directory

    @staticmethod
    def _write_csv(path: Path, rows: list[dict[str, Any]]) -> None:
        if not rows:
            path.write_text("")
            return
        fieldnames = list(rows[0].keys())
        with path.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=fieldnames)
            writer.writeheader()
            writer.writerows(rows)
