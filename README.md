# Washout Scale-In Dip Buyer

[![make.fun · u-vinzsenzo-solana-1h-bars-sprint-7b8f6397](https://make.fun/badge/u-vinzsenzo-solana-1h-bars-sprint-7b8f6397.svg)](https://make.fun/bounty/u-vinzsenzo-solana-1h-bars-sprint-7b8f6397?utm_source=github&utm_medium=readme&utm_campaign=u-vinzsenzo-solana-1h-bars-sprint-7b8f6397)
[![rank](https://make.fun/badge/u-vinzsenzo-solana-1h-bars-sprint-7b8f6397/Hambaliii/vinz-solana-01/rank.svg)](https://make.fun/bounty/u-vinzsenzo-solana-1h-bars-sprint-7b8f6397/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-vinzsenzo-solana-1h-bars-sprint-7b8f6397)
[![reward](https://make.fun/badge/u-vinzsenzo-solana-1h-bars-sprint-7b8f6397/Hambaliii/vinz-solana-01/reward.svg)](https://make.fun/bounty/u-vinzsenzo-solana-1h-bars-sprint-7b8f6397?utm_source=github&utm_medium=readme&utm_campaign=u-vinzsenzo-solana-1h-bars-sprint-7b8f6397)

Bounty: https://make.fun/bounty/u-vinzsenzo-solana-1h-bars-sprint-7b8f6397

This bot buys hourly dips in Solana-ecosystem assets. An entry needs a real six-hour dip — the latest close at least 3% below where it stood six bars ago, or a deeper five-percent washout in the last few bars that has stopped making new lows — and it must pass a washout filter that keeps the price within 12% of its twelve-hour average, so it never catches a market in free fall. When several symbols qualify at once, the deepest relative dip gets the slot first, up to four open positions sized at 12.5% of capital each.

If a position falls a further 2.5% below its first entry, the bot scales in once with a second tranche of the same size, blending the entry price down instead of panic-selling the first sign of weakness. Exits are mechanical: a hard stop at −6%, a take-profit at +8%, a trailing stop that arms once the trade is up 2.5% and exits 1.2% below the peak, and a 48-hour maximum hold so no position drifts forever.

A small filler sleeve runs alongside the main strategy: if the run is past its early phase and the projected trade count is still below the minimum, it takes a modest 12%-of-capital position in the weakest recent symbol and exits it quickly on a +1.5% gain, a −2.5% loss, or after eight hours. Every decision is made with deterministic integer-only arithmetic — no clocks, no randomness, no floating point — and the bot talks to the replay harness through the vendored SDK shim in `vendor/`, so identical input always produces byte-identical orders.
