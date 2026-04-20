from __future__ import annotations

from copy import deepcopy

import pytest

from market_model import MarketSimulation
from options import generate_option_surfaces
from options.iv_tools import implied_volatility_from_price
from options.pricing_tools import black_scholes_price


def build_snapshot() -> dict:
    sim = MarketSimulation({"rng_seed": 11, "n_ticks": 0})
    for _ in range(12):
        sim.world_step()
    return sim.current_state(history_limit=60)


def test_implied_volatility_round_trip_black_scholes():
    price = black_scholes_price(100.0, 95.0, 30.0 / 252.0, 0.32, rate=0.01, dividend_yield=0.0, option_type="call")
    implied = implied_volatility_from_price(
        price,
        spot=100.0,
        strike=95.0,
        maturity=30.0 / 252.0,
        rate=0.01,
        dividend_yield=0.0,
        option_type="call",
    )
    assert implied == pytest.approx(0.32, rel=1e-5)


def test_generate_option_surfaces_returns_requested_models_and_grids():
    sim = MarketSimulation({"rng_seed": 13, "n_ticks": 0})
    for _ in range(10):
        sim.world_step()

    surfaces = sim.generate_option_surfaces(
        maturities=(5, 21),
        strikes=(0.9, 1.0, 1.1),
        models=("event_mixture", "parametric_surface", "flat"),
    )

    assert "asset.mock" in surfaces
    assert set(surfaces["asset.mock"]) == {"event_mixture", "parametric_surface", "flat"}
    for result in surfaces["asset.mock"].values():
        assert result.metadata["prv_dependent"] is False
        spot = float(result.asset_state.spot)
        assert tuple(result.quote_grid.strikes) == pytest.approx((0.9 * spot, 1.0 * spot, 1.1 * spot))
        assert len(result.quote_grid.call_prices[5.0 / 252.0]) == 3
        assert len(result.quote_grid.put_ivs[21.0 / 252.0]) == 3
        assert "atm_term_structure" in result.diagnostics


def test_surface_generation_is_independent_from_prv_payloads():
    snapshot = build_snapshot()
    base = generate_option_surfaces(
        snapshot,
        maturities=(5, 21),
        strikes=(0.9, 1.0, 1.1),
        models=("event_mixture", "parametric_surface"),
    )

    with_prv = deepcopy(snapshot)
    with_prv["prv"] = {"forecast": 999.0, "curve": [1.0, 2.0, 3.0]}
    with_prv["participant_state"]["prv_signal"] = -123.0
    with_prv["modifier_state"]["asset_modifiers_by_id"]["asset.mock"]["prv_signal"] = 77.0
    mutated = generate_option_surfaces(
        with_prv,
        maturities=(5, 21),
        strikes=(0.9, 1.0, 1.1),
        models=("event_mixture", "parametric_surface"),
    )

    for model_name in ("event_mixture", "parametric_surface"):
        base_result = base["asset.mock"][model_name]
        mutated_result = mutated["asset.mock"][model_name]
        for maturity in base_result.quote_grid.maturities:
            assert mutated_result.quote_grid.call_prices[maturity] == pytest.approx(base_result.quote_grid.call_prices[maturity])
            assert mutated_result.quote_grid.put_ivs[maturity] == pytest.approx(base_result.quote_grid.put_ivs[maturity])


def test_event_mixture_marks_and_prices_known_event_bumps():
    sim = MarketSimulation({"rng_seed": 7, "n_ticks": 0})
    surfaces = sim.generate_option_surfaces(
        maturities=(80, 110),
        strikes=(1.0,),
        models=("event_mixture",),
    )
    result = surfaces["asset.mock"]["event_mixture"]
    short_maturity = 80.0 / 252.0
    long_maturity = 110.0 / 252.0

    maturity_lookup = {float(state.maturity_years): state for state in result.maturities}
    assert maturity_lookup[short_maturity].spans_known_event is False
    assert maturity_lookup[long_maturity].spans_known_event is True
    assert result.parameters_by_maturity[long_maturity].event_bump > result.parameters_by_maturity[short_maturity].event_bump


def test_parametric_surface_steepens_downside_under_stress_inputs():
    snapshot = build_snapshot()
    entry = snapshot["modifier_state"]["asset_modifiers_by_id"]["asset.mock"]
    micro = entry["microstructure"]
    micro["liquidity_fragility"] = 0.92
    micro["long_squeeze_risk"] = 0.88
    micro["long_stress"] = 0.85
    micro["short_squeeze_risk"] = 0.12
    micro["short_stress"] = 0.1
    entry["regime_id"] = "stress"

    surfaces = generate_option_surfaces(
        snapshot,
        maturities=(21,),
        strikes=(0.9, 1.0, 1.1),
        models=("parametric_surface",),
    )
    result = surfaces["asset.mock"]["parametric_surface"]
    maturity = 21.0 / 252.0
    put_90 = result.quote_grid.put_ivs[maturity][0]
    atm_put = result.quote_grid.put_ivs[maturity][1]
    call_110 = result.quote_grid.call_ivs[maturity][2]

    assert put_90 > atm_put
    assert put_90 > call_110
    assert result.decomposition_by_maturity[maturity]["stress_premium"] > 0.0
