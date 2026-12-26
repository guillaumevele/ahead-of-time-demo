"""Sealed predictions: every 15 minutes the agent writes, for each Vélib station, how many free docks it will have in
one hour. Each batch is sealed (a SHA-256 of its rows, also sent to Langfuse, a third party that timestamps it) and
can no longer change. When the hour has passed, code scores every prediction against what really happened, and
against the plain rule "nothing changes". Built on 5 December, the day of the event.

    uv run python -m aot.sealed            # one round now: score what is due, seal the next hour
    uv run python -m aot.sealed --loop     # a round every 15 minutes until 17:00
"""

from __future__ import annotations

import hashlib
import json
import os
import sys
import time
from datetime import datetime, timezone

import numpy as np
import pandas as pd

from . import forecast as F, tracing, velib
from .store import ROOT, Store

DB = ROOT / "data" / "velib" / "sealed.chdb"
AHEAD = 60  # minutes
CONTEXT = 240  # minutes of past given to Timestral
LEVELS = (0.1, 0.5, 0.9)
FULL = velib.FULL


def tables(store: Store) -> None:
    q = store.session.query
    q("CREATE TABLE IF NOT EXISTS aot.sealed (batch String, made_at DateTime('UTC'), target_at DateTime('UTC'), "
      "station_id UInt64, name String, capacity UInt16, docks_now UInt16, q10 Float32, q50 Float32, q90 Float32, "
      "p_full Float32, model LowCardinality(String), trace_id String) ENGINE = MergeTree ORDER BY (made_at, station_id)")
    q("CREATE TABLE IF NOT EXISTS aot.sealed_batches (batch String, made_at DateTime('UTC'), target_at DateTime('UTC'), "
      "rows UInt32, sha256 String, trace_id String, seconds Float32) ENGINE = MergeTree ORDER BY made_at")
    q("CREATE TABLE IF NOT EXISTS aot.sealed_scores (batch String, station_id UInt64, scored_at DateTime('UTC'), "
      "actual UInt16, error Float32, naive_error Float32, inside_80 UInt8, said_full UInt8, was_full UInt8) "
      "ENGINE = ReplacingMergeTree ORDER BY (batch, station_id)")


def minutes(store: Store) -> pd.DataFrame:
    """Free docks of every station on a one-minute grid, the last CONTEXT minutes, carried forward between photos."""
    df = store.session.query(f"""SELECT station_id, ts, docks FROM aot.velib_status FINAL
        WHERE renting = 1 AND ts >= (SELECT max(ts) FROM aot.velib_status) - INTERVAL {CONTEXT} MINUTE""", "DataFrame")
    df["ts"] = pd.to_datetime(df.ts, utc=True).dt.floor("min")
    wide = df.pivot_table(index="ts", columns="station_id", values="docks", aggfunc="last")
    grid = pd.date_range(wide.index.min(), wide.index.max(), freq="min")
    return wide.reindex(grid).ffill()


def p_below(levels, values, x: float) -> float:
    """Probability that the free docks fall under x, read off the forecast's quantiles (linear between them)."""
    v = np.maximum.accumulate(np.asarray(values, float))
    return float(np.clip(np.interp(x, v, levels, left=0.0, right=1.0), 0, 1))


def seal(store: Store, tracer: tracing.Tracer) -> dict:
    """Forecast every station one hour ahead, store the batch, seal it."""
    t0 = time.time()
    wide = minutes(store)
    now = wide.index[-1]
    info = store.session.query("SELECT station_id, name, capacity FROM aot.velib_stations FINAL", "DataFrame").set_index("station_id")
    batch = now.strftime("%Y%m%dT%H%MZ")
    rows = []
    with tracer.observe("agent", "seal-velib-hour", input={"batch": batch, "stations": wide.shape[1], "ahead_minutes": AHEAD}) as root:
        with tracer.observe("tool", "timestral.forecast", input={"model": F.MODEL_ID, "series": wide.shape[1], "horizon": AHEAD}) as obs:
            for sid in wide.columns:
                y = wide[sid].dropna().to_numpy(float)
                if len(y) < 20 or sid not in info.index:
                    continue
                fc = F.timestral_forecast(y, AHEAD)
                last = fc.quantiles[-1]
                q = {lv: max(0.0, float(np.interp(lv, fc.levels, last))) for lv in LEVELS}
                rows.append({"batch": batch, "made_at": now.to_pydatetime(), "target_at": (now + pd.Timedelta(minutes=AHEAD)).to_pydatetime(),
                             "station_id": int(sid), "name": str(info.loc[sid, "name"]), "capacity": int(info.loc[sid, "capacity"]),
                             "docks_now": int(y[-1]), "q10": q[0.1], "q50": q[0.5], "q90": q[0.9],
                             "p_full": p_below(fc.levels, last, FULL - 0.5), "model": F.MODEL_ID, "trace_id": ""})
            obs.update(output={"forecasts": len(rows)})
        df = pd.DataFrame(rows)
        digest = hashlib.sha256(df.drop(columns="trace_id").to_csv(index=False).encode()).hexdigest()
        trace_id = tracer.trace_id() or ""
        df["trace_id"] = trace_id
        with tracer.observe("tool", "clickhouse.seal", input={"table": "aot.sealed", "rows": len(df), "sha256": digest}) as obs:
            store.session.query("INSERT INTO aot.sealed SELECT * FROM Python(df)")
            meta = pd.DataFrame([{"batch": batch, "made_at": now.to_pydatetime(), "target_at": rows[0]["target_at"] if rows else now.to_pydatetime(),
                                  "rows": len(df), "sha256": digest, "trace_id": trace_id, "seconds": round(time.time() - t0, 1)}])  # noqa: F841
            store.session.query("INSERT INTO aot.sealed_batches SELECT * FROM Python(meta)")
            obs.update(output={"sealed": True})
        said = df[df.p_full >= 0.5].sort_values("p_full", ascending=False)
        out = {"batch": batch, "made_at": str(now), "stations": len(df), "sha256": digest, "full_in_one_hour": len(said),
               "top": said.head(5)[["name", "docks_now", "q50", "p_full"]].round(2).to_dict("records"), "seconds": round(time.time() - t0, 1)}
        root.update(output=out)
    return out


def score(store: Store, tracer: tracing.Tracer) -> list[dict]:
    """Score every sealed batch whose hour has passed: the median against reality, and against "nothing changes"."""
    latest = store.session.query("SELECT max(ts) AS t FROM aot.velib_status", "DataFrame").t.iloc[0]
    due = store.session.query(f"""SELECT batch, target_at, trace_id FROM aot.sealed_batches
        WHERE target_at <= toDateTime('{pd.Timestamp(latest):%Y-%m-%d %H:%M:%S}', 'UTC')
          AND batch NOT IN (SELECT DISTINCT batch FROM aot.sealed_scores)""", "DataFrame")
    done = []
    for b in due.itertuples():
        store.session.query(f"""INSERT INTO aot.sealed_scores
            SELECT s.batch, s.station_id, now(), a.docks, abs(s.q50 - a.docks), abs(toInt32(s.docks_now) - toInt32(a.docks)),
                   a.docks >= s.q10 AND a.docks <= s.q90, s.p_full >= 0.5, a.docks < {FULL}
            FROM aot.sealed AS s INNER JOIN (
                SELECT station_id, argMin(docks, abs(dateDiff('second', ts, toDateTime('{pd.Timestamp(b.target_at):%Y-%m-%d %H:%M:%S}', 'UTC')))) AS docks
                FROM aot.velib_status FINAL WHERE abs(dateDiff('second', ts, toDateTime('{pd.Timestamp(b.target_at):%Y-%m-%d %H:%M:%S}', 'UTC'))) <= 180
                GROUP BY station_id) AS a ON a.station_id = s.station_id
            WHERE s.batch = '{b.batch}'""")
        r = summary(store, b.batch)
        if r and b.trace_id:
            tracer.score(b.trace_id, "mae_vs_nothing_changes", r["gain"], f"{r['stations']} stations, error {r['error']} docks against {r['naive_error']}")
            tracer.score(b.trace_id, "inside_80", r["inside_80"], "share of stations whose real value fell inside q10-q90")
        done.append(r)
    return done


def summary(store: Store, batch: str | None = None) -> dict | None:
    where = f"WHERE batch = '{batch}'" if batch else ""
    d = store.session.query(f"""SELECT count() AS n, avg(error) AS e, avg(naive_error) AS ne, avg(inside_80) AS i80,
        countIf(said_full AND was_full) AS hit, countIf(said_full) AS said, countIf(was_full) AS was, uniq(batch) AS batches
        FROM aot.sealed_scores FINAL {where}""", "DataFrame").iloc[0]
    if not d.n:
        return None
    return {"batch": batch or "all", "batches": int(d.batches), "stations": int(d.n), "error": round(float(d.e), 2),
            "naive_error": round(float(d.ne), 2), "gain": round(1 - float(d.e) / float(d.ne), 3) if d.ne else 0.0,
            "inside_80": round(float(d.i80), 3), "said_full": int(d.said), "were_full": int(d.was), "full_hits": int(d.hit)}


def round_now() -> dict:
    from . import screen

    os.environ.update({k: v for k, v in screen.keys_for_agent().items() if k.startswith(("LANGFUSE", "MISTRAL"))})
    os.environ.setdefault("HF_HUB_OFFLINE", "1")
    tracer = tracing.from_env()
    store = Store(DB)
    try:
        velib.load(store)
        tables(store)
        scored = score(store, tracer)
        sealed = seal(store, tracer)
        return {"at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "scored": scored, "sealed": sealed,
                "so_far": summary(store), "traced": tracer.enabled}
    finally:
        tracer.flush()
        store.close()


if __name__ == "__main__":
    while True:
        print(json.dumps(round_now(), ensure_ascii=False, default=str), flush=True)
        if "--loop" not in sys.argv or datetime.now().hour >= 17:
            break
        time.sleep(max(60, 15 * 60 - (time.time() % (15 * 60))))
