"""News watcher using free RSS feeds. AI is OPTIONAL (only used if GEMINI_API_KEY or GROQ_API_KEY is set)."""
import html
import os
import re
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

import numpy as np
import requests

import config

FEEDS = [("CoinDesk", "https://www.coindesk.com/arc/outboundfeeds/rss/"),
         ("Cointelegraph", "https://cointelegraph.com/rss"),
         ("Decrypt", "https://decrypt.co/feed")]
POS = ["approve", "approves", "approved", "approval", "inflow", "inflows", "adopt", "adopts", "adoption",
       "partnership", "rally", "rallies", "surge", "surges", "record high", "accumulate", "bullish",
       "rate cut", "launch", "launches", "upgrade"]
NEG = ["hack", "hacked", "exploit", "exploited", "stolen", "ban", "bans", "banned", "lawsuit", "sues",
       "outflow", "outflows", "crash", "plunge", "plunges", "bankrupt", "bankruptcy", "halt", "halted",
       "delist", "delisted", "fraud", "collapse", "rate hike", "liquidations", "sell-off", "selloff",
       "bearish", "investigation", "insolvent", "insolvency"]
SEVERE = ["hack", "hacked", "exploit", "exploited", "stolen", "bankrupt", "bankruptcy", "collapse",
          "halt", "halted", "ban", "banned", "fraud", "insolvent", "insolvency", "delisted"]
COIN_WORDS = {"BTC": ["bitcoin", "btc"], "ETH": ["ethereum", "ether", "eth"], "SOL": ["solana"],
              "XRP": ["xrp", "ripple"], "BNB": ["bnb"], "DOGE": ["dogecoin", "doge"], "ADA": ["cardano"],
              "AVAX": ["avalanche", "avax"], "LINK": ["chainlink"], "TON": ["toncoin"]}


def _has(text, words):
    return [w for w in words if re.search(rf"\b{re.escape(w)}\b", text)]


def _priced(btc15, t, lean):
    if btc15 is None or lean == 0:
        return "unknown"
    row = btc15[btc15.time <= t].tail(1)
    if row.empty:
        return "unknown"
    move = btc15.close.iloc[-1] / row.open.iloc[0] - 1
    if lean * move >= 0.01:
        return f"mostly priced in (BTC already moved {move * 100:+.1f}%)"
    return f"not priced in yet (BTC moved {move * 100:+.1f}%)"


def fetch(btc15=None):
    """Recent crypto news with a buy/sell lean. Never raises: a failing feed is skipped."""
    items, seen, now = [], set(), datetime.now(timezone.utc)
    for name, url in FEEDS:
        try:
            r = requests.get(url, timeout=15, headers={"User-Agent": "signal-board/1.0"})
            r.raise_for_status()
            root = ET.fromstring(r.content)
        except Exception as e:
            print(f"[news] {name} skipped: {type(e).__name__}")
            continue
        for it in root.iter("item"):
            title = (it.findtext("title") or "").strip()
            try:
                t = parsedate_to_datetime(it.findtext("pubDate"))
                t = t if t.tzinfo else t.replace(tzinfo=timezone.utc)
            except Exception:
                continue
            age = (now - t).total_seconds() / 3600
            if age < -0.5 or age > config.NEWS_WINDOW_H or title.lower() in seen:
                continue
            desc = re.sub(r"<[^>]+>", " ", html.unescape(it.findtext("description") or ""))
            text = (title + " " + desc[:300]).lower()
            pos, neg, sev = _has(text, POS), _has(text, NEG), _has(text, SEVERE)
            lean = (len(pos) > len(neg)) - (len(pos) < len(neg))
            if lean == 0:
                continue
            seen.add(title.lower())
            items.append({"source": name, "title": title, "time": t.strftime("%Y-%m-%d %H:%M UTC"),
                          "age_h": max(age, 0.0), "lean": lean, "severe": bool(sev) and lean < 0,
                          "etf": "etf" in text, "coins": [b for b, w in COIN_WORDS.items() if _has(text, w)],
                          "priced": _priced(btc15, t, lean)})
    items.sort(key=lambda x: x["age_h"])
    return items


def _relevant(item, base):
    return (not item["coins"]) or base in item["coins"] or "BTC" in item["coins"]


def lean_for(items, sym):
    base = sym[:-4]
    tot = sum(i["lean"] * (0.5 if i["priced"].startswith("mostly") else 1.0) for i in items if _relevant(i, base))
    return float(np.clip(tot * 0.5, -1, 1))


def impact_text(items, sym):
    rel = [i for i in items if _relevant(i, sym[:-4])]
    if not rel:
        return f"No significant news in the last {config.NEWS_WINDOW_H}h (neutral)"
    rel.sort(key=lambda i: (not i["severe"], not i["etf"], i["age_h"]))
    parts = []
    for i in rel[:2]:
        side = "Bullish" if i["lean"] > 0 else "Bearish"
        parts.append(f"{side} lean: {i['title'][:90]} ({i['source']}, {i['time']}; {i['priced']})")
    return " | ".join(parts)


# ---------- optional AI ----------
def ai_text(prompt):
    """Optional AI helper. Returns '' if no key is set or the call fails (the board works without it)."""
    gem, groq = os.getenv("GEMINI_API_KEY", "").strip(), os.getenv("GROQ_API_KEY", "").strip()
    if gem:
        try:
            model = os.getenv("GEMINI_MODEL", "").strip() or "gemini-2.0-flash"
            r = requests.post(f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                              headers={"x-goog-api-key": gem},
                              json={"contents": [{"parts": [{"text": prompt}]}]}, timeout=30)
            r.raise_for_status()
            return r.json()["candidates"][0]["content"]["parts"][0]["text"].strip()
        except Exception as e:
            print(f"[ai] Gemini skipped: {type(e).__name__} (check GEMINI_MODEL name)")
    if groq:
        try:
            model = os.getenv("GROQ_MODEL", "").strip() or "llama-3.3-70b-versatile"
            r = requests.post("https://api.groq.com/openai/v1/chat/completions",
                              headers={"Authorization": f"Bearer {groq}"},
                              json={"model": model, "max_tokens": 200,
                                    "messages": [{"role": "user", "content": prompt}]}, timeout=30)
            r.raise_for_status()
            return r.json()["choices"][0]["message"]["content"].strip()
        except Exception as e:
            print(f"[ai] Groq skipped: {type(e).__name__} (check GROQ_MODEL name)")
    return ""


def ai_digest(items):
    if not items:
        return ""
    heads = "\n".join(f"- {i['title']} ({i['source']})" for i in items[:6])
    return ai_text("In 2 short sentences, summarise the sentiment of these crypto headlines for traders. "
                   "No financial advice.\n" + heads)
