from __future__ import annotations

import math
from typing import Any

import numpy as np

from options import generate_option_surfaces


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def _safe_float(value: Any, default: float) -> float:
    try:
        numeric = float(value)
    except (TypeError, ValueError):
        return float(default)
    if math.isnan(numeric) or math.isinf(numeric):
        return float(default)
    return numeric


def _safe_int(value: Any, default: int) -> int:
    try:
        numeric = int(float(value))
    except (TypeError, ValueError):
        return int(default)
    return int(numeric)


def _parse_number_list(raw: Any, *, cast: type, default: list[float | int]) -> list[float | int]:
    if raw is None:
        return list(default)
    if isinstance(raw, (list, tuple)):
        values = list(raw)
    else:
        values = [token.strip() for token in str(raw).split(",")]
    parsed: list[float | int] = []
    for value in values:
        if value in ("", None):
            continue
        try:
            parsed.append(cast(value))
        except (TypeError, ValueError):
            continue
    return parsed or list(default)


def _asset_ids(snapshot: dict[str, Any]) -> list[str]:
    modifier_state = dict(snapshot.get("modifier_state", {}) or {})
    asset_modifiers = dict(modifier_state.get("asset_modifiers_by_id", {}) or {})
    if asset_modifiers:
        return sorted(str(asset_id) for asset_id in asset_modifiers)
    books_by_asset = dict(snapshot.get("books_by_asset", {}) or {})
    return sorted(str(asset_id) for asset_id in books_by_asset)


def _resolve_asset_id(snapshot: dict[str, Any], requested_asset_id: str | None) -> str:
    available = _asset_ids(snapshot)
    if not available:
        raise ValueError("no assets are available for analytics")
    if requested_asset_id and requested_asset_id in available:
        return str(requested_asset_id)

    hierarchy = dict(snapshot.get("hierarchy", {}) or {})
    primary_asset_id = hierarchy.get("primary_asset_id", hierarchy.get("primaryAssetId"))
    if primary_asset_id in available:
        return str(primary_asset_id)
    return available[0]


def _asset_history(snapshot: dict[str, Any], asset_id: str, lookback: int) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for row in list(snapshot.get("history", []) or [])[-max(1, int(lookback)) :]:
        point = dict((row.get("node_series", {}) or {}).get(asset_id, {}) or {})
        if point:
            rows.append({"tick": int(row.get("tick", 0) or 0), "point": point})
    return rows


def _rolling_slice(values: list[float], end_index: int, window: int) -> list[float]:
    if not values:
        return []
    start_index = max(0, int(end_index) - max(1, int(window)) + 1)
    return values[start_index : int(end_index) + 1]


def _rolling_mean(values: list[float], end_index: int, window: int) -> float:
    window_values = _rolling_slice(values, end_index, window)
    if not window_values:
        return 0.0
    return float(np.mean(window_values))


def _rolling_std(values: list[float], end_index: int, window: int) -> float:
    window_values = _rolling_slice(values, end_index, window)
    if not window_values:
        return 0.0
    if len(window_values) == 1:
        return abs(float(window_values[0]))
    return float(np.std(window_values))


def _annualization_factor(ticks_per_day: float) -> float:
    return math.sqrt(max(float(ticks_per_day), 1.0) * 252.0)


def _nearest_maturity_row(rows: list[dict[str, Any]], target_ticks: float) -> dict[str, Any] | None:
    if not rows:
        return None
    return min(rows, key=lambda row: abs(_safe_float(row.get("maturity_ticks"), 0.0) - float(target_ticks)))


def _options_model_prv_curve(
    snapshot: dict[str, Any],
    asset_id: str,
    model: str,
    maturities: list[int],
    *,
    rate: float,
    dividend_yield: float,
    realized_anchor: float,
) -> list[dict[str, Any]]:
    if model not in {"parametric_surface", "event_mixture", "flat"}:
        return []
    try:
        selected_options = _options_payload(
            snapshot,
            asset_id,
            {
                "model": model,
                "maturities": maturities,
                "strikes": [1.0],
                "rate": rate,
                "dividend_yield": dividend_yield,
            },
        )
    except Exception:
        return []
    curve: list[dict[str, Any]] = []
    for maturity_row in list(selected_options.get("maturities", []) or []):
        parameters = dict(maturity_row.get("parameters", {}) or {})
        forecast_vol_pct = float(100.0 * _safe_float(parameters.get("atm_vol"), 0.0))
        premium_vol_pct = float(forecast_vol_pct - realized_anchor)
        curve.append(
            {
                "maturity_ticks": int(round(_safe_float(maturity_row.get("maturity_ticks"), 0.0))),
                "forecast_vol_pct": forecast_vol_pct,
                "anchor_vol_pct": realized_anchor,
                "premium_vol_pct": premium_vol_pct,
                "carry_forward_pct": 0.0,
                "event_bump_pct": float(100.0 * _safe_float(parameters.get("event_bump"), 0.0)),
                "stress_premium_pct": float(100.0 * _safe_float(parameters.get("stress_premium"), 0.0)),
                "spans_known_event": bool(maturity_row.get("spans_known_event")),
                "model": model,
            }
        )
    return curve


def _historical_options_model_forecast_pct(
    history: list[dict[str, Any]],
    series: list[dict[str, Any]],
    asset_id: str,
    model: str,
    maturity_ticks: float,
    *,
    rate: float,
    dividend_yield: float,
) -> list[float | None]:
    forecasts: list[float | None] = []
    if model not in {"parametric_surface", "event_mixture", "flat"}:
        return [None for _ in series]

    for index, row in enumerate(history):
        point = dict(row["point"])
        price = max(
            1e-9,
            _safe_float(
                point.get("close_price"),
                _safe_float(point.get("current_price"), _safe_float(point.get("current_value"), 1.0)),
            ),
        )
        quote = dict(point.get("quote", {}) or {})
        if not quote:
            quote = {
                "best_bid": price,
                "best_ask": price,
                "midprice": price,
                "spread": 0.0,
            }
        modifier = dict(point.get("modifier", {}) or {})
        microstructure = dict(point.get("microstructure", {}) or {})
        realized_tick_vol = _safe_float(series[index].get("realized_vol_pct"), 0.0) / (100.0 * math.sqrt(252.0))
        mini_history = [
            {"tick": int(history_row["tick"]), "node_series": {asset_id: history_row["point"]}}
            for history_row in history[: index + 1]
        ]
        mini_snapshot = {
            "tick": int(row["tick"]),
            "history": mini_history,
            "modifier_state": {
                "asset_modifiers_by_id": {
                    asset_id: {
                        "asset_id": asset_id,
                        "current_price": price,
                        "microstructure": microstructure,
                        "regime_id": str(modifier.get("regime_id", "normal") or "normal"),
                    }
                },
                "relationship_state": {"regime_id": str(modifier.get("regime_id", "normal") or "normal")},
            },
            "books_by_asset": {
                asset_id: {
                    "last_price": price,
                    "quote": quote,
                    "book": {"bids": [], "asks": []},
                    "statistics": {
                        "recent_return": _safe_float(point.get("current_return"), 0.0),
                        "realized_volatility": realized_tick_vol,
                    },
                }
            },
            "event_state": {
                "node_event_states": {
                    asset_id: {
                        "net_bias": _safe_float(point.get("event_net_bias"), 0.0),
                        "upcoming_scheduled_events": [],
                        "active_lead_in_events": [],
                        "active_transient_events": [],
                        "active_persistent_events": [],
                    }
                }
            },
        }
        curve = _options_model_prv_curve(
            mini_snapshot,
            asset_id,
            model,
            [int(round(maturity_ticks))],
            rate=rate,
            dividend_yield=dividend_yield,
            realized_anchor=_safe_float(series[index].get("realized_vol_pct"), 0.0),
        )
        forecasts.append(float(curve[0]["forecast_vol_pct"]) if curve else None)
    return forecasts


def _options_payload(
    snapshot: dict[str, Any],
    asset_id: str,
    request: dict[str, Any],
) -> dict[str, Any]:
    model = str(request.get("model", "parametric_surface") or "parametric_surface")
    maturities = _parse_number_list(
        request.get("maturities"),
        cast=int,
        default=[5, 10, 21, 42, 63, 126],
    )
    strikes = _parse_number_list(
        request.get("strikes"),
        cast=float,
        default=[0.8, 0.9, 0.95, 1.0, 1.05, 1.1, 1.2],
    )
    rate = _safe_float(request.get("rate"), 0.04)
    dividend_yield = _safe_float(request.get("dividend_yield"), 0.015)

    surface_map = generate_option_surfaces(
        snapshot,
        assets=[asset_id],
        maturities=maturities,
        strikes=strikes,
        models=(model,),
        config={
            "rate": rate,
            "dividend_yield": dividend_yield,
        },
    )
    result = surface_map[asset_id][model]
    maturity_rows: list[dict[str, Any]] = []
    smile_curves: list[dict[str, Any]] = []

    for maturity_state in result.maturities:
        maturity = float(maturity_state.maturity_years)
        maturity_rows.append(
            {
                "maturity_years": maturity,
                "maturity_ticks": float(maturity_state.maturity_ticks),
                "label": str(maturity_state.maturity_label),
                "forward": float(maturity_state.forward),
                "spans_known_event": bool(maturity_state.spans_known_event),
                "parameters": {
                    "atm_vol": float(result.parameters_by_maturity[maturity].atm_vol),
                    "downside_skew": float(result.parameters_by_maturity[maturity].downside_skew),
                    "upside_skew": float(result.parameters_by_maturity[maturity].upside_skew),
                    "curvature": float(result.parameters_by_maturity[maturity].curvature),
                    "event_bump": float(result.parameters_by_maturity[maturity].event_bump),
                    "stress_premium": float(result.parameters_by_maturity[maturity].stress_premium),
                },
                "decomposition": {
                    key: float(value)
                    for key, value in dict(result.decomposition_by_maturity[maturity]).items()
                },
                "mixture_component_count": len(result.mixture_specs_by_maturity.get(maturity, ())),
            }
        )
        smile_curves.append(
            {
                "maturity_years": maturity,
                "maturity_ticks": float(maturity_state.maturity_ticks),
                "strikes": [float(strike) for strike in result.quote_grid.strikes],
                "call_prices": [float(value) for value in result.quote_grid.call_prices[maturity]],
                "put_prices": [float(value) for value in result.quote_grid.put_prices[maturity]],
                "call_ivs": [float(value) for value in result.quote_grid.call_ivs[maturity]],
                "put_ivs": [float(value) for value in result.quote_grid.put_ivs[maturity]],
            }
        )

    return {
        "model": model,
        "asset_id": asset_id,
        "symbol": str(result.asset_state.symbol),
        "spot": float(result.asset_state.spot),
        "tick": int(snapshot.get("tick", 0) or 0),
        "maturities": maturity_rows,
        "smile_curves": smile_curves,
        "term_structure": list(result.diagnostics.get("atm_term_structure", []) or []),
        "skew_by_maturity": list(result.diagnostics.get("skew_by_maturity", []) or []),
        "curvature_by_maturity": list(result.diagnostics.get("curvature_by_maturity", []) or []),
        "event_bumps": list(result.diagnostics.get("event_bumps", []) or []),
        "checks": {
            "smoothness": dict(result.diagnostics.get("smoothness", {}) or {}),
            "monotonicity": dict(result.diagnostics.get("monotonicity", {}) or {}),
            "no_arbitrage": dict(result.diagnostics.get("no_arbitrage", {}) or {}),
            "stress_regime": dict(result.diagnostics.get("stress_regime", {}) or {}),
        },
        "request": {
            "maturities": [int(value) for value in maturities],
            "strikes": [float(value) for value in strikes],
            "rate": float(rate),
            "dividend_yield": float(dividend_yield),
        },
    }


def _short_interest_payload(
    snapshot: dict[str, Any],
    asset_id: str,
    request: dict[str, Any],
) -> dict[str, Any]:
    lookback = max(20, _safe_int(request.get("lookback"), 180))
    volume_lookback = max(5, min(lookback, _safe_int(request.get("volume_lookback"), min(20, lookback))))
    base_pct = _safe_float(request.get("base_pct"), 8.0)
    max_pct = _safe_float(request.get("max_pct"), 55.0)
    float_shares = max(1.0, _safe_float(request.get("float_shares"), 1_000_000.0))
    ticks_per_day = max(1.0, _safe_float(request.get("ticks_per_day"), 20.0))
    history = _asset_history(snapshot, asset_id, lookback)
    tick_volumes = [_safe_float(row["point"].get("volume"), 0.0) for row in history]

    series: list[dict[str, Any]] = []
    for index, row in enumerate(history):
        point = row["point"]
        micro = dict(point.get("microstructure", {}) or {})
        flow_imbalance = _safe_float(micro.get("flow_imbalance"), 0.0)
        short_crowding = _safe_float(micro.get("short_crowding"), 0.0)
        short_stress = _safe_float(micro.get("short_stress"), 0.0)
        short_holding_cost = _safe_float(micro.get("short_holding_cost"), 0.0)
        liquidity_fragility = _safe_float(micro.get("liquidity_fragility"), 0.0)
        short_squeeze_risk = _safe_float(micro.get("short_squeeze_risk"), 0.0)
        reserve_activation = _safe_float(micro.get("reserve_activation_intensity"), 0.0)

        short_interest_pct = _clamp(
            base_pct
            + 18.0 * short_crowding
            + 16.0 * short_stress
            + 12.0 * short_holding_cost
            + 8.0 * liquidity_fragility
            + 7.5 * short_squeeze_risk
            + 4.0 * max(-flow_imbalance, 0.0)
            - 3.5 * reserve_activation,
            0.0,
            max_pct,
        )
        utilization_pct = _clamp(
            100.0 * (
                0.44 * short_crowding
                + 0.24 * short_stress
                + 0.2 * short_squeeze_risk
                + 0.12 * liquidity_fragility
            ),
            0.0,
            100.0,
        )
        short_interest_shares = float_shares * short_interest_pct / 100.0
        average_tick_volume = max(0.0, _rolling_mean(tick_volumes, index, volume_lookback))
        average_daily_volume = max(0.0, average_tick_volume * ticks_per_day)
        days_to_cover = short_interest_shares / max(1.0, average_daily_volume)
        series.append(
            {
                "tick": int(row["tick"]),
                "short_interest_pct": float(short_interest_pct),
                "utilization_pct": float(utilization_pct),
                "days_to_cover": float(days_to_cover),
                "average_tick_volume": float(average_tick_volume),
                "average_daily_volume": float(average_daily_volume),
                "crowding_pct": float(100.0 * short_crowding),
                "squeeze_risk_pct": float(100.0 * short_squeeze_risk),
                "borrow_pressure_pct": float(
                    100.0
                    * _clamp(
                        0.38 * short_holding_cost
                        + 0.3 * short_stress
                        + 0.18 * liquidity_fragility
                        + 0.14 * reserve_activation,
                        0.0,
                        1.0,
                    )
                ),
            }
        )

    latest = series[-1] if series else {
        "tick": int(snapshot.get("tick", 0) or 0),
        "short_interest_pct": float(base_pct),
        "utilization_pct": 0.0,
        "days_to_cover": 0.0,
        "average_tick_volume": 0.0,
        "average_daily_volume": 0.0,
        "crowding_pct": 0.0,
        "squeeze_risk_pct": 0.0,
        "borrow_pressure_pct": 0.0,
    }
    return {
        "asset_id": asset_id,
        "tick": int(snapshot.get("tick", 0) or 0),
        "series": series,
        "summary": dict(latest),
        "request": {
            "lookback": int(lookback),
            "volume_lookback": int(volume_lookback),
            "base_pct": float(base_pct),
            "max_pct": float(max_pct),
            "float_shares": float(float_shares),
            "ticks_per_day": float(ticks_per_day),
        },
    }


def _prv_payload(
    snapshot: dict[str, Any],
    asset_id: str,
    request: dict[str, Any],
) -> dict[str, Any]:
    comparison_model = str(request.get("comparison_model", request.get("model", "parametric_surface")) or "parametric_surface").strip().lower()
    if comparison_model not in {"parametric_surface", "event_mixture", "flat"}:
        comparison_model = "parametric_surface"
    lookback = max(20, _safe_int(request.get("lookback"), 60))
    vol_window = max(5, min(lookback, _safe_int(request.get("vol_window"), min(30, lookback))))
    ticks_per_day = max(1.0, _safe_float(request.get("ticks_per_day"), 20.0))
    reversion_ticks = max(1.0, _safe_float(request.get("reversion_ticks"), 42.0))
    summary_maturity_ticks = max(1.0, _safe_float(request.get("summary_maturity_ticks"), 21.0))
    maturities = sorted(
        {
            max(1, int(value))
            for value in _parse_number_list(
                request.get("maturities"),
                cast=int,
                default=[5, 10, 21, 42, 63, 126],
            )
        }
    )
    history = _asset_history(snapshot, asset_id, lookback)
    returns = [_safe_float(row["point"].get("current_return"), 0.0) for row in history]
    annualization = _annualization_factor(ticks_per_day)

    series: list[dict[str, Any]] = []
    latest_realized_tick_vol = 0.0
    latest_forecast_tick_vol = 0.0

    for index, row in enumerate(history):
        point = row["point"]
        micro = dict(point.get("microstructure", {}) or {})
        realized_tick_vol = max(1e-6, _rolling_std(returns, index, vol_window))
        recent_volatility = _safe_float(micro.get("recent_volatility"), 0.0)
        liquidity_fragility = _safe_float(micro.get("liquidity_fragility"), 0.0)
        short_stress = _safe_float(micro.get("short_stress"), 0.0)
        long_stress = _safe_float(micro.get("long_stress"), 0.0)
        short_squeeze_risk = _safe_float(micro.get("short_squeeze_risk"), 0.0)
        long_squeeze_risk = _safe_float(micro.get("long_squeeze_risk"), 0.0)
        aggressive_flow = abs(
            _safe_float(
                micro.get("aggressive_flow_imbalance"),
                _safe_float(micro.get("flow_imbalance"), 0.0),
            )
        )
        trend_pressure = abs(_safe_float(micro.get("trend_pressure"), 0.0))
        reserve_relief = _safe_float(micro.get("reserve_activation_intensity"), 0.0)
        stress_score = _clamp(
            0.34 * recent_volatility
            + 0.22 * liquidity_fragility
            + 0.18 * max(short_stress, long_stress)
            + 0.14 * max(short_squeeze_risk, long_squeeze_risk)
            + 0.08 * aggressive_flow
            + 0.08 * trend_pressure
            - 0.10 * reserve_relief,
            0.0,
            1.75,
        )
        forecast_tick_vol = max(1e-6, realized_tick_vol * (1.0 + 0.55 * stress_score))
        premium_tick_vol = max(0.0, forecast_tick_vol - realized_tick_vol)
        latest_realized_tick_vol = realized_tick_vol
        latest_forecast_tick_vol = forecast_tick_vol
        series.append(
            {
                "tick": int(row["tick"]),
                "realized_vol_pct": float(100.0 * annualization * realized_tick_vol),
                "forecast_vol_pct": float(100.0 * annualization * forecast_tick_vol),
                "premium_vol_pct": float(100.0 * annualization * premium_tick_vol),
                "signal_pct": float(100.0 * premium_tick_vol / max(realized_tick_vol, 1e-9)),
                "stress_score_pct": float(100.0 * stress_score),
                "recent_volatility_proxy_pct": float(100.0 * recent_volatility),
                "liquidity_fragility_pct": float(100.0 * liquidity_fragility),
                "reserve_relief_pct": float(100.0 * reserve_relief),
            }
        )

    proxy_curve: list[dict[str, Any]] = []
    for maturity_ticks in maturities:
        carry_forward = math.exp(-max(float(maturity_ticks) - 1.0, 0.0) / reversion_ticks)
        horizon_tick_vol = latest_realized_tick_vol + (latest_forecast_tick_vol - latest_realized_tick_vol) * carry_forward
        premium_tick_vol = max(0.0, horizon_tick_vol - latest_realized_tick_vol)
        proxy_curve.append(
            {
                "maturity_ticks": int(maturity_ticks),
                "forecast_vol_pct": float(100.0 * annualization * horizon_tick_vol),
                "anchor_vol_pct": float(100.0 * annualization * latest_realized_tick_vol),
                "premium_vol_pct": float(100.0 * annualization * premium_tick_vol),
                "carry_forward_pct": float(100.0 * carry_forward),
            }
        )

    proxy_latest = series[-1] if series else {
        "tick": int(snapshot.get("tick", 0) or 0),
        "realized_vol_pct": 0.0,
        "forecast_vol_pct": 0.0,
        "premium_vol_pct": 0.0,
        "signal_pct": 0.0,
        "stress_score_pct": 0.0,
        "recent_volatility_proxy_pct": 0.0,
        "liquidity_fragility_pct": 0.0,
        "reserve_relief_pct": 0.0,
    }

    realized_anchor = float(proxy_latest.get("realized_vol_pct", 0.0) or 0.0)
    rate = _safe_float(request.get("rate"), 0.04)
    dividend_yield = _safe_float(request.get("dividend_yield"), 0.015)
    comparison_history = _historical_options_model_forecast_pct(
        history,
        series,
        asset_id,
        comparison_model,
        summary_maturity_ticks,
        rate=rate,
        dividend_yield=dividend_yield,
    )
    for row, comparison_forecast in zip(series, comparison_history, strict=False):
        row["comparison_forecast_vol_pct"] = None if comparison_forecast is None else float(comparison_forecast)
        row["comparison_premium_vol_pct"] = (
            None
            if comparison_forecast is None
            else float(comparison_forecast - _safe_float(row.get("realized_vol_pct"), 0.0))
        )
    comparison_curve = _options_model_prv_curve(
        snapshot,
        asset_id,
        comparison_model,
        maturities,
        rate=rate,
        dividend_yield=dividend_yield,
        realized_anchor=realized_anchor,
    )

    proxy_selected_row = _nearest_maturity_row(proxy_curve, summary_maturity_ticks) or {
        "maturity_ticks": int(round(summary_maturity_ticks)),
        "forecast_vol_pct": 0.0,
        "anchor_vol_pct": realized_anchor,
        "premium_vol_pct": -realized_anchor,
        "carry_forward_pct": 0.0,
    }
    comparison_selected_row = _nearest_maturity_row(comparison_curve, summary_maturity_ticks) or {
        "maturity_ticks": int(round(summary_maturity_ticks)),
        "forecast_vol_pct": 0.0,
        "anchor_vol_pct": realized_anchor,
        "premium_vol_pct": -realized_anchor,
        "event_bump_pct": 0.0,
        "stress_premium_pct": 0.0,
        "spans_known_event": False,
        "model": comparison_model,
    }
    summary = {
        **proxy_latest,
        "selected_maturity_ticks": int(proxy_selected_row.get("maturity_ticks", round(summary_maturity_ticks)) or round(summary_maturity_ticks)),
        "forecast_vol_pct": float(proxy_selected_row.get("forecast_vol_pct", 0.0) or 0.0),
        "premium_vol_pct": float(proxy_selected_row.get("premium_vol_pct", 0.0) or 0.0),
        "signal_pct": float(
            _clamp(
                100.0 * float(proxy_selected_row.get("premium_vol_pct", 0.0) or 0.0) / max(abs(realized_anchor), 1e-9),
                -500.0,
                500.0,
            )
        ),
        "proxy_forecast_vol_pct": float(proxy_selected_row.get("forecast_vol_pct", 0.0) or 0.0),
        "proxy_premium_vol_pct": float(proxy_selected_row.get("premium_vol_pct", 0.0) or 0.0),
        "proxy_signal_pct": float(
            _clamp(
                100.0 * float(proxy_selected_row.get("premium_vol_pct", 0.0) or 0.0) / max(abs(realized_anchor), 1e-9),
                -500.0,
                500.0,
            )
        ),
        "comparison_model": comparison_model,
        "comparison_forecast_vol_pct": float(comparison_selected_row.get("forecast_vol_pct", 0.0) or 0.0),
        "comparison_premium_vol_pct": float(comparison_selected_row.get("premium_vol_pct", 0.0) or 0.0),
        "comparison_signal_pct": float(
            _clamp(
                100.0 * float(comparison_selected_row.get("premium_vol_pct", 0.0) or 0.0) / max(abs(realized_anchor), 1e-9),
                -500.0,
                500.0,
            )
        ),
        "comparison_event_bump_pct": float(comparison_selected_row.get("event_bump_pct", 0.0) or 0.0),
        "comparison_stress_premium_pct": float(comparison_selected_row.get("stress_premium_pct", 0.0) or 0.0),
        "comparison_spans_known_event": bool(comparison_selected_row.get("spans_known_event")),
    }

    return {
        "asset_id": asset_id,
        "tick": int(snapshot.get("tick", 0) or 0),
        "model": "proxy",
        "history_model": "proxy",
        "curve_model": "proxy",
        "curve_basis": "proxy_and_comparison",
        "comparison_model": comparison_model,
        "series": series,
        "curve": proxy_curve,
        "proxy_curve": proxy_curve,
        "comparison_curve": comparison_curve,
        "summary": summary,
        "request": {
            "model": "proxy",
            "comparison_model": comparison_model,
            "lookback": int(lookback),
            "vol_window": int(vol_window),
            "ticks_per_day": float(ticks_per_day),
            "maturities": [int(value) for value in maturities],
            "reversion_ticks": float(reversion_ticks),
            "summary_maturity_ticks": float(summary_maturity_ticks),
        },
    }


def _rates_payload(
    snapshot: dict[str, Any],
    asset_id: str,
    options_payload: dict[str, Any],
    short_interest_payload: dict[str, Any],
    request: dict[str, Any],
) -> dict[str, Any]:
    base_rate = _safe_float(request.get("base_rate"), 0.04)
    dividend_yield = _safe_float(request.get("dividend_yield"), 0.015)
    borrow_base_spread = _safe_float(request.get("borrow_base_spread"), 0.02)
    borrow_stress_weight = _safe_float(request.get("borrow_stress_weight"), 0.08)
    borrow_crowding_weight = _safe_float(request.get("borrow_crowding_weight"), 0.06)
    term_slope = _safe_float(request.get("term_slope"), 0.01)

    modifier_entry = dict(
        ((snapshot.get("modifier_state", {}) or {}).get("asset_modifiers_by_id", {}) or {}).get(asset_id, {})
        or {}
    )
    micro = dict(modifier_entry.get("microstructure", {}) or {})
    short_crowding = _safe_float(micro.get("short_crowding"), 0.0)
    short_stress = _safe_float(micro.get("short_stress"), 0.0)
    liquidity_fragility = _safe_float(micro.get("liquidity_fragility"), 0.0)
    short_summary = dict(short_interest_payload.get("summary", {}) or {})

    curve: list[dict[str, Any]] = []
    for maturity_row in list(options_payload.get("maturities", []) or []):
        maturity_years = _safe_float(maturity_row.get("maturity_years"), 0.0)
        maturity_ticks = _safe_float(maturity_row.get("maturity_ticks"), 0.0)
        maturity_term = math.log1p(max(maturity_years, 0.0) * 6.0)
        risk_free_rate = base_rate + term_slope * maturity_term
        dividend_rate = max(0.0, dividend_yield + 0.15 * term_slope * maturity_term)
        borrow_rate = (
            risk_free_rate
            + borrow_base_spread
            + borrow_stress_weight * (0.55 * short_stress + 0.45 * liquidity_fragility)
            + borrow_crowding_weight * short_crowding
            + 0.0006 * _safe_float(short_summary.get("days_to_cover"), 0.0)
        )
        funding_rate = risk_free_rate + 0.5 * borrow_stress_weight * (short_stress + liquidity_fragility)
        curve.append(
            {
                "maturity_years": float(maturity_years),
                "maturity_ticks": float(maturity_ticks),
                "risk_free_rate": float(risk_free_rate),
                "dividend_yield": float(dividend_rate),
                "borrow_rate": float(borrow_rate),
                "funding_rate": float(funding_rate),
                "carry_rate": float(risk_free_rate - dividend_rate),
                "short_rebate_rate": float(max(0.0, risk_free_rate - 0.45 * borrow_rate)),
            }
        )

    current = curve[min(range(len(curve)), key=lambda idx: abs(curve[idx]["maturity_ticks"] - 21.0))] if curve else {
        "risk_free_rate": float(base_rate),
        "dividend_yield": float(dividend_yield),
        "borrow_rate": float(base_rate + borrow_base_spread),
        "funding_rate": float(base_rate),
        "carry_rate": float(base_rate - dividend_yield),
        "short_rebate_rate": float(max(0.0, base_rate - 0.45 * (base_rate + borrow_base_spread))),
    }
    return {
        "asset_id": asset_id,
        "tick": int(snapshot.get("tick", 0) or 0),
        "curve": curve,
        "summary": current,
        "request": {
            "base_rate": float(base_rate),
            "dividend_yield": float(dividend_yield),
            "borrow_base_spread": float(borrow_base_spread),
            "borrow_stress_weight": float(borrow_stress_weight),
            "borrow_crowding_weight": float(borrow_crowding_weight),
            "term_slope": float(term_slope),
        },
    }


def generate_dashboard_analytics(
    simulation: Any,
    request: dict[str, Any] | None = None,
) -> dict[str, Any]:
    payload = dict(request or {})
    history_limit = max(120, _safe_int(payload.get("history_limit"), 240))
    snapshot = simulation.current_state(history_limit=history_limit)
    asset_id = _resolve_asset_id(snapshot, None if payload.get("asset_id") in (None, "") else str(payload.get("asset_id")))
    options_request = dict(payload.get("options", {}) or {})
    short_request = dict(payload.get("short_interest", {}) or {})
    prv_request = dict(payload.get("prv", {}) or {})
    rates_request = dict(payload.get("rates", {}) or {})

    if "rate" not in options_request and "base_rate" in rates_request:
        options_request["rate"] = rates_request["base_rate"]
    if "dividend_yield" not in options_request and "dividend_yield" in rates_request:
        options_request["dividend_yield"] = rates_request["dividend_yield"]
    if "ticks_per_day" not in prv_request and "ticks_per_day" in short_request:
        prv_request["ticks_per_day"] = short_request["ticks_per_day"]
    if "rate" not in prv_request and "rate" in options_request:
        prv_request["rate"] = options_request["rate"]
    if "rate" not in prv_request and "base_rate" in rates_request:
        prv_request["rate"] = rates_request["base_rate"]
    if "dividend_yield" not in prv_request and "dividend_yield" in options_request:
        prv_request["dividend_yield"] = options_request["dividend_yield"]
    if "dividend_yield" not in prv_request and "dividend_yield" in rates_request:
        prv_request["dividend_yield"] = rates_request["dividend_yield"]

    options_payload = _options_payload(snapshot, asset_id, options_request)
    short_interest_payload = _short_interest_payload(snapshot, asset_id, short_request)
    prv_payload = _prv_payload(snapshot, asset_id, prv_request)
    rates_payload = _rates_payload(snapshot, asset_id, options_payload, short_interest_payload, rates_request)

    return {
        "tick": int(snapshot.get("tick", 0) or 0),
        "asset_id": asset_id,
        "session_id": payload.get("session_id"),
        "request_key": payload.get("request_key"),
        "options": options_payload,
        "short_interest": short_interest_payload,
        "prv": prv_payload,
        "rates": rates_payload,
    }
