"""
Tests for codec/track.py -- PolyTrack2 track save-string decoder.

Gold standard: Summer 5 official track
  trackId (SHA256 of canonical h() binary):
    7603aaeffa1989a649dfaa8e1804bed4481b49df233e377687d0669899566e52

The track file is at:
  assets/game/0.6.2/tracks/official/summer5.track
"""

from __future__ import annotations

import pathlib
import struct

import pytest

from codec.track import Part, decode_track, decode_track_with_id, track_data_bytes

# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------

REPO_ROOT = pathlib.Path(__file__).parent.parent
SUMMER5_PATH = REPO_ROOT / "assets" / "game" / "0.6.2" / "tracks" / "official" / "summer5.track"

# Gold-standard SHA256 trackId (from docs/superpowers/findings/2026-06-14-physics-spike-findings.md)
SUMMER5_TRACK_ID = "7603aaeffa1989a649dfaa8e1804bed4481b49df233e377687d0669899566e52"

# Checkpoint type IDs (bK)
_CHECKPOINT_TYPES = frozenset([52, 65, 75, 77])


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture(scope="module")
def summer5_save_string() -> str:
    return SUMMER5_PATH.read_text(encoding="ascii").strip()


@pytest.fixture(scope="module")
def summer5_parts(summer5_save_string: str) -> list[Part]:
    return decode_track(summer5_save_string)


@pytest.fixture(scope="module")
def summer5_parts_and_id(summer5_save_string: str) -> tuple[list[Part], str]:
    return decode_track_with_id(summer5_save_string)


# ---------------------------------------------------------------------------
# SHA256 gold-standard test
# ---------------------------------------------------------------------------

class TestTrackId:
    def test_summer5_track_id_matches_gold_standard(
        self, summer5_parts_and_id: tuple[list[Part], str]
    ) -> None:
        """The SHA256 of the canonical track binary must equal the known trackId."""
        _, computed_id = summer5_parts_and_id
        assert computed_id == SUMMER5_TRACK_ID, (
            f"trackId mismatch:\n"
            f"  got:      {computed_id}\n"
            f"  expected: {SUMMER5_TRACK_ID}"
        )


# ---------------------------------------------------------------------------
# Track structure sanity checks
# ---------------------------------------------------------------------------

class TestTrackStructure:
    def test_part_count_nonzero(self, summer5_parts: list[Part]) -> None:
        assert len(summer5_parts) > 0

    def test_exactly_one_finish(self, summer5_parts: list[Part]) -> None:
        finishes = [p for p in summer5_parts if p.type_id == 6]
        assert len(finishes) == 1, f"Expected 1 Finish, got {len(finishes)}"

    def test_at_least_one_start(self, summer5_parts: list[Part]) -> None:
        starts = [p for p in summer5_parts if p.type_id == 5]
        assert len(starts) >= 1, "Expected at least one Start (type_id=5)"

    def test_at_least_one_checkpoint(self, summer5_parts: list[Part]) -> None:
        checkpoints = [p for p in summer5_parts if p.type_id in _CHECKPOINT_TYPES]
        assert len(checkpoints) >= 1, "Expected at least one Checkpoint"

    def test_checkpoint_order_present_for_checkpoint_types(
        self, summer5_parts: list[Part]
    ) -> None:
        for p in summer5_parts:
            if p.type_id in _CHECKPOINT_TYPES:
                assert p.checkpoint_order is not None, (
                    f"Part type_id={p.type_id} at ({p.x},{p.y},{p.z}) "
                    f"missing checkpoint_order"
                )
            else:
                assert p.checkpoint_order is None, (
                    f"Part type_id={p.type_id} at ({p.x},{p.y},{p.z}) "
                    f"has unexpected checkpoint_order={p.checkpoint_order}"
                )

    def test_valid_rotation_values(self, summer5_parts: list[Part]) -> None:
        for p in summer5_parts:
            assert 0 <= p.rotation <= 3, f"rotation={p.rotation} out of range"

    def test_valid_rot_axis_values(self, summer5_parts: list[Part]) -> None:
        for p in summer5_parts:
            assert 0 <= p.rot_axis <= 5, f"rot_axis={p.rot_axis} out of range"


# ---------------------------------------------------------------------------
# Physics binary format tests
# ---------------------------------------------------------------------------

class TestPhysicsBinary:
    def test_byte_length_is_19_per_part(self, summer5_parts: list[Part]) -> None:
        data = track_data_bytes(summer5_parts)
        expected = 19 * len(summer5_parts)
        assert len(data) == expected, (
            f"Expected {expected} bytes (19 * {len(summer5_parts)} parts), "
            f"got {len(data)}"
        )

    def test_physics_struct_format(self, summer5_parts: list[Part]) -> None:
        """Each 19-byte record must unpack to the correct values."""
        data = track_data_bytes(summer5_parts)
        for i, p in enumerate(summer5_parts):
            off = 19 * i
            type_id, x, y, z, rotation, rot_axis, cp_order = struct.unpack_from(
                "<BiiiBBi", data, off
            )
            assert type_id == p.type_id
            assert x == p.x
            assert y == p.y
            assert z == p.z
            assert rotation == p.rotation
            assert rot_axis == p.rot_axis
            expected_cp = p.checkpoint_order if p.checkpoint_order is not None else -1
            assert cp_order == expected_cp

    def test_empty_list_produces_empty_bytes(self) -> None:
        assert track_data_bytes([]) == b""

    def test_checkpoint_order_minus_one_for_non_checkpoints(
        self, summer5_parts: list[Part]
    ) -> None:
        data = track_data_bytes(summer5_parts)
        for i, p in enumerate(summer5_parts):
            if p.type_id not in _CHECKPOINT_TYPES:
                off = 19 * i
                cp_order = struct.unpack_from("<i", data, off + 15)[0]
                assert cp_order == -1, (
                    f"Non-checkpoint part type_id={p.type_id} at index {i} "
                    f"has checkpoint_order={cp_order} (expected -1)"
                )


# ---------------------------------------------------------------------------
# Decode robustness
# ---------------------------------------------------------------------------

class TestDecodeRobustness:
    def test_whitespace_stripped(self, summer5_save_string: str) -> None:
        """decode_track should handle leading/trailing whitespace."""
        parts = decode_track("  " + summer5_save_string + "\n")
        assert len(parts) > 0

    def test_invalid_prefix_raises(self) -> None:
        with pytest.raises(ValueError, match="PolyTrack2"):
            decode_track("not_a_track_string")

    def test_bad_data_raises(self) -> None:
        with pytest.raises((ValueError, Exception)):
            decode_track("PolyTrack2" + "A" * 100)
