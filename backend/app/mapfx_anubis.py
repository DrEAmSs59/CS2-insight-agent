"""Highlight control for the Anubis overcast, soaked-surface session layer."""
from __future__ import annotations

from hashlib import sha256
import struct


TRAIN_SHA256 = "7e1630dbf941fd5299d171960c20496228a498c9d43f22acc53a793505112236"
HIGHLIGHTS_SHA256 = "3698b7b3548263688d999f8899abb8d0249b1126ad02b99a1a0631cd117a053a"


def rain_highlights(train: bytes) -> bytes:
    """Edit six scalars of one verified, uncompressed KV3 v4 VPOST in memory.

    The source comes from the client's official VPK. A different game revision
    retains its stock Train grade until its layout and result are verified.
    """
    if sha256(train).hexdigest() != TRAIN_SHA256:
        return train

    out = bytearray(train)
    # The pinned resource has RED2 and DATA. Its 32^3 RGBA lookup table is a
    # separate binary blob after the KV3 scalar, string and type streams.
    data = 32 + struct.unpack_from("<I", train, 32)[0]
    doubles = data + 304
    types = data + 1574
    # Existing double slots in order of consumption by this specific VPOST.
    for slot, value in (
        (8, 1.25),   # m_flMinHighlightLum
        (9, 5.0),    # m_flMaxHighlightLum
        (10, .03375),  # m_flScreenBloomStrength
        (11, 3.5),   # m_flBloomThreshold
        (13, .165),    # m_flSkyboxBloomStrength
    ):
        struct.pack_into("<d", out, doubles + slot * 8, value)

    # m_flExposureBiasHighlights was encoded as DOUBLE_ZERO (17). Insert
    # a literal DOUBLE (5) just after m_flWhitePoint, leaving global and
    # shadow exposure at zero. Only the main byte counts grow, not the LUT.
    out[types + 13] = 5
    struct.pack_into("<I", out, data + 36, 42)  # number of 64-bit scalars
    for offset in (0, 36, data + 48, data + 52):  # resource, DATA, unpacked, stored
        struct.pack_into("<I", out, offset, struct.unpack_from("<I", train, offset)[0] + 8)
    insert = doubles + 7 * 8
    out[insert:insert] = struct.pack("<d", -.75)
    if sha256(out).hexdigest() != HIGHLIGHTS_SHA256:
        raise ValueError("Unexpected Anubis rain highlight profile")
    return bytes(out)
