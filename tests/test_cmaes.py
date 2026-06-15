"""
Tests for optimizer.cmaes.optimize — CMA-ES driver.
"""
import numpy as np
from optimizer.cmaes import optimize


def test_converges_on_quadratic():
    target = np.array([10.0, 630.0, 680.0])

    def evaluate(vectors):
        return [float(np.sum((v - target) ** 2)) for v in vectors]

    best_x, best_cost, _ = optimize(
        x0=np.zeros(3), evaluate=evaluate, sigma0=50.0, max_gens=200, seed=1
    )
    assert best_cost < 1.0
    assert np.allclose(best_x, target, atol=1.0)


def _flat(vectors):
    return [1.0 for _ in vectors]


def test_flat_objective_early_stops_by_default():
    # A constant objective trips CMA-ES's flat-fitness termination well before max_gens.
    _, _, es = optimize(x0=np.zeros(4), evaluate=_flat, sigma0=1.0, max_gens=80, seed=1)
    assert es.countiter < 80


def test_ignore_flat_stop_runs_full_budget():
    # With ignore_flat_stop the flat-fitness termination is disabled, so the run uses every gen.
    _, _, es = optimize(
        x0=np.zeros(4), evaluate=_flat, sigma0=1.0, max_gens=80, seed=1, ignore_flat_stop=True
    )
    assert es.countiter == 80


def test_ignore_flat_stop_still_converges_on_quadratic():
    target = np.array([10.0, 630.0, 680.0])

    def evaluate(vectors):
        return [float(np.sum((v - target) ** 2)) for v in vectors]

    _, best_cost, _ = optimize(
        x0=np.zeros(3), evaluate=evaluate, sigma0=50.0, max_gens=200, seed=1, ignore_flat_stop=True
    )
    assert best_cost < 1.0
