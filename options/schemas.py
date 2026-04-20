from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass(slots=True)
class EventVarianceComponent:
    component_id: str
    source_node_id: str | None
    event_type_id: str | None
    intensity: float
    variance: float
    probability: float = 0.0
    asymmetry: float = 0.0
    persistence: float = 0.0
    horizon_years: float = 0.0
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class TailRiskComponent:
    component_id: str
    source: str
    premium: float
    downside_weight: float = 0.0
    upside_weight: float = 0.0
    fragility_scale: float = 0.0
    jump_scale: float = 0.0
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class SurfaceParameters:
    atm_vol: float
    downside_skew: float
    upside_skew: float
    curvature: float
    event_bump: float = 0.0
    stress_premium: float = 0.0
    term_slope: float = 0.0
    tail_intensity: float = 0.0
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class MixtureDistributionSpec:
    component_id: str
    weight: float
    mean: float
    volatility: float
    jump_mean: float = 0.0
    jump_volatility: float = 0.0
    is_event_scenario: bool = False
    source: str = "baseline"
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class MaturityState:
    maturity_years: float
    maturity_ticks: float
    maturity_label: str
    forward: float
    discount_factor: float
    realized_vol_anchor: float
    spans_known_event: bool = False
    event_variance_components: tuple[EventVarianceComponent, ...] = ()
    tail_risk_components: tuple[TailRiskComponent, ...] = ()
    regime_scale: float = 1.0
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class AssetOptionState:
    asset_id: str
    symbol: str
    spot: float
    tick: int
    rate: float
    dividend_yield: float
    realized_volatility: float
    smoothed_volatility: float
    volatility_state: float
    regime_id: str
    recent_returns: tuple[float, ...] = ()
    return_mean: float = 0.0
    return_skew: float = 0.0
    return_kurtosis: float = 0.0
    trend_metrics: dict[str, float] = field(default_factory=dict)
    liquidity_state: dict[str, float] = field(default_factory=dict)
    book_summary: dict[str, float] = field(default_factory=dict)
    event_state: dict[str, Any] = field(default_factory=dict)
    hierarchy_state: dict[str, Any] = field(default_factory=dict)
    modifier_state: dict[str, Any] = field(default_factory=dict)
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class OptionQuoteGrid:
    strikes: tuple[float, ...]
    maturities: tuple[float, ...]
    call_prices: dict[float, tuple[float, ...]]
    put_prices: dict[float, tuple[float, ...]]
    call_ivs: dict[float, tuple[float, ...]]
    put_ivs: dict[float, tuple[float, ...]]
    forwards: dict[float, float]
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class OptionSurfaceResult:
    model_name: str
    asset_state: AssetOptionState
    maturities: tuple[MaturityState, ...]
    parameters_by_maturity: dict[float, SurfaceParameters]
    quote_grid: OptionQuoteGrid
    decomposition_by_maturity: dict[float, dict[str, float]]
    mixture_specs_by_maturity: dict[float, tuple[MixtureDistributionSpec, ...]] = field(default_factory=dict)
    diagnostics: dict[str, Any] = field(default_factory=dict)
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(slots=True)
class RiskNeutralPremiumConfig:
    baseline_variance_risk_premium: float = 0.12
    downside_tail_premium: float = 0.22
    upside_tail_credit: float = 0.05
    event_premium: float = 0.16
    liquidity_stress_premium: float = 0.1
    squeeze_fragility_premium: float = 0.08
    regime_scales: dict[str, float] = field(
        default_factory=lambda: {
            "normal": 1.0,
            "stress": 1.25,
            "dispersion": 0.9,
        }
    )


@dataclass(slots=True)
class FlatSurfaceConfig:
    realized_vol_weight: float = 0.75
    smoothed_vol_weight: float = 0.25
    term_slope: float = 0.06
    mild_skew: float = -0.04
    minimum_vol: float = 0.08
    maximum_vol: float = 2.5


@dataclass(slots=True)
class EventMixtureConfig:
    mixture_component_limit: int = 7
    event_variance_scale: float = 1.75
    latent_uncertainty_scale: float = 0.55
    event_move_scale: float = 0.7
    persistent_event_broadening: float = 0.45
    minimum_component_weight: float = 0.015
    baseline_component_weight: float = 0.7
    tail_component_weight: float = 0.08
    tail_jump_scale: float = 0.22
    squeeze_upside_participation: float = 0.45
    maximum_component_vol: float = 3.5


@dataclass(slots=True)
class ParametricSurfaceConfig:
    base_downside_skew: float = 0.4
    base_upside_skew: float = 0.08
    base_curvature: float = 0.18
    term_slope: float = 0.04
    event_bump_scale: float = 0.45
    stress_skew_weight: float = 0.35
    fragility_skew_weight: float = 0.3
    upside_squeeze_weight: float = 0.2
    curvature_event_weight: float = 0.32
    curvature_tail_weight: float = 0.3
    maximum_abs_skew: float = 1.6
    maximum_curvature: float = 2.4


@dataclass(slots=True)
class OptionSurfaceConfig:
    rate: float = 0.0
    dividend_yield: float = 0.0
    ticks_per_year: float = 252.0
    history_lookback: int = 80
    realized_vol_window: int = 20
    default_maturity_ticks: tuple[int, ...] = (5, 10, 21, 42, 63, 126)
    default_strike_multipliers: tuple[float, ...] = (0.7, 0.8, 0.9, 0.95, 1.0, 1.05, 1.1, 1.2, 1.3)
    minimum_vol: float = 0.06
    maximum_vol: float = 3.5
    flat: FlatSurfaceConfig = field(default_factory=FlatSurfaceConfig)
    event_mixture: EventMixtureConfig = field(default_factory=EventMixtureConfig)
    parametric: ParametricSurfaceConfig = field(default_factory=ParametricSurfaceConfig)
    risk_neutral: RiskNeutralPremiumConfig = field(default_factory=RiskNeutralPremiumConfig)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, raw: dict[str, Any] | "OptionSurfaceConfig" | None) -> "OptionSurfaceConfig":
        if isinstance(raw, cls):
            return raw
        payload = {} if raw is None else dict(raw)
        if "flat" in payload:
            payload["flat"] = FlatSurfaceConfig(**dict(payload["flat"]))
        if "event_mixture" in payload:
            payload["event_mixture"] = EventMixtureConfig(**dict(payload["event_mixture"]))
        if "parametric" in payload:
            payload["parametric"] = ParametricSurfaceConfig(**dict(payload["parametric"]))
        if "risk_neutral" in payload:
            payload["risk_neutral"] = RiskNeutralPremiumConfig(**dict(payload["risk_neutral"]))
        config = cls(**payload)
        config.default_maturity_ticks = tuple(int(value) for value in config.default_maturity_ticks)
        config.default_strike_multipliers = tuple(float(value) for value in config.default_strike_multipliers)
        return config
