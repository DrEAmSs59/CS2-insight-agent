from collections import Counter
from io import BytesIO
import struct

import pytest

from app import demo_playback_compat as wire
from app import snow_demo_footsteps as snow
from test_demo_playback_compat import _demo, _full_packet_proto, _packet_data, _packet_proto


def sound(name, xyz, *, truncate=False):
    params = struct.pack("<IBH4s", 123, 2, 4, b"test") + struct.pack("<IBH3f", 0x5a7cce4d, 10, 12, *xyz)
    if truncate:
        params = params[:-2]
    return b"\x18\x07\x15" + struct.pack("<I", snow._sound_hash(name)) + b"\x2a" + bytes([len(params)]) + params


@pytest.mark.parametrize("command", [7, 8, 13])
@pytest.mark.parametrize("compressed", [False, True])
def test_replaces_only_ground_contact_preserving_other_messages_and_footer(command, compressed):
    ground = snow.SnowGround(snow.TRIANGLE.pack(-20, -20, 0, 30, -20, 5, -20, 30, 0))
    on_slope = (-10, -10, 1)
    originals = [
        (1, b"unrelated"),
        (208, sound("T_Sand.StepLeft", on_slope)),
        (208, sound("CT_Concrete.StepLeft", on_slope)),
        (208, sound("Land_Gravel.StepLeft", on_slope)),
        (208, sound("T_Sand.StepLeft", (-10, -10, 17))),  # another floor
        (208, sound("T_Sand.StepLeft", (24, 24, 1))),  # same cell, outside triangle
        (208, sound("CT_Water.StepLeft", on_slope)),
        (208, sound("T_Ladder.StepLeft", on_slope)),
        (208, sound("T_Sand.StepLeft", on_slope, truncate=True)),
        (208, sound("Weapon_AK47.Single", on_slope)),
    ]
    expected = originals.copy()
    for i, family in enumerate(("T", "CT", "Land"), 1):
        expected[i] = 208, sound(f"{family}_Snow.StepLeft", on_slope)

    def demo(messages):
        proto = _packet_proto(_packet_data(messages, residual=[1, 0, 1]))
        if command == 13:
            proto = _full_packet_proto(proto)
        return _demo(proto, command=command, compressed=compressed)

    counts = Counter()
    for source, replacements in [(demo(originals), 3), (demo(expected), 0)]:
        writer = BytesIO()
        counts.clear()
        wire._rewrite_stream(
            BytesIO(source), writer, drop_legacy_type138=False,
            transform_packet_data=lambda packet: snow._patch_packet(packet, ground, counts),
        )
        assert writer.getvalue() == demo(expected)
        assert sum(counts.values()) == replacements
