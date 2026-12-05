"""One total, several places: each part has its own forecast, and together they say what the whole says."""

import json

import numpy as np
import pandas as pd
import pytest

from aot import decision as D, forecast as F, share, sources, tracing
from aot.store import Store, regular_series


@pytest.fixture()
def proposal(monkeypatch, tmp_path):
    monkeypatch.setattr(sources, "KIT", tmp_path)

    def fake(context, horizon):
        m = np.full(horizon, float(np.nanmean(context[-24:])))
        return F.QuantileForecast(np.array([0.1, 0.5, 0.9]), np.stack([m * 0.8, m, m * 1.2], axis=1))

    monkeypatch.setattr(F, "timestral_forecast", fake)
    t = pd.date_range("2026-10-26", "2026-11-25 23:00", freq="h")
    df = pd.concat([pd.DataFrame({"t": t, "shop": n, "v": k}) for n, k in (("big", 30), ("small", 10))])
    df.to_csv(tmp_path / "x.csv", index=False)
    s = {"name": "x", "file": str(tmp_path / "x.csv"), "time": "t", "value": "v", "step": "hour", "agg": "sum", "tz": "Europe/Paris", "parts": {"shop": ["big", "small"]}}
    (tmp_path / "x.source.json").write_text(json.dumps(sources.check_source(s)), encoding="utf-8")
    y = sources.to_series(df, s | {"empty": "missing"})
    spec = {"name": "x", "question": "Combien ?", "series_sql": "x", "horizon": 24, "unit": "pains", "kind": "quantity", "cost_under": 1, "cost_over": 1, "action": "faire {value}"}
    with Store.brief(tmp_path / "db") as log:
        r = D.propose(log, spec, tracing.Tracer(None), lambda m: json.dumps({"value": 960, "rationale": "r", "confidence": "low"}), True, regular_series(y.index, y.to_numpy()))
        return log.proposal(r["id"])


def test_the_parts_add_up_to_the_whole(proposal):
    out = share.split(proposal, tracing.Tracer(None))
    assert out["column"] == "shop" and [p["name"] for p in out["parts"]] == ["big", "small"] and out["share"] == 1
    middle = [p["totals"][out["levels"].index(0.5)] for p in out["parts"]]
    assert sum(middle) == pytest.approx(24 * 40, rel=0.01) and middle[0] == pytest.approx(3 * middle[1], rel=0.01)


def test_data_without_parts_say_so(proposal):
    with pytest.raises(ValueError, match="découpées"):
        share.split(proposal | {"spec": proposal["spec"] | {"series_sql": "autre"}}, tracing.Tracer(None))
