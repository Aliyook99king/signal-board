"""Analysis rules, score, grade and filters. Everything here is rule based (no AI needed)."""
import numpy as np

import accuracy
import config
from indicators import add_indicators

DEFAULT_WEIGHTS = {
    "ema_cross": 1.0, "trend200": 1.0, "rsi": 0.8, "macd": 0.8, "volume": 1.0, "large_order": 0.6,
    "divergence": 0.8, "pattern": 0.6, "support_resist": 1.0, "vol_profile": 0.6, "liquidity": 0.4,
    "mtf": 1.5, "btc_trend": 0.8, "funding": 0.7, "open_interest": 0.7, "orderbook": 0.7,
    "order_wall": 0.4, "breadth": 0.6, "correlation": 0.5, "news": 0.7,
}
LABELS = {
    "ema_cross": "EMA 20/50 crossover", "trend200": "Price vs EMA200", "rsi": "RSI", "macd": "MACD",
    "volume": "Volume confirmation", "large_order": "Large order movement", "divergence": "RSI divergence",
    "pattern": "Candle pattern", "support_resist": "Support / resistance", "vol_profile": "Volume profile",
    "liquidity": "Liquidity zones (estimate)", "mtf": "15m/1h/4h agreement", "btc_trend": "BTC trend",
    "funding": "Funding rate", "open_interest": "Open interest", "orderbook": "Order book imbalance",
    "order_wall": "Order book wall", "breadth": "Market breadth", "correlation": "BTC correlation",
    "news": "News",
}
TREND_TXT = {1: "UP", -1: "DOWN", 0: "MIXED", None: "n/a"}


def prep(df):
    return add_indicators(df)


def trend_at(d, i=-1):
    """Coin's OWN trend on one timeframe: 1 up, -1 down, 0 mixed."""
    r = d.iloc[i]
    if r.ema20 > r.ema50 and r.close > r.ema50:
        return 1
    if r.ema20 < r.ema50 and r.close < r.ema50:
        return -1
    return 0


def coin_trends(m):
    return {"15m": trend_at(m["d15"]), "1h": trend_at(m["d1"]), "4h": trend_at(m["d4"])}


def regime(r):
    if r.atr / r.close > 0.025:
        return "High volatility"
    if r.adx >= 25:
        return "Trending"
    if r.adx >= config.ADX_MIN:
        return "Mild trend"
    return "Ranging / weak trend"


# ---------- individual rules ----------
def _divergence(d, i, w=30):
    if i < w:
        return 0.0
    lo, hi, rs = d.low.values[i - w + 1:i + 1], d.high.values[i - w + 1:i + 1], d.rsi.values[i - w + 1:i + 1]
    h = w // 2
    a, b = int(np.argmin(lo[:h])), h + int(np.argmin(lo[h:]))
    if lo[b] < lo[a] and rs[b] > rs[a] + 2 and b >= w - 6:
        return 1.0
    a, b = int(np.argmax(hi[:h])), h + int(np.argmax(hi[h:]))
    if hi[b] > hi[a] and rs[b] < rs[a] - 2 and b >= w - 6:
        return -1.0
    return 0.0


def _pattern(d, i):
    o, h, l, c = d.open.values, d.high.values, d.low.values, d.close.values
    body = abs(c[i] - o[i])
    rng = (h[i] - l[i]) or 1e-9
    lw, uw = min(o[i], c[i]) - l[i], h[i] - max(o[i], c[i])
    if c[i - 1] < o[i - 1] and c[i] > o[i] and c[i] >= o[i - 1] and o[i] <= c[i - 1]:
        return 1.0
    if c[i - 1] > o[i - 1] and c[i] < o[i] and c[i] <= o[i - 1] and o[i] >= c[i - 1]:
        return -1.0
    if lw >= 2 * body and uw <= body and body / rng < 0.4 and lw / rng > 0.55:
        return 0.7
    if uw >= 2 * body and lw <= body and body / rng < 0.4 and uw / rng > 0.55:
        return -0.7
    return 0.0


def _support_resist(d, i):
    lo, hi = d.low.values[i - 50:i + 1].min(), d.high.values[i - 50:i + 1].max()
    cl, atr = d.close.values[i], d.atr.values[i]
    if cl - lo <= atr:
        return 0.7
    if hi - cl <= atr:
        return -0.7
    return 0.0


def _vol_profile(d, i, w=100):
    h, l, c, v = (d[x].values[i - w + 1:i + 1] for x in ("high", "low", "close", "volume"))
    hist, edges = np.histogram((h + l + c) / 3, bins=30, weights=v)
    k = int(hist.argmax())
    return 0.5 if d.close.values[i] > (edges[k] + edges[k + 1]) / 2 else -0.5


def _swings(a, hi):
    out = []
    for j in range(2, len(a) - 2):
        seg = a[j - 2:j + 3]
        if a[j] == (seg.max() if hi else seg.min()):
            out.append(a[j])
    return out


def _liquidity(d, i, look=100):
    """ESTIMATE of stop-liquidity zones: clusters of equal swing highs/lows (real liquidation data is not public)."""
    h, l = d.high.values[i - look:i + 1], d.low.values[i - look:i + 1]
    cl, atr = d.close.values[i], d.atr.values[i]

    def clusters(lv):
        return [x for x in lv if sum(1 for y in lv if abs(y - x) / x <= 0.0025) >= 2]

    up = [x for x in clusters(_swings(h, True)) if x > cl]
    dn = [x for x in clusters(_swings(l, False)) if x < cl]
    ud = (min(up) - cl) if up else 1e18
    dd = (cl - max(dn)) if dn else 1e18
    if min(ud, dd) > 2 * atr:
        return 0.0
    return 0.3 if ud < dd else -0.3


def votes(d, i, ctx):
    """Every rule votes -1 (sell) .. +1 (buy). None = data not available (rule skipped)."""
    r, p = d.iloc[i], d.iloc[i - 1]
    e20, e50 = d.ema20.values, d.ema50.values
    now_up, prev_up = e20[i] > e50[i], e20[i - 5] > e50[i - 5]
    v = {"ema_cross": (1.0 if now_up else -1.0) * (1.0 if now_up != prev_up else 0.6),
         "trend200": 1.0 if r.close > r.ema200 else -1.0}
    x = (r.rsi - 50) / 20
    x = -0.5 if r.rsi > 78 else 0.5 if r.rsi < 22 else x
    v["rsi"] = float(np.clip(x, -1, 1))
    v["macd"] = float(np.sign(r.macdh) * (1.0 if abs(r.macdh) > abs(p.macdh) else 0.5))
    dirc = 1.0 if r.close > r.open else -1.0
    v["volume"] = dirc if r.volume > 1.3 * r.vol_ma else 0.0
    big = r.volume > 2.5 * r.vol_ma and abs(r.close - r.open) / ((r.high - r.low) or 1e-9) > 0.6
    v["large_order"] = dirc if big else 0.0
    v["divergence"] = _divergence(d, i)
    v["pattern"] = _pattern(d, i)
    v["support_resist"] = _support_resist(d, i)
    v["vol_profile"] = _vol_profile(d, i)
    v["liquidity"] = _liquidity(d, i)
    g = ctx.get
    t15, t4 = g("trend15"), g("trend4h")
    v["mtf"] = None if t15 is None or t4 is None else float((t15 + t4 + trend_at(d, i)) / 3)
    v["btc_trend"] = g("btc")
    f = g("funding")
    v["funding"] = None if f is None else (-1.0 if f > 6e-4 else -0.5 if f > 3e-4 else 1.0 if f < -6e-4 else 0.5 if f < -3e-4 else 0.0)
    oc = g("oi_change")
    if oc is None:
        v["open_interest"] = None
    else:
        pc = r.close / d.close.values[i - 24] - 1
        v["open_interest"] = 0.6 if (oc > 0.02 and pc > 0.005) else -0.6 if (oc > 0.02 and pc < -0.005) else -0.3 if (oc < -0.02 and pc > 0.005) else 0.0
    v["orderbook"] = accuracy.ob_vote(g("ob_imb"))
    v["order_wall"] = g("wall")
    b = g("breadth")
    v["breadth"] = None if b is None else float(np.clip((b - 0.5) * 2, -1, 1))
    cr, bt = g("corr"), g("btc")
    v["correlation"] = None if cr is None or bt is None else float(bt * max(0.0, cr - 0.5) * 2)
    v["news"] = g("news")
    return v


def analyze(d, i, ctx, weights):
    v = {k: float(x) for k, x in votes(d, i, ctx).items() if x is not None}
    wsum = sum(weights.get(k, 1.0) for k in v) or 1.0
    score = sum(weights.get(k, 1.0) * x for k, x in v.items()) / wsum
    side = 1 if score > 0 else -1
    op = [x for x in v.values() if abs(x) >= 0.2]
    agree = sum(1 for x in op if np.sign(x) == side) / max(1, len(op))
    return {"score": float(score), "side": side, "agree": float(agree), "n_op": len(op), "votes": v}


def find_setup(d, i, ctx, weights, thr):
    """i = setup candle, i+1 = confirmation candle. Returns a setup dict or None."""
    c = i + 1
    a = analyze(d, i, ctx, weights)
    if abs(a["score"]) < thr or a["agree"] < config.AGREE_MIN or a["n_op"] < config.MIN_RULES:
        return None
    side = a["side"]
    if not accuracy.confirmed(d, i, c, side) or not accuracy.adx_ok(d, c):
        return None
    rc = d.iloc[c]
    if not (config.ATR_MIN <= rc.atr / rc.close <= config.ATR_MAX):
        return None
    if accuracy.fake_breakout(d, c, side):
        return None
    if trend_at(d, c) != side:            # coin's OWN 1h trend must agree
        return None
    t4 = ctx.get("trend4h")
    if t4 is not None and t4 == -side:    # coin's own 4h trend must not oppose
        return None
    entry, risk = float(rc.close), float(config.SL_ATR * rc.atr)
    cost = config.COST_FRAC * entry
    net_rr = (risk * config.RR - cost) / (risk + cost)
    if net_rr < config.MIN_RR:
        return None
    return {"side": side, "entry": entry, "sl": entry - side * risk, "tp": entry + side * risk * config.RR,
            "risk": risk, "atr": float(rc.atr), "rr": config.RR, "cost_r": cost / risk, "net_rr": float(net_rr),
            "score": a["score"], "agree": a["agree"], "votes": a["votes"], "adx": float(rc.adx),
            "regime": regime(rc), "trend1h": trend_at(d, c), "i": i, "c": c}


# ---------- filters ----------
def spike_check(d1, d15):
    """Panic / spike detection on the last candles. Returns a reason string or None."""
    for name, d in (("1h", d1), ("15m", d15)):
        for k in (-1, -2):
            r = d.iloc[k]
            atr_prev, vol_prev = d.atr.iloc[k - 1], d.vol_ma.iloc[k - 1]
            if r.high - r.low > config.SPIKE_RANGE_ATR * atr_prev:
                return f"sudden huge {name} candle (range > {config.SPIKE_RANGE_ATR:g} x ATR)"
            if vol_prev > 0 and r.volume > config.SPIKE_VOL_X * vol_prev:
                return f"sudden volume spike on {name} candle (> {config.SPIKE_VOL_X:g} x average)"
    return None


def weak_coin(sym, liq):
    s = liq.get(sym)
    if not s:
        return None
    if s["volume_usd"] < config.MIN_VOLUME_USD:
        return f"24h volume too low (${s['volume_usd'] / 1e6:.1f}M)"
    if s["spread"] > config.MAX_SPREAD:
        return f"spread too wide ({s['spread'] * 100:.3f}%)"
    return None


def htf_adjust(s, dd):
    """If daily support/resistance is close, shorten the target (or drop the signal if RR gets too small)."""
    side, e = s["side"], s["entry"]
    if side == 1:
        levels = [x for x in (dd.high.tail(7).max(), dd.high.tail(30).max()) if x > e]
    else:
        levels = [x for x in (dd.low.tail(7).min(), dd.low.tail(30).min()) if x < e]
    if not levels:
        return s
    lvl = min(levels) if side == 1 else max(levels)
    dist, reward = abs(lvl - e), abs(s["tp"] - e)
    if dist >= reward:
        return s
    new_reward, cost = 0.95 * dist, s["cost_r"] * s["risk"]
    net = (new_reward - cost) / (s["risk"] + cost)
    if net < config.MIN_RR:
        return None
    s = dict(s)
    s.update(tp=e + side * new_reward, rr=new_reward / s["risk"], net_rr=net, tp_shortened=float(lvl))
    return s


def grade(s, ctx, verified):
    """Quality grade A/B/C from points (agreement, trends, volume, cross-check, order book, news)."""
    side, v = s["side"], s["votes"]
    strength = abs(s["score"]) * s["agree"]
    pts = 3 if strength >= 0.40 else 2 if strength >= 0.30 else 1 if strength >= 0.22 else 0
    pts += 1 if s["adx"] >= 25 else 0
    t = [ctx.get("trend15"), s["trend1h"], ctx.get("trend4h")]
    pts += 2 if all(x == side for x in t) else 1 if sum(1 for x in t if x == side) >= 2 else 0
    pts += 1 if v.get("volume", 0) * side > 0 else 0
    pts += 1 if verified else 0
    pts += 1 if (v.get("orderbook") or 0) * side > 0 else 0
    pts += 1 if not s.get("tp_shortened") else 0
    nv = v.get("news")
    pts += 1 if (nv is None or nv * side >= 0) else -1
    g = "A" if pts >= config.GRADE_A_POINTS else "B" if pts >= config.GRADE_B_POINTS else "C"
    return g, pts


def sizing(entry, risk):
    risk_usd = config.ACCOUNT_USD * config.RISK_PCT / 100
    notional = risk_usd / risk * entry
    lev = max(1, int(np.ceil(notional / config.ACCOUNT_USD)))
    capped = False
    if lev > config.MAX_LEVERAGE:
        lev, capped = config.MAX_LEVERAGE, True
        notional = config.ACCOUNT_USD * lev
        risk_usd = notional / entry * risk
    return {"risk_usd": risk_usd, "units": notional / entry, "notional": notional, "leverage": lev, "capped": capped}
