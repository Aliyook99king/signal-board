"""Signal Board entry point.   python main.py scan | weekly | test
Signals only. This program never places a trade."""
import sys
import time
import traceback
from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd

import accuracy
import backtest
import charts
import config
import data
import emailer
import news
import report
import signals
import store
import tracker


def utcnow():
    return datetime.now(timezone.utc)


def parse(t):
    return datetime.fromisoformat(t)


# ---------------- market helpers ----------------
def load_market():
    market, errors = {}, []
    for sym in config.COINS:
        try:
            d1, ex = data.klines(sym, "60", 300)
            d4, _ = data.klines(sym, "240", 250)
            d15, _ = data.klines(sym, "15", 150)
            market[sym] = {"d1": signals.prep(d1), "d4": signals.prep(d4), "d15": signals.prep(d15), "ex": ex}
        except Exception as e:  # keep going with the other coins
            errors.append(f"{sym}: {e}")
        time.sleep(0.1)
    return market, errors


def btc_trend(market):
    m = market.get("BTCUSDT")
    if not m:
        return None
    d4, d1 = m["d4"].iloc[-1], m["d1"].iloc[-1]
    s = (1 if d4.close > d4.ema50 else -1) + (1 if d4.ema50 > d4.ema200 else -1) + (1 if d1.ema20 > d1.ema50 else -1)
    return s / 3


def breadth_of(market):
    return float(np.mean([m["d1"].close.iloc[-1] > m["d1"].ema50.iloc[-1] for m in market.values()]))


def corr_btc(d1, btc1):
    a = d1.set_index("time").close.pct_change().tail(100)
    b = btc1.set_index("time").close.pct_change().tail(100)
    c = a.corr(b)
    return float(c) if c == c else 0.0


def make_ctx(sym, market, tick, btc, breadth, items):
    m = market[sym]
    return {"trend15": signals.trend_at(m["d15"]), "trend4h": signals.trend_at(m["d4"]),
            "btc": btc, "breadth": breadth, "funding": tick.get(sym, {}).get("funding"),
            "corr": corr_btc(m["d1"], market["BTCUSDT"]["d1"]) if "BTCUSDT" in market else None,
            "news": news.lean_for(items, sym)}


def session(now):
    h = now.hour
    name = "Asia session" if h < 7 else "London session" if h < 13 else "New York session" if h < 21 else "late / thin liquidity"
    weekend = now.weekday() >= 5
    return name + (" (weekend)" if weekend else ""), (0.08 if (h >= 21 or weekend) else 0.0)


def active_pause(state, now):
    for key, label in (("paused_until", "very bad news"), ("streak_pause_until", "losing streak")):
        t = state.get(key)
        if t and now < parse(t):
            return label
    return None


# ---------------- one coin ----------------
def build_signal(sym, state, market, tick, liq, btc, breadth, items, weights, thr, sess, now):
    m = market[sym]
    d = m["d1"]
    if len(d) < 230 or len(m["d4"]) < 210:
        return None
    why = signals.weak_coin(sym, liq)
    if why:
        print(f"[{sym}] skipped: weak coin - {why}")
        return None
    hold = state.setdefault("spike_hold", {})
    if sym in hold and now < parse(hold[sym]):
        print(f"[{sym}] skipped: held after panic/spike until {hold[sym]}")
        return None
    reason = signals.spike_check(d, m["d15"])
    if reason:
        hold[sym] = (now + timedelta(hours=config.SPIKE_HOLD_H)).isoformat()
        print(f"[{sym}] skipped: {reason}; holding {config.SPIKE_HOLD_H}h")
        return None
    i, c = len(d) - 2, len(d) - 1
    ctx = make_ctx(sym, market, tick, btc, breadth, items)
    pre = signals.analyze(d, i, ctx, weights)
    if abs(pre["score"]) < thr * 0.6:
        return None
    ob, oi = data.orderbook(sym), data.oi_change(sym)
    if ob:
        ctx["ob_imb"], ctx["wall"] = ob["imb"], ob["wall"]
    if oi is not None:
        ctx["oi_change"] = oi
    s = signals.find_setup(d, i, ctx, weights, thr)
    if not s:
        return None
    close_time = d.time.iloc[c] + pd.Timedelta(minutes=60)
    if not accuracy.age_ok(close_time, now):
        print(f"[{sym}] dropped: signal too old ({accuracy.age_minutes(close_time, now):.0f} min)")
        return None
    cur = tick.get(sym, {}).get("last") or float(m["d15"].close.iloc[-1])
    if abs(cur - s["entry"]) > config.MAX_ENTRY_DRIFT_ATR * s["atr"]:
        print(f"[{sym}] dropped: price already moved away from entry")
        return None
    ok, verified, xtxt = accuracy.cross_check(cur, data.other_prices(sym))
    if not ok:
        print(f"[{sym}] dropped: {xtxt}")
        return None
    side = s["side"]
    cid = f"{sym}-{side}-{d.time.iloc[c].isoformat()}"
    if tracker.is_duplicate(state, sym, side, cid, now):
        return None
    try:
        dd, _ = data.klines(sym, "D", 60)
        if len(dd) >= 30:
            s = signals.htf_adjust(s, dd)
            if s is None:
                print(f"[{sym}] dropped: daily level too close for a good risk/reward")
                return None
    except data.DataError as e:
        print(f"[{sym}] daily levels unavailable: {e}")
    st = backtest.get_stats(state, sym, weights, thr, now)
    if config.BACKTEST_BLOCK and st and st.get("avg_r") is not None and st["avg_r"] < 0:
        print(f"[{sym}] dropped: negative backtest expectancy")
        return None
    g, pts = signals.grade(s, ctx, verified)
    if g not in config.SEND_GRADES:
        print(f"[{sym}] dropped: grade {g} ({pts} pts)")
        return None
    track_from = now.replace(second=0, microsecond=0) + timedelta(minutes=(15 - now.minute % 15) % 15)
    if track_from < now:
        track_from += timedelta(minutes=15)
    s.update({"id": cid, "cid": cid, "symbol": sym, "dir": "LONG" if side == 1 else "SHORT",
              "sent_time": now.isoformat(), "track_from": track_from.isoformat(), "status": "open",
              "invalidated": None, "r_result": None, "closed_at": None, "exchange": m["ex"],
              "tf": "1h", "grade": g})
    s.update({"_size": signals.sizing(s["entry"], s["risk"]), "_stats": st, "_live": tracker.live_record(state, sym),
              "_news": news.impact_text(items, sym), "_session": sess, "_xcheck": xtxt, "_ob": ob, "_pts": pts,
              "_trends": signals.coin_trends(m), "_cid": f"chart{sym.lower()}",
              "_valid_until": (now + timedelta(hours=config.ENTRY_VALID_H)).strftime("%Y-%m-%d %H:%M UTC"),
              "_strength": abs(s["score"]) * s["agree"],
              "_png": charts.make_chart(d, s, sym, m["ex"])})
    s["_ai"] = news.ai_text(
        f"In 2 short sentences, explain in plain English why this crypto setup may work or fail. No financial advice. "
        f"{sym} {s['dir']} on 1h, trend {s['_trends']}, regime {s['regime']}, news: {s['_news']}.")
    return s


# ---------------- scan ----------------
def scan():
    now = utcnow()
    state = store.load()
    weights = {**signals.DEFAULT_WEIGHTS, **state["weights"]}
    try:
        tick = data.tickers()
    except data.DataError:
        if not config.ALLOW_OKX_FALLBACK:
            raise
        tick = {}
    liq = data.liquidity_stats(tick)
    market, errors = load_market()
    for e in errors:
        print("[data]", e)
    if len(errors) > len(config.COINS) / 2:
        raise data.DataError("Too many coins failed to load. First errors: " + " || ".join(errors[:2]))
    btc, breadth = btc_trend(market), breadth_of(market)
    items = news.fetch(market.get("BTCUSDT", {}).get("d15"))
    mails = []

    tracker.update_outcomes(state, weights, now)
    state["weights"] = weights

    n = tracker.streak_check(state, now)
    if n:
        mails.append(emailer.alert_email("Board paused: losing streak", [
            f"The last {n} closed signals in a row hit their stop loss.",
            f"No new signals for {config.STREAK_PAUSE_H} hours. Open signals are still tracked.",
            "Check the weekly report and consider whether market conditions have changed."]) + (None,))

    sev = [i for i in items if i["severe"] and i["age_h"] <= config.NEWS_PAUSE_H]
    pu = state.get("paused_until")
    if sev and not (pu and now < parse(pu)):
        state["paused_until"] = (now + timedelta(hours=config.PAUSE_H)).isoformat()
        mails.append(emailer.alert_email("Scanning paused: very bad crypto news", [
            f"{i['source']} {i['time']}: {i['title']}" for i in sev[:3]] +
            [f"No new signals for {config.PAUSE_H} hours."]) + (None,))

    for s, sc in tracker.invalidations(state, market, lambda sym: make_ctx(sym, market, tick, btc, breadth, items),
                                       weights, now):
        mails.append(emailer.alert_email(f"INVALIDATED: {s['symbol']} {s['dir']}", [
            f"Signal sent {s['sent_time'][:16]} UTC (entry {emailer.px(s['entry'])}, SL {emailer.px(s['sl'])}, "
            f"TP {emailer.px(s['tp'])}) is no longer supported: the analysis has turned against it "
            f"(score now {sc * 100:+.0f}%).",
            "Consider closing it manually. It is still tracked until stop loss or take profit."]) + (None,))

    new = []
    pause = active_pause(state, now)
    if pause:
        print(f"[scan] new signals paused: {pause}")
    else:
        sess, bump = session(now)
        thr = config.THRESH + bump
        for sym in market:
            try:
                s = build_signal(sym, state, market, tick, liq, btc, breadth, items, weights, thr, sess, now)
            except Exception:
                print(f"[{sym}] analysis error:")
                traceback.print_exc()
                continue
            if s:
                new.append(s)
        new.sort(key=lambda s: s["_strength"], reverse=True)
        new = new[:config.MAX_SIGNALS_PER_EMAIL]
        if new:
            new[0]["_digest"] = news.ai_digest(items)
            subject, body, images = emailer.signal_email(new)
            mails.append((subject, body, images))

    for m in mails:
        emailer.send_email(m[0], m[1], m[2] if len(m) > 2 else None)
    state["signals"].extend({k: v for k, v in s.items() if not k.startswith("_")} for s in new)
    state["last_scan"] = now.isoformat()
    store.save(state)
    print(f"[scan] done: {len(market)} coins, {len(new)} new signals, {len(mails)} emails")


def weekly():
    report.send(store.load(), utcnow())
    print("[weekly] report sent")


def test():
    d, ex = data.klines("BTCUSDT", "60", 300)
    d = signals.prep(d)
    last, atr = float(d.close.iloc[-1]), float(d.atr.iloc[-1])
    s = {"entry": last, "sl": last - 1.5 * atr, "tp": last + 3.75 * atr}
    png = charts.make_chart(d, s, "BTCUSDT", ex)
    body = ("<div style='font-family:Arial'><h2>Signal Board test email</h2>"
            f"<p>Data source: {emailer.esc(ex)}. If you can read this and see the chart, Bybit data, charts and Gmail all work.</p>"
            "<p><b>This is a TEST, not a trade signal.</b></p><img src='cid:testchart' style='max-width:100%'></div>")
    emailer.send_email("[Signal Board] Test email OK", body, {"testchart": png})
    print("[test] test email sent")


def notify_error(mode, e, tb):
    msg = str(e)
    hint = ""
    if "403" in msg or "451" in msg:
        hint = ("Bybit probably blocks GitHub's servers. Temporary fix: in the workflow file set "
                "ALLOW_OKX_FALLBACK to \"1\" (the email will then say the data came from OKX).")
    try:
        state = store.load()
        if mode == "scan":
            last = state.get("last_error_email")
            if last and utcnow() - parse(last) < timedelta(hours=6):
                print("[error alert] suppressed (one error email per 6 hours)")
                return
            state["last_error_email"] = utcnow().isoformat()
            store.save(state)
        lines = [f"Reason: {msg}"] + ([hint] if hint else []) + \
                ["Technical detail: " + " | ".join(tb.strip().splitlines()[-3:])]
        subject, body = emailer.alert_email(f"Board error ({mode})", lines)
        emailer.send_email(subject, body)
    except Exception as e2:
        print(f"[error alert] could not send the error email: {e2}")


def main():
    mode = sys.argv[1] if len(sys.argv) > 1 else "scan"
    fn = {"scan": scan, "weekly": weekly, "test": test}.get(mode)
    if not fn:
        print("Unknown mode. Use: scan, weekly or test")
        sys.exit(2)
    try:
        fn()
    except Exception as e:
        tb = traceback.format_exc()
        print(tb)
        notify_error(mode, e, tb)
        sys.exit(1)


if __name__ == "__main__":
    main()
