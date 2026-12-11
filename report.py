"""Weekly report email."""
from datetime import timedelta

import config
import emailer
import signals
import tracker


def build(state, now):
    sigs = state["signals"]
    week = now - timedelta(days=7)
    sent = [s for s in sigs if tracker.parse(s["sent_time"]) >= week]
    closed = [s for s in sigs if s["status"] in ("tp", "sl")]
    wk = [s for s in closed if tracker.parse(s["closed_at"]) >= week]
    w = sum(1 for s in wk if s["status"] == "tp")
    rsum = sum(s["r_result"] for s in wk)
    eq = tracker.paper_equity(state)
    esc = emailer.esc
    html = [f"<div style='font-family:Arial,sans-serif;max-width:720px'><h2>Signal Board - weekly report</h2>",
            f"<p><b>Last 7 days:</b> {len(sent)} signals sent, {len(wk)} closed ({w} wins, {len(wk) - w} losses"
            + (f", {w / len(wk) * 100:.0f}% win rate" if wk else "") + f"), net {rsum:+.2f}R after fees and slippage.</p>",
            f"<p><b>All time:</b> {esc(tracker.live_record(state))}</p>",
            f"<p><b>Paper account:</b> ${config.ACCOUNT_USD:,.0f} start, risking {config.RISK_PCT:g}% per signal "
            f"-> ${eq:,.2f} now ({(eq / config.ACCOUNT_USD - 1) * 100:+.1f}%).</p>",
            f"<p>Open signals: {sum(1 for s in sigs if s['status'] == 'open')}. "
            f"Last scan: {esc(state.get('last_scan') or 'never')}.</p>"]
    # per coin
    coins = sorted({s["symbol"] for s in closed})
    if coins:
        rows = ""
        for c in coins:
            cl = [s for s in closed if s["symbol"] == c]
            ww = sum(1 for s in cl if s["status"] == "tp")
            rows += f"<tr><td>{c}</td><td>{ww}W / {len(cl) - ww}L</td><td>{sum(s['r_result'] for s in cl):+.2f}R</td></tr>"
        html.append(f"<h3>Per coin (closed signals)</h3><table style='font-size:13px' cellpadding=4>{rows}</table>")
    # backtest numbers
    st = [(c, v) for c, v in state.get("stats", {}).items() if v.get("win") is not None]
    if st:
        rows = "".join(f"<tr><td>{c}</td><td>{v['win']:.0f}%</td><td>{v['p5']:.0f}-{v['p95']:.0f}%</td>"
                       f"<td>{v['trades']}</td><td>{v['avg_r']:+.2f}R</td></tr>" for c, v in sorted(st))
        html.append("<h3>Backtest + Monte Carlo (estimates)</h3><table style='font-size:13px' cellpadding=4>"
                    f"<tr><th>Coin</th><th>Win</th><th>Range</th><th>Trades</th><th>Avg R</th></tr>{rows}</table>")
    # learning from wrong signals
    score = {}
    for s in closed:
        for k, x in s["votes"].items():
            if abs(x) >= 0.2 and (x > 0) == (s["side"] > 0):
                a = score.setdefault(k, [0, 0])
                a[0 if s["status"] == "tp" else 1] += 1
    bad = sorted(((v[1] - v[0], k, v) for k, v in score.items()), reverse=True)[:5]
    if bad:
        html.append("<h3>Learning from wrong signals</h3><p style='font-size:13px'>Rules that agreed most often with losing signals:</p><ul>"
                    + "".join(f"<li>{esc(signals.LABELS.get(k, k))}: agreed in {v[0]} wins and {v[1]} losses</li>" for _, k, v in bad)
                    + "</ul>")
    wts = {**signals.DEFAULT_WEIGHTS, **state.get("weights", {})}
    ch = sorted(((wts[k] - signals.DEFAULT_WEIGHTS[k], k) for k in signals.DEFAULT_WEIGHTS if k in wts), key=lambda x: x[0])
    html.append("<h3>Self weighting</h3><p style='font-size:13px'>Weights raised by results: "
                + esc(", ".join(f"{signals.LABELS[k]} ({d:+.2f})" for d, k in ch[::-1][:3] if d > 0) or "none yet")
                + ".<br>Weights lowered: " + esc(", ".join(f"{signals.LABELS[k]} ({d:+.2f})" for d, k in ch[:3] if d < 0) or "none yet") + ".</p>")
    html.append(f"<p style='font-size:12px;color:#777'>{esc(emailer.FOOTER)}</p></div>")
    return "[Signal Board] Weekly report", "".join(html)


def send(state, now):
    subject, body = build(state, now)
    emailer.send_email(subject, body)
