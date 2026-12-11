"""Monte Carlo: resample backtest trade results to estimate win/loss % and its uncertainty."""
import numpy as np

import config


def monte_carlo(results, runs=None):
    runs = runs or config.MC_RUNS
    if len(results) < 10:
        return None
    arr = np.array(results, dtype=float)
    rng = np.random.default_rng(7)
    wins = [float((rng.choice(arr, size=len(arr), replace=True) > 0).mean() * 100) for _ in range(runs)]
    w = float(np.mean(wins))
    return {"win": w, "loss": 100 - w, "p5": float(np.percentile(wins, 5)), "p95": float(np.percentile(wins, 95)),
            "trades": len(arr), "avg_r": float(arr.mean()), "runs": runs}
