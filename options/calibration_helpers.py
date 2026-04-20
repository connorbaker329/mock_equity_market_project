from __future__ import annotations

import math
from typing import Iterable, Sequence


def clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def safe_mean(values: Sequence[float]) -> float:
    if not values:
        return 0.0
    return float(sum(values)) / float(len(values))


def annualize_volatility(raw_std: float, ticks_per_year: float) -> float:
    return max(0.0, float(raw_std)) * math.sqrt(max(float(ticks_per_year), 1e-9))


def safe_stdev(values: Sequence[float]) -> float:
    if len(values) < 2:
        return 0.0
    mean_value = safe_mean(values)
    variance = sum((float(value) - mean_value) ** 2 for value in values) / float(len(values))
    return math.sqrt(max(variance, 0.0))


def safe_skew(values: Sequence[float]) -> float:
    if len(values) < 3:
        return 0.0
    mean_value = safe_mean(values)
    stdev = safe_stdev(values)
    if stdev <= 1e-12:
        return 0.0
    standardized = [((float(value) - mean_value) / stdev) for value in values]
    return safe_mean([value**3 for value in standardized])


def safe_kurtosis(values: Sequence[float]) -> float:
    if len(values) < 4:
        return 0.0
    mean_value = safe_mean(values)
    stdev = safe_stdev(values)
    if stdev <= 1e-12:
        return 0.0
    standardized = [((float(value) - mean_value) / stdev) for value in values]
    return safe_mean([value**4 for value in standardized]) - 3.0


def smooth_volatility_anchor(
    realized_vol: float,
    longer_window_vol: float,
    volatility_state: float,
    *,
    minimum_vol: float,
    maximum_vol: float,
) -> float:
    blended = 0.55 * float(realized_vol) + 0.35 * float(longer_window_vol) + 0.10 * float(volatility_state)
    return clamp(blended, minimum_vol, maximum_vol)


def maturity_label(maturity_years: float, ticks_per_year: float) -> str:
    maturity_ticks = float(maturity_years) * max(float(ticks_per_year), 1e-9)
    rounded_ticks = int(round(maturity_ticks))
    if rounded_ticks <= 1:
        return "1t"
    return f"{rounded_ticks}t"


def resolve_maturity_grid(
    maturities: Iterable[float] | None,
    *,
    default_maturity_ticks: Sequence[int],
    ticks_per_year: float,
) -> tuple[float, ...]:
    if maturities is None:
        return tuple(float(value) / float(ticks_per_year) for value in default_maturity_ticks)

    resolved: list[float] = []
    for raw_value in maturities:
        value = float(raw_value)
        if value <= 0.0:
            continue
        resolved.append(value / float(ticks_per_year) if value > 3.0 else value)
    if not resolved:
        return tuple(float(value) / float(ticks_per_year) for value in default_maturity_ticks)
    return tuple(sorted(set(resolved)))


def resolve_strike_grid(
    strikes: Iterable[float] | None,
    *,
    spot: float,
    default_strike_multipliers: Sequence[float],
) -> tuple[float, ...]:
    if strikes is None:
        return tuple(sorted(float(spot) * float(multiplier) for multiplier in default_strike_multipliers))

    values = [float(value) for value in strikes if float(value) > 0.0]
    if not values:
        return tuple(sorted(float(spot) * float(multiplier) for multiplier in default_strike_multipliers))
    if max(values) <= 3.0:
        values = [float(spot) * value for value in values]
    return tuple(sorted(set(values)))
