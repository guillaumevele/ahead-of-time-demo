"""Every injury road accident in France, 2005 to 2025, from the national file (ONISR, data.gouv.fr, Licence Ouverte).
Built on 5 December, the day of the event.

    uv run python scripts/routes_data.py

Writes data/routes/accidents.csv (one row per accident, every year in one format) and
data/routes/accidents-region-jour.csv (accidents per region and per day: what Timestral forecasts).
The files changed format in 2019: before, the year has two digits, the time is "1930", the département
"590" and the coordinates are multiplied by 100,000; after, they are written plainly.
"""

import json
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
D = ROOT / "data" / "routes"
deps = {d["code"]: d for d in json.loads((ROOT / "data" / "medical" / "departements.json").read_text())}
regions = {r["code"]: r["nom"] for r in json.loads((ROOT / "data" / "medical" / "regions.json").read_text())}


def read(path: Path) -> pd.DataFrame:
    for enc in ("utf-8", "latin-1"):
        try:
            return pd.read_csv(path, sep=None, engine="python", dtype=str, encoding=enc)
        except UnicodeDecodeError:
            continue
    raise ValueError(path)


def old_dep(code: str) -> str:
    code = str(code).strip()
    if code in ("201", "202"):
        return {"201": "2A", "202": "2B"}[code]
    if code.startswith("97"):
        return code[:3]
    return code[:-1].zfill(2)


frames = []
for year in range(2005, 2026):
    path = D / f"carac-{year}.csv"
    if not path.exists():
        print("manque", year)
        continue
    df = read(path)
    df = df.rename(columns={"Accident_Id": "Num_Acc"})
    if year <= 2018:
        dep = df.dep.map(old_dep)
        hr = df.hrmn.str.zfill(4)
        out = pd.DataFrame({
            "id": df.Num_Acc, "date": pd.to_datetime(dict(year=2000 + df.an.astype(int), month=df.mois.astype(int), day=df.jour.astype(int))),
            "heure": hr.str[:2].astype(int), "dep": dep, "com": dep + df.com.str.zfill(3).str[-3:],
            "lat": pd.to_numeric(df.lat, errors="coerce") / 100000, "lon": pd.to_numeric(df["long"], errors="coerce") / 100000,
            "meteo": df.atm, "lumiere": df.lum})
    else:
        out = pd.DataFrame({
            "id": df.Num_Acc, "date": pd.to_datetime(dict(year=df.an.astype(int), month=df.mois.astype(int), day=df.jour.astype(int))),
            "heure": df.hrmn.str.split(":").str[0].astype(int), "dep": df.dep.str.strip(), "com": df.com.str.strip(),
            "lat": pd.to_numeric(df.lat.str.replace(",", "."), errors="coerce"), "lon": pd.to_numeric(df["long"].str.replace(",", "."), errors="coerce"),
            "meteo": df.atm, "lumiere": df.lum})
    frames.append(out)
    print(year, len(out))

acc = pd.concat(frames, ignore_index=True)
acc.loc[(acc.lat == 0) | (acc.lon == 0), ["lat", "lon"]] = None
acc["departement"] = acc.dep.map(lambda c: deps[c]["nom"] if c in deps else None)
acc["region"] = acc.dep.map(lambda c: regions.get(deps[c]["codeRegion"]) if c in deps else None)
acc["pluie"] = acc.meteo.isin(["2", "3"]).astype(int)  # 2 light rain, 3 heavy rain (the file's own coding)
acc["date"] = acc.date.dt.date
acc.to_csv(D / "accidents.csv", index=False)
per_day = acc.dropna(subset=["region"]).groupby(["date", "region"]).size().rename("accidents").reset_index()
per_day.to_csv(D / "accidents-region-jour.csv", index=False)
print(f"accidents.csv: {len(acc):,} accidents, {acc.date.min()} au {acc.date.max()}, sans département connu: {acc.region.isna().sum():,}, "
      f"avec coordonnées: {acc.lat.notna().sum():,}")
print(f"accidents-region-jour.csv: {len(per_day):,} lignes, {per_day.region.nunique()} régions")
