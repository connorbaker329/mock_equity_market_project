from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

from .hierarchy import MarketHierarchyConfig
from .relationships import RelationshipModelConfig


@dataclass(slots=True)
class DistributionSpec:
    kind: str
    params: dict[str, Any]

    def to_dict(self) -> dict[str, Any]:
        return {"kind": self.kind, "params": dict(self.params)}

    @classmethod
    def from_dict(cls, raw: dict[str, Any] | "DistributionSpec") -> "DistributionSpec":
        if isinstance(raw, DistributionSpec):
            return raw
        return cls(kind=str(raw["kind"]), params=dict(raw.get("params", {})))


@dataclass(slots=True)
class EventModelConfig:
    random_event_probability: float = 0.015
    periodic_interval_mean: float = 80.0
    periodic_interval_std: float = 12.0
    periodic_expected_lead_mean: float = 18.0
    periodic_expected_lead_std: float = 4.0
    periodic_change_mean: float = 0.0
    periodic_change_std: float = 6.0
    random_change_mean: float = 0.0
    random_change_std: float = 2.5
    time_decay_coefficient: float = 0.12
    time_decay_exponent: float = 1.0
    squared_error_coefficient: float = 80.0
    squared_error_exponent: float = 1.0
    intercept: float = 0.0
    no_effect_window_pct: float = 0.6
    buy_probability_sensitivity: float = 0.42
    offset_low_sensitivity: float = 0.35
    offset_high_sensitivity: float = 0.8
    offset_scale_sensitivity: float = 0.8
    offset_shape_sensitivity: float = 0.55
    offset_max_sensitivity: float = 0.95
    max_active_transient_ticks: int = 240
    minimum_active_effect: float = 0.0005
    default_persistent_unwind_ticks: int = 12
    propagation_strength: float = 1.0
    propagation_distance_decay: float = 0.82
    return_feedback_strength: float = 18.0
    return_feedback_distance_decay: float = 0.78
    flow_skew_damping: float = 0.55
    return_feedback_damping: float = 0.6
    stability_volatility_floor: float = 0.003
    stability_zscore_strength: float = 0.3
    bias_reversal_damping: float = 0.45
    action_intensity_modifier_strength: float = 0.55
    quantity_modifier_strength: float = 0.18
    propagation_matrix: dict[str, Any] = field(default_factory=dict)
    return_feedback_matrix: dict[str, Any] = field(default_factory=dict)
    component_multipliers: dict[str, float] = field(default_factory=dict)
    event_types: list[dict[str, Any]] = field(default_factory=list)
    event_definitions: list[dict[str, Any]] = field(default_factory=list)

    def validate(self) -> None:
        if not 0 <= self.random_event_probability <= 1:
            raise ValueError("random_event_probability must be between 0 and 1")
        if self.periodic_interval_mean <= 0:
            raise ValueError("periodic_interval_mean must be positive")
        if self.periodic_interval_std < 0:
            raise ValueError("periodic_interval_std must be non-negative")
        if self.periodic_expected_lead_mean < 0:
            raise ValueError("periodic_expected_lead_mean must be non-negative")
        if self.periodic_expected_lead_std < 0:
            raise ValueError("periodic_expected_lead_std must be non-negative")
        if self.periodic_change_std < 0 or self.random_change_std < 0:
            raise ValueError("event change standard deviations must be non-negative")
        if self.time_decay_coefficient < 0 or self.time_decay_exponent < 0:
            raise ValueError("time decay parameters must be non-negative")
        if self.squared_error_coefficient < 0 or self.squared_error_exponent < 0:
            raise ValueError("squared error parameters must be non-negative")
        if self.no_effect_window_pct < 0:
            raise ValueError("no_effect_window_pct must be non-negative")
        if self.max_active_transient_ticks < 0:
            raise ValueError("max_active_transient_ticks must be non-negative")
        if self.minimum_active_effect < 0:
            raise ValueError("minimum_active_effect must be non-negative")
        if self.default_persistent_unwind_ticks < 0:
            raise ValueError("default_persistent_unwind_ticks must be non-negative")
        if self.propagation_strength < 0:
            raise ValueError("propagation_strength must be non-negative")
        if self.propagation_distance_decay < 0:
            raise ValueError("propagation_distance_decay must be non-negative")
        if self.return_feedback_distance_decay < 0:
            raise ValueError("return_feedback_distance_decay must be non-negative")
        if self.flow_skew_damping < 0:
            raise ValueError("flow_skew_damping must be non-negative")
        if self.return_feedback_damping < 0:
            raise ValueError("return_feedback_damping must be non-negative")
        if self.stability_volatility_floor < 0:
            raise ValueError("stability_volatility_floor must be non-negative")
        if self.stability_zscore_strength < 0:
            raise ValueError("stability_zscore_strength must be non-negative")
        if self.bias_reversal_damping < 0:
            raise ValueError("bias_reversal_damping must be non-negative")
        if self.action_intensity_modifier_strength < 0:
            raise ValueError("action_intensity_modifier_strength must be non-negative")
        if self.quantity_modifier_strength < 0:
            raise ValueError("quantity_modifier_strength must be non-negative")
        if not isinstance(self.propagation_matrix, dict):
            raise ValueError("propagation_matrix must be a dict")
        if not isinstance(self.return_feedback_matrix, dict):
            raise ValueError("return_feedback_matrix must be a dict")
        if not isinstance(self.component_multipliers, dict):
            raise ValueError("component_multipliers must be a dict")
        if not isinstance(self.event_types, list):
            raise ValueError("event_types must be a list")
        if not isinstance(self.event_definitions, list):
            raise ValueError("event_definitions must be a list")
        for field_name in (
            "buy_probability_sensitivity",
            "offset_low_sensitivity",
            "offset_high_sensitivity",
            "offset_scale_sensitivity",
            "offset_shape_sensitivity",
            "offset_max_sensitivity",
        ):
            if getattr(self, field_name) < 0:
                raise ValueError(f"{field_name} must be non-negative")

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, raw: dict[str, Any] | "EventModelConfig") -> "EventModelConfig":
        if isinstance(raw, EventModelConfig):
            return raw
        payload = {} if raw is None else dict(raw)
        config = cls(**payload)
        config.validate()
        return config


@dataclass(slots=True)
class AdaptiveExecutionConfig:
    reference_price_mode: str = "mid_or_last"
    initial_offset_distribution: DistributionSpec = field(
        default_factory=lambda: DistributionSpec(
            kind="weibull_float",
            params={"low": 0.0025, "scale": 0.006, "shape": 1.15, "max": 0.03, "buy_probability_skew": 0.5},
        )
    )
    min_offset: float = 0.0005
    offset_decay_rate: float = 0.06
    hysteresis_ticks: float = 2.0
    hysteresis_spread_weight: float = 0.25
    hysteresis_volatility_weight: float = 0.5
    cooldown_ticks: int = 2
    freeze_distance_ticks: float = 1.5
    freeze_min_ticks: int = 0
    toward_reprice_fraction: float = 0.72
    away_reprice_fraction: float = 0.22
    toward_stage_boost: float = 0.12
    max_reprice_count: int = 12
    escalation_age_thresholds: list[int] = field(default_factory=lambda: [6, 12, 20])
    marketable_stage: int = 2
    aggressive_cross_ticks: float = 0.5
    hard_cancel_age: int = 36
    urgency_scale: float = 1.0

    def validate(self) -> None:
        if not isinstance(self.reference_price_mode, str) or not self.reference_price_mode:
            raise ValueError("adaptive reference_price_mode must be a non-empty string")
        if self.min_offset < 0:
            raise ValueError("adaptive min_offset must be non-negative")
        if self.offset_decay_rate < 0:
            raise ValueError("adaptive offset_decay_rate must be non-negative")
        for field_name in (
            "hysteresis_ticks",
            "hysteresis_spread_weight",
            "hysteresis_volatility_weight",
            "freeze_distance_ticks",
            "toward_stage_boost",
            "aggressive_cross_ticks",
            "urgency_scale",
        ):
            if getattr(self, field_name) < 0:
                raise ValueError(f"adaptive {field_name} must be non-negative")
        if self.cooldown_ticks < 0:
            raise ValueError("adaptive cooldown_ticks must be non-negative")
        if self.freeze_min_ticks < 0:
            raise ValueError("adaptive freeze_min_ticks must be non-negative")
        for field_name in ("toward_reprice_fraction", "away_reprice_fraction"):
            value = getattr(self, field_name)
            if not 0 <= value <= 1:
                raise ValueError(f"adaptive {field_name} must be between 0 and 1")
        if self.max_reprice_count < 0:
            raise ValueError("adaptive max_reprice_count must be non-negative")
        if self.marketable_stage < 0:
            raise ValueError("adaptive marketable_stage must be non-negative")
        if self.hard_cancel_age < 0:
            raise ValueError("adaptive hard_cancel_age must be non-negative")
        if not isinstance(self.escalation_age_thresholds, list):
            raise ValueError("adaptive escalation_age_thresholds must be a list")
        normalized_thresholds = [int(value) for value in self.escalation_age_thresholds]
        if any(value < 0 for value in normalized_thresholds):
            raise ValueError("adaptive escalation_age_thresholds must be non-negative")
        if normalized_thresholds != sorted(normalized_thresholds):
            raise ValueError("adaptive escalation_age_thresholds must be sorted in ascending order")
        self.escalation_age_thresholds = normalized_thresholds

    def to_dict(self) -> dict[str, Any]:
        payload = asdict(self)
        payload["initial_offset_distribution"] = self.initial_offset_distribution.to_dict()
        return payload

    @classmethod
    def from_dict(cls, raw: dict[str, Any] | "AdaptiveExecutionConfig" | None) -> "AdaptiveExecutionConfig":
        if isinstance(raw, AdaptiveExecutionConfig):
            config = raw
        else:
            payload = {} if raw is None else dict(raw)
            if "initial_offset_distribution" in payload:
                payload["initial_offset_distribution"] = DistributionSpec.from_dict(payload["initial_offset_distribution"])
            config = cls(**payload)
        config.validate()
        return config


@dataclass(slots=True)
class MicrostructureConfig:
    enabled: bool = True
    short_term_window: int = 6
    mid_term_window: int = 18
    long_term_window: int = 48
    momentum_normalization_scale: float = 0.012
    volatility_normalization_scale: float = 0.02
    flow_persistence_rate: float = 0.22
    crowding_build_rate: float = 0.12
    crowding_decay_rate: float = 0.05
    crowding_flow_weight: float = 0.9
    crowding_trend_weight: float = 0.65
    stress_build_rate: float = 0.18
    stress_decay_rate: float = 0.1
    stress_momentum_weight: float = 0.9
    stress_draw_weight: float = 0.8
    stress_volatility_weight: float = 0.45
    holding_cost_scale: float = 1.35
    holding_cost_crowding_weight: float = 0.4
    holding_cost_stress_weight: float = 0.95
    holding_cost_adverse_weight: float = 0.65
    fragility_build_rate: float = 0.08
    fragility_decay_rate: float = 0.07
    fragility_crowding_weight: float = 0.38
    fragility_holding_cost_weight: float = 0.34
    fragility_flow_weight: float = 0.34
    fragility_depth_weight: float = 0.42
    fragility_volatility_weight: float = 0.28
    stabilization_band: float = 0.18
    volatility_contraction_weight: float = 0.45
    trend_exhaustion_weight: float = 0.35
    reversal_response_weight: float = 0.85
    visible_depth_levels: int = 3
    reserve_depth_min: float = 12.0
    reserve_base_depth: float = 58.0
    reserve_depth_max: float = 140.0
    reserve_fragile_depth_thinning: float = 38.0
    reserve_recovery_depth_bonus: float = 26.0
    reserve_min_distance_ticks: float = 0.75
    reserve_base_distance_ticks: float = 5.5
    reserve_fragile_distance_widening_ticks: float = 5.5
    reserve_recovery_closeness_ticks: float = 4.0
    reserve_depth_adjustment_rate: float = 0.16
    reserve_distance_adjustment_rate: float = 0.18
    reserve_base_replenishment_rate: float = 0.14
    reserve_reversal_replenishment_bonus: float = 0.12
    reserve_activation_fragility_threshold: float = 0.44
    reserve_activation_flow_threshold: float = 0.38
    reserve_activation_depth_threshold: float = 0.36
    reserve_activation_memory: float = 0.3
    reserve_participation_rate: float = 0.9
    reserve_max_order_fraction: float = 0.8
    reserve_curve_levels: int = 2
    squeeze_threshold: float = 0.72
    squeeze_crowding_weight: float = 0.35
    squeeze_stress_weight: float = 0.4
    squeeze_momentum_weight: float = 0.32
    squeeze_flow_weight: float = 0.34
    squeeze_depth_weight: float = 0.28
    momentum_buy_shift_weight: float = 0.035
    momentum_price_offset_weight: float = 0.06
    momentum_action_scale_weight: float = 0.08
    momentum_quantity_weight: float = 0.025
    momentum_market_order_weight: float = 0.028
    crowding_buy_shift_weight: float = 0.06
    crowding_price_offset_weight: float = 0.08
    crowding_action_scale_weight: float = 0.13
    crowding_quantity_weight: float = 0.04
    crowding_market_order_weight: float = 0.045
    squeeze_buy_shift_weight: float = 0.12
    squeeze_price_offset_weight: float = 0.16
    squeeze_action_scale_weight: float = 0.22
    squeeze_quantity_weight: float = 0.08
    squeeze_market_order_weight: float = 0.12
    reserve_buy_shift_weight: float = 0.04
    reserve_price_offset_weight: float = 0.05
    reserve_action_scale_weight: float = 0.06
    reserve_quantity_weight: float = 0.025
    reserve_market_order_weight: float = 0.03
    max_buy_probability_shift: float = 0.45
    max_price_offset_bias: float = 0.9
    max_market_order_ratio_shift: float = 0.45
    min_action_scale: float = 0.05
    max_action_scale: float = 3.0
    min_quantity_scale: float = 0.25
    max_quantity_scale: float = 2.5

    def validate(self) -> None:
        for field_name in (
            "momentum_normalization_scale",
            "volatility_normalization_scale",
            "flow_persistence_rate",
            "crowding_build_rate",
            "crowding_decay_rate",
            "crowding_flow_weight",
            "crowding_trend_weight",
            "stress_build_rate",
            "stress_decay_rate",
            "stress_momentum_weight",
            "stress_draw_weight",
            "stress_volatility_weight",
            "holding_cost_scale",
            "holding_cost_crowding_weight",
            "holding_cost_stress_weight",
            "holding_cost_adverse_weight",
            "fragility_build_rate",
            "fragility_decay_rate",
            "fragility_crowding_weight",
            "fragility_holding_cost_weight",
            "fragility_flow_weight",
            "fragility_depth_weight",
            "fragility_volatility_weight",
            "stabilization_band",
            "volatility_contraction_weight",
            "trend_exhaustion_weight",
            "reversal_response_weight",
            "reserve_depth_min",
            "reserve_base_depth",
            "reserve_depth_max",
            "reserve_fragile_depth_thinning",
            "reserve_recovery_depth_bonus",
            "reserve_min_distance_ticks",
            "reserve_base_distance_ticks",
            "reserve_fragile_distance_widening_ticks",
            "reserve_recovery_closeness_ticks",
            "reserve_depth_adjustment_rate",
            "reserve_distance_adjustment_rate",
            "reserve_base_replenishment_rate",
            "reserve_reversal_replenishment_bonus",
            "reserve_activation_fragility_threshold",
            "reserve_activation_flow_threshold",
            "reserve_activation_depth_threshold",
            "reserve_activation_memory",
            "reserve_participation_rate",
            "reserve_max_order_fraction",
            "squeeze_threshold",
            "squeeze_crowding_weight",
            "squeeze_stress_weight",
            "squeeze_momentum_weight",
            "squeeze_flow_weight",
            "squeeze_depth_weight",
            "momentum_buy_shift_weight",
            "momentum_price_offset_weight",
            "momentum_action_scale_weight",
            "momentum_quantity_weight",
            "momentum_market_order_weight",
            "crowding_buy_shift_weight",
            "crowding_price_offset_weight",
            "crowding_action_scale_weight",
            "crowding_quantity_weight",
            "crowding_market_order_weight",
            "squeeze_buy_shift_weight",
            "squeeze_price_offset_weight",
            "squeeze_action_scale_weight",
            "squeeze_quantity_weight",
            "squeeze_market_order_weight",
            "reserve_buy_shift_weight",
            "reserve_price_offset_weight",
            "reserve_action_scale_weight",
            "reserve_quantity_weight",
            "reserve_market_order_weight",
            "max_buy_probability_shift",
            "max_price_offset_bias",
            "max_market_order_ratio_shift",
            "min_action_scale",
            "max_action_scale",
            "min_quantity_scale",
            "max_quantity_scale",
        ):
            if getattr(self, field_name) < 0:
                raise ValueError(f"microstructure {field_name} must be non-negative")
        for field_name in ("short_term_window", "mid_term_window", "long_term_window", "visible_depth_levels", "reserve_curve_levels"):
            if getattr(self, field_name) <= 0:
                raise ValueError(f"microstructure {field_name} must be positive")
        if not (self.short_term_window <= self.mid_term_window <= self.long_term_window):
            raise ValueError("microstructure momentum windows must be non-decreasing")
        if self.reserve_depth_max < self.reserve_depth_min:
            raise ValueError("microstructure reserve_depth_max must be >= reserve_depth_min")
        if self.max_action_scale < self.min_action_scale:
            raise ValueError("microstructure max_action_scale must be >= min_action_scale")
        if self.max_quantity_scale < self.min_quantity_scale:
            raise ValueError("microstructure max_quantity_scale must be >= min_quantity_scale")

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, raw: dict[str, Any] | "MicrostructureConfig" | None) -> "MicrostructureConfig":
        if isinstance(raw, MicrostructureConfig):
            config = raw
        else:
            payload = {} if raw is None else dict(raw)
            config = cls(**payload)
        config.validate()
        return config


@dataclass(slots=True)
class MarketConfig:
    starting_price: float = 100.0
    n_ticks: int = 0
    rng_seed: int = 7
    participant_slots: int = 80
    action_probability: float = 0.18
    buy_probability: float = 0.5
    market_order_ratio: float = 0.65
    adaptive_order_ratio: float = 0.0
    cancellation_probability: float = 0.08
    price_floor: float = 1.0
    min_tick: float = 0.05
    allow_unbounded_cash: bool = True
    allow_shorting: bool = True
    bootstrap_book_levels: int = 0
    bootstrap_level_size: int = 120
    bootstrap_price_step: float = 0.25
    history_tail_length: int = 40
    rolling_window: int = 20
    performance_tracking_enabled: bool = False
    performance_history_length: int = 240
    order_size_distribution: DistributionSpec = field(
        default_factory=lambda: DistributionSpec(
            kind="uniform_int",
            params={"low": 1, "high": 25},
        )
    )
    limit_offset_distribution: DistributionSpec = field(
        default_factory=lambda: DistributionSpec(
            kind="weibull_float",
            params={"low": 0.05, "scale": 0.55, "shape": 1.2, "max": 3.0, "buy_probability_skew": 1.25},
        )
    )
    cooldown_distribution: DistributionSpec = field(
        default_factory=lambda: DistributionSpec(
            kind="uniform_int",
            params={"low": 0, "high": 3},
        )
    )
    adaptive_execution: AdaptiveExecutionConfig = field(default_factory=AdaptiveExecutionConfig)
    event_model: EventModelConfig = field(default_factory=EventModelConfig)
    microstructure: MicrostructureConfig = field(default_factory=MicrostructureConfig)
    hierarchy: MarketHierarchyConfig = field(default_factory=MarketHierarchyConfig.default_single_asset)
    relationships: RelationshipModelConfig = field(default_factory=RelationshipModelConfig)

    def validate(self) -> None:
        if self.starting_price <= 0:
            raise ValueError("starting_price must be positive")
        if self.n_ticks < 0:
            raise ValueError("n_ticks must be non-negative")
        if not 0 <= self.action_probability <= 1:
            raise ValueError("action_probability must be between 0 and 1")
        if not 0 <= self.buy_probability <= 1:
            raise ValueError("buy_probability must be between 0 and 1")
        if not 0 <= self.market_order_ratio <= 1:
            raise ValueError("market_order_ratio must be between 0 and 1")
        if not 0 <= self.adaptive_order_ratio <= 1:
            raise ValueError("adaptive_order_ratio must be between 0 and 1")
        if self.market_order_ratio + self.adaptive_order_ratio > 1:
            raise ValueError("market_order_ratio + adaptive_order_ratio must be less than or equal to 1")
        if not 0 <= self.cancellation_probability <= 1:
            raise ValueError("cancellation_probability must be between 0 and 1")
        if self.price_floor <= 0:
            raise ValueError("price_floor must be positive")
        if self.min_tick <= 0:
            raise ValueError("min_tick must be positive")
        if self.bootstrap_book_levels < 0 or self.bootstrap_level_size < 0:
            raise ValueError("bootstrap book parameters must be non-negative")
        if self.participant_slots <= 0:
            raise ValueError("participant_slots must be positive")
        if self.performance_history_length <= 0:
            raise ValueError("performance_history_length must be positive")
        self.adaptive_execution.validate()
        self.event_model.validate()
        self.microstructure.validate()
        self.relationships.validate()
        # The legacy flat starting_price still owns the active traded asset's initial value.
        self.hierarchy.synchronize_primary_asset(self.starting_price)
        self.hierarchy.validate()

    def to_dict(self) -> dict[str, Any]:
        payload = asdict(self)
        payload["order_size_distribution"] = self.order_size_distribution.to_dict()
        payload["limit_offset_distribution"] = self.limit_offset_distribution.to_dict()
        payload["cooldown_distribution"] = self.cooldown_distribution.to_dict()
        payload["adaptive_execution"] = self.adaptive_execution.to_dict()
        payload["event_model"] = self.event_model.to_dict()
        payload["microstructure"] = self.microstructure.to_dict()
        payload["hierarchy"] = self.hierarchy.to_dict()
        payload["relationships"] = self.relationships.to_dict()
        return payload

    @classmethod
    def from_dict(cls, raw: dict[str, Any] | None) -> "MarketConfig":
        if raw is None:
            config = cls()
            config.validate()
            return config

        payload = dict(raw)
        if "advanced_options" in payload and "event_model" not in payload:
            payload["event_model"] = payload.pop("advanced_options")
        for key in ("order_size_distribution", "limit_offset_distribution", "cooldown_distribution"):
            if key in payload:
                payload[key] = DistributionSpec.from_dict(payload[key])
        if "adaptive_execution" in payload:
            payload["adaptive_execution"] = AdaptiveExecutionConfig.from_dict(payload["adaptive_execution"])
        if "event_model" in payload:
            payload["event_model"] = EventModelConfig.from_dict(payload["event_model"])
        if "microstructure" in payload:
            payload["microstructure"] = MicrostructureConfig.from_dict(payload["microstructure"])
        if "relationships" in payload:
            payload["relationships"] = RelationshipModelConfig.from_dict(payload["relationships"])
        if "hierarchy" in payload:
            hierarchy = MarketHierarchyConfig.from_dict(payload.get("hierarchy"))
        else:
            default_starting_price = float(cls.__dataclass_fields__["starting_price"].default)
            hierarchy = MarketHierarchyConfig.default_single_asset(
                starting_price=float(payload.get("starting_price", default_starting_price)),
            )
        if "starting_price" not in payload:
            primary_node = hierarchy.node_by_id().get(hierarchy.primary_asset_id)
            if primary_node is not None and primary_node.initial_value is not None:
                payload["starting_price"] = primary_node.initial_value
        payload["hierarchy"] = hierarchy
        if "relationships" not in payload:
            payload["relationships"] = RelationshipModelConfig()
        config = cls(**payload)
        config.validate()
        return config
