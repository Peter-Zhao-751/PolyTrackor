"""
PolyTrack track save-string decoder.

Format: PolyTrack24pdrZ... (or any PolyTrack2... file)

Encoding chain (reverse-engineered from main.bundle.js modules 6582, 7754, 3075):

  File:  'PolyTrack2' + custom_encode(zlib15(custom_encode(zlib9(header || track_binary))))

  Where:
    - custom_encode / custom_decode: module 7754's variable-width alphanumeric encoding
      (alphanumeric only; 'e'/'f' encode as 5-bit values, all others as 6-bit)
    - zlib15: zlib deflate with windowBits=15
    - zlib9: zlib deflate with windowBits=9 (standard zlib header: 0x18/0x19 prefix)
    - header: name_len(u8) name(utf8) author_len(u8) [author(utf8)] lastModified(u8 + opt i32)
    - track_binary: the canonical h() output (env, sun, min coords, byte-sizes, part groups)

Track binary format (module 6582 u() / module 9117 h()):
    environment    u8     (0=Summer, 1=Winter, 2=Desert)
    sunRep         u8     (0-179, sun direction representation)
    min_x          i32 LE
    min_y          i32 LE
    min_z          i32 LE
    byte_sizes     u8     bits[1:0]=x_bytes, bits[3:2]=y_bytes, bits[5:4]=z_bytes (1..4)
    for each type group (sorted by type_id):
        type_id    u8
        count      i32 LE
        for each part (sorted by x/y/z, then rotation/rotAxis/color/checkpointOrder/startOrder):
            x-min_x  x_bytes LE unsigned
            y-min_y  y_bytes LE unsigned
            z-min_z  z_bytes LE unsigned
            flags    u8   bits[1:0]=rotation, bits[4:2]=rotAxis
            color    u8
            [checkpoint_order  u16 LE]  (only for type_id in bK=[52,65,75,77])
            [start_order       i32 LE]  (only for type_id in l1=[5,91,92,93])

Physics binary format (19 bytes/part, for simulation worker):
    type_id        u8
    x              i32 LE
    y              i32 LE
    z              i32 LE
    rotation       u8
    rotAxis        u8
    checkpoint_order  i32 LE  (-1 if none)

SHA256 trackId = sha256(track_binary)  [hex digest]
"""

from __future__ import annotations

import hashlib
import struct
import zlib
from dataclasses import dataclass


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

# Checkpoint detector types (module 2600 bK)
_BK: frozenset[int] = frozenset([52, 65, 75, 77])

# Start types with startOffset field (module 2600 l1)
_L1: frozenset[int] = frozenset([5, 91, 92, 93])

# Alphanumeric alphabet used by module 7754's custom encoder
_CHARSET = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789"

# Bitmask for 5-bit character detection (= 30 = 0b011110 in JS)
_FIVEBIT_MASK = 30


# ---------------------------------------------------------------------------
# Public data model
# ---------------------------------------------------------------------------

@dataclass
class Part:
    """One track piece as decoded from a PolyTrack2 save string."""
    type_id: int
    x: int
    y: int
    z: int
    rotation: int           # 0-3
    rot_axis: int           # 0-5 (YPositive=0, YNegative=1, XPositive=2, XNegative=3, ZPositive=4, ZNegative=5)
    color: int              # 0=Default, 1=Summer, 2=Winter, 3=Desert, 32..40=Custom0..8
    checkpoint_order: int | None   # u16, only for type_id in {52,65,75,77}
    start_order: int | None        # i32, only for type_id in {5,91,92,93}


# ---------------------------------------------------------------------------
# Module 7754: custom variable-width alphanumeric encoder/decoder
# ---------------------------------------------------------------------------

def _build_reverse_lookup() -> list[int]:
    table = [-1] * 256
    for idx, ch in enumerate(_CHARSET):
        table[ord(ch)] = idx
    return table

_REVERSE_LOOKUP: list[int] = _build_reverse_lookup()


def _m7754_decode(s: str) -> bytes:
    """Decode a module-7754 custom-encoded string to raw bytes.

    Characters 'e' (value 30) and 'f' (value 31) are 5-bit codes;
    all other valid alphanumeric characters are 6-bit codes.
    """
    out: list[int] = []
    bit_pos = 0                # next bit to write in out[]
    n = len(s)

    def _push_bits(val: int, n_bits: int, is_last: bool) -> None:
        nonlocal bit_pos
        byte_idx = bit_pos // 8
        # Extend output array as needed
        while byte_idx >= len(out):
            out.append(0)
        bit_off = bit_pos - 8 * byte_idx
        out[byte_idx] |= (val << bit_off) & 0xFF
        if bit_off > 8 - n_bits and not is_last:
            nxt = byte_idx + 1
            while nxt >= len(out):
                out.append(0)
            out[nxt] |= val >> (8 - bit_off)

    for i, ch in enumerate(s):
        code = ord(ch)
        if code >= len(_REVERSE_LOOKUP):
            raise ValueError(f"Character {ch!r} not in custom alphabet")
        val = _REVERSE_LOOKUP[code]
        if val == -1:
            raise ValueError(f"Character {ch!r} not in custom alphabet")
        is_last = (i == n - 1)
        if (val & _FIVEBIT_MASK) == _FIVEBIT_MASK:
            _push_bits(val, 5, is_last)
            bit_pos += 5
        else:
            _push_bits(val, 6, is_last)
            bit_pos += 6

    return bytes(out)


def _m7754_encode(data: bytes) -> str:
    """Encode raw bytes using module 7754's custom variable-width encoding."""
    result: list[str] = []
    total_bits = 8 * len(data)
    bit_pos = 0

    def _read_bits(pos: int, n_bits: int) -> int:
        byte_idx = pos // 8
        bit_off = pos - 8 * byte_idx
        # Read up to 2 bytes to cover the window
        val = data[byte_idx] if byte_idx < len(data) else 0
        if bit_off <= 2 or byte_idx >= len(data) - 1:
            return (val & (0x3F << bit_off)) >> bit_off
        next_byte = data[byte_idx + 1] if byte_idx + 1 < len(data) else 0
        return ((val & (0x3F << bit_off)) >> bit_off) | ((next_byte & (0x3F >> (8 - bit_off))) << (8 - bit_off))

    while bit_pos < total_bits:
        r = _read_bits(bit_pos, 6)
        if (r & _FIVEBIT_MASK) == _FIVEBIT_MASK:
            # 5-bit character: value r (30 or 31)
            result.append(_CHARSET[r & 0x1F])
            bit_pos += 5
        else:
            # 6-bit character
            result.append(_CHARSET[r])
            bit_pos += 6

    return "".join(result)


# ---------------------------------------------------------------------------
# Core decoder: PolyTrack2 save string -> list[Part]
# ---------------------------------------------------------------------------

def _parse_track_binary(data: bytes, offset: int) -> list[Part]:
    """Parse the canonical track binary starting at offset (the h() output)."""
    n = offset

    # environment and sun representation
    if len(data) - n < 2:
        raise ValueError("Track binary too short: missing env/sun")
    _env = data[n]; n += 1
    _sun = data[n]; n += 1

    # min coords (i32 LE)
    if len(data) - n < 12:
        raise ValueError("Track binary too short: missing min coords")
    min_x = struct.unpack_from("<i", data, n)[0]; n += 4
    min_y = struct.unpack_from("<i", data, n)[0]; n += 4
    min_z = struct.unpack_from("<i", data, n)[0]; n += 4

    # byte sizes
    if len(data) - n < 1:
        raise ValueError("Track binary too short: missing byte-sizes byte")
    byte_sizes = data[n]; n += 1
    x_bytes = byte_sizes & 3
    y_bytes = (byte_sizes >> 2) & 3
    z_bytes = (byte_sizes >> 4) & 3

    if not (1 <= x_bytes <= 4 and 1 <= y_bytes <= 4 and 1 <= z_bytes <= 4):
        raise ValueError(f"Invalid byte sizes: x={x_bytes}, y={y_bytes}, z={z_bytes}")

    parts: list[Part] = []

    while n < len(data):
        if len(data) - n < 5:
            raise ValueError(f"Truncated type group header at offset {n}")
        type_id = data[n]; n += 1
        count = struct.unpack_from("<i", data, n)[0]; n += 4

        part_size = x_bytes + y_bytes + z_bytes + 1 + 1
        if type_id in _BK:
            part_size += 2
        if type_id in _L1:
            part_size += 4

        for _ in range(count):
            if len(data) - n < x_bytes:
                raise ValueError("Truncated x coordinate")
            x = 0
            for b in range(x_bytes):
                x |= data[n + b] << (8 * b)
            x += min_x
            n += x_bytes

            if len(data) - n < y_bytes:
                raise ValueError("Truncated y coordinate")
            y = 0
            for b in range(y_bytes):
                y |= data[n + b] << (8 * b)
            y += min_y
            n += y_bytes

            if len(data) - n < z_bytes:
                raise ValueError("Truncated z coordinate")
            z = 0
            for b in range(z_bytes):
                z |= data[n + b] << (8 * b)
            z += min_z
            n += z_bytes

            if len(data) - n < 1:
                raise ValueError("Truncated flags byte")
            flags = data[n]; n += 1
            rotation = flags & 3
            rot_axis = (flags >> 2) & 7

            if len(data) - n < 1:
                raise ValueError("Truncated color byte")
            color = data[n]; n += 1

            checkpoint_order: int | None = None
            if type_id in _BK:
                if len(data) - n < 2:
                    raise ValueError("Truncated checkpoint_order")
                checkpoint_order = data[n] | data[n + 1] << 8
                n += 2

            start_order: int | None = None
            if type_id in _L1:
                if len(data) - n < 4:
                    raise ValueError("Truncated start_order")
                start_order = struct.unpack_from("<i", data, n)[0]
                n += 4

            parts.append(Part(
                type_id=type_id,
                x=x, y=y, z=z,
                rotation=rotation,
                rot_axis=rot_axis,
                color=color,
                checkpoint_order=checkpoint_order,
                start_order=start_order,
            ))

    return parts


def _decompress_save_string(save_string: str) -> tuple[list[Part], bytes]:
    """Internal: decompress and parse a PolyTrack2 save string.

    Returns
    -------
    (parts, track_binary)
        *parts* is the decoded part list.
        *track_binary* is the canonical h() output whose SHA256 is the trackId.
    """
    prefix = "PolyTrack2"
    save_string = save_string.strip()
    if not save_string.startswith(prefix):
        raise ValueError(f"Not a PolyTrack2 save string (prefix: {save_string[:12]!r})")

    payload_str = save_string[len(prefix):]

    # Outer layer: custom decode + zlib15 inflate
    outer_compressed = _m7754_decode(payload_str)
    try:
        inner_str_bytes = zlib.decompress(outer_compressed, wbits=15)
    except zlib.error as e:
        raise ValueError(f"Outer zlib decompress failed: {e}") from e

    # Inner layer: the inflated bytes are the inner custom-encoded string
    try:
        inner_str = inner_str_bytes.decode("ascii")
    except UnicodeDecodeError as e:
        raise ValueError(f"Inner layer is not ASCII: {e}") from e

    inner_decoded = _m7754_decode(inner_str)
    try:
        full_binary = zlib.decompress(inner_decoded, wbits=15)
    except zlib.error as e:
        # wbits=9 also works (pako deflate with windowBits=9)
        try:
            full_binary = zlib.decompress(inner_decoded, wbits=9)
        except zlib.error:
            raise ValueError(f"Inner zlib decompress failed: {e}") from e

    # Parse metadata header
    h = 0

    if h >= len(full_binary):
        raise ValueError("Missing name length")
    name_len = full_binary[h]; h += 1
    if h + name_len > len(full_binary):
        raise ValueError("Name truncated")
    h += name_len  # skip name (not needed for Part list)

    if h >= len(full_binary):
        raise ValueError("Missing author length")
    author_len = full_binary[h]; h += 1
    if author_len > 0:
        if h + author_len > len(full_binary):
            raise ValueError("Author truncated")
        h += author_len  # skip author

    if h >= len(full_binary):
        raise ValueError("Missing lastModified type")
    lm_type = full_binary[h]; h += 1
    if lm_type == 1:
        if h + 4 > len(full_binary):
            raise ValueError("lastModified timestamp truncated")
        h += 4  # skip timestamp
    elif lm_type != 0:
        raise ValueError(f"Unknown lastModified type: {lm_type}")

    track_bin = full_binary[h:]
    parts = _parse_track_binary(full_binary, h)
    return parts, track_bin


def decode_track(save_string: str) -> list[Part]:
    """Decode a PolyTrack2 track save string into a list of Part objects.

    Parameters
    ----------
    save_string : str
        The full content of a .track file (e.g. "PolyTrack24pdrZ...").
        Must start with "PolyTrack2".

    Returns
    -------
    list[Part]
        Parts in the order they appear in the binary (type groups sorted by
        type_id, parts within each group in their encoded order).

    Raises
    ------
    ValueError
        If the save string is not a valid PolyTrack2 track file.
    """
    parts, _ = _decompress_save_string(save_string)
    return parts


def decode_track_with_id(save_string: str) -> tuple[list[Part], str]:
    """Decode a PolyTrack2 save string and also return the SHA256 trackId.

    Parameters
    ----------
    save_string : str
        The full content of a .track file.  Must start with "PolyTrack2".

    Returns
    -------
    (parts, track_id_hex)
        *parts* is the list of Part objects.
        *track_id_hex* is the 64-char lowercase hex SHA256 digest of the
        canonical track binary (the game's ``getId()`` value).
    """
    parts, track_bin = _decompress_save_string(save_string)
    tid = hashlib.sha256(track_bin).hexdigest()
    return parts, tid


def track_data_bytes(parts: list[Part]) -> bytes:
    """Encode a list of Parts into the physics binary format.

    This is the format consumed by the simulation worker: 19 bytes per part.

      u8   type_id
      i32  x              (LE)
      i32  y              (LE)
      i32  z              (LE)
      u8   rotation
      u8   rot_axis
      i32  checkpoint_order   (LE; -1 if not a checkpoint type)

    Parameters
    ----------
    parts : list[Part]
        Parts to encode (any order).

    Returns
    -------
    bytes
        19 * len(parts) bytes.
    """
    out = bytearray(19 * len(parts))
    for i, p in enumerate(parts):
        off = 19 * i
        struct.pack_into("<BiiiBBi", out, off,
                         p.type_id,
                         p.x, p.y, p.z,
                         p.rotation,
                         p.rot_axis,
                         p.checkpoint_order if p.checkpoint_order is not None else -1)
    return bytes(out)


