from __future__ import annotations

import math
from typing import Any

import numpy as np

from .config import DistributionSpec


def _clip_int(value: int, low: int | None, high: int | None) -> int:
    if low is not None:
        value = max(low, value)
    if high is not None:
        value = min(high, value)
    return value


def _clip_float(value: float, low: float | None, high: float | None) -> float:
    if low is not None:
        value = max(low, value)
    if high is not None:
        value = min(high, value)
    return value


def _normalized_kind(kind: str) -> str:
    lowered = str(kind).strip().lower()
    aliases = {
        "uniform": "uniform_float",
        "power": "power_float",
        "weibull": "weibull_float",
        "webull": "weibull_float",
        "webull_float": "weibull_float",
        "webull_int": "weibull_int",
    }
    return aliases.get(lowered, lowered)


def _shape_bias_factor(params: dict[str, Any], context: dict[str, Any] | None) -> float:
    if context is None:
        return 1.0

    side = str(context.get("side", "")).lower()
    if side not in {"buy", "sell"}:
        return 1.0

    skew_strength = float(params.get("buy_probability_skew", 0.0) or 0.0)
    if skew_strength == 0:
        return 1.0

    buy_probability = float(context.get("buy_probability", 0.5) or 0.5)
    buy_bias = max(-0.49, min(0.49, buy_probability - 0.5))
    side_sign = -1.0 if side == "buy" else 1.0
    return math.exp(side_sign * 2.0 * buy_bias * skew_strength)


def _effective_shape(base_shape: float, params: dict[str, Any], context: dict[str, Any] | None, invert_bias: bool = False) -> float:
    shape = max(base_shape, 1e-6)
    factor = _shape_bias_factor(params, context)
    if invert_bias:
        factor = 1.0 / max(factor, 1e-9)
    return max(0.05, min(25.0, shape * factor))


def _sample_uniform_int(params: dict[str, Any], rng: np.random.Generator) -> int:
    low = int(params.get("low", 0))
    high = int(params.get("high", low))
    if high < low:
        low, high = high, low
    return int(rng.integers(low, high + 1))


def _sample_uniform_float(params: dict[str, Any], rng: np.random.Generator) -> float:
    low = float(params.get("low", 0.0))
    high = float(params.get("high", low))
    if high < low:
        low, high = high, low
    return float(rng.uniform(low, high))


def _sample_power(params: dict[str, Any], rng: np.random.Generator, context: dict[str, Any] | None) -> float:
    low = float(params.get("low", 0.0))
    high = float(params.get("high", low))
    if high < low:
        low, high = high, low
    alpha = _effective_shape(float(params.get("alpha", params.get("shape", 1.0)) or 1.0), params, context)
    return low + (high - low) * float(rng.power(alpha))


def _sample_weibull(params: dict[str, Any], rng: np.random.Generator, context: dict[str, Any] | None) -> float:
    low = float(params.get("low", 0.0))
    shape = _effective_shape(float(params.get("shape", params.get("alpha", 1.0)) or 1.0), params, context, invert_bias=True)
    scale = max(float(params.get("scale", 1.0) or 1.0), 1e-9)
    value = low + scale * float(rng.weibull(shape))
    return _clip_float(value, low, params.get("max"))


def sample(spec: DistributionSpec, rng: np.random.Generator, context: dict[str, Any] | None = None) -> float | int:
    kind = _normalized_kind(spec.kind)
    params: dict[str, Any] = spec.params

    if kind == "uniform_int":
        return _sample_uniform_int(params, rng)

    if kind == "poisson_int":
        lam = max(float(params.get("lam", 1.0)), 0.0)
        value = int(rng.poisson(lam))
        return _clip_int(value, params.get("min"), params.get("max"))

    if kind == "normal_abs":
        mean = float(params.get("mean", 0.0))
        std = max(float(params.get("std", 1.0)), 1e-9)
        value = abs(float(rng.normal(mean, std)))
        return _clip_float(value, params.get("min"), params.get("max"))

    if kind == "uniform_float":
        return _sample_uniform_float(params, rng)

    if kind == "power_int":
        value = _sample_power(params, rng, context)
        return _clip_int(int(round(value)), params.get("low"), params.get("high"))

    if kind == "power_float":
        return _sample_power(params, rng, context)

    if kind == "weibull_int":
        value = _sample_weibull(params, rng, context)
        return _clip_int(int(round(value)), params.get("low"), params.get("max"))

    if kind == "weibull_float":
        return _sample_weibull(params, rng, context)

    if kind == "choice":
        choices = list(params.get("choices", []))
        if not choices:
            raise ValueError("choice distribution requires non-empty choices")
        weights = params.get("weights")
        if weights is None:
            return choices[int(rng.integers(0, len(choices)))]
        probs = np.asarray(weights, dtype=float)
        probs = probs / probs.sum()
        return rng.choice(choices, p=probs).item()

    raise ValueError(f"Unsupported distribution kind: {kind}")


def sample_int(spec: DistributionSpec, rng: np.random.Generator, minimum: int = 0, context: dict[str, Any] | None = None) -> int:
    value = sample(spec, rng, context=context)
    if isinstance(value, float):
        value = int(round(value))
    return max(minimum, int(value))
