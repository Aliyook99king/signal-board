import csv
import json
import os

import numpy as np

STATE_FILE = "state.json"
LOG_FILE = "paper_log.csv"


def _ser(o):
    if isinstance(o, np.floating):
        return float(o)
    if isinstance(o, np.integer):
        return int(o)
    if isinstance(o, np.bool_):
        return bool(o)
    return str(o)


def load():
    base = {"signals": [], "weights": {}, "stats": {}, "paused_until": None,
            "last_error_email": None, "last_scan": None}
    if os.path.exists(STATE_FILE):
        try:
            with open(STATE_FILE) as f:
                base.update(json.load(f))
        except Exception as e:
            raise RuntimeError(f"state.json is damaged ({e}). Delete state.json in GitHub to start fresh.")
    return base


def save(state):
    state["signals"] = state["signals"][-1500:]
    with open(STATE_FILE, "w") as f:
        json.dump(state, f, indent=1, default=_ser)
    cols = ["id", "symbol", "dir", "sent_time", "entry", "sl", "tp", "status",
            "r_result", "closed_at", "exchange", "score", "invalidated"]
    with open(LOG_FILE, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        for s in state["signals"]:
            w.writerow(s)
