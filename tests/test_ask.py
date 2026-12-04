"""Talking to the page: an answer uses computed figures only, and the memory never tells the end before the decision."""

import json

import numpy as np
import pytest

from aot import ask, decision, forecast as F, memo, screen, tracing
from aot.store import Store

SPEC = {"name": "stock", "question": "Combien ?", "series_sql": "paris_bike", "horizon": 24, "unit": "vélos",
        "kind": "quantity", "cost_under": 3, "cost_over": 1, "action": "préparer {value} vélos"}


@pytest.fixture()
def page(monkeypatch, tmp_path):
    def fake(context, horizon):
        m = np.full(horizon, 100.0)
        return F.QuantileForecast(np.array([0.1, 0.5, 0.9]), np.stack([m - 10, m, m + 10], axis=1))

    monkeypatch.setattr(F, "timestral_forecast", fake)
    db = tmp_path / "db"
    with Store.brief(db) as s:
        s.load_series("paris_bike")
        decision.propose(s, SPEC, tracing.Tracer(None), allow_untraced=True,
                         llm=lambda m: json.dumps({"value": 2640, "rationale": "r", "confidence": "medium"}))
    (p,) = screen.proposals(db)
    data = Store()
    data.load_series("paris_bike")
    yield p, data
    data.close()


def answer(page, *replies, text="Pourquoi ?"):
    p, data = page
    said = iter(replies)
    return ask.run(text, p, data, None, tracing.Tracer(None), reader=lambda m: next(said), allow_untraced=True)


def test_a_figure_from_nowhere_is_refused(page):
    wrong, right = ({"do": "answer", "text": t} for t in ("Il en faudra 9 999.", "Il en faut 2 640, en manquer coûte 3 fois plus."))
    assert answer(page, json.dumps(wrong), json.dumps(right))["text"] == right["text"]
    assert "prouvée" in answer(page, *[json.dumps(wrong)] * 3)["text"]


def test_a_decision_on_unknown_data_is_refused(page):
    out = {"do": "decide", "series": "meteo", "horizon": 24, "unit": "degrés", "kind": "quantity", "question": "q", "action": "a", "cost_under": 1, "cost_over": 1}
    assert "prouvée" in answer(page, *[json.dumps(out)] * 3)["text"]


def test_the_memory_never_tells_what_happened_before_the_person_answers(page, monkeypatch):
    p, data = page
    monkeypatch.setattr(memo, "what_happened", lambda p, data: 2000.0)
    (waiting,) = memo.stories([p], data)
    (done,) = memo.stories([p | {"status": "executed_dry_run", "decided": {"by": "alice", "at": "", "reason": ""}}], data)
    assert "real" not in [s["kind"] for s in waiting["sheets"]]
    assert done["sheets"][-1]["text"] == "2 000 vélos. Il en restait 640."


def test_the_lessons_are_computed():
    out = memo.lessons([{"id": "a", "before": 11523.1, "real": 7867.0, "unit": "passages"}])
    assert out[0]["text"] == "Sans lui, on prévoyait 11 523 passages. Il y en a eu 7 867."
    assert "48 %" in out[1]["text"] and "13 heures" in out[2]["text"]
