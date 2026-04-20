from __future__ import annotations

import math

from .pricing_tools import black_scholes_price, forward_from_spot


def intrinsic_value(
    spot: float,
    strike: float,
    maturity: float,
    *,
    rate: float = 0.0,
    dividend_yield: float = 0.0,
    option_type: str = "call",
) -> float:
    discounted_strike = float(strike) * math.exp(-float(rate) * float(maturity))
    discounted_spot = float(spot) * math.exp(-float(dividend_yield) * float(maturity))
    if option_type == "call":
        return max(0.0, discounted_spot - discounted_strike)
    return max(0.0, discounted_strike - discounted_spot)


def implied_volatility_from_price(
    price: float,
    *,
    spot: float,
    strike: float,
    maturity: float,
    rate: float = 0.0,
    dividend_yield: float = 0.0,
    option_type: str = "call",
    lower: float = 1e-4,
    upper: float = 5.0,
    tolerance: float = 1e-8,
    max_iterations: int = 120,
) -> float:
    if maturity <= 0.0:
        return 0.0

    price = max(float(price), 0.0)
    intrinsic = intrinsic_value(
        spot,
        strike,
        maturity,
        rate=rate,
        dividend_yield=dividend_yield,
        option_type=option_type,
    )
    upper_bound = float(spot) * math.exp(-float(dividend_yield) * float(maturity))
    if option_type == "put":
        upper_bound = float(strike) * math.exp(-float(rate) * float(maturity))
    if price <= intrinsic + tolerance:
        return 0.0
    price = min(price, upper_bound)

    low = max(float(lower), 1e-6)
    high = max(float(upper), low + 1e-6)
    for _ in range(max_iterations):
        mid = 0.5 * (low + high)
        mid_price = black_scholes_price(
            spot,
            strike,
            maturity,
            mid,
            rate=rate,
            dividend_yield=dividend_yield,
            option_type=option_type,
        )
        if abs(mid_price - price) <= tolerance:
            return mid
        if mid_price > price:
            high = mid
        else:
            low = mid
    return 0.5 * (low + high)


def forward_moneyness(spot: float, strike: float, maturity: float, *, rate: float = 0.0, dividend_yield: float = 0.0) -> float:
    forward = forward_from_spot(spot, maturity, rate=rate, dividend_yield=dividend_yield)
    return math.log(max(float(strike), 1e-12) / max(float(forward), 1e-12))
