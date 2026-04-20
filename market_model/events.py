from __future__ import annotations

import math
from collections import deque
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from .config import EventModelConfig
from .hierarchy import MarketHierarchy


ALLOWED_DEFINITION_MODES = {
    "transient_probabilistic",
    "scheduled_periodic",
    "persistent_activation",
    "persistent_deactivation",
}


@dataclass(slots=True)
class EventType:
    id: str
    name: str
    default_scope: str = "asset"
    default_decay_mode: str = "time_decay"
    default_indifference_range_behavior: dict[str, Any] = field(default_factory=dict)
    default_pull_strength_behavior: dict[str, Any] = field(default_factory=dict)
    default_distance_response_behavior: dict[str, Any] = field(default_factory=dict)
    default_asymmetry_behavior: dict[str, Any] = field(default_factory=dict)
    default_sensitivity_mapping_key: str = "default"
    default_persistent_activation_behavior: dict[str, Any] = field(default_factory=dict)
    default_persistent_unwind_behavior: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, raw: dict[str, Any] | "EventType") -> "EventType":
        if isinstance(raw, EventType):
            return raw
        payload = {} if raw is None else dict(raw)
        type_id = payload.get("id", payload.get("event_type_id", payload.get("eventTypeId")))
        if not type_id:
            raise ValueError("event type id is required")
        return cls(
            id=str(type_id),
            name=str(payload.get("name") or type_id),
            default_scope=str(payload.get("default_scope", payload.get("defaultScope", "asset"))),
            default_decay_mode=str(payload.get("default_decay_mode", payload.get("defaultDecayMode", "time_decay"))),
            default_indifference_range_behavior=dict(
                payload.get("default_indifference_range_behavior", payload.get("defaultIndifferenceRangeBehavior", {}))
            ),
            default_pull_strength_behavior=dict(
                payload.get("default_pull_strength_behavior", payload.get("defaultPullStrengthBehavior", {}))
            ),
            default_distance_response_behavior=dict(
                payload.get("default_distance_response_behavior", payload.get("defaultDistanceResponseBehavior", {}))
            ),
            default_asymmetry_behavior=dict(
                payload.get("default_asymmetry_behavior", payload.get("defaultAsymmetryBehavior", {}))
            ),
            default_sensitivity_mapping_key=str(
                payload.get("default_sensitivity_mapping_key", payload.get("defaultSensitivityMappingKey", "default"))
            ),
            default_persistent_activation_behavior=dict(
                payload.get(
                    "default_persistent_activation_behavior",
                    payload.get("defaultPersistentActivationBehavior", {}),
                )
            ),
            default_persistent_unwind_behavior=dict(
                payload.get(
                    "default_persistent_unwind_behavior",
                    payload.get("defaultPersistentUnwindBehavior", {}),
                )
            ),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "default_scope": self.default_scope,
            "default_decay_mode": self.default_decay_mode,
            "default_indifference_range_behavior": dict(self.default_indifference_range_behavior),
            "default_pull_strength_behavior": dict(self.default_pull_strength_behavior),
            "default_distance_response_behavior": dict(self.default_distance_response_behavior),
            "default_asymmetry_behavior": dict(self.default_asymmetry_behavior),
            "default_sensitivity_mapping_key": self.default_sensitivity_mapping_key,
            "default_persistent_activation_behavior": dict(self.default_persistent_activation_behavior),
            "default_persistent_unwind_behavior": dict(self.default_persistent_unwind_behavior),
        }


@dataclass(slots=True)
class EventDefinition:
    id: str
    name: str
    event_type_id: str
    mode: str
    target_node_ids: list[str]
    probability: float | None = None
    schedule: dict[str, Any] = field(default_factory=dict)
    lead_in_settings: dict[str, Any] = field(default_factory=dict)
    expected_value_rules: dict[str, Any] = field(default_factory=dict)
    realized_value_rules: dict[str, Any] = field(default_factory=dict)
    persistent_activation: bool = False
    persistent_deactivation: bool = False
    persistent_key: str | None = None
    reversal_pairing: dict[str, Any] = field(default_factory=dict)
    decay_mode: str | None = None
    indifference_range_behavior: dict[str, Any] = field(default_factory=dict)
    pull_strength_behavior: dict[str, Any] = field(default_factory=dict)
    distance_response_behavior: dict[str, Any] = field(default_factory=dict)
    asymmetry_behavior: dict[str, Any] = field(default_factory=dict)
    sensitivity_mapping_key: str | None = None
    persistent_activation_behavior: dict[str, Any] = field(default_factory=dict)
    persistent_unwind_behavior: dict[str, Any] = field(default_factory=dict)
    trigger_condition: dict[str, Any] = field(default_factory=dict)
    source_label: str | None = None
    start_tick: int = 0
    end_tick: int | None = None
    enabled: bool = True
    metadata: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, raw: dict[str, Any] | "EventDefinition") -> "EventDefinition":
        if isinstance(raw, EventDefinition):
            return raw
        payload = {} if raw is None else dict(raw)
        definition_id = payload.get("id", payload.get("definition_id", payload.get("definitionId")))
        if not definition_id:
            raise ValueError("event definition id is required")
        mode = str(payload.get("mode", "transient_probabilistic")).strip().lower()
        if mode == "persistent_state":
            mode = "persistent_activation"
        if mode not in ALLOWED_DEFINITION_MODES:
            raise ValueError(f"unsupported event definition mode {mode!r}")

        target_node_ids = payload.get(
            "target_node_ids",
            payload.get("targetNodeIds", payload.get("target_nodes", payload.get("targetNodes"))),
        )
        if target_node_ids is None:
            single_target = payload.get("target_node_id", payload.get("targetNodeId", payload.get("node_id", payload.get("nodeId"))))
            target_node_ids = [] if single_target is None else [single_target]

        probability = payload.get("probability", payload.get("probability_per_tick", payload.get("probabilityPerTick")))
        event_type_id = payload.get("event_type_id", payload.get("eventTypeId", payload.get("type_id", payload.get("typeId"))))
        if not event_type_id:
            raise ValueError(f"event definition {definition_id!r} is missing event_type_id")

        start_tick = payload.get("start_tick", payload.get("startTick", 0))
        end_tick = payload.get("end_tick", payload.get("endTick"))
        return cls(
            id=str(definition_id),
            name=str(payload.get("name") or definition_id),
            event_type_id=str(event_type_id),
            mode=mode,
            target_node_ids=[str(node_id) for node_id in target_node_ids],
            probability=None if probability is None else float(probability),
            schedule=dict(payload.get("schedule", {})),
            lead_in_settings=dict(
                payload.get("lead_in_settings", payload.get("leadInSettings", payload.get("lead_in", payload.get("leadIn", {}))))
            ),
            expected_value_rules=dict(
                payload.get(
                    "expected_value_rules",
                    payload.get("expectedValueRules", payload.get("expected_value", payload.get("expectedValue", {}))),
                )
            ),
            realized_value_rules=dict(
                payload.get(
                    "realized_value_rules",
                    payload.get("realizedValueRules", payload.get("realized_value", payload.get("realizedValue", {}))),
                )
            ),
            persistent_activation=bool(payload.get("persistent_activation", payload.get("persistentActivation", mode == "persistent_activation"))),
            persistent_deactivation=bool(payload.get("persistent_deactivation", payload.get("persistentDeactivation", mode == "persistent_deactivation"))),
            persistent_key=None
            if payload.get("persistent_key", payload.get("persistentKey")) in (None, "")
            else str(payload.get("persistent_key", payload.get("persistentKey"))),
            reversal_pairing=dict(payload.get("reversal_pairing", payload.get("reversalPairing", {}))),
            decay_mode=None
            if payload.get("decay_mode", payload.get("decayMode")) in (None, "")
            else str(payload.get("decay_mode", payload.get("decayMode"))),
            indifference_range_behavior=dict(
                payload.get("indifference_range_behavior", payload.get("indifferenceRangeBehavior", {}))
            ),
            pull_strength_behavior=dict(payload.get("pull_strength_behavior", payload.get("pullStrengthBehavior", {}))),
            distance_response_behavior=dict(
                payload.get("distance_response_behavior", payload.get("distanceResponseBehavior", {}))
            ),
            asymmetry_behavior=dict(payload.get("asymmetry_behavior", payload.get("asymmetryBehavior", {}))),
            sensitivity_mapping_key=None
            if payload.get("sensitivity_mapping_key", payload.get("sensitivityMappingKey")) in (None, "")
            else str(payload.get("sensitivity_mapping_key", payload.get("sensitivityMappingKey"))),
            persistent_activation_behavior=dict(
                payload.get("persistent_activation_behavior", payload.get("persistentActivationBehavior", {}))
            ),
            persistent_unwind_behavior=dict(
                payload.get("persistent_unwind_behavior", payload.get("persistentUnwindBehavior", {}))
            ),
            trigger_condition=dict(payload.get("trigger_condition", payload.get("triggerCondition", {}))),
            source_label=None
            if payload.get("source_label", payload.get("sourceLabel")) in (None, "")
            else str(payload.get("source_label", payload.get("sourceLabel"))),
            start_tick=int(start_tick),
            end_tick=None if end_tick is None else int(end_tick),
            enabled=bool(payload.get("enabled", True)),
            metadata=dict(payload.get("metadata", {})),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "event_type_id": self.event_type_id,
            "mode": self.mode,
            "target_node_ids": list(self.target_node_ids),
            "probability": self.probability,
            "schedule": dict(self.schedule),
            "lead_in_settings": dict(self.lead_in_settings),
            "expected_value_rules": dict(self.expected_value_rules),
            "realized_value_rules": dict(self.realized_value_rules),
            "persistent_activation": self.persistent_activation,
            "persistent_deactivation": self.persistent_deactivation,
            "persistent_key": self.persistent_key,
            "reversal_pairing": dict(self.reversal_pairing),
            "decay_mode": self.decay_mode,
            "indifference_range_behavior": dict(self.indifference_range_behavior),
            "pull_strength_behavior": dict(self.pull_strength_behavior),
            "distance_response_behavior": dict(self.distance_response_behavior),
            "asymmetry_behavior": dict(self.asymmetry_behavior),
            "sensitivity_mapping_key": self.sensitivity_mapping_key,
            "persistent_activation_behavior": dict(self.persistent_activation_behavior),
            "persistent_unwind_behavior": dict(self.persistent_unwind_behavior),
            "trigger_condition": dict(self.trigger_condition),
            "source_label": self.source_label,
            "start_tick": self.start_tick,
            "end_tick": self.end_tick,
            "enabled": self.enabled,
            "metadata": dict(self.metadata),
        }


@dataclass(slots=True)
class EventInstance:
    id: str
    definition_id: str
    event_type_id: str
    origin_node_id: str
    kind: str
    created_tick: int
    scheduled_release_tick: int | None = None
    lead_in_tick: int | None = None
    activation_tick: int | None = None
    expectation_tick: int | None = None
    expectation_value: float | None = None
    realized_tick: int | None = None
    realized_value: float | None = None
    surprise: float | None = None
    deactivation_tick: int | None = None
    status: str = "pending"
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "definition_id": self.definition_id,
            "event_type_id": self.event_type_id,
            "origin_node_id": self.origin_node_id,
            "kind": self.kind,
            "created_tick": self.created_tick,
            "scheduled_release_tick": self.scheduled_release_tick,
            "lead_in_tick": self.lead_in_tick,
            "activation_tick": self.activation_tick,
            "expectation_tick": self.expectation_tick,
            "expectation_value": self.expectation_value,
            "realized_tick": self.realized_tick,
            "realized_value": self.realized_value,
            "surprise": self.surprise,
            "deactivation_tick": self.deactivation_tick,
            "status": self.status,
            "metadata": dict(self.metadata),
        }


@dataclass(slots=True)
class ActiveEventState:
    instance_id: str
    definition_id: str
    event_type_id: str
    origin_node_id: str
    activation_tick: int
    signal_kind: str
    phase: str
    fair_value: float
    value_delta: float
    expected_value: float | None = None
    realized_value: float | None = None
    release_tick: int | None = None
    surprise: float | None = None
    decay_mode: str = "time_decay"
    indifference_range_behavior: dict[str, Any] = field(default_factory=dict)
    pull_strength_behavior: dict[str, Any] = field(default_factory=dict)
    distance_response_behavior: dict[str, Any] = field(default_factory=dict)
    asymmetry_behavior: dict[str, Any] = field(default_factory=dict)
    sensitivity_mapping_key: str = "default"
    source: str = "event"
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class PersistentEventState:
    id: str
    persistent_key: str
    definition_id: str
    event_type_id: str
    origin_node_id: str
    activation_tick: int
    activation_instance_id: str
    active_delta: float
    fair_value_at_activation: float
    status: str = "active"
    decay_mode: str = "persistent"
    indifference_range_behavior: dict[str, Any] = field(default_factory=dict)
    pull_strength_behavior: dict[str, Any] = field(default_factory=dict)
    distance_response_behavior: dict[str, Any] = field(default_factory=dict)
    asymmetry_behavior: dict[str, Any] = field(default_factory=dict)
    sensitivity_mapping_key: str = "default"
    source: str = "persistent"
    deactivation_tick: int | None = None
    deactivation_instance_id: str | None = None
    unwind_mode: str = "instant"
    unwind_ticks: int = 0
    unwind_start_tick: int | None = None
    current_multiplier: float = 1.0
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class _ScheduledCursor:
    definition_id: str
    origin_node_id: str
    pending_instance_id: str
    next_release_tick: int
    next_lead_tick: int | None


class EventEngine:
    RECENT_EVENT_TAIL = 96

    def __init__(
        self,
        config: EventModelConfig,
        rng: np.random.Generator,
        hierarchy: MarketHierarchy,
        initial_node_values: dict[str, float],
        primary_node_id: str | None = None,
    ):
        self.config = config
        self.rng = rng
        self.hierarchy = hierarchy
        self.primary_node_id = primary_node_id or hierarchy.primary_asset_id
        self.node_ids = list(self.hierarchy.nodes_by_id)
        self.initial_node_values = {
            node_id: float(initial_node_values.get(node_id, 0.0) or 0.0) for node_id in self.node_ids
        }
        self.node_base_current_values = dict(self.initial_node_values)
        self.node_current_publications = {
            node_id: {
                "value": float(self.initial_node_values[node_id]),
                "tick": 0,
                "source": "initial",
                "instance_id": None,
            }
            for node_id in self.node_ids
        }

        self.event_types_by_id = self._build_event_types(config.event_types)
        self.event_definitions = self._build_event_definitions(config.event_definitions)
        self.event_definitions_by_id = {definition.id: definition for definition in self.event_definitions}

        self.instances_by_id: dict[str, EventInstance] = {}
        self.active_event_states: dict[str, ActiveEventState] = {}
        self.persistent_states: dict[str, PersistentEventState] = {}
        self._scheduled_runtime: dict[tuple[str, str], _ScheduledCursor] = {}
        self._recent_events: deque[dict[str, Any]] = deque(maxlen=self.RECENT_EVENT_TAIL)
        self._instance_sequence = 0
        self._persistent_sequence = 0

        for definition in self.event_definitions:
            if definition.mode == "scheduled_periodic":
                for node_id in definition.target_node_ids:
                    self._schedule_next_occurrence(definition, node_id=node_id, from_tick=0)

    def _build_event_types(self, custom_types: list[dict[str, Any]]) -> dict[str, EventType]:
        builtins = {
            "transient_shock": EventType(
                id="transient_shock",
                name="Transient Shock",
                default_scope="asset",
                default_decay_mode="time_decay",
                default_indifference_range_behavior={"kind": "fixed_pct", "base_pct": self.config.no_effect_window_pct},
                default_pull_strength_behavior={"kind": "legacy_decay"},
                default_distance_response_behavior={"kind": "legacy_model"},
                default_asymmetry_behavior={},
                default_sensitivity_mapping_key="transient_shock",
                default_persistent_activation_behavior={"mode": "ignore_if_active"},
                default_persistent_unwind_behavior={"mode": "instant", "ticks": 0},
            ),
            "scheduled_release": EventType(
                id="scheduled_release",
                name="Scheduled Release",
                default_scope="asset",
                default_decay_mode="time_decay",
                default_indifference_range_behavior={"kind": "fixed_pct", "base_pct": self.config.no_effect_window_pct},
                default_pull_strength_behavior={"kind": "legacy_decay"},
                default_distance_response_behavior={"kind": "legacy_model"},
                default_asymmetry_behavior={},
                default_sensitivity_mapping_key="scheduled_release",
                default_persistent_activation_behavior={"mode": "ignore_if_active"},
                default_persistent_unwind_behavior={"mode": "instant", "ticks": 0},
            ),
            "persistent_condition": EventType(
                id="persistent_condition",
                name="Persistent Condition",
                default_scope="market",
                default_decay_mode="persistent",
                default_indifference_range_behavior={"kind": "fixed_pct", "base_pct": self.config.no_effect_window_pct},
                default_pull_strength_behavior={"kind": "persistent_constant", "strength": 1.0},
                default_distance_response_behavior={"kind": "legacy_model"},
                default_asymmetry_behavior={},
                default_sensitivity_mapping_key="persistent_condition",
                default_persistent_activation_behavior={"mode": "ignore_if_active"},
                default_persistent_unwind_behavior={
                    "mode": "proportional",
                    "ticks": self.config.default_persistent_unwind_ticks,
                },
            ),
        }
        for raw in custom_types:
            event_type = EventType.from_dict(raw)
            builtins[event_type.id] = event_type
        return builtins

    def _build_event_definitions(self, custom_definitions: list[dict[str, Any]]) -> list[EventDefinition]:
        if custom_definitions:
            definitions = [EventDefinition.from_dict(raw) for raw in custom_definitions]
        else:
            definitions = self._default_event_definitions()

        resolved: list[EventDefinition] = []
        for definition in definitions:
            if definition.event_type_id not in self.event_types_by_id:
                raise ValueError(
                    f"event definition {definition.id!r} references unknown event type {definition.event_type_id!r}"
                )
            target_node_ids = definition.target_node_ids or self._default_target_nodes(definition)
            for node_id in target_node_ids:
                self.hierarchy.get_node(node_id)
            resolved.append(
                EventDefinition(
                    **{
                        **definition.to_dict(),
                        "target_node_ids": target_node_ids,
                    }
                )
            )
        return resolved

    def _default_target_nodes(self, definition: EventDefinition) -> list[str]:
        event_type = self.event_types_by_id[definition.event_type_id]
        scoped_nodes = [node_id for node_id in self.node_ids if self.hierarchy.get_node(node_id).type == event_type.default_scope]
        if event_type.default_scope == "asset" and scoped_nodes:
            return scoped_nodes
        if len(scoped_nodes) == 1:
            return [scoped_nodes[0]]
        if self.primary_node_id in scoped_nodes:
            return [self.primary_node_id]
        if self.primary_node_id in self.node_ids:
            return [self.primary_node_id]
        return [self.node_ids[0]]

    def _default_event_definitions(self) -> list[EventDefinition]:
        asset_target_ids = list(self.hierarchy.asset_ids)
        return [
            EventDefinition(
                id="legacy_random_primary_asset",
                name="Legacy Random Asset Shock",
                event_type_id="transient_shock",
                mode="transient_probabilistic",
                target_node_ids=asset_target_ids,
                probability=self.config.random_event_probability,
                realized_value_rules={
                    "mode": "delta_normal",
                    "mean": self.config.random_change_mean,
                    "std": self.config.random_change_std,
                },
                source_label="random",
            ),
            EventDefinition(
                id="legacy_periodic_primary_asset",
                name="Legacy Periodic Asset Release",
                event_type_id="scheduled_release",
                mode="scheduled_periodic",
                target_node_ids=asset_target_ids,
                schedule={
                    "kind": "interval",
                    "interval_mean": self.config.periodic_interval_mean,
                    "interval_std": self.config.periodic_interval_std,
                },
                lead_in_settings={
                    "lead_mean": self.config.periodic_expected_lead_mean,
                    "lead_std": self.config.periodic_expected_lead_std,
                },
                expected_value_rules={
                    "mode": "delta_normal",
                    "mean": self.config.periodic_change_mean,
                    "std": self.config.periodic_change_std,
                },
                realized_value_rules={"mode": "match_expectation"},
                source_label="periodic",
            ),
        ]

    def _next_instance_id(self) -> str:
        event_id = f"EV{self._instance_sequence:08d}"
        self._instance_sequence += 1
        return event_id

    def _next_persistent_state_id(self) -> str:
        event_id = f"PE{self._persistent_sequence:08d}"
        self._persistent_sequence += 1
        return event_id

    def _sample_positive_ticks(self, mean: float, std: float, minimum: int = 1) -> int:
        if std <= 0:
            return max(minimum, int(round(mean)))
        return max(minimum, int(round(abs(float(self.rng.normal(mean, std))))))

    def _sample_scalar(self, mean: float, std: float) -> float:
        if std <= 0:
            return float(mean)
        return float(self.rng.normal(mean, std))

    @staticmethod
    def _camelize_key(name: str) -> str:
        parts = [part for part in str(name).split("_") if part]
        if not parts:
            return str(name)
        return parts[0] + "".join(part.title() for part in parts[1:])

    def _behavior_lookup(self, payload: dict[str, Any], key: str, default: Any = None) -> Any:
        if not isinstance(payload, dict):
            return default
        for candidate in (key, self._camelize_key(key)):
            if candidate in payload:
                return payload[candidate]
        return default

    def _directional_behavior_value(
        self,
        payload: dict[str, Any],
        key: str,
        direction: str | None,
        default: Any,
    ) -> Any:
        resolved_direction = self._normalize_direction(direction)
        if resolved_direction is not None:
            aliases = ("positive", "up", "upside") if resolved_direction == "positive" else ("negative", "down", "downside")
            for alias in aliases:
                nested = self._behavior_lookup(payload, alias)
                if isinstance(nested, dict):
                    nested_value = self._behavior_lookup(nested, key)
                    if nested_value is not None:
                        return nested_value
                for candidate in (
                    f"{alias}_{key}",
                    self._camelize_key(f"{alias}_{key}"),
                ):
                    if candidate in payload:
                        return payload[candidate]
        return self._behavior_lookup(payload, key, default)

    @staticmethod
    def _normalize_direction(direction: str | None) -> str | None:
        normalized = str(direction or "").strip().lower()
        if normalized in {"positive", "up", "upside"}:
            return "positive"
        if normalized in {"negative", "down", "downside"}:
            return "negative"
        return None

    def _definition_is_eligible(self, definition: EventDefinition, tick: int, node_id: str | None = None) -> bool:
        if not definition.enabled:
            return False
        if tick < definition.start_tick:
            return False
        if definition.end_tick is not None and tick > definition.end_tick:
            return False
        if definition.trigger_condition and not self._condition_matches(definition.trigger_condition, node_id=node_id, tick=tick):
            return False
        return True

    def _schedule_next_occurrence(self, definition: EventDefinition, node_id: str, from_tick: int) -> None:
        schedule = dict(definition.schedule)
        interval_mean = float(schedule.get("interval_mean", schedule.get("intervalMean", self.config.periodic_interval_mean)))
        interval_std = float(schedule.get("interval_std", schedule.get("intervalStd", self.config.periodic_interval_std)))
        interval_ticks = self._sample_positive_ticks(interval_mean, interval_std, minimum=1)
        release_tick = from_tick + interval_ticks

        lead_settings = dict(definition.lead_in_settings)
        lead_mean = float(lead_settings.get("lead_mean", lead_settings.get("leadMean", self.config.periodic_expected_lead_mean)))
        lead_std = float(lead_settings.get("lead_std", lead_settings.get("leadStd", self.config.periodic_expected_lead_std)))
        lead_ticks = self._sample_positive_ticks(lead_mean, lead_std, minimum=0) if lead_mean > 0 or lead_std > 0 else 0
        lead_tick = None
        if lead_ticks > 0:
            lead_tick = max(from_tick + 1, release_tick - min(lead_ticks, max(0, interval_ticks - 1)))

        instance = EventInstance(
            id=self._next_instance_id(),
            definition_id=definition.id,
            event_type_id=definition.event_type_id,
            origin_node_id=node_id,
            kind=definition.mode,
            created_tick=from_tick,
            scheduled_release_tick=release_tick,
            lead_in_tick=lead_tick,
            status="scheduled",
        )
        self.instances_by_id[instance.id] = instance
        self._scheduled_runtime[(definition.id, node_id)] = _ScheduledCursor(
            definition_id=definition.id,
            origin_node_id=node_id,
            pending_instance_id=instance.id,
            next_release_tick=release_tick,
            next_lead_tick=lead_tick,
        )

    def _persistent_contribution(self, state: PersistentEventState) -> float:
        return float(state.active_delta) * float(state.current_multiplier)

    def _effective_current_value(self, node_id: str, exclude_persistent_id: str | None = None) -> float:
        total = float(self.node_base_current_values[node_id])
        for state_id, state in self.persistent_states.items():
            if state.origin_node_id != node_id:
                continue
            if state.status not in {"active", "unwinding"}:
                continue
            if exclude_persistent_id is not None and state_id == exclude_persistent_id:
                continue
            total += self._persistent_contribution(state)
        return float(total)

    def _update_current_publication(self, node_id: str, tick: int, source: str, instance_id: str | None = None) -> None:
        self.node_current_publications[node_id] = {
            "value": float(self._effective_current_value(node_id)),
            "tick": int(tick),
            "source": source,
            "instance_id": instance_id,
        }

    def _sample_value_from_rules(
        self,
        rules: dict[str, Any],
        *,
        base_value: float,
        expected_value: float | None = None,
    ) -> tuple[float, float, dict[str, Any]]:
        resolved = dict(rules or {})
        mode = str(resolved.get("mode", "delta_normal")).strip().lower()
        mean = float(resolved.get("mean", resolved.get("value", 0.0)))
        std = float(resolved.get("std", 0.0))

        if mode == "match_expectation":
            target_value = float(expected_value if expected_value is not None else base_value)
        elif mode == "expected_plus_normal":
            anchor = float(expected_value if expected_value is not None else base_value)
            target_value = anchor + self._sample_scalar(mean, std)
        elif mode == "absolute_normal":
            target_value = self._sample_scalar(mean, std)
        elif mode == "fixed_absolute":
            target_value = float(resolved.get("value", base_value))
        elif mode == "fixed_delta":
            target_value = float(base_value) + float(resolved.get("value", 0.0))
        elif mode == "delta_pct_normal":
            pct_move = self._sample_scalar(mean, std) / 100.0
            target_value = float(base_value) * (1.0 + pct_move)
        else:
            target_value = float(base_value) + self._sample_scalar(mean, std)

        delta = float(target_value) - float(base_value)
        return float(target_value), delta, {"rule_mode": mode}

    def _resolve_decay_mode(self, definition: EventDefinition) -> str:
        if definition.decay_mode:
            return definition.decay_mode
        return self.event_types_by_id[definition.event_type_id].default_decay_mode

    def _resolve_indifference_range_behavior(self, definition: EventDefinition) -> dict[str, Any]:
        if definition.indifference_range_behavior:
            return dict(definition.indifference_range_behavior)
        return dict(self.event_types_by_id[definition.event_type_id].default_indifference_range_behavior)

    def _resolve_pull_strength_behavior(self, definition: EventDefinition) -> dict[str, Any]:
        if definition.pull_strength_behavior:
            return dict(definition.pull_strength_behavior)
        return dict(self.event_types_by_id[definition.event_type_id].default_pull_strength_behavior)

    def _resolve_distance_response_behavior(self, definition: EventDefinition) -> dict[str, Any]:
        if definition.distance_response_behavior:
            return dict(definition.distance_response_behavior)
        return dict(self.event_types_by_id[definition.event_type_id].default_distance_response_behavior)

    def _resolve_asymmetry_behavior(self, definition: EventDefinition) -> dict[str, Any]:
        if definition.asymmetry_behavior:
            return dict(definition.asymmetry_behavior)
        return dict(self.event_types_by_id[definition.event_type_id].default_asymmetry_behavior)

    def _resolve_sensitivity_mapping_key(self, definition: EventDefinition) -> str:
        if definition.sensitivity_mapping_key:
            return definition.sensitivity_mapping_key
        return self.event_types_by_id[definition.event_type_id].default_sensitivity_mapping_key

    def _resolve_persistent_activation_behavior(self, definition: EventDefinition) -> dict[str, Any]:
        if definition.persistent_activation_behavior:
            return dict(definition.persistent_activation_behavior)
        return dict(self.event_types_by_id[definition.event_type_id].default_persistent_activation_behavior)

    def _resolve_persistent_unwind_behavior(self, definition: EventDefinition) -> dict[str, Any]:
        if definition.persistent_unwind_behavior:
            return dict(definition.persistent_unwind_behavior)
        return dict(self.event_types_by_id[definition.event_type_id].default_persistent_unwind_behavior)

    def _persistent_key_for_definition(self, definition: EventDefinition) -> str:
        return str(definition.persistent_key or definition.reversal_pairing.get("persistent_key") or definition.id)

    def _has_persistent_state(
        self,
        *,
        persistent_key: str,
        node_id: str | None = None,
        statuses: set[str] | None = None,
    ) -> bool:
        allowed_statuses = statuses or {"active", "unwinding"}
        for state in self.persistent_states.values():
            if state.persistent_key != persistent_key:
                continue
            if node_id is not None and state.origin_node_id != node_id:
                continue
            if state.status in allowed_statuses:
                return True
        return False

    def _condition_matches(
        self,
        condition: dict[str, Any] | None,
        *,
        node_id: str | None,
        tick: int,
    ) -> bool:
        payload = dict(condition or {})
        if not payload:
            return True

        kind = str(payload.get("kind", "always")).strip().lower()
        if kind in {"always", "true"}:
            return True
        if kind in {"all", "and"}:
            return all(
                self._condition_matches(child, node_id=node_id, tick=tick)
                for child in payload.get("conditions", [])
            )
        if kind in {"any", "or"}:
            return any(
                self._condition_matches(child, node_id=node_id, tick=tick)
                for child in payload.get("conditions", [])
            )
        if kind == "not":
            return not self._condition_matches(payload.get("condition", {}), node_id=node_id, tick=tick)

        target_node_id = payload.get("node_id", payload.get("nodeId", node_id))
        if target_node_id is not None:
            target_node_id = str(target_node_id)
            self.hierarchy.get_node(target_node_id)

        if kind == "tick_gte":
            return tick >= int(payload.get("value", payload.get("tick", 0)))
        if kind == "tick_lte":
            return tick <= int(payload.get("value", payload.get("tick", tick)))

        if kind in {"persistent_state_active", "persistent_active"}:
            persistent_key = str(payload.get("persistent_key", payload.get("persistentKey", "")) or "")
            if not persistent_key:
                return False
            return self._has_persistent_state(persistent_key=persistent_key, node_id=target_node_id)
        if kind in {"persistent_state_inactive", "persistent_inactive"}:
            persistent_key = str(payload.get("persistent_key", payload.get("persistentKey", "")) or "")
            if not persistent_key:
                return False
            return not self._has_persistent_state(persistent_key=persistent_key, node_id=target_node_id)

        if target_node_id is None:
            target_node_id = self.primary_node_id

        current_value = float(self._effective_current_value(target_node_id))
        base_value = float(self.node_base_current_values[target_node_id])
        publication = self.node_current_publications[target_node_id]

        if kind == "effective_value_gte":
            return current_value >= float(payload.get("value", 0.0))
        if kind == "effective_value_lte":
            return current_value <= float(payload.get("value", 0.0))
        if kind == "base_value_gte":
            return base_value >= float(payload.get("value", 0.0))
        if kind == "base_value_lte":
            return base_value <= float(payload.get("value", 0.0))
        if kind == "publication_source_is":
            expected_source = str(payload.get("source", payload.get("value", "")))
            return str(publication.get("source", "")) == expected_source

        return False

    def _log_kind(self, definition: EventDefinition, phase: str) -> str:
        prefix = definition.source_label or definition.id
        if phase == "expected":
            return f"{prefix}_expected"
        if phase == "current_value":
            return f"{prefix}_current_value"
        if phase == "persistent_activated":
            return f"{prefix}_activated"
        if phase == "persistent_deactivated":
            return f"{prefix}_deactivated"
        if phase == "persistent_unwind_complete":
            return f"{prefix}_unwind_complete"
        return f"{prefix}_{phase}"

    def _log_event(self, tick: int, event_type: str, value: float, delta: float, **extra: Any) -> None:
        row = {
            "tick": int(tick),
            "event_type": event_type,
            "value": float(value),
            "delta": float(delta),
        }
        row.update(extra)
        self._recent_events.append(row)

    def _publish_transient_event(self, definition: EventDefinition, node_id: str, tick: int) -> None:
        previous_value = self._effective_current_value(node_id)
        target_value, delta, metadata = self._sample_value_from_rules(
            definition.realized_value_rules,
            base_value=previous_value,
        )
        persistent_total = previous_value - float(self.node_base_current_values[node_id])
        self.node_base_current_values[node_id] = float(target_value) - persistent_total

        instance = EventInstance(
            id=self._next_instance_id(),
            definition_id=definition.id,
            event_type_id=definition.event_type_id,
            origin_node_id=node_id,
            kind=definition.mode,
            created_tick=tick,
            activation_tick=tick,
            realized_tick=tick,
            realized_value=float(target_value),
            status="active",
            metadata=dict(metadata),
        )
        self.instances_by_id[instance.id] = instance
        self.active_event_states[instance.id] = ActiveEventState(
            instance_id=instance.id,
            definition_id=definition.id,
            event_type_id=definition.event_type_id,
            origin_node_id=node_id,
            activation_tick=tick,
            signal_kind="current_value",
            phase="transient",
            fair_value=float(target_value),
            value_delta=float(delta),
            realized_value=float(target_value),
            decay_mode=self._resolve_decay_mode(definition),
            indifference_range_behavior=self._resolve_indifference_range_behavior(definition),
            pull_strength_behavior=self._resolve_pull_strength_behavior(definition),
            distance_response_behavior=self._resolve_distance_response_behavior(definition),
            asymmetry_behavior=self._resolve_asymmetry_behavior(definition),
            sensitivity_mapping_key=self._resolve_sensitivity_mapping_key(definition),
            source=definition.source_label or definition.id,
            metadata=dict(metadata),
        )
        self._update_current_publication(node_id, tick, definition.source_label or definition.id, instance.id)
        self._log_event(
            tick,
            self._log_kind(definition, "current_value"),
            value=float(target_value),
            delta=float(target_value) - float(previous_value),
            node_id=node_id,
            definition_id=definition.id,
            instance_id=instance.id,
            phase="transient",
        )

    def _publish_expectation(self, definition: EventDefinition, cursor: _ScheduledCursor, tick: int) -> None:
        instance = self.instances_by_id[cursor.pending_instance_id]
        if instance.expectation_tick is not None:
            return
        base_value = self._effective_current_value(cursor.origin_node_id)
        target_value, delta, metadata = self._sample_value_from_rules(
            definition.expected_value_rules,
            base_value=base_value,
        )
        instance.expectation_tick = tick
        instance.expectation_value = float(target_value)
        instance.status = "lead_in_active"
        instance.metadata.update(metadata)

        self.active_event_states[instance.id] = ActiveEventState(
            instance_id=instance.id,
            definition_id=definition.id,
            event_type_id=definition.event_type_id,
            origin_node_id=cursor.origin_node_id,
            activation_tick=tick,
            signal_kind="expected_current_value",
            phase="lead_in",
            fair_value=float(target_value),
            value_delta=float(delta),
            expected_value=float(target_value),
            release_tick=instance.scheduled_release_tick,
            decay_mode=self._resolve_decay_mode(definition),
            indifference_range_behavior=self._resolve_indifference_range_behavior(definition),
            pull_strength_behavior=self._resolve_pull_strength_behavior(definition),
            distance_response_behavior=self._resolve_distance_response_behavior(definition),
            asymmetry_behavior=self._resolve_asymmetry_behavior(definition),
            sensitivity_mapping_key=self._resolve_sensitivity_mapping_key(definition),
            source=definition.source_label or definition.id,
            metadata=dict(metadata),
        )
        self._log_event(
            tick,
            self._log_kind(definition, "expected"),
            value=float(target_value),
            delta=float(delta),
            node_id=cursor.origin_node_id,
            definition_id=definition.id,
            instance_id=instance.id,
            phase="lead_in",
            release_tick=instance.scheduled_release_tick,
        )

    def _realize_scheduled_event(self, definition: EventDefinition, cursor: _ScheduledCursor, tick: int) -> None:
        instance = self.instances_by_id[cursor.pending_instance_id]
        previous_value = self._effective_current_value(cursor.origin_node_id)
        target_value, delta, metadata = self._sample_value_from_rules(
            definition.realized_value_rules,
            base_value=previous_value,
            expected_value=instance.expectation_value,
        )
        instance.realized_tick = tick
        instance.activation_tick = tick
        instance.realized_value = float(target_value)
        instance.surprise = None if instance.expectation_value is None else float(target_value) - float(instance.expectation_value)
        instance.status = "active"
        instance.metadata.update(metadata)

        persistent_total = previous_value - float(self.node_base_current_values[cursor.origin_node_id])
        self.node_base_current_values[cursor.origin_node_id] = float(target_value) - persistent_total

        active_state = self.active_event_states.get(instance.id)
        if active_state is None:
            self.active_event_states[instance.id] = ActiveEventState(
                instance_id=instance.id,
                definition_id=definition.id,
                event_type_id=definition.event_type_id,
                origin_node_id=cursor.origin_node_id,
                activation_tick=tick,
                signal_kind="current_value",
                phase="realized",
                fair_value=float(target_value),
                value_delta=float(delta),
                expected_value=instance.expectation_value,
                realized_value=float(target_value),
                surprise=instance.surprise,
                decay_mode=self._resolve_decay_mode(definition),
                indifference_range_behavior=self._resolve_indifference_range_behavior(definition),
                pull_strength_behavior=self._resolve_pull_strength_behavior(definition),
                distance_response_behavior=self._resolve_distance_response_behavior(definition),
                asymmetry_behavior=self._resolve_asymmetry_behavior(definition),
                sensitivity_mapping_key=self._resolve_sensitivity_mapping_key(definition),
                source=definition.source_label or definition.id,
                metadata=dict(metadata),
            )
        else:
            active_state.activation_tick = tick
            active_state.signal_kind = "current_value"
            active_state.phase = "realized"
            active_state.fair_value = float(target_value)
            active_state.value_delta = float(delta)
            active_state.expected_value = instance.expectation_value
            active_state.realized_value = float(target_value)
            active_state.surprise = instance.surprise
            active_state.release_tick = None
            active_state.distance_response_behavior = self._resolve_distance_response_behavior(definition)
            active_state.asymmetry_behavior = self._resolve_asymmetry_behavior(definition)
            active_state.metadata.update(metadata)

        self._update_current_publication(cursor.origin_node_id, tick, definition.source_label or definition.id, instance.id)
        self._log_event(
            tick,
            self._log_kind(definition, "current_value"),
            value=float(target_value),
            delta=float(target_value) - float(previous_value),
            node_id=cursor.origin_node_id,
            definition_id=definition.id,
            instance_id=instance.id,
            phase="realized",
            surprise=instance.surprise,
        )
        self._schedule_next_occurrence(definition, node_id=cursor.origin_node_id, from_tick=tick)

    def _matching_persistent_state(
        self,
        definition: EventDefinition,
        node_id: str,
    ) -> tuple[str, PersistentEventState] | tuple[None, None]:
        persistent_key = self._persistent_key_for_definition(definition)
        for state_id, state in self.persistent_states.items():
            if state.origin_node_id != node_id:
                continue
            if state.persistent_key != persistent_key:
                continue
            if state.status in {"active", "unwinding"}:
                return state_id, state
        return None, None

    def _activate_persistent_event(self, definition: EventDefinition, node_id: str, tick: int) -> None:
        state_id, existing_state = self._matching_persistent_state(definition, node_id)
        activation_behavior = self._resolve_persistent_activation_behavior(definition)
        activation_mode = str(activation_behavior.get("mode", "ignore_if_active")).strip().lower()

        if existing_state is not None:
            if activation_mode == "restart":
                del self.persistent_states[state_id]
            elif activation_mode == "cancel_unwind" and existing_state.status == "unwinding":
                existing_state.status = "active"
                existing_state.deactivation_tick = None
                existing_state.deactivation_instance_id = None
                existing_state.unwind_start_tick = None
                existing_state.current_multiplier = 1.0
                self._update_current_publication(
                    node_id,
                    tick,
                    definition.source_label or definition.id,
                    existing_state.activation_instance_id,
                )
                self._log_event(
                    tick,
                    self._log_kind(definition, "persistent_activated"),
                    value=float(self._effective_current_value(node_id)),
                    delta=0.0,
                    node_id=node_id,
                    definition_id=definition.id,
                    instance_id=existing_state.activation_instance_id,
                    persistent_state_id=existing_state.id,
                    phase="persistent_reactivated",
                )
                return
            else:
                return

        previous_value = self._effective_current_value(node_id)
        target_value, delta, metadata = self._sample_value_from_rules(
            definition.realized_value_rules,
            base_value=previous_value,
        )
        instance = EventInstance(
            id=self._next_instance_id(),
            definition_id=definition.id,
            event_type_id=definition.event_type_id,
            origin_node_id=node_id,
            kind=definition.mode,
            created_tick=tick,
            activation_tick=tick,
            realized_tick=tick,
            realized_value=float(target_value),
            status="persistent_active",
            metadata=dict(metadata),
        )
        self.instances_by_id[instance.id] = instance

        unwind = self._resolve_persistent_unwind_behavior(definition)
        persistent_state = PersistentEventState(
            id=self._next_persistent_state_id(),
            persistent_key=self._persistent_key_for_definition(definition),
            definition_id=definition.id,
            event_type_id=definition.event_type_id,
            origin_node_id=node_id,
            activation_tick=tick,
            activation_instance_id=instance.id,
            active_delta=float(delta),
            fair_value_at_activation=float(target_value),
            status="active",
            decay_mode=self._resolve_decay_mode(definition),
            indifference_range_behavior=self._resolve_indifference_range_behavior(definition),
            pull_strength_behavior=self._resolve_pull_strength_behavior(definition),
            distance_response_behavior=self._resolve_distance_response_behavior(definition),
            asymmetry_behavior=self._resolve_asymmetry_behavior(definition),
            sensitivity_mapping_key=self._resolve_sensitivity_mapping_key(definition),
            source=definition.source_label or definition.id,
            unwind_mode=str(unwind.get("mode", "instant")),
            unwind_ticks=int(unwind.get("ticks", self.config.default_persistent_unwind_ticks)),
            metadata=dict(metadata),
        )
        self.persistent_states[persistent_state.id] = persistent_state
        self._update_current_publication(node_id, tick, definition.source_label or definition.id, instance.id)
        self._log_event(
            tick,
            self._log_kind(definition, "persistent_activated"),
            value=float(self._effective_current_value(node_id)),
            delta=float(self._effective_current_value(node_id)) - float(previous_value),
            node_id=node_id,
            definition_id=definition.id,
            instance_id=instance.id,
            persistent_state_id=persistent_state.id,
            phase="persistent_active",
        )

    def _deactivate_persistent_event(self, definition: EventDefinition, node_id: str, tick: int) -> None:
        state_id, persistent_state = self._matching_persistent_state(definition, node_id)
        if persistent_state is None:
            return
        resolved_unwind = self._resolve_persistent_unwind_behavior(definition)
        resolved_unwind_mode = str(resolved_unwind.get("mode", persistent_state.unwind_mode))
        if persistent_state.status == "unwinding" and resolved_unwind_mode != "opposing_event":
            return

        previous_value = self._effective_current_value(node_id)
        instance = EventInstance(
            id=self._next_instance_id(),
            definition_id=definition.id,
            event_type_id=definition.event_type_id,
            origin_node_id=node_id,
            kind=definition.mode,
            created_tick=tick,
            activation_tick=tick,
            deactivation_tick=tick,
            status="persistent_deactivation",
        )
        self.instances_by_id[instance.id] = instance
        persistent_state.deactivation_tick = tick
        persistent_state.deactivation_instance_id = instance.id
        unwind = resolved_unwind
        if unwind:
            persistent_state.unwind_mode = str(unwind.get("mode", persistent_state.unwind_mode))
            persistent_state.unwind_ticks = int(unwind.get("ticks", persistent_state.unwind_ticks))

        opposing_target_value = None
        opposing_delta = 0.0
        if persistent_state.unwind_mode == "opposing_event":
            opposing_target_value, opposing_delta, metadata = self._sample_value_from_rules(
                definition.realized_value_rules,
                base_value=previous_value,
            )
            instance.realized_tick = tick
            instance.realized_value = float(opposing_target_value)
            instance.metadata.update(metadata)
            active_delta = float(persistent_state.active_delta)
            opposing_sign = math.copysign(1.0, opposing_delta) if abs(opposing_delta) > 1e-12 else 0.0
            active_sign = math.copysign(1.0, active_delta) if abs(active_delta) > 1e-12 else 0.0
            cancellation_ratio = 0.0
            if active_sign != 0.0 and opposing_sign != 0.0 and opposing_sign != active_sign:
                cancellation_ratio = min(1.0, abs(opposing_delta) / max(abs(active_delta), 1e-9))
            persistent_state.current_multiplier = max(0.0, persistent_state.current_multiplier - cancellation_ratio)
            if persistent_state.current_multiplier <= 0.0:
                persistent_state.status = "inactive"
                del self.persistent_states[state_id]
            else:
                persistent_state.status = "active"
                persistent_state.unwind_start_tick = None
        elif persistent_state.unwind_mode == "proportional" and persistent_state.unwind_ticks > 0:
            persistent_state.status = "unwinding"
            persistent_state.unwind_start_tick = tick
            persistent_state.current_multiplier = 1.0
        else:
            persistent_state.status = "inactive"
            del self.persistent_states[state_id]

        self._update_current_publication(node_id, tick, definition.source_label or definition.id, instance.id)
        self._log_event(
            tick,
            self._log_kind(definition, "persistent_deactivated"),
            value=float(self._effective_current_value(node_id)),
            delta=float(self._effective_current_value(node_id)) - float(previous_value),
            node_id=node_id,
            definition_id=definition.id,
            instance_id=instance.id,
            persistent_state_id=state_id,
            phase="persistent_deactivation",
            unwind_mode=persistent_state.unwind_mode,
            opposing_delta=opposing_delta,
        )

    def _advance_persistent_states(self, tick: int) -> None:
        completed: list[tuple[str, PersistentEventState]] = []
        for state_id, state in self.persistent_states.items():
            if state.status != "unwinding" or state.unwind_start_tick is None:
                continue
            elapsed = max(0, tick - state.unwind_start_tick)
            if state.unwind_ticks <= 0:
                state.current_multiplier = 0.0
            else:
                state.current_multiplier = max(0.0, 1.0 - (elapsed / state.unwind_ticks))
            self._update_current_publication(state.origin_node_id, tick, f"{state.source}_unwind", state.deactivation_instance_id)
            if state.current_multiplier <= 0.0:
                completed.append((state_id, state))

        for state_id, state in completed:
            previous_value = self._effective_current_value(state.origin_node_id)
            del self.persistent_states[state_id]
            self._update_current_publication(
                state.origin_node_id,
                tick,
                f"{state.source}_unwind_complete",
                state.deactivation_instance_id,
            )
            self._log_event(
                tick,
                f"{state.source}_unwind_complete",
                value=float(self._effective_current_value(state.origin_node_id)),
                delta=float(self._effective_current_value(state.origin_node_id)) - float(previous_value),
                node_id=state.origin_node_id,
                definition_id=state.definition_id,
                instance_id=state.deactivation_instance_id,
                persistent_state_id=state_id,
                phase="persistent_unwind_complete",
            )

    def _prune_active_events(self, tick: int) -> None:
        if self.config.max_active_transient_ticks <= 0:
            return
        expired_ids: list[str] = []
        for state_id, state in self.active_event_states.items():
            age_ticks = max(0, tick - state.activation_tick)
            if age_ticks <= self.config.max_active_transient_ticks:
                continue
            expired_ids.append(state_id)

        for state_id in expired_ids:
            instance = self.instances_by_id.get(state_id)
            if instance is not None:
                instance.status = "expired"
            del self.active_event_states[state_id]

    def step(self, tick: int, *, build_public_state: bool = True) -> dict[str, Any] | None:
        self._advance_persistent_states(tick)
        self._prune_active_events(tick)

        for definition in self.event_definitions:
            if definition.mode != "scheduled_periodic":
                continue
            for node_id in definition.target_node_ids:
                if not self._definition_is_eligible(definition, tick, node_id=node_id):
                    continue
                cursor = self._scheduled_runtime[(definition.id, node_id)]
                if cursor.next_lead_tick is not None and tick >= cursor.next_lead_tick:
                    self._publish_expectation(definition, cursor, tick)

        for definition in self.event_definitions:
            if definition.mode == "transient_probabilistic":
                probability = float(definition.probability if definition.probability is not None else 0.0)
                for node_id in definition.target_node_ids:
                    if not self._definition_is_eligible(definition, tick, node_id=node_id):
                        continue
                    if self.rng.random() < probability:
                        self._publish_transient_event(definition, node_id, tick)
            elif definition.mode == "persistent_activation":
                probability = float(definition.probability if definition.probability is not None else 0.0)
                for node_id in definition.target_node_ids:
                    if not self._definition_is_eligible(definition, tick, node_id=node_id):
                        continue
                    if self.rng.random() < probability:
                        self._activate_persistent_event(definition, node_id, tick)
            elif definition.mode == "persistent_deactivation":
                probability = float(definition.probability if definition.probability is not None else 0.0)
                for node_id in definition.target_node_ids:
                    if not self._definition_is_eligible(definition, tick, node_id=node_id):
                        continue
                    if self.rng.random() < probability:
                        self._deactivate_persistent_event(definition, node_id, tick)

        for definition in self.event_definitions:
            if definition.mode != "scheduled_periodic":
                continue
            for node_id in definition.target_node_ids:
                if not self._definition_is_eligible(definition, tick, node_id=node_id):
                    continue
                cursor = self._scheduled_runtime[(definition.id, node_id)]
                if tick >= cursor.next_release_tick:
                    self._realize_scheduled_event(definition, cursor, tick)

        if not build_public_state:
            return None
        return self.public_state(tick=tick)

    def get_indifference_range(
        self,
        event_state: ActiveEventState | PersistentEventState,
        age_ticks: int,
        node_state: dict[str, Any] | None = None,
        config: EventModelConfig | None = None,
        direction: str | None = None,
    ) -> float:
        model = config or self.config
        behavior = dict(getattr(event_state, "indifference_range_behavior", {}) or {})
        kind = str(self._behavior_lookup(behavior, "kind", "fixed_pct")).lower()
        initial_pct = float(
            self._directional_behavior_value(
                behavior,
                "initial_pct",
                direction,
                self._directional_behavior_value(
                    behavior,
                    "base_pct",
                    direction,
                    model.no_effect_window_pct,
                ),
            )
        )
        growth_pct = float(
            self._directional_behavior_value(
                behavior,
                "growth_pct",
                direction,
                self._directional_behavior_value(
                    behavior,
                    "slope_pct",
                    direction,
                    0.0,
                ),
            )
        )
        max_pct = self._directional_behavior_value(behavior, "max_pct", direction, None)
        max_pct = None if max_pct is None else float(max_pct)

        if kind in {"linear_age_pct", "linear_growth_pct"}:
            result_pct = initial_pct + growth_pct * max(age_ticks, 0)
        elif kind in {"sqrt_age_pct", "sqrt_growth_pct"}:
            result_pct = initial_pct + growth_pct * math.sqrt(max(age_ticks, 0))
        elif kind in {"exp_growth_pct", "exponential_growth_pct", "capped_exponential_pct"}:
            growth_rate = float(self._directional_behavior_value(behavior, "growth_rate", direction, growth_pct))
            if max_pct is not None:
                result_pct = initial_pct + (max_pct - initial_pct) * (1.0 - math.exp(-max(0.0, growth_rate) * max(age_ticks, 0)))
            else:
                result_pct = initial_pct * math.exp(max(0.0, growth_rate) * max(age_ticks, 0))
        else:
            result_pct = initial_pct

        if max_pct is not None:
            result_pct = min(result_pct, max_pct)

        asymmetry = dict(getattr(event_state, "asymmetry_behavior", {}) or {})
        band_multiplier = float(self._directional_behavior_value(asymmetry, "band_multiplier", direction, 1.0))
        return max(0.0, (result_pct / 100.0) * max(0.0, band_multiplier))

    def getIndifferenceRange(
        self,
        event_state: ActiveEventState | PersistentEventState,
        age_ticks: int,
        node_state: dict[str, Any] | None = None,
        config: EventModelConfig | None = None,
        direction: str | None = None,
    ) -> float:
        return self.get_indifference_range(
            event_state,
            age_ticks,
            node_state=node_state,
            config=config,
            direction=direction,
        )

    def get_pull_strength(
        self,
        event_state: ActiveEventState | PersistentEventState,
        age_ticks: int,
        node_state: dict[str, Any] | None = None,
        config: EventModelConfig | None = None,
        direction: str | None = None,
    ) -> float:
        model = config or self.config
        behavior = dict(getattr(event_state, "pull_strength_behavior", {}) or {})
        kind = str(self._behavior_lookup(behavior, "kind", "legacy_decay")).lower()
        if getattr(event_state, "decay_mode", "time_decay") == "persistent" and kind == "legacy_decay":
            kind = "persistent_constant"

        if kind == "none":
            return 0.0
        if kind == "persistent_constant":
            base_strength = float(
                self._directional_behavior_value(
                    behavior,
                    "strength",
                    direction,
                    self._directional_behavior_value(behavior, "base_strength", direction, 1.0),
                )
            )
            strength = max(0.0, base_strength * float(getattr(event_state, "current_multiplier", 1.0)))
        else:
            base_strength = float(
                self._directional_behavior_value(
                    behavior,
                    "initial_strength",
                    direction,
                    self._directional_behavior_value(
                        behavior,
                        "base_strength",
                        direction,
                        1.0,
                    ),
                )
            )
            minimum_strength = float(self._directional_behavior_value(behavior, "minimum_strength", direction, 0.0))
            if getattr(event_state, "decay_mode", "time_decay") == "persistent" and not bool(
                self._behavior_lookup(behavior, "allow_age_decay", False)
            ):
                strength = base_strength
            elif kind in {"legacy_decay", "reciprocal_decay"}:
                decay_coefficient = float(
                    self._directional_behavior_value(
                        behavior,
                        "time_decay_coefficient",
                        direction,
                        model.time_decay_coefficient,
                    )
                )
                decay_exponent = float(
                    self._directional_behavior_value(
                        behavior,
                        "time_decay_exponent",
                        direction,
                        model.time_decay_exponent,
                    )
                )
                decay_denominator = 1.0 + decay_coefficient * (max(age_ticks, 0) ** decay_exponent)
                strength = base_strength / max(1.0, decay_denominator)
            elif kind == "exponential_decay":
                decay_rate = float(self._directional_behavior_value(behavior, "decay_rate", direction, 0.0))
                strength = base_strength * math.exp(-max(0.0, decay_rate) * max(age_ticks, 0))
            elif kind == "linear_decay":
                decay_per_tick = float(self._directional_behavior_value(behavior, "decay_per_tick", direction, 0.0))
                strength = base_strength - decay_per_tick * max(age_ticks, 0)
            elif kind == "constant":
                strength = base_strength
            else:
                strength = base_strength
            strength = max(minimum_strength, strength)

        asymmetry = dict(getattr(event_state, "asymmetry_behavior", {}) or {})
        pull_multiplier = float(self._directional_behavior_value(asymmetry, "pull_multiplier", direction, 1.0))
        return max(0.0, strength * max(0.0, pull_multiplier))

    def getPullStrength(
        self,
        event_state: ActiveEventState | PersistentEventState,
        age_ticks: int,
        node_state: dict[str, Any] | None = None,
        config: EventModelConfig | None = None,
        direction: str | None = None,
    ) -> float:
        return self.get_pull_strength(
            event_state,
            age_ticks,
            node_state=node_state,
            config=config,
            direction=direction,
        )

    def get_distance_outside_range(self, price: float, fair_value: float, indifference_range: float) -> float:
        safe_price = max(1e-9, float(price))
        relative_error = abs(float(fair_value) - safe_price) / safe_price
        return max(0.0, relative_error - max(0.0, indifference_range))

    def getDistanceOutsideRange(self, price: float, fair_value: float, indifference_range: float) -> float:
        return self.get_distance_outside_range(price, fair_value, indifference_range)

    def get_raw_event_influence(
        self,
        event_state: ActiveEventState | PersistentEventState,
        *,
        tick: int,
        reference_price: float,
        node_state: dict[str, Any] | None = None,
        config: EventModelConfig | None = None,
    ) -> dict[str, Any]:
        model = config or self.config
        age_ticks = max(0, tick - int(getattr(event_state, "activation_tick", tick)))
        fair_value = float(getattr(event_state, "fair_value", reference_price))
        reference_price = max(1e-9, float(reference_price))
        relative_error = (fair_value - reference_price) / reference_price
        direction = "positive" if relative_error > 0 else ("negative" if relative_error < 0 else None)
        indifference_range = self.get_indifference_range(
            event_state,
            age_ticks,
            node_state=node_state,
            config=model,
            direction=direction,
        )
        distance_outside_range = self.get_distance_outside_range(reference_price, fair_value, indifference_range)
        pull_strength = self.get_pull_strength(
            event_state,
            age_ticks,
            node_state=node_state,
            config=model,
            direction=direction,
        )

        response_behavior = dict(getattr(event_state, "distance_response_behavior", {}) or {})
        response_kind = str(self._behavior_lookup(response_behavior, "kind", "legacy_model")).lower()
        raw_magnitude = 0.0
        if distance_outside_range > 0:
            if response_kind == "legacy_model":
                error_power = 2.0 * float(model.squared_error_exponent)
                raw_magnitude = float(model.intercept) + float(model.squared_error_coefficient) * (
                    distance_outside_range**error_power
                )
            else:
                intercept = float(
                    self._directional_behavior_value(response_behavior, "intercept", direction, model.intercept)
                )
                scale = float(
                    self._directional_behavior_value(
                        response_behavior,
                        "scale",
                        direction,
                        self._directional_behavior_value(
                            response_behavior,
                            "coefficient",
                            direction,
                            model.squared_error_coefficient,
                        ),
                    )
                )
                exponent = float(self._directional_behavior_value(response_behavior, "exponent", direction, 1.0))
                if response_kind == "linear":
                    raw_magnitude = intercept + scale * distance_outside_range
                elif response_kind == "concave":
                    raw_magnitude = intercept + scale * (distance_outside_range ** max(0.05, min(exponent, 0.99)))
                elif response_kind == "convex":
                    raw_magnitude = intercept + scale * (distance_outside_range ** max(1.01, exponent))
                elif response_kind in {"saturating", "capped"}:
                    cap = float(
                        self._directional_behavior_value(
                            response_behavior,
                            "cap",
                            direction,
                            max(scale, 1.0),
                        )
                    )
                    saturation_distance_pct = float(
                        self._directional_behavior_value(
                            response_behavior,
                            "saturation_distance_pct",
                            direction,
                            1.0,
                        )
                    )
                    saturation_distance = max(1e-9, saturation_distance_pct / 100.0)
                    raw_magnitude = intercept + cap * (
                        1.0 - math.exp(-((distance_outside_range / saturation_distance) ** max(0.05, exponent)))
                    )
                else:
                    raw_magnitude = intercept + scale * distance_outside_range

        asymmetry = dict(getattr(event_state, "asymmetry_behavior", {}) or {})
        distance_multiplier = float(self._directional_behavior_value(asymmetry, "distance_multiplier", direction, 1.0))
        response_multiplier = float(self._directional_behavior_value(asymmetry, "response_scale", direction, 1.0))
        raw_magnitude = max(0.0, raw_magnitude * max(0.0, distance_multiplier))
        normalized = 0.0 if distance_outside_range <= 0 else 1.0 - math.exp(-raw_magnitude * pull_strength)
        normalized = max(0.0, min(1.0, normalized * max(0.0, response_multiplier)))
        signed_response = normalized if relative_error > 0 else (-normalized if relative_error < 0 else 0.0)
        return {
            "fair_value": fair_value,
            "reference_price": reference_price,
            "published_tick": int(getattr(event_state, "activation_tick", tick)),
            "age_ticks": age_ticks,
            "direction": direction or "neutral",
            "relative_error_pct": relative_error * 100.0,
            "indifference_range_pct": indifference_range * 100.0,
            "distance_outside_range_pct": distance_outside_range * 100.0,
            "pull_strength": pull_strength,
            "distance_response_kind": response_kind,
            "raw_magnitude": raw_magnitude,
            "distance_multiplier": distance_multiplier,
            "response_multiplier": response_multiplier,
            "normalized_response": normalized,
            "signed_response": signed_response,
        }

    def getRawEventInfluence(
        self,
        event_state: ActiveEventState | PersistentEventState,
        *,
        tick: int,
        reference_price: float,
        node_state: dict[str, Any] | None = None,
        config: EventModelConfig | None = None,
    ) -> dict[str, Any]:
        return self.get_raw_event_influence(
            event_state,
            tick=tick,
            reference_price=reference_price,
            node_state=node_state,
            config=config,
        )

    def _node_active_states(self, node_id: str) -> list[ActiveEventState]:
        rows = [state for state in self.active_event_states.values() if state.origin_node_id == node_id]
        rows.sort(key=lambda item: (item.activation_tick, item.instance_id), reverse=True)
        return rows

    def _node_persistent_states(self, node_id: str) -> list[PersistentEventState]:
        rows = [state for state in self.persistent_states.values() if state.origin_node_id == node_id]
        rows.sort(key=lambda item: (item.activation_tick, item.id), reverse=True)
        return rows

    def _node_scheduled_cursors(self, node_id: str) -> list[_ScheduledCursor]:
        rows = [cursor for cursor in self._scheduled_runtime.values() if cursor.origin_node_id == node_id]
        rows.sort(key=lambda item: (item.next_release_tick, item.origin_node_id, item.definition_id))
        return rows

    def _group_active_states_by_node(self, *, sort_rows: bool = True) -> dict[str, list[ActiveEventState]]:
        grouped = {node_id: [] for node_id in self.node_ids}
        for state in self.active_event_states.values():
            grouped[state.origin_node_id].append(state)
        if sort_rows:
            for rows in grouped.values():
                rows.sort(key=lambda item: (item.activation_tick, item.instance_id), reverse=True)
        return grouped

    def _group_persistent_states_by_node(self, *, sort_rows: bool = True) -> dict[str, list[PersistentEventState]]:
        grouped = {node_id: [] for node_id in self.node_ids}
        for state in self.persistent_states.values():
            grouped[state.origin_node_id].append(state)
        if sort_rows:
            for rows in grouped.values():
                rows.sort(key=lambda item: (item.activation_tick, item.id), reverse=True)
        return grouped

    def _group_scheduled_cursors_by_node(self, *, sort_rows: bool = True) -> dict[str, list[_ScheduledCursor]]:
        grouped = {node_id: [] for node_id in self.node_ids}
        for cursor in self._scheduled_runtime.values():
            grouped[cursor.origin_node_id].append(cursor)
        if sort_rows:
            for rows in grouped.values():
                rows.sort(key=lambda item: (item.next_release_tick, item.origin_node_id, item.definition_id))
        return grouped

    def _serialize_active_event(
        self,
        state: ActiveEventState,
        *,
        tick: int,
        reference_price: float,
    ) -> dict[str, Any]:
        influence = self.get_raw_event_influence(state, tick=tick, reference_price=reference_price)
        definition = self.event_definitions_by_id[state.definition_id]
        event_type = self.event_types_by_id[state.event_type_id]
        return {
            "instance_id": state.instance_id,
            "definition_id": state.definition_id,
            "definition_name": definition.name,
            "event_type_id": state.event_type_id,
            "event_type_name": event_type.name,
            "origin_node_id": state.origin_node_id,
            "source_family": "transient",
            "signal_kind": state.signal_kind,
            "phase": state.phase,
            "source": state.source,
            "published_tick": state.activation_tick,
            "release_tick": state.release_tick,
            "age_ticks": influence["age_ticks"],
            "fair_value": influence["fair_value"],
            "value_delta": state.value_delta,
            "expected_value": state.expected_value,
            "realized_value": state.realized_value,
            "surprise": state.surprise,
            "decay_mode": state.decay_mode,
            "sensitivity_mapping_key": state.sensitivity_mapping_key,
            "distance_response_kind": influence["distance_response_kind"],
            "raw_effect": influence,
        }

    def _serialize_persistent_event(
        self,
        state: PersistentEventState,
        *,
        tick: int,
        reference_price: float,
    ) -> dict[str, Any]:
        current_contribution = self._persistent_contribution(state)
        fair_value = float(self.node_base_current_values[state.origin_node_id]) + current_contribution
        pull_strength_behavior = dict(state.pull_strength_behavior)
        if str(pull_strength_behavior.get("kind", "")).lower() == "persistent_constant":
            base_strength = float(pull_strength_behavior.get("strength", pull_strength_behavior.get("base_strength", 1.0)))
            pull_strength_behavior["strength"] = base_strength * float(state.current_multiplier)
        elif pull_strength_behavior:
            base_strength = float(pull_strength_behavior.get("base_strength", 1.0))
            pull_strength_behavior["base_strength"] = base_strength * float(state.current_multiplier)
        proxy_state = ActiveEventState(
            instance_id=state.activation_instance_id,
            definition_id=state.definition_id,
            event_type_id=state.event_type_id,
            origin_node_id=state.origin_node_id,
            activation_tick=state.activation_tick,
            signal_kind="current_value",
            phase=state.status,
            fair_value=fair_value,
            value_delta=current_contribution,
            realized_value=fair_value,
            decay_mode=state.decay_mode,
            indifference_range_behavior=dict(state.indifference_range_behavior),
            pull_strength_behavior=pull_strength_behavior,
            distance_response_behavior=dict(state.distance_response_behavior),
            asymmetry_behavior=dict(state.asymmetry_behavior),
            sensitivity_mapping_key=state.sensitivity_mapping_key,
            source=state.source,
            metadata=dict(state.metadata),
        )
        influence = self.get_raw_event_influence(proxy_state, tick=tick, reference_price=reference_price)
        event_type = self.event_types_by_id[state.event_type_id]
        definition = self.event_definitions_by_id[state.definition_id]
        unwind_remaining_ticks = None
        if state.status == "unwinding" and state.unwind_start_tick is not None:
            unwind_remaining_ticks = max(0, state.unwind_ticks - max(0, tick - state.unwind_start_tick))
        return {
            "persistent_state_id": state.id,
            "persistent_key": state.persistent_key,
            "definition_id": state.definition_id,
            "definition_name": definition.name,
            "event_type_id": state.event_type_id,
            "event_type_name": event_type.name,
            "origin_node_id": state.origin_node_id,
            "source_family": "persistent",
            "source": state.source,
            "status": state.status,
            "activation_tick": state.activation_tick,
            "deactivation_tick": state.deactivation_tick,
            "age_ticks": influence["age_ticks"],
            "active_delta": state.active_delta,
            "current_multiplier": state.current_multiplier,
            "current_contribution": current_contribution,
            "unwind_mode": state.unwind_mode,
            "unwind_ticks": state.unwind_ticks,
            "unwind_remaining_ticks": unwind_remaining_ticks,
            "fair_value": fair_value,
            "sensitivity_mapping_key": state.sensitivity_mapping_key,
            "distance_response_kind": influence["distance_response_kind"],
            "raw_effect": influence,
        }

    def _serialize_scheduled_cursor(
        self,
        cursor: _ScheduledCursor,
        *,
        tick: int,
        reference_price: float,
    ) -> dict[str, Any]:
        instance = self.instances_by_id[cursor.pending_instance_id]
        definition = self.event_definitions_by_id[cursor.definition_id]
        event_type = self.event_types_by_id[definition.event_type_id]
        active_state = self.active_event_states.get(instance.id)
        active_effect = None
        if active_state is not None:
            active_effect = self.get_raw_event_influence(active_state, tick=tick, reference_price=reference_price)
        return {
            "instance_id": instance.id,
            "definition_id": definition.id,
            "definition_name": definition.name,
            "event_type_id": definition.event_type_id,
            "event_type_name": event_type.name,
            "origin_node_id": cursor.origin_node_id,
            "state": instance.status,
            "created_tick": instance.created_tick,
            "lead_in_tick": cursor.next_lead_tick,
            "release_tick": cursor.next_release_tick,
            "expected_value": instance.expectation_value,
            "expected_tick": instance.expectation_tick,
            "realized_value": instance.realized_value,
            "realized_tick": instance.realized_tick,
            "surprise": instance.surprise,
            "raw_effect": active_effect,
        }

    def _persistent_control_rows(self, tick: int) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        for definition in self.event_definitions:
            if definition.mode not in {"persistent_activation", "persistent_deactivation"}:
                continue
            event_type = self.event_types_by_id[definition.event_type_id]
            persistent_key = self._persistent_key_for_definition(definition)
            for node_id in definition.target_node_ids:
                _state_id, matching_state = self._matching_persistent_state(definition, node_id)
                rows.append(
                    {
                        "definition_id": definition.id,
                        "definition_name": definition.name,
                        "event_type_id": definition.event_type_id,
                        "event_type_name": event_type.name,
                        "node_id": node_id,
                        "mode": definition.mode,
                        "persistent_key": persistent_key,
                        "time_eligible": tick >= definition.start_tick and (
                            definition.end_tick is None or tick <= definition.end_tick
                        ),
                        "condition_eligible": self._condition_matches(definition.trigger_condition, node_id=node_id, tick=tick),
                        "matching_state_status": None if matching_state is None else matching_state.status,
                    }
                )
        rows.sort(key=lambda item: (item["mode"], item["definition_name"], item["node_id"]))
        return rows

    def trigger_definition(
        self,
        definition_id: str,
        *,
        tick: int,
        node_id: str | None = None,
    ) -> dict[str, Any]:
        definition = self.event_definitions_by_id[definition_id]
        target_node_ids = [node_id] if node_id is not None else list(definition.target_node_ids)
        for target_node_id in target_node_ids:
            self.hierarchy.get_node(target_node_id)
            if definition.mode == "transient_probabilistic":
                self._publish_transient_event(definition, target_node_id, tick)
            elif definition.mode == "persistent_activation":
                self._activate_persistent_event(definition, target_node_id, tick)
            elif definition.mode == "persistent_deactivation":
                self._deactivate_persistent_event(definition, target_node_id, tick)
            else:
                raise ValueError(f"manual triggering is not supported for definition mode {definition.mode!r}")
        return self.public_state(tick=tick)

    def _node_public_state(
        self,
        node_id: str,
        *,
        tick: int,
        reference_price: float,
        active_rows: list[ActiveEventState] | None = None,
        persistent_rows: list[PersistentEventState] | None = None,
        scheduled_cursors: list[_ScheduledCursor] | None = None,
        include_ui_details: bool = True,
    ) -> dict[str, Any]:
        active_rows = active_rows if active_rows is not None else self._node_active_states(node_id)
        persistent_rows = persistent_rows if persistent_rows is not None else self._node_persistent_states(node_id)
        scheduled_cursors = (
            scheduled_cursors if scheduled_cursors is not None else self._node_scheduled_cursors(node_id)
        )
        serialized_active_rows = [
            (state, self._serialize_active_event(state, tick=tick, reference_price=reference_price))
            for state in active_rows
        ]
        serialized_persistent_rows = [
            (state, self._serialize_persistent_event(state, tick=tick, reference_price=reference_price))
            for state in persistent_rows
        ]
        signals: list[dict[str, Any]] = []
        active_signal_count = 0
        signal_bias_total = 0.0

        for state, payload in serialized_active_rows:
            raw_effect = payload["raw_effect"]
            signed_response = float(raw_effect["signed_response"])
            if abs(signed_response) >= self.config.minimum_active_effect or state.phase == "lead_in":
                active_signal_count += 1
                signal_bias_total += signed_response
                if include_ui_details:
                    signals.append(
                        {
                            "source_family": "transient",
                            "signal_kind": state.signal_kind,
                            "source": state.source,
                            "phase": state.phase,
                            "instance_id": state.instance_id,
                            "definition_id": state.definition_id,
                            "origin_node_id": state.origin_node_id,
                            **raw_effect,
                        }
                    )

        for state, payload in serialized_persistent_rows:
            raw_effect = payload["raw_effect"]
            signed_response = float(raw_effect["signed_response"])
            if abs(signed_response) >= self.config.minimum_active_effect or state.status == "active":
                active_signal_count += 1
                signal_bias_total += signed_response
                if include_ui_details:
                    signals.append(
                        {
                            "source_family": "persistent",
                            "signal_kind": "current_value",
                            "source": state.source,
                            "phase": state.status,
                            "persistent_state_id": state.id,
                            "definition_id": state.definition_id,
                            "origin_node_id": state.origin_node_id,
                            **raw_effect,
                        }
                    )

        if include_ui_details:
            signals.sort(key=lambda row: (int(row.get("published_tick", 0)), str(row.get("signal_kind", ""))), reverse=True)
        net_bias = max(-1.0, min(1.0, signal_bias_total))

        publication = self.node_current_publications[node_id]
        current_value = float(publication["value"])
        lead_in_pairs = [
            (state, payload)
            for state, payload in serialized_active_rows
            if state.signal_kind == "expected_current_value" and state.phase == "lead_in"
        ]
        expected_state = (
            min(
                (state for state, _payload in lead_in_pairs),
                key=lambda item: (item.release_tick if item.release_tick is not None else math.inf, item.activation_tick),
            )
            if lead_in_pairs
            else None
        )

        scheduled_count = len(scheduled_cursors)
        next_lead_tick = min(
            (cursor.next_lead_tick for cursor in scheduled_cursors if cursor.next_lead_tick is not None),
            default=None,
        )
        next_release_tick = min(
            (cursor.next_release_tick for cursor in scheduled_cursors if cursor.next_release_tick is not None),
            default=None,
        )
        scheduled_rows = (
            [
                self._serialize_scheduled_cursor(cursor, tick=tick, reference_price=reference_price)
                for cursor in scheduled_cursors
            ]
            if include_ui_details
            else []
        )
        active_transient_rows = [
            payload
            for state, payload in serialized_active_rows
            if not (state.signal_kind == "expected_current_value" and state.phase == "lead_in")
        ]
        lead_in_rows_public = [payload for _state, payload in lead_in_pairs]
        persistent_rows_public = [payload for _state, payload in serialized_persistent_rows]

        return {
            "node_id": node_id,
            "current_value": current_value,
            "base_current_value": float(self.node_base_current_values[node_id]),
            "current_value_tick": int(publication["tick"]),
            "current_value_source": str(publication["source"]),
            "expected_value": None if expected_state is None else float(expected_state.expected_value),
            "expected_value_tick": None if expected_state is None else int(expected_state.activation_tick),
            "expected_release_tick": None if expected_state is None else expected_state.release_tick,
            "reference_price": float(reference_price),
            "net_bias": net_bias,
            "signals": signals,
            "active_signal_count": active_signal_count,
            "active_transient_count": len(active_transient_rows),
            "active_lead_in_count": len(lead_in_rows_public),
            "active_persistent_count": len(persistent_rows_public),
            "scheduled_count": scheduled_count,
            "next_lead_tick": next_lead_tick,
            "next_release_tick": next_release_tick,
            "active_transient_events": active_transient_rows,
            "active_lead_in_events": lead_in_rows_public,
            "upcoming_scheduled_events": scheduled_rows,
            "active_persistent_events": persistent_rows_public,
        }

    def evaluate(
        self,
        tick: int,
        reference_prices: dict[str, float] | None = None,
        *,
        include_ui_details: bool = True,
    ) -> dict[str, Any]:
        reference_prices = reference_prices or {}
        active_rows_by_node = self._group_active_states_by_node(sort_rows=include_ui_details)
        persistent_rows_by_node = self._group_persistent_states_by_node(sort_rows=include_ui_details)
        scheduled_cursors_by_node = self._group_scheduled_cursors_by_node(sort_rows=include_ui_details)
        node_states = {
            node_id: self._node_public_state(
                node_id,
                tick=tick,
                reference_price=float(reference_prices.get(node_id, self._effective_current_value(node_id))),
                active_rows=active_rows_by_node[node_id],
                persistent_rows=persistent_rows_by_node[node_id],
                scheduled_cursors=scheduled_cursors_by_node[node_id],
                include_ui_details=include_ui_details,
            )
            for node_id in self.node_ids
        }
        primary_state = node_states[self.primary_node_id]
        return {
            "reference_price": float(primary_state["reference_price"]),
            "net_bias": float(primary_state["net_bias"]),
            "signals": list(primary_state["signals"]),
            "node_event_states": node_states,
        }

    def public_state(
        self,
        tick: int,
        reference_price: float | None = None,
        reference_prices: dict[str, float] | None = None,
        *,
        include_ui_details: bool = True,
    ) -> dict[str, Any]:
        resolved_reference_prices = dict(reference_prices or {})
        if reference_price is not None:
            resolved_reference_prices[self.primary_node_id] = float(reference_price)
        if self.primary_node_id not in resolved_reference_prices:
            resolved_reference_prices[self.primary_node_id] = float(self._effective_current_value(self.primary_node_id))

        evaluation = self.evaluate(
            tick=tick,
            reference_prices=resolved_reference_prices,
            include_ui_details=include_ui_details,
        )
        primary_state = evaluation["node_event_states"][self.primary_node_id]
        node_states = evaluation["node_event_states"]

        if include_ui_details:
            active_transient_events = [
                row
                for node_state in node_states.values()
                for row in node_state["active_transient_events"]
            ]
            active_transient_events.sort(
                key=lambda item: (int(item.get("published_tick", 0)), str(item.get("origin_node_id", ""))),
                reverse=True,
            )
            scheduled_upcoming_events = [
                row
                for node_state in node_states.values()
                for row in node_state["upcoming_scheduled_events"]
            ]
            scheduled_upcoming_events.sort(
                key=lambda item: (
                    int(item["release_tick"]) if item.get("release_tick") is not None else 10**12,
                    str(item.get("origin_node_id", "")),
                ),
            )
            active_persistent_events = [
                row
                for node_state in node_states.values()
                for row in node_state["active_persistent_events"]
            ]
            active_persistent_events.sort(
                key=lambda item: (int(item.get("activation_tick", 0)), str(item.get("origin_node_id", ""))),
                reverse=True,
            )
        else:
            active_transient_events = []
            scheduled_upcoming_events = []
            active_persistent_events = []

        active_transient_event_count = sum(
            int(node_state.get("active_transient_count", 0) or 0)
            for node_state in node_states.values()
        )
        active_persistent_event_count = sum(
            int(node_state.get("active_persistent_count", 0) or 0)
            for node_state in node_states.values()
        )
        scheduled_event_count = sum(
            int(node_state.get("scheduled_count", len(node_state.get("upcoming_scheduled_events", []) or [])) or 0)
            for node_state in node_states.values()
        )
        active_signal_count = sum(
            int(node_state.get("active_signal_count", len(node_state.get("signals", []) or [])) or 0)
            for node_state in node_states.values()
        )

        next_lead_tick = primary_state.get("next_lead_tick")
        next_release_tick = primary_state.get("next_release_tick")

        return {
            "detail_level": "full" if include_ui_details else "compact",
            "primary_node_id": self.primary_node_id,
            "current_value": float(primary_state["current_value"]),
            "current_value_tick": int(primary_state["current_value_tick"]),
            "current_value_source": str(primary_state["current_value_source"]),
            "expected_current_value": primary_state["expected_value"],
            "expected_current_value_tick": primary_state["expected_value_tick"],
            "expected_release_tick": primary_state["expected_release_tick"],
            "next_periodic_release_tick": next_release_tick,
            "next_expected_post_tick": next_lead_tick,
            "reference_price": float(primary_state["reference_price"]),
            "net_bias": float(evaluation["net_bias"]),
            "signals": list(evaluation["signals"]),
            "active_signal_count": active_signal_count,
            "active_transient_event_count": active_transient_event_count,
            "active_persistent_event_count": active_persistent_event_count,
            "scheduled_event_count": scheduled_event_count,
            "active_transient_events": active_transient_events,
            "scheduled_upcoming_events": scheduled_upcoming_events,
            "active_persistent_events": active_persistent_events,
            "persistent_controls": self._persistent_control_rows(tick) if include_ui_details else [],
            "node_event_states": node_states,
            "recent_events": [dict(row) for row in self._recent_events] if include_ui_details else [],
        }
