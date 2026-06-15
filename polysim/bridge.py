"""Python client for the Node physics host (polysim/host/server.mjs)."""
import json
import subprocess
from pathlib import Path

_REPO = Path(__file__).resolve().parents[1]
_SERVER = _REPO / "polysim" / "host" / "server.mjs"


class PolySim:
    def __init__(self) -> None:
        self._p = subprocess.Popen(
            ["node", str(_SERVER)],
            cwd=str(_REPO),
            stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            text=True, bufsize=1,
        )

    def _rpc(self, msg: dict) -> dict:
        assert self._p.stdin and self._p.stdout
        self._p.stdin.write(json.dumps(msg) + "\n")
        self._p.stdin.flush()
        line = self._p.stdout.readline()
        if not line:
            raise RuntimeError("physics host died")
        out = json.loads(line)
        if "error" in out:
            raise RuntimeError(out["error"])
        return out

    def setup(self, setup: dict) -> None:
        self._rpc({"cmd": "setup", **setup})

    def step(self, *, up=False, right=False, down=False, left=False, reset=False) -> dict:
        return self._rpc({"cmd": "step", "up": up, "right": right, "down": down, "left": left, "reset": reset})

    def reset(self) -> None:
        self._rpc({"cmd": "reset"})

    def rollout(self, events, max_frames: int) -> dict:
        ev = [[int(f), n, bool(p)] for (f, n, p) in events]
        return self._rpc({"cmd": "rollout", "events": ev, "maxFrames": int(max_frames)})

    def snapshot(self) -> int:
        """Capture the full physics state; returns an id for restore()."""
        return self._rpc({"cmd": "snapshot"})["id"]

    def restore(self, snap_id: int) -> None:
        """Restore a previously captured physics state (for branching search)."""
        self._rpc({"cmd": "restore", "id": int(snap_id)})

    def segment(self, events, max_frames: int, target=None) -> dict:
        """Run a sparse input sequence from the CURRENT state (restore a snapshot first), tracking the
        closest approach to `target`. Returns {framesToTarget, minDist, finished, finishFrame, framesRun}."""
        ev = [[int(f), n, bool(p)] for (f, n, p) in events]
        msg = {"cmd": "segment", "events": ev, "maxFrames": int(max_frames)}
        if target is not None:
            msg["target"] = [float(target[0]), float(target[1]), float(target[2])]
        return self._rpc(msg)

    def close(self) -> None:
        if self._p.poll() is None:
            self._p.terminate()
            self._p.wait(timeout=5)
