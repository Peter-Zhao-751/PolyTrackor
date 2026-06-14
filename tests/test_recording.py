"""Tests for codec/recording.py — PolyTrack Lv recording codec.

Run with: .venv/bin/pytest tests/test_recording.py -v
"""

import pytest
from codec.recording import decode_recording, encode_recording, inputs_per_frame

# ---------------------------------------------------------------------------
# Ground-truth fixture
# Entry id=19890968, track=009fad7f…, frames=29073
# ---------------------------------------------------------------------------
REAL_LV = (
    "eNo10k2IzlEUBvDf_b_vlJmRYWGy8DFqzGiYD7y-GUMmxpDxlaERakQ2FjRvSpmyIBsiSrOTHSuF"
    "jYUNxcLKQsna2pri3lNzu93uufee5zzPc267Mr6s9pollankc5uJmm8rNGued3qSNKkv1eAuG7jDIU"
    "5xhoOcYF-EuxjhLNszYtLHRMx8eIONnOQyY1zgElNMMst6HibTLbbwItnEYFVw8vtXiwp-P8e5xmFm"
    "AmQz5xVKB9gdt2uDQw-nldKZ4RCjAT7OQFDdyTB7-cubgD0W60XWBauhYNUIkEaUGIiKvZxjW8jJI"
    "Fu5UmmtOcojrof2X-znGcuT-6mkN1M5-V4ZTgX2YyTOteivvK9KmPV2J29r_qRCbGE04ikdVSmXFf"
    "3jcZuO5GqXr8nssoKQs2aq4ufK8GEsDO-N8Ei4vWp-vyf23eFkI7R08aAqt7ci5Xa8fBfNyj1aw83"
    "5dZBpdoS6bM7vxT7lNrW7F_Z2Jh8qffUifLRuvKe4-nOBH1HxZSqf6j8m90bt"
)
REAL_FRAMES = 29073


class TestRoundTrip:
    """The main success criterion: byte-exact re-encode of the real recording."""

    def test_round_trip_byte_exact(self):
        """decode then encode must reproduce the original string exactly."""
        events = decode_recording(REAL_LV)
        assert events, "decode_recording returned no events"
        result = encode_recording(events)
        assert result == REAL_LV, (
            f"Round-trip FAILED.\n"
            f"  Original  [{len(REAL_LV)} chars]: {REAL_LV[:60]}...\n"
            f"  Re-encoded [{len(result)} chars]: {result[:60]}..."
        )


class TestDecodeFixture:
    """Sanity checks on the decoded fixture data."""

    def setup_method(self):
        self.events = decode_recording(REAL_LV)

    def test_has_events(self):
        assert len(self.events) > 0

    def test_event_tuple_shape(self):
        for frame, input_name, pressed in self.events:
            assert isinstance(frame, int)
            assert input_name in ("up", "right", "down", "left", "reset")
            assert isinstance(pressed, bool)

    def test_max_frame_le_total_frames(self):
        """All toggle frames must fall within the run's total frame count."""
        max_frame = max(e[0] for e in self.events)
        assert max_frame <= REAL_FRAMES, (
            f"Max toggle frame {max_frame} exceeds total frames {REAL_FRAMES}"
        )

    def test_first_event_is_up_press_at_frame_0(self):
        """For this TAS the car is on the accelerator from the first frame."""
        first = self.events[0]
        assert first == (0, "up", True), f"Expected (0, 'up', True), got {first}"

    def test_total_event_count(self):
        """Fixture has 196 toggle events (11+119+12+54+0)."""
        assert len(self.events) == 196

    def test_no_reset_events(self):
        """This TAS never uses reset."""
        reset_events = [e for e in self.events if e[1] == "reset"]
        assert reset_events == []


class TestInputsPerFrame:
    """inputs_per_frame expands toggles into per-frame state dicts."""

    def test_simple_up_press_release(self):
        """up pressed at frame 0, released at frame 3 -> frames 0,1,2 have up=True."""
        events = [
            (0, "up", True),
            (3, "up", False),
        ]
        result = inputs_per_frame(events, total_frames=5)
        assert len(result) == 5
        assert result[0]["up"] is True
        assert result[1]["up"] is True
        assert result[2]["up"] is True
        assert result[3]["up"] is False
        assert result[4]["up"] is False
        # Other inputs must be False throughout
        for f in range(5):
            for k in ("right", "down", "left", "reset"):
                assert result[f][k] is False

    def test_multiple_inputs(self):
        """up and right pressed simultaneously."""
        events = [
            (0, "up", True),
            (0, "right", True),
            (2, "right", False),
            (5, "up", False),
        ]
        result = inputs_per_frame(events, total_frames=6)
        assert result[0] == {"up": True, "right": True, "down": False, "left": False, "reset": False}
        assert result[1] == {"up": True, "right": True, "down": False, "left": False, "reset": False}
        assert result[2] == {"up": True, "right": False, "down": False, "left": False, "reset": False}
        assert result[5] == {"up": False, "right": False, "down": False, "left": False, "reset": False}

    def test_empty_events(self):
        """No events -> all frames have all inputs False."""
        result = inputs_per_frame([], total_frames=3)
        assert result == [
            {"up": False, "right": False, "down": False, "left": False, "reset": False},
            {"up": False, "right": False, "down": False, "left": False, "reset": False},
            {"up": False, "right": False, "down": False, "left": False, "reset": False},
        ]

    def test_fixture_frame_0_is_up_pressed(self):
        """For the real fixture, frame 0 has up=True."""
        events = decode_recording(REAL_LV)
        per_frame = inputs_per_frame(events, total_frames=REAL_FRAMES)
        assert per_frame[0]["up"] is True

    def test_fixture_all_frames_returned(self):
        """inputs_per_frame returns exactly total_frames entries."""
        events = decode_recording(REAL_LV)
        per_frame = inputs_per_frame(events, total_frames=REAL_FRAMES)
        assert len(per_frame) == REAL_FRAMES


class TestEncodeEdgeCases:
    """encode_recording rejects malformed input."""

    def test_encode_requires_alternating(self):
        """Two consecutive presses of the same input must raise ValueError."""
        events = [
            (0, "up", True),
            (5, "up", True),   # second press without release
        ]
        with pytest.raises(ValueError, match="alternate"):
            encode_recording(events)
