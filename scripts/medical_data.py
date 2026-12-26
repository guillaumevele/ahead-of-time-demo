"""Two medical subjects, ready to drop on the decision screen. Built on the day of the event (5 December).

    uv run python scripts/medical_data.py

1. data/medical/urgences.csv: REAL. Emergency department visits in France, each day, by département and age
   group, from Santé publique France (SurSaUD, data.gouv.fr, Licence Ouverte), 26 Dec 2022 to 30 Dec 2024.
2. data/medical/sang-simule.csv: SIMULATED, and named so. No public series of blood stocks or donations exists
   (searched on data.gouv.fr on 5 December). Blood used in each region follows the region's REAL emergency
   activity; donations are invented with a weekly rhythm, a summer and a Christmas dip, and targeted campaigns.
   data/medical/campagnes-simulees.csv lists the campaigns, so the team can tell the agent about them.
"""

import json
import urllib.request
from pathlib import Path

import chdb
import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "medical"
OUT.mkdir(parents=True, exist_ok=True)
SOURCE = "https://www.data.gouv.fr/api/1/datasets/donnees-des-urgences-hospitalieres-et-de-sos-medecins-relatives-a-lepidemie-de-covid-19/"
AGES = {"1": "0-4 ans", "2": "5-14 ans", "3": "15-44 ans", "4": "45-64 ans", "5": "65-74 ans", "6": "75 ans ou plus"}  # the dataset's own coding
GROUPS = {"O+": .36, "A+": .37, "B+": .09, "AB+": .03, "O-": .06, "A-": .07, "B-": .015, "AB-": .005}  # simulation parameters
PER_VISIT = 0.2  # simulated: about 10,000 bags a day for about 50,000 visits; a chosen value, not a measure


def fetch(name: str, url: str) -> Path:
    path = OUT / name
    if not path.exists():
        urllib.request.urlretrieve(url, path)
    return path


raw = OUT / "urgences-dep.csv"
if not raw.exists():
    with urllib.request.urlopen(SOURCE, timeout=30) as r:
        url = next(x["url"] for x in json.load(r)["resources"] if "quot-dep" in x["title"] and x["title"].endswith(".csv"))
    urllib.request.urlretrieve(url, raw)
deps = {d["code"]: d for d in json.loads(fetch("departements.json", "https://geo.api.gouv.fr/departements?fields=nom,code,codeRegion").read_text())}
regions = {r["code"]: r["nom"] for r in json.loads(fetch("regions.json", "https://geo.api.gouv.fr/regions?fields=nom,code").read_text())}

df = chdb.query(
    f"SELECT date_de_passage AS date, dep, sursaud_cl_age_corona AS age, nbre_pass_tot AS passages "
    f"FROM file('{raw}', CSVWithNames, 'dep String, date_de_passage Date, sursaud_cl_age_corona String, "
    f"nbre_pass_corona Nullable(Int64), nbre_pass_tot Nullable(Int64)') WHERE age != '0' AND passages IS NOT NULL "
    f"ORDER BY date, dep, age SETTINGS format_csv_delimiter=';', input_format_csv_allow_variable_number_of_columns=1",
    "DataFrame")
df["departement"] = df.dep.map(lambda c: deps[c]["nom"] if c in deps else c)
df["region"] = df.dep.map(lambda c: regions.get(deps[c]["codeRegion"], "") if c in deps else "")
df["age"] = df.age.map(AGES)
urg = df[["date", "region", "departement", "age", "passages"]]
urg.to_csv(OUT / "urgences.csv", index=False)
print(f"urgences.csv: {len(urg):,} lignes, {urg.departement.nunique()} départements, {urg.date.min()} au {urg.date.max()}, "
      f"{int(urg.passages.sum()):,} passages")

# --- the simulated blood bank -------------------------------------------------------------------------
rng = np.random.default_rng(5122026)
need = urg.groupby(["date", "region"], as_index=False).passages.sum()
need = need[need.region.ne("")]
need["date"] = pd.to_datetime(need.date)
days = pd.DatetimeIndex(sorted(need.date.unique()))
campaigns = []
for region in sorted(need.region.unique()):
    for start in rng.choice(len(days) - 10, size=6, replace=False):
        campaigns.append({"date": days[start].date().isoformat(), "region": region, "evenement": "campagne de collecte ciblée"})
camp = pd.DataFrame(campaigns)
rows = []
for region, part in need.groupby("region"):
    part = part.set_index("date").reindex(days).ffill().bfill()
    base = part.passages.mean() * PER_VISIT
    starts = set(pd.to_datetime(camp[camp.region == region].date))
    boost = np.ones(len(days))
    for i, d in enumerate(days):
        if d in starts:
            boost[i:i + 5] += 0.45 * np.exp(-np.arange(min(5, len(days) - i)) / 2.5)
    week = np.where(days.day_of_week == 6, 0.15, np.where(days.day_of_week == 5, 0.7, 1.08))
    season = 1 - 0.22 * days.month.isin([7, 8]) - 0.18 * ((days.month == 12) & (days.day >= 20))
    for group, share in GROUPS.items():
        used = rng.poisson(np.maximum(part.passages.to_numpy() * PER_VISIT * share * rng.normal(1, .05, len(days)), 0))
        given = rng.poisson(np.maximum(base * share * week * season * boost * rng.normal(1, .08, len(days)), 0))
        rows.append(pd.DataFrame({"date": days.date, "region": region, "groupe": group, "dons": given, "poches_utilisees": used}))
sang = pd.concat(rows, ignore_index=True)
sang.to_csv(OUT / "sang-simule.csv", index=False)
camp.sort_values(["region", "date"]).to_csv(OUT / "campagnes-simulees.csv", index=False)
print(f"sang-simule.csv: {len(sang):,} lignes, {sang.region.nunique()} régions, {sang.groupe.nunique()} groupes, "
      f"{len(camp)} campagnes simulées")
