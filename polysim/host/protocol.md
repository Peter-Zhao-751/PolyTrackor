# polysim JSON-lines physics protocol

`polysim/host/server.mjs` is a persistent, headless Node.js process that wraps the
PolyTrack physics WASM.  It reads **one JSON object per stdin line** and writes
**one JSON object per stdout line**.  Empty lines are ignored.

---

## Commands

### `setup`

Initialise (or reinitialise) the physics engine.  Must be the first command sent.

**Request fields:**

| field | type | description |
|-------|------|-------------|
| `cmd` | `"setup"` | command discriminator |
| `massOffset` | `number` | car mass centre offset (float32; use `0.0` for default) |
| `carVerts` | `number[]` | flat float32 array of car convex-hull vertices (x,y,z triplets) |
| `partConfigs` | `PartConfig[]` | one entry per distinct track-part *type* used on the track |
| `trackData` | `string` | **base64-encoded** track binary (19 bytes × numParts, little-endian; see track format below) |
| `numParts` | `number` | number of track parts encoded in `trackData` |
| `startPos` | `[x, y, z]` | car spawn position in world space |
| `startQuat` | `[x, y, z, w]` | car spawn orientation (unit quaternion) |

**`PartConfig` shape:**

| field | type | description |
|-------|------|-------------|
| `id` | `number` | part type id (`Za` enum: Start=5, Straight=0, Finish=6, …) |
| `verts` | `number[]` | flat float32 collision mesh vertices (x,y,z triplets) |
| `hasStart` | `boolean` | true if this part type carries a car-start offset |
| `start` | `[x, y, z]` &#124; undefined | start offset within the part (required when `hasStart` is true) |

**Response:** `{"ok":true}` or `{"error":"<message>"}`.

---

### `reset`

Tear down the current simulation and reinitialise from the parameters of the most
recent `setup` command.  Equivalent to re-sending that `setup` command.

**Request:** `{"cmd":"reset"}`

**Response:** `{"ok":true}` or `{"error":"no prior setup to reset to"}`.

---

### `step`

Advance the simulation by one 1 ms physics frame.

**Request fields:**

| field | type | default | description |
|-------|------|---------|-------------|
| `cmd` | `"step"` | — | command discriminator |
| `up` | `boolean` | false | accelerate |
| `right` | `boolean` | false | steer right |
| `down` | `boolean` | false | brake / reverse |
| `left` | `boolean` | false | steer left |
| `reset` | `boolean` | false | reset car to start position |

**Response fields:**

| field | type | description |
|-------|------|-------------|
| `frame` | `number` | 1-based frame counter (increments every step) |
| `pos` | `[x, y, z]` | car position — **see UNION caveat below** |
| `finished` | `boolean` | true once the car has crossed the finish line |
| `finishFrames` | `number` | frame count at finish — **see UNION caveat below** |
| `started` | `boolean` | true once the car has left the start tile |

---

### `rollout`

Run a complete input sequence in a fresh simulation (equivalent to `reset` +
many `step` calls) and return a one-shot summary.  No per-frame round-trips;
the entire loop runs inside the Node process.

**Request fields:**

| field | type | description |
|-------|------|-------------|
| `cmd` | `"rollout"` | command discriminator |
| `events` | `[frame, name, pressed][]` | sparse toggle events. Each entry is a 3-element array: frame index (integer), control name (`"up"`, `"right"`, `"down"`, `"left"`, `"reset"`), and new pressed state (boolean). Only frames where an input *changes* need to be listed. |
| `maxFrames` | `number` | hard frame limit — stop early if the car has not finished by this frame |

**Response fields:**

| field | type | description |
|-------|------|-------------|
| `finished` | `boolean` | true if the car crossed the finish line before `maxFrames` |
| `finish_frame` | `number \| null` | finish-frame value from the physics engine (only valid when `finished === true`) |
| `frames_run` | `number` | number of frames advanced (0-based loop index at exit) |
| `checkpoints` | `number` | raw byte 4 of the car-state buffer — a best-effort proxy for checkpoint progress, used for DNF reward shaping in the optimizer. **Not a true popcounted bit-mask** — treat as an opaque progress proxy only. |
| `last_pos` | `[x, y, z] \| null` | car position at the last frame (only valid when `finished === false`; `null` when finished) |

---

## Track binary format

19 bytes per part, little-endian:

| bytes | type | description |
|-------|------|-------------|
| 1 | `uint8` | part type id (`Za` enum) |
| 4 | `int32 LE` | grid x |
| 4 | `int32 LE` | grid y |
| 4 | `int32 LE` | grid z |
| 1 | `uint8` | rotation (0–3) |
| 1 | `uint8` | rotation axis (`Ka` enum: YPositive=0) |
| 4 | `int32 LE` | checkpoint order (-1 if none) |

Example — one Start tile at (0,0,0), rotation 0:

```
bytes: [5, 0,0,0,0, 0,0,0,0, 0,0,0,0, 0, 0, 255,255,255,255]
base64: BQAAAAAAAAAAAAAAAAAA/////w==
```

---

## 227-byte car-state buffer UNION (important)

The C++ `updateCarModel` writes a 227-byte buffer.  **Bytes 12–25 form a union**
whose interpretation depends on the `finished` flag (byte 11, bit 1):

```
[0-3]   int32 LE: carId
[4-6]   3 bytes:  checkpoint bits
[7-10]  float32:  simulation time
[11]    uint8 flags
          bit 0 = started
          bit 1 = finished
          bits 3-6 = wheel contact[0-3]

--- UNION begins ---
When finished === false:
  [12-13] uint16 LE: frame counter
  [14-25] float32 LE x3: position {x, y, z}   ← VALID
  [12-14]                                       ← not meaningful as finishFrames

When finished === true:
  [12-14] 3-byte LE: finishFrames              ← VALID
  [14-25]            position bytes             ← NOT meaningful (byte 14 is shared)
--- UNION ends ---

[26-41] float32 LE x4: quaternion {x, y, z, w}
```

### Consumer rules

- Always check `finished` before using the union fields.
- `pos` is only trustworthy when `finished === false`.
- `finishFrames` is only trustworthy when `finished === true`.
- Do not cache `finishFrames` from a non-finished frame — the value is meaningless.
- Do not use `pos` after `finished` becomes true — byte 14 has been repurposed.

---

## Error responses

Any command that throws returns `{"error":"<message>"}` on stdout.  The server
continues running after an error.

---

## Tick rate

One `step` command advances the simulation by exactly **1 ms** (1000 Hz fixed
timestep, matching the real PolyTrack game and its deterministic-math WASM).
Frame N corresponds to N milliseconds of simulated time.
