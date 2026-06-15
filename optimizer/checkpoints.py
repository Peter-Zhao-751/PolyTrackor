from __future__ import annotations
import json, pathlib, pickle
class CheckpointWriter:
    def __init__(self, root, track: str, seed_frame: int):
        self.dir = pathlib.Path(root) / track
        self.dir.mkdir(parents=True, exist_ok=True)
        self.seed_frame = int(seed_frame); self._manifest = []
    def record(self, gen: int, finish_frame: int, lv: str, timestamp: str = "") -> None:
        fname = f"gen{gen:05d}_{finish_frame}.lv"
        (self.dir / fname).write_text(lv)
        self._manifest.append({"gen": int(gen), "finish_frame": int(finish_frame), "file": fname,
                               "delta_vs_seed": self.seed_frame - int(finish_frame), "timestamp": timestamp})
        (self.dir / "manifest.json").write_text(json.dumps(self._manifest, indent=2))
    def manifest(self): return list(self._manifest)
    def save_state(self, obj) -> None: (self.dir / "optimizer_state.pkl").write_bytes(pickle.dumps(obj))
    def load_state(self):
        p = self.dir / "optimizer_state.pkl"
        return pickle.loads(p.read_bytes()) if p.exists() else None
