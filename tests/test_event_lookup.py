"""One action must not inherit another's proposal or last event."""

from aot.store import Store


def test_lookup_is_exact_and_keeps_history(tmp_path):
    with Store.brief(tmp_path / "log") as store:
        store.log_event("a", "proposed", "agent", {"name": "first"})
        store.log_event("b", "proposed", "agent", {"name": "second"})
        store.log_event("a", "rejected", "human:test", {})
        assert list(store.events("a").event) == ["proposed", "rejected"]
        assert list(store.events("a").index) == [0, 2]
        assert store.status("b") == "proposed" and store.status("a") == "rejected"
        assert store.proposal("b") == {"name": "second"}
        assert len(store.events()) == 3
        for other in ("", "missing", "a'", "a\\", "é"):
            assert store.events(other).empty
            assert store.status(other) is None and store.proposal(other) is None


def test_unrecognized_forecast_id_never_returns_every_forecast(tmp_path):
    with Store.brief(tmp_path / "log") as store:
        store.log_forecast("abc", "load", ["2026-01-01"], [0.5], [[42]], "final", "test")
        assert list(store.forecasts().value) == [42]
        assert list(store.forecasts("abc").value) == [42]
        for other in ("", "b!", "abc'", "abc\\"):
            assert store.forecasts(other).empty
