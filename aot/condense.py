"""Millions of rows: ClickHouse adds them up by hour, where they are. Only the result comes here.

A few rows are read first, to find the time, the numbers and one way to cut the data. Then one query does the rest:
the same one works on a big file (the embedded ClickHouse) and on a table of ClickHouse Cloud."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Callable

import pandas as pd

from . import tidy

BIG = 30_000_000  # bytes of a file
SAMPLE = 20_000
KINDS = 20  # values of the column that cuts the data, at most

Run = Callable[[str], pd.DataFrame]


def name(c: str) -> str:
    return "`" + str(c).replace("\\", "\\\\").replace("`", "\\`") + "`"


def query(run: Run, table: str, time_column, value_columns, guess) -> tuple[str, int] | None:
    """The query that adds everything up by hour, and how many rows it reads. None when these data need more care."""
    df = run(f"SELECT * FROM {table} LIMIT {SAMPLE}")
    if df.empty:
        return None
    clean = tidy.tidy(df)
    time = time_column(clean)
    if time not in df.columns:  # the day and the hour in several columns: small files only
        return None
    c, raw = name(time), df[time]
    if (seconds := tidy.epoch(str(time), raw) if pd.api.types.is_numeric_dtype(raw) else None) is not None:
        k = next(k for k in (1, 10**3, 10**6, 10**9) if 6e8 * k <= pd.to_numeric(raw).median() <= 2.5e9 * k)
        t, exact = f"toDateTime(intDiv({c}, {k}), 'UTC')", True
    elif pd.api.types.is_datetime64_any_dtype(raw):
        t, exact = f"toDateTime({c}, 'UTC')", True  # a real moment, whatever the zone it was written in
    else:
        t, exact = f"parseDateTimeBestEffortOrNull(toString({c}), 'UTC')", bool(raw.dropna().astype(str).str.contains(r"Z$|[+-]\d\d:?\d\d$", regex=True).mean() > 0.5)
    try:
        numbers = [v for v in value_columns(clean) if v in df.columns and pd.api.types.is_numeric_dtype(df[v])][:6]
    except ValueError:
        numbers = []
    (rows, first, last), = run(f"SELECT count() AS n, min({t}) AS a, max({t}) AS b FROM {table}").itertuples(index=False)
    kinds = [k for k in df.columns if k != time and k not in numbers and 2 <= df[k].astype(str).nunique() <= KINDS]
    if kinds:
        many = run(f"SELECT {', '.join(f'uniq({name(k)}) AS u{i}' for i, k in enumerate(kinds))} FROM {table}").iloc[0]
        kinds = [k for k, u in zip(kinds, many) if 2 <= u <= KINDS][:1]
    cut = f", toString({name(kinds[0])}) AS {name(kinds[0])}" if kinds else ""
    said = "".join(f", {'avg' if guess(str(v)) == 'avg' else 'sum'}({name(v)}) AS {name(v)}" for v in numbers)
    end = pd.Timestamp(last)
    unfinished = f" AND {t} < toDateTime('{end.floor('h'):%Y-%m-%d %H:%M:%S}', 'UTC')" if end - end.floor("h") < pd.Timedelta(minutes=48) and end != end.normalize() else ""
    zone = "+00:00" if exact else ""
    return (f"SELECT concat(formatDateTime(toStartOfHour({t}), '%Y-%m-%d %H:00:00', 'UTC'), '{zone}') AS moment{cut}, count() AS {tidy.ROWS}{said} "
            f"FROM {table} WHERE {t} IS NOT NULL{unfinished} GROUP BY moment{', ' + name(kinds[0]) if kinds else ''} ORDER BY moment"), int(rows)


def table(path: Path) -> str | None:
    """A file big enough to be worth it, in a form ClickHouse reads by itself."""
    kind = path.name.lower().removesuffix(".gz")
    if path.stat().st_size < BIG or not re.search(r"\.(parquet|csv|tsv|jsonl)$", kind):
        return None
    if kind.endswith(".csv"):
        with open(path, "rb") as f:
            if not path.name.endswith(".gz") and f.readline().count(b";"):  # a French export: read the usual way
                return None
    return "file('{}')".format(str(path.resolve()).replace("\\", "\\\\").replace("'", "\\'"))
