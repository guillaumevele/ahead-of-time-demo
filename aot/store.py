"""ClickHouse storage (embedded engine via chDB).

Two things live here:
- `raw`: the frozen public series, loaded from the CSV snapshots.
- `action_log`: an append-only event log for proposed actions. Nothing is ever
  updated in place; the status of an action is the latest event for its id.
"""

from __future__ import annotations

import json
import re
from contextlib import closing
import time
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
from chdb import session

from . import projects

ROOT = Path(__file__).resolve().parent.parent
SNAPSHOT = ROOT / "data" / "eco2mix_national_tr_snapshot.csv"

# name -> (file, timestamp column, value column, readings expected per hour)
SERIES = {
    "fr_load": (SNAPSHOT, "date_heure", "consommation", 4),
    "paris_bike": (ROOT / "data" / "paris_bike_sebastopol_sn_snapshot.csv", "date", "sum_counts", 1),
}
# Kept apart from SERIES, which the preregistered backtest goes through.
MORE_SERIES = {"paris_bike_year": (ROOT / "data" / "paris_bike_sebastopol_sn_year.csv", "date", "sum_counts", 1)}
GRID_START, GRID_END = "2026-09-01 00:00:00", "2026-11-19 00:00:00"  # UTC, end exclusive
DEFAULT_DB_PATH = projects.places(projects.current())[0]  # the project that is open

EVENTS = ("proposed", "invalid", "approved", "rejected", "executed_dry_run")


# What each series counts, for a person and for the agent. Sources of the team: "about" in sources.toml.
ABOUT = {"fr_load": "électricité consommée en France, en MW", "paris_bike": "vélos au compteur Sébastopol à Paris, trois mois",
         "paris_bike_year": "vélos au compteur Sébastopol à Paris, treize mois, la plus récente"}
UNITS = {"fr_load": "MW", "paris_bike": "passages", "paris_bike_year": "passages"}
MAX_POINTS = 24 * 400
_SERIES_NAME = re.compile(r"[A-Za-z0-9_-]+")
# Anything that reaches outside aot.raw, or that could lift the limits set around a query.
_FORBIDDEN = re.compile(
    r"\b(file|url|s3|s3cluster|gcs|azureblobstorage|hdfs|remote|remotesecure|cluster|clusterallreplicas"
    r"|executable|python|mysql|postgresql|mongodb|redis|sqlite|jdbc|odbc|input|merge|dictionary"
    r"|iceberg|deltalake|hudi|urlcluster|filecluster)\s*\(|\bsystem\s*\.|\baction_log\b"
    r"|\b(settings|format|into|outfile)\b|--|/\*|#",
    re.IGNORECASE,
)


def check_select(sql: str) -> str:
    """One read-only SELECT over aot.raw, or ValueError with a readable reason."""
    text = sql.strip().rstrip(";")
    if not re.match(r"(select|with)\b", text, re.IGNORECASE) or ";" in text:
        raise ValueError("only a single SELECT (or WITH ... SELECT) is allowed")
    if _FORBIDDEN.search(text):
        raise ValueError("this query reads outside aot.raw; only aot.raw can be queried")
    return text


def regular_series(times, values) -> pd.Series:
    """Sort, drop duplicate times and put on a regular grid (gaps as NaN), sizes checked first."""
    t = pd.DatetimeIndex(pd.to_datetime(times, utc=True))
    if len(t) < 2:
        raise ValueError("the query returned fewer than two rows")
    if len(t) > MAX_POINTS:
        raise ValueError(f"too many points ({len(t)}); aggregate or filter to at most {MAX_POINTS}")
    s = pd.Series(pd.to_numeric(pd.Series(values), errors="coerce").to_numpy(dtype=float), index=t).sort_index()
    s = s[~s.index.duplicated(keep="last")]
    step = pd.Series(s.index).diff().dropna().median()
    if pd.isna(step) or step < pd.Timedelta(minutes=1):
        raise ValueError("the time step must be at least one minute")
    span = int((s.index[-1] - s.index[0]) / step) + 1  # size of the regular grid, before building it
    if span > MAX_POINTS:
        raise ValueError(f"the regular grid would have {span} points; at most {MAX_POINTS}")
    return s.reindex(pd.date_range(s.index[0], s.index[-1], freq=step))


def series_sql(name_or_sql: str) -> str:
    """Accept a series name ("paris_bike") as well as a SELECT of (time, value).

    Agents guess `SELECT value FROM paris_bike`: on 2026-12-03 Vibe tried twelve variants and
    gave up. A bare name now means "this series, hourly averages"."""
    text = name_or_sql.strip().strip("`\"'")
    if _SERIES_NAME.fullmatch(text):
        return (
            f"SELECT toStartOfHour(ts) AS t, avg(value) AS v FROM aot.raw "
            f"WHERE series = '{text}' GROUP BY t ORDER BY t"
        )
    return name_or_sql


def _open(path: str, wait: float = 30.0) -> session.Session:
    """The embedded ClickHouse lets one process at a time open a database: wait for our turn.
    Vibe proposing, the decision screen and a terminal review all take turns on the same file."""
    deadline = time.monotonic() + wait
    while True:
        try:
            return session.Session(path)
        except Exception as exc:
            if "Cannot lock file" not in str(exc) or time.monotonic() > deadline:
                raise
            time.sleep(0.4)


class Store:
    def __init__(self, path: str | Path | None = None):
        """`path=None` gives a throwaway in-memory session (used by the backtest and tests)."""
        self.session = _open(str(path)) if path else session.Session()
        q = self.session.query
        q("CREATE DATABASE IF NOT EXISTS aot")
        q(
            "CREATE TABLE IF NOT EXISTS aot.raw "
            "(series LowCardinality(String), ts DateTime64(0, 'UTC'), value Float64) "
            "ENGINE = MergeTree ORDER BY (series, ts)"
        )
        q(
            "CREATE TABLE IF NOT EXISTS aot.action_log "
            "(id String, event LowCardinality(String), ts DateTime64(6, 'UTC'), "
            "actor String, payload String) ENGINE = MergeTree ORDER BY (id, ts)"
        )
        q(  # every forecast, kept for later: one row per future step and quantile level
            "CREATE TABLE IF NOT EXISTS aot.forecasts "
            "(forecast_id String, made_at DateTime64(3, 'UTC'), series String, stage LowCardinality(String), "
            "model LowCardinality(String), model_size LowCardinality(String), model_revision String, "
            "step UInt16, ts DateTime64(0, 'UTC'), level Float32, value Float64) "
            "ENGINE = MergeTree ORDER BY (series, made_at, forecast_id, stage, step, level)"
        )

    def lock(self) -> None:
        """Read-only from here on, before any query an agent may have written.
        Size and time limits are set first, so that a query cannot raise them."""
        for setting in (f"max_result_rows = {MAX_POINTS + 1}", "result_overflow_mode = 'throw'",
                        "max_execution_time = 30", "max_memory_usage = 1000000000", "readonly = 1"):
            self.session.query(f"SET {setting}")

    closed = False

    def close(self) -> None:
        if not self.closed:
            self.session.close()
        self.closed = True

    # --- time series -----------------------------------------------------

    def load_series(self, name: str = "fr_load") -> int:
        """Idempotent load of one frozen CSV. Returns the row count for that series."""
        csv_path, ts_col, value_col, _ = (SERIES | MORE_SERIES)[name]
        path = str(csv_path.resolve()).replace("'", "\\'")
        self.session.query(f"ALTER TABLE aot.raw DELETE WHERE series = '{name}' SETTINGS mutations_sync = 2")
        self.session.query(
            f"INSERT INTO aot.raw SELECT '{name}', {ts_col}, {value_col} "
            f"FROM file('{path}', CSVWithNames, "
            f"'{ts_col} DateTime64(0, \'\'UTC\'\'), {value_col} Float64')"
        )
        df = self.session.query(f"SELECT count() AS n FROM aot.raw WHERE series = '{name}'", "DataFrame")
        return int(df.n[0])

    def hourly(self, name: str = "fr_load") -> pd.Series:
        """Hourly values on a gap-free UTC grid covering the whole snapshot range.

        An hour is kept only if all its expected readings are present (4 quarter-hours
        for the load series). Missing hours are emitted as NaN by `WITH FILL`, never
        interpolated.
        """
        per_hour = SERIES[name][3]
        df = self.session.query(
            f"""
            SELECT h, v FROM (
                SELECT toStartOfHour(ts) AS h, toNullable(avg(value)) AS v
                FROM aot.raw WHERE series = '{name}' GROUP BY h HAVING count() = {per_hour}
            ) ORDER BY h WITH FILL
                FROM toDateTime('{GRID_START}', 'UTC') TO toDateTime('{GRID_END}', 'UTC')
                STEP toIntervalHour(1)
            """,
            "DataFrame",
        )
        return pd.Series(df.v.to_numpy(dtype=float), index=pd.DatetimeIndex(df.h), name=name)

    # --- action log --------------------------------------------------------

    @classmethod
    def brief(cls, path: str | Path | None = None):
        """The persistent store for one short operation: `with Store.brief() as store: ...`."""
        return closing(cls(path or DEFAULT_DB_PATH))

    def log_event(self, action_id: str, event: str, actor: str, payload: dict) -> None:
        if event not in EVENTS:
            raise ValueError(f"unknown event {event!r}")
        df = pd.DataFrame(  # noqa: F841 - read by chDB through the Python() table function
            [
                {
                    "id": action_id,
                    "event": event,
                    "ts": datetime.now(timezone.utc),
                    "actor": actor,
                    "payload": json.dumps(payload, sort_keys=True),
                }
            ]
        )
        self.session.query("INSERT INTO aot.action_log SELECT * FROM Python(df)")

    def log_forecast(self, forecast_id: str, series: str, times, levels, quantiles, stage: str,
                     model: str, revision: str = "") -> int:
        """One forecast, as it was made: when, by which model and which size, every step and every level.
        `stage` says what it is: "timestral" is the model's own output, "final" what the agent was shown."""
        size = re.search(r"(\d+(?:\.\d+)?[MB])\b", model)
        made_at = datetime.now(timezone.utc)
        rows = [{"forecast_id": forecast_id, "made_at": made_at, "series": series, "stage": stage, "model": model,
                 "model_size": size.group(1) if size else "", "model_revision": revision, "step": k,
                 "ts": pd.Timestamp(t).tz_localize("UTC") if pd.Timestamp(t).tzinfo is None else pd.Timestamp(t).tz_convert("UTC"),
                 "level": float(lv), "value": float(quantiles[k][j])}
                for k, t in enumerate(times) for j, lv in enumerate(levels)]
        df = pd.DataFrame(rows)  # noqa: F841 - read by chDB through the Python() table function
        self.session.query("INSERT INTO aot.forecasts SELECT * FROM Python(df)")
        return len(rows)

    def forecasts(self, forecast_id: str | None = None) -> pd.DataFrame:
        where = "" if forecast_id is None else "WHERE forecast_id = unhex({id:String})"
        return self.session.query(
            f"SELECT * FROM aot.forecasts {where} ORDER BY made_at, stage, step, level", "DataFrame",
            params=None if forecast_id is None else self._id(forecast_id),
        )

    @staticmethod
    def _id(value: str) -> dict[str, str]:
        # ClickHouse interprets backslash escapes even in String parameters.
        return {"id": value.encode().hex()}

    def events(self, action_id: str | None = None) -> pd.DataFrame:
        # Keep the original row indices in the public history, even when filtered.
        df = self.session.query(
            "SELECT id, event, ts, actor, payload FROM aot.action_log ORDER BY ts", "DataFrame"
        )
        return df if action_id is None else df[df.id == action_id]

    def status(self, action_id: str) -> str | None:
        ev = self.session.query(
            "SELECT event FROM aot.action_log WHERE id = unhex({id:String}) ORDER BY ts",
            "DataFrame", params=self._id(action_id),
        )
        return None if ev.empty else str(ev.event.iloc[-1])

    def proposal(self, action_id: str) -> dict | None:
        ev = self.session.query(
            "SELECT payload FROM aot.action_log WHERE id = unhex({id:String}) AND event = 'proposed' ORDER BY ts LIMIT 1",
            "DataFrame", params=self._id(action_id),
        )
        return None if ev.empty else json.loads(ev.payload.iloc[0])
