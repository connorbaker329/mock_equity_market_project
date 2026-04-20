from __future__ import annotations

import math

from .calibration_helpers import clamp
from .density_tools import recenter_log_means_to_forward
from .schemas import AssetOptionState, MaturityState, MixtureDistributionSpec, RiskNeutralPremiumConfig


def regime_scale(regime_id: str, config: RiskNeutralPremiumConfig) -> float:
    return float(config.regime_scales.get(str(regime_id), config.regime_scales.get("normal", 1.0)))


def build_state_premia(
    asset_state: AssetOptionState,
    maturity_state: MaturityState,
    config: RiskNeutralPremiumConfig,
) -> dict[str, float]:
    liquidity_fragility = float(asset_state.liquidity_state.get("liquidity_fragility", 0.0) or 0.0)
    downside_squeeze = float(asset_state.liquidity_state.get("long_squeeze_risk", 0.0) or 0.0)
    upside_squeeze = float(asset_state.liquidity_state.get("short_squeeze_risk", 0.0) or 0.0)
    stress_state = max(
        float(asset_state.liquidity_state.get("short_stress", 0.0) or 0.0),
        float(asset_state.liquidity_state.get("long_stress", 0.0) or 0.0),
        liquidity_fragility,
    )
    event_intensity = sum(
        float(component.intensity) * max(float(component.probability), 0.25)
        for component in maturity_state.event_variance_components
    )
    tail_downside = sum(float(component.premium) * float(component.downside_weight) for component in maturity_state.tail_risk_components)
    tail_upside = sum(float(component.premium) * float(component.upside_weight) for component in maturity_state.tail_risk_components)
    scale = regime_scale(asset_state.regime_id, config) * float(maturity_state.regime_scale)

    variance_risk_premium = scale * (
        float(config.baseline_variance_risk_premium)
        + float(config.event_premium) * event_intensity
        + float(config.liquidity_stress_premium) * stress_state
    )
    downside_tail_premium = scale * (
        float(config.downside_tail_premium) * (tail_downside + 0.35 * downside_squeeze + 0.2 * liquidity_fragility)
    )
    upside_tail_credit = scale * (
        float(config.upside_tail_credit) * (tail_upside + 0.35 * upside_squeeze)
    )
    stress_premium = scale * (
        float(config.liquidity_stress_premium) * stress_state
        + float(config.squeeze_fragility_premium) * max(downside_squeeze, upside_squeeze)
    )
    event_premium = scale * float(config.event_premium) * event_intensity
    liquidity_premium = scale * float(config.liquidity_stress_premium) * liquidity_fragility
    squeeze_premium = scale * float(config.squeeze_fragility_premium) * max(downside_squeeze, upside_squeeze)
    return {
        "variance_risk_premium": float(max(0.0, variance_risk_premium)),
        "downside_tail_premium": float(max(0.0, downside_tail_premium)),
        "upside_tail_credit": float(max(0.0, upside_tail_credit)),
        "event_premium": float(max(0.0, event_premium)),
        "liquidity_premium": float(max(0.0, liquidity_premium)),
        "squeeze_premium": float(max(0.0, squeeze_premium)),
        "stress_premium": float(max(0.0, stress_premium)),
        "regime_scale": float(scale),
    }


def apply_variance_premium(base_volatility: float, premia: dict[str, float], *, minimum_vol: float, maximum_vol: float) -> float:
    scaled = float(base_volatility) * math.sqrt(
        max(
            1e-6,
            1.0
            + float(premia.get("variance_risk_premium", 0.0) or 0.0)
            + 0.5 * float(premia.get("stress_premium", 0.0) or 0.0),
        )
    )
    return clamp(scaled, minimum_vol, maximum_vol)


def tilt_mixture_risk_neutral(
    physical_components: tuple[MixtureDistributionSpec, ...],
    *,
    asset_state: AssetOptionState,
    maturity_state: MaturityState,
    config: RiskNeutralPremiumConfig,
    minimum_vol: float,
    maximum_vol: float,
) -> tuple[tuple[MixtureDistributionSpec, ...], dict[str, float]]:
    premia = build_state_premia(asset_state, maturity_state, config)
    adjusted: list[MixtureDistributionSpec] = []
    for component in physical_components:
        net_shift = float(component.mean) + float(component.jump_mean)
        downside_exposure = max(-net_shift, 0.0) + 0.5 * float(component.jump_volatility)
        upside_exposure = max(net_shift, 0.0) + 0.25 * float(component.jump_volatility)
        event_bonus = float(premia["event_premium"]) if component.is_event_scenario else 0.0
        weight_multiplier = math.exp(
            float(premia["downside_tail_premium"]) * downside_exposure
            + event_bonus * abs(net_shift)
            - float(premia["upside_tail_credit"]) * upside_exposure
        )
        volatility_multiplier = math.sqrt(
            max(
                1e-6,
                1.0
                + float(premia["variance_risk_premium"])
                + event_bonus
                + float(premia["liquidity_premium"]) * clamp(float(component.metadata.get("fragility_bias", 1.0) or 1.0), 0.5, 1.5),
            )
        )
        adjusted.append(
            MixtureDistributionSpec(
                component_id=component.component_id,
                weight=max(1e-12, float(component.weight) * weight_multiplier),
                mean=float(component.mean)
                - 0.08 * float(premia["downside_tail_premium"]) * downside_exposure
                + 0.03 * float(premia["upside_tail_credit"]) * upside_exposure,
                volatility=clamp(float(component.volatility) * volatility_multiplier, minimum_vol, maximum_vol),
                jump_mean=float(component.jump_mean),
                jump_volatility=clamp(
                    float(component.jump_volatility)
                    * (1.0 + float(premia["stress_premium"]) + event_bonus),
                    0.0,
                    maximum_vol,
                ),
                is_event_scenario=bool(component.is_event_scenario),
                source=f"{component.source}_risk_neutral",
                metadata={
                    **dict(component.metadata),
                    "weight_multiplier": float(weight_multiplier),
                    "volatility_multiplier": float(volatility_multiplier),
                },
            )
        )

    return recenter_log_means_to_forward(adjusted), premia
