import numpy as np
import pandas as pd


def ema(s, n):
    return s.ewm(span=n, adjust=False).mean()


def rsi(close, n=14):
    d = close.diff()
    up = d.clip(lower=0).ewm(alpha=1 / n, adjust=False).mean()
    dn = (-d.clip(upper=0)).ewm(alpha=1 / n, adjust=False).mean().replace(0, np.nan)
    return (100 - 100 / (1 + up / dn)).fillna(50)


def atr(df, n=14):
    pc = df.close.shift()
    tr = pd.concat([df.high - df.low, (df.high - pc).abs(), (df.low - pc).abs()], axis=1).max(axis=1)
    return tr.ewm(alpha=1 / n, adjust=False).mean()


def adx(df, n=14):
    up = df.high.diff()
    dn = -df.low.diff()
    plus = pd.Series(np.where((up > dn) & (up > 0), up, 0.0), index=df.index)
    minus = pd.Series(np.where((dn > up) & (dn > 0), dn, 0.0), index=df.index)
    a = atr(df, n)
    pdi = 100 * plus.ewm(alpha=1 / n, adjust=False).mean() / a
    mdi = 100 * minus.ewm(alpha=1 / n, adjust=False).mean() / a
    dx = 100 * (pdi - mdi).abs() / (pdi + mdi).replace(0, np.nan)
    return dx.ewm(alpha=1 / n, adjust=False).mean().fillna(0)


def add_indicators(df):
    d = df.copy().reset_index(drop=True)
    d["ema20"] = ema(d.close, 20)
    d["ema50"] = ema(d.close, 50)
    d["ema200"] = ema(d.close, 200)
    d["rsi"] = rsi(d.close)
    macd = ema(d.close, 12) - ema(d.close, 26)
    d["macdh"] = macd - ema(macd, 9)
    d["atr"] = atr(d)
    d["adx"] = adx(d)
    d["vol_ma"] = d.volume.rolling(20).mean()
    d["hh20"] = d.high.rolling(20).max().shift(1)
    d["ll20"] = d.low.rolling(20).min().shift(1)
    return d
