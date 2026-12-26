"""Past road events the agent can check a sentence against, 2005-2026: public holidays, New Year's Eve, holiday departures.
Computed, not typed: Easter by the Meeus/Jones/Butcher algorithm, departures as the first Saturdays of July and August.

    uv run python scripts/routes_events.py    # writes data/routes/evenements.csv (date, kind, label)
"""

from datetime import date, timedelta
from pathlib import Path

import pandas as pd

OUT = Path(__file__).resolve().parent.parent / "data" / "routes" / "evenements.csv"


def easter(y: int) -> date:
    a, b, c = y % 19, y // 100, y % 100
    d, e = b // 4, b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = c // 4, c % 4
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    month = (h + l - 7 * m + 114) // 31
    return date(y, month, (h + l - 7 * m + 114) % 31 + 1)


def first_saturday(y: int, month: int) -> date:
    d = date(y, month, 1)
    return d + timedelta(days=(5 - d.weekday()) % 7)


rows = []
for y in range(2005, 2027):
    e = easter(y)
    for d, label in [(date(y, 1, 1), "1er janvier"), (e + timedelta(1), "Lundi de Pâques"), (date(y, 5, 1), "1er mai"),
                     (date(y, 5, 8), "8 mai"), (e + timedelta(39), "Ascension"), (e + timedelta(50), "Lundi de Pentecôte"),
                     (date(y, 7, 14), "14 juillet"), (date(y, 8, 15), "15 août"), (date(y, 11, 1), "Toussaint"),
                     (date(y, 11, 11), "11 novembre"), (date(y, 12, 25), "Noël")]:
        rows.append((d, "jour férié", label))
    rows.append((date(y, 12, 31), "réveillon", "Réveillon du Nouvel An"))
    rows.append((first_saturday(y, 7), "grands départs", "Premier samedi de juillet"))
    rows.append((first_saturday(y, 8), "grands départs", "Premier samedi d'août"))
pd.DataFrame(rows, columns=["date", "kind", "label"]).sort_values("date").to_csv(OUT, index=False)
print(f"{len(rows)} événements, de {min(r[0] for r in rows)} à {max(r[0] for r in rows)}")
