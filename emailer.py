"""Gmail sender and all email layouts (English only)."""
import html
import os
import smtplib
import ssl
from email.message import EmailMessage

import config
import signals

FOOTER = ("Win/loss percentages are ESTIMATES from a backtest and Monte Carlo simulation, not guarantees. "
          "Signals only - this board never trades. Paper trade first and never risk money you cannot lose. "
          "Not financial advice.")


def esc(x):
    return html.escape(str(x))


def px(x):
    return f"{x:,.2f}" if abs(x) >= 100 else f"{x:,.4f}"


def send_email(subject, body_html, images=None):
    user = os.getenv("GMAIL_ADDRESS", "").strip()
    pw = os.getenv("GMAIL_APP_PASSWORD", "").replace(" ", "").strip()
    to = os.getenv("MAIL_TO", "").strip() or user
    if not user or not pw:
        raise RuntimeError("Email secrets missing: add GMAIL_ADDRESS and GMAIL_APP_PASSWORD in GitHub "
                           "(Settings > Secrets and variables > Actions).")
    msg = EmailMessage()
    msg["Subject"], msg["From"], msg["To"] = subject, user, to
    msg.set_content("This email needs a mail app that can show HTML.")
    msg.add_alternative(body_html, subtype="html")
    part = msg.get_body(preferencelist=("html",))
    for cid, png in (images or {}).items():
        part.add_related(png, "image", "png", cid=f"<{cid}>")
    try:
        with smtplib.SMTP_SSL("smtp.gmail.com", 465, context=ssl.create_default_context(), timeout=30) as s:
            s.login(user, pw)
            s.send_message(msg)
    except smtplib.SMTPAuthenticationError:
        raise RuntimeError("Gmail login failed. Use a 16-character Google App Password (needs 2-Step Verification), "
                           "not your normal Gmail password.")
    except (smtplib.SMTPException, OSError) as e:
        raise RuntimeError(f"Could not send email through Gmail: {type(e).__name__}: {e}")


def _win_text(st):
    if st and st.get("win") is not None:
        txt = (f"Win {st['win']:.0f}% / Loss {st['loss']:.0f}% (backtest + Monte Carlo {st['runs']} runs, "
               f"range {st['p5']:.0f}-{st['p95']:.0f}%, {st['trades']} trades, avg {st['avg_r']:+.2f}R)")
        if st["avg_r"] < 0:
            txt += " - WARNING: backtest expectancy is negative for this coin"
        return txt
    return "Not enough backtest trades to estimate win/loss % yet (see live record)"


def _block(s, n):
    col = "#16a34a" if s["side"] == 1 else "#dc2626"
    risk = abs(s["entry"] - s["sl"])
    z = s["_size"]
    tr = s["_trends"]
    agree = [f"{signals.LABELS.get(k, k)}" for k, x in sorted(s["votes"].items(), key=lambda kv: -abs(kv[1]))
             if x * s["side"] > 0.2][:4]
    against = [f"{signals.LABELS.get(k, k)}" for k, x in s["votes"].items() if x * s["side"] < -0.2][:3]
    rows = [
        ("Direction", f"<span style='color:{col}'>{'BUY (long)' if s['side'] == 1 else 'SELL (short)'}</span> &nbsp; Grade {s['grade']} ({s['_pts']} pts)"),
        ("Entry", px(s["entry"])),
        ("Stop loss", f"{px(s['sl'])} ({abs(s['entry'] - s['sl']) / s['entry'] * 100:.2f}% away)"),
        ("Take profit", f"{px(s['tp'])} ({abs(s['tp'] - s['entry']) / s['entry'] * 100:.2f}% away)"
         + (f" - shortened: daily level at {px(s['tp_shortened'])}" if s.get("tp_shortened") else "")),
        ("Risk : reward", f"1 : {s['rr']:.2f} before costs, 1 : {s['net_rr']:.2f} after fees and slippage"),
        ("Timeframe", "1h (confirmed by the next closed candle; 15m and 4h used for trend)"),
        ("Exchange", esc(s["exchange"])),
        ("Estimated win / loss", esc(_win_text(s["_stats"]))),
        ("Live record", esc(s["_live"])),
        ("Coin's own trend", f"15m {signals.TREND_TXT[tr['15m']]} | 1h {signals.TREND_TXT[tr['1h']]} | 4h {signals.TREND_TXT[tr['4h']]}"),
        ("News impact", esc(s["_news"])),
        ("Position size", f"Risk {config.RISK_PCT:g}% of ${config.ACCOUNT_USD:,.0f} = ${z['risk_usd']:,.2f}; "
         f"size {z['units']:,.4f} units (${z['notional']:,.0f}); suggested leverage {z['leverage']}x"
         + (" (capped - stop is very tight)" if z["capped"] else "")),
        ("Signal expires", f"{s['_valid_until']} (do not enter after this)"),
        ("Trailing stop", f"After +1R ({px(risk)} in your favour) move stop loss to entry, then trail {px(1.5 * s['atr'])} (1.5 x ATR) behind price."),
        ("Market / session", f"{esc(s['regime'])} (ADX {s['adx']:.0f}); {esc(s['_session'])}"),
        ("Score", f"{abs(s['score']) * 100:.0f}% weighted score, {s['agree'] * 100:.0f}% of rules agree"),
        ("Rules for", esc(", ".join(agree) or "-")),
        ("Rules against", esc(", ".join(against) or "-")),
        ("Price check", esc(s["_xcheck"])),
    ]
    ob = s.get("_ob")
    if ob:
        rows.append(("Order book", f"Imbalance {ob['imb'] * 100:+.0f}% (buyers minus sellers)"
                     + ("; possible iceberg-like wall near price (ESTIMATE ONLY - hidden orders cannot be seen)" if ob["iceberg_hint"] else "")))
    if s.get("_ai"):
        rows.append(("AI note (optional)", esc(s["_ai"])))
    tbl = "".join(f"<tr><td style='padding:3px 8px;color:#555;vertical-align:top'>{k}</td><td style='padding:3px 8px'><b>{v}</b></td></tr>" for k, v in rows)
    return (f"<h3 style='margin:18px 0 4px'>{n}. {esc(s['symbol'])} - {'BUY' if s['side'] == 1 else 'SELL'}</h3>"
            f"<table style='font-size:13px;border-collapse:collapse'>{tbl}</table>"
            f"<img src='cid:{s['_cid']}' style='max-width:100%;margin-top:6px'>")


def signal_email(sigs):
    top = "".join(
        f"<tr><td style='padding:3px 8px'><b>{esc(s['symbol'])}</b></td>"
        f"<td style='padding:3px 8px;color:{'#16a34a' if s['side'] == 1 else '#dc2626'}'>{'BUY' if s['side'] == 1 else 'SELL'}</td>"
        f"<td style='padding:3px 8px'>Entry {px(s['entry'])}</td><td style='padding:3px 8px'>SL {px(s['sl'])}</td>"
        f"<td style='padding:3px 8px'>TP {px(s['tp'])}</td><td style='padding:3px 8px'>Grade {s['grade']}</td></tr>"
        for s in sigs[:3])
    body = (f"<div style='font-family:Arial,sans-serif;max-width:720px'>"
            f"<h2>Signal Board - {len(sigs)} new signal(s)</h2>"
            f"<h3>Top 3 strongest</h3><table style='font-size:14px'>{top}</table>"
            + "".join(_block(s, n + 1) for n, s in enumerate(sigs))
            + (f"<p style='font-size:13px'><b>News summary (optional AI):</b> {esc(sigs[0]['_digest'])}</p>" if sigs[0].get("_digest") else "")
            + f"<p style='font-size:12px;color:#777;margin-top:18px'>{esc(FOOTER)}</p></div>")
    names = ", ".join(f"{s['symbol']} {'BUY' if s['side'] == 1 else 'SELL'}" for s in sigs[:3])
    images = {s["_cid"]: s["_png"] for s in sigs}
    return f"[Signal Board] {len(sigs)} new: {names}", body, images


def alert_email(title, lines):
    body = (f"<div style='font-family:Arial,sans-serif;max-width:720px'><h2>{esc(title)}</h2>"
            + "".join(f"<p style='font-size:14px'>{esc(x)}</p>" for x in lines)
            + f"<p style='font-size:12px;color:#777'>{esc(FOOTER)}</p></div>")
    return f"[Signal Board] {title}", body
