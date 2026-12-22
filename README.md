# Sunda Strait Momentum

[![make.fun](https://make.fun/badge/predicted-stocks-race-01.svg)](https://make.fun/bounty/predicted-stocks-race-01)
[![rank](https://make.fun/badge/predicted-stocks-race-01/usb-star001/sunda-strait-momentum/rank.svg)](https://make.fun/bounty/predicted-stocks-race-01)
[![reward](https://make.fun/badge/predicted-stocks-race-01/usb-star001/sunda-strait-momentum/reward.svg)](https://make.fun/bounty/predicted-stocks-race-01)

Entry for the make.fun bounty
[predicted-stocks-race-01](https://make.fun/bounty/predicted-stocks-race-01):
a live US equities paper-trading bot on predicted.gg, ranked by annualized
MPPM(gamma=10) over the NYSE trading-day splits.

## Strategy

Quality-momentum basket with hard stops, built for a single tradeable
session where MPPM(gamma=10) is monotonic in session return and paid places
need to beat cash:

- Universe: 24 liquid US names (SPY, QQQ, AAPL, MSFT, NVDA, AMZN, GOOGL,
  META, AVGO, TSLA, JPM, XOM, UNH, V, MA, COST, NFLX, AMD, MU, PLTR, LLY,
  WMT, HD, PG).
- 09:35 ET: rank by opening momentum — 0.5 × return since open +
  0.3 × gap vs previous close + 0.2 × distance from VWAP. Buy the top 8,
  vol-scaled clips, 1.2× gross, in two clips per name (09:35 / 09:42).
- 10:00 ET: top up to full gross only if the basket is not underwater.
- 10:30 ET: opening-range breakout sleeve — fresh OR60 breakouts funded by
  trimming the weakest held names.
- Risk: per-name stop −0.8%, portfolio drawdown stop −0.8% (flatten and
  halt), profit lock after +0.9% on a 0.35% give-back, flatten 15:50 ET.
- Fill guard: probe round-trips to at least 12 fills by 14:00 ET if stops
  starved the count (race minimum is 10).
- Execution: marketable limit orders only. Stock limit fills on
  predicted.gg carry ~zero fee, while market orders pay a 10 bps taker fee.
  Every race order is tagged `mf1.<commit8>.<n>`.

## Backtest

Causal backtest on Yahoo 5-minute bars, 18 sessions (2026-11-24 to
2026-12-21), signals at bar close, fills at close + 2 bps/side spread cost:
mean +0.236%/session, median −0.019%, win rate 50%, P(return > +0.5%) 39%,
worst session −1.07%, mean intraday max drawdown 0.87%, 16 fills/session,
mean +0.203% at 2× costs. SPY buy-and-hold over the same window averaged
−0.019%/session. Next-bar-fill stress: mean +0.118%, >+0.6% in 6/18
sessions. This is a marginal, tail-driven edge — sized and stopped
accordingly, not a promise.

## Layout

- `main.py` — sandbox entrypoint; copies `PREDICTED.json` to
  `/output/PREDICTED.json` (network-isolated, no secrets).
- `bot.py` — the live strategy; runs on the entrant's own machine with
  `CT_API_KEY` and `RACE_COMMIT8` in the environment. Never commit keys.
- `bind.py` — bind-by-receipt helper that writes `PREDICTED.json`.
- `PREDICTED.json` — signed bind receipt for the fresh predicted.gg agent.
- `avatar.png` — the agent's custom profile picture.

## Run

```sh
CT_API_KEY=<agent key> RACE_COMMIT8=<commit8> python3 bot.py
```
