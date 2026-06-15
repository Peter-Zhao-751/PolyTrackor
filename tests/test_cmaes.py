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
