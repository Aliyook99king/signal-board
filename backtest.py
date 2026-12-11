"""Backtest the candle-based rules on recent Bybit history (live-only data like order book is not in history)."""
from datetime import timedelta

import config
import data
import montecarlo
import signals


def simulate(d, s, max_bars=48):
    """Walk forward from the confirm candle. If SL and TP hit in the same candle, SL counts first (pessimistic)."""
    c, n, side, cost_r = s["c"], len(d), s["side"], s["cost_r"]
    hi, lo = d.high.values, d.low.values
    end = c + 1 + max_bars
    for j in range(c + 1, min(n, end)):
        if side == 1:
            if lo[j] <= s["sl"]:
                return -1 - cost_r, j
            if hi[j] >= s["tp"]:
                return s["rr"] - cost_r, j
        else:
            if hi[j] >= s["sl"]:
                return -1 - cost_r, j
            if lo[j] <= s["tp"]:
                return s["rr"] - cost_r, j
    if end > n:
        return None, n
    return side * (d.close.values[end - 1] - s["entry"]) / s["risk"] - cost_r, end - 1


def run(d, weights, thr=None):
    thr = config.THRESH if thr is None else thr
    results, i, n = [], 210, len(d)
    while i < n - 2:
        s = signals.find_setup(d, i, {}, weights, thr)
        if not s:
            i += 1
            continue
        r, end = simulate(d, s)
        if r is None:
            break
        results.append(r)
        i = max(end, i + 1)
    return results


def build_stats(sym, weights, thr, now):
    """Backtest + Monte Carlo for one coin. Returns a dict for state['stats'], or None if data is unavailable."""
    try:
        d, _ = data.klines(sym, "60", config.BT_BARS)
    except data.DataError as e:
        print(f"[backtest] {sym}: no history ({e})")
        return None
    if len(d) < 300:
        return None
    results = run(signals.prep(d), weights, thr)
    st = {"ts": now.isoformat(), "trades": len(results)}
    mc = montecarlo.monte_carlo(results)
    if mc:
        st.update(mc)
    return st


def get_stats(state, sym, weights, thr, now):
    from datetime import datetime
    st = state["stats"].get(sym)
    if st and now - datetime.fromisoformat(st["ts"]) < timedelta(hours=config.STATS_TTL_H):
        return st
    new = build_stats(sym, weights, thr, now)
    if new:
        state["stats"][sym] = new
        return new
    return st
