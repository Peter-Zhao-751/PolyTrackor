from __future__ import annotations
PENALTY = 1e12
def rollout_cost(result: dict) -> float:
    if result.get("finished"):
        return float(result["finish_frame"])
    checkpoints = bin(int(result.get("checkpoints") or 0)).count("1")
    progress = checkpoints * 1e6 + float(result.get("frames_run") or 0)
    return PENALTY - progress
