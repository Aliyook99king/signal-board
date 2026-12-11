"""Accuracy boosters: cross-check, order book vote, confirmation, fake breakout, ADX, age, self weighting."""
import numpy as np

import config


def ob_vote(imb):
    """Order book depth imbalance (-1 sellers .. +1 buyers) -> vote."""
    return None if imb is None else float(np.clip(imb * 2, -1, 1))


def confirmed(d, i, c, side):
    """Next candle (c = i+1) must close in the signal direction beyond the setup candle's close."""
    rc, rs = d.iloc[c], d.iloc[i]
    if side == 1:
        return bool(rc.close > rc.open and rc.close > rs.close)
    return bool(rc.close < rc.open and rc.close < rs.close)


def adx_ok(d, c):
    return bool(d.adx.iloc[c] >= config.ADX_MIN)


def fake_breakout(d, c, side):
    """Price broke the 20-candle high/low and closed back inside within the last 3 candles."""
    for k in range(c - 2, c + 1):
        r = d.iloc[k]
        if side == 1 and r.high > r.hh20 and r.close < r.hh20:
            return True
        if side == -1 and r.low < r.ll20 and r.close > r.ll20:
            return True
    return False


def age_minutes(close_time, now):
    return (now - close_time.to_pydatetime()).total_seconds() / 60


def age_ok(close_time, now):
    return 0 <= age_minutes(close_time, now) <= config.MAX_SIGNAL_AGE_MIN


def cross_check(cur, others):
    """Returns (ok, verified, text). Compares Bybit price with OKX / KuCoin."""
    if not others:
        return True, False, "Other exchanges not reachable - price NOT cross-checked"
    devs = [abs(p - cur) / cur for _, p in others]
    names = ", ".join(f"{n} {p:,.4f}" for n, p in others)
    txt = f"Bybit {cur:,.4f} vs {names} (max difference {max(devs) * 100:.2f}%)"
    if float(np.median(devs)) > config.MAX_PRICE_DEVIATION:
        return False, False, "Price mismatch between exchanges: " + txt
    return True, True, txt


def learn(weights, defaults, votes, side, win):
    """Self weighting: rules that were right get more weight, rules that were wrong get less."""
    for k, x in votes.items():
        if abs(x) < 0.2:
            continue
        agreed = (x > 0) == (side > 0)
        step = 0.05 if agreed == win else -0.05
        weights[k] = float(np.clip(weights.get(k, defaults.get(k, 1.0)) + step, 0.2, 2.5))
