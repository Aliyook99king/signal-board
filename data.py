"""Market data: Bybit public API (no key). Cross-check prices from OKX and KuCoin."""
import time

import numpy as np
import pandas as pd
import requests

import config


class DataError(Exception):
    pass


HOSTS = ["https://api.bybit.com", "https://api.bytick.com"]
OKX_BAR = {"15": "15m", "60": "1H", "240": "4H", "D": "1D"}
HDR = {"User-Agent": "signal-board/1.0"}


def http_json(url, params=None, tries=2, timeout=15):
    err = "unknown error"
    for k in range(tries):
        try:
            r = requests.get(url, params=params, timeout=timeout, headers=HDR)
            if r.status_code == 200:
                return r.json()
            err = f"HTTP {r.status_code}"
            if r.status_code in (403, 451):
                break
        except (requests.RequestException, ValueError) as e:
            err = f"{type(e).__name__}"
        time.sleep(1 + k)
    raise DataError(f"{url} -> {err}")


def bybit(path, params):
    errs = []
    for h in HOSTS:
        try:
            j = http_json(h + path, params)
            if j.get("retCode") == 0:
                return j["result"]
            errs.append(f"{h}: retCode {j.get('retCode')} {j.get('retMsg')}")
        except DataError as e:
            errs.append(str(e))
    raise DataError("Bybit request failed: " + " | ".join(errs) +
                    " (HTTP 403/451 usually means Bybit blocks GitHub's servers in the US)")


def _frame(rows):
    df = pd.DataFrame(rows, columns=["time", "open", "high", "low", "close", "volume"])
    df["time"] = pd.to_datetime(df["time"].astype("int64"), unit="ms", utc=True)
    for c in ["open", "high", "low", "close", "volume"]:
        df[c] = df[c].astype(float)
    return df.sort_values("time").reset_index(drop=True)


def klines(symbol, interval, limit=300):
    """Returns (DataFrame of CLOSED candles only, exchange name). Last forming candle is dropped."""
    try:
        res = bybit("/v5/market/kline", {"category": "linear", "symbol": symbol,
                                         "interval": interval, "limit": limit})
        df = _frame([r[:6] for r in res["list"]])
        return df.iloc[:-1].reset_index(drop=True), "Bybit"
    except (DataError, KeyError, ValueError) as e:
        if not config.ALLOW_OKX_FALLBACK:
            raise DataError(str(e))
    j = http_json("https://www.okx.com/api/v5/market/candles",
                  {"instId": f"{symbol[:-4]}-USDT-SWAP", "bar": OKX_BAR[interval], "limit": min(limit, 300)})
    rows = [r[:6] for r in j.get("data", []) if r[8] == "1"]
    if not rows:
        raise DataError("OKX fallback returned no candles")
    return _frame(rows), "OKX (Bybit unavailable)"


def tickers():
    res = bybit("/v5/market/tickers", {"category": "linear"})
    out = {}
    for t in res["list"]:
        try:
            out[t["symbol"]] = {"last": float(t["lastPrice"]),
                                "funding": float(t.get("fundingRate") or 0),
                                "turnover": float(t.get("turnover24h") or 0),
                                "bid": float(t.get("bid1Price") or 0),
                                "ask": float(t.get("ask1Price") or 0)}
        except (KeyError, ValueError):
            pass
    return out


def liquidity_stats(tick):
    """24h turnover (USDT) and bid/ask spread per coin, from Bybit tickers."""
    out = {}
    for sym, t in tick.items():
        if t.get("bid", 0) > 0 and t.get("ask", 0) > 0:
            mid = (t["bid"] + t["ask"]) / 2
            out[sym] = {"volume_usd": t.get("turnover", 0.0), "spread": (t["ask"] - t["bid"]) / mid}
    return out


def oi_change(symbol):
    try:
        res = bybit("/v5/market/open-interest", {"category": "linear", "symbol": symbol,
                                                  "intervalTime": "1h", "limit": 25})
        v = [float(x["openInterest"]) for x in res["list"]]
        return v[0] / v[-1] - 1 if len(v) >= 20 and v[-1] > 0 else None
    except (DataError, KeyError, ValueError):
        return None


def orderbook(symbol):
    try:
        res = bybit("/v5/market/orderbook", {"category": "linear", "symbol": symbol, "limit": 50})
        bids = [(float(p), float(q)) for p, q in res["b"]][:25]
        asks = [(float(p), float(q)) for p, q in res["a"]][:25]
        mid = (bids[0][0] + asks[0][0]) / 2
    except (DataError, KeyError, ValueError, IndexError):
        return None
    bn = [p * q for p, q in bids]
    an = [p * q for p, q in asks]
    imb = (sum(bn) - sum(an)) / (sum(bn) + sum(an))

    def wall(n, lv):
        med = np.median(n) or 1e-9
        k = int(np.argmax(n))
        return n[k] / med >= 8 and abs(lv[k][0] - mid) / mid <= 0.003

    bw, aw = wall(bn, bids), wall(an, asks)
    return {"imb": imb, "wall": 1 if bw and not aw else -1 if aw and not bw else 0,
            "iceberg_hint": bool(bw or aw)}


def other_prices(symbol):
    base = symbol[:-4]
    out = []
    try:
        j = http_json("https://www.okx.com/api/v5/market/ticker",
                      {"instId": f"{base}-USDT-SWAP"}, tries=1)
        out.append(("OKX", float(j["data"][0]["last"])))
    except (DataError, KeyError, IndexError, ValueError, TypeError):
        pass
    try:
        j = http_json("https://api.kucoin.com/api/v1/market/orderbook/level1",
                      {"symbol": f"{base}-USDT"}, tries=1)
        out.append(("KuCoin", float(j["data"]["price"])))
    except (DataError, KeyError, ValueError, TypeError):
        pass
    return out
