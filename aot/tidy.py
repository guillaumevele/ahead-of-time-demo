"""Real data are never tidy: dates in seconds, in three columns, or beside their hour; amounts written "1 234,50 €";
a log of events with nothing to add up. Each of these becomes one column of time and numbers; nothing is invented."""

from __future__ import annotations

import json
import os
import re
import warnings
from pathlib import Path

import pandas as pd

ROWS = "rows" if os.environ.get("AOT_LANG") == "en" else "lignes"  # how many rows: events, orders, visits
YMD = [("year", "annee", "année", "an"), ("month", "mois"), ("day", "jour"), ("hour", "heure")]


def _text(col: pd.Series) -> bool:
    return not (pd.api.types.is_numeric_dtype(col) or pd.api.types.is_bool_dtype(col) or pd.api.types.is_datetime64_any_dtype(col))


def records(path: Path) -> pd.DataFrame | None:
    """A JSON file whose rows are inside: {"data": [...]}."""
    if path.suffix.lower() != ".json":
        return None
    try:
        d = json.loads(path.read_text(encoding="utf-8"))
    except ValueError:  # one object per line
        return None
    if isinstance(d, dict):
        d = max((v for v in d.values() if isinstance(v, list) and v and isinstance(v[0], dict)), key=len, default=None)
    return pd.json_normalize(d) if isinstance(d, list) and d and isinstance(d[0], dict) else None


def number(col: pd.Series) -> pd.Series | None:
    """"1 234,50 €" and "12 %" are numbers; a plain code such as 0042 stays a code."""
    s = col.astype("string").str.replace(r"[\s  €$£%]", "", regex=True)
    if not col.dropna().head(500).astype(str).str.contains(r"[,\s  €$£%]").mean() > 0.3:
        return None
    s = s.str.replace(",", "") if s.str.contains(r",\d{3}(?:\D|$)", regex=True).mean() > 0.5 or s.str.contains(".", regex=False).mean() > 0.5 else s.str.replace(",", ".")
    out = pd.to_numeric(s, errors="coerce")
    return out if len(out) and out[col.notna()].notna().mean() > 0.9 else None


def epoch(name: str, col: pd.Series) -> pd.Series | None:
    """Seconds (or milli, micro, nanoseconds) since 1970, in a column that is named like a time."""
    v = pd.to_numeric(col, errors="coerce").dropna()
    if v.empty or not re.search(r"time|date|(^|_)ts($|_)|epoch|unix|_at$|quand|moment", name.lower()):
        return None
    for unit, k in (("s", 1), ("ms", 1e3), ("us", 1e6), ("ns", 1e9)):
        if v.between(6e8 * k, 2.5e9 * k).mean() > 0.95:
            return pd.to_datetime((pd.to_numeric(col, errors="coerce") / k).round(), unit="s", utc=True)
    return None


def _dates(col: pd.Series) -> pd.Series | None:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        t = pd.to_datetime(col, errors="coerce", format="mixed", dayfirst=not col.astype(str).str.match(r"\s*\d{4}").any())
    return t if len(t) and t.notna().mean() > 0.9 else None


def tidy(df: pd.DataFrame) -> pd.DataFrame:
    """The same data, readable. Returns `df` itself when there was nothing to do."""
    out = df.copy()
    for c in df.columns:
        if pd.api.types.is_numeric_dtype(df[c]) and (t := epoch(str(c), df[c])) is not None:
            out[c] = t
        elif _text(df[c]) and (v := number(df[c])) is not None:
            out[c] = v
    names = {str(c).lower().strip(): c for c in out.columns}
    cut = [next((names[n] for n in group if n in names), None) for group in YMD]
    if all(cut[:3]) and all(pd.api.types.is_numeric_dtype(out[c]) for c in cut[:3]):  # year, month, day
        whole = pd.DataFrame({k: out[c] for k, c in zip(("year", "month", "day", "hour"), cut) if c is not None and pd.api.types.is_numeric_dtype(out[c])})
        out = out.drop(columns=[c for c in cut if c is not None])
        out.insert(0, "date", pd.to_datetime(whole, errors="coerce"))
    hour = next((c for n, c in names.items() if n in ("heure", "heures", "hour", "hours", "time", "horaire") and c in out.columns), None)
    day = next((c for n, c in names.items() if re.search(r"^(date|jour|day)", n) and c in out.columns and c != hour), None)
    if hour is not None and day is not None:  # the day in one column, the hour in another
        h = out[hour].astype(str).str.extract(r"^\s*(\d{1,2})(?:\s*[:hH]\s*(\d{2})?)?(?::\d{2})?\s*$")
        t = _dates(out[day])
        if t is not None and h[0].notna().mean() > 0.9 and (t.dt.normalize() == t).all():
            out = out.drop(columns=[hour])
            out[day] = t + pd.to_timedelta(pd.to_numeric(h[0]), "h") + pd.to_timedelta(pd.to_numeric(h[1]).fillna(0), "min")
    return out if not out.equals(df) else df


def count_rows(df: pd.DataFrame, time: str) -> bool:
    """A log: each row is one thing that happened, so the rows themselves can be counted."""
    t = df[time].dropna()
    return len(t) >= 200 and t.nunique() / len(t) > 0.2 and len(t) / max(1, pd.Series(_dates(t.head(20000))).dt.floor("h").nunique()) > 1.5
