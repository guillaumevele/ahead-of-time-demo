"""The MCP server, called through the real protocol (stdio), as LibreChat or Claude would."""

import json
import os
import sys
from pathlib import Path

import anyio
from mcp.client.session import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

ROOT = Path(__file__).resolve().parent.parent
LOAD = "SELECT toStartOfHour(ts) AS t, avg(value) AS v FROM aot.raw WHERE series = 'fr_load' GROUP BY t ORDER BY t"


def _payload(result) -> dict:
    assert not result.is_error, result.content
    if result.structured_content:
        sc = result.structured_content
        return sc.get("result", sc) if isinstance(sc, dict) else sc
    return json.loads(result.content[0].text)


async def _session_calls(calls):
    params = StdioServerParameters(
        command=sys.executable,
        args=["-m", "aot.mcp_server"],
        cwd=str(ROOT),
        env={**os.environ, "HF_HUB_OFFLINE": "1", "AOT_KIT": "/nowhere"},
    )
    out = {}
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            out["tools"] = sorted(t.name for t in (await session.list_tools()).tools)
            for key, (name, args) in calls.items():
                out[key] = await session.call_tool(name, args)
    return out


def test_tools_over_stdio():
    out = anyio.run(
        _session_calls,
        {
            "series": ("list_series", {}),
            "season0": ("forecast", {"sql": LOAD, "horizon": 6, "season": 0}),
            "by_name": ("trends", {"sql": "paris_bike"}),
            "guess": ("trends", {"sql": "SELECT value FROM paris_bike"}),
            "check": ("check_answer", {"answer": "Le pic horaire atteint 61 760 MW le 13 novembre à 07h00 UTC.", "sql": LOAD}),
            "trends": ("trends", {"sql": LOAD}),
            "forecast": ("forecast", {"sql": LOAD, "horizon": 24}),
            "write": ("trends", {"sql": "INSERT INTO aot.raw VALUES ('x', now(), 1)"}),
            "file": ("trends", {"sql": "SELECT now(), 1 FROM file('/etc/hosts', LineAsString)"}),
            "system": ("trends", {"sql": "SELECT now(), count() FROM system.tables"}),
            "too_many_rows": ("trends", {"sql": "SELECT toDateTime('2026-01-01') + number * 3600, number FROM numbers(20000)"}),
            "huge_grid": ("trends", {"sql": "SELECT toDateTime('2020-01-01') + number * 60 + (number = 100) * 31536000, number FROM numbers(101)"}),
        },
    )
    def message(key):
        return " ".join(getattr(c, "text", "") for c in out[key].content)

    assert out["tools"] == ["check_answer", "forecast", "list_series", "propose_action", "trends"]
    assert out["season0"].is_error  # season 0 would loop forever in seasonal_naive
    assert _payload(out["by_name"])["points"] > 1800  # a series name alone is enough
    # Vibe's first guess on 2026-12-03: refused, with the way forward in the message
    assert out["guess"].is_error and "series name alone" in message("guess") and "'paris_bike'" in message("guess")
    ck = _payload(out["check"])
    assert ck["ok"] is False and ck["unmatched"] == [] and ck["mislabels"]

    names = [s["name"] for s in _payload(out["series"])["series"]]
    assert names == ["fr_load", "paris_bike"]

    tr = _payload(out["trends"])
    assert tr["points"] > 1800
    assert set(tr["trend_slope"]) == {"7d", "28d"}
    assert tr["seasonality"]["strength"] > 0.5  # electricity load has a strong daily cycle

    fc = _payload(out["forecast"])
    assert len(fc["time"]) == len(fc["q50"]) == len(fc["baseline_seasonal_naive"]) == 24
    assert all(lo <= mid <= hi for lo, mid, hi in zip(fc["q10"], fc["q50"], fc["q90"]))

    # Writes and disk reads are refused (read-only session), and reported as errors.
    assert out["write"].is_error
    assert out["file"].is_error
    assert out["system"].is_error and "only aot.raw" in message("system")
    assert out["too_many_rows"].is_error and "Limit for result exceeded" in message("too_many_rows")
    assert "only a single SELECT" in message("write")  # the agent is told why, in one line
    # 100 points a minute apart, then one a year later: the grid is refused before it is built
    assert out["huge_grid"].is_error and "regular grid" in message("huge_grid")


def test_invalid_season_never_runs_the_model(monkeypatch):
    import numpy as np
    import pandas as pd
    import pytest
    from mcp.server.mcpserver.exceptions import ToolError

    from aot import mcp_server as m

    times = pd.date_range("2026-01-01", periods=3, freq="h", tz="UTC")
    monkeypatch.setattr(m, "_hourly", lambda sql: (times, np.ones(3)))
    monkeypatch.setattr(m.F, "timestral_forecast", lambda *a: pytest.fail("invalid season reached the model"))
    for season in (0, 4, None):  # even the default week is too long here
        with pytest.raises(ToolError, match="season"):
            m.forecast.__wrapped__(LOAD, season=season)


def test_a_failing_tracer_never_breaks_a_tool(monkeypatch):
    from contextlib import contextmanager

    from aot import mcp_server as m

    class Boom:
        enabled = True

        @contextmanager
        def observe(self, *a, **k):
            raise RuntimeError("langfuse down")
            yield

        def flush(self):
            raise RuntimeError("langfuse down")

    monkeypatch.setattr(m, "_tracer", Boom())

    @m.traced
    def tool(x=1):
        return {"x": x}

    import pytest

    # The tool body must still run; today an exception opening the observation would propagate.
    try:
        assert tool(x=2) == {"x": 2}
    except RuntimeError:
        pytest.fail("a tracing failure broke the tool")


def test_a_tool_error_still_reaches_the_caller_when_traced(monkeypatch):
    from contextlib import contextmanager

    import pytest

    from aot import mcp_server as m

    class Quiet:
        enabled = True
        client = None

        @contextmanager
        def observe(self, *a, **k):
            class O:
                def update(self, **_):
                    pass

            yield O()

        def flush(self):
            pass

    monkeypatch.setattr(m, "_tracer", Quiet())

    @m.traced
    def tool():
        raise ValueError("bad query")

    with pytest.raises(ValueError, match="bad query"):
        tool()


def _spec(**over):
    return {"name": "test", "question": "Q?", "series_sql": LOAD, "horizon": 8, "unit": "u", "kind": "threshold",
            "threshold": 1.0, "action": "act={act}"} | over


def test_propose_action_runs_the_cli_and_returns_the_id(monkeypatch):
    import subprocess

    from aot import mcp_server as m

    calls = []

    def fake(*args, timeout=180):
        calls.append(args)
        out = json.dumps({"id": "abc12345", "status": "proposed"}) + "\n\nNothing was executed."
        return subprocess.CompletedProcess(args, 0, stdout=out, stderr="")

    monkeypatch.setattr(m, "_aot", fake)
    monkeypatch.setattr(m, "_tracer", None)
    # No in-process chDB here: the server's store would stay open and leak its event log
    # into the Store of every later test in this process.
    import numpy as np
    import pandas as pd

    monkeypatch.setattr(m, "_hourly", lambda sql: (pd.date_range("2026-01-01", periods=3, freq="h", tz="UTC"), np.array([1.0, np.nan, 3.0])))
    out = m.propose_action.__wrapped__(_spec())
    assert out["id"] == "abc12345" and "review abc12345" in out["next_step"]
    assert calls[0][0] == "propose" and "--bundle" in calls[0]  # points, never the SQL


def test_propose_action_refuses_before_any_subprocess(monkeypatch):
    import pytest
    from mcp.server.mcpserver.exceptions import ToolError

    from aot import mcp_server as m

    monkeypatch.setattr(m, "_aot", lambda *a, **k: pytest.fail("a refused spec must never reach the CLI"))
    monkeypatch.setattr(m, "_tracer", None)
    for bad in (
        _spec(kind="guess"),
        _spec(series_sql="SELECT now(), 1 FROM file('/etc/hosts', LineAsString)"),
        _spec(series_sql="INSERT INTO aot.raw VALUES ('x', now(), 1)"),
    ):
        with pytest.raises(ToolError):
            m.propose_action.__wrapped__(bad)
