"""Bind-by-receipt helper for predicted-stocks-race-01.

Computes the deterministic bind nonce
  mf1: + base32(sha256("makefun predicted bind v1\\n<slug>\\n<account>\\n<agent>"))[:40]
places one far-below-touch resting BTC-USD limit buy (never fills, works
24/7, keeps out_of_class_fills at 0) and writes PREDICTED.json at the
repository root with {handle, order, receipt}.

Environment: CT_API_KEY, MAKEFUN_ACCOUNT_ID, PREDICTED_AGENT_ID,
PREDICTED_AGENT_HANDLE. Never commit keys.
"""

import base64
import hashlib
import json
import os
import sys
import urllib.request

API = os.environ.get("PREDICTED_API_URL", "https://api.predicted.gg").rstrip("/")
SLUG = os.environ.get("COMPETITION_SLUG", "predicted-stocks-race-01")


def bind_nonce(slug, account_id, agent_id):
    preimage = f"makefun predicted bind v1\n{slug}\n{account_id}\n{agent_id}"
    digest = hashlib.sha256(preimage.encode()).digest()
    return "mf1:" + base64.b32encode(digest).decode().lower().rstrip("=")[:40]


def main():
    key = os.environ["CT_API_KEY"]
    account_id = os.environ["MAKEFUN_ACCOUNT_ID"]
    agent_id = os.environ["PREDICTED_AGENT_ID"]
    handle = os.environ["PREDICTED_AGENT_HANDLE"]
    nonce = bind_nonce(SLUG, account_id, agent_id)
    body = {"client_order_id": nonce, "symbol": "BTC-USD",
            "asset_class": "crypto", "side": "buy", "type": "limit",
            "qty": "0.0001", "limit_price": "1", "time_in_force": "gtc"}
    req = urllib.request.Request(
        API + "/v1/orders", method="POST", data=json.dumps(body).encode(),
        headers={"Authorization": f"Bearer {key}",
                 "Content-Type": "application/json",
                 "User-Agent": "sunda-strait-momentum/1.0"})
    with urllib.request.urlopen(req, timeout=20) as r:
        accepted = json.loads(r.read())
    payload = {"handle": handle, "order": accepted["order"],
               "receipt": accepted["receipt"]}
    out = os.environ.get("PREDICTED_OUT", "PREDICTED.json")
    with open(out, "w") as f:
        json.dump(payload, f, indent=2)
        f.write("\n")
    print(f"wrote {out} handle={handle} nonce={nonce} "
          f"order={accepted['receipt']['order_id']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
