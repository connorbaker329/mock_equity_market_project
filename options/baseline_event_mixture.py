from __future__ import annotations

import math

from .calibration_helpers import clamp
from .density_tools import mixture_tail_balance
from .iv_tools import implied_volatility_from_price
from .pricing_tools import mixture_option_price
from .risk_neutral_tools import build_state_premia, tilt_mixture_risk_neutral
from .schemas import (
    AssetOptionState,
    MaturityState,
    MixtureDistributionSpec,
    OptionQuoteGrid,
    OptionSurfaceConfig,
    OptionSurfaceResult,
    SurfaceParameters,
)


def _aggregate_event_state(maturity_state: MaturityState) -> dict[str, float]:
    event_variance = sum(float(component.variance) for component in maturity_state.event_variance_components)
    event_down_bias = sum(
        max(-float(component.asymmetry), 0.0) * float(component.intensity)
        for component in maturity_state.event_variance_components
    )
    event_up_bias = sum(
        max(float(component.asymmetry), 0.0) * float(component.intensity)
        for component in maturity_state.event_variance_components
    )
    latent_uncertainty = sum(
        float(component.intensity)
        for component in maturity_state.event_variance_components
        if bool(component.metadata.get("latent", False))
    )
    return {
        "event_variance": float(event_variance),
        "event_down_bias": float(event_down_bias),
        "event_up_bias": float(event_up_bias),
        "latent_uncertainty": float(latent_uncertainty),
    }


def _build_physical_mixture(
    asset_state: AssetOptionState,
    maturity_state: MaturityState,
    config: OptionSurfaceConfig,
) -> tuple[MixtureDistributionSpec, ...]:
    mixture = config.event_mixture
    maturity = float(maturity_state.maturity_years)
    aggregate = _aggregate_event_state(maturity_state)
    event_variance = float(aggregate["event_variance"])
    event_vol = math.sqrt(max(1e-12, maturity_state.realized_vol_anchor**2 + event_variance / max(maturity, 1e-9)))
    tail_down = sum(float(component.premium) * float(component.downside_weight) for component in maturity_state.tail_risk_components)
    tail_up = sum(float(component.premium) * float(component.upside_weight) for component in maturity_state.tail_risk_components)
    drift = clamp(float(asset_state.return_mean) * maturity, -0.15, 0.15)

    components: list[MixtureDistributionSpec] = [
        MixtureDistributionSpec(
            component_id="base",
            weight=float(mixture.baseline_component_weight),
            mean=drift,
            volatility=clamp(maturity_state.realized_vol_anchor, config.minimum_vol, config.maximum_vol),
            source="physical",
            metadata={"fragility_bias": 1.0},
        )
    ]

    event_weight = clamp(
        0.06
        + 0.32 * min(1.0, math.sqrt(max(event_variance, 0.0)) * 4.0)
        + 0.08 * clamp(float(aggregate["latent_uncertainty"]), 0.0, 1.0),
        0.0,
        0.34,
    )
    if event_weight > 0.0:
        event_jump = float(mixture.event_move_scale) * math.sqrt(max(event_variance, 0.0))
        down_share = clamp(0.5 + 0.28 * float(aggregate["event_down_bias"]) - 0.14 * float(aggregate["event_up_bias"]), 0.15, 0.85)
        components.append(
            MixtureDistributionSpec(
                component_id="event_down",
                weight=event_weight * down_share,
                mean=drift - event_jump * (1.0 + 0.55 * float(aggregate["event_down_bias"])),
                volatility=clamp(event_vol, config.minimum_vol, float(mixture.maximum_component_vol)),
                jump_mean=-0.4 * event_jump,
                jump_volatility=0.35 * event_jump,
                is_event_scenario=True,
                source="physical",
                metadata={"fragility_bias": 1.15},
            )
        )
        components.append(
            MixtureDistributionSpec(
                component_id="event_up",
                weight=event_weight * (1.0 - down_share),
                mean=drift + 0.75 * event_jump * (1.0 + 0.45 * float(aggregate["event_up_bias"])),
                volatility=clamp(event_vol, config.minimum_vol, float(mixture.maximum_component_vol)),
                jump_mean=0.18 * event_jump,
                jump_volatility=0.2 * event_jump,
                is_event_scenario=True,
                source="physical",
                metadata={"fragility_bias": 0.95},
            )
        )
        if float(aggregate["latent_uncertainty"]) > 0.0:
            components.append(
                MixtureDistributionSpec(
                    component_id="event_latent",
                    weight=0.04 + 0.05 * clamp(float(aggregate["latent_uncertainty"]), 0.0, 1.0),
                    mean=drift,
                    volatility=clamp(
                        event_vol * (1.0 + float(mixture.latent_uncertainty_scale) * float(aggregate["latent_uncertainty"])),
                        config.minimum_vol,
                        float(mixture.maximum_component_vol),
                    ),
                    is_event_scenario=True,
                    source="physical",
                    metadata={"latent": True, "fragility_bias": 1.0},
                )
            )

    tail_weight = clamp(
        float(mixture.tail_component_weight) * (1.0 + tail_down + tail_up),
        0.0,
        0.2,
    )
    tail_jump = float(mixture.tail_jump_scale) * (0.55 + tail_down + 0.8 * tail_up)
    if tail_down > 0.0:
        components.append(
            MixtureDistributionSpec(
                component_id="tail_down",
                weight=tail_weight * clamp(0.55 + 0.35 * tail_down, 0.15, 0.9),
                mean=drift - tail_jump * (1.0 + 0.4 * tail_down),
                volatility=clamp(event_vol * (1.0 + 0.25 * tail_down), config.minimum_vol, float(mixture.maximum_component_vol)),
                jump_mean=-0.6 * tail_jump,
                jump_volatility=0.45 * tail_jump,
                source="physical",
                metadata={"fragility_bias": 1.3},
            )
        )
    if tail_up > 0.0:
        components.append(
            MixtureDistributionSpec(
                component_id="tail_up",
                weight=tail_weight * clamp(0.2 + float(mixture.squeeze_upside_participation) * tail_up, 0.05, 0.55),
                mean=drift + 0.65 * tail_jump * (1.0 + 0.3 * tail_up),
                volatility=clamp(event_vol * (1.0 + 0.18 * tail_up), config.minimum_vol, float(mixture.maximum_component_vol)),
                jump_mean=0.35 * tail_jump,
                jump_volatility=0.3 * tail_jump,
                source="physical",
                metadata={"fragility_bias": 0.9},
            )
        )

    total_weight = sum(float(component.weight) for component in components)
    if total_weight < 1.0:
        components[0] = MixtureDistributionSpec(
            component_id=components[0].component_id,
            weight=float(components[0].weight) + (1.0 - total_weight),
            mean=float(components[0].mean),
            volatility=float(components[0].volatility),
            jump_mean=float(components[0].jump_mean),
            jump_volatility=float(components[0].jump_volatility),
            is_event_scenario=bool(components[0].is_event_scenario),
            source=str(components[0].source),
            metadata=dict(components[0].metadata),
        )

    components.sort(key=lambda item: float(item.weight), reverse=True)
    limited = components[: max(1, int(mixture.mixture_component_limit))]
    return tuple(
        component
        for component in limited
        if float(component.weight) >= float(mixture.minimum_component_weight) or component.component_id == "base"
    )


def generate_event_mixture_surface(
    asset_state: AssetOptionState,
    maturity_states: tuple[MaturityState, ...],
    strikes: tuple[float, ...],
    config: OptionSurfaceConfig,
) -> OptionSurfaceResult:
    parameters_by_maturity: dict[float, SurfaceParameters] = {}
    decomposition_by_maturity: dict[float, dict[str, float]] = {}
    mixture_specs_by_maturity: dict[float, tuple[MixtureDistributionSpec, ...]] = {}
    call_prices: dict[float, tuple[float, ...]] = {}
    put_prices: dict[float, tuple[float, ...]] = {}
    call_ivs: dict[float, tuple[float, ...]] = {}
    put_ivs: dict[float, tuple[float, ...]] = {}
    forwards: dict[float, float] = {}

    for maturity_state in maturity_states:
        maturity = float(maturity_state.maturity_years)
        physical_components = _build_physical_mixture(asset_state, maturity_state, config)
        risk_neutral_components, premia = tilt_mixture_risk_neutral(
            physical_components,
            asset_state=asset_state,
            maturity_state=maturity_state,
            config=config.risk_neutral,
            minimum_vol=float(config.minimum_vol),
            maximum_vol=float(config.maximum_vol),
        )
        mixture_specs_by_maturity[maturity] = risk_neutral_components
        forwards[maturity] = maturity_state.forward

        maturity_call_prices: list[float] = []
        maturity_put_prices: list[float] = []
        maturity_call_ivs: list[float] = []
        maturity_put_ivs: list[float] = []
        for strike in strikes:
            call_price = mixture_option_price(
                spot=asset_state.spot,
                strike=strike,
                maturity=maturity,
                components=risk_neutral_components,
                rate=asset_state.rate,
                dividend_yield=asset_state.dividend_yield,
                option_type="call",
            )
            put_price = mixture_option_price(
                spot=asset_state.spot,
                strike=strike,
                maturity=maturity,
                components=risk_neutral_components,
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

        aggregate = _aggregate_event_state(maturity_state)
        tail_balance = mixture_tail_balance(risk_neutral_components)
        atm_index = min(range(len(strikes)), key=lambda idx: abs(float(strikes[idx]) - float(forwards[maturity])))
        atm_vol = 0.5 * (
            float(maturity_call_ivs[atm_index]) + float(maturity_put_ivs[atm_index])
        )
        parameters_by_maturity[maturity] = SurfaceParameters(
            atm_vol=atm_vol,
            downside_skew=float(premia["downside_tail_premium"]) + float(aggregate["event_down_bias"]),
            upside_skew=float(premia["upside_tail_credit"]) + 0.5 * float(aggregate["event_up_bias"]),
            curvature=tail_balance["event_weight"] + abs(tail_balance["downside_shift"] - tail_balance["upside_shift"]),
            event_bump=math.sqrt(max(float(aggregate["event_variance"]), 0.0) / max(maturity, 1e-9)),
            stress_premium=float(premia["stress_premium"]),
            term_slope=0.0,
            tail_intensity=tail_balance["downside_shift"] + tail_balance["upside_shift"],
            metadata={"spans_known_event": bool(maturity_state.spans_known_event)},
        )
        decomposition_by_maturity[maturity] = {
            "base_vol": float(maturity_state.realized_vol_anchor),
            "event_premium": float(premia["event_premium"]),
            "tail_premium": float(premia["downside_tail_premium"]),
            "skew": float(tail_balance["downside_shift"] - tail_balance["upside_shift"]),
            "curvature": float(tail_balance["event_weight"]),
            "stress_premium": float(premia["stress_premium"]),
        }

    return OptionSurfaceResult(
        model_name="event_mixture",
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
            metadata={"surface_style": "event_aware_mixture"},
        ),
        decomposition_by_maturity=decomposition_by_maturity,
        mixture_specs_by_maturity=mixture_specs_by_maturity,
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
            "notes": "Physical-style mixture transformed into a risk-neutral mixture with configurable tail and stress premia.",
        },
    )
