"""How good is the forecast on THESE data? Any series, tested on periods hidden from the model.

Each of the last periods is forecast with only what came before it, then compared with what was counted,
and with the simplest rule: copy the same moment one week earlier. Every proposal carries this result.

    uv run python -m aot.unseen paris_bike 24      # a series name, and how many steps to forecast

`unseen` is true when every tested period is later than the publication of the model: it cannot have
been trained on them. The preregistered backtest (aot/backtest.py, PREREG.md) is another, stricter study.
"""

from __future__ import annotations

import json
import sys

import numpy as np
import pandas as pd

from . import forecast as F

PUBLISHED = pd.Timestamp("2026-10-15 15:22", tz="UTC")  # Timestral-123M weights on Hugging Face
PERIODS = 12


def score(y: pd.Series, horizon: int, periods: int = PERIODS) -> dict | None:
    """None when the series is too short to hide anything."""
    v, step = y.to_numpy(dtype=float), y.index[1] - y.index[0]
    week = max(1, int(round(pd.Timedelta(weeks=1) / step)))
    least = max(3 * week, 2 * horizon, 16)
    starts = [s for s in range(len(v) - periods * horizon, len(v), horizon) if s >= least]
    after = [s for s in starts if y.index[s] > PUBLISHED]
    starts = after if len(after) >= 5 else starts  # the model cannot have been trained on these
    errors, rule, inside, first, count = [], [], [], None, 0
    for s in starts:
        real = v[s : s + horizon]
        copy = F.seasonal_naive(v[:s], horizon, week)
        ok = ~np.isnan(real) & ~np.isnan(copy)
        if ok.mean() < 0.3:
            continue
        fc, count = F.timestral_forecast(v[:s], horizon), count + 1
        first = y.index[s] if first is None else first
        errors += list(np.abs(real - fc.median)[ok])
        rule += list(np.abs(real - copy)[ok])
        inside += list(((real >= fc.quantile(0.1)) & (real <= fc.quantile(0.9)))[ok])
    if len(errors) < 12 or not sum(rule):
        return None
    return {"periods": count, "points": len(errors), "from": first.isoformat(), "to": y.index[-1].isoformat(),
            "error": round(float(np.mean(errors)), 3), "copy_last_week_error": round(float(np.mean(rule)), 3),
            "gain": round(1 - float(np.sum(errors) / np.sum(rule)), 3), "inside_80": round(float(np.mean(inside)), 3),
            "unseen": bool(first > PUBLISHED)}


if __name__ == "__main__":
    from . import decision
    from .__main__ import _data

    store = _data()
    try:
        y_ = decision.series(store, sys.argv[1])
    finally:
        store.close()
    print(json.dumps(score(y_, int(sys.argv[2]) if len(sys.argv) > 2 else 24), indent=1))
