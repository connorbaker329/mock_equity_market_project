from __future__ import annotations

import math
from typing import Iterable

from .density_tools import recenter_log_means_to_forward
from .schemas import MixtureDistributionSpec


def normal_cdf(value: float) -> float:
    return 0.5 * (1.0 + math.erf(float(value) / math.sqrt(2.0)))


def forward_from_spot(spot: float, maturity: float, rate: float = 0.0, dividend_yield: float = 0.0) -> float:
    return float(spot) * math.exp((float(rate) - float(dividend_yield)) * float(maturity))


def black_scholes_price(
    spot: float,
    strike: float,
    maturity: float,
    volatility: float,
    *,
    rate: float = 0.0,
    dividend_yield: float = 0.0,
    option_type: str = "call",
) -> float:
    if maturity <= 0.0:
        intrinsic = max(0.0, float(spot) - float(strike))
        return intrinsic if option_type == "call" else max(0.0, float(strike) - float(spot))

    forward = forward_from_spot(spot, maturity, rate=rate, dividend_yield=dividend_yield)
    return black76_price(
        forward=forward,
        strike=strike,
        maturity=maturity,
        volatility=volatility,
        rate=rate,
        option_type=option_type,
    )


def black76_price(
    *,
    forward: float,
    strike: float,
    maturity: float,
    volatility: float,
    rate: float = 0.0,
    option_type: str = "call",
) -> float:
    if maturity <= 0.0:
        intrinsic = max(0.0, float(forward) - float(strike))
        return math.exp(-float(rate) * float(maturity)) * intrinsic if option_type == "call" else math.exp(
            -float(rate) * float(maturity)
        ) * max(0.0, float(strike) - float(forward))

    sigma = max(float(volatility), 1e-9)
    sqrt_t = math.sqrt(float(maturity))
    discounted = math.exp(-float(rate) * float(maturity))
    if abs(float(forward) - float(strike)) <= 1e-12 and sigma <= 1e-9:
        return 0.0
    if sigma <= 1e-9:
        intrinsic = max(0.0, float(forward) - float(strike))
        return discounted * intrinsic if option_type == "call" else discounted * max(0.0, float(strike) - float(forward))
    log_moneyness = math.log(max(float(forward), 1e-12) / max(float(strike), 1e-12))
    variance = sigma * sigma * float(maturity)
    d1 = (log_moneyness + 0.5 * variance) / (sigma * sqrt_t)
    d2 = d1 - sigma * sqrt_t
    if option_type == "call":
        return discounted * (float(forward) * normal_cdf(d1) - float(strike) * normal_cdf(d2))
    return discounted * (float(strike) * normal_cdf(-d2) - float(forward) * normal_cdf(-d1))


def mixture_option_price(
    *,
    spot: float,
    strike: float,
    maturity: float,
    components: Iterable[MixtureDistributionSpec],
    rate: float = 0.0,
    dividend_yield: float = 0.0,
    option_type: str = "call",
) -> float:
    if maturity <= 0.0:
        return black_scholes_price(
            spot,
            strike,
            maturity,
            0.0,
            rate=rate,
            dividend_yield=dividend_yield,
            option_type=option_type,
        )

    forward = forward_from_spot(spot, maturity, rate=rate, dividend_yield=dividend_yield)
    recentered = recenter_log_means_to_forward(components)
    total = 0.0
    for component in recentered:
        component_forward = forward * math.exp(float(component.mean) + float(component.jump_mean))
        component_vol = math.sqrt(
            max(
                1e-12,
                float(component.volatility) ** 2 + float(component.jump_volatility) ** 2,
            )
        )
        total += float(component.weight) * black76_price(
            forward=component_forward,
            strike=strike,
            maturity=maturity,
            volatility=component_vol,
            rate=rate,
            option_type=option_type,
        )
    return float(total)
