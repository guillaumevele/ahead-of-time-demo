"""Vélib, live: where to leave a bike when the station is full, and where the truck should go. Built on 5 December.

The 1,525 stations are photographed every five minutes from Vélib's open data (data/velib/enregistre.sh). Every
photo lands in ClickHouse; the redirections and the truck's plan are computed there in SQL, never by a model.

    uv run python -m aot velib              # the latest photo: full stations, where to send riders, the truck plan
"""

from __future__ import annotations

import glob
from pathlib import Path

import pandas as pd

from .store import ROOT, Store

LIVE = ROOT / "data" / "velib" / "direct"
NEAR = 600  # metres a rider will walk to another station
TRUCK = 2000  # metres the truck goes between a full station and one that needs bikes
FULL, LOW = 2, 3  # a station is full under 2 free docks, short under 3 bikes


def load(store: Store, folder: Path = LIVE) -> int:
    """Every photo into aot.velib_status, the stations into aot.velib_stations. Idempotent: a photo is read once."""
    q = store.session.query
    q("CREATE TABLE IF NOT EXISTS aot.velib_stations (station_id UInt64, code String, name String, lat Float64, lon Float64, "
      "capacity UInt16) ENGINE = ReplacingMergeTree ORDER BY station_id")
    q("CREATE TABLE IF NOT EXISTS aot.velib_status (ts DateTime('UTC'), station_id UInt64, bikes UInt16, mechanical UInt16, "
      "ebike UInt16, docks UInt16, renting UInt8, returning UInt8) ENGINE = ReplacingMergeTree ORDER BY (station_id, ts)")
    info = folder / "stations.json"
    if info.exists():
        q(f"""INSERT INTO aot.velib_stations SELECT JSONExtractUInt(s, 'station_id'), JSONExtractString(s, 'stationCode'),
              JSONExtractString(s, 'name'), JSONExtractFloat(s, 'lat'), JSONExtractFloat(s, 'lon'), JSONExtractUInt(s, 'capacity')
              FROM (SELECT arrayJoin(JSONExtractArrayRaw(json, 'data', 'stations')) AS s FROM file('{info}', JSONAsString))""")
    seen = set(q("SELECT DISTINCT toString(ts) AS t FROM aot.velib_status", "DataFrame").t) if store else set()
    new = [p for p in sorted(glob.glob(str(folder / "status-*.json")))
           if pd.Timestamp(Path(p).stem.removeprefix("status-")).strftime("%Y-%m-%d %H:%M:%S") not in seen and Path(p).stat().st_size > 1000]
    for p in new:
        ts = pd.Timestamp(Path(p).stem.removeprefix("status-")).strftime("%Y-%m-%d %H:%M:%S")
        q(f"""INSERT INTO aot.velib_status SELECT toDateTime('{ts}', 'UTC'), JSONExtractUInt(s, 'station_id'),
              JSONExtractUInt(s, 'num_bikes_available'),
              arraySum(arrayMap(x -> JSONExtractUInt(x, 'mechanical'), JSONExtractArrayRaw(s, 'num_bikes_available_types'))),
              arraySum(arrayMap(x -> JSONExtractUInt(x, 'ebike'), JSONExtractArrayRaw(s, 'num_bikes_available_types'))),
              JSONExtractUInt(s, 'num_docks_available'), JSONExtractUInt(s, 'is_renting'), JSONExtractUInt(s, 'is_returning')
              FROM (SELECT arrayJoin(JSONExtractArrayRaw(json, 'data', 'stations')) AS s FROM file('{p}', JSONAsString))""")
    return len(new)


LATEST = """latest AS (SELECT s.station_id AS id, s.name AS name, s.lat AS lat, s.lon AS lon, s.capacity AS capacity,
                  v.bikes AS bikes, v.docks AS docks, v.ts AS ts
           FROM aot.velib_stations AS s FINAL
           INNER JOIN (SELECT * FROM aot.velib_status FINAL WHERE ts = (SELECT max(ts) FROM aot.velib_status)) AS v
           ON v.station_id = s.station_id WHERE v.renting = 1)"""


def redirect(store: Store, near: int = NEAR) -> pd.DataFrame:
    """For each full station, the closest ones with free docks within `near` metres."""
    return store.session.query(f"""WITH {LATEST}
        SELECT f.name AS full_station, f.ts AS at, o.name AS go_to, round(greatCircleDistance(f.lon, f.lat, o.lon, o.lat)) AS metres,
               o.docks AS free_docks
        FROM latest AS f CROSS JOIN latest AS o
        WHERE f.docks < {FULL} AND o.docks >= 5 AND o.id != f.id AND greatCircleDistance(f.lon, f.lat, o.lon, o.lat) <= {near}
        ORDER BY full_station, metres LIMIT 3 BY full_station""", "DataFrame")


def truck(store: Store, reach: int = TRUCK, stops: int = 10) -> pd.DataFrame:
    """Pairs a full station with the closest short one: how many bikes to carry so both work again. Greedy, one move each."""
    pairs = store.session.query(f"""WITH {LATEST}
        SELECT f.name AS take_from, o.name AS bring_to, round(greatCircleDistance(f.lon, f.lat, o.lon, o.lat)) AS metres,
               f.bikes AS bikes_there, o.docks AS room_there, o.bikes AS bikes_now,
               least(toInt32(f.bikes) - toInt32(intDiv(f.capacity, 2)), toInt32(o.docks) - 2, 15) AS carry
        FROM latest AS f CROSS JOIN latest AS o
        WHERE f.docks < {FULL} AND o.bikes < {LOW} AND o.id != f.id AND greatCircleDistance(f.lon, f.lat, o.lon, o.lat) <= {reach}
        ORDER BY metres""", "DataFrame")
    used, out = set(), []
    for r in pairs.itertuples():
        if r.take_from in used or r.bring_to in used or r.carry < 3:
            continue
        used |= {r.take_from, r.bring_to}
        out.append(r._asdict())
        if len(out) == stops:
            break
    return pd.DataFrame(out).drop(columns="Index", errors="ignore")


def state(store: Store) -> dict:
    """The latest photo in one line, and how full Paris got over the day."""
    now = store.session.query(f"""WITH {LATEST} SELECT max(ts) AS at, count() AS n_stations, countIf(docks < {FULL}) AS n_full,
        countIf(bikes = 0) AS n_empty, sum(bikes) AS n_bikes FROM latest""", "DataFrame").iloc[0]
    day = store.session.query(f"""SELECT ts, countIf(docks < {FULL}) AS n_full, countIf(bikes = 0) AS n_empty, count() AS n
        FROM aot.velib_status FINAL WHERE renting = 1 GROUP BY ts ORDER BY ts""", "DataFrame")
    return {"at": str(now["at"]), "stations": int(now.n_stations), "full": int(now.n_full), "empty": int(now.n_empty),
            "bikes": int(now.n_bikes), "photos": len(day), "rows": int(day.n.sum()),
            "day": [{"t": str(r.ts), "full": int(r.n_full), "empty": int(r.n_empty)} for r in day.itertuples()]}
