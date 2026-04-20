from __future__ import annotations

import math
from collections.abc import Mapping
from typing import Any

from .baseline_event_mixture import generate_event_mixture_surface
from .baseline_flat import generate_flat_surface
from .baseline_parametric_surface import generate_parametric_surface
from .calibration_helpers import (
    annualize_volatility,
    clamp,
    maturity_label,
    resolve_maturity_grid,
    resolve_strike_grid,
    safe_kurtosis,
    safe_skew,
    safe_stdev,
    smooth_volatility_anchor,
)
from .diagnostics import run_surface_diagnostics
from .pricing_tools import forward_from_spot
from .schemas import (
    AssetOptionState,
    EventVarianceComponent,
    MaturityState,
    OptionSurfaceConfig,
    OptionSurfaceResult,
    TailRiskComponent,
)


def _snapshot_from_input(sim_state: Any, config: OptionSurfaceConfig) -> dict[str, Any]:
    if hasattr(sim_state, "current_state") and callable(getattr(sim_state, "current_state")):
        return sim_state.current_state(history_limit=int(config.history_lookback))
    if isinstance(sim_state, Mapping):
        return dict(sim_state)
    raise TypeError("sim_state must be a simulation snapshot mapping or an object exposing current_state().")


def _asset_ids(snapshot: dict[str, Any]) -> list[str]:
    modifier_state = dict(snapshot.get("modifier_state", {}) or {})
    asset_modifiers = dict(modifier_state.get("asset_modifiers_by_id", {}) or {})
    if asset_modifiers:
        return sorted(str(asset_id) for asset_id in asset_modifiers)
    books_by_asset = dict(snapshot.get("books_by_asset", {}) or {})
    return sorted(str(asset_id) for asset_id in books_by_asset)


def _resolve_requested_assets(snapshot: dict[str, Any], assets: list[str] | tuple[str, ...] | None) -> list[str]:
    available = _asset_ids(snapshot)
    if assets is None:
        return available
    modifier_state = dict(snapshot.get("modifier_state", {}) or {})
    asset_modifiers = dict(modifier_state.get("asset_modifiers_by_id", {}) or {})
    symbol_map = {
        str(entry.get("asset_id", asset_id)): str(asset_id)
        for asset_id, entry in asset_modifiers.items()
    }
    display_name_map = {
        str(entry.get("display_name", asset_id)): str(asset_id)
        for asset_id, entry in asset_modifiers.items()
    }
    resolved: list[str] = []
    for raw_asset in assets:
        asset = str(raw_asset)
        if asset in asset_modifiers or asset in snapshot.get("books_by_asset", {}):
            resolved.append(asset)
        elif asset in symbol_map:
            resolved.append(symbol_map[asset])
        elif asset in display_name_map:
            resolved.append(display_name_map[asset])
    return sorted(set(resolved))


def _book_summary(asset_book_state: dict[str, Any]) -> dict[str, float]:
    quote = dict(asset_book_state.get("quote", {}) or {})
    book = dict(asset_book_state.get("book", {}) or {})
    bids = list(book.get("bids", []) or [])
    asks = list(book.get("asks", []) or [])
    bid_depth = sum(float(row.get("quantity", 0.0) or 0.0) for row in bids[:3])
    ask_depth = sum(float(row.get("quantity", 0.0) or 0.0) for row in asks[:3])
    total_depth = bid_depth + ask_depth
    return {
        "spread": float(quote.get("spread", 0.0) or 0.0),
        "midprice": float(quote.get("midprice", asset_book_state.get("last_price", 0.0)) or 0.0),
        "best_bid": float(quote.get("best_bid", 0.0) or 0.0),
        "best_ask": float(quote.get("best_ask", 0.0) or 0.0),
        "near_bid_depth": float(bid_depth),
        "near_ask_depth": float(ask_depth),
        "depth_imbalance": 0.0 if total_depth <= 0.0 else float((bid_depth - ask_depth) / total_depth),
    }


def _history_returns(snapshot: dict[str, Any], asset_id: str, lookback: int) -> list[float]:
    history = list(snapshot.get("history", []) or [])
    returns: list[float] = []
    for row in history[-max(1, int(lookback)) :]:
        node_series = dict(row.get("node_series", {}) or {})
        asset_point = dict(node_series.get(asset_id, {}) or {})
        if "current_return" in asset_point:
            returns.append(float(asset_point.get("current_return", 0.0) or 0.0))
    return returns


def _hierarchy_event_rows(snapshot: dict[str, Any], asset_id: str, modifier_entry: dict[str, Any], spot: float) -> list[dict[str, Any]]:
    event_state = dict(snapshot.get("event_state", {}) or {})
    node_event_states = dict(event_state.get("node_event_states", {}) or {})
    hierarchy_nodes = [
        str(asset_id),
        str(modifier_entry.get("industry_id", "")),
        str(modifier_entry.get("sector_id", "")),
        str(modifier_entry.get("market_id", "")),
    ]
    level_weights = {
        str(asset_id): 1.0,
        str(modifier_entry.get("industry_id", "")): 0.78,
        str(modifier_entry.get("sector_id", "")): 0.62,
        str(modifier_entry.get("market_id", "")): 0.5,
    }
    current_tick = int(snapshot.get("tick", 0) or 0)
    rows: list[dict[str, Any]] = []
    for node_id in hierarchy_nodes:
        if not node_id or node_id not in node_event_states:
            continue
        node_state = dict(node_event_states.get(node_id, {}) or {})
        node_bias = float(node_state.get("net_bias", 0.0) or 0.0)
        for kind, key in (
            ("scheduled", "upcoming_scheduled_events"),
            ("lead_in", "active_lead_in_events"),
            ("transient", "active_transient_events"),
            ("persistent", "active_persistent_events"),
        ):
            for raw_row in list(node_state.get(key, []) or []):
                row = dict(raw_row)
                raw_effect = dict(row.get("raw_effect", {}) or {})
                reference_price = float(raw_effect.get("reference_price", spot) or spot)
                value_delta = row.get("value_delta")
                surprise = row.get("surprise")
                fair_value = row.get("fair_value")
                expected_value = row.get("expected_value")
                realized_value = row.get("realized_value")

                if value_delta is not None:
                    base_move = abs(float(value_delta)) / max(reference_price, 1e-9)
                elif surprise is not None:
                    base_move = abs(float(surprise)) / max(reference_price, 1e-9)
                elif fair_value is not None and reference_price > 0.0:
                    base_move = abs(float(fair_value) - reference_price) / reference_price
                elif expected_value is not None and realized_value is not None and reference_price > 0.0:
                    base_move = abs(float(realized_value) - float(expected_value)) / reference_price
                else:
                    base_move = 0.0
                if base_move <= 0.0 and kind in {"scheduled", "lead_in"}:
                    base_move = 0.015 * float(level_weights[node_id])

                if "signed_response" in raw_effect:
                    asymmetry = clamp(float(raw_effect.get("signed_response", 0.0) or 0.0), -1.0, 1.0)
                elif value_delta is not None:
                    asymmetry = clamp(float(value_delta) / max(reference_price * 0.08, 1e-9), -1.0, 1.0)
                else:
                    asymmetry = clamp(node_bias, -1.0, 1.0)

                rows.append(
                    {
                        "node_id": node_id,
                        "kind": kind,
                        "level_weight": float(level_weights[node_id]),
                        "base_move": float(base_move),
                        "asymmetry": float(asymmetry),
                        "release_tick": row.get("release_tick"),
                        "activation_tick": row.get("activation_tick"),
                        "lead_in_tick": row.get("lead_in_tick"),
                        "age_ticks": float(row.get("age_ticks", 0.0) or 0.0),
                        "event_type_id": row.get("event_type_id"),
                        "metadata": {
                            "current_tick": current_tick,
                            "latent": kind in {"scheduled", "lead_in"} and row.get("realized_value") is None,
                            "definition_id": row.get("definition_id"),
                            "kind": kind,
                        },
                    }
                )
    return rows


def _build_asset_option_state(snapshot: dict[str, Any], asset_id: str, config: OptionSurfaceConfig) -> AssetOptionState:
    modifier_state = dict(snapshot.get("modifier_state", {}) or {})
    modifier_entry = dict((modifier_state.get("asset_modifiers_by_id", {}) or {}).get(asset_id, {}) or {})
    asset_book_state = dict((snapshot.get("books_by_asset", {}) or {}).get(asset_id, {}) or {})
    book_summary = _book_summary(asset_book_state)
    spot = float(
        asset_book_state.get("last_price")
        or modifier_entry.get("current_price")
        or book_summary.get("midprice")
        or snapshot.get("snapshot", {}).get("last_price")
        or 0.0
    )
    returns = _history_returns(snapshot, asset_id, int(config.history_lookback))
    asset_statistics = dict(asset_book_state.get("statistics", {}) or {})
    short_raw_vol = safe_stdev(returns[-max(2, int(config.realized_vol_window)) :])
    long_raw_vol = safe_stdev(returns)
    fallback_raw_vol = float(asset_statistics.get("realized_volatility", 0.0) or 0.0)
    realized_vol = max(
        annualize_volatility(short_raw_vol, config.ticks_per_year),
        annualize_volatility(fallback_raw_vol, config.ticks_per_year),
        float(config.minimum_vol),
    )
    longer_window_vol = max(annualize_volatility(long_raw_vol, config.ticks_per_year), realized_vol)
    microstructure = dict(modifier_entry.get("microstructure", {}) or {})
    volatility_state = realized_vol * (1.0 + 0.35 * float(microstructure.get("recent_volatility", 0.0) or 0.0))
    smoothed_vol = smooth_volatility_anchor(
        realized_vol,
        longer_window_vol,
        volatility_state,
        minimum_vol=float(config.minimum_vol),
        maximum_vol=float(config.maximum_vol),
    )
    hierarchy_rows = _hierarchy_event_rows(snapshot, asset_id, modifier_entry, spot)
    liquidity_state = {
        key: float(microstructure.get(key, 0.0) or 0.0)
        for key in (
            "recent_volatility",
            "liquidity_fragility",
            "short_squeeze_risk",
            "long_squeeze_risk",
            "short_stress",
            "long_stress",
            "short_holding_cost",
            "long_holding_cost",
            "reserve_activation_intensity",
            "reserve_activation_buy",
            "reserve_activation_sell",
            "reserve_replenishment_buy",
            "reserve_replenishment_sell",
            "flow_imbalance",
            "aggressive_flow_imbalance",
            "visible_near_depth_buy",
            "visible_near_depth_sell",
            "reserve_buy_support",
            "reserve_sell_support",
        )
    }
    liquidity_state["depth_imbalance"] = float(book_summary["depth_imbalance"])
    liquidity_state["spread"] = float(book_summary["spread"])
    trend_metrics = {
        "recent_return": float(asset_statistics.get("recent_return", 0.0) or 0.0),
        "short_term_momentum": float(microstructure.get("short_term_momentum", 0.0) or 0.0),
        "mid_term_momentum": float(microstructure.get("mid_term_momentum", 0.0) or 0.0),
        "long_term_momentum": float(microstructure.get("long_term_momentum", 0.0) or 0.0),
        "trend_pressure": float(microstructure.get("trend_pressure", 0.0) or 0.0),
    }
    return AssetOptionState(
        asset_id=str(asset_id),
        symbol=str(modifier_entry.get("asset_id", asset_id)),
        spot=max(spot, 1e-9),
        tick=int(snapshot.get("tick", 0) or 0),
        rate=float(config.rate),
        dividend_yield=float(config.dividend_yield),
        realized_volatility=float(realized_vol),
        smoothed_volatility=float(smoothed_vol),
        volatility_state=float(volatility_state),
        regime_id=str(modifier_entry.get("regime_id", (modifier_state.get("relationship_state", {}) or {}).get("regime_id", "normal"))),
        recent_returns=tuple(float(value) for value in returns),
        return_mean=0.0 if not returns else float(sum(returns) / len(returns)),
        return_skew=float(safe_skew(returns)),
        return_kurtosis=float(safe_kurtosis(returns)),
        trend_metrics=trend_metrics,
        liquidity_state=liquidity_state,
        book_summary=book_summary,
        event_state={
            "event_rows": hierarchy_rows,
            "spans": {
                "asset_id": str(asset_id),
                "industry_id": str(modifier_entry.get("industry_id", "")),
                "sector_id": str(modifier_entry.get("sector_id", "")),
                "market_id": str(modifier_entry.get("market_id", "")),
            },
        },
        hierarchy_state={
            "market_id": str(modifier_entry.get("market_id", "")),
            "sector_id": str(modifier_entry.get("sector_id", "")),
            "industry_id": str(modifier_entry.get("industry_id", "")),
            "relationship_state": dict(modifier_state.get("relationship_state", {}) or {}),
            "hierarchy_health": dict(snapshot.get("hierarchy_health", {}) or {}),
        },
        modifier_state=modifier_entry,
        metadata={
            "prv_dependent": False,
            "state_sources": ["spot", "history", "event_state", "modifier_state", "books_by_asset"],
        },
    )


def _event_type_multiplier(event_type_id: str | None) -> float:
    event_type = str(event_type_id or "")
    if "scheduled" in event_type or "periodic" in event_type:
        return 1.15
    if "persistent" in event_type:
        return 1.08
    if "shock" in event_type:
        return 1.0
    return 1.0


def _build_event_variance_components(
    asset_state: AssetOptionState,
    maturity_years: float,
    config: OptionSurfaceConfig,
) -> tuple[EventVarianceComponent, ...]:
    components: list[EventVarianceComponent] = []
    maturity_ticks = float(maturity_years) * float(config.ticks_per_year)
    for index, event_row in enumerate(asset_state.event_state.get("event_rows", []) or []):
        kind = str(event_row.get("kind", "scheduled"))
        release_tick = event_row.get("release_tick")
        current_tick = int(event_row.get("metadata", {}).get("current_tick", asset_state.tick) or asset_state.tick)
        if release_tick is not None:
            horizon_ticks = max(0.0, float(release_tick) - float(current_tick))
        else:
            horizon_ticks = 0.0
        if kind in {"scheduled", "lead_in"} and horizon_ticks > maturity_ticks:
            continue

        base_move = float(event_row.get("base_move", 0.0) or 0.0)
        level_weight = float(event_row.get("level_weight", 1.0) or 1.0)
        age_ticks = float(event_row.get("age_ticks", 0.0) or 0.0)
        type_multiplier = _event_type_multiplier(event_row.get("event_type_id"))
        if kind == "scheduled":
            persistence = 0.35
            horizon_weight = 1.0 if maturity_ticks <= 0.0 else clamp(1.0 - horizon_ticks / max(maturity_ticks, 1e-9), 0.35, 1.0)
        elif kind == "lead_in":
            persistence = 0.55
            horizon_weight = 1.0
        elif kind == "persistent":
            persistence = 0.9
            horizon_weight = 1.0 + float(config.event_mixture.persistent_event_broadening) * math.tanh(maturity_years)
        else:
            persistence = math.exp(-age_ticks / max(1.0, 0.35 * max(maturity_ticks, 1.0)))
            horizon_weight = clamp(persistence, 0.2, 1.0)

        intensity = clamp(base_move * type_multiplier * level_weight, 0.0, 2.0)
        variance = (
            float(config.event_mixture.event_variance_scale)
            * level_weight
            * horizon_weight
            * (base_move**2)
            * (0.35 + 0.65 * persistence)
            * type_multiplier
        )
        if variance > 0.0:
            components.append(
                EventVarianceComponent(
                    component_id=f"{kind}_{index}",
                    source_node_id=str(event_row.get("node_id")),
                    event_type_id=None if event_row.get("event_type_id") is None else str(event_row.get("event_type_id")),
                    intensity=float(intensity),
                    variance=float(variance),
                    probability=1.0 if kind in {"transient", "persistent"} else 0.6,
                    asymmetry=float(event_row.get("asymmetry", 0.0) or 0.0),
                    persistence=float(persistence),
                    horizon_years=float(horizon_ticks) / float(config.ticks_per_year),
                    metadata={"latent": False, "kind": kind},
                )
            )

        if bool(event_row.get("metadata", {}).get("latent", False)):
            latent_intensity = max(base_move, 0.012 * level_weight)
            latent_variance = (
                float(config.event_mixture.latent_uncertainty_scale)
                * level_weight
                * horizon_weight
                * (latent_intensity**2)
                * (0.4 + 0.6 * persistence)
            )
            components.append(
                EventVarianceComponent(
                    component_id=f"{kind}_latent_{index}",
                    source_node_id=str(event_row.get("node_id")),
                    event_type_id=None if event_row.get("event_type_id") is None else str(event_row.get("event_type_id")),
                    intensity=float(latent_intensity),
                    variance=float(latent_variance),
                    probability=0.5,
                    asymmetry=0.25 * float(event_row.get("asymmetry", 0.0) or 0.0),
                    persistence=float(persistence),
                    horizon_years=float(horizon_ticks) / float(config.ticks_per_year),
                    metadata={"latent": True, "kind": kind},
                )
            )
    return tuple(components)


def _build_tail_risk_components(asset_state: AssetOptionState, maturity_years: float) -> tuple[TailRiskComponent, ...]:
    maturity_scale = 0.6 + 0.4 * math.sqrt(max(maturity_years, 0.0))
    liquidity = asset_state.liquidity_state
    liquidity_fragility = float(liquidity.get("liquidity_fragility", 0.0) or 0.0)
    short_squeeze_risk = float(liquidity.get("short_squeeze_risk", 0.0) or 0.0)
    long_squeeze_risk = float(liquidity.get("long_squeeze_risk", 0.0) or 0.0)
    short_stress = float(liquidity.get("short_stress", 0.0) or 0.0)
    long_stress = float(liquidity.get("long_stress", 0.0) or 0.0)
    reserve_activation = float(liquidity.get("reserve_activation_intensity", 0.0) or 0.0)
    spread_ratio = 0.0 if asset_state.spot <= 0.0 else float(liquidity.get("spread", 0.0) or 0.0) / asset_state.spot
    downside_intensity = maturity_scale * max(liquidity_fragility, long_squeeze_risk, long_stress, max(-float(liquidity.get("flow_imbalance", 0.0) or 0.0), 0.0))
    upside_intensity = maturity_scale * max(short_squeeze_risk, 0.5 * short_stress, max(float(liquidity.get("flow_imbalance", 0.0) or 0.0), 0.0))
    reserve_intensity = maturity_scale * max(reserve_activation, spread_ratio * 25.0)

    components: list[TailRiskComponent] = []
    if downside_intensity > 0.0 or reserve_intensity > 0.0:
        components.append(
            TailRiskComponent(
                component_id="downside_tail",
                source="liquidity_fragility",
                premium=float(downside_intensity + 0.5 * reserve_intensity),
                downside_weight=clamp(0.55 + 0.45 * downside_intensity, 0.0, 1.5),
                upside_weight=0.1 * upside_intensity,
                fragility_scale=float(liquidity_fragility),
                jump_scale=0.12 + 0.18 * max(downside_intensity, reserve_intensity),
            )
        )
    if upside_intensity > 0.0:
        components.append(
            TailRiskComponent(
                component_id="upside_squeeze",
                source="squeeze_fragility",
                premium=float(upside_intensity),
                downside_weight=0.05 * downside_intensity,
                upside_weight=clamp(0.3 + 0.7 * upside_intensity, 0.0, 1.4),
                fragility_scale=float(max(short_squeeze_risk, reserve_activation)),
                jump_scale=0.1 + 0.16 * upside_intensity,
            )
        )
    return tuple(components)


def _build_maturity_state(
    asset_state: AssetOptionState,
    maturity_years: float,
    config: OptionSurfaceConfig,
) -> MaturityState:
    forward = forward_from_spot(asset_state.spot, maturity_years, rate=asset_state.rate, dividend_yield=asset_state.dividend_yield)
    event_variance_components = _build_event_variance_components(asset_state, maturity_years, config)
    tail_risk_components = _build_tail_risk_components(asset_state, maturity_years)
    realized_vol_anchor = clamp(
        float(asset_state.smoothed_volatility) * (1.0 + 0.03 * math.log1p(max(maturity_years * config.ticks_per_year, 0.0))),
        float(config.minimum_vol),
        float(config.maximum_vol),
    )
    maturity_ticks = float(maturity_years) * float(config.ticks_per_year)
    spans_known_event = any(
        component.horizon_years * config.ticks_per_year <= maturity_ticks and not bool(component.metadata.get("latent_only", False))
        for component in event_variance_components
    )
    return MaturityState(
        maturity_years=float(maturity_years),
        maturity_ticks=float(maturity_ticks),
        maturity_label=maturity_label(float(maturity_years), config.ticks_per_year),
        forward=float(forward),
        discount_factor=math.exp(-float(asset_state.rate) * float(maturity_years)),
        realized_vol_anchor=float(realized_vol_anchor),
        spans_known_event=bool(spans_known_event),
        event_variance_components=event_variance_components,
        tail_risk_components=tail_risk_components,
        regime_scale=float(config.risk_neutral.regime_scales.get(asset_state.regime_id, 1.0)),
        metadata={
            "event_component_count": len(event_variance_components),
            "tail_component_count": len(tail_risk_components),
        },
    )


def _generate_single_model(
    model_name: str,
    asset_state: AssetOptionState,
    maturity_states: tuple[MaturityState, ...],
    strikes: tuple[float, ...],
    config: OptionSurfaceConfig,
) -> OptionSurfaceResult:
    if model_name == "flat":
        result = generate_flat_surface(asset_state, maturity_states, strikes, config)
    elif model_name == "event_mixture":
        result = generate_event_mixture_surface(asset_state, maturity_states, strikes, config)
    elif model_name == "parametric_surface":
        result = generate_parametric_surface(asset_state, maturity_states, strikes, config)
    else:
        raise ValueError(f"unsupported option surface model {model_name!r}")
    result.diagnostics = run_surface_diagnostics(result)
    return result


def generate_option_surfaces(
    sim_state: Any,
    assets: list[str] | tuple[str, ...] | None = None,
    maturities: list[float] | tuple[float, ...] | None = None,
    strikes: list[float] | tuple[float, ...] | None = None,
    models: tuple[str, ...] = ("event_mixture", "parametric_surface", "flat"),
    config: dict[str, Any] | OptionSurfaceConfig | None = None,
) -> dict[str, dict[str, OptionSurfaceResult]]:
    resolved_config = OptionSurfaceConfig.from_dict(config)
    snapshot = _snapshot_from_input(sim_state, resolved_config)
    selected_assets = _resolve_requested_assets(snapshot, assets)

    results: dict[str, dict[str, OptionSurfaceResult]] = {}
    for asset_id in selected_assets:
        asset_state = _build_asset_option_state(snapshot, asset_id, resolved_config)
        maturity_grid = resolve_maturity_grid(
            maturities,
            default_maturity_ticks=resolved_config.default_maturity_ticks,
            ticks_per_year=resolved_config.ticks_per_year,
        )
        strike_grid = resolve_strike_grid(
            strikes,
            spot=asset_state.spot,
            default_strike_multipliers=resolved_config.default_strike_multipliers,
        )
        maturity_states = tuple(_build_maturity_state(asset_state, maturity, resolved_config) for maturity in maturity_grid)
        asset_results: dict[str, OptionSurfaceResult] = {}
        for model_name in models:
            asset_results[str(model_name)] = _generate_single_model(
                str(model_name),
                asset_state,
                maturity_states,
                strike_grid,
                resolved_config,
            )
        results[str(asset_id)] = asset_results
    return results
