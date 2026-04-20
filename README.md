# Mock Equity Market Kernel

A local browser app and Python simulation package for experimenting with a synthetic equity market. The kernel runs a deterministic tick loop with a price-time-priority order book, configurable random participants, event propagation across a market hierarchy, microstructure overlays, and dashboard analytics for options surfaces, short interest, PRV, and rates.

This is a mock market research sandbox. It is not a live trading system and does not model real securities, broker routing, regulation, fees, or investor behavior.

## Controls and parameter workflow

Use the top toolbar to run the simulation:

- `Start Realtime` begins the background tick loop.
- `Pause` stops realtime mode without resetting state.
- `Step 1` and `Step 10` advance the model manually.
- `Run Remaining` advances to the configured `n_ticks` limit. If `n_ticks` is `0`, the run is continuous.
- `Reset` rebuilds the simulation from the current form values.
- `Export Latest Logs` writes CSV/JSON artifacts under `outputs/`.
- `Save Preset` and `Load Saved Preset` store and restore the current browser-local configuration.

Most numeric controls can be edited while the simulation is paused or running, but structural changes only affect the model after `Reset`. This includes participant counts, hierarchy size, event settings, distribution parameters, microstructure settings, adaptive-order settings, and performance tracking.

To add or update parameters in code:

1. Add the field and validation rule in `market_model/config.py`.
2. Use the new value where the model logic lives, usually in `market_model/_kernel_impl.py`, `market_model/participants.py`, `market_model/events.py`, or `market_model/microstructure.py`.
3. If the parameter should be editable in the browser, add the control in `web/index.html`, read/write it in `web/app.js`, and include it in the config payload sent to `/api/reset`.
4. Add or update tests in `tests/` for config round-tripping and the behavior the parameter controls.

## Quick start

Requirements:

- Python 3.10+
- `numpy` from `requirements.txt`

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python app.py
```

Open:

```text
http://127.0.0.1:8000
```

The default server host and port are defined in `app.py`.

## Browser workflow

1. Choose a market size when the app opens. Larger hierarchies and asset counts produce richer dashboards but slower ticks.
2. Use `Start Realtime`, `Pause`, `Step 1`, `Step 10`, or `Run Remaining` to advance the simulation.
3. Adjust tick speed while realtime mode is running.
4. Edit the configuration, distribution, event, hierarchy, liquidity, and performance controls. Most changes apply after `Reset`.
5. Use `Save Preset` and `Load Saved Preset` to store a browser-local configuration.
6. Use `Export Latest Logs` to write the current run artifacts under `outputs/`.

`n_ticks = 0` means continuous mode. Positive `n_ticks` gives a bounded run with a finite remaining tick count.

## What is implemented

- Synthetic equity assets arranged in a configurable market, sector, industry, and asset hierarchy.
- Random participant pools with configurable action probability, side bias, market-vs-limit mix, adaptive order mix, cancellation probability, order sizes, offsets, and cooldowns.
- Market, limit, adaptive, and cancel order intents.
- Single-venue order book matching with price-time priority, partial fills, explicit rejections, quote snapshots, and order/trade/cancel logs.
- Random, scheduled, transient, expected, surprise, and persistent event effects.
- Event propagation, lagged parent feedback, and cross-asset relationship state.
- Microstructure diagnostics for momentum, crowding, stress, holding cost, liquidity fragility, reserve liquidity, and squeeze risk.
- Browser dashboards for prices, volume, event state, hierarchy health, modifier diagnostics, book depth, recent trades, warnings, options surfaces, short-interest proxies, PRV, rates, consistency, and performance.
- Optional per-stage performance tracking with flat summaries, nested profiles, flamegraph-shaped JSON, and Chrome/Perfetto trace JSON.

Current modeling boundary:

- Participant behavior is still owned by the configurable random participant pool. Richer institutional, ML, or human agent families are not implemented.
- Fundamentals, news, macro, and admin layers are placeholder modules with stable interfaces.
- Options, short interest, PRV, and rates are analytics derived from simulated state. They are not separately traded products inside the matching engine.

## API endpoints

The browser talks to the local HTTP server in `app.py`.

```text
GET  /api/default-config
GET  /api/state
GET  /api/delta?since_tick=<tick>&focus_node_id=<id>&focus_asset_id=<id>
POST /api/reset
POST /api/step
POST /api/runtime
POST /api/event-trigger
POST /api/analytics
POST /api/export
```

Useful request shapes:

```json
{"steps": 10}
```

```json
{"command": "start", "ticks_per_second": 5}
```

```json
{"command": "pause"}
```

```json
{"definition_id": "persistent.example", "node_id": "asset.mock"}
```

## Programmatic usage

```python
from market_model import MarketSimulation

sim = MarketSimulation({"rng_seed": 17, "n_ticks": 100})
state = sim.run()
export_dir = sim.export_run()

print(state["tick"], export_dir)
```

Options-surface generation can also be used directly:

```python
from market_model import MarketSimulation
from options import generate_option_surfaces

sim = MarketSimulation({"rng_seed": 17, "n_ticks": 0})
sim.run(steps=40)

surfaces = generate_option_surfaces(
    sim,
    maturities=(5, 21, 42, 84),
    strikes=(0.8, 0.9, 1.0, 1.1, 1.2),
)
```

## Benchmark and demos

Run the simple sensitivity benchmark:

```powershell
python benchmark.py
```

It compares baseline behavior against higher participant action probability and wider limit offsets.

Run the options surface demo:

```powershell
python docs\options_surface_demo.py
```

## Tests

`pytest` is not pinned in `requirements.txt`, so install it in your environment if needed:

```powershell
python -m pip install pytest
python -m pytest -q
```

## Exported artifacts

Use `Export Latest Logs` in the UI or call `POST /api/export`. Each export is written to:

```text
outputs/run_YYYYMMDDTHHMMSSZ/
```

Files:

- `configuration.json` - run config and placeholder-module flags.
- `orders.csv` - submitted order intents.
- `trades.csv` - fills.
- `cancels.csv` - cancelled orders.
- `quotes.csv` - quote snapshots and participant summary state.
- `microstructure.csv` - per-tick microstructure and distribution-overlay diagnostics.
- `performance.csv` - flat per-tick timing summary when performance tracking is enabled.
- `performance_profiles.json` - nested per-tick timing profiles.
- `performance_flamegraph.json` - flamegraph-shaped timing payload.
- `performance_trace.json` - Chrome/Perfetto trace-event JSON.
- `warnings.csv` - rejected orders and warnings.
- `tick_log.json` - tick-level statistics and participant state.
- `consistency.json` - basic export consistency checks.

## Project layout

```text
mock_equity_market_project/
|-- app.py                  # Local HTTP server and simulation controller
|-- benchmark.py            # Simple parameter sensitivity benchmark
|-- requirements.txt
|-- market_model/           # Core simulation kernel, config, order book, events, hierarchy, logging
|-- options/                # Option surface, pricing, IV, density, and calibration helpers
|-- web/                    # Browser UI
|-- tests/                  # Simulation, microstructure, analytics, and options tests
|-- docs/                   # Alignment notes and small demos
`-- outputs/                # Generated run exports
```
