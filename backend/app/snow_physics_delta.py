"""Lossless deltas against retail CS2 KV3-v5 physics. The pinned Zstd encoder
recreates the three accepted frames, including their original compression level.
"""
from __future__ import annotations

import io
import struct

import zstandard as zstd

MAGIC = b"SPHY\x01"
WET_MAGIC = b"WPHY\x01"  # Wet-walk VRF donors use Zstd level 3.
CHUNK = 128 * 1024
WINDOW = 4 * CHUNK
MAX_LANE = 160 * 1024 * 1024
U32 = struct.Struct("<I")
RECORD = struct.Struct("<II")


def _read(stream, size):
    data = stream.read(size)
    if len(data) != size:
        raise ValueError("Truncated snow physics delta")
    return data


def physics_parts(resource: bytes):
    """Yield the resource prefix, three decoded buffers and trailing blocks."""
    if len(resource) < 16:
        raise ValueError("Truncated physics resource")
    rel, count = struct.unpack_from("<II", resource, 8)
    directory = 8 + rel
    if directory + 12 * count > len(resource):
        raise ValueError("Invalid physics resource directory")
    locations = []
    for index in range(count):
        pos = directory + 12 * index
        kind, offset, length = struct.unpack_from("<4sII", resource, pos)
        if kind == b"PHYS":
            locations.append((pos + 4 + offset, length))
    if len(locations) != 1:
        raise ValueError("Expected one PHYS block")
    start, length = locations[0]
    end = start + length
    if length < 124 or end > len(resource) or resource[end-4:end] != b"\x00\xdd\xee\xff":
        raise ValueError("Invalid physics block bounds")
    if resource[start:start+4] != b"\x05\x33\x56\x4b" or U32.unpack_from(resource, start+20)[0] != 2:
        raise ValueError("Expected Zstd KV3-v5 physics")
    raw1, enc1, raw2, enc2 = struct.unpack_from("<4I", resource, start+72)
    raw3 = U32.unpack_from(resource, start+60)[0]
    pos = start + 120
    enc3 = end - 4 - pos - enc1 - enc2
    yield resource[:pos]
    for raw, encoded in ((raw1, enc1), (raw2, enc2), (raw3, enc3)):
        if not 0 < raw <= MAX_LANE or not 0 < encoded <= end-4-pos:
            raise ValueError("Invalid physics buffer size")
        frame = resource[pos:pos+encoded]
        declared = zstd.frame_content_size(frame)
        if declared not in (raw, -1):
            raise ValueError("Unexpected physics frame size")
        data = zstd.ZstdDecompressor().decompress(frame, max_output_size=raw, allow_extra_data=False)
        if len(data) != raw:
            raise ValueError("Incomplete physics buffer")
        yield data
        pos += encoded
    yield resource[end-4:]


def restore_physics(original: bytes, patch: bytes, expected_size: int) -> bytes:
    try:
        return _restore_physics(original, patch, expected_size)
    except zstd.ZstdError as exc:
        raise ValueError("Invalid Zstd data in snow physics resource") from exc


def _restore_physics(original: bytes, patch: bytes, expected_size: int) -> bytes:
    stream = io.BytesIO(patch)
    kind = _read(stream, len(MAGIC))
    if kind not in (MAGIC, WET_MAGIC):
        raise ValueError("Unsupported snow physics delta")
    output = io.BytesIO()
    encoder = zstd.ZstdCompressor(level=3 if kind == WET_MAGIC else 5)
    for index, source in enumerate(physics_parts(original)):
        target_size, = U32.unpack(_read(stream, U32.size))
        if target_size > MAX_LANE:
            raise ValueError("Oversized snow physics buffer")
        part = bytearray()
        for start in range(0, target_size, CHUNK):
            offset, size = RECORD.unpack(_read(stream, RECORD.size))
            if offset > len(source) or not 0 < size <= CHUNK + 1024:
                raise ValueError("Invalid snow physics delta window")
            frame = _read(stream, size)
            expected = min(CHUNK, target_size-start)
            if zstd.frame_content_size(frame) != expected:
                raise ValueError("Incorrect snow physics chunk size")
            window = source[offset:offset+WINDOW]
            dictionary = zstd.ZstdCompressionDict(window, dict_type=zstd.DICT_TYPE_RAWCONTENT)
            part.extend(zstd.ZstdDecompressor(dict_data=dictionary).decompress(frame, allow_extra_data=False))
        data = encoder.compress(part) if index in (1, 2, 3) else part
        if output.tell() + len(data) > expected_size:
            raise ValueError("Oversized restored physics resource")
        output.write(data)
    if stream.read(1) or output.tell() != expected_size:
        raise ValueError("Incorrect restored physics resource length")
    return output.getvalue()
