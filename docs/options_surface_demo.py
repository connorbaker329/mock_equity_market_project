from __future__ import annotations

from market_model import MarketSimulation
from options import generate_option_surfaces


def main() -> None:
    sim = MarketSimulation({"rng_seed": 17, "n_ticks": 0})
    for _ in range(40):
        sim.world_step()

    surfaces = generate_option_surfaces(
        sim,
        maturities=(5, 21, 42, 84),
        strikes=(0.8, 0.9, 1.0, 1.1, 1.2),
        config={
            "rate": 0.01,
            "event_mixture": {
                "mixture_component_limit": 6,
            },
        },
    )

    for asset_id, model_results in surfaces.items():
        print(f"\nAsset: {asset_id}")
        for model_name, result in model_results.items():
            atm_term = result.diagnostics["atm_term_structure"]
            print(f"  Model: {model_name}")
            for row in atm_term:
                maturity_ticks = int(round(float(row['maturity']) * 252.0))
                print(
                    "    "
                    f"{maturity_ticks:>3}t ATM IV={float(row['atm_iv']):.4f} "
                    f"spans_event={bool(row['spans_known_event'])}"
                )


if __name__ == "__main__":
    main()
