# Implementation alignment against the uploaded documents

This project deliberately implements the **initial milestone** rather than the full mature system.

## Direct alignment to the package index
The package index calls for building **from the inside out** and defines the first release target as:

- one equity
- random Group A trading logic
- adjustable randomness ranges
- price history, logs, and charts

That is the exact live scope implemented here.

## Direct alignment to the system architecture document
Implemented:
- single owner rule
- deterministic clock-first kernel
- typed snapshots between modules
- placeholder modules with stable external contracts

Current module ownership:
- `kernel.py` — global clock and sequencing
- `execution.py` — book state, matching, fills, quote state
- `participants.py` — Group A state, cooldowns, outstanding orders
- `logging.py` — config, event, quote, and warning persistence

## Direct alignment to the single-asset market kernel document
Implemented:
- one tradeable synthetic equity
- user-facing controls for the random process
- adjustable action probability, buy probability, order-size distribution, market-vs-limit ratio, limit offset distribution, cancellation probability, and cooldown distribution
- price history, quote history, trade count, and volume history

The asset remains a **mock equity** with no hidden valuation state.

## Direct alignment to the execution and matching document
Implemented:
- market orders
- limit orders
- cancel requests
- price-time priority
- partial fills
- explicit rejections
- serializable book snapshots

Deferred, by design:
- multi-venue routing
- hidden liquidity
- auctions
- fees
- regulatory venue logic

## Direct alignment to the participant framework document
Implemented:
- a reusable participant policy seam
- a random participant pool
- participant-local state
- post-fill state updates

Deferred, by design:
- structured Group B families
- machine-learning Group C
- human Group D
- richer memory and belief models

## Direct alignment to the logging and visualization document
Implemented:
- configuration log
- order log
- trade log
- quote log
- warning log
- deterministic replay from seed
- browser charts and tables
- exportable raw artifacts

## Check against the reconciliation document
The reconciliation document states that the random participant layer is still the placeholder owner for:
- action probability
- buy probability
- market-order ratio
- order-size distribution
- limit-offset distribution
- cancellation probability
- cooldown timing

This project keeps those controls **strictly inside the participant emission layer**, not inside execution, accounting, quote calculation, or logging. That keeps the current milestone consistent with the reconciliation document.
