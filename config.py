"""Settings for the Signal Board. Edit values here (GitHub mobile: open file > pencil icon)."""
import os


def _f(name, default):
    v = os.getenv(name, "").strip()
    try:
        return float(v) if v else default
    except ValueError:
        return default


COINS = ["BTCUSDT", "ETHUSDT", "SOLUSDT", "XRPUSDT", "BNBUSDT",
         "DOGEUSDT", "ADAUSDT", "AVAXUSDT", "LINKUSDT", "TONUSDT"]

# Account / risk (used only for position-size suggestions, never for real trades)
ACCOUNT_USD = _f("ACCOUNT_USD", 1000.0)
RISK_PCT = min(max(_f("RISK_PCT", 1.0), 0.5), 2.0)   # 0.5 - 2 % per trade
MAX_LEVERAGE = 10

# Costs (Bybit taker fee + assumed slippage, per side)
FEE = 0.00055
SLIP = 0.0003
COST_FRAC = 2 * (FEE + SLIP)

# Trade shape
SL_ATR = 1.5        # stop loss = 1.5 x ATR
RR = 2.5            # take profit = 2.5 x stop distance
MIN_RR = 1.5        # minimum risk/reward AFTER fees+slippage

# Strictness
THRESH = 0.30       # minimum weighted score (0-1)
AGREE_MIN = 0.65    # share of opinionated rules that must agree
MIN_RULES = 5
ADX_MIN = 20        # below this = weak trend, no signals
ATR_MIN = 0.002     # volatility filter (ATR as % of price)
ATR_MAX = 0.04

# Timing
MAX_SIGNAL_AGE_MIN = 50     # drop signals whose confirm candle closed longer ago
MAX_ENTRY_DRIFT_ATR = 0.5   # drop if price already ran away from entry
ENTRY_VALID_H = 3           # "signal expiry" shown in email
COOLDOWN_H = 6              # no same coin+direction again within this time
TRACK_H = 72                # outcome checker follows a signal this long
INVALID_SCORE = 0.25        # opposite score this strong = invalidation alert
MAX_PRICE_DEVIATION = 0.005 # cross-exchange price check (0.5 %)

# News
NEWS_WINDOW_H = 6
NEWS_PAUSE_H = 3
PAUSE_H = 3

# Backtest / Monte Carlo
MC_RUNS = 100
BT_BARS = 1000
STATS_TTL_H = 24
BACKTEST_BLOCK = False      # True = never send a coin whose backtest expectancy is negative

MAX_SIGNALS_PER_EMAIL = 5
ALLOW_OKX_FALLBACK = os.getenv("ALLOW_OKX_FALLBACK", "0").strip() == "1"

# ---------------- Added in update 2 ----------------
# Quality grade points (see signals.grade). Only grades in SEND_GRADES are emailed.
GRADE_A_POINTS = 8
GRADE_B_POINTS = 5
SEND_GRADES = ("A", "B")

# Panic / spike detection: hold a coin after a sudden huge candle or volume
SPIKE_RANGE_ATR = 3.0     # candle range bigger than 3 x ATR
SPIKE_VOL_X = 4.0         # volume bigger than 4 x average
SPIKE_HOLD_H = 2          # hours to hold the coin

# Weak coin filter (24h turnover in USDT and bid/ask spread)
MIN_VOLUME_USD = 20_000_000
MAX_SPREAD = 0.0008       # 0.08 %

# Streak breaker: this many losses in a row pauses the board
STREAK_LOSSES = 3
STREAK_PAUSE_H = 6
