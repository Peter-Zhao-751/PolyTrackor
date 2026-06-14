"""
PolyTrack recording (Lv) codec.

Format (reverse-engineered from main.bundle.js module 1754, class A / export v):

  Outer layer:
    URL-safe base64 (- / _) -> zlib deflate level-9 compressed bytes (header 78 DA)

  Inner layer (inflated bytes):
    5 concatenated sections, one per input in order: up, right, down, left, reset.

    Each section:
      [0-2]  uint24 LE  count  -- number of toggle-frame entries
      Then count * 3 bytes, each entry a uint24 LE delta-encoded frame number:
        entry[0]  stored as absolute frame number
        entry[i]  stored as frame[i] - frame[i-1]  (i > 0)

    The frame list for an input is the set of frames at which that input was toggled.
    Even index (0, 2, 4, ...) means "pressed" (key-down); odd index means "released".
    State is always off at frame 0 unless frame 0 appears in the list.

Frame numbering: 1000 Hz (1 ms per frame), max 5999999 frames (~100 min).
"""

from __future__ import annotations

import base64
import zlib

# Input names in the order they appear in the binary stream (matches JS class fields a,s,o,l,c)
_INPUT_ORDER = ("up", "right", "down", "left", "reset")

# ---------------------------------------------------------------------------
# Internal helpers — direct port of JS functions u (encode) and f (decode)
# ---------------------------------------------------------------------------

def _decode_section(data: bytes, offset: int) -> tuple[list[int], int]:
    """Decode one input-toggle section.  Returns (frame_list, new_offset)."""
    if offset + 3 > len(data):
        raise ValueError(f"Section header truncated at offset {offset}")
    count = data[offset] | data[offset + 1] << 8 | data[offset + 2] << 16
    end = offset + 3 + count * 3
    if end > len(data):
        raise ValueError(
            f"Section data truncated: need {end} bytes, have {len(data)}"
        )
    frames: list[int] = []
    prev = 0
    for i in range(count):
        base = offset + 3 + 3 * i
        delta = data[base] | data[base + 1] << 8 | data[base + 2] << 16
        frame = delta if i == 0 else prev + delta
        frames.append(frame)
        prev = frame
    return frames, end


def _encode_section(frames: list[int]) -> bytes:
    """Encode one input-toggle section to bytes (port of JS function u)."""
    n = len(frames)
    out = bytearray(3 + 3 * n)
    out[0] = n & 0xFF
    out[1] = (n >> 8) & 0xFF
    out[2] = (n >> 16) & 0xFF
    for i, frame in enumerate(frames):
        delta = frame if i == 0 else frame - frames[i - 1]
        out[3 + 3 * i] = delta & 0xFF
        out[3 + 3 * i + 1] = (delta >> 8) & 0xFF
        out[3 + 3 * i + 2] = (delta >> 16) & 0xFF
    return bytes(out)


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def decode_recording(lv: str) -> list[tuple[int, str, bool]]:
    """Decode a PolyTrack Lv recording string.

    Parameters
    ----------
    lv : str
        URL-safe base64 recording string (as returned by the leaderboard API).

    Returns
    -------
    list of (frame, input_name, pressed) tuples, sorted by frame then input order.
    ``input_name`` is one of: "up", "right", "down", "left", "reset".
    ``pressed=True`` for key-down events, ``False`` for key-up.
    """
    # Outer: URL-safe base64 -> zlib inflate
    padding = "=" * (-len(lv) % 4)
    compressed = base64.urlsafe_b64decode(lv + padding)
    inflated = zlib.decompress(compressed)

    # Inner: 5 sections
    events: list[tuple[int, str, bool]] = []
    offset = 0
    for input_name in _INPUT_ORDER:
        frames, offset = _decode_section(inflated, offset)
        for i, frame in enumerate(frames):
            pressed = (i % 2 == 0)  # even index = press, odd = release
            events.append((frame, input_name, pressed))

    events.sort(key=lambda e: (e[0], _INPUT_ORDER.index(e[1])))
    return events


def encode_recording(events: list[tuple[int, str, bool]]) -> str:
    """Encode toggle events back to a PolyTrack Lv recording string.

    Parameters
    ----------
    events : list of (frame, input_name, pressed)
        Must faithfully represent the toggle sequence: each input's press/release
        events must alternate starting with a press (pressed=True), which is
        exactly the contract that ``decode_recording`` produces.

    Returns
    -------
    URL-safe base64 recording string (byte-exact inverse of ``decode_recording``).
    """
    # Rebuild per-input sorted frame lists from toggle events
    per_input: dict[str, list[tuple[int, bool]]] = {name: [] for name in _INPUT_ORDER}
    for frame, input_name, pressed in events:
        per_input[input_name].append((frame, pressed))

    # Sort each list by frame; validate alternating press/release
    sections: dict[str, list[int]] = {}
    for name in _INPUT_ORDER:
        evs = sorted(per_input[name], key=lambda x: x[0])
        frames = []
        for idx, (frame, pressed) in enumerate(evs):
            expected_pressed = (idx % 2 == 0)
            if pressed != expected_pressed:
                raise ValueError(
                    f"Input '{name}': event at frame {frame} has pressed={pressed} "
                    f"but expected {expected_pressed} (events must alternate press/release)"
                )
            frames.append(frame)
        sections[name] = frames

    # Encode 5 sections
    payload = bytearray()
    for name in _INPUT_ORDER:
        payload.extend(_encode_section(sections[name]))

    # Compress with zlib level-9 (matches JS pako Deflate level:9 which uses zlib header)
    compressed = zlib.compress(bytes(payload), level=9)

    # URL-safe base64, no padding
    return base64.urlsafe_b64encode(compressed).decode().rstrip("=")


def inputs_per_frame(
    events: list[tuple[int, str, bool]], total_frames: int
) -> list[dict[str, bool]]:
    """Expand toggle events into a per-frame input state table.

    Parameters
    ----------
    events : list of (frame, input_name, pressed)
        As returned by ``decode_recording``.
    total_frames : int
        Number of frames to expand (exclusive upper bound); typically the
        ``frames`` field from the leaderboard API.

    Returns
    -------
    List of length ``total_frames``.  Each element is a dict
    ``{"up": bool, "right": bool, "down": bool, "left": bool, "reset": bool}``
    representing the input state at that frame.
    """
    # Build a change-map: frame -> {input: pressed}
    changes: dict[int, dict[str, bool]] = {}
    for frame, input_name, pressed in events:
        changes.setdefault(frame, {})[input_name] = pressed

    # Carry state forward frame by frame
    state = {name: False for name in _INPUT_ORDER}
    result: list[dict[str, bool]] = []
    for f in range(total_frames):
        if f in changes:
            state.update(changes[f])
        result.append(dict(state))
    return result
