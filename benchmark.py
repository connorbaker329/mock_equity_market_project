from __future__ import annotations

from statistics import mean

from market_model import MarketSimulation


def run_once(config: dict) -> dict:
    sim = MarketSimulation(config)
    sim.run()
    history = sim.current_state()["history"]
    volumes = [row["volume"] for row in history]
    prices = [row["last_price"] for row in history]
    returns = []
    for left, right in zip(prices[:-1], prices[1:], strict=True):
        returns.append((right - left) / left if left else 0.0)
    realized_vol = (sum(r * r for r in returns) / max(1, len(returns))) ** 0.5
    return {
        "avg_volume": mean(volumes) if volumes else 0.0,
        "realized_vol": realized_vol,
    }


def benchmark() -> None:
    base = {
        "rng_seed": 11,
        "n_ticks": 300,
        "action_probability": 0.12,
        "limit_offset_distribution": {"kind": "normal_abs", "params": {"mean": 0.35, "std": 0.15, "min": 0.05, "max": 1.0}},
    }
    high_action = dict(base)
    high_action["action_probability"] = 0.28

    narrow_offsets = dict(base)
    wide_offsets = dict(base)
    wide_offsets["limit_offset_distribution"] = {
        "kind": "normal_abs",
        "params": {"mean": 0.9, "std": 0.4, "min": 0.05, "max": 3.0},
    }

    base_result = run_once(base)
    high_action_result = run_once(high_action)
    narrow_result = run_once(narrow_offsets)
    wide_result = run_once(wide_offsets)

    print("Baseline:", base_result)
    print("Higher action probability:", high_action_result)
    print("Narrow offsets:", narrow_result)
    print("Wide offsets:", wide_result)
    print("Volume rises with higher action probability:", high_action_result["avg_volume"] > base_result["avg_volume"])
    print("Volatility rises with wider limit offsets:", wide_result["realized_vol"] > narrow_result["realized_vol"])


if __name__ == "__main__":
    benchmark()
