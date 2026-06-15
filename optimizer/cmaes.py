from __future__ import annotations
import cma
import numpy as np

# CMA-ES termination conditions that fire on a flat / stagnant fitness landscape.
# (Disabling these is the Plan 4.1 fix: a coarse-objective plateau must not early-stop the run.)
_FLAT_STOP_KEYS = frozenset({
    "tolfun", "tolfunhist", "tolfunrel", "tolflatfitness", "tolstagnation",
    "flatfitness", "flat fitness",
})


def optimize(x0, evaluate, sigma0=20.0, max_gens=100, popsize=None, seed=0, on_best=None,
             ignore_flat_stop=False, opts=None):
    """Minimize via CMA-ES. evaluate(list_of_vectors)->list_of_costs. on_best(gen,cost,x) fires on improvement.

    ignore_flat_stop: when True the flat-fitness / stagnation terminations are disabled so a flat
        region does not early-stop the run.  Real stops (tolx, ftarget, conditioncov, numerical) still
        halt.  Done in two layers: the thresholds are made unreachable AND a flat-only es.stop() is
        ignored.
    opts: extra cma options merged in last (takes precedence).
    """
    cma_opts = {"seed": seed, "verbose": -9}
    if popsize:
        cma_opts["popsize"] = popsize
    if ignore_flat_stop:
        # Make the flat-fitness/stagnation thresholds unreachable.  tolfun*/range conditions test
        # `range < tol`, so 0 (range is >= 0) never fires; tolflatfitness/tolstagnation are *iteration
        # counts*, so a value above max_gens is never reached within the run.
        cma_opts.update({
            "tolfun": 0, "tolfunhist": 0, "tolfunrel": 0,
            "tolflatfitness": max_gens + 1, "tolstagnation": max_gens + 1,
        })
    if opts:
        cma_opts.update(opts)
    es = cma.CMAEvolutionStrategy(np.asarray(x0, float), float(sigma0), cma_opts)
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
        stop = es.stop()
        if stop:
            if ignore_flat_stop and set(stop).issubset(_FLAT_STOP_KEYS):
                continue
            break
    return best_x, best_cost, es
