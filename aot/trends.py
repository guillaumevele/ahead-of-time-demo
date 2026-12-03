"""Trend analysis computed in ClickHouse, never by the language model.

The model is good at explaining numbers and bad at computing them. Every figure
returned here comes from code: the seasonal decomposition and the outlier test
run inside ClickHouse (`seriesDecomposeSTL`, `seriesOutliersDetectTukey`), the
slopes and ratios in numpy. Each figure carries the window it was computed on,
so the explanation can always say "over which days".

Order of the `seriesDecomposeSTL` output, checked on a synthetic series with a
known ramp and an injected spike (03/12/2026): seasonal, trend, residual, baseline.
"""

from __future__ import annotations

import json

import chdb
import numpy as np
import pandas as pd

STL_ORDER = ("seasonal", "trend", "residual", "baseline")

# Queries go through one chDB connection. The MCP server points this at its own
# read-only session (`use()`): a second chDB connection in the same process can block.
_query = chdb.query


def use(query_fn) -> None:
    """Run every ClickHouse computation of this module through `query_fn(sql, fmt)`."""
    global _query
    _query = query_fn


def _array_sql(values: np.ndarray) -> str:
    return "[" + ",".join(repr(float(v)) for v in values) + "]::Array(Float64)"


def decompose(values: np.ndarray, period: int) -> dict[str, np.ndarray]:
    """STL decomposition in ClickHouse. `values` must be gap-free."""
    values = np.asarray(values, dtype=float)
    if np.isnan(values).any():
        raise ValueError("decompose() needs a gap-free series; fill gaps first")
    if len(values) < 2 * period:
        raise ValueError(f"need at least two periods ({2 * period} points), got {len(values)}")
    raw = _query(f"SELECT seriesDecomposeSTL({_array_sql(values)}, {int(period)}) AS d", "JSONEachRow")
    parts = json.loads(raw.bytes())["d"]
    return {name: np.asarray(arr, dtype=float) for name, arr in zip(STL_ORDER, parts)}


def outlier_scores(values: np.ndarray) -> np.ndarray:
    """Tukey fences in ClickHouse: 0 for a normal point, a positive score otherwise."""
    raw = _query(f"SELECT seriesOutliersDetectTukey({_array_sql(values)}) AS s", "JSONEachRow")
    return np.asarray(json.loads(raw.bytes())["s"], dtype=float)


def _slope_per_day(y: np.ndarray, points_per_day: float) -> float:
    x = np.arange(len(y), dtype=float)
    return float(np.polyfit(x, y, 1)[0] * points_per_day)


def _window(index: pd.DatetimeIndex, n: int) -> dict:
    return {"from": index[-n].isoformat(), "to": index[-1].isoformat(), "points": int(n)}


def analyse(index: pd.DatetimeIndex, values: np.ndarray, period: int | None = None, top_anomalies: int = 5) -> dict:
    """Level, slopes, week over week change, seasonality and anomalies of one series.

    `index` must be regular (one step). Missing values are interpolated for the
    decomposition only; they are counted, and never reported as anomalies.
    """
    index = pd.DatetimeIndex(index)
    values = np.asarray(values, dtype=float)
    if len(index) != len(values):
        raise ValueError("index and values differ in length")
    step = pd.Series(index).diff().dropna().median()
    if pd.isna(step) or step <= pd.Timedelta(0):
        raise ValueError("index must be increasing")
    points_per_day = pd.Timedelta(days=1) / step
    # The cycle defaults to one day, whatever the step. Before 04/12 it was 24 points, which on
    # quarter-hourly data is a 6-hour cycle: Vibe got a "peak at 00:15 UTC" that meant nothing.
    if period is None:
        period = int(round(points_per_day))
    daily = abs(period * step - pd.Timedelta(days=1)) < pd.Timedelta(seconds=1)

    missing = np.isnan(values)
    filled = pd.Series(values).interpolate(limit_direction="both").to_numpy()
    parts = decompose(filled, period)
    seasonal, trend, resid, baseline = (parts[k] for k in STL_ORDER)

    out: dict = {
        "points": int(len(values)),
        "missing_points": int(missing.sum()),
        "step": str(step),
        "period_points": int(period),
        "period": str(period * step),
        "last_value": None if missing[-1] else round(float(values[-1]), 3),
        "last_time": index[-1].isoformat(),
    }

    # Slopes on the trend component, so the daily cycle cannot bias them.
    slopes = {}
    for days in (7, 28):
        n = int(round(days * points_per_day))
        if n <= len(trend):
            per_day = _slope_per_day(trend[-n:], points_per_day)
            level = float(np.mean(trend[-n:]))
            slopes[f"{days}d"] = {
                "per_day": round(per_day, 3),
                "per_day_pct_of_level": round(100 * per_day / level, 3) if level else None,
                "window": _window(index, n),
            }
    out["trend_slope"] = slopes

    # Week over week, on the raw values.
    n7 = int(round(7 * points_per_day))
    if 2 * n7 <= len(values):
        last, prev = np.nanmean(values[-n7:]), np.nanmean(values[-2 * n7 : -n7])
        out["week_over_week"] = {
            "last_week_mean": round(float(last), 3),
            "previous_week_mean": round(float(prev), 3),
            "change_pct": round(100 * (last / prev - 1), 3) if prev else None,
            "last_week": _window(index, n7),
        }

    # How much of the variation the cycle explains (0 = none, 1 = all).
    denom = np.var(seasonal + resid)
    strength = max(0.0, 1 - np.var(resid) / denom) if denom > 0 else 0.0
    profile_n = min(len(seasonal), max(period, n7))
    tail = seasonal[-profile_n:]
    tail_index = index[-profile_n:]
    pos = (np.arange(len(seasonal))[-profile_n:]) % period
    profile = pd.Series(tail).groupby(pos).mean()
    peak_pos, trough_pos = int(profile.idxmax()), int(profile.idxmin())
    first_at = {p: tail_index[list(pos).index(p)] for p in (peak_pos, trough_pos)}
    out["seasonality"] = {
        "strength": round(float(strength), 3),
        "amplitude": round(float(profile.max() - profile.min()), 3),
        # Times carry their zone: "18:00 UTC" is 19:00 in Paris in winter, and a model must not drop that.
        "peak_at": first_at[peak_pos].strftime("%H:%M %Z") if daily else int(peak_pos),
        "trough_at": first_at[trough_pos].strftime("%H:%M %Z") if daily else int(trough_pos),
        "computed_on": _window(index, profile_n),
    }

    # Anomalies: Tukey on the residual, so the normal daily peak is not flagged.
    scores = outlier_scores(resid)
    scores[missing] = 0.0
    flagged = np.flatnonzero(scores > 0)
    ranked = flagged[np.argsort(-scores[flagged])][:top_anomalies]
    out["anomalies"] = {
        "count": int(len(flagged)),
        "top": [
            {
                "time": index[i].isoformat(),
                "value": round(float(values[i]), 3),
                "expected": round(float(baseline[i]), 3),
                "gap": round(float(values[i] - baseline[i]), 3),
                "score": round(float(scores[i]), 3),
            }
            for i in sorted(ranked)
        ],
    }
    return out
