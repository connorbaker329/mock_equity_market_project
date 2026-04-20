from __future__ import annotations

import math

from .calibration_helpers import clamp
from .iv_tools import implied_volatility_from_price
from .pricing_tools import black_scholes_price, forward_from_spot
from .risk_neutral_tools import apply_variance_premium, build_state_premia
from .schemas import AssetOptionState, MaturityState, OptionQuoteGrid, OptionSurfaceConfig, OptionSurfaceResult, SurfaceParameters


def _parametric_volatility(
    *,
    forward: float,
    strike: float,
    params: SurfaceParameters,
    minimum_vol: float,
    maximum_vol: float,
) -> float:
    log_moneyness = math.log(max(float(strike), 1e-12) / max(float(forward), 1e-12))
    volatility = (
        float(params.atm_vol)
        + float(params.downside_skew) * max(-log_moneyness, 0.0)
        + float(params.upside_skew) * max(log_moneyness, 0.0)
        + float(params.curvature) * log_moneyness * log_moneyness
    )
    return clamp(volatility, minimum_vol, maximum_vol)


def generate_parametric_surface(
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

    previous_total_variance = 0.0
    previous_skews = (0.0, 0.0, 0.0)
    parametric = config.parametric

    for maturity_state in sorted(maturity_states, key=lambda item: item.maturity_years):
        maturity = float(maturity_state.maturity_years)
        premia = build_state_premia(asset_state, maturity_state, config.risk_neutral)
        event_variance = sum(float(component.variance) for component in maturity_state.event_variance_components)
        event_down_bias = sum(
            max(-float(component.asymmetry), 0.0) * float(component.intensity)
            for component in maturity_state.event_variance_components
        )
        event_up_bias = sum(
            max(float(component.asymmetry), 0.0) * float(component.intensity)
            for component in maturity_state.event_variance_components
        )
        tail_down = sum(float(component.premium) * float(component.downside_weight) for component in maturity_state.tail_risk_components)
        tail_up = sum(float(component.premium) * float(component.upside_weight) for component in maturity_state.tail_risk_components)

        base_atm = apply_variance_premium(
            maturity_state.realized_vol_anchor,
            premia,
            minimum_vol=float(config.minimum_vol),
            maximum_vol=float(config.maximum_vol),
        )
        event_bump = float(parametric.event_bump_scale) * math.sqrt(max(event_variance, 0.0) / max(maturity, 1e-9))
        stress_premium = 0.08 * float(premia["stress_premium"])
        raw_total_variance = (base_atm + event_bump + stress_premium) ** 2 * maturity
        raw_total_variance = max(raw_total_variance, previous_total_variance * 0.985)
        atm_vol = clamp(math.sqrt(raw_total_variance / max(maturity, 1e-9)), float(config.minimum_vol), float(config.maximum_vol))

        downside_skew = clamp(
            float(parametric.base_downside_skew)
            + float(parametric.stress_skew_weight) * float(premia["stress_premium"])
            + float(parametric.fragility_skew_weight) * tail_down
            + 0.25 * event_down_bias,
            0.01,
            float(parametric.maximum_abs_skew),
        )
        upside_skew = clamp(
            float(parametric.base_upside_skew)
            + float(parametric.upside_squeeze_weight) * tail_up
            + 0.18 * event_up_bias,
            0.0,
            float(parametric.maximum_abs_skew),
        )
        curvature = clamp(
            float(parametric.base_curvature)
            + float(parametric.curvature_event_weight) * event_bump
            + float(parametric.curvature_tail_weight) * (tail_down + tail_up),
            0.0,
            float(parametric.maximum_curvature),
        )

        if previous_total_variance > 0.0:
            downside_skew = 0.75 * downside_skew + 0.25 * previous_skews[0]
            upside_skew = 0.75 * upside_skew + 0.25 * previous_skews[1]
            curvature = 0.75 * curvature + 0.25 * previous_skews[2]

        params = SurfaceParameters(
            atm_vol=atm_vol,
            downside_skew=downside_skew,
            upside_skew=upside_skew,
            curvature=curvature,
            event_bump=event_bump,
            stress_premium=stress_premium,
            term_slope=float(parametric.term_slope),
            tail_intensity=tail_down + tail_up,
            metadata={"spans_known_event": bool(maturity_state.spans_known_event)},
        )
        parameters_by_maturity[maturity] = params
        decomposition_by_maturity[maturity] = {
            "base_vol": float(base_atm),
            "event_premium": float(event_bump),
            "tail_premium": float(tail_down + tail_up),
            "skew": float(downside_skew - upside_skew),
            "curvature": float(curvature),
            "stress_premium": float(stress_premium),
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
            volatility = _parametric_volatility(
                forward=forwards[maturity],
                strike=strike,
                params=params,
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
        previous_total_variance = raw_total_variance
        previous_skews = (downside_skew, upside_skew, curvature)

    return OptionSurfaceResult(
        model_name="parametric_surface",
        asset_state=asset_state,
        maturities=tuple(sorted(maturity_states, key=lambda item: item.maturity_years)),
        parameters_by_maturity=parameters_by_maturity,
        quote_grid=OptionQuoteGrid(
            strikes=strikes,
            maturities=tuple(float(state.maturity_years) for state in sorted(maturity_states, key=lambda item: item.maturity_years)),
            call_prices=call_prices,
            put_prices=put_prices,
            call_ivs=call_ivs,
            put_ivs=put_ivs,
            forwards=forwards,
            metadata={"surface_style": "state_dependent_parametric"},
        ),
        decomposition_by_maturity=decomposition_by_maturity,
        diagnostics={},
        metadata={
            "prv_dependent": False,
            "state_sources": [
                "spot",
                "history",
                "event_state",
                "modifier_state",
                "book_summary",
                "microstructure",
                "relationship_regime",
            ],
            "notes": "Reduced-form quoted surface driven by observable simulator state and generic risk premia.",
        },
    )
