from __future__ import annotations
from concurrent.futures import ThreadPoolExecutor
from polysim.bridge import PolySim


class RolloutPool:
    def __init__(self, setup: dict, workers: int = 4):
        self._sims = [PolySim() for _ in range(workers)]
        for s in self._sims:
            s.setup(setup)
        self._ex = ThreadPoolExecutor(max_workers=workers)

    def map_rollouts(self, event_lists, max_frames: int):
        results = [None] * len(event_lists)
        # assign candidate i to worker (i % workers); chunk into waves so no worker runs two concurrently
        n = len(self._sims)
        items = list(enumerate(event_lists))
        for w in range(0, len(items), n):
            wave = items[w:w + n]

            def run(pair):
                i, events = pair
                return i, self._sims[i % n].rollout(events, max_frames)

            for i, r in self._ex.map(run, wave):
                results[i] = r
        return results

    def close(self):
        self._ex.shutdown(wait=True)
        for s in self._sims:
            s.close()
