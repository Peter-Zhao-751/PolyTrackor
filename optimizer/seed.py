from __future__ import annotations
from codec.recording import decode_recording
def load_seed_lv(lv: str):
    """Seed events from a raw Lv recording string."""
    return decode_recording(lv)
def load_seed_replay(path: str):
    """Seed events from the user's exported replay file. The export wraps an Lv recording;
    strip the wrapper, then delegate to load_seed_lv. Wrapper format pending a user sample / RE."""
    raise NotImplementedError(
        "Provide the exported replay's Lv payload (or a sample) to finalize the wrapper parser; "
        "use load_seed_lv(<lv-string>) in the meantime."
    )
