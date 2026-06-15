from __future__ import annotations
import numpy as np
def events_to_vector(events):
    vec = np.array([float(f) for (f, _, _) in events], dtype=float)
    template = [(n, p) for (_, n, p) in events]
    return vec, template
def vector_to_events(vec, template):
    raw = [(int(round(max(0.0, float(f)))), n, p) for f, (n, p) in zip(vec, template)]
    last, out = {}, []
    for f, n, p in raw:
        f = max(f, last.get(n, 0)); last[n] = f; out.append((f, n, p))
    return out
