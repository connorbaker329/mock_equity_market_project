from __future__ import annotations

import pytest

from market_model import MarketSimulation
from market_model.dashboard_analytics import _prv_payload, _short_interest_payload, generate_dashboard_analytics


def test_generate_dashboard_analytics_returns_options_short_interest_and_rates():
    sim = MarketSimulation({"rng_seed": 19, "n_ticks": 0})
    for _ in range(18):
        sim.world_step()

    analytics = generate_dashboard_analytics(
        sim,
        {
            "request_key": "test-key",
            "asset_id": "asset.mock",
            "options": {
                "model": "event_mixture",
                "maturities": [5, 21, 63],
                "strikes": [0.9, 1.0, 1.1],
                "rate": 0.03,
                "dividend_yield": 0.01,
            },
            "short_interest": {
                "lookback": 60,
                "base_pct": 7.5,
                "max_pct": 45.0,
                "float_shares": 750_000,
                "ticks_per_day": 18,
            },
            "rates": {
                "base_rate": 0.03,
                "dividend_yield": 0.01,
                "borrow_base_spread": 0.025,
                "borrow_stress_weight": 0.07,
                "borrow_crowding_weight": 0.05,
                "term_slope": 0.012,
            },
        },
    )

    assert analytics["request_key"] == "test-key"
    assert analytics["asset_id"] == "asset.mock"
    assert analytics["options"]["model"] == "event_mixture"
    assert len(analytics["options"]["maturities"]) == 3
    assert len(analytics["options"]["smile_curves"]) == 3
    assert len(analytics["short_interest"]["series"]) > 0
    assert analytics["short_interest"]["summary"]["short_interest_pct"] >= 0.0
    assert len(analytics["prv"]["series"]) > 0
    assert analytics["prv"]["summary"]["forecast_vol_pct"] >= analytics["prv"]["summary"]["realized_vol_pct"]
    assert len(analytics["rates"]["curve"]) == 3
    assert analytics["rates"]["summary"]["borrow_rate"] >= analytics["rates"]["summary"]["risk_free_rate"]


def test_generate_dashboard_analytics_uses_rate_inputs_for_options_when_not_explicitly_set():
    sim = MarketSimulation({"rng_seed": 23, "n_ticks": 0})
    for _ in range(10):
        sim.world_step()

    analytics = generate_dashboard_analytics(
        sim,
        {
            "asset_id": "asset.mock",
            "options": {
                "model": "flat",
                "maturities": [21],
                "strikes": [1.0],
            },
            "rates": {
                "base_rate": 0.055,
                "dividend_yield": 0.02,
            },
        },
    )

    assert analytics["options"]["request"]["rate"] == 0.055
    assert analytics["options"]["request"]["dividend_yield"] == 0.02


def test_generate_dashboard_analytics_supports_prv_proxy_plus_independent_comparison_curve():
    sim = MarketSimulation({"rng_seed": 29, "n_ticks": 0})
    for _ in range(12):
        sim.world_step()

    analytics = generate_dashboard_analytics(
        sim,
        {
            "asset_id": "asset.mock",
            "options": {
                "model": "flat",
                "maturities": [21],
                "strikes": [1.0],
            },
            "prv": {
                "comparison_model": "event_mixture",
                "maturities": [5, 21, 63],
                "lookback": 40,
                "vol_window": 20,
            },
            "rates": {
                "base_rate": 0.045,
                "dividend_yield": 0.012,
            },
        },
    )

    assert analytics["options"]["model"] == "flat"
    assert analytics["prv"]["model"] == "proxy"
    assert analytics["prv"]["history_model"] == "proxy"
    assert analytics["prv"]["comparison_model"] == "event_mixture"
    assert [row["maturity_ticks"] for row in analytics["prv"]["proxy_curve"]] == [5, 21, 63]
    assert [row["maturity_ticks"] for row in analytics["prv"]["comparison_curve"]] == [5, 21, 63]
    assert analytics["prv"]["summary"]["selected_maturity_ticks"] == 21
    assert analytics["prv"]["summary"]["comparison_forecast_vol_pct"] > 0.0
    assert analytics["prv"]["series"][-1]["comparison_forecast_vol_pct"] > 0.0


def test_short_interest_days_to_cover_uses_recent_average_volume():
    snapshot = {
        "tick": 3,
        "history": [
            {"tick": 1, "node_series": {"asset.mock": {"volume": 10, "microstructure": {}}}},
            {"tick": 2, "node_series": {"asset.mock": {"volume": 20, "microstructure": {}}}},
            {"tick": 3, "node_series": {"asset.mock": {"volume": 40, "microstructure": {}}}},
        ],
    }

    payload = _short_interest_payload(
        snapshot,
        "asset.mock",
        {
            "lookback": 20,
            "volume_lookback": 3,
            "base_pct": 10.0,
            "max_pct": 50.0,
            "float_shares": 1_000.0,
            "ticks_per_day": 1.0,
        },
    )

    assert payload["summary"]["average_tick_volume"] == pytest.approx((10.0 + 20.0 + 40.0) / 3.0)
    assert payload["summary"]["average_daily_volume"] == pytest.approx((10.0 + 20.0 + 40.0) / 3.0)
    assert payload["summary"]["days_to_cover"] == pytest.approx(100.0 / ((10.0 + 20.0 + 40.0) / 3.0))


def test_prv_payload_exposes_series_and_curve():
    snapshot = {
        "tick": 4,
        "history": [
            {
                "tick": 1,
                "node_series": {
                    "asset.mock": {
                        "current_return": 0.006,
                        "microstructure": {
                            "recent_volatility": 0.45,
                            "liquidity_fragility": 0.3,
                            "short_stress": 0.2,
                            "long_stress": 0.15,
                            "short_squeeze_risk": 0.18,
                            "long_squeeze_risk": 0.1,
                            "flow_imbalance": 0.05,
                            "reserve_activation_intensity": 0.02,
                        },
                    }
                },
            },
            {
                "tick": 2,
                "node_series": {
                    "asset.mock": {
                        "current_return": -0.011,
                        "microstructure": {
                            "recent_volatility": 0.65,
                            "liquidity_fragility": 0.5,
                            "short_stress": 0.42,
                            "long_stress": 0.25,
                            "short_squeeze_risk": 0.32,
                            "long_squeeze_risk": 0.14,
                            "flow_imbalance": -0.12,
                            "reserve_activation_intensity": 0.04,
                        },
                    }
                },
            },
            {
                "tick": 3,
                "node_series": {
                    "asset.mock": {
                        "current_return": 0.014,
                        "microstructure": {
                            "recent_volatility": 0.82,
                            "liquidity_fragility": 0.72,
                            "short_stress": 0.58,
                            "long_stress": 0.31,
                            "short_squeeze_risk": 0.46,
                            "long_squeeze_risk": 0.22,
                            "aggressive_flow_imbalance": 0.24,
                            "trend_pressure": 0.18,
                            "reserve_activation_intensity": 0.08,
                        },
                    }
                },
            },
            {
                "tick": 4,
                "node_series": {
                    "asset.mock": {
                        "current_return": -0.009,
                        "microstructure": {
                            "recent_volatility": 0.76,
                            "liquidity_fragility": 0.68,
                            "short_stress": 0.52,
                            "long_stress": 0.29,
                            "short_squeeze_risk": 0.4,
                            "long_squeeze_risk": 0.2,
                            "aggressive_flow_imbalance": -0.19,
                            "trend_pressure": 0.16,
                            "reserve_activation_intensity": 0.06,
                        },
                    }
                },
            },
        ],
    }

    payload = _prv_payload(
        snapshot,
        "asset.mock",
        {
            "lookback": 20,
            "vol_window": 4,
            "ticks_per_day": 10,
            "maturities": [5, 21, 63],
            "reversion_ticks": 24,
        },
    )

    assert len(payload["series"]) == 4
    assert [row["maturity_ticks"] for row in payload["curve"]] == [5, 21, 63]
    assert payload["summary"]["forecast_vol_pct"] >= payload["summary"]["realized_vol_pct"]
    assert payload["curve"][0]["forecast_vol_pct"] >= payload["curve"][-1]["forecast_vol_pct"]
    assert payload["curve"][0]["premium_vol_pct"] >= payload["curve"][-1]["premium_vol_pct"]
