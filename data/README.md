# Data

`eco2mix_national_tr_snapshot.csv` is a frozen extract of the dataset
"Données éCO2mix nationales temps réel" published by RTE on Open Data Réseaux Énergies
(https://odre.opendatasoft.com/explore/dataset/eco2mix-national-tr/), under the
Licence Ouverte v2.0 (Etalab).

- columns kept: `date_heure` (UTC) and `consommation` (national load, MW, 15-minute step);
- range: 2026-09-01 00:00 UTC to 2026-11-18 23:45 UTC, 7580 rows;
- downloaded on 2026-11-19 with `scripts/fetch_data.sh`. Real-time values are provisional
  and RTE may revise them, so a fresh download can differ from this snapshot. The backtest
  prints the SHA-256 of the file it used.

`paris_bike_sebastopol_sn_snapshot.csv` is a frozen extract of the dataset
"Comptage vélo - Données compteurs" published by the Ville de Paris
(https://opendata.paris.fr/explore/dataset/comptage-velo-donnees-compteurs/), made
available under the Open Database License (ODbL) v1.0. Source: Ville de Paris, Direction
de la Voirie et des Déplacements.

- one counter: "Totem 73 boulevard de Sébastopol S-N" (`100057445-104057445`), the counter
  with the highest total over September 2026;
- columns kept: `date` (UTC, hourly) and `sum_counts` (bikes counted in the hour);
- range: 2026-09-01 00:00 UTC to 2026-11-18 22:00 UTC, 1822 rows (74 hours absent from the source);
- downloaded on 2026-11-19 with `scripts/fetch_data.sh`.

`paris_bike_sebastopol_sn_year.csv` is the same counter over the 13 months the source keeps
(2025-11-04 to 2026-12-03, 9355 rows, same licence), downloaded on 2026-12-04. It is used by
`aot/note.py` only, never by the preregistered backtest.

`events.csv` lists the French public holidays from 2018 to 2027 (date, kind, label), from
https://calendrier.api.gouv.fr/jours-feries/, under the Licence Ouverte v2.0 (Etalab).

`croissants_exemple.csv` is invented: the bakery of the demo, written by `scripts/make_example.py`. Never
present its results as real ones.
