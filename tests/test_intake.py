"""Unknown data become a decision, and the forecast is tested on them."""

import json

import numpy as np
import pandas as pd
import pytest

from aot import condense, forecast as F, intake, sources, tidy, unseen
from aot.store import Store


@pytest.fixture()
def kit(monkeypatch, tmp_path):
    monkeypatch.setattr(sources, "KIT", tmp_path)
    return tmp_path


def french_sales(path):
    days = pd.date_range("2026-03-01", "2026-12-03")
    rows = [(d.strftime("%d/%m/%Y"), shop, 100 + 20 * (d.weekday() > 4), "12,50") for d in days for shop in ("Lyon", "Paris")]
    pd.DataFrame(rows, columns=["Date", "Magasin", "Qté", "Prix"]).to_csv(path, sep=";", index=False, encoding="utf-8-sig")


def test_group_counts_and_date_bounds_share_one_scan(tmp_path):
    queries = []
    with Store.brief(tmp_path / "db") as store:
        def run(sql):
            queries.append(sql)
            return store.session.query(sql, "DataFrame")

        table = "(SELECT toDateTime('2026-01-01','UTC') + number*60 AS t, if(number%2,'A','B') AS n, number%7 AS units FROM numbers(30000))"
        df = intake.summary(run, table, None)
        assert len(df) == 1000 and df.units.sum() == sum(i % 7 for i in range(30000))
        assert set(df.n) == {"A", "B"}
        assert len(queries) == 3  # sample, bounds and cardinalities, aggregation


def test_a_french_file_is_understood_and_loaded(kit):
    french_sales(kit / "Ventes (3).csv")
    path = intake.keep("Ventes (3).csv", (kit / "Ventes (3).csv").read_bytes())
    said = {"value": "Qté", "agg": "sum", "unit": "pains", "about": "pains vendus", "question": "les 7 prochains jours", "action": "préparer {value} pains"}
    source, spec = intake.add({"file": str(path)}, "Ventes (3)", lambda m: json.dumps(said))
    assert (source["time"], source["value"], source["step"]) == ("Date", "Qté", "day")
    assert spec["question"] == "Combien de pains prévoir pour les 7 prochains jours ?" and spec["horizon"] == 7
    store = Store()
    try:
        (report,) = sources.load(store)
        df = store.session.query(f"SELECT max(value) AS m FROM aot.raw WHERE series = '{source['name']}'", "DataFrame")
    finally:
        store.close()
    assert "error" not in report and df.m[0] == 240


def test_a_column_that_does_not_exist_is_never_used(kit):
    french_sales(kit / "v.csv")
    source, _ = intake.add({"file": str(kit / "v.csv")}, "v", lambda m: json.dumps({"value": "Chiffre secret"}))
    assert source["value"] in ("Qté", "Prix")


def test_data_without_dates_say_so_and_odd_files_are_refused(kit):
    (kit / "x.csv").write_text("a,b\nx,1\ny,2\n", encoding="utf-8")
    with pytest.raises(ValueError, match="dates"):
        intake.add({"file": str(kit / "x.csv")}, "x", lambda m: "{}")
    for name in ("run.sh", "../../a.py", "page.html"):
        with pytest.raises(ValueError):
            intake.keep(name, b"x")
    assert intake.keep("../../évasion.csv", b"x").parent == kit


def test_the_forecast_is_tested_on_hidden_periods_only(monkeypatch):
    seen = []

    def fake(context, horizon):
        seen.append(len(context))
        m = np.full(horizon, float(np.nanmean(context)))
        return F.QuantileForecast(np.array([0.1, 0.5, 0.9]), np.stack([m - 99, m, m + 99], axis=1))

    monkeypatch.setattr(F, "timestral_forecast", fake)
    t = pd.date_range("2026-09-01", "2026-12-01", freq="h", tz="UTC")
    y = pd.Series(100 + np.random.default_rng(1).normal(0, 10, len(t)), index=t)
    out = unseen.score(y, 24)
    assert out["unseen"] and out["periods"] == 12 and seen == [len(y) - k * 24 for k in range(12, 0, -1)]
    assert 0.1 < out["gain"] < 0.5  # the mean beats copying noise
    assert unseen.score(y.iloc[:100], 24) is None


def test_one_part_of_the_data_and_only_parts_that_exist(kit):
    french_sales(kit / "v.csv")
    source, spec = intake.add({"file": str(kit / "v.csv")}, "v", lambda m: json.dumps({"value": "Qté", "agg": "sum"}))
    assert source["parts"] == {"Magasin": ["Lyon", "Paris"]} and spec["parts"] == ["Lyon", "Paris"]
    whole, y = intake.part("v", {"Magasin": "paris"})
    assert whole["name"] == "v_paris" and y.max() == 120  # half of the two shops
    with pytest.raises(ValueError, match="Lyon"):
        intake.part("v", {"Magasin": "Nice"})
    with pytest.raises(ValueError):
        intake.part("v", {"Salaire": "x"})


def test_the_spread_of_a_total_is_measured_not_supposed():
    """Hours that vary on their own: adding all their high cases would exaggerate the risk about fivefold."""
    rng, levels = np.random.default_rng(3), np.array([0.1, 0.25, 0.5, 0.75, 0.9])
    row = 100 + 10 * np.array([-1.28, -0.67, 0, 0.67, 1.28])
    fc = F.QuantileForecast(levels, np.tile(row, (24, 1)))
    seen = [(rng.normal(100, 10, 24).sum(), fc, rng.normal(100, 10, 24).sum()) for _ in range(40)]
    out = unseen.total(seen, (3, 1))
    assert 0.15 < out["spread"] < 0.3  # 1 / sqrt(24) is 0.2
    assert out["cost_gain"] > 0.1


def test_a_log_of_events_is_counted_and_the_unfinished_hour_is_left_out(kit):
    t = pd.date_range("2026-11-01", "2026-11-20 10:20", freq="7min")
    pd.DataFrame({"event_time": t, "kind": ["a", "b"] * (len(t) // 2) + ["a"] * (len(t) % 2)}).to_csv(kit / "log.csv", index=False)
    source, spec = intake.add({"file": str(kit / "log.csv")}, "log", lambda m: json.dumps({"value": tidy.ROWS, "agg": "sum", "unit": "visites"}))
    assert (source["value"], source["step"], spec["unit"]) == (tidy.ROWS, "hour", "visites")
    store = Store()
    try:
        (report,) = sources.load(store)
    finally:
        store.close()
    assert report["last"].startswith("2026-11-20 08:00")  # 9 h in Paris: the hour of 10:20 is not over


@pytest.mark.parametrize("columns, first", [
    ({"timestamp": lambda t: t.values.astype("datetime64[s]").astype("int64")}, "2026-06-01 00:00"),
    ({"year": lambda t: t.year, "month": lambda t: t.month, "day": lambda t: t.day, "hour": lambda t: t.hour}, "2026-06-01 00:00"),
    ({"Date": lambda t: t.strftime("%d/%m/%Y"), "Heures": lambda t: t.strftime("%H:%M")}, "2026-06-01 00:00"),
])
def test_the_time_in_seconds_or_in_several_columns(columns, first):
    t = pd.date_range("2026-06-01", periods=200, freq="h")
    df = tidy.tidy(pd.DataFrame({k: f(t) for k, f in columns.items()} | {"n": range(200)}))
    assert len(df.columns) == 2 and str(pd.to_datetime(df[intake.time_column(df)]).iloc[0]).startswith(first)
    assert str(pd.to_datetime(df[intake.time_column(df)]).iloc[-1])[:16] == "2026-06-09 07:00"


def test_amounts_are_numbers_and_codes_stay_codes():
    df = pd.DataFrame({"d": ["2026-01-01", "2026-01-02"], "ca": ["1 234,50 €", "900,00 €"], "us": ["$1,234.50", "$900.00"], "code": ["0042", "0043"]})
    out = tidy.tidy(df)
    assert list(out.ca) == [1234.5, 900.0] and list(out.us) == [1234.5, 900.0] and list(out.code) == ["0042", "0043"]
    clean = df[["d", "code"]]
    assert tidy.tidy(clean) is clean


def test_too_little_data_says_so(kit):
    pd.DataFrame({"date": pd.date_range("2026-11-01", periods=12), "n": range(12)}).to_csv(kit / "c.csv", index=False)
    with pytest.raises(ValueError, match="12 jours"):
        intake.add({"file": str(kit / "c.csv")}, "c", lambda m: "{}")


@pytest.mark.parametrize("kind", ["parquet", "csv", "epoch.csv"])
def test_a_big_file_is_summed_up_by_clickhouse_and_gives_the_same_series(kit, monkeypatch, kind):
    t = pd.date_range("2026-10-26", "2026-11-20 10:20", freq="5min")  # after the change of hour, which the usual way leaves out
    df = pd.DataFrame({"created_at": t, "shop": np.where(np.arange(len(t)) % 2, "Lyon", "Paris"), "amount": np.arange(len(t)) % 7 + 0.5})
    if kind == "epoch.csv":
        df["created_at"] = t.values.astype("datetime64[s]").astype("int64")
    path = kit / f"log.{kind.rsplit('.', 1)[-1]}"
    df.to_parquet(path) if kind == "parquet" else df.to_csv(path, index=False)
    said = lambda m: json.dumps({"value": "amount", "agg": "sum", "unit": "euros"})  # noqa: E731
    series = []
    for big in (0, 10**12):
        monkeypatch.setattr(condense, "BIG", big)
        source, _ = intake.add({"file": str(path)}, "log", said)
        assert source["parts"] == {"shop": ["Lyon", "Paris"]} or source["parts"] == {"shop": ["Paris", "Lyon"]}
        series.append(sources.to_series(sources._read_file(None, source), source))
    assert series[0].sum() == pytest.approx(series[1].sum()) and series[0].index[0] == series[1].index[0] and len(series[0]) == len(series[1])
