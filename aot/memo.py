"""The memory of the page: how each decision was made, what happened after, and what it teaches.

Every figure and every lesson is computed here; the agent can be asked about them.
"""

from __future__ import annotations

import json
import re

import pandas as pd

from . import note as N
from .store import Store, regular_series, series_sql

def fr(v: float) -> str:
    return f"{round(v):,}".replace(",", " ")


def day_of(p: dict) -> str:
    t = pd.Timestamp(p["chart"]["future"]["time"][0])
    t = t.tz_convert(N.TZ) if p["chart"]["step_seconds"] < 86400 else t
    months = ["janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre", "octobre", "novembre", "décembre"]
    return f"{N.DAYS[t.weekday()]} {'1er' if t.day == 1 else t.day} {months[t.month - 1]}"


def what_happened(p: dict, data: Store) -> float | None:
    """The same total or peak, counted in the data that arrived since. None if it is not all there yet."""
    sql = p["spec"]["series_sql"]
    name = re.search(r"series\s*=\s*'([\w-]+)'", sql)
    name = name[1] if name else sql if re.fullmatch(r"[\w-]+", sql) else None
    if not name or p["kind"] != "quantity":
        return None
    df = data.session.query(series_sql(name), "DataFrame")
    if len(df) < 2:
        return None
    y = regular_series(df.iloc[:, 0], df.iloc[:, 1])
    v = y.reindex(pd.DatetimeIndex(pd.to_datetime(p["chart"]["future"]["time"], utc=True)))
    if v.isna().any():
        return None
    return float(v.sum() if p["spec"]["aggregate"] == "sum" else v.max())


def stories(proposals: list[dict], data: Store) -> list[dict]:
    """One story per decision: the forecast, the team's message, the person's answer, what happened."""
    out = []
    for p in proposals:
        unit, c, sheets = p["spec"]["unit"], p.get("context"), []
        if p["kind"] == "quantity":
            alone = c["before"]["value"] if c else p["value"]
            sheets.append({"kind": "forecast", "title": "La prévision", "text": f"Les chiffres seuls donnaient {fr(alone)} {unit}."})
        else:
            sheets.append({"kind": "forecast", "title": "La prévision", "text": f"L'agent propose : {p['action_text']}."})
        if c:
            gap = round((c["factor"] - 1) * 100)
            sheets.append({"kind": "note", "title": "L'équipe a écrit", "text": c["text"], "quote": c["quote"]})
            sheets.append({"kind": "measure", "title": "Les jours comparables", "text": f"{len(c['past'])} jours : {abs(gap)} % de {'moins' if gap < 0 else 'plus'} que prévu. "
                           f"La proposition passe à {fr(p['value'])}.", "days": [{"label": e["label"], "share": round(e["ratio"] * 100)} for e in c["past"]]})
        if d := p.get("decided"):
            verb = "a refusé" if p["status"] == "rejected" else "a dit oui"
            sheets.append({"kind": "person", "title": "La personne", "text": f"{d['by']} {verb}." + (f" Raison : {d['reason']}" if d.get("reason") else "")})
        else:
            sheets.append({"kind": "person", "title": "La personne", "text": "Pas encore de réponse."})
        real = what_happened(p, data) if p.get("decided") else None  # never before the person has answered
        if real is not None:
            gap = p["value"] - real
            sheets.append({"kind": "real", "title": "Ce qui s'est passé", "value": round(real), "text": f"{fr(real)} {unit}. "
                           + (f"Il en restait {fr(gap)}." if gap >= 0 else f"Il en manquait {fr(-gap)}.")})
        out.append({"id": p["id"], "day": day_of(p), "unit": unit, "value": p.get("value"), "decision": p["action_text"], "status": p["status"], "sheets": sheets,
                    "before": c and c["before"].get("value"), "real": real})
    return out


def facts(told: list[dict]) -> list[dict]:
    """The same stories, short, for a model."""
    return [{"id": s["id"], "day": s["day"], "steps": [f"{x['title']} : {x['text']}" + (f" {x['days']}" if x.get("days") else "") for x in s["sheets"]]} for s in told]


def replayed() -> list[dict]:
    """Past days with an event, forecast as if they were tomorrow (`python -m aot.note`), against what was counted."""
    if not N.REPLAYED.exists():
        return []
    out = []
    for r in json.loads(N.REPLAYED.read_text(encoding="utf-8")):
        alone, told = abs(r["without"] - r["counted"]), abs(r["with"] - r["counted"])
        out.append({"id": r["day"], "label": r["label"], "forecast": r["without"], "corrected": r["with"], "counted": r["counted"],
                    "share": round(100 * r["counted"] / r["without"]), "helped": told < alone, "rain": r.get("rain_hours")})
    return out


def known(told: list[dict], *, days: list[dict] | None = None) -> list[dict]:
    """The decisions that got an answer, and the replayed days: what the agent may talk about and learn from."""
    given = facts([s for s in told if s["status"] != "proposed"])
    if days is None:
        days = replayed()
    for r in days:
        given.append({"id": r["id"], "day": r["label"], "steps": [
            f"La prévision seule : {fr(r['forecast'])}. Corrigée parce que c'était férié : {fr(r['corrected'])}. Compté ce jour-là : {fr(r['counted'])}.",
            f"Le jour a fait {100 - r['share']} % de moins que la prévision seule." + (f" Il a plu {r['rain']:g} heures." if r["rain"] is not None else ""),
            "La correction a rapproché du réel." if r["helped"] else "La correction a trop baissé : sans elle, c'était plus juste."]})
    if days:
        ranked = ", ".join(f"{r['label']} {100 - r['share']} % de moins" for r in sorted(days, key=lambda r: r["share"]))
        given.append({"id": days[0]["id"], "day": "tous les jours fériés rejoués", "steps": [f"Du plus fort au plus faible, par rapport à la prévision seule : {ranked}."]})
    return given


def lessons(told: list[dict], *, days: list[dict] | None = None) -> list[dict]:
    """Three things to remember, written by code: a model generalised wrongly from the same facts (2026-12-04)."""
    out = []
    for s in told:
        if s.get("before") and s.get("real") is not None:
            out.append({"title": "Le message de l'équipe a compté", "id": s["id"],
                        "text": f"Sans lui, on prévoyait {fr(s['before'])} {s['unit']}. Il y en a eu {fr(s['real'])}."})
            break
    days = sorted(replayed() if days is None else days, key=lambda r: r["share"])
    if len(days) > 1:
        low, high, wet = days[0], days[-1], max(days, key=lambda r: r["rain"] or 0)
        out.append({"title": "Les jours fériés ne se ressemblent pas", "id": low["id"],
                    "text": f"{low['label']} : {100 - low['share']} % de moins que prévu. {high['label']} : {100 - high['share']} %."})
        if wet["rain"]:
            out.append({"title": "À demander à l'équipe", "id": wet["id"], "text": f"Quel temps fera-t-il ? {wet['label']} : {wet['rain']:g} heures de pluie."})
        out.append({"title": "La correction évite les grosses erreurs", "id": high["id"],
                    "text": f"Elle a rapproché du réel {sum(r['helped'] for r in days)} jours sur {len(days)}."})
    return [x | {"text": x["text"].replace(" :", "\u00a0:").replace(" ?", "\u00a0?")} for x in out[:3]]  # never a line that starts with a colon
