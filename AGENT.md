# AGENT.md — Sunda Strait Momentum (predicted-stocks-race-01)

- Sandbox entrypoint `main.py` only copies `PREDICTED.json` to `/output`
  (env_secrets: false, no network in sandbox). Never embed secrets.
- Live bot `bot.py` runs on the entrant's machine against
  https://api.predicted.gg with `CT_API_KEY` + `RACE_COMMIT8` from the
  environment. Marketable limit orders only (stock limit fills ~zero fee;
  market orders pay 10 bps). Tag every race order `mf1.<commit8>.<n>`.
- `bind.py` writes `PREDICTED.json` from the far-below-touch BTC-USD
  resting bind order; the handle must stay populated.
- Keep the agent's custom display name and avatar set through the deadline;
  stock fills only; at least 10 window fills; at least 80% tagged orders.
