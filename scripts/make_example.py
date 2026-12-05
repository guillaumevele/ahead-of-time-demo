"""The invented bakeries of the demo: croissants sold each hour in five shops, 12 months. Every figure is made up; the seed is fixed.

    uv run python scripts/make_example.py
"""

from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
HOURS = {7: 14, 8: 26, 9: 22, 10: 13, 11: 8, 12: 6, 13: 5, 14: 3, 15: 4, 16: 9, 17: 8, 18: 4, 19: 2}  # share of the day, roughly
SHOPS = {  # usual day, Monday to Sunday: an office district is not a Sunday market
    "Bastille": [300, 295, 310, 315, 340, 430, 520], "Opéra": [420, 430, 435, 430, 410, 210, 120], "Montmartre": [180, 175, 185, 190, 230, 390, 460],
    "Belleville": [210, 205, 215, 215, 240, 300, 330], "Vaugirard": [150, 150, 160, 155, 170, 240, 290]}
HOLIDAY = {"Bastille": 1.45, "Opéra": 0.4, "Montmartre": 1.8, "Belleville": 1.3, "Vaugirard": 1.5}  # offices are closed, tourists are not

rng = np.random.default_rng(11)
holidays = set(pd.read_csv(ROOT / "data" / "events.csv").query("kind == 'jour férié'").date)
t = pd.date_range("2025-11-01", "2026-11-10 23:00", freq="h", tz="Europe/Paris")
t = t[t.hour.isin([*HOURS, 23])]  # 23 h closes the day
day, share = pd.Series(t.strftime("%Y-%m-%d")), np.array([HOURS.get(h, 0) for h in t.hour]) / sum(HOURS.values())
mood = {d: rng.normal(1, 0.045) for d in day.unique()}  # the weather is the same for all
rows = []
for shop, week in SHOPS.items():
    level = {}
    for d in day.unique():
        when = pd.Timestamp(d)
        off = HOLIDAY[shop] * rng.normal(1, 0.04) if d in holidays and when.day_of_week < 5 else 1
        level[d] = week[when.day_of_week] * off * mood[d] * (1 + 0.06 * np.cos((when.day_of_year - 20) / 365 * 2 * np.pi)) * rng.normal(1, 0.05)
    rows.append(pd.DataFrame({"date": t.tz_convert("UTC").strftime("%Y-%m-%dT%H:%M:%S+00:00"), "boutique": shop, "croissants": rng.poisson(day.map(level).to_numpy() * share)}))
out = pd.concat(rows).sort_values(["date", "boutique"])
out.to_csv(ROOT / "data" / "croissants_exemple.csv", index=False)
print(len(out), "rows", out[out.date.str[:10] == "2026-11-09"].croissants.sum(), "on 9 November")
