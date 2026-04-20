from __future__ import annotations

import math
from typing import Iterable

from .schemas import OptionSurfaceResult


def _atm_index(result: OptionSurfaceResult, maturity: float) -> int:
    forward = float(result.quote_grid.forwards[maturity])
    return min(range(len(result.quote_grid.strikes)), key=lambda idx: abs(float(result.quote_grid.strikes[idx]) - forward))


def build_atm_term_structure_series(result: OptionSurfaceResult) -> list[dict[str, float | bool]]:
    rows: list[dict[str, float | bool]] = []
    maturity_lookup = {float(state.maturity_years): state for state in result.maturities}
    for maturity in result.quote_grid.maturities:
        index = _atm_index(result, maturity)
        atm_call_iv = float(result.quote_grid.call_ivs[maturity][index])
        atm_put_iv = float(result.quote_grid.put_ivs[maturity][index])
        rows.append(
            {
                "maturity": float(maturity),
                "atm_iv": 0.5 * (atm_call_iv + atm_put_iv),
                "forward": float(result.quote_grid.forwards[maturity]),
                "spans_known_event": bool(maturity_lookup[maturity].spans_known_event),
            }
        )
    return rows


def build_skew_series(result: OptionSurfaceResult) -> list[dict[str, float]]:
    rows: list[dict[str, float]] = []
    for maturity in result.quote_grid.maturities:
        forward = float(result.quote_grid.forwards[maturity])
        atm_index = _atm_index(result, maturity)
        left_index = min(range(len(result.quote_grid.strikes)), key=lambda idx: abs(float(result.quote_grid.strikes[idx]) - 0.9 * forward))
        right_index = min(range(len(result.quote_grid.strikes)), key=lambda idx: abs(float(result.quote_grid.strikes[idx]) - 1.1 * forward))
        atm_iv = 0.5 * (
            float(result.quote_grid.call_ivs[maturity][atm_index]) + float(result.quote_grid.put_ivs[maturity][atm_index])
        )
        put_wing = float(result.quote_grid.put_ivs[maturity][left_index])
        call_wing = float(result.quote_grid.call_ivs[maturity][right_index])
        rows.append(
            {
                "maturity": float(maturity),
                "downside_skew": max(0.0, put_wing - atm_iv),
                "upside_skew": max(0.0, call_wing - atm_iv),
                "risk_reversal": call_wing - put_wing,
            }
        )
    return rows


def build_curvature_series(result: OptionSurfaceResult) -> list[dict[str, float]]:
    rows: list[dict[str, float]] = []
    for maturity in result.quote_grid.maturities:
        forward = float(result.quote_grid.forwards[maturity])
        atm_index = _atm_index(result, maturity)
        left_index = min(range(len(result.quote_grid.strikes)), key=lambda idx: abs(float(result.quote_grid.strikes[idx]) - 0.9 * forward))
        right_index = min(range(len(result.quote_grid.strikes)), key=lambda idx: abs(float(result.quote_grid.strikes[idx]) - 1.1 * forward))
        atm_iv = 0.5 * (
            float(result.quote_grid.call_ivs[maturity][atm_index]) + float(result.quote_grid.put_ivs[maturity][atm_index])
        )
        left_iv = float(result.quote_grid.put_ivs[maturity][left_index])
        right_iv = float(result.quote_grid.call_ivs[maturity][right_index])
        rows.append(
            {
                "maturity": float(maturity),
                "curvature": max(0.0, left_iv + right_iv - 2.0 * atm_iv),
            }
        )
    return rows


def build_event_bump_series(result: OptionSurfaceResult) -> list[dict[str, float | bool]]:
    atm_series = build_atm_term_structure_series(result)
    rows: list[dict[str, float | bool]] = []
    previous_atm = None
    for row in atm_series:
        atm_iv = float(row["atm_iv"])
        rows.append(
            {
                "maturity": float(row["maturity"]),
                "atm_iv": atm_iv,
                "atm_change": 0.0 if previous_atm is None else atm_iv - previous_atm,
                "spans_known_event": bool(row["spans_known_event"]),
            }
        )
        previous_atm = atm_iv
    return rows


def monotonicity_checks(result: OptionSurfaceResult) -> dict[str, int]:
    call_violations = 0
    put_violations = 0
    for maturity in result.quote_grid.maturities:
        calls = result.quote_grid.call_prices[maturity]
        puts = result.quote_grid.put_prices[maturity]
        for previous, current in zip(calls, calls[1:], strict=False):
            if float(current) > float(previous) + 1e-8:
                call_violations += 1
        for previous, current in zip(puts, puts[1:], strict=False):
            if float(current) < float(previous) - 1e-8:
                put_violations += 1
    return {
        "call_monotonicity_violations": int(call_violations),
        "put_monotonicity_violations": int(put_violations),
    }


def approximate_no_arbitrage_checks(result: OptionSurfaceResult) -> dict[str, int]:
    convexity_violations = 0
    calendar_violations = 0
    previous_total_variance = None
    for maturity in result.quote_grid.maturities:
        calls = result.quote_grid.call_prices[maturity]
        strikes = result.quote_grid.strikes
        for left, center, right in zip(range(len(strikes) - 2), range(1, len(strikes) - 1), range(2, len(strikes)), strict=False):
            strike_gap_left = float(strikes[center]) - float(strikes[left])
            strike_gap_right = float(strikes[right]) - float(strikes[center])
            if strike_gap_left <= 0.0 or strike_gap_right <= 0.0:
                continue
            second_diff = (
                (float(calls[right]) - float(calls[center])) / strike_gap_right
                - (float(calls[center]) - float(calls[left])) / strike_gap_left
            )
            if second_diff < -1e-6:
                convexity_violations += 1

        atm_row = build_atm_term_structure_series(result)
        current_row = next(row for row in atm_row if float(row["maturity"]) == float(maturity))
        total_variance = float(current_row["atm_iv"]) ** 2 * float(maturity)
        if previous_total_variance is not None and total_variance + 1e-6 < previous_total_variance:
            calendar_violations += 1
        previous_total_variance = total_variance
    return {
        "convexity_violations": int(convexity_violations),
        "calendar_violations": int(calendar_violations),
    }


def surface_smoothness(result: OptionSurfaceResult) -> dict[str, float]:
    max_strike_second_diff = 0.0
    max_term_second_diff = 0.0
    for maturity in result.quote_grid.maturities:
        ivs = result.quote_grid.call_ivs[maturity]
        for idx in range(1, len(ivs) - 1):
            second_diff = abs(float(ivs[idx + 1]) - 2.0 * float(ivs[idx]) + float(ivs[idx - 1]))
            max_strike_second_diff = max(max_strike_second_diff, second_diff)

    atm_series = build_atm_term_structure_series(result)
    for idx in range(1, len(atm_series) - 1):
        second_diff = abs(
            float(atm_series[idx + 1]["atm_iv"]) - 2.0 * float(atm_series[idx]["atm_iv"]) + float(atm_series[idx - 1]["atm_iv"])
        )
        max_term_second_diff = max(max_term_second_diff, second_diff)
    return {
        "max_strike_second_difference": float(max_strike_second_diff),
        "max_term_second_difference": float(max_term_second_diff),
    }


def stress_regime_behavior(result: OptionSurfaceResult) -> dict[str, float | str]:
    stress_premium = max(
        (float(values.get("stress_premium", 0.0) or 0.0) for values in result.decomposition_by_maturity.values()),
        default=0.0,
    )
    return {
        "regime_id": str(result.asset_state.regime_id),
        "max_stress_premium": float(stress_premium),
        "liquidity_fragility": float(result.asset_state.liquidity_state.get("liquidity_fragility", 0.0) or 0.0),
    }


def stability_over_time(results: Iterable[OptionSurfaceResult]) -> dict[str, float]:
    snapshots = list(results)
    if len(snapshots) < 2:
        return {"mean_atm_iv_change": 0.0, "max_atm_iv_change": 0.0}
    changes: list[float] = []
    previous = None
    for result in snapshots:
        atm_series = build_atm_term_structure_series(result)
        atm_average = sum(float(row["atm_iv"]) for row in atm_series) / max(len(atm_series), 1)
        if previous is not None:
            changes.append(abs(atm_average - previous))
        previous = atm_average
    return {
        "mean_atm_iv_change": 0.0 if not changes else float(sum(changes) / len(changes)),
        "max_atm_iv_change": 0.0 if not changes else float(max(changes)),
    }


def compare_surface_results(left: OptionSurfaceResult, right: OptionSurfaceResult) -> dict[str, float]:
    common_maturities = set(left.quote_grid.maturities).intersection(right.quote_grid.maturities)
    common_strikes = set(left.quote_grid.strikes).intersection(right.quote_grid.strikes)
    if not common_maturities or not common_strikes:
        return {"shared_grid_points": 0.0, "call_price_mae": 0.0, "iv_mae": 0.0}

    left_strike_index = {float(strike): idx for idx, strike in enumerate(left.quote_grid.strikes)}
    right_strike_index = {float(strike): idx for idx, strike in enumerate(right.quote_grid.strikes)}
    call_errors: list[float] = []
    iv_errors: list[float] = []
    for maturity in sorted(common_maturities):
        for strike in sorted(common_strikes):
            l_idx = left_strike_index[float(strike)]
            r_idx = right_strike_index[float(strike)]
            call_errors.append(abs(float(left.quote_grid.call_prices[maturity][l_idx]) - float(right.quote_grid.call_prices[maturity][r_idx])))
            iv_errors.append(abs(float(left.quote_grid.call_ivs[maturity][l_idx]) - float(right.quote_grid.call_ivs[maturity][r_idx])))
    return {
        "shared_grid_points": float(len(call_errors)),
        "call_price_mae": 0.0 if not call_errors else float(sum(call_errors) / len(call_errors)),
        "iv_mae": 0.0 if not iv_errors else float(sum(iv_errors) / len(iv_errors)),
    }


def compare_surface_to_realized(
    result: OptionSurfaceResult,
    realized_option_outcomes: dict[tuple[float, float, str], float],
) -> dict[str, float]:
    errors: list[float] = []
    strike_index = {float(strike): idx for idx, strike in enumerate(result.quote_grid.strikes)}
    for (maturity, strike, option_type), realized_value in realized_option_outcomes.items():
        if maturity not in result.quote_grid.maturities or float(strike) not in strike_index:
            continue
        idx = strike_index[float(strike)]
        if option_type == "call":
            model_value = float(result.quote_grid.call_prices[maturity][idx])
        else:
            model_value = float(result.quote_grid.put_prices[maturity][idx])
        errors.append(abs(model_value - float(realized_value)))
    return {
        "matched_realized_points": float(len(errors)),
        "price_mae": 0.0 if not errors else float(sum(errors) / len(errors)),
    }


def run_surface_diagnostics(result: OptionSurfaceResult) -> dict[str, object]:
    return {
        "atm_term_structure": build_atm_term_structure_series(result),
        "skew_by_maturity": build_skew_series(result),
        "curvature_by_maturity": build_curvature_series(result),
        "event_bumps": build_event_bump_series(result),
        "smoothness": surface_smoothness(result),
        "monotonicity": monotonicity_checks(result),
        "no_arbitrage": approximate_no_arbitrage_checks(result),
        "stress_regime": stress_regime_behavior(result),
    }
