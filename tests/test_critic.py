"""The critic, on the real answer Vibe gave on 2026-12-03 and on the real trend result."""

import json

import pytest

from aot import critic, trends
from aot.store import Store

# Verbatim answer of Vibe 3.2.1 (mistral-medium-3.5), 2026-12-03, asked for the trend of fr_load.
VIBE_ANSWER = (
    "La consommation française recule de **52,6 MW par jour** sur 7 jours (12–18 novembre 2026) "
    "et progresse de **230,2 MW par jour** sur 28 jours (22 octobre–18 novembre 2026).\n"
    "Le pic horaire atteint **61 760 MW** le 13 novembre à 07h00 UTC.\n"
    "Le cycle journalier affiche un maximum à **18h00 UTC** avec une amplitude de **14 411 MW**."
)


@pytest.fixture(scope="module")
def result():
    s = Store()
    try:
        s.load_series("fr_load")
        y = s.hourly("fr_load")
    finally:
        s.close()
    return trends.analyse(y.index, y.to_numpy())


def test_the_real_vibe_answer_has_exact_figures_but_one_mislabel(result):
    r = critic.check(VIBE_ANSWER, result)
    assert r["unmatched"] == []  # every figure exists in the tool result
    assert not r["ok"]
    bad_sentences = {m["sentence"] for m in r["mislabels"]}
    assert bad_sentences == {"Le pic horaire atteint **61 760 MW** le 13 novembre à 07h00 UTC."}
    assert all(m["field"].startswith("anomalies.top") for m in r["mislabels"])


def test_the_same_figure_called_an_anomaly_passes(result):
    fixed = VIBE_ANSWER.replace("Le pic horaire atteint", "Une anomalie : la consommation atteint")
    r = critic.check(fixed, result)
    assert r["ok"], r["mislabels"]


def test_an_invented_figure_is_caught(result):
    r = critic.check("La consommation progresse de 412,7 MW par jour sur 28 jours.", result)
    assert [u["text"] for u in r["unmatched"]] == ["412,7"]


def test_a_wrong_hour_is_caught(result):
    r = critic.check("Le cycle journalier culmine à 21h00 UTC.", result)
    assert [u["kind"] for u in r["unmatched"]] == ["hour"]


def test_the_daily_peak_called_an_anomaly_is_a_mislabel(result):
    r = critic.check("Une anomalie revient chaque jour à 18h00 UTC.", result)
    assert r["mislabels"] and r["mislabels"][0]["field"] == "seasonality.peak_at"


def test_model_review_is_optional_and_never_replaces_the_code_verdict(result, monkeypatch):
    monkeypatch.delenv("MISTRAL_API_KEY", raising=False)
    r = critic.review(VIBE_ANSWER, result)
    assert r["model_notes"] is None and not r["ok"]

    def fake_llm(messages):
        payload = json.loads(messages[1]["content"])
        assert any(c["text"] == "61 760" for c in payload["figures_and_their_fields"])
        return json.dumps({"notes": [{"sentence": "x", "problem": "anomaly called a peak", "fix": "y"}]})

    r = critic.review(VIBE_ANSWER, result, llm=fake_llm)
    assert r["model_notes"][0]["problem"] == "anomaly called a peak"
    assert not r["ok"]  # the deterministic verdict stands

    r = critic.review(VIBE_ANSWER, result, llm=lambda m: "not json")
    assert r["model_notes"] is None and "failed" in r["model_notes_skipped"]


def test_server_reads_only_the_mistral_key_from_the_named_file(tmp_path, monkeypatch):
    from aot import mcp_server

    f = tmp_path / ".env"
    f.write_text("OTHER_SECRET=nope\nMISTRAL_API_KEY='abc123'\n")
    # setenv first so monkeypatch records the variable and removes it after the test: a fake key
    # left in the environment would reach the MCP server started by the next test file.
    monkeypatch.setenv("MISTRAL_API_KEY", "x")
    monkeypatch.delenv("MISTRAL_API_KEY")
    monkeypatch.setenv("OTHER_SECRET", "x")
    monkeypatch.delenv("OTHER_SECRET")
    monkeypatch.setenv("AOT_ENV_FILE", str(f))
    mcp_server._load_key_file()
    import os

    assert os.environ["MISTRAL_API_KEY"] == "abc123"
    assert "OTHER_SECRET" not in os.environ


def test_the_wrong_direction_is_caught_and_the_right_one_passes(result):
    wrong = VIBE_ANSWER.replace("recule de **52,6", "progresse de **52,6")
    r = critic.check(wrong, result)
    assert any(m["text"] == "52,6" and m["field"] == "trend_slope.7d.per_day" for m in r["mislabels"])
    r = critic.check(VIBE_ANSWER.replace("Le pic horaire atteint", "Une anomalie : la consommation atteint"), result)
    assert r["ok"], r["mislabels"]  # "recule de 52,6" on a negative slope is right


def test_iso_dates_are_dates_not_invented_numbers(result):
    # Vibe's real answer of 2026-12-03 (second run): right, but rejected until this fix,
    # so Vibe "corrected" it in a loop until its turn limit.
    answer = (
        "Sur 28 jours (2026-10-22 à 2026-11-18 UTC), la consommation électrique fr_load augmente "
        "de 230,155 MW/jour (+0,44 %). Sur 7 jours (2026-11-12 à 2026-11-18 UTC), elle diminue "
        "de 52,593 MW/jour (-0,097 %). Fenêtre jusqu'à 2026-11-18T23:00:00+00:00."
    )
    r = critic.check(answer, result)
    assert r["unmatched"] == [] and r["mislabels"] == [], (r["unmatched"], r["mislabels"])
    assert critic.check(answer.replace("2026-10-22", "2026-10-25"), result)["unmatched"]
