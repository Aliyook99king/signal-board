"""Outcome checker, duplicate blocker, invalidation alerts, streak breaker, paper trading numbers."""
from datetime import datetime, timedelta

import accuracy
import config
import data
import signals


def parse(t):
    return datetime.fromisoformat(t)


def check_outcome(s, d15, now):
    """Did take profit or stop loss hit after the signal was sent? SL first if both in one candle."""
    start = parse(s["track_from"])
    for _, r in d15[d15.time >= start].iterrows():
        if s["side"] == 1:
            if r.low <= s["sl"]:
                return "sl", -1 - s["cost_r"]
            if r.high >= s["tp"]:
                return "tp", s["rr"] - s["cost_r"]
        else:
            if r.high >= s["sl"]:
                return "sl", -1 - s["cost_r"]
            if r.low <= s["tp"]:
                return "tp", s["rr"] - s["cost_r"]
    if (now - parse(s["sent_time"])).total_seconds() > config.TRACK_H * 3600:
        last = float(d15.close.iloc[-1])
        return "expired", s["side"] * (last - s["entry"]) / s["risk"] - s["cost_r"]
    return None


def update_outcomes(state, weights, now):
    """Check all open signals, record results and let the rules learn from them. Returns newly closed signals."""
    cache, closed = {}, []
    for s in state["signals"]:
        if s["status"] != "open":
            continue
        try:
            if s["symbol"] not in cache:
                cache[s["symbol"]] = data.klines(s["symbol"], "15", 300)[0]
            res = check_outcome(s, cache[s["symbol"]], now)
        except data.DataError as e:
            print(f"[tracker] {s['symbol']} outcome check skipped: {e}")
            continue
        if res:
            s["status"], s["r_result"], s["closed_at"] = res[0], res[1], now.isoformat()
            closed.append(s)
            if res[0] in ("tp", "sl"):
                accuracy.learn(weights, signals.DEFAULT_WEIGHTS, s["votes"], s["side"], res[0] == "tp")
    return closed


def is_duplicate(state, sym, side, cid, now):
    for s in state["signals"]:
        if s["symbol"] != sym:
            continue
        if s["cid"] == cid:
            return True
        if s["side"] == side and (s["status"] == "open" or
                                  (now - parse(s["sent_time"])).total_seconds() < config.COOLDOWN_H * 3600):
            return True
    return False


def live_record(state, sym=None):
    cl = [s for s in state["signals"] if s["status"] in ("tp", "sl")]
    scope = "all coins"
    if sym and len([s for s in cl if s["symbol"] == sym]) >= 5:
        cl, scope = [s for s in cl if s["symbol"] == sym], sym
    if not cl:
        return "No closed signals yet - the real win rate appears after the first results"
    w = sum(1 for s in cl if s["status"] == "tp")
    return f"{w} wins / {len(cl) - w} losses = {w / len(cl) * 100:.0f}% real win rate ({scope}, {len(cl)} closed signals)"


def invalidations(state, market, ctx_fn, weights, now):
    """Open signals whose analysis has turned clearly against them. Returns [(signal, new_score)]."""
    out = []
    for s in state["signals"]:
        if s["status"] != "open" or s.get("invalidated"):
            continue
        if (now - parse(s["sent_time"])).total_seconds() < 1800 or s["symbol"] not in market:
            continue
        d = market[s["symbol"]]["d1"]
        a = signals.analyze(d, len(d) - 1, ctx_fn(s["symbol"]), weights)
        if s["side"] * a["score"] < -config.INVALID_SCORE:
            s["invalidated"] = now.isoformat()
            out.append((s, a["score"]))
    return out


def streak_count(state):
    after = state.get("streak_reset_after") or ""
    cl = sorted([s for s in state["signals"] if s["status"] in ("tp", "sl") and (s.get("closed_at") or "") > after],
                key=lambda s: s["closed_at"])
    n = 0
    for s in reversed(cl):
        if s["status"] != "sl":
            break
        n += 1
    return n, (cl[-1]["closed_at"] if cl else None)


def streak_check(state, now):
    """Pause the board after several losses in a row. Returns the streak length if a pause just started, else 0."""
    until = state.get("streak_pause_until")
    if until and now < parse(until):
        return 0
    n, last = streak_count(state)
    if n >= config.STREAK_LOSSES:
        state["streak_pause_until"] = (now + timedelta(hours=config.STREAK_PAUSE_H)).isoformat()
        state["streak_reset_after"] = last
        return n
    return 0


def paper_equity(state):
    """Paper account: start with ACCOUNT_USD, risk RISK_PCT per closed signal (net R after costs)."""
    eq = config.ACCOUNT_USD
    for s in sorted([s for s in state["signals"] if s["status"] in ("tp", "sl", "expired")],
                    key=lambda s: s["closed_at"]):
        eq *= 1 + config.RISK_PCT / 100 * s["r_result"]
    return eq
