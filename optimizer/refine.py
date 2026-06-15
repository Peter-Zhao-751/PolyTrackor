"""Local integer hill-climb over toggle frames — the frame-perfect polish stage.

The fitness landscape is flat-or-cliff with rare razor-thin (+-1 frame) improving moves (measured: a
single toggle +1 frame buys 6 frames on the Summer 5 seed).  CMA-ES's continuous Gaussian can't land
those exact integer moves and is punished by the surrounding DNF cliffs.  Integer coordinate descent
can: each pass tries every single-toggle nudge (and optional block shifts), evaluates them all in one
batched ``evaluate`` call, and greedily takes the single best-improving move.  Deterministic (no RNG).
"""
from __future__ import annotations

import numpy as np

from optimizer.parameterize import events_to_vector, vector_to_events


def refine(seed_events, evaluate, *, deltas=(-3, -2, -1, 1, 2, 3), windows=(), coords=None,
           max_passes=20, max_evals=None):
    """Greedy coordinate-descent refinement of toggle frames.

    ``evaluate(list_of_event_lists) -> list_of_costs`` is injected (real = pool + progress objective;
    tests pass a synthetic cost).  ``deltas`` are the per-toggle frame nudges tried each pass;
    ``windows`` are block-shift lengths (each contiguous window is shifted by +-1).  ``coords``
    restricts which toggle indices may move (default: all).  Returns ``(best_events, best_cost)``;
    never worse than the seed.
    """
    x0, template = events_to_vector(seed_events)
    x = np.round(np.asarray(x0, dtype=float))
    best_events = vector_to_events(x, template)
    best_cost = float(evaluate([best_events])[0])
    n_evals = 1
    n = len(x)
    move_coords = range(n) if coords is None else [i for i in coords if 0 <= i < n]

    for _ in range(max_passes):
        if max_evals is not None and n_evals >= max_evals:
            break

        cand_x = []
        for i in move_coords:
            for d in deltas:
                xi = x.copy()
                xi[i] = max(0.0, x[i] + d)
                cand_x.append(xi)
        for length in windows:
            for start in range(0, max(0, n - length + 1)):
                for d in (-1.0, 1.0):
                    xi = x.copy()
                    xi[start:start + length] = np.maximum(0.0, xi[start:start + length] + d)
                    cand_x.append(xi)
        if not cand_x:
            break

        cand_events = [vector_to_events(xi, template) for xi in cand_x]
        costs = evaluate(cand_events)
        n_evals += len(cand_events)

        j = int(np.argmin(costs))
        if costs[j] < best_cost - 1e-9:
            best_cost = float(costs[j])
            best_events = cand_events[j]
            # Canonicalize the search state to the realized (clamped) frames.
            x = np.round(np.asarray(events_to_vector(best_events)[0], dtype=float))
        else:
            break  # local optimum: no single move improves

    return best_events, best_cost
