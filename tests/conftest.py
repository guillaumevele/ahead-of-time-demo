from contextlib import closing

import numpy as np
import pytest

from aot import forecast as F


@pytest.fixture()
def store():
    """A fresh load series for each agent and decision test."""
    from aot.store import Store

    with closing(Store()) as db:
        db.load_series()
        yield db


@pytest.fixture()
def flat_forecast(monkeypatch):
    """Same deterministic forecast for the page, its questions and team notes."""
    def fake(context, horizon):
        m = np.full(horizon, 100.0)
        return F.QuantileForecast(np.array([0.1, 0.5, 0.9]), np.stack([m - 10, m, m + 10], axis=1))

    monkeypatch.setattr(F, "timestral_forecast", fake)
