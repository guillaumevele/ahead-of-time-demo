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
import atexit
import functools
import json
import subprocess
import tempfile
import threading
import os
import re
import sys
import uuid

os.environ.setdefault("HF_HUB_OFFLINE", "1")  # the school wifi must not block a forecast


def _read_keys(path_var: str, keys: tuple[str, ...]) -> None:
    """Read only `keys` from the dotenv file named by the env var `path_var`, never overriding
    a variable already set. MCP clients such as Vibe do not pass their own secrets to a stdio
    server, and a secret must not be written into a client config."""
    path = os.environ.get(path_var)
    if not path:
        return
    try:
        for line in open(os.path.expanduser(path), encoding="utf-8"):
            k, sep, v = line.strip().removeprefix("export ").partition("=")
            k = k.strip()
            if sep and k in keys and v.strip() and not os.environ.get(k):
                os.environ[k] = v.strip().strip("'\"")
    except OSError:
        pass  # the feature that needs the key then says it is off


def _load_key_file() -> None:
    _read_keys("AOT_ENV_FILE", ("MISTRAL_API_KEY",))  # the critic's model review
    _read_keys("AOT_LANGFUSE_FILE", ("LANGFUSE_PUBLIC_KEY", "LANGFUSE_SECRET_KEY", "LANGFUSE_HOST"))  # tracing


_load_key_file()

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
from mcp.server.mcpserver import MCPServer  # noqa: E402
from mcp.server.mcpserver.exceptions import ToolError  # noqa: E402

from aot import critic as C  # noqa: E402
from aot import decision as D  # noqa: E402
from aot import forecast as F  # noqa: E402
from aot import tracing as TR  # noqa: E402
from aot import trends as T  # noqa: E402
from aot.store import ROOT, SERIES, Store  # noqa: E402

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
To recommend an action, call propose_action: it records a proposal that only a human can approve,
in their own terminal. Never say an action is approved or done.
Every number comes from code: quote them, do not recompute them. Always say the
window a figure was computed on. A forecast is a range (q10 to q90), not a single
number, and it must be compared with the seasonal-naive baseline it returns.
SQL must be a single SELECT returning two columns in order: time, value.
Raw readings may be every 15 minutes: aggregate to hours, as in list_series().hourly_query.
Example: SELECT toStartOfHour(ts) AS t, avg(value) AS v FROM aot.raw WHERE series = 'fr_load' GROUP BY t ORDER BY t
"""

server = MCPServer("timestral", instructions=INSTRUCTIONS)
_store: Store | None = None

# Every tool call is traced in Langfuse (hackathon rule 3), whatever the client: one Langfuse
# session per server process, so the calls of one Vibe session are grouped together.
# Vibe 3.2.1's own OpenTelemetry export sent nothing to Langfuse when tried on 03/12.
SESSION_ID = os.environ.get("AOT_SESSION_ID") or f"mcp-{uuid.uuid4().hex[:12]}"
_tracer: TR.Tracer | None = None


def tracer() -> TR.Tracer:
    global _tracer
    if _tracer is None:
        _tracer = TR.from_env()
    return _tracer


def _summary(name: str, out) -> dict:
    """What the trace keeps of a result: enough to audit the run, not the whole series."""
    if not isinstance(out, dict):
        return {"type": type(out).__name__}
    if name == "trends":
        return {k: out.get(k) for k in ("points", "period", "trend_slope", "week_over_week", "seasonality")} | {
            "anomalies": out.get("anomalies", {}).get("count")
        }
    if name == "forecast":
        return {k: out.get(k) for k in ("model", "context", "baseline_season")} | {
            "steps": len(out.get("time", [])),
            "first": {k: (out.get(k) or [None])[0] for k in ("time", "q10", "q50", "q90", "baseline_seasonal_naive")},
        }
    if name == "check_answer":
        return {k: out.get(k) for k in ("ok", "unmatched", "mislabels", "model_notes")}
    if name == "propose_action":
        return {k: out.get(k) for k in ("id", "status", "action", "decision", "reference", "gap_vs_reference", "reason")}
    return out


class _ToolFailed(Exception):
    """Carries an exception raised by the tool itself through the tracing contexts."""

    def __init__(self, exc: Exception):
        self.exc = exc


def traced(fn):
    """Trace one tool call in Langfuse; a no-op when Langfuse keys are absent.

    A tracing failure never breaks the tool: if Langfuse fails before the tool runs, the tool
    runs untraced; if it fails after, the result is returned anyway. The tool's own errors are
    re-raised unchanged."""

    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        t = tracer()
        if not t.enabled:
            return fn(*args, **kwargs)
        ran, out = False, None
        try:
            import langfuse

            with langfuse.propagate_attributes(session_id=SESSION_ID, trace_name=f"mcp.{fn.__name__}", tags=["aot-mcp"]):
                with t.observe("tool", f"mcp.{fn.__name__}", input=kwargs) as obs:
                    try:
                        ran = True
                        out = fn(*args, **kwargs)
                    except Exception as exc:
                        try:
                            obs.update(level="ERROR", status_message=str(exc).splitlines()[0][:300])
                        except Exception:
                            pass
                        raise _ToolFailed(exc) from exc
                    try:
                        obs.update(output=_summary(fn.__name__, out))
                        if fn.__name__ == "check_answer":
                            t.client.score_current_trace(
                                name="critic_ok",
                                value=1 if out.get("ok") else 0,
                                data_type="BOOLEAN",
                                comment=f"{len(out.get('unmatched', []))} figure(s) not found, "
                                f"{len(out.get('mislabels', []))} mislabel(s)",
                            )
                    except Exception:
                        pass
            return out
        except _ToolFailed as failed:
            raise failed.exc
        except Exception:
            # Langfuse itself failed. Never let that break the tool.
            return out if ran else fn(*args, **kwargs)
        finally:
            # Never block the tool on Langfuse: with Langfuse unreachable (school wifi), a
            # synchronous flush added 5 s to every call (measured 03/12). Send in the background;
            # whatever is still queued is sent at exit.
            threading.Thread(target=_safe_flush, args=(t,), daemon=True).start()

    return wrapper


def _safe_flush(t: TR.Tracer) -> None:
    try:
        t.flush()
    except Exception:
        pass  # tracing must never break a tool


@atexit.register
def _flush_at_exit() -> None:
    if _tracer is not None and _tracer.enabled:
        _safe_flush(_tracer)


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
@traced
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
@traced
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
@traced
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
@traced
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


def _aot(*args: str, timeout: int = 180) -> subprocess.CompletedProcess:
    """Run `python -m aot ...` in its own process: proposals live in the persistent ClickHouse
    database that `aot review` reads, and a second chDB connection in this process can block."""
    return subprocess.run(
        [sys.executable, "-m", "aot", *args], cwd=ROOT, capture_output=True, text=True, timeout=timeout
    )


@server.tool()
@traced
def propose_action(spec: dict) -> dict:
    """Propose ONE decision from a forecast, for a human to approve. Executes nothing.

    `spec` describes the decision (see aot/decision.py and specs/*.toml):
    name, question, series_sql (SELECT time, value from aot.raw), horizon (steps), unit,
    action (dry-run text with {value}, {start}, {end} or {act}), kind, and
    - kind "quantity": cost_under, cost_over, aggregate ("sum" or "max")
    - kind "window": duration, objective ("min" or "max")
    - kind "threshold": threshold, above (true/false), level (quantile, 0.9 by default)
    Returns the proposal id. A human then approves or rejects it in their own terminal:
    `uv run python -m aot review <id>`. You cannot approve it.
    """
    try:
        spec = D.validate_spec(dict(spec))
        _hourly(spec["series_sql"])  # the same read-only checks as trends and forecast, before the subprocess
    except Exception as exc:
        raise _refusal(exc) from exc
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8") as f:
        json.dump(spec, f, ensure_ascii=False)
    try:
        r = _aot("propose", "--spec", f.name)
    except subprocess.TimeoutExpired:
        raise ToolError("the proposal took more than 3 minutes; nothing was recorded") from None
    finally:
        os.unlink(f.name)
    if r.returncode != 0:
        raise ToolError((r.stderr.strip().splitlines() or ["proposal failed"])[-1][:300])
    out, _ = json.JSONDecoder().raw_decode(r.stdout)
    out["next_step"] = f"a human approves or rejects it: uv run python -m aot review {out['id']}"
    return out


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
