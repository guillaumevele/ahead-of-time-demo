"""The invented bakery of the demo: croissants sold each hour, 13 months. Every figure is made up; the seed is fixed.

    uv run python scripts/make_example.py
"""

from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
HOURS = {7: 14, 8: 26, 9: 22, 10: 13, 11: 8, 12: 6, 13: 5, 14: 3, 15: 4, 16: 9, 17: 8, 18: 4, 19: 2}  # share of the day, roughly

rng = np.random.default_rng(11)
holidays = set(pd.read_csv(ROOT / "data" / "events.csv").query("kind == 'jour férié'").date)
t = pd.date_range("2025-11-01", "2026-11-10 23:00", freq="h", tz="Europe/Paris")
day = pd.Series(t.strftime("%Y-%m-%d"))
week = np.array([290, 285, 300, 305, 330, 420, 510])  # Monday to Sunday
level = {}
for d in day.unique():
    when = pd.Timestamp(d)
    off = d in holidays and when.day_of_week < 5
    level[d] = week[when.day_of_week] * (rng.normal(1.45, 0.05) if off else 1) * (1 + 0.06 * np.cos((when.day_of_year - 20) / 365 * 2 * np.pi)) * rng.normal(1, 0.05)
share = np.array([HOURS.get(h, 0) for h in t.hour]) / sum(HOURS.values())
sold = rng.poisson(day.map(level).to_numpy() * share)
pd.DataFrame({"date": t.tz_convert("UTC").strftime("%Y-%m-%dT%H:%M:%S+00:00"), "croissants": sold}).to_csv(ROOT / "data" / "croissants_exemple.csv", index=False)
print(len(t), "hours")
