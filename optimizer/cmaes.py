from __future__ import annotations
import cma
import numpy as np


def optimize(x0, evaluate, sigma0=20.0, max_gens=100, popsize=None, seed=0, on_best=None):
    """Minimize via CMA-ES. evaluate(list_of_vectors)->list_of_costs. on_best(gen,cost,x) fires on improvement."""
    opts = {"seed": seed, "verbose": -9}
    if popsize:
        opts["popsize"] = popsize
    es = cma.CMAEvolutionStrategy(np.asarray(x0, float), float(sigma0), opts)
    best_x, best_cost = None, float("inf")
    for gen in range(max_gens):
        cand = es.ask()
        costs = evaluate(cand)
        es.tell(cand, costs)
        i = int(np.argmin(costs))
        if costs[i] < best_cost:
            best_cost, best_x = float(costs[i]), np.array(cand[i])
            if on_best:
                on_best(gen, best_cost, best_x)
        if es.stop():
            break
    return best_x, best_cost, es
