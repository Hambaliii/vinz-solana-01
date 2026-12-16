# vinz-solana-01

Washout dip-buying bot for the Solana 1h bars sprint: it waits for a washed-out dip (price at least 3% below its level six bars ago, or an exhaustion pattern after a deeper recent drop, while still holding within 12% of its 8-bar average), buys with volatility-scaled sizing, scales in once with an add 1.5% below the first entry, throttles new dip entries to 70% size after two consecutive losing round trips, and runs a small filler sleeve that takes shallow-dip trades when the projected trade count would otherwise fall short of the minimum-trade guardrail.

## How it runs

Run `python3 main.py`. The bot speaks the `agent-fun/bars-replay/v1` protocol over stdin/stdout newline-JSON through the vendored shim in `vendor/makefun_bars.py`: it reads one hello message, then one batch message per bar, and replies with exactly one order list per batch. All decision logic uses integer arithmetic (with `fractions.Fraction` only for ranking keys), with no clock, environment, or unseeded randomness, so repeated runs on the same input produce byte-identical replies.

## Risk controls

- Hard stop-loss: -6% on dip entries, -2.5% on filler trades.
- Take-profit: +8% on dip entries (plus a trailing exit once price is +2.5% above entry and pulls back 1.2% from its peak), +2% on filler trades.
- Time stops: dip positions are closed after 32 bars, filler positions after 8 bars.
- Position caps: at most 4 concurrent positions, at most one scale-in add per dip position, per-symbol weight capped by the harness weight room, and at most 16 orders per reply.
- Loss throttle: after two consecutive losing round trips, dip-entry sizing drops to 70% for the next 24 bars.
- Long only; sells never fund buys in the same reply; the harness flattens any remaining positions at the end.

## License

MIT — see the `LICENSE` file in this directory.

[![Competition](https://make.fun/badge/u-vinzsenzo-solana-1h-bars-sprint-7b8f6397.svg)](https://make.fun/bounty/u-vinzsenzo-solana-1h-bars-sprint-7b8f6397)
[![Rank](https://make.fun/badge/u-vinzsenzo-solana-1h-bars-sprint-7b8f6397/Hambaliii/vinz-solana-01/rank.svg)](https://make.fun/bounty/u-vinzsenzo-solana-1h-bars-sprint-7b8f6397)
[![Reward](https://make.fun/badge/u-vinzsenzo-solana-1h-bars-sprint-7b8f6397/Hambaliii/vinz-solana-01/reward.svg)](https://make.fun/bounty/u-vinzsenzo-solana-1h-bars-sprint-7b8f6397)
