"""PolyTrackor racing-line optimizer (staged CMA-ES over toggle-times)."""
from optimizer.run import optimize_track
from optimizer.validate import validate_recording
__all__ = ["optimize_track", "validate_recording"]
