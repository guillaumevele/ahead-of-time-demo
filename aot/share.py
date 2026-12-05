"""One total, several places: how much for each?

Every part of the data (a shop, a station, a ward) gets its own forecast. They are scaled so that together they say the
same as the forecast of the whole. Whatever the total is, it is then shared so that each part has the same chance to have
enough: for equal costs, that is the split that costs least, and it is one a person can explain. The page does the last
step, so that moving the total moves everything at once."""

from __future__ import annotations

from dataclasses import replace

import numpy as np
import pandas as pd

from . import forecast as F
from . import note as N
from . import sources
from .store import MAX_POINTS, Store, regular_series

MOST = 8  # parts shown; the others are kept together


def split(p: dict, tracer) -> dict:
    """What each part may need: one total for each level of the forecast."""
    source = next((s for s in sources.read_config() if s["name"] == p["spec"]["series_sql"]), None)
    cuts = {c: v for c, v in ((source or {}).get("parts") or {}).items() if len(v) > 1}
    if not cuts:
        raise ValueError("Ces données ne sont pas découpées par lieu ou par produit.")
    column = min(cuts, key=lambda c: len(cuts[c]))
    store = Store()
    try:
        df = sources._read_file(store, source)
    finally:
        store.close()
    ch, horizon = p["chart"], p["spec"]["horizon"]
    start = pd.Timestamp(ch["future"]["time"][0])
    size = df.groupby(df[column].astype(str))[source["value"]].sum().sort_values(ascending=False)
    names = [str(n) for n in size.index[:MOST]]
    spread, parts, told = (p.get("tested") or {}).get("spread", 1.0), [], p.get("context")
    known = N.events() if told else None
    if told:  # the latest ones are enough, for each part
        known = known[(known.kind == told["kind"]) & (known.date < pd.Timestamp(told["date"]).date())].tail(9)
    for name in names:
        with tracer.observe("tool", "timestral.part", input={column: name, "horizon": horizon}) as obs:
            y = sources.to_series(df[df[column].astype(str) == name], source)
            y = y[y.index < start]
            end = start - (y.index[1] - y.index[0])
            y = y.reindex(pd.date_range(y.index[0], end, freq=y.index[1] - y.index[0]), fill_value=0.0 if source["empty"] == "zero" else None).iloc[-(MAX_POINTS - 24):]
            y = regular_series(y.index, y.to_numpy())
            fc, effect = F.timestral_forecast(y.to_numpy(), horizon), None
            if told:  # a holiday empties one district and fills another: measured for each part
                day = pd.Timestamp(told["date"]).date()
                past = N.comparable(y, told["kind"], day, known)
                effect = float(np.median([e["ratio"] for e in past])) if len(past) >= N.ENOUGH else told["factor"]
                q = fc.quantiles.copy()
                q[N._local(N.future(y, horizon)).date == day] *= effect
                fc = replace(fc, quantiles=q)
            mid = fc.median.sum()
            totals = [max(0.0, float(mid + spread * (v - mid))) for v in fc.quantiles.sum(axis=0)]
            obs.update(output={"middle": round(float(mid), 1), "effect": effect})
            parts.append({"name": name, "middle": float(mid), "totals": totals, "effect": effect and round(effect, 2)})
    levels = [float(v) for v in fc.levels]
    half = ch["future"]["levels"].index(0.5)
    whole = sum(row[half] for row in ch["future"]["quantiles"]) * float(size[names].sum() / size.sum())
    k = whole / max(1e-9, sum(x["middle"] for x in parts))  # together they say what the whole says, with what the team told
    return {"column": column, "levels": levels, "unit": p["spec"]["unit"], "rest": len(size) - len(names), "share": round(float(size[names].sum() / size.sum()), 4),
            "parts": [{"name": x["name"], "totals": [round(v * k, 2) for v in x["totals"]], "effect": x["effect"]} for x in parts]}
