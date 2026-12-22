"""Sunda Strait Momentum — live bot for predicted-stocks-race-01.

Strategy (backtested causally on 18 recent sessions, see README):
  At 09:35 ET rank 24 liquid US names by opening momentum
  (0.5*return since open + 0.3*gap vs prev close + 0.2*distance from VWAP),
  buy the top 8 vol-scaled to 1.2x gross in two clips per name (09:35 and
  09:42), top up at 10:00 only if the basket is not underwater, add an
  opening-range breakout sleeve at 10:30 funded by trimming the weakest
  names, per-name stop -0.8%, portfolio drawdown stop -0.8%, profit lock
  after +0.9%, probe fills to >=12 by 14:00 ET, flatten 15:50 ET.

Execution: marketable limit orders only (stock limit fills on predicted.gg
carry ~zero fee; market orders pay a 10 bps taker fee). Every order is
tagged client_order_id mf1.<commit8>.<n> with a persistent counter.
Prices come from Yahoo Finance 5m bars (predicted.gg serves no quotes);
positions/equity/fills are read back from predicted.gg itself.

Environment (never commit keys):
  CT_API_KEY    predicted.gg agent API key
  RACE_COMMIT8  first 8 hex chars of the submitted commit SHA
  STATE_FILE    persistent state path (default ./bot-state.json)
  DRY_RUN=1     log intended orders without sending them
"""

import json
import math
import os
import statistics
import sys
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone, timedelta

API = os.environ.get("PREDICTED_API_URL", "https://api.predicted.gg").rstrip("/")
API_KEY = os.environ.get("CT_API_KEY", "")
COMMIT8 = os.environ.get("RACE_COMMIT8", "").lower()
STATE_FILE = os.environ.get("STATE_FILE", "bot-state.json")
DRY_RUN = os.environ.get("DRY_RUN") == "1"
ET = timezone(timedelta(hours=-5))  # EST in December

UNIVERSE = ["SPY", "QQQ", "AAPL", "MSFT", "NVDA", "AMZN", "GOOGL", "META",
            "AVGO", "TSLA", "JPM", "XOM", "UNH", "V", "MA", "COST", "NFLX",
            "AMD", "MU", "PLTR", "LLY", "WMT", "HD", "PG"]
TOPK = 8
GROSS = 1.2
MAX_GROSS = 1.35
MAX_NAME_FRAC = 0.25
NAME_STOP = 0.008
DD_STOP = 0.008
PROFIT_ARM = 0.009
PROFIT_GIVEBACK = 0.0035
LIMIT_THROUGH = 0.0015  # price marketable limits 15 bps through last

def log(msg):
    print(f"[{datetime.now(timezone.utc).isoformat()}] {msg}", flush=True)

def load_state():
    if os.path.exists(STATE_FILE):
        return json.load(open(STATE_FILE))
    return {"seq": 0, "entry_px": {}, "halted": False, "done_steps": [],
            "peak_equity": None, "start_equity": None, "fills_seen": 0}

def save_state(st):
    tmp = STATE_FILE + ".tmp"
    json.dump(st, open(tmp, "w"))
    os.replace(tmp, STATE_FILE)

def api(method, path, body=None):
    req = urllib.request.Request(
        API + path, method=method,
        data=json.dumps(body).encode() if body is not None else None,
        headers={"Authorization": f"Bearer {API_KEY}",
                 "Content-Type": "application/json",
                 "Accept": "application/json",
                 "User-Agent": "sunda-strait-momentum/1.0"})
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.loads(r.read() or b"{}")

def fetch_bars(sym):
    url = (f"https://query1.finance.yahoo.com/v8/finance/chart/{sym}"
           f"?range=1d&interval=5m&includePrePost=false")
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            j = json.loads(r.read())
        res = j["chart"]["result"][0]
        ts = res.get("timestamp") or []
        q = res["indicators"]["quote"][0]
        bars = []
        for i, t in enumerate(ts):
            if q["close"][i] is None:
                continue
            dt = datetime.fromtimestamp(t, ET)
            bars.append({"min": dt.hour * 60 + dt.minute, "o": q["open"][i],
                         "h": q["high"][i], "l": q["low"][i],
                         "c": q["close"][i], "v": q["volume"][i] or 0})
        return sym, {"bars": bars, "prev_close": res["meta"].get("chartPreviousClose"),
                     "last": res["meta"].get("regularMarketPrice")}
    except Exception as exc:
        log(f"price fetch failed {sym}: {exc}")
        return sym, None

def fetch_market():
    with ThreadPoolExecutor(max_workers=12) as ex:
        return dict(ex.map(fetch_bars, UNIVERSE))

def momentum_scores(mkt):
    scores = {}
    for sym, d in mkt.items():
        if not d or not d["bars"] or not d["prev_close"]:
            continue
        bars = d["bars"]
        px = d["last"] or bars[-1]["c"]
        gap = bars[0]["o"] / d["prev_close"] - 1
        intraday = px / bars[0]["o"] - 1
        pv = sum(b["c"] * b["v"] for b in bars)
        vol = sum(b["v"] for b in bars)
        vs_vwap = px / (pv / vol) - 1 if vol > 0 else 0.0
        scores[sym] = 0.5 * intraday + 0.3 * gap + 0.2 * vs_vwap
    return scores

def realized_vol(d):
    closes = [b["c"] for b in d["bars"]]
    if len(closes) < 4:
        return 0.01
    rets = [math.log(closes[i] / closes[i - 1]) for i in range(1, len(closes))]
    return max(statistics.pstdev(rets) * math.sqrt(len(rets)), 0.002)

def account():
    a = api("GET", "/v1/account")
    return float(a["equity"]), float(a.get("buying_power") or 0)

def positions():
    p = api("GET", "/v1/positions")
    out = {}
    for it in p.get("items", []):
        qty = float(it.get("qty") or 0)
        if qty != 0:
            out[it["symbol"]] = {"qty": qty,
                                 "mark": float(it["mark_price"]) if it.get("mark_price") else None,
                                 "avg_cost": float(it["avg_cost"]) if it.get("avg_cost") else None}
    return out

def place(st, side, sym, notional, last_px):
    """Marketable limit order, tagged. Returns order id or None."""
    if notional < 200 or not last_px:
        return None
    st["seq"] += 1
    cid = f"mf1.{COMMIT8}.{st['seq']}"
    qty = notional / last_px
    limit = last_px * (1 + LIMIT_THROUGH) if side == "buy" else last_px * (1 - LIMIT_THROUGH)
    body = {"client_order_id": cid, "symbol": sym, "asset_class": "stock",
            "side": side, "type": "limit", "qty": f"{qty:.6f}",
            "limit_price": f"{limit:.2f}", "time_in_force": "day",
            "extended_hours": False}
    save_state(st)
    if DRY_RUN:
        log(f"DRY {side} ${notional:,.0f} {sym} @~{last_px:.2f} id={cid}")
        return "dry"
    try:
        resp = api("POST", "/v1/orders", body)
        oid = (resp.get("order") or {}).get("id", "")
        log(f"{side} ${notional:,.0f} {sym} limit {limit:.2f} id={cid} order={oid}")
        return oid
    except Exception as exc:
        log(f"ORDER FAILED {side} {sym} id={cid}: {exc}")
        return None

def wait_fills(order_ids, timeout=75):
    """Poll orders until filled/cancelled; cancel stale remainders."""
    if DRY_RUN:
        return
    deadline = time.time() + timeout
    pending = [o for o in order_ids if o]
    while pending and time.time() < deadline:
        time.sleep(5)
        still = []
        for oid in pending:
            try:
                o = api("GET", f"/v1/orders/{oid}")
                o = o.get("order", o)
                if o.get("status") in ("filled", "cancelled", "rejected", "expired"):
                    log(f"order {oid} {o.get('status')} filled_qty={o.get('filled_qty')}")
                else:
                    still.append(oid)
            except Exception as exc:
                log(f"order poll failed {oid}: {exc}")
                still.append(oid)
        pending = still
    for oid in pending:
        try:
            api("DELETE", f"/v1/orders/{oid}")
            log(f"cancelled stale order {oid}")
        except Exception as exc:
            log(f"cancel failed {oid}: {exc}")

def trade_to_targets(st, targets, mkt):
    """targets: sym -> target notional USD. Trades the delta per name."""
    pos = positions()
    equity, _ = account()
    gross_now = sum(abs(p["qty"] * (p["mark"] or 0)) for p in pos.values())
    order_ids = []
    for sym in sorted(set(targets) | set(pos)):
        d = mkt.get(sym)
        last = (d or {}).get("last") or (pos.get(sym) or {}).get("mark")
        if not last:
            continue
        cur = pos.get(sym, {}).get("qty", 0) * last
        want = targets.get(sym, 0.0)
        want = max(-MAX_NAME_FRAC * equity, min(MAX_NAME_FRAC * equity, want))
        delta = want - cur
        if abs(delta) < 0.004 * equity:
            continue
        if delta > 0 and gross_now + delta > MAX_GROSS * equity:
            delta = MAX_GROSS * equity - gross_now
            if delta < 200:
                continue
        oid = place(st, "buy" if delta > 0 else "sell", sym, abs(delta), last)
        if oid:
            order_ids.append(oid)
            gross_now += delta if delta > 0 else 0
            if delta > 0 and sym not in st["entry_px"]:
                st["entry_px"][sym] = last
    save_state(st)
    wait_fills(order_ids)

def basket_targets(mkt, equity, gross_frac):
    scores = momentum_scores(mkt)
    ranked = sorted(scores, key=lambda s: -scores[s])
    picks = ranked[:TOPK]
    weights = {s: 1.0 / realized_vol(mkt[s]) for s in picks if mkt.get(s)}
    tot = sum(weights.values()) or 1
    return {s: gross_frac * equity * w / tot for s, w in weights.items()}, ranked

def et_minute():
    now = datetime.now(ET)
    return now.hour * 60 + now.minute, now

def main():
    if len(COMMIT8) != 8:
        log("RACE_COMMIT8 must be 8 hex chars"); return 1
    st = load_state()
    log(f"bot start commit8={COMMIT8} dry={DRY_RUN} seq={st['seq']} steps={st['done_steps']}")
    while True:
        minute, now = et_minute()
        try:
            equity, bp = account()
            if st["start_equity"] is None:
                st["start_equity"] = equity
                log(f"start equity {equity:,.2f} buying_power {bp:,.2f}")
            st["peak_equity"] = max(st["peak_equity"] or equity, equity)
            pos = positions()
            ret = equity / st["start_equity"] - 1
            log(f"ET {now:%H:%M} equity {equity:,.2f} ret {ret*100:+.3f}% "
                f"positions {len(pos)} halted={st['halted']}")
            save_state(st)

            if minute >= 970:  # 16:10 ET, session over
                if pos:
                    mkt = fetch_market()
                    trade_to_targets(st, {}, mkt)
                log("session over, exiting")
                return 0

            # risk exits first
            if pos and not st["halted"]:
                peak_ret = st["peak_equity"] / st["start_equity"] - 1
                if ret < -DD_STOP:
                    log(f"DD STOP ret {ret*100:.3f}% — flattening")
                    trade_to_targets(st, {}, fetch_market())
                    st["halted"] = True; save_state(st)
                elif peak_ret > PROFIT_ARM and ret < peak_ret - PROFIT_GIVEBACK:
                    log(f"PROFIT LOCK peak {peak_ret*100:.3f}% ret {ret*100:.3f}% — flattening")
                    trade_to_targets(st, {}, fetch_market())
                    st["halted"] = True; save_state(st)
                else:
                    mkt = fetch_market()
                    stopped = []
                    for sym, p in pos.items():
                        ep = st["entry_px"].get(sym) or p["avg_cost"]
                        last = (mkt.get(sym) or {}).get("last") or p["mark"]
                        if ep and last and p["qty"] > 0 and last < ep * (1 - NAME_STOP):
                            stopped.append(sym)
                    if stopped:
                        log(f"name stops: {stopped}")
                        targets = {s: p["qty"] * ((mkt.get(s) or {}).get("last") or p["mark"] or 0)
                                   for s, p in pos.items() if s not in stopped}
                        trade_to_targets(st, targets, mkt)
                        for s in stopped:
                            st["entry_px"].pop(s, None)
                        save_state(st)

            if st["halted"]:
                time.sleep(60); continue

            steps = st["done_steps"]
            if minute >= 575 and "clip1" not in steps:  # 09:35
                mkt = fetch_market()
                targets, ranked = basket_targets(mkt, equity, GROSS * 0.55)
                log(f"clip1 picks {ranked[:TOPK]}")
                trade_to_targets(st, targets, mkt)
                steps.append("clip1"); save_state(st)
            elif minute >= 582 and "clip2" not in steps:  # 09:42
                mkt = fetch_market()
                targets, ranked = basket_targets(mkt, equity, GROSS * 0.8)
                log(f"clip2 picks {ranked[:TOPK]}")
                trade_to_targets(st, targets, mkt)
                steps.append("clip2"); save_state(st)
            elif minute >= 600 and "topup" not in steps:  # 10:00
                if ret > -0.002:
                    mkt = fetch_market()
                    targets, ranked = basket_targets(mkt, equity, GROSS)
                    log(f"topup picks {ranked[:TOPK]}")
                    trade_to_targets(st, targets, mkt)
                else:
                    log(f"topup skipped, ret {ret*100:.3f}%")
                steps.append("topup"); save_state(st)
            elif minute >= 630 and "or60" not in steps:  # 10:30 breakout sleeve
                mkt = fetch_market()
                scores = momentum_scores(mkt)
                ranked = sorted(scores, key=lambda s: -scores[s])
                brk = []
                for s in ranked:
                    d = mkt.get(s)
                    if not d or not d["bars"]:
                        continue
                    or_high = max((b["h"] for b in d["bars"] if b["min"] < 630), default=None)
                    if or_high and d["last"] and d["last"] > or_high and s not in pos:
                        brk.append(s)
                brk = brk[:3]
                if brk:
                    targets = {s: p["qty"] * ((mkt.get(s) or {}).get("last") or p["mark"] or 0)
                               for s, p in pos.items()}
                    weakest = sorted(pos, key=lambda s: scores.get(s, 0))[:len(brk)]
                    for s in weakest:
                        targets[s] = targets.get(s, 0) * 0.4
                    for s in brk:
                        targets[s] = 0.07 * equity
                    log(f"or60 sleeve add {brk} trim {weakest}")
                    trade_to_targets(st, targets, mkt)
                else:
                    log("or60: no fresh breakouts")
                steps.append("or60"); save_state(st)
            elif minute >= 840 and "probe" not in steps:  # 14:00 fill-count guard
                fills = api("GET", "/v1/fills?limit=100")
                n = len(fills.get("items", []))
                log(f"probe check: {n} fills so far")
                if n < 12:
                    mkt = fetch_market()
                    need = 12 - n
                    sym = "SPY"
                    last = (mkt.get(sym) or {}).get("last")
                    for i in range((need + 1) // 2):
                        oid = place(st, "buy", sym, 2500, last)
                        wait_fills([oid], timeout=30)
                        # sell back only what we actually hold, never short
                        held = positions().get(sym, {}).get("qty", 0) * (last or 0)
                        sell_notional = min(2500, held)
                        if sell_notional >= 200:
                            oid = place(st, "sell", sym, sell_notional, last)
                            wait_fills([oid], timeout=30)
                steps.append("probe"); save_state(st)
            elif minute >= 950 and "flatten" not in steps:  # 15:50
                log("flatten into close")
                trade_to_targets(st, {}, fetch_market())
                steps.append("flatten"); save_state(st)
        except Exception as exc:
            log(f"cycle error: {exc}")
        time.sleep(45)

if __name__ == "__main__":
    sys.exit(main())
