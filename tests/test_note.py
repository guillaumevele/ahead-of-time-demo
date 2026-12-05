"""A message from the team corrects a forecast, or changes nothing and says why. No network."""

import json

import numpy as np
import pandas as pd
import pytest

from aot import forecast as F, note
from tests.test_screen import call, running  # noqa: F401 - the running screen

DAY = pd.date_range("2026-01-01", periods=100, freq="D", tz="UTC")  # daily steps, labelled with the local date
KNOWN = pd.DataFrame({"date": [pd.Timestamp(d).date() for d in ("2026-02-11", "2026-02-25", "2026-03-11", "2026-03-25")],
                      "kind": "jour férié", "label": "fête"})


@pytest.fixture()
def y(monkeypatch):
    s = pd.Series(100.0, index=DAY)
    for d, v in zip(KNOWN.date, (50, 60, 70, 200)):
        s[pd.Timestamp(d, tz="UTC")] = v

    def fake(context, horizon):
        m = np.full(horizon, 100.0)
        return F.QuantileForecast(np.array([0.1, 0.5, 0.9]), np.stack([m - 10, m, m + 10], axis=1))

    monkeypatch.setattr(F, "timestral_forecast", fake)
    return s


def says(**out):
    return lambda messages: json.dumps(out)


def test_only_the_announced_day_is_corrected_by_what_such_days_did(y):
    llm = says(kind="jour férié", date="2026-04-13", quote="lundi c'est férié")
    fc, context = note.apply("Coucou, lundi c’est férié !", y, F.timestral_forecast(y, 5), llm, KNOWN)
    assert context["factor"] == 0.65 and len(context["past"]) == 4  # median of 0.5, 0.6, 0.7 and 2
    assert np.allclose(fc.median, [100, 100, 65, 100, 100])


@pytest.mark.parametrize("out, why", [
    (dict(kind="grève", date="2026-04-13", quote="lundi c'est férié"), "Je connais"),
    (dict(kind="jour férié", date="2026-04-13", quote="lundi est férié"), "phrase citée"),
    (dict(kind="jour férié", date="2026-05-01", quote="lundi c'est férié"), "jours prévus"),
    (dict(kind="jour férié", date="2026-04-11", quote="lundi c'est férié"), "comparable"),  # a Saturday: no such day before
])
def test_anything_not_proven_changes_nothing(y, out, why):
    with pytest.raises(note.Unchanged, match=why):
        note.apply("Coucou, lundi c'est férié !", y, F.timestral_forecast(y, 5), says(**out), KNOWN)


def test_the_page_talks_to_the_agent_from_its_own_page_only(running):  # noqa: F811
    server, _, action_id = running
    seen = []
    server.agent = lambda args, text="": seen.append((args, text)) or iter([{"end": {"do": "answer", "text": "r"}}])
    assert call(server, "/api/ask", {"id": action_id, "text": "férié"}, Origin="http://evil.test")[0] == 403
    assert call(server, "/api/ask", {"id": "--spec x", "text": "férié"})[0] == 400
    assert call(server, "/api/ask", {"id": action_id, "text": " "})[0] == 400
    assert call(server, "/api/ask", {"id": action_id, "text": "férié"}) == (200, {"end": {"do": "answer", "text": "r"}})
    assert seen == [(["ask", action_id], "férié")]


def test_a_locked_store_only_reads():
    from aot.store import Store

    s = Store()
    try:
        s.load_series("paris_bike_year")
        s.lock()
        assert s.session.query("SELECT count() AS n FROM aot.raw", "DataFrame").n[0] > 9000
        for sql in ("INSERT INTO aot.raw VALUES ('x', now(), 1)", "SELECT * FROM file('/etc/hosts', LineAsString)",
                    "SET readonly = 0", "SELECT number FROM numbers(100000)"):
            with pytest.raises(Exception):
                s.session.query(sql, "DataFrame")
    finally:
        s.close()


def test_a_person_teaches_an_event_by_giving_its_past_dates(monkeypatch, tmp_path):
    from aot import sources

    monkeypatch.setattr(sources, "KIT", tmp_path)
    assert "Il m'en faut 3" in note.learn("Marché", ["2026-03-12", "2026-06-04", "pas une date", "2099-01-01"])
    assert note.learn("marché", ["2026-06-04", "2026-09-21"]).startswith("C'est noté : 3 jours « marché »")
    known = note.events()
    assert list(known[known.kind == "marché"].date.astype(str)) == ["2026-03-12", "2026-06-04", "2026-09-21"] and (known.kind == "jour férié").sum() > 50
    assert "dates passées" in note.learn("", []) 
