"""How good is the forecast on THESE data? Any series, tested on periods hidden from the model.

Each of the last periods is forecast with only what came before it, then compared with what was counted,
and with the simplest rule: copy the same moment one week earlier. Every proposal carries this result.

    uv run python -m aot.unseen paris_bike 24      # a series name, and how many steps to forecast

For a total, two more things come out of it:
- `spread`: adding the high case of every hour supposes that all hours are high together, which exaggerates the
  risk. The totals really counted on the hidden periods say how wide the forecast of the total should be;
- `cost_gain`: what the decision would have cost, against copying the week before. Each period is decided with a
  spread measured on the other ones.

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


def score(y: pd.Series, horizon: int, periods: int = PERIODS, costs: tuple[float, float] | None = None) -> dict | None:
    """None when the series is too short to hide anything."""
    v, step = y.to_numpy(dtype=float), y.index[1] - y.index[0]
    week = max(1, int(round(pd.Timedelta(weeks=1) / step)))
    least = max(3 * week, 2 * horizon, 16)
    starts = [s for s in range(len(v) - periods * horizon, len(v), horizon) if s >= least]
    after = [s for s in starts if y.index[s] > PUBLISHED]
    starts = after if len(after) >= 5 else starts  # the model cannot have been trained on these
    errors, rule, inside, totals, first, count = [], [], [], [], None, 0
    for s in starts:
        real = v[s : s + horizon]
        copy = F.seasonal_naive(v[:s], horizon, week)
        ok = ~np.isnan(real) & ~np.isnan(copy)
        if ok.mean() < 0.3:
            continue
        fc, count = F.timestral_forecast(v[:s], horizon), count + 1
        if ok.all():
            totals.append((real.sum(), fc, copy.sum()))
        first = y.index[s] if first is None else first
        errors += list(np.abs(real - fc.median)[ok])
        rule += list(np.abs(real - copy)[ok])
        inside += list(((real >= fc.quantile(0.1)) & (real <= fc.quantile(0.9)))[ok])
    if len(errors) < 12 or not sum(rule):
        return None
    more = total(totals, costs) if costs and len(totals) >= 5 else {}
    return more | {"periods": count, "points": len(errors), "from": first.isoformat(), "to": y.index[-1].isoformat(),
            "error": round(float(np.mean(errors)), 3), "copy_last_week_error": round(float(np.mean(rule)), 3),
            "gain": round(1 - float(np.sum(errors) / np.sum(rule)), 3), "inside_80": round(float(np.mean(inside)), 3),
            "unseen": bool(first > PUBLISHED)}


def total(seen: list[tuple], costs: tuple[float, float]) -> dict:
    """`seen`: for each hidden period, the total counted, its forecast, and the total of the week before."""
    under, over = costs
    miss = [(real - fc.median.sum()) / max(1e-9, (fc.quantile(0.9).sum() - fc.quantile(0.1).sum()) / 2.56) for real, fc, _ in seen]
    spread = lambda z: float(np.clip(np.sqrt((np.sum(np.square(z)) + 1) / (len(z) + 1)), 0.1, 1.5))  # noqa: E731
    cost = lambda d, real: under * (real - d) if real > d else over * (d - real)  # noqa: E731
    ours = rule = 0.0
    for j, (real, fc, copy) in enumerate(seen):
        level = float(fc.levels[np.argmin(np.abs(fc.levels - under / (under + over)))])
        mid = fc.median.sum()
        ours += cost(mid + spread(miss[:j] + miss[j + 1 :]) * (fc.quantile(level).sum() - mid), real)
        rule += cost(copy, real)
    return {"spread": round(spread(miss), 3)} | ({"cost_gain": round(1 - ours / rule, 3)} if rule else {})


if __name__ == "__main__":
    from . import decision
    from .__main__ import _data

    store = _data()
    try:
        y_ = decision.series(store, sys.argv[1])
    finally:
        store.close()
    print(json.dumps(score(y_, int(sys.argv[2]) if len(sys.argv) > 2 else 24), indent=1))
