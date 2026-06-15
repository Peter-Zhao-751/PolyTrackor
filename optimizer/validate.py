from __future__ import annotations
from polysim.fidelity import run_recording_on_track

def validate_recording(save_string: str, lv: str) -> dict:
    """In-sim confirmation + the manual in-game spot-check procedure (full automation = Plan 5)."""
    r = run_recording_on_track(save_string, lv)
    return {
        "finished": r["finished"],
        "finish_frame": r["finish_frame"],
        "injection_steps": (
            "1. Open https://www.kodub.com/apps/polytrack and the Summer 5 track. "
            "2. In DevTools, inject this Lv as a ghost/replay (Plan 5 will automate this). "
            f"3. Play it back and confirm the run finishes on frame {r['finish_frame']} (matching the sim)."
        ),
    }
