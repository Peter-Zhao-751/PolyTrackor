from __future__ import annotations
PENALTY = 1e12
def rollout_cost(result: dict) -> float:
    if result.get("finished"):
        return float(result["finish_frame"])
    checkpoints = bin(int(result.get("checkpoints") or 0)).count("1")
    progress = checkpoints * 1e6 + float(result.get("frames_run") or 0)
    return PENALTY - progress


def make_progress_cost(ref_progress, *, budget, ref_length=None):
    """Continuous cost: minimize finish frame; for non-finishers, maximize progress along the seed line.

    ``ref_progress`` is a ``trajectory.ReferenceProgress``.  ``budget`` is the rollout's ``max_frames``
    (any genuine finish is <= this).  Returns ``cost(result)``:

      finished (finish_frame <= budget)  -> float(finish_frame)            # ranked by frame
      not finished                       -> CEIL - progress(last_pos)      # further along -> cheaper

    CEIL = 10 * F (F = reference length in frames).  Every non-finisher costs >= CEIL - F = 9F; every
    finisher costs <= budget.  The ordering (finisher < non-finisher) therefore holds **as long as
    budget < 9F** — which it always is here: ``budget`` is ``seed_frame +- margin`` and F == seed_frame,
    so budget ~= F << 9F.  The progress term gives the search its smooth gradient.
    Guards (Plan 4.1 §8b): a finish reported past the budget, or a non-finisher with no last_pos, is
    the union/hover-zone corruption and is scored as the worst non-finisher (CEIL) rather than trusted.
    """
    F = ref_length if ref_length is not None else len(ref_progress.ref)
    ceil = 10.0 * float(F)

    def cost(result: dict) -> float:
        if result.get("finished"):
            # Union invariant (server.mjs): a finished result carries no position.
            assert result.get("last_pos") is None, "finished result unexpectedly has last_pos"
            ff = result.get("finish_frame")
            if ff is None or ff > budget + 1:   # impossible finish -> corruption; distrust
                return ceil
            return float(ff)
        last_pos = result.get("last_pos")
        if last_pos is None:                    # corrupt non-finisher -> worst
            return ceil
        s = ref_progress.progress(last_pos, int(result.get("frames_run") or 0))
        return ceil - s

    return cost
