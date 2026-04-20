from __future__ import annotations

import math

from .calibration_helpers import clamp
from .iv_tools import implied_volatility_from_price
from .pricing_tools import black_scholes_price, forward_from_spot
from .schemas import AssetOptionState, MaturityState, OptionQuoteGrid, OptionSurfaceConfig, OptionSurfaceResult, SurfaceParameters


def _flat_strike_volatility(
    *,
    forward: float,
    strike: float,
    base_atm_vol: float,
    downside_skew: float,
    upside_skew: float,
    minimum_vol: float,
    maximum_vol: float,
) -> float:
    log_moneyness = math.log(max(float(strike), 1e-12) / max(float(forward), 1e-12))
    strike_adjustment = downside_skew * max(-log_moneyness, 0.0) + upside_skew * max(log_moneyness, 0.0)
    return clamp(base_atm_vol + strike_adjustment, minimum_vol, maximum_vol)


def generate_flat_surface(
    asset_state: AssetOptionState,
    maturity_states: tuple[MaturityState, ...],
    strikes: tuple[float, ...],
    config: OptionSurfaceConfig,
) -> OptionSurfaceResult:
    parameters_by_maturity: dict[float, SurfaceParameters] = {}
    decomposition_by_maturity: dict[float, dict[str, float]] = {}
    call_prices: dict[float, tuple[float, ...]] = {}
    put_prices: dict[float, tuple[float, ...]] = {}
    call_ivs: dict[float, tuple[float, ...]] = {}
    put_ivs: dict[float, tuple[float, ...]] = {}
    forwards: dict[float, float] = {}

    flat_config = config.flat
    anchor_vol = clamp(
        float(flat_config.realized_vol_weight) * float(asset_state.realized_volatility)
        + float(flat_config.smoothed_vol_weight) * float(asset_state.smoothed_volatility),
        float(flat_config.minimum_vol),
        float(flat_config.maximum_vol),
    )
    downside_skew = abs(float(flat_config.mild_skew))
    upside_skew = 0.25 * downside_skew

    for maturity_state in maturity_states:
        maturity = float(maturity_state.maturity_years)
        term_scale = 1.0 + float(flat_config.term_slope) * math.log1p(max(maturity * config.ticks_per_year / 21.0, 0.0))
        atm_vol = clamp(anchor_vol * term_scale, float(flat_config.minimum_vol), float(flat_config.maximum_vol))
        parameters_by_maturity[maturity] = SurfaceParameters(
            atm_vol=atm_vol,
            downside_skew=downside_skew,
            upside_skew=upside_skew,
            curvature=0.0,
            event_bump=0.0,
            stress_premium=0.0,
            term_slope=float(flat_config.term_slope),
            tail_intensity=0.0,
            metadata={"spans_known_event": False},
        )
        decomposition_by_maturity[maturity] = {
            "base_vol": float(anchor_vol),
            "event_premium": 0.0,
            "tail_premium": 0.0,
            "skew": float(downside_skew),
            "curvature": 0.0,
            "stress_premium": 0.0,
        }
        forwards[maturity] = forward_from_spot(
            asset_state.spot,
            maturity,
            rate=asset_state.rate,
            dividend_yield=asset_state.dividend_yield,
        )

        maturity_call_prices: list[float] = []
        maturity_put_prices: list[float] = []
        maturity_call_ivs: list[float] = []
        maturity_put_ivs: list[float] = []
        for strike in strikes:
            volatility = _flat_strike_volatility(
                forward=forwards[maturity],
                strike=strike,
                base_atm_vol=atm_vol,
                downside_skew=downside_skew,
                upside_skew=upside_skew,
                minimum_vol=float(config.minimum_vol),
                maximum_vol=float(config.maximum_vol),
            )
            call_price = black_scholes_price(
                asset_state.spot,
                strike,
                maturity,
                volatility,
                rate=asset_state.rate,
                dividend_yield=asset_state.dividend_yield,
                option_type="call",
            )
            put_price = black_scholes_price(
                asset_state.spot,
                strike,
                maturity,
                volatility,
                rate=asset_state.rate,
                dividend_yield=asset_state.dividend_yield,
                option_type="put",
            )
            maturity_call_prices.append(call_price)
            maturity_put_prices.append(put_price)
            maturity_call_ivs.append(
                implied_volatility_from_price(
                    call_price,
                    spot=asset_state.spot,
                    strike=strike,
                    maturity=maturity,
                    rate=asset_state.rate,
                    dividend_yield=asset_state.dividend_yield,
                    option_type="call",
                )
            )
            maturity_put_ivs.append(
                implied_volatility_from_price(
                    put_price,
                    spot=asset_state.spot,
                    strike=strike,
                    maturity=maturity,
                    rate=asset_state.rate,
                    dividend_yield=asset_state.dividend_yield,
                    option_type="put",
                )
            )
        call_prices[maturity] = tuple(maturity_call_prices)
        put_prices[maturity] = tuple(maturity_put_prices)
        call_ivs[maturity] = tuple(maturity_call_ivs)
        put_ivs[maturity] = tuple(maturity_put_ivs)

    return OptionSurfaceResult(
        model_name="flat",
        asset_state=asset_state,
        maturities=maturity_states,
        parameters_by_maturity=parameters_by_maturity,
        quote_grid=OptionQuoteGrid(
            strikes=strikes,
            maturities=tuple(float(state.maturity_years) for state in maturity_states),
            call_prices=call_prices,
            put_prices=put_prices,
            call_ivs=call_ivs,
            put_ivs=put_ivs,
            forwards=forwards,
            metadata={"surface_style": "weak_null"},
        ),
        decomposition_by_maturity=decomposition_by_maturity,
        diagnostics={},
        metadata={
            "prv_dependent": False,
            "state_sources": ["spot", "history", "book_summary"],
            "notes": "Weak null benchmark using recent realized and smoothed volatility only.",
        },
    )
