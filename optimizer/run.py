from __future__ import annotations
import argparse, json, pathlib, numpy as np
from polysim.fidelity import build_track_setup
from optimizer.seed import load_seed_lv
from optimizer.parameterize import events_to_vector, vector_to_events
from optimizer.objective import make_progress_cost
from optimizer.trajectory import build_reference, ReferenceProgress
from optimizer.pool import RolloutPool
from optimizer.cmaes import optimize
from optimizer.refine import refine as refine_search
from optimizer.checkpoints import CheckpointWriter
from codec.recording import encode_recording

# Resolve parttypes relative to the repo root (this file is optimizer/run.py).
_REPO = pathlib.Path(__file__).resolve().parents[1]
_PARTTYPES = _REPO / "assets" / "game" / "0.6.2" / "parttypes.json"

_REFINE_GEN = 10_000_000  # checkpoint "generation" tag for the refine stage (sorts after CMA gens)


def optimize_track(save_string, seed_lv, track, runs_root, gens=100, workers=8, sigma0=10.0,
                   timestamp="", parttypes=None, refine=False, budget_margin=100,
                   refine_deltas=(-3, -2, -1, 1, 2, 3), refine_windows=(),
                   refine_max_passes=20, refine_max_evals=None):
    """Seed -> (optional CMA-ES coarse stage) -> refine -> best, against the continuous progress
    objective (progress along the seed's own racing line).  Returns the best `.lv` + finish frame.

    The CMA-ES stage rolls candidates to ``seed_frame - budget_margin`` (clear of the finish hover
    zone); refine rolls to ``seed_frame + budget_margin`` so genuine finishes report their true frame.
    ``refine=True`` enables the frame-perfect integer hill-climb that actually beats the seed.
    """
    if parttypes is None:
        parttypes = json.loads(_PARTTYPES.read_text())
    setup = build_track_setup(save_string, parttypes)
    seed_events = load_seed_lv(seed_lv)
    x0, template = events_to_vector(seed_events)
    pool = RolloutPool(setup, workers=workers)
    try:
        seed_frame = pool.map_rollouts([seed_events], max_frames=6_000_000)[0]["finish_frame"] or 6_000_000
        cw = CheckpointWriter(runs_root, track=track, seed_frame=seed_frame)
        cw.record(gen=-1, finish_frame=seed_frame, lv=seed_lv, timestamp=timestamp)

        # Reference racing line (the seed's own dense trajectory) + the continuous progress cost.
        ref = ReferenceProgress(build_reference(setup, seed_events, seed_frame + 10))
        refine_cap = seed_frame + budget_margin
        refine_cost = make_progress_cost(ref, budget=refine_cap)

        best = {"frame": seed_frame, "events": seed_events}

        # --- CMA-ES coarse stage (optional; flat-stop disabled) ---
        if gens and gens > 0:
            cma_budget = max(1, seed_frame - budget_margin)
            cma_cost = make_progress_cost(ref, budget=cma_budget)

            def evaluate(vectors):
                cand = [vector_to_events(v, template) for v in vectors]
                return [cma_cost(r) for r in pool.map_rollouts(cand, max_frames=cma_budget)]

            def on_best(gen, cost, x):
                # A genuine finish under budget costs < seed_frame; non-finishers cost ~10*F (huge).
                if cost < best["frame"]:
                    ev = vector_to_events(x, template)
                    best["frame"], best["events"] = int(cost), ev
                    cw.record(gen=gen, finish_frame=int(cost), lv=encode_recording(ev), timestamp=timestamp)

            optimize(x0=x0, evaluate=evaluate, sigma0=sigma0, max_gens=gens,
                     on_best=on_best, ignore_flat_stop=True)

        # --- Refine stage (the workhorse: integer hill-climb on the true finish frame) ---
        if refine:
            def refine_eval(elists):
                return [refine_cost(r) for r in pool.map_rollouts(elists, max_frames=refine_cap)]

            refined_events, refined_cost = refine_search(
                best["events"], refine_eval, deltas=refine_deltas, windows=refine_windows,
                max_passes=refine_max_passes, max_evals=refine_max_evals,
            )
            if refined_cost < best["frame"]:
                best["frame"], best["events"] = int(refined_cost), refined_events
                cw.record(gen=_REFINE_GEN, finish_frame=int(refined_cost),
                          lv=encode_recording(refined_events), timestamp=timestamp)

        return {"finished": True, "finish_frame": best["frame"],
                "lv": encode_recording(best["events"]), "seed_frame": seed_frame,
                "manifest": cw.manifest()}
    finally:
        pool.close()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--track", required=True)
    ap.add_argument("--save-string-file", required=True)
    ap.add_argument("--seed-lv-file", required=True)
    ap.add_argument("--gens", type=int, default=100)
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--runs-root", default="runs")
    ap.add_argument("--refine", action="store_true", help="run the frame-perfect integer refine stage")
    ap.add_argument("--budget-margin", type=int, default=100)
    ap.add_argument("--refine-max-passes", type=int, default=20)
    a = ap.parse_args()
    res = optimize_track(open(a.save_string_file).read().strip(), open(a.seed_lv_file).read().strip(),
                         a.track, a.runs_root, gens=a.gens, workers=a.workers, refine=a.refine,
                         budget_margin=a.budget_margin, refine_max_passes=a.refine_max_passes)
    print(f"seed {res['seed_frame']} -> best {res['finish_frame']} (delta {res['seed_frame'] - res['finish_frame']})")


if __name__ == "__main__":
    main()
