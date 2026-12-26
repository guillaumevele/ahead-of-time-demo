"""Generic decisions: quantity, window, threshold. No network: Timestral and Mistral are stubs."""

import json

import numpy as np
import pytest

from aot import approval, decision, forecast as F, proof, tracing
from aot.store import Store

HOURLY = "SELECT toStartOfHour(ts) AS t, avg(value) AS v FROM aot.raw WHERE series = 'fr_load' GROUP BY t ORDER BY t"
needs_cli = pytest.mark.skipif(not proof.CLI.exists(), reason="agent-proof CLI not installed")


@pytest.fixture()
def store():
    s = Store()
    s.load_series()
    yield s
    s.close()


@pytest.fixture()
def stub_timestral(monkeypatch):
    """Median 100 + 10 * |step - 3.5| (lowest at steps 3-4), band +/- 20, levels 0.1 / 0.5 / 0.9."""

    def fake(context, horizon):
        levels = np.array([0.1, 0.5, 0.9])
        median = 100 + 10 * np.abs(np.arange(horizon) - 3.5)
        return F.QuantileForecast(levels, np.stack([median - 20, median, median + 20], axis=1))

    monkeypatch.setattr(F, "timestral_forecast", fake)


def spec(**over):
    base = {"name": "test", "question": "Test question?", "series_sql": HOURLY, "horizon": 8, "unit": "units"}
    return base | over


QUANTITY = spec(kind="quantity", cost_under=4, cost_over=1, aggregate="sum", action="prepare {value} units")
WINDOW = spec(kind="window", duration=2, objective="min", action="run the job from {start} to {end}")
THRESHOLD = spec(kind="threshold", threshold=150, above=True, level=0.9, action="raise the alert (act={act})")


def answering(**payload):
    return lambda messages: json.dumps({"rationale": "r", "confidence": "medium"} | payload)


def run(store, s, llm):
    return decision.propose(store, s, tracing.Tracer(None), llm=llm, allow_untraced=True)


def test_quantity_reference_uses_the_cost_quantile_and_records_the_gap(store, stub_timestral, monkeypatch):
    monkeypatch.setattr(decision.unseen, "score", lambda *a, **k: None)  # no hidden period: the raw forecast
    r = run(store, QUANTITY, answering(value=1000))
    assert r["status"] == "proposed"
    # critical level 4/(4+1) = 0.8 -> nearest stub column q90; sum of (median + 20) over 8 steps
    median = 100 + 10 * np.abs(np.arange(8) - 3.5)
    assert r["reference"]["value"] == pytest.approx(float((median + 20).sum()))
    assert r["reference"]["critical_level"] == 0.8
    assert r["gap_vs_reference"] == pytest.approx(1000 - float((median + 20).sum()))
    assert r["dry_run"] == "DRY RUN - would prepare 1000 units. Nothing was sent."


def test_window_finds_the_lowest_block(store, stub_timestral):
    def llm(messages):
        first = messages[1]["content"].split("Forecast:\n")[1].splitlines()[1].split(",")[0]
        import pandas as pd

        start = (pd.Timestamp(first) + pd.Timedelta(hours=3)).strftime("%Y-%m-%dT%H:%MZ")
        return json.dumps({"start_utc": start, "rationale": "r", "confidence": "high"})

    r = run(store, WINDOW, llm)
    assert r["status"] == "proposed"
    assert r["start_utc"] == r["reference"]["start_utc"]  # steps 3-4 are the lowest
    assert r["gap_vs_reference"] == 0


def test_threshold_reference_and_agreement(store, stub_timestral):
    # q90 = median + 20 crosses 150 at the edges (median 135 at step 0 -> 155)
    r = run(store, THRESHOLD, answering(act=False))
    assert r["reference"]["act"] is True
    assert r["agrees_with_reference"] is False  # the human sees that the agent disagrees with the rule
    assert r["dry_run"] == "DRY RUN - would ne rien faire. Nothing was sent."  # not "raise the alert"


@pytest.mark.parametrize(
    "s, payload, reason",
    [
        (QUANTITY, {"value": -3}, "non-negative"),
        (QUANTITY, {"value": True}, "non-negative"),
        (QUANTITY, {"value": 1e12}, "plausible"),
        (WINDOW, {"start_utc": "2001-01-01T00:00Z"}, "outside"),
        (THRESHOLD, {"act": "yes"}, "true or false"),
        (QUANTITY, {"value": 10, "confidence": "sure"}, "confidence"),
    ],
)
def test_guardrail_rejects_bad_proposals(store, stub_timestral, s, payload, reason):
    r = run(store, s, lambda m: json.dumps({"rationale": "r", "confidence": "low"} | payload))
    assert r["status"] == "invalid" and reason in r["reason"]


@pytest.mark.parametrize(
    "bad, message",
    [
        ({"kind": "guess"}, "kind"),
        ({"horizon": 0}, "horizon"),
        ({"cost_under": 0}, "cost_under"),
        ({"series_sql": ""}, "series_sql"),
    ],
)
def test_spec_validation(bad, message):
    with pytest.raises(ValueError, match=message):
        decision.validate_spec(QUANTITY | bad)


def test_nothing_executes_without_human_approval(store, stub_timestral, tmp_path):
    r = run(store, QUANTITY, answering(value=900))
    with pytest.raises(approval.ApprovalError):
        approval.execute(store, r["id"], tmp_path)
    assert approval.decide(store, r["id"], "alice", "yes", tmp_path) == "rejected"
    with pytest.raises(approval.ApprovalError):
        approval.execute(store, r["id"], tmp_path)


@needs_cli
def test_approved_generic_decision_runs_dry_with_a_verifiable_receipt(store, stub_timestral, tmp_path):
    r = run(store, QUANTITY, answering(value=900))
    assert approval.decide(store, r["id"], "alice", approval.confirmation_phrase(r["id"]), tmp_path) == "approved"
    ok, report = proof.verify_receipt(tmp_path / r["id"])
    assert ok, report
    assert approval.execute(store, r["id"], tmp_path) == "DRY RUN - would prepare 900 units. Nothing was sent."
    doc = proof.agent_run_document(store, r["id"])
    assert doc["actions"][2]["target"] == "test: prepare 900 units"
    assert doc["subject"] == "Test question?"


def test_example_specs_are_valid():
    from pathlib import Path

    specs = sorted((Path(__file__).resolve().parent.parent / "specs").glob("*.toml"))
    assert specs, "no example spec in specs/"
    for p in specs:
        decision.load_spec(p)


def test_action_template_is_plain_text_replacement(store, stub_timestral):
    r = run(store, QUANTITY | {"action": "prepare {value} {value.__class__} {nope}"}, answering(value=5))
    assert r["dry_run"] == "DRY RUN - would prepare 5 {value.__class__} {nope}. Nothing was sent."


def test_series_can_be_named_instead_of_queried(store, stub_timestral):
    r = run(store, QUANTITY | {"series_sql": "fr_load"}, answering(value=5))
    assert r["status"] == "proposed"


def test_every_forecast_lands_in_clickhouse_with_its_time_and_model_size(store, stub_timestral, monkeypatch):
    monkeypatch.setattr(decision.unseen, "score", lambda *a, **k: None)
    r = run(store, QUANTITY, answering(value=1000))
    kept = store.forecasts(r["id"])
    assert set(kept.stage) == {"timestral", "final"}
    assert len(kept) == 2 * 8 * 3  # two stages, 8 steps, 3 levels
    assert set(kept.model_size) == {"123M"} and set(kept.series) == {"test"}
    median = kept[(kept.stage == "timestral") & (kept.level == 0.5)].sort_values("step").value.to_numpy()
    assert median == pytest.approx(100 + 10 * np.abs(np.arange(8) - 3.5))
    assert kept.made_at.notna().all()
