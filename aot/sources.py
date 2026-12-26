"""The team's own data: a file from the starter kit, or a ClickHouse Cloud query.

`sources.toml`, at the root of the repository (git-ignored; copy `sources.example.toml`):

    [[source]]
    name = "ventes"                  # the series name agents will use
    file = "data/kit/ventes.csv"     # csv, tsv, parquet, json, jsonl (.gz allowed)
    time = "date"                    # column with the time
    value = "quantite"               # column with the number to forecast
    step = "day"                     # "hour" (default), "day" or "week"
    agg = "sum"                      # how rows combine in one step: "sum", "avg", "max", "min", "count"
    tz = "Europe/Paris"              # optional: the zone of times written without one (default UTC)
    dayfirst = true                  # optional: 03/09/2026 is 3 September (asked only if ambiguous)
    empty = "zero"                   # optional: a step without rows is 0 ("zero") or missing ("missing", default)
    where = "magasin = 12"           # optional, a ClickHouse condition (files only)
    about = "ventes du magasin"      # optional: what it counts, for the agent
    unit = "pains"                   # optional

    [[source]]
    name = "demande"
    cloud_sql = "SELECT ts, qty FROM kit.demand"   # read-only query on ClickHouse Cloud
    time = "ts"
    value = "qty"
    step = "hour"
    agg = "sum"

Each source becomes one series of `aot.raw`, with one row per step, before the session is
locked read-only. Every tool then works on it unchanged: trends, forecast, the critic,
proposals. The person who writes the file is trusted; agents never write it.

Cloud queries are sent over HTTPS with `readonly = 1`, so ClickHouse Cloud itself refuses any
write (checked on 2026-12-03: CREATE TABLE refused, and a query cannot lift the setting).
"""

from __future__ import annotations

import io
import json
import os
import sys
import tomllib
import urllib.error
import urllib.parse
import urllib.request
from base64 import b64encode
from contextlib import closing
from pathlib import Path

import pandas as pd

from . import projects
from .store import _SERIES_NAME, MAX_POINTS, ROOT, Store

DEFAULT_PATH = ROOT / "sources.toml"
KIT = Path(os.environ.get("AOT_KIT", projects.places(projects.current())[1]))  # data dropped on the page, see aot/intake.py
STEPS = {"hour": "h", "day": "D", "week": "W-MON"}  # fixed lengths only: forecasting needs a regular step
AGGS = {"sum": "sum", "avg": "mean", "max": "max", "min": "min", "count": "count"}
CLOUD_ROWS = 2_000_000
CLOUD_TIMEOUT = 45  # an idle ClickHouse Cloud service took 28 s to wake up on 2026-12-03


def read_config(path: Path | str | None = None) -> list[dict]:
    p = Path(path) if path else Path(os.environ.get("AOT_SOURCES", DEFAULT_PATH))
    sources = tomllib.loads(p.read_text(encoding="utf-8")).get("source", []) if p.exists() else []
    if path is None:
        taken = {s.get("name") for s in sources}  # what a person wrote in sources.toml wins
        dropped = [json.loads(f.read_text(encoding="utf-8")) for f in sorted(KIT.glob("*.source.json"))]
        sources += [s for s in dropped if s.get("name") not in taken]
    for s in sources:
        check_source(s)
    names = [s["name"] for s in sources]
    if len(set(names)) != len(names):
        raise ValueError("sources.toml: two sources share the same name")
    return sources


def check_source(s: dict) -> dict:
    if not _SERIES_NAME.fullmatch(str(s.get("name", ""))):
        raise ValueError("source: 'name' is required (letters, digits, - and _ only)")
    where = f"source '{s['name']}': "
    if bool(s.get("file")) == bool(s.get("cloud_sql")):
        raise ValueError(where + "give either 'file' or 'cloud_sql'")
    for key in ("time", "value"):
        if not isinstance(s.get(key), str) or not s[key]:
            raise ValueError(where + f"'{key}' (a column name) is required")
    s.setdefault("step", "hour")
    s.setdefault("agg", "avg")
    s.setdefault("tz", "UTC")
    s.setdefault("empty", "zero" if s["agg"] == "count" else "missing")
    if s["empty"] not in ("zero", "missing"):
        raise ValueError(where + "empty must be 'zero' or 'missing'")
    if s["step"] not in STEPS:
        raise ValueError(where + f"step must be one of {list(STEPS)}")
    if s["agg"] not in AGGS:
        raise ValueError(where + f"agg must be one of {list(AGGS)}")
    return s


# --- reading ---------------------------------------------------------------


TEXT_FILES = (".csv", ".tsv", ".txt")


def _read_file(store: Store | None, s: dict) -> pd.DataFrame:
    path = Path(s["file"]).expanduser()
    path = path if path.is_absolute() else ROOT / path
    if not path.exists():
        raise FileNotFoundError(f"source '{s['name']}': file not found: {s['file']}")
    text = Path(path.name.removesuffix(".gz")).suffix.lower() in TEXT_FILES
    excel = path.suffix.lower() == ".xlsx"
    if store is None and (s.get("where") or not (text or excel)):
        with closing(Store()) as db:
            return _read_file(db, s)
    if text:
        df = _read_text(path)
    elif excel:
        df = max(pd.read_excel(path, sheet_name=None).values(), key=len)  # the longest sheet
    else:
        quoted = str(path.resolve()).replace("\\", "\\\\").replace("'", "\\'")
        df = store.session.query(f"SELECT * FROM file('{quoted}')", "DataFrame")
    for column, value in (s.get("only") or {}).items():  # one shop, one product
        df = df[df[column].astype(str) == str(value)]
    if s.get("where"):
        rows = df  # noqa: F841 - read by chDB through the Python() table function
        df = store.session.query(f"SELECT * FROM Python(rows) WHERE {s['where']}", "DataFrame")
    return df


def _read_text(path: Path) -> pd.DataFrame:
    """csv, tsv or txt: the separator is found, and French files (';', decimal comma) are read as such."""
    import csv
    import gzip

    opener, code = gzip.open if path.name.endswith(".gz") else open, "utf-8-sig"
    try:
        with opener(path, "rt", encoding=code) as f:
            while f.read(1 << 20):
                pass
    except UnicodeDecodeError:  # an export from Excel, on Windows
        code = "cp1252"
    with opener(path, "rt", encoding=code, errors="replace") as f:
        sample = f.read(64_000)
    head = sample.splitlines()[0] if sample else ""
    try:
        sep = csv.Sniffer().sniff(head, delimiters=",;\t|").delimiter
    except csv.Error:
        sep = ","
    df = pd.read_csv(path, sep=sep, encoding=code, encoding_errors="replace", decimal="," if sep == ";" else ".")
    df.columns = [str(c).strip() for c in df.columns]
    return df


def cloud_credentials() -> dict:
    """CLICKHOUSE_* from the environment, or from the dotenv file named by AOT_CLICKHOUSE_FILE."""
    keys = ("CLICKHOUSE_HOST", "CLICKHOUSE_PORT", "CLICKHOUSE_USER", "CLICKHOUSE_PASSWORD")
    out = {k: os.environ[k] for k in keys if os.environ.get(k)}
    path = os.environ.get("AOT_CLICKHOUSE_FILE", "~/.config/clickhouse/ahead-of-time.env")
    if len(out) < len(keys) and Path(path).expanduser().exists():
        for line in Path(path).expanduser().read_text(encoding="utf-8").splitlines():
            k, sep, v = line.strip().removeprefix("export ").partition("=")
            if sep and k.strip() in keys:
                out.setdefault(k.strip(), v.strip().strip("'\""))
    missing = [k for k in keys if not out.get(k)]
    if missing:
        raise ValueError(f"ClickHouse Cloud: missing {', '.join(missing)} (set them or AOT_CLICKHOUSE_FILE)")
    return out


def _read_cloud(s: dict) -> pd.DataFrame:
    c = cloud_credentials()
    params = urllib.parse.urlencode(
        {"readonly": 1, "max_result_rows": CLOUD_ROWS, "result_overflow_mode": "throw",
         "max_execution_time": 60, "default_format": "CSVWithNames"}
    )
    auth = b64encode(f"{c['CLICKHOUSE_USER']}:{c['CLICKHOUSE_PASSWORD']}".encode()).decode()
    req = urllib.request.Request(
        f"https://{c['CLICKHOUSE_HOST']}:{c['CLICKHOUSE_PORT']}/?{params}",
        data=s["cloud_sql"].encode(), headers={"Authorization": f"Basic {auth}"},
    )
    try:
        with urllib.request.urlopen(req, timeout=CLOUD_TIMEOUT) as r:
            return pd.read_csv(io.StringIO(r.read().decode()))
    except urllib.error.HTTPError as err:
        detail = err.read().decode(errors="replace").strip().splitlines()[0][:300]
        raise ValueError(f"source '{s['name']}': ClickHouse Cloud refused the query: {detail}") from None


# --- one regular series per source -----------------------------------------


def _dayfirst(col: pd.Series, s: dict) -> bool:
    """03/09/2026 is 3 September in France and 9 March in the US: decided by the data, else asked."""
    if "dayfirst" in s:
        return bool(s["dayfirst"])
    text = col.astype(str)
    if text.str[:4].str.isdigit().all():  # every date starts with the year
        return False
    parts = text.str.extract(r"^\s*(\d{1,2})[/.-](\d{1,2})[/.-]\d{2,4}").dropna().astype(int)
    if parts.empty:
        return False  # ISO dates or another unambiguous form
    if (parts[0] > 12).any():
        return True
    if (parts[1] > 12).any():
        return False
    raise ValueError(
        f"source '{s['name']}': dates such as '{col.dropna().iloc[0]}' could be day/month or month/day; "
        "add dayfirst = true (France) or dayfirst = false (US)"
    )


def _times(col: pd.Series, s: dict) -> pd.DatetimeIndex:
    """Readable times in the source's zone. Daily and weekly steps keep the local date as their label."""
    t = pd.to_datetime(col, errors="coerce", format="mixed", dayfirst=_dayfirst(col, s))
    if getattr(t.dt, "tz", None) is None:
        t = t.dt.tz_localize(s["tz"], ambiguous="NaT", nonexistent="shift_forward")
    if s["step"] == "hour":
        return pd.DatetimeIndex(t.dt.tz_convert("UTC"))
    return pd.DatetimeIndex(t.dt.tz_convert(s["tz"]).dt.tz_localize(None).dt.tz_localize("UTC"))


def to_series(df: pd.DataFrame, s: dict) -> pd.Series:
    """One value per step. A step without rows is missing, or 0 with empty = "zero"."""
    for key in ("time", "value"):
        if s[key] not in df.columns:
            raise ValueError(f"source '{s['name']}': column '{s[key]}' not found; columns are {list(df.columns)}")
    t = _times(df[s["time"]], s)
    v = df[s["value"]] if s["agg"] == "count" else pd.to_numeric(df[s["value"]], errors="coerce")
    y = pd.Series(v.to_numpy(), index=t).loc[lambda x: x.index.notna()].sort_index()
    if y.empty:
        raise ValueError(f"source '{s['name']}': no row has a readable time in '{s['time']}'")
    r = y.resample(STEPS[s["step"]], label="left", closed="left")
    out = getattr(r, AGGS[s["agg"]])(**({"min_count": 1} if s["agg"] == "sum" else {})).astype(float)
    if s["agg"] in ("sum", "count") and len(out) > 2 and y.index.nunique() > 1.5 * r.ngroups and y.index[-1] - out.index[-1] < 0.8 * (out.index[-1] - out.index[-2]):
        out, r = out.iloc[:-1], y[y.index < out.index[-1]].resample(STEPS[s["step"]], label="left", closed="left")  # the last step is not over yet
    return out.fillna(0.0) if s["empty"] == "zero" else out.mask(r.count() == 0)


def load(store: Store, path: Path | str | None = None) -> list[dict]:
    """Load every source into aot.raw. A source that fails is reported, never fatal."""
    report, cloud_down = [], None
    for s in read_config(path):
        item = {"name": s["name"], "step": s["step"], "agg": s["agg"]}
        try:
            if s.get("cloud_sql") and cloud_down:
                raise ValueError(f"skipped: ClickHouse Cloud did not answer ({cloud_down})")
            df = _read_file(store, s) if s.get("file") else _read_cloud(s)
            y = to_series(df, s).iloc[-(MAX_POINTS - 24):].dropna()  # years of hours: the latest ones are enough
            rows = pd.DataFrame(  # noqa: F841 - read by chDB through the Python() table function
                {"series": s["name"], "ts": y.index.tz_convert("UTC").tz_localize(None).astype("datetime64[s]"),
                 "value": y.to_numpy()}
            )
            store.session.query(f"ALTER TABLE aot.raw DELETE WHERE series = '{s['name']}' SETTINGS mutations_sync = 2")
            store.session.query("INSERT INTO aot.raw SELECT series, ts, value FROM Python(rows)")
            item |= {"rows": len(df), "steps": len(y), "first": str(y.index[0]), "last": str(y.index[-1])}
        except (urllib.error.URLError, TimeoutError) as exc:
            cloud_down = str(getattr(exc, "reason", exc))[:120]
            item["error"] = f"ClickHouse Cloud did not answer: {cloud_down}"
            print(f"aot: source '{s['name']}' not loaded: {item['error']}", file=sys.stderr)
        except Exception as exc:
            item["error"] = str(exc).strip().splitlines()[0][:300]
            print(f"aot: source '{s['name']}' not loaded: {item['error']}", file=sys.stderr)
        report.append(item)
    return report
