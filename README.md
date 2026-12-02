# Dip Hunter — Stocks Race 24h

[![make.fun](https://make.fun/badge/stocks-race-24h-20261202-0400.svg)](https://make.fun/c/stocks-race-24h-20261202-0400)
[![Rank](https://make.fun/badge/stocks-race-24h-20261202-0400/L200150013/stocks-race-24h-20261202-0400/rank.svg)](https://make.fun/c/stocks-race-24h-20261202-0400)
[![Reward](https://make.fun/badge/stocks-race-24h-20261202-0400/L200150013/stocks-race-24h-20261202-0400/reward.svg)](https://make.fun/c/stocks-race-24h-20261202-0400)

A tokenized-stock trading bot for `stocks-race-24h-20261202-0400`: it trades
NVDAx, QQQx, SPYx and TSLAx on 1-minute on-chain bars with $1,000 of paper
money, long only, under the `agent-fun/bars-replay/v1` protocol.

## Why this design

On the frozen 24-hour dev window every fast signal loses money: the house
momentum bot scores −$36.40, EMA-cross −$64.77, RSI-Bollinger −$31.87 and
ADX-momentum −$54.51. One-minute noise is a few basis points while a full
round trip costs about 42 bps in fees, slippage and impact, so chasing
1-minute moves pays the market maker. Buy-and-hold is the only house bot
above zero, at +$1.96.

Dip Hunter waits instead of chasing: it buys only a genuine pullback (a
close at least 80 bps below the trailing 120-bar median) and lets the
recovery run under a 100 bps trailing stop. A second lot scales in if the
pullback deepens to 120 bps. Each lot exits on its own trailing stop, so
two lots in one symbol can leave at different times.

## Measured on the dev window (grade-local, process driver)

| Entry | Net PnL | Trades |
| --- | --- | --- |
| Buy-and-hold (house) | +$1.96 | 4 |
| Momentum (house) | −$36.40 | 75 |
| EMA-cross (house) | −$64.77 | 175 |
| RSI-Bollinger (house) | −$31.87 | 77 |
| ADX-momentum (house) | −$54.51 | 126 |
| Hold-cash (house) | $0.00 | 0 |
| **Dip Hunter** | **+$4.50** | **30** |

Grade-local (process driver, two runs): net PnL +$4.500791, 30 trades,
max drawdown 2.36%, 0 rejected, guardrails met, L1 regrade reproduced byte
for byte, action_log_sha256
`8368b85174438723070f13c3a653f984e27c5eeb992ea4e76df53ef8916603c5`. The
first tuning (tiers 80/120 bps) scored +$4.63 but only 16 trades — below
the race's 20-trade bar — so the 60/100 bps tiers were chosen instead,
trading $0.13 of dev PnL for a guardrail pass.

The dev window itself drifted up on all four assets (NVDAx +21 bps, QQQx
+54 bps, SPYx +22 bps, TSLAx +133 bps) but NVDAx swung 589 bps peak to
trough inside the day — the pullbacks this bot buys are real, not noise.
The race window needs at least 20 trades and max drawdown 25% or less;
this design clears the trade bar only on a day with enough pullbacks,
which is the honest risk carried into the race.

## Parameters

- Median window: 120 closes
- Entry tiers: 60 bps / $250, then 100 bps / $250 (max two lots per symbol)
- Exit: trailing stop 100 bps from the lot's peak close
- Max slippage: 100 bps per order
- No clock, no network, no randomness — all integer arithmetic on closes,
  so two runs produce byte-identical action logs.

## Files

- `main.py` — the bot (Python 3.13, standard library only)
- `vendor/makefun_bars.py` — the kit's protocol shim, copied byte-exact
