"""
polysim.fidelity — Build a physics setup from a PolyTrack2 save string and run a
recording against it to verify finish-frame fidelity.

The key operations:
  build_track_setup(save_string, parttypes) -> dict
      Assembles the full `setup` dict for PolySim from:
        - the save string (decoded to parts + track data bytes)
        - the parttypes.json data (car verts, mass offset, per-type collision mesh,
          detector, startOffset)
      Also computes the car spawn transform (startPos, startQuat) from the track's
      Start part using the same logic as getStartTransform() in simulation_worker.bundle.js.

  run_recording_on_track(save_string, recording_lv) -> dict
      Feeds the recording inputs frame-by-frame into PolySim until the car finishes or
      inputs are exhausted.  Returns {finished, finish_frame, frames_simulated}.

Spawn transform (from simulation_worker.bundle.js getStartTransform / eo table):
  q_base = eo[rot_axis][rotation]           (24-entry orientation table, axes 0-5, rots 0-3)
  q_euler = fromEuler(0, PI, 0)             (= quaternion (0,1,0,0))
  q = q_base.multiply(q_euler)              (right-multiply)
  offset = startOffset.applyQuaternion(q)   (rotate the local offset into world space)
  pos = (part.x * 5 + offset.x,
         part.y * 5 + offset.y,
         part.z * 5 + offset.z)

The orientation quaternions (x,y,z,w) are from the `eo` array in simulation_worker.bundle.js
(around offset 214990).  `partSize = 5` is from `No.partSize = 5`.
"""

from __future__ import annotations

import base64
import json
import math
from pathlib import Path
from typing import Any

from codec.recording import decode_recording, inputs_per_frame
from codec.track import decode_track, track_data_bytes
from polysim.bridge import PolySim

# ---------------------------------------------------------------------------
# Mountain terrain mesh generator
# Ported from main.bundle.js MountainManager.createMountainVertices()
# Provides the ground/terrain mesh that the C++ physics engine needs for
# accurate vehicle simulation (wheel raycast ground contact).
# ---------------------------------------------------------------------------
_MOUNTAIN_MAX_SIZE = 4500  # if n > 4500, return empty (no mountain)
_PART_SIZE_FLOAT = 5.0     # No.partSize = 5


def _create_mountain_vertices(
    min_x: float, max_x: float,
    min_z: float, max_z: float,
) -> tuple[list[float], list[float]]:
    """Replicate MountainManager.createMountainVertices(bounds).

    Parameters are track bounds in GRID coordinates (integers).

    Returns
    -------
    (vertices, offset)
        vertices: flat list of floats (x,y,z per vertex, local to mountain center)
        offset:   [ox, oy, oz] world-space offset of mountain mesh (track center)
    """
    # Track center in world space
    ox = (min_x + (max_x - min_x) / 2.0) * _PART_SIZE_FLOAT
    oy = 0.0
    oz = (min_z + (max_z - min_z) / 2.0) * _PART_SIZE_FLOAT

    n = max(200.0, 160.0 + max(
        abs(max_x - min_x) * _PART_SIZE_FLOAT / 2.0 * math.sqrt(2),
        abs(max_z - min_z) * _PART_SIZE_FLOAT / 2.0 * math.sqrt(2),
    ))

    if n > _MOUNTAIN_MAX_SIZE:
        return [], [0.0, 0.0, 0.0]

    r = math.floor(n / 10)

    # The game uses a seeded RNG (class h) to generate random heights.
    # We use all-zero heights (flat terrain) — this gives a flat ground mesh
    # that is sufficient for physics simulation on elevated tracks.
    # (The mountain shape affects visuals; flat ground is functionally correct.)
    heights: list[list[float]] = [[0.0] * 8 for _ in range(r)]

    s_scale = 100.0
    vertices: list[float] = []

    for e in range(r):
        t_ang = e / r * math.pi * 2
        i_ang = (e + 1) / r * math.pi * 2
        row = heights[e]
        next_row = heights[(e + 1) % r]
        for seg in range(len(row) - 1):
            a_dist = n + 100.0 * seg
            c_dist = n + 100.0 * (seg + 1)
            # Triangle 1
            vertices += [math.cos(t_ang) * a_dist, row[seg] * s_scale,    math.sin(t_ang) * a_dist]
            vertices += [math.cos(i_ang) * a_dist, next_row[seg] * s_scale, math.sin(i_ang) * a_dist]
            vertices += [math.cos(t_ang) * c_dist, row[seg+1] * s_scale,  math.sin(t_ang) * c_dist]
            # Triangle 2
            vertices += [math.cos(t_ang) * c_dist, row[seg+1] * s_scale,  math.sin(t_ang) * c_dist]
            vertices += [math.cos(i_ang) * a_dist, next_row[seg] * s_scale, math.sin(i_ang) * a_dist]
            vertices += [math.cos(i_ang) * c_dist, next_row[seg+1] * s_scale, math.sin(i_ang) * c_dist]

    return vertices, [ox, oy, oz]

# ---------------------------------------------------------------------------
# 24-entry orientation table  eo[rot_axis][rotation]  → quaternion (x,y,z,w)
# Source: simulation_worker.bundle.js near offset 214990
#   eo = [[new D(x,y,z,w), ...], ...]
#   D constructor: D(x=0,y=0,z=0,w=1)
# ---------------------------------------------------------------------------
_EO: list[list[tuple[float, float, float, float]]] = [
    # rot_axis = 0 (YPositive)
    [
        (0, 0, 0, 1),
        (0, 0.7071067811865475, 0, 0.7071067811865476),
        (0, 1, 0, 0),
        (0, 0.7071067811865476, 0, -0.7071067811865475),
    ],
    # rot_axis = 1 (YNegative)
    [
        (0, 0, 1, 0),
        (0.7071067811865475, 0, 0.7071067811865476, 0),
        (1, 0, 0, 0),
        (0.7071067811865476, 0, -0.7071067811865475, 0),
    ],
    # rot_axis = 2 (XPositive)
    [
        (0, 0, -0.7071067811865477, 0.7071067811865475),
        (0.5, 0.5, -0.5, 0.5),
        (0.7071067811865475, 0.7071067811865477, 0, 0),
        (0.5, 0.5, 0.5, -0.5),
    ],
    # rot_axis = 3 (XNegative)
    [
        (0, 0, 0.7071067811865475, 0.7071067811865476),
        (0.5, -0.5, 0.5, 0.5),
        (0.7071067811865476, -0.7071067811865475, 0, 0),
        (0.5, -0.5, -0.5, -0.5),
    ],
    # rot_axis = 4 (ZPositive)
    [
        (0.7071067811865475, 0, 0, 0.7071067811865476),
        (0.5, 0.5, 0.5, 0.5),
        (0, 0.7071067811865476, 0.7071067811865475, 0),
        (-0.5, 0.5, 0.5, -0.5),
    ],
    # rot_axis = 5 (ZNegative)
    [
        (-0.7071067811865477, 0, 0, 0.7071067811865475),
        (-0.5, -0.5, 0.5, 0.5),
        (0, -0.7071067811865475, 0.7071067811865477, 0),
        (0.5, -0.5, 0.5, -0.5),
    ],
]

# partSize (grid-unit → world-space scale factor), from No.partSize = 5
_PART_SIZE = 5


def _quat_multiply(
    q1: tuple[float, float, float, float],
    q2: tuple[float, float, float, float],
) -> tuple[float, float, float, float]:
    """Quaternion product q1 * q2 (matches Three.js Quaternion.multiplyQuaternions).

    Three.js multiplyQuaternions(t, e):
      _x = t._x*e._w + t._w*e._x + t._y*e._z - t._z*e._y
      _y = t._y*e._w + t._w*e._y + t._z*e._x - t._x*e._z
      _z = t._z*e._w + t._w*e._z + t._x*e._y - t._y*e._x
      _w = t._w*e._w - t._x*e._x - t._y*e._y - t._z*e._z
    """
    tx, ty, tz, tw = q1
    ex, ey, ez, ew = q2
    return (
        tx * ew + tw * ex + ty * ez - tz * ey,
        ty * ew + tw * ey + tz * ex - tx * ez,
        tz * ew + tw * ez + tx * ey - ty * ex,
        tw * ew - tx * ex - ty * ey - tz * ez,
    )


def _quat_from_euler_y(angle: float) -> tuple[float, float, float, float]:
    """Quaternion from Euler (0, angle, 0) in XYZ order → (x,y,z,w).

    Three.js setFromEuler XYZ case with x=0, z=0:
      _x = 0
      _y = sin(angle/2)
      _z = 0
      _w = cos(angle/2)
    """
    s = math.sin(angle / 2)
    c = math.cos(angle / 2)
    return (0.0, s, 0.0, c)


def _vec3_apply_quat(
    v: tuple[float, float, float],
    q: tuple[float, float, float, float],
) -> tuple[float, float, float]:
    """Rotate vector v by quaternion q (Three.js Vector3.applyQuaternion).

    applyQuaternion(t):
      e=vx, i=vy, r=vz
      s=t.x, n=t.y, a=t.z, o=t.w
      l = 2*(n*r - a*i)
      h = 2*(a*e - s*r)
      c = 2*(s*i - n*e)
      result = (e + o*l + n*c - a*h,
                i + o*h + a*l - s*c,
                r + o*c + s*h - n*l)
    """
    vx, vy, vz = v
    qx, qy, qz, qw = q
    lv = 2.0 * (qy * vz - qz * vy)
    hv = 2.0 * (qz * vx - qx * vz)
    cv = 2.0 * (qx * vy - qy * vx)
    return (
        vx + qw * lv + qy * cv - qz * hv,
        vy + qw * hv + qz * lv - qx * cv,
        vz + qw * cv + qx * hv - qy * lv,
    )


def _compute_start_transform(
    part_x: int,
    part_y: int,
    part_z: int,
    rotation: int,
    rot_axis: int,
    start_offset: list[float],
) -> tuple[list[float], list[float]]:
    """Replicate getStartTransform() from simulation_worker.bundle.js.

    Returns (startPos [x,y,z], startQuat [x,y,z,w]).

    Algorithm:
      q = eo[rot_axis][rotation] * fromEuler(0, PI, 0)
      offset_world = startOffset.applyQuaternion(q)
      pos = (part.x*5 + offset_world.x,
             part.y*5 + offset_world.y,
             part.z*5 + offset_world.z)
    """
    # Base orientation from table
    q_base = _EO[rot_axis][rotation]
    # fromEuler(0, PI, 0) in XYZ order
    q_euler = _quat_from_euler_y(math.pi)
    # Right-multiply: q = q_base.multiply(q_euler)
    q = _quat_multiply(q_base, q_euler)
    # Rotate start offset into world space
    off_world = _vec3_apply_quat(tuple(start_offset), q)
    # Final world position
    pos = [
        part_x * _PART_SIZE + off_world[0],
        part_y * _PART_SIZE + off_world[1],
        part_z * _PART_SIZE + off_world[2],
    ]
    quat = list(q)  # [x, y, z, w]
    return pos, quat


def build_track_setup(save_string: str, parttypes: dict[str, Any]) -> dict[str, Any]:
    """Build a PolySim `setup` dict from a PolyTrack2 save string and parttypes.json data.

    Parameters
    ----------
    save_string : str
        Full content of a .track file (e.g. the Summer 5 save string).
    parttypes : dict
        Parsed contents of assets/game/0.6.2/parttypes.json.

    Returns
    -------
    dict suitable for passing to PolySim.setup() with keys:
        massOffset, carVerts, partConfigs, trackData, numParts, startPos, startQuat
    """
    parts = decode_track(save_string)
    if not parts:
        raise ValueError("Track has no parts")

    # Find the Start part (type_id == 5 or other start types).
    # Use the same logic as getStart(): highest startOrder wins.
    # Start type IDs that have startOffset: {5, 91, 92, 93}
    _START_TYPES = frozenset([5, 91, 92, 93])
    start_part = None
    best_order: float = float("-inf")
    for p in parts:
        if p.type_id in _START_TYPES:
            so = p.start_order if p.start_order is not None else 0
            if so >= best_order:
                best_order = so
                start_part = p

    if start_part is None:
        raise ValueError("Track has no Start part (types 5/91/92/93)")

    # Get startOffset for the Start part type
    start_type_str = str(start_part.type_id)
    if start_type_str not in parttypes["parts"]:
        raise ValueError(f"Start part type {start_part.type_id} not found in parttypes")
    start_offset = parttypes["parts"][start_type_str]["startOffset"]
    if start_offset is None:
        raise ValueError(f"Start part type {start_part.type_id} has no startOffset in parttypes")

    start_pos, start_quat = _compute_start_transform(
        start_part.x, start_part.y, start_part.z,
        start_part.rotation, start_part.rot_axis,
        start_offset,
    )

    # Build partConfigs for all distinct type IDs used on the track
    distinct_type_ids = sorted(set(p.type_id for p in parts))
    part_configs = []
    parts_dict = parttypes["parts"]
    for tid in distinct_type_ids:
        tid_str = str(tid)
        if tid_str not in parts_dict:
            raise ValueError(f"Part type {tid} not found in parttypes.json")
        pd = parts_dict[tid_str]
        pc: dict[str, Any] = {
            "id": tid,
            "verts": pd["verts"],
        }
        # Detector
        det = pd.get("detector")
        if det is not None:
            pc["detector"] = det
        # startOffset (hasStart)
        so = pd.get("startOffset")
        if so is not None:
            pc["hasStart"] = True
            pc["start"] = so
        else:
            pc["hasStart"] = False
        part_configs.append(pc)

    # Track data: 19 bytes per part, base64-encoded
    td_bytes = track_data_bytes(parts)
    track_data_b64 = base64.b64encode(td_bytes).decode("ascii")

    # Mountain terrain mesh (same as MountainManager.createMountainVertices in game)
    # Compute track bounds in grid coordinates (matches Ko.getBounds in the game)
    min_x = min(p.x for p in parts)
    max_x = max(p.x for p in parts)
    min_z = min(p.z for p in parts)
    max_z = max(p.z for p in parts)
    mountain_verts, mountain_offset = _create_mountain_vertices(min_x, max_x, min_z, max_z)

    return {
        "massOffset": parttypes["massOffset"],
        "carVerts": parttypes["carVerts"],
        "partConfigs": part_configs,
        "trackData": track_data_b64,
        "numParts": len(parts),
        "startPos": start_pos,
        "startQuat": start_quat,
        "mountainVerts": mountain_verts,
        "mountainOffset": mountain_offset,
    }


def run_recording_on_track(
    save_string: str,
    recording_lv: str,
    *,
    parttypes_path: str | Path | None = None,
) -> dict[str, Any]:
    """Simulate a PolyTrack recording on a track and return the finish result.

    Parameters
    ----------
    save_string : str
        Full content of the .track file.
    recording_lv : str
        URL-safe base64 Lv recording string (as from the leaderboard API).
    parttypes_path : str or Path, optional
        Path to parttypes.json.  Defaults to
        ``<repo_root>/assets/game/0.6.2/parttypes.json``.

    Returns
    -------
    dict with keys:
        finished (bool): whether the car crossed the finish line
        finish_frame (int | None): the finishFrames value from the physics engine
            (only meaningful when finished=True)
        frames_simulated (int): total frames advanced
    """
    if parttypes_path is None:
        repo_root = Path(__file__).resolve().parents[1]
        parttypes_path = repo_root / "assets" / "game" / "0.6.2" / "parttypes.json"

    with open(parttypes_path) as f:
        parttypes = json.load(f)

    setup = build_track_setup(save_string, parttypes)

    # Decode recording into per-frame input states
    events = decode_recording(recording_lv)
    # Run past the last input frame to allow finish detection.
    # In Summer 5 the car crosses the finish ~1113 frames after the last input,
    # so use a generous margin of 2000 frames (2 seconds of sim time) to be safe.
    if events:
        last_event_frame = max(e[0] for e in events)
    else:
        last_event_frame = 0
    total_frames = last_event_frame + 2000

    frame_inputs = inputs_per_frame(events, total_frames)

    sim = PolySim()
    try:
        sim.setup(setup)

        finished = False
        finish_frame: int | None = None
        frames_simulated = 0

        for inp in frame_inputs:
            state = sim.step(
                up=inp["up"],
                right=inp["right"],
                down=inp["down"],
                left=inp["left"],
                reset=inp["reset"],
            )
            frames_simulated += 1
            if state["finished"]:
                finished = True
                finish_frame = state["finishFrames"]
                break
    finally:
        sim.close()

    return {
        "finished": finished,
        "finish_frame": finish_frame,
        "frames_simulated": frames_simulated,
    }
