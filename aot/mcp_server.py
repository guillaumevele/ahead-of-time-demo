"""MCP server: Timestral forecasts and ClickHouse trend analysis as agent tools.

Any MCP client (LibreChat, Claude Code, a Mistral agent) can call it. The tools
take SQL, never a list of numbers copied by a model: the server fetches the data
itself, computes every figure in code, and returns them with their windows. The
model's job is to explain those figures, not to produce them.

    uv run python -m aot.mcp_server                      # stdio (local clients)
    uv run python -m aot.mcp_server --http --port 18765  # streamable HTTP (hosted clients)

Data: the two frozen public series of this repo, loaded into an embedded
ClickHouse (chDB) as `aot.raw (series, ts, value)`. Queries are read-only.
Nothing is ever written to stdout outside the MCP protocol.
"""

from __future__ import annotations

import argparse
import os
import re
import sys

os.environ.setdefault("HF_HUB_OFFLINE", "1")  # the school wifi must not block a forecast


def _load_key_file() -> None:
    """MCP clients such as Vibe do not pass their own API key to a stdio server, and a key
    must not be written into a client config. AOT_ENV_FILE points at a dotenv file; only
    MISTRAL_API_KEY is read from it, and only if it is not already set."""
    path = os.environ.get("AOT_ENV_FILE")
    if not path or os.environ.get("MISTRAL_API_KEY"):
        return
    try:
        for line in open(os.path.expanduser(path), encoding="utf-8"):
            k, sep, v = line.strip().partition("=")
            if sep and k.strip() == "MISTRAL_API_KEY" and v.strip():
                os.environ["MISTRAL_API_KEY"] = v.strip().strip("'\"")
                return
    except OSError:
        pass  # the critic then runs its code checks only, and says so


_load_key_file()

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
from mcp.server.mcpserver import MCPServer  # noqa: E402
from mcp.server.mcpserver.exceptions import ToolError  # noqa: E402

from aot import critic as C  # noqa: E402
from aot import forecast as F  # noqa: E402
from aot import trends as T  # noqa: E402
from aot.store import SERIES, Store  # noqa: E402

MAX_HORIZON = 168
MAX_POINTS = 24 * 400
_READ_ONLY = re.compile(r"^\s*(select|with)\b", re.IGNORECASE)
# Second barrier behind the read-only session. Checked 03/12: with readonly = 1, file(), url(),
# s3(), remote(), executable() and Python() are already refused; this list refuses them earlier,
# with any other table function that reaches outside aot.raw, and the system tables.
_FORBIDDEN = re.compile(
    r"\b(file|url|s3|s3cluster|gcs|azureblobstorage|hdfs|remote|remotesecure|cluster|clusterallreplicas"
    r"|executable|python|mysql|postgresql|mongodb|redis|sqlite|jdbc|odbc|input|merge|dictionary"
    r"|iceberg|deltalake|hudi|urlcluster|filecluster)\s*\(|\bsystem\s*\.",
    re.IGNORECASE,
)

INSTRUCTIONS = """\
Tools for forecasting and trend analysis on hourly series stored in ClickHouse.
Before giving an answer about trends, pass it to check_answer with the same SQL, and fix what it
flags. check_answer covers trend figures only: it does not know forecast figures yet.
Every number comes from code: quote them, do not recompute them. Always say the
window a figure was computed on. A forecast is a range (q10 to q90), not a single
number, and it must be compared with the seasonal-naive baseline it returns.
SQL must be a single SELECT returning two columns in order: time, value.
Raw readings may be every 15 minutes: aggregate to hours, as in list_series().hourly_query.
Example: SELECT toStartOfHour(ts) AS t, avg(value) AS v FROM aot.raw WHERE series = 'fr_load' GROUP BY t ORDER BY t
"""

server = MCPServer("timestral", instructions=INSTRUCTIONS)
_store: Store | None = None


def store() -> Store:
    global _store
    if _store is None:
        s = Store()  # in memory
        for name in SERIES:
            s.load_series(name)
        # From here on the session is read-only, and a query cannot lift it (checked 03/12):
        # no INSERT, no file()/url() reads of the disk or the network.
        # Size and time limits, set before the lock so a query cannot raise them.
        for setting in (
            f"max_result_rows = {MAX_POINTS + 1}",
            "result_overflow_mode = 'throw'",
            "max_execution_time = 30",
            "max_memory_usage = 1000000000",
        ):
            s.session.query(f"SET {setting}")
        s.session.query("SET readonly = 1")
        T.use(s.session.query)
        _store = s
    return _store


def _refusal(exc: Exception) -> ToolError:
    """A refusal the agent can read and act on. Only the first line: no stack, no paths."""
    return ToolError(str(exc).strip().splitlines()[0][:300])


def _hourly(sql: str) -> tuple[pd.DatetimeIndex, np.ndarray]:
    """Run one read-only SELECT and return a regular series (gaps as NaN)."""
    if not _READ_ONLY.match(sql) or ";" in sql.strip().rstrip(";"):
        raise ValueError("only a single SELECT (or WITH ... SELECT) is allowed")
    if _FORBIDDEN.search(sql):
        raise ValueError("this query reads outside aot.raw; only aot.raw can be queried")
    # The real guard is the read-only session (see store()); these checks give a clear message.
    df = store().session.query(sql.strip().rstrip(";"), "DataFrame")
    if df.shape[1] < 2:
        raise ValueError("the query must return two columns: time, value")
    t = pd.to_datetime(df.iloc[:, 0], utc=True)
    v = pd.to_numeric(df.iloc[:, 1], errors="coerce").to_numpy(dtype=float)
    if len(t) < 2:
        raise ValueError("the query returned fewer than two rows")
    if len(t) > MAX_POINTS:
        raise ValueError(f"too many points ({len(t)}); aggregate or filter to at most {MAX_POINTS}")
    s = pd.Series(v, index=pd.DatetimeIndex(t)).sort_index()
    s = s[~s.index.duplicated(keep="last")]
    step = pd.Series(s.index).diff().dropna().median()
    if pd.isna(step) or step < pd.Timedelta(minutes=1):
        raise ValueError("the time step must be at least one minute")
    span = int((s.index[-1] - s.index[0]) / step) + 1  # size of the regular grid, before building it
    if span > MAX_POINTS:
        raise ValueError(f"the regular grid would have {span} points; at most {MAX_POINTS}")
    s = s.reindex(pd.date_range(s.index[0], s.index[-1], freq=step))
    return s.index, s.to_numpy(dtype=float)


@server.tool()
def list_series() -> dict:
    """Series available in aot.raw, with their range and number of readings."""
    df = store().session.query(
        "SELECT series, min(ts) AS first, max(ts) AS last, count() AS readings "
        "FROM aot.raw GROUP BY series ORDER BY series",
        "DataFrame",
    )
    return {
        "table": "aot.raw (series String, ts DateTime64 UTC, value Float64)",
        "hourly_query": "SELECT toStartOfHour(ts) AS t, avg(value) AS v FROM aot.raw "
        "WHERE series = '<name>' GROUP BY t ORDER BY t",
        "series": [
            {"name": r.series, "first": str(r.first), "last": str(r.last), "readings": int(r.readings)}
            for r in df.itertuples()
        ],
    }


@server.tool()
def trends(sql: str, period: int | None = None, top_anomalies: int = 5) -> dict:
    """Trend analysis of one series, computed in ClickHouse (STL decomposition, Tukey outliers).

    Returns: slopes of the trend over 7 and 28 days, week over week change,
    strength and peak/trough of the cycle, and the anomalies (on the residual,
    so the normal daily peak is never flagged). Each figure has its window.
    `period` is the cycle length in points; by default one day, whatever the step of the data.
    """
    try:
        index, values = _hourly(sql)
        return T.analyse(index, values, period=period, top_anomalies=top_anomalies)
    except Exception as exc:  # ValueError from the checks, ChdbError from ClickHouse
        raise _refusal(exc) from exc


@server.tool()
def forecast(sql: str, horizon: int = 24, season: int | None = None) -> dict:
    """Timestral forecast of the next `horizon` steps, with its range and a baseline to beat.

    Returns for each future step: q10, q50 (median) and q90, plus the seasonal-naive
    baseline (same position `season` steps earlier; by default one week, whatever the step).
    `horizon` is in steps of the data: 24 steps of an hour, or of a quarter hour.
    """
    if not 1 <= horizon <= MAX_HORIZON:
        raise ToolError(f"horizon must be between 1 and {MAX_HORIZON}")
    try:
        index, values = _hourly(sql)
    except Exception as exc:
        raise _refusal(exc) from exc
    fc = F.timestral_forecast(values, horizon)
    step = index[1] - index[0]
    future = pd.date_range(index[-1] + step, periods=horizon, freq=step)
    if season is None:
        season = int(round(pd.Timedelta(weeks=1) / step))
    if not 1 <= season <= len(values):
        raise ToolError(f"season must be between 1 and {len(values)} steps (the length of the series), got {season}")
    naive = F.seasonal_naive(values, horizon, season)
    rnd = lambda a: [None if np.isnan(x) else round(float(x), 3) for x in a]  # noqa: E731
    return {
        "model": F.MODEL_ID,
        "revision": F.MODEL_REVISION[:12],
        "context": {"from": index[0].isoformat(), "to": index[-1].isoformat(), "points": int(len(values))},
        "time": [t.isoformat() for t in future],
        "q10": rnd(fc.quantile(0.1)),
        "q50": rnd(fc.median),
        "q90": rnd(fc.quantile(0.9)),
        "baseline_seasonal_naive": rnd(naive),
        "baseline_season": int(season),
    }


@server.tool()
def check_answer(answer: str, sql: str, period: int | None = None) -> dict:
    """The critic: checks a written answer about trends against the trend result of the same SQL.

    Trend figures only for now: an answer quoting a forecast (q10, q50, q90) would see those
    figures reported as unmatched.

    Call it on your own answer before giving it. The server recomputes the trends
    from `sql` itself (it never trusts figures passed in), then:
    - every number, hour and date of the answer must exist in that result;
    - a figure must not be mislabelled (an anomaly is not the peak, a trough is not a peak);
    - if MISTRAL_API_KEY is set, Mistral adds notes on meaning; the code verdict stands anyway.
    Returns ok, the figures with the field each comes from, unmatched figures and mislabels.
    """
    try:
        index, values = _hourly(sql)
        result = T.analyse(index, values, period=period)
    except Exception as exc:
        raise _refusal(exc) from exc
    return C.review(answer, result)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--http", action="store_true", help="serve streamable HTTP instead of stdio")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=18765)
    ap.add_argument("--no-warm", action="store_true", help="skip loading Timestral at startup")
    args = ap.parse_args()
    store()
    if not args.no_warm:
        F._load_timestral()  # ~3.5 s, so the first call does not time out
    print("timestral MCP server ready", file=sys.stderr)
    if args.http:
        # No authentication on the HTTP transport yet: refuse to listen beyond this machine.
        if args.host not in ("127.0.0.1", "localhost", "::1"):
            print("refused: --http without authentication listens on 127.0.0.1 only", file=sys.stderr)
            return 2
        server.run("streamable-http", host=args.host, port=args.port)
    else:
        server.run("stdio")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
