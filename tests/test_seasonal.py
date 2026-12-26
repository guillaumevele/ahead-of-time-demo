import numpy as np
import pytest

from aot.forecast import seasonal_naive


def test_short_history_does_not_shift_the_season():
    np.testing.assert_array_equal(seasonal_naive([2, 3], 7, 3), [np.nan, 2, 3, np.nan, 2, 3, np.nan])
    np.testing.assert_array_equal(seasonal_naive([], 2, 24), [np.nan, np.nan])
    with pytest.raises(ValueError, match="season"):
        seasonal_naive([2, 3], 1, 0)
    with pytest.raises(ValueError):
        seasonal_naive([2, 3], -1, 1)


def test_all_repetitions_use_the_latest_observation_in_the_same_position():
    y = np.array([4, np.nan, 5, np.nan, np.nan, np.nan, np.nan, np.nan])
    np.testing.assert_array_equal(seasonal_naive(y, 5, 2), [5, np.nan, 5, np.nan, 5])
    np.testing.assert_array_equal(seasonal_naive(y, 1, 2), [5])
    assert np.isnan(y[-2])
