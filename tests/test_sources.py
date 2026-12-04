"""The team's own data: files and ClickHouse Cloud queries become series every tool can use."""

import io
import json

import numpy as np
import pandas as pd
import pytest

from aot import decision, forecast as F, sources, tracing, trends
from aot.store import Store, check_select, series_sql


@pytest.fixture()
def store():
    s = Store()
    yield s
    s.close()


def hourly(store, name):
    df = store.session.query(check_select(series_sql(name)), "DataFrame")
    return pd.Series(df.iloc[:, 1].to_numpy(dtype=float), index=pd.to_datetime(df.iloc[:, 0], utc=True))


def toml(tmp_path, **fields):
    lines = ["[[source]]"] + [f"{k} = {json.dumps(v)}" for k, v in fields.items()]
    p = tmp_path / "sources.toml"
    p.write_text("\n".join(lines))
    return p


def sales_csv(tmp_path):
    """Three days of sales, with nothing on the second day."""
    p = tmp_path / "ventes.csv"
    p.write_text("date,magasin,quantite\n2026-11-02 09:15,12,3\n2026-11-02 17:40,12,4\n2026-11-02 10:00,7,100\n2026-11-04 12:00,12,5\n")
    return p


def test_a_kit_file_becomes_a_daily_series(store, tmp_path):
    cfg = toml(tmp_path, name="ventes", file=str(sales_csv(tmp_path)), time="date", value="quantite",
               step="day", agg="sum", where="magasin = 12", empty="zero", tz="Europe/Paris")
    (r,) = sources.load(store, cfg)
    assert "error" not in r, r
    y = hourly(store, "ventes")
    assert list(y) == [7.0, 0.0, 5.0]  # the day without sales is 0, shop 7 is filtered out
    assert [t.strftime("%m-%d") for t in y.index] == ["11-02", "11-03", "11-04"]


def test_a_missing_step_stays_missing_by_default(store, tmp_path):
    cfg = toml(tmp_path, name="ventes", file=str(sales_csv(tmp_path)), time="date", value="quantite", step="day", agg="sum")
    sources.load(store, cfg)
    assert len(hourly(store, "ventes")) == 2


def test_local_times_are_converted_for_hourly_data():
    s = sources.check_source({"name": "x", "file": "f", "time": "t", "value": "v", "tz": "Europe/Paris"})
    df = pd.DataFrame({"t": ["2026-11-02 18:00", "2026-11-02 19:00"], "v": [1, 2]})
    y = sources.to_series(df, s)
    assert y.index[0].strftime("%H:%M %Z") == "17:00 UTC"  # 18:00 in Paris in winter


def test_one_broken_source_does_not_stop_the_others(store, tmp_path):
    p = tmp_path / "sources.toml"
    p.write_text(
        '[[source]]\nname = "absent"\nfile = "nope.csv"\ntime = "t"\nvalue = "v"\n'
        f'[[source]]\nname = "ventes"\nfile = {json.dumps(str(sales_csv(tmp_path)))}\ntime = "date"\nvalue = "quantite"\nstep = "day"\n'
    )
    bad, good = sources.load(store, p)
    assert "not found" in bad["error"] and good["steps"] == 2


def test_a_french_csv_is_read_as_french(store, tmp_path):
    p = tmp_path / "boulangerie.csv"
    p.write_text("jour;croissants\n13/09/2026;120,5\n14/09/2026;98\n", encoding="utf-8")
    (r,) = sources.load(store, toml(tmp_path, name="croissants", file=str(p), time="jour", value="croissants", step="day"))
    assert "error" not in r, r
    y = hourly(store, "croissants")
    assert list(y) == [120.5, 98.0] and y.index[0].strftime("%d %B") == "13 September"


def test_ambiguous_dates_are_asked_not_guessed(store, tmp_path):
    p = tmp_path / "x.csv"
    p.write_text("jour,v\n03/09/2026,1\n04/09/2026,2\n")
    (r,) = sources.load(store, toml(tmp_path, name="x", file=str(p), time="jour", value="v", step="day"))
    assert "dayfirst" in r["error"]
    (r,) = sources.load(store, toml(tmp_path, name="x", file=str(p), time="jour", value="v", step="day", dayfirst=True))
    assert "error" not in r and hourly(store, "x").index[0].strftime("%d %B") == "03 September"


def test_a_wrong_column_names_the_right_ones(store, tmp_path):
    cfg = toml(tmp_path, name="ventes", file=str(sales_csv(tmp_path)), time="jour", value="quantite")
    (r,) = sources.load(store, cfg)
    assert "'jour' not found" in r["error"] and "'date'" in r["error"]


@pytest.mark.parametrize(
    "fields, message",
    [
        ({"name": "a b", "file": "f", "time": "t", "value": "v"}, "name"),
        ({"name": "a", "time": "t", "value": "v"}, "either 'file' or 'cloud_sql'"),
        ({"name": "a", "file": "f", "value": "v"}, "time"),
        ({"name": "a", "file": "f", "time": "t", "value": "v", "step": "month"}, "step"),
    ],
)
def test_bad_sources_are_refused(fields, message):
    with pytest.raises(ValueError, match=message):
        sources.check_source(dict(fields))


def test_cloud_query_is_sent_read_only_and_errors_are_readable(store, tmp_path, monkeypatch):
    for k, v in {"HOST": "example.invalid", "PORT": "8443", "USER": "default", "PASSWORD": "secret"}.items():
        monkeypatch.setenv(f"CLICKHOUSE_{k}", v)
    seen = {}

    def fake(req, timeout):
        seen["url"], seen["sql"] = req.full_url, req.data.decode()
        rows = "ts,qty\n" + "\n".join(f"2026-11-01 {h:02d}:00:00,{h}" for h in range(24))
        return io.BytesIO(rows.encode())

    monkeypatch.setattr(sources.urllib.request, "urlopen", fake)
    cfg = toml(tmp_path, name="demande", cloud_sql="SELECT ts, qty FROM kit.demand", time="ts", value="qty", agg="sum")
    (r,) = sources.load(store, cfg)
    assert r["steps"] == 24 and "readonly=1" in seen["url"] and "secret" not in seen["url"]

    def refused(req, timeout):
        raise sources.urllib.error.HTTPError(req.full_url, 500, "x", {}, io.BytesIO(b"Code: 60. Unknown table kit.demand"))

    monkeypatch.setattr(sources.urllib.request, "urlopen", refused)
    (r,) = sources.load(store, cfg)
    assert "Unknown table" in r["error"] and "secret" not in r["error"]


def test_daily_team_data_works_with_trends_and_decisions(store, tmp_path, monkeypatch):
    days = pd.date_range("2026-08-01", periods=90, freq="D")
    weekend = np.where(days.day_of_week == 5, 60, 0)  # a Saturday peak
    csv = tmp_path / "v.csv"
    pd.DataFrame({"date": days.strftime("%Y-%m-%d"), "n": 100 + np.arange(90) + weekend}).to_csv(csv, index=False)
    sources.load(store, toml(tmp_path, name="ventes", file=str(csv), time="date", value="n", step="day", agg="sum"))
    y = hourly(store, "ventes")
    r = trends.analyse(y.index, y.to_numpy())
    assert r["period"] == "7 days 00:00:00" and r["seasonality"]["peak_at"] == "Saturday"
    assert r["trend_slope"]["28d"]["per_day"] == pytest.approx(1.0, rel=0.1)

    def fake(context, horizon):
        m = np.full(horizon, 150.0)
        return F.QuantileForecast(np.array([0.1, 0.5, 0.9]), np.stack([m - 10, m, m + 10], axis=1))

    monkeypatch.setattr(F, "timestral_forecast", fake)
    monkeypatch.setattr(decision.unseen, "score", lambda *a, **k: None)
    spec = {"name": "stock", "question": "Combien commander ?", "series_sql": "ventes", "horizon": 7, "unit": "pièces",
            "kind": "quantity", "cost_under": 4, "cost_over": 1, "action": "commander {value} pièces"}
    out = decision.propose(store, spec, tracing.Tracer(None), allow_untraced=True,
                           llm=lambda m: json.dumps({"value": 1100, "rationale": "r", "confidence": "medium"}))
    assert out["status"] == "proposed" and out["reference"]["value"] == pytest.approx(7 * 160)


def test_an_unreachable_cloud_is_tried_once(store, tmp_path, monkeypatch):
    for k, v in {"HOST": "example.invalid", "PORT": "8443", "USER": "default", "PASSWORD": "secret"}.items():
        monkeypatch.setenv(f"CLICKHOUSE_{k}", v)
    calls = []

    def down(req, timeout):
        calls.append(timeout)
        raise TimeoutError("timed out")

    monkeypatch.setattr(sources.urllib.request, "urlopen", down)
    p = tmp_path / "sources.toml"
    block = '[[source]]\nname = "{}"\ncloud_sql = "SELECT 1"\ntime = "t"\nvalue = "v"\n'
    p.write_text(block.format("a") + block.format("b"))
    report = sources.load(store, p)
    assert len(calls) == 1 and all("error" in r for r in report)
