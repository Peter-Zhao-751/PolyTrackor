"""Tests for optimizer.objective.make_progress_cost — the continuous progress objective."""
import numpy as np
import pytest

from optimizer.objective import make_progress_cost, rollout_cost
from optimizer.trajectory import ReferenceProgress


def straight(n=100):
    return np.stack([np.arange(n, dtype=float), np.zeros(n), np.zeros(n)], axis=1)


def cost_fn(budget=120):
    return make_progress_cost(ReferenceProgress(straight(100)), budget=budget)


def test_finisher_cheaper_than_any_nonfinisher():
    cost = cost_fn()
    fin = cost({"finished": True, "finish_frame": 95, "frames_run": 95, "last_pos": None})
    dnf = cost({"finished": False, "finish_frame": None, "frames_run": 99, "last_pos": [99.0, 0, 0]})
    assert fin == 95.0
    assert fin < dnf


def test_more_progress_is_cheaper():
    cost = cost_fn()
    far = cost({"finished": False, "last_pos": [80.0, 0, 0], "frames_run": 80})
    near = cost({"finished": False, "last_pos": [20.0, 0, 0], "frames_run": 20})
    assert far < near


def test_progress_cost_is_continuous():
    cost = cost_fn()
    a = cost({"finished": False, "last_pos": [40.0, 0, 0], "frames_run": 40})
    b = cost({"finished": False, "last_pos": [40.5, 0, 0], "frames_run": 40})
    assert b < a
    assert (a - b) == pytest.approx(0.5, abs=1e-6)


def test_corrupt_finish_past_budget_is_distrusted():
    # The hover-zone bug yields finished=True with finish_frame > budget; do not treat as a cheap win.
    cost = cost_fn(budget=50)
    corrupt = cost({"finished": True, "finish_frame": 94, "frames_run": 33, "last_pos": None})
    dnf = cost({"finished": False, "last_pos": [10.0, 0, 0], "frames_run": 10})
    assert corrupt >= dnf


def test_corrupt_nonfinisher_without_pos_is_worst():
    cost = cost_fn()
    missing = cost({"finished": False, "finish_frame": None, "frames_run": 10, "last_pos": None})
    ok = cost({"finished": False, "last_pos": [10.0, 0, 0], "frames_run": 10})
    assert missing > ok


def test_existing_rollout_cost_is_untouched():
    assert rollout_cost(
        {"finished": True, "finish_frame": 49894, "frames_run": 49894, "checkpoints": 7}
    ) == 49894
