"""Seed-reference progress signal for the optimizer.

The seed run is the real racing line.  Progress of any candidate is measured as *how far along the
seed's own dense per-frame trajectory* its final position got — a continuous, frame-unit signal that
(unlike a part-center centerline or the unreliable checkpoint byte) is robust on a track that loops
back near itself.  The search is anchored by the candidate's ``frames_run`` and widened only if the
nearest reference point lands on the window edge, which keeps progress monotone through loops.
"""
from __future__ import annotations

import numpy as np

from codec.recording import inputs_per_frame
from polysim.bridge import PolySim


class ReferenceProgress:
    """Project a candidate's last position onto the seed reference trajectory.

    ``ref`` is an (F, 3) array of the seed car's world position at each pre-finish frame.
    ``progress(last_pos, frame_hint)`` returns a float in seed-frame units: a candidate whose
    position matches where the seed was at a *later* frame is *further along* (faster).
    """

    def __init__(self, ref: np.ndarray):
        self.ref = np.asarray(ref, dtype=float)

    def progress(self, last_pos, frame_hint: int, window: int = 3000) -> float:
        ref = self.ref
        F = len(ref)
        if F <= 1:
            return 0.0
        pos = np.asarray(last_pos, dtype=float)
        # Clamp the anchor into range: a non-finisher's frames_run can exceed F (the reference stops
        # at the finish, but the refine budget is seed_frame + margin).  Keeps the window non-empty.
        hint = max(0, min(int(frame_hint), F - 1))

        # Find the nearest reference frame, widening the search window off any edge it sticks to.
        w = max(1, int(window))
        while True:
            lo = max(0, hint - w)
            hi = min(F, hint + w + 1)
            seg = ref[lo:hi]
            d = np.sum((seg - pos) ** 2, axis=1)
            j = int(np.argmin(d))
            full = lo == 0 and hi == F
            expandable = (j == 0 and lo > 0) or (j == len(seg) - 1 and hi < F)
            if full or not expandable:
                break
            w *= 2
        i = lo + j
        best_d = float(d[j])

        # Sub-frame projection onto the adjacent segments for continuity (the gradient).
        best_s = float(i)
        for a in (i - 1, i):
            b = a + 1
            if a < 0 or b >= F:
                continue
            v = ref[b] - ref[a]
            L2 = float(v @ v)
            if L2 <= 0.0:
                continue
            t = float((pos - ref[a]) @ v / L2)
            t = min(1.0, max(0.0, t))
            proj = ref[a] + t * v
            dd = float(np.sum((pos - proj) ** 2))
            if dd <= best_d:
                best_d = dd
                best_s = a + t
        return best_s


def build_reference(setup: dict, seed_events, max_frames: int) -> np.ndarray:
    """Step the seed run frame-by-frame in a fresh sim and record its per-frame world position.

    Returns an (F, 3) array, one row per pre-finish frame (stops at the finish).  Cheap and
    deterministic (~1.5 s for ~50k frames on Summer 5).
    """
    frame_inputs = inputs_per_frame(seed_events, max_frames)
    sim = PolySim()
    out: list[list[float]] = []
    try:
        sim.setup(setup)
        for inp in frame_inputs:
            st = sim.step(
                up=inp["up"], right=inp["right"], down=inp["down"], left=inp["left"], reset=inp["reset"]
            )
            if st["finished"]:
                break
            out.append(st["pos"])
    finally:
        sim.close()
    return np.asarray(out, dtype=float) if out else np.zeros((0, 3), dtype=float)
