from __future__ import annotations

import math
from typing import Iterable

from .schemas import MixtureDistributionSpec


def normalize_mixture_weights(
    components: Iterable[MixtureDistributionSpec],
) -> tuple[MixtureDistributionSpec, ...]:
    rows = [component for component in components if float(component.weight) > 0.0]
    total_weight = sum(float(component.weight) for component in rows)
    if total_weight <= 0.0:
        return ()
    return tuple(
        MixtureDistributionSpec(
            component_id=component.component_id,
            weight=float(component.weight) / total_weight,
            mean=float(component.mean),
            volatility=float(component.volatility),
            jump_mean=float(component.jump_mean),
            jump_volatility=float(component.jump_volatility),
            is_event_scenario=bool(component.is_event_scenario),
            source=str(component.source),
            metadata=dict(component.metadata),
        )
        for component in rows
    )


def recenter_log_means_to_forward(
    components: Iterable[MixtureDistributionSpec],
) -> tuple[MixtureDistributionSpec, ...]:
    normalized = normalize_mixture_weights(components)
    if not normalized:
        return ()
    average_factor = sum(
        float(component.weight) * math.exp(float(component.mean) + float(component.jump_mean))
        for component in normalized
    )
    if average_factor <= 0.0:
        return normalized
    shift = math.log(average_factor)
    return tuple(
        MixtureDistributionSpec(
            component_id=component.component_id,
            weight=float(component.weight),
            mean=float(component.mean) - shift,
            volatility=float(component.volatility),
            jump_mean=float(component.jump_mean),
            jump_volatility=float(component.jump_volatility),
            is_event_scenario=bool(component.is_event_scenario),
            source=str(component.source),
            metadata=dict(component.metadata),
        )
        for component in normalized
    )


def mixture_tail_balance(components: Iterable[MixtureDistributionSpec]) -> dict[str, float]:
    normalized = normalize_mixture_weights(components)
    downside = 0.0
    upside = 0.0
    event_weight = 0.0
    for component in normalized:
        net_shift = float(component.mean) + float(component.jump_mean)
        if net_shift < 0.0:
            downside += float(component.weight) * abs(net_shift)
        else:
            upside += float(component.weight) * net_shift
        if component.is_event_scenario:
            event_weight += float(component.weight)
    return {
        "downside_shift": float(downside),
        "upside_shift": float(upside),
        "event_weight": float(event_weight),
    }
