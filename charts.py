"""Chart image of real CLOSED candles with entry / stop loss / take profit lines."""
import io

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import pandas as pd  # noqa: E402


def _fmt(x):
    return f"{x:,.2f}" if abs(x) >= 100 else f"{x:,.4f}"


def make_chart(d, s, symbol, exch, tf_min=60, tf_label="1h", n=80):
    x = d.iloc[-n:].reset_index(drop=True)
    N = len(x)
    fig, ax = plt.subplots(figsize=(9, 5), dpi=100)
    for k in range(N):
        r = x.iloc[k]
        col = "#16a34a" if r.close >= r.open else "#dc2626"
        ax.vlines(k, r.low, r.high, color=col, linewidth=1)
        ax.bar(k, max(abs(r.close - r.open), r.close * 1e-5), bottom=min(r.open, r.close), width=0.6, color=col)
    for price, name, col, ls in ((s["entry"], "Entry", "#2563eb", "-"),
                                 (s["sl"], "Stop loss", "#dc2626", "--"),
                                 (s["tp"], "Take profit", "#16a34a", "--")):
        ax.hlines(price, -1, N, colors=col, linestyles=ls, linewidth=1.2)
        ax.text(N + 0.8, price, f"{name} {_fmt(price)}", color=col, va="center", fontsize=8, fontweight="bold")
    lo, hi = min(x.low.min(), s["sl"], s["tp"]), max(x.high.max(), s["sl"], s["tp"])
    pad = (hi - lo) * 0.05
    ax.set_ylim(lo - pad, hi + pad)
    ax.set_xlim(-1, N + 16)
    ticks = list(range(0, N, 10))
    ax.set_xticks(ticks)
    ax.set_xticklabels([x.time.iloc[k].strftime("%d %b %H:%M") for k in ticks], rotation=30, fontsize=7)
    last = x.time.iloc[-1]
    closed = last + pd.Timedelta(minutes=tf_min)
    ax.set_title(f"{symbol} {tf_label} | {exch} | last closed candle: opened {last:%Y-%m-%d %H:%M} UTC, "
                 f"closed {closed:%H:%M} UTC", fontsize=9)
    ax.grid(alpha=0.2)
    fig.tight_layout()
    buf = io.BytesIO()
    fig.savefig(buf, format="png")
    plt.close(fig)
    return buf.getvalue()
