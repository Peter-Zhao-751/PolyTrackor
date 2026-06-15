from __future__ import annotations
import argparse, json, pathlib, numpy as np
from polysim.fidelity import build_track_setup
from optimizer.seed import load_seed_lv
from optimizer.parameterize import events_to_vector, vector_to_events
from optimizer.objective import rollout_cost
from optimizer.pool import RolloutPool
from optimizer.cmaes import optimize
from optimizer.checkpoints import CheckpointWriter
from codec.recording import encode_recording

# Resolve parttypes relative to the repo root (this file is optimizer/run.py).
_REPO = pathlib.Path(__file__).resolve().parents[1]
_PARTTYPES = _REPO / "assets" / "game" / "0.6.2" / "parttypes.json"

def optimize_track(save_string, seed_lv, track, runs_root, gens=100, workers=8, sigma0=10.0,
                   timestamp="", parttypes=None):
    if parttypes is None:
        parttypes = json.loads(_PARTTYPES.read_text())
    setup = build_track_setup(save_string, parttypes)
    seed_events = load_seed_lv(seed_lv)
    x0, template = events_to_vector(seed_events)
    pool = RolloutPool(setup, workers=workers)
    seed_frame = pool.map_rollouts([seed_events], max_frames=6_000_000)[0]["finish_frame"] or 6_000_000
    cw = CheckpointWriter(runs_root, track=track, seed_frame=seed_frame)
    cw.record(gen=-1, finish_frame=seed_frame, lv=seed_lv, timestamp=timestamp)
    cap = seed_frame + 500

    def evaluate(vectors):
        cand = [vector_to_events(v, template) for v in vectors]
        return [rollout_cost(r) for r in pool.map_rollouts(cand, max_frames=cap)]

    best = {"frame": seed_frame, "events": seed_events}
    def on_best(gen, cost, x):
        if cost < best["frame"]:
            ev = vector_to_events(x, template)
            best["frame"], best["events"] = int(cost), ev
            cw.record(gen=gen, finish_frame=int(cost), lv=encode_recording(ev), timestamp=timestamp)

    optimize(x0=x0, evaluate=evaluate, sigma0=sigma0, max_gens=gens, on_best=on_best)
    pool.close()
    return {"finished": True, "finish_frame": best["frame"], "lv": encode_recording(best["events"]),
            "seed_frame": seed_frame, "manifest": cw.manifest()}

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--track", required=True)
    ap.add_argument("--save-string-file", required=True)
    ap.add_argument("--seed-lv-file", required=True)
    ap.add_argument("--gens", type=int, default=100)
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--runs-root", default="runs")
    a = ap.parse_args()
    res = optimize_track(open(a.save_string_file).read().strip(), open(a.seed_lv_file).read().strip(),
                         a.track, a.runs_root, gens=a.gens, workers=a.workers)
    print(f"seed {res['seed_frame']} -> best {res['finish_frame']} (delta {res['seed_frame'] - res['finish_frame']})")

if __name__ == "__main__":
    main()
