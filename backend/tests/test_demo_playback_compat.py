from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from app import demo_playback_compat as compat


def _append_bits(bits: list[int], value: int, count: int) -> None:
    bits.extend((value >> index) & 1 for index in range(count))


def _append_ubitvar(bits: list[int], value: int) -> None:
    if value < 16:
        _append_bits(bits, value, 6)
    elif value < 256:
        _append_bits(bits, (value & 0x0F) | 0x10, 6)
        _append_bits(bits, value >> 4, 4)
    elif value < 4096:
        _append_bits(bits, (value & 0x0F) | 0x20, 6)
        _append_bits(bits, value >> 4, 8)
    else:
        _append_bits(bits, (value & 0x0F) | 0x30, 6)
        _append_bits(bits, value >> 4, 28)


def _bits_to_bytes(bits: list[int], *, residual: list[int] | None = None) -> bytes:
    all_bits = [*bits, *(residual or [])]
    out = bytearray((len(all_bits) + 7) // 8)
    for index, bit in enumerate(all_bits):
        if bit:
            out[index >> 3] |= 1 << (index & 7)
    return bytes(out)


def _packet_data(messages: list[tuple[int, bytes]], *, residual=None) -> bytes:
    bits: list[int] = []
    for message_type, payload in messages:
        _append_ubitvar(bits, message_type)
        for byte in compat._encode_varint(len(payload)):
            _append_bits(bits, byte, 8)
        for byte in payload:
            _append_bits(bits, byte, 8)
    return _bits_to_bytes(bits, residual=residual)


def _remove_decals_payload(target_entity: int) -> bytes:
    nested = b"\x08" + compat._encode_varint(target_entity)
    return b"\x08\x01\x12" + compat._encode_varint(len(nested)) + nested


def _win_panel_event_payload(event_tick: int, *, event_id: int = 216) -> bytes:
    return (
        b"\x10"
        + compat._encode_varint(event_id)
        + b"\x20"
        + compat._encode_varint(event_tick)
    )


def _packet_proto(packet_data: bytes) -> bytes:
    # Unknown fields around field 3 must remain byte-identical.
    return (
        b"\x08\x07"
        + b"\x1a"
        + compat._encode_varint(len(packet_data))
        + packet_data
        + b"\x2d\x11\x22\x33\x44"
    )


def _full_packet_proto(packet_proto: bytes) -> bytes:
    string_table = b"opaque-string-table"
    return (
        b"\x0a"
        + compat._encode_varint(len(string_table))
        + string_table
        + b"\x12"
        + compat._encode_varint(len(packet_proto))
        + packet_proto
        + b"\x18\x01"
    )


def _frame(command: int, tick: int, payload: bytes, *, compressed=False) -> bytes:
    raw_command = command | (64 if compressed else 0)
    stored = compat._snappy_compress(payload) if compressed else payload
    return (
        compat._encode_varint(raw_command)
        + compat._encode_varint(tick)
        + compat._encode_varint(len(stored))
        + stored
    )


def _demo(
    packet_payload: bytes,
    *,
    command: int = 7,
    compressed: bool = False,
    zero_offsets: bool = False,
) -> bytes:
    frames = [
        _frame(command, 42, packet_payload, compressed=compressed),
        _frame(0, 43, b"stop"),
        _frame(2, 44, b"file-info"),
        _frame(15, 45, b"spawn-groups"),
    ]
    positions: list[int] = []
    pos = 16
    for frame in frames:
        positions.append(pos)
        pos += len(frame)
    offset_a = 0 if zero_offsets else positions[2]
    offset_b = 0 if zero_offsets else positions[3]
    return (
        b"PBDEMS2\x00"
        + offset_a.to_bytes(4, "little")
        + offset_b.to_bytes(4, "little")
        + b"".join(frames)
    )


def _write(path: Path, data: bytes) -> Path:
    path.write_bytes(data)
    return path


def _read_varint_at(data: bytes, pos: int) -> tuple[int, int]:
    value, end, _raw = compat._read_varint_bytes(
        data, pos, max_bits=32, context="test"
    )
    return value, end


def _command_at(data: bytes, offset: int) -> int:
    value, _end = _read_varint_at(data, offset)
    return value & ~64


def _first_packet_proto(data: bytes) -> bytes:
    pos = 16
    raw_command, pos = _read_varint_at(data, pos)
    _tick, pos = _read_varint_at(data, pos)
    size, pos = _read_varint_at(data, pos)
    payload = data[pos : pos + size]
    return compat._snappy_decompress(payload) if raw_command & 64 else payload


def _first_packet_message_types(data: bytes) -> list[int]:
    packet_proto = _first_packet_proto(data)
    target = compat._parse_proto_fields(packet_proto, target_field_number=3)
    assert target is not None
    _key_end, value_start, value_end = target
    return [
        record.message_type
        for record in compat._parse_netmessages(packet_proto[value_start:value_end])
    ]


def test_reads_real_outer_frame_end_tick_without_decoding_payloads(tmp_path: Path):
    first = _frame(7, 42, _packet_proto(_packet_data([(76, b"first")])))
    last = _frame(7, 9_999, _packet_proto(_packet_data([(76, b"last")])))
    sentinel = _frame(0, compat._U32_MAX, b"stop")
    source = _write(
        tmp_path / "source.dem",
        b"PBDEMS2\x00" + (0).to_bytes(8, "little") + first + last + sentinel,
    )
    original = source.read_bytes()
    original_sha256 = hashlib.sha256(original).hexdigest()
    original_stat = compat._stat_fingerprint(source.stat())

    assert compat.read_demo_end_tick(source) == 9_999
    assert source.read_bytes() == original
    assert hashlib.sha256(source.read_bytes()).hexdigest() == original_sha256
    assert compat._stat_fingerprint(source.stat()) == original_stat


def _recovery_frames(messages: list[bytes]) -> bytes:
    frames: list[bytes] = []
    for handle, message in enumerate(messages, start=1):
        message_record = b"\x12" + compat._encode_varint(len(message)) + message
        handle_payload = b"\x08" + compat._encode_varint(handle) + b"\x10\x01"
        handle_record = (
            b"\x0a"
            + compat._encode_varint(len(handle_payload))
            + handle_payload
        )
        frames.append(_frame(18, compat._U32_MAX, message_record))
        frames.append(_frame(18, compat._U32_MAX, handle_record))
    return b"".join(frames)


def _unfinalized_demo(
    complete_frames: list[bytes],
    *,
    terminal_tick: int,
    missing_tail_bytes: int = 3,
    recovery_messages: list[bytes] | None = None,
) -> bytes:
    terminal = _frame(
        7,
        terminal_tick,
        _packet_proto(_packet_data([(76, b"partial-tail")])),
    )
    assert 0 < missing_tail_bytes < len(terminal)
    return (
        b"PBDEMS2\x00"
        + b"\x00" * 8
        + _frame(1, compat._U32_MAX, b"file-header")
        + _recovery_frames(recovery_messages or [b"spawn-group-one"])
        + b"".join(complete_frames)
        + terminal[:-missing_tail_bytes]
    )


def test_read_end_tick_tolerates_terminal_packet_without_modifying_file(
    tmp_path: Path,
):
    first = _frame(7, 42, _packet_proto(_packet_data([(76, b"complete")])))
    terminal = _frame(7, 43, _packet_proto(_packet_data([(76, b"partial-tail")])))
    source_bytes = b"PBDEMS2\x00" + (0).to_bytes(8, "little") + first + terminal[:-3]
    source = _write(tmp_path / "source.dem", source_bytes)
    original_sha256 = hashlib.sha256(source_bytes).hexdigest()
    original_stat = compat._stat_fingerprint(source.stat())

    assert compat.read_demo_end_tick(source) == 42
    assert source.read_bytes() == source_bytes
    assert hashlib.sha256(source.read_bytes()).hexdigest() == original_sha256
    assert compat._stat_fingerprint(source.stat()) == original_stat


def test_read_end_tick_rejects_incomplete_metadata_without_modifying_file(
    tmp_path: Path,
):
    first = _frame(7, 42, _packet_proto(_packet_data([(76, b"complete")])))
    terminal_metadata = _frame(2, 43, b"partial-file-info")
    source_bytes = (
        b"PBDEMS2\x00"
        + (0).to_bytes(8, "little")
        + first
        + terminal_metadata[:-3]
    )
    source = _write(tmp_path / "source.dem", source_bytes)
    original_stat = compat._stat_fingerprint(source.stat())

    with pytest.raises(
        compat.DemoPlaybackCompatibilityError,
        match="not a packet",
    ):
        compat.read_demo_end_tick(source)

    assert source.read_bytes() == source_bytes
    assert compat._stat_fingerprint(source.stat()) == original_stat


def test_opt_in_tail_repair_discards_only_incomplete_final_packet(tmp_path: Path):
    first = _frame(7, 42, _packet_proto(_packet_data([(76, b"complete")])))
    terminal = _frame(7, 43, _packet_proto(_packet_data([(76, b"partial-tail")])))
    retained = b"PBDEMS2\x00" + (0).to_bytes(8, "little") + first
    source = _write(tmp_path / "source.dem", retained + terminal[:-3])

    repair = compat.repair_truncated_packet_tail_in_place(source)

    assert repair is not None
    assert repair.frame_offset == len(retained)
    assert repair.tick == 43
    assert repair.missing_payload_bytes == 3
    assert repair.discarded_bytes == len(terminal) - 3
    assert source.read_bytes() == retained
    assert compat.read_demo_end_tick(source) == 42
    assert not list(tmp_path.glob(".source.dem.tail-*.tmp"))


def test_opt_in_tail_repair_keeps_clean_demo_byte_identical(tmp_path: Path):
    source = _write(
        tmp_path / "source.dem",
        _demo(_packet_proto(_packet_data([(76, b"complete")]))),
    )
    original = source.read_bytes()
    original_stat = compat._stat_fingerprint(source.stat())

    assert compat.repair_truncated_packet_tail_in_place(source) is None
    assert source.read_bytes() == original
    assert compat._stat_fingerprint(source.stat()) == original_stat


def test_opt_in_tail_repair_rejects_incomplete_metadata_frame(tmp_path: Path):
    first = _frame(7, 42, _packet_proto(_packet_data([(76, b"complete")])))
    terminal_metadata = _frame(2, 43, b"partial-file-info")
    source_bytes = (
        b"PBDEMS2\x00"
        + (0).to_bytes(8, "little")
        + first
        + terminal_metadata[:-3]
    )
    source = _write(tmp_path / "source.dem", source_bytes)

    with pytest.raises(
        compat.DemoPlaybackCompatibilityError,
        match="not a packet",
    ):
        compat.repair_truncated_packet_tail_in_place(source)

    assert source.read_bytes() == source_bytes
    assert not list(tmp_path.glob(".source.dem.tail-*.tmp"))


def test_persistent_repair_does_not_implicitly_discard_truncated_tail(tmp_path: Path):
    first = _frame(7, 42, _packet_proto(_packet_data([(76, b"complete")])))
    terminal = _frame(7, 43, _packet_proto(_packet_data([(76, b"partial-tail")])))
    source_bytes = b"PBDEMS2\x00" + (0).to_bytes(8, "little") + first + terminal[:-3]
    source = _write(tmp_path / "source.dem", source_bytes)

    with pytest.raises(
        compat.DemoPlaybackCompatibilityError,
        match="truncated outer frame payload",
    ):
        compat.repair_demo_in_place(source)

    assert source.read_bytes() == source_bytes


def test_unfinalized_demo_recovery_rebuilds_terminal_metadata_atomically(
    tmp_path: Path,
):
    complete = _frame(7, 42, _packet_proto(_packet_data([(76, b"complete")])))
    source_bytes = _unfinalized_demo(
        [complete],
        terminal_tick=43,
        recovery_messages=[b"spawn-one", b"spawn-two"],
    )
    source = _write(tmp_path / "source.dem", source_bytes)

    report = compat.repair_demo_in_place(
        source,
        allow_truncated_packet_tail=True,
    )

    assert report.outcome == "repaired"
    assert report.recovered_unfinalized_demo is True
    assert report.tolerated_truncated_packet_tail is False
    assert report.discarded_truncated_packet_bytes > 0
    assert source.read_bytes() != source_bytes
    assert compat.read_demo_end_tick(source) == 42

    recovered = source.read_bytes()
    file_info_offset = int.from_bytes(recovered[8:12], "little")
    spawn_groups_offset = int.from_bytes(recovered[12:16], "little")
    assert _command_at(recovered, file_info_offset) == 2
    assert _command_at(recovered, spawn_groups_offset) == 15

    first_command, pos = _read_varint_at(recovered, 16)
    first_tick, _pos = _read_varint_at(recovered, pos)
    assert first_command == 1
    assert first_tick == 0

    recovered_stat = compat._stat_fingerprint(source.stat())
    second_report = compat.repair_demo_in_place(
        source,
        allow_truncated_packet_tail=True,
    )
    assert second_report.outcome == "clean"
    assert second_report.recovered_unfinalized_demo is False
    assert source.read_bytes() == recovered
    assert compat._stat_fingerprint(source.stat()) == recovered_stat
    assert not list(tmp_path.glob(".source.dem.compat-*.tmp"))


def test_analysis_tolerance_rejects_truncated_metadata_without_modifying_source(
    tmp_path: Path,
):
    first = _frame(1, 0, b"file-header")
    terminal = _frame(2, 43, b"partial-file-info")
    source_bytes = b"PBDEMS2\x00" + (0).to_bytes(8, "little") + first + terminal[:-3]
    source = _write(tmp_path / "source.dem", source_bytes)

    with pytest.raises(
        compat.DemoPlaybackCompatibilityError,
        match="not a packet",
    ):
        compat.repair_demo_in_place(
            source,
            allow_truncated_packet_tail=True,
        )

    assert source.read_bytes() == source_bytes


def test_unfinalized_recovery_runs_138_and_win_panel_patches_before_finalization(
    tmp_path: Path,
):
    affected = _frame(
        7,
        42,
        _packet_proto(
            _packet_data(
                [
                    (138, _remove_decals_payload(300_000)),
                    (207, _win_panel_event_payload(42)),
                    (76, b"retained"),
                ]
            )
        ),
    )
    source_bytes = _unfinalized_demo(
        [affected],
        terminal_tick=43,
    )
    source = _write(tmp_path / "source.dem", source_bytes)

    report = compat.repair_demo_in_place(
        source,
        allow_truncated_packet_tail=True,
    )

    assert report.outcome == "repaired"
    assert report.recovered_unfinalized_demo is True
    assert report.removed_messages == 1
    assert report.removed_win_panel_events == 1
    assert report.remaining_selected_messages == 0
    assert report.remaining_win_panel_events == 0
    assert not list(tmp_path.glob(".source.dem.compat-*.tmp"))


def test_tail_without_recovery_records_is_not_eligible_and_stays_unchanged(
    tmp_path: Path,
):
    complete = _frame(7, 42, _packet_proto(_packet_data([(76, b"complete")])))
    terminal = _frame(7, 43, _packet_proto(_packet_data([(76, b"partial-tail")])))
    source_bytes = (
        b"PBDEMS2\x00"
        + b"\x00" * 8
        + _frame(1, compat._U32_MAX, b"file-header")
        + complete
        + terminal[:-3]
    )
    source = _write(tmp_path / "source.dem", source_bytes)

    with pytest.raises(
        compat.DemoPlaybackCompatibilityError,
        match="Recovery spawn-group records are missing",
    ):
        compat.repair_demo_in_place(source, allow_truncated_packet_tail=True)

    assert source.read_bytes() == source_bytes
    assert not list(tmp_path.glob(".source.dem.compat-*.tmp"))


@pytest.mark.parametrize("compressed", [False, True])
def test_repairs_unaligned_207_138_76_and_remaps_header(tmp_path: Path, compressed: bool):
    old = _packet_data(
        [
            (207, b"first-message"),
            (138, _remove_decals_payload(20_000_000)),  # 9-byte payload
            (76, b"real-next-message"),
        ],
        # Preserve a non-zero residual bit while keeping the parser's documented
        # total residual (explicit bit plus byte padding) at <= 8 bits.
        residual=[1],
    )
    source = _write(tmp_path / "source.dem", _demo(_packet_proto(old), compressed=compressed))
    destination = tmp_path / "playback.dem"
    original = source.read_bytes()

    report = compat.prepare_cs2_playback_demo(source, destination)

    assert report.outcome == "repaired"
    assert report.removed_messages == 1
    assert report.changed_frames == 1
    assert report.first_tick == report.last_tick == 42
    assert report.remaining_selected_messages == 0
    assert compat.scan_demo_legacy_type138(destination).selected_messages == 0

    repaired = destination.read_bytes()
    old_file_info = int.from_bytes(original[8:12], "little")
    old_spawn_groups = int.from_bytes(original[12:16], "little")
    new_file_info = int.from_bytes(repaired[8:12], "little")
    new_spawn_groups = int.from_bytes(repaired[12:16], "little")
    assert _command_at(original, old_file_info) == 2
    assert _command_at(original, old_spawn_groups) == 15
    assert _command_at(repaired, new_file_info) == 2
    assert _command_at(repaired, new_spawn_groups) == 15
    assert (new_file_info, new_spawn_groups) != (old_file_info, old_spawn_groups)

    # The packet wrapper's unknown prefix/suffix survive surgical field replacement.
    packet_proto = _first_packet_proto(repaired)
    assert packet_proto.startswith(b"\x08\x07\x1a")
    assert packet_proto.endswith(b"\x2d\x11\x22\x33\x44")


def test_removes_multiple_8_and_9_byte_payloads_from_one_packet(tmp_path: Path):
    payload8 = _remove_decals_payload(300_000)
    payload9 = _remove_decals_payload(20_000_000)
    assert len(payload8) == 8
    assert len(payload9) == 9
    packet_data = _packet_data(
        [(138, payload8), (207, b"keep"), (138, payload9), (76, b"also-keep")]
    )
    source = _write(tmp_path / "source.dem", _demo(_packet_proto(packet_data), compressed=True))

    report = compat.prepare_cs2_playback_demo(source, tmp_path / "playback.dem")

    assert report.removed_messages == 2
    assert report.changed_frames == 1
    assert report.max_per_frame == 2


def test_accepts_strict_schema_with_non_sample_payload_length(tmp_path: Path):
    payload = _remove_decals_payload(7)
    assert len(payload) == 6
    packet_data = _packet_data([(138, payload), (76, b"kept")])
    source = _write(tmp_path / "source.dem", _demo(_packet_proto(packet_data)))

    report = compat.prepare_cs2_playback_demo(source, tmp_path / "playback.dem")

    assert report.outcome == "repaired"
    assert report.removed_messages == 1


def test_playback_copy_removes_only_win_panel_event_at_parser_tick(tmp_path: Path):
    packet_data = _packet_data(
        [
            (207, _win_panel_event_payload(196_078)),
            (375, b"end-of-match-player-data"),
            (76, b"kept-packet-entity"),
        ]
    )
    source = _write(
        tmp_path / "source.dem",
        _demo(_packet_proto(packet_data), compressed=True),
    )
    original = source.read_bytes()
    destination = tmp_path / "playback.dem"

    report = compat.prepare_cs2_playback_demo(
        source,
        destination,
        win_panel_match_tick=42,
        drop_legacy_type138=False,
    )

    assert report.outcome == "repaired"
    assert report.removed_messages == 0
    assert report.removed_win_panel_events == 1
    assert report.first_tick == report.last_tick == 42
    assert report.remaining_win_panel_events == 0
    assert _first_packet_message_types(original) == [207, 375, 76]
    assert _first_packet_message_types(destination.read_bytes()) == [375, 76]
    assert source.read_bytes() == original


def test_playback_copy_keeps_win_panel_event_when_parser_tick_does_not_match(tmp_path: Path):
    packet_data = _packet_data(
        [(207, _win_panel_event_payload(196_078)), (76, b"kept")]
    )
    source_bytes = _demo(_packet_proto(packet_data), compressed=True)
    source = _write(tmp_path / "source.dem", source_bytes)
    destination = tmp_path / "playback.dem"

    report = compat.prepare_cs2_playback_demo(
        source,
        destination,
        win_panel_match_tick=43,
        drop_legacy_type138=False,
    )

    assert report.outcome == "clean"
    assert report.removed_win_panel_events == 0
    assert destination.read_bytes() == source_bytes


def test_playback_copy_accepts_unique_keyless_event_at_parser_tick_when_id_changes(
    tmp_path: Path,
):
    packet_data = _packet_data(
        [(207, _win_panel_event_payload(196_078, event_id=999)), (76, b"kept")]
    )
    source = _write(
        tmp_path / "source.dem",
        _demo(_packet_proto(packet_data), compressed=True),
    )
    destination = tmp_path / "playback.dem"

    report = compat.prepare_cs2_playback_demo(
        source,
        destination,
        win_panel_match_tick=42,
        drop_legacy_type138=False,
    )

    assert report.removed_win_panel_events == 1
    assert _first_packet_message_types(destination.read_bytes()) == [76]


def test_playback_copy_rejects_ambiguous_keyless_events_at_parser_tick(tmp_path: Path):
    packet_data = _packet_data(
        [
            (207, _win_panel_event_payload(196_078, event_id=998)),
            (207, _win_panel_event_payload(196_079, event_id=999)),
            (76, b"kept"),
        ]
    )
    source = _write(
        tmp_path / "source.dem",
        _demo(_packet_proto(packet_data), compressed=True),
    )
    destination = tmp_path / "playback.dem"

    with pytest.raises(
        compat.DemoPlaybackCompatibilityError,
        match="multiple keyless GameEvents",
    ):
        compat.prepare_cs2_playback_demo(
            source,
            destination,
            win_panel_match_tick=42,
            drop_legacy_type138=False,
        )

    assert not destination.exists()


def test_persistent_repair_removes_win_panel_event(tmp_path: Path):
    packet_data = _packet_data(
        [(207, _win_panel_event_payload(196_078)), (76, b"kept")]
    )
    source = _write(
        tmp_path / "source.dem",
        _demo(_packet_proto(packet_data), compressed=True),
    )
    original = source.read_bytes()

    report = compat.repair_demo_in_place(source)

    assert report.outcome == "repaired"
    assert report.removed_messages == 0
    assert report.removed_win_panel_events == 1
    assert report.remaining_win_panel_events == 0
    assert source.read_bytes() != original
    assert _first_packet_message_types(source.read_bytes()) == [76]


def test_persistent_repair_does_not_guess_unknown_keyless_gameevent(tmp_path: Path):
    packet_data = _packet_data(
        [(207, _win_panel_event_payload(196_078, event_id=999)), (76, b"kept")]
    )
    source = _write(
        tmp_path / "source.dem",
        _demo(_packet_proto(packet_data), compressed=True),
    )
    original = source.read_bytes()

    report = compat.repair_demo_in_place(source)

    assert report.outcome == "clean"
    assert report.removed_win_panel_events == 0
    assert source.read_bytes() == original


def test_win_panel_predicate_rejects_same_id_when_event_has_keys():
    payload = _win_panel_event_payload(196_078) + b"\x1a\x02\x08\x01"

    assert compat._is_win_panel_match_event(payload) is False


@pytest.mark.parametrize("command", [8, 13])
def test_repairs_signon_and_full_packet(tmp_path: Path, command: int):
    packet_data = _packet_data([(207, b"a"), (138, _remove_decals_payload(300_000))])
    packet = _packet_proto(packet_data)
    outer = _full_packet_proto(packet) if command == 13 else packet
    source = _write(tmp_path / "source.dem", _demo(outer, command=command, compressed=True))

    report = compat.prepare_cs2_playback_demo(source, tmp_path / "playback.dem")

    assert report.removed_messages == 1
    assert compat.scan_demo_legacy_type138(tmp_path / "playback.dem").selected_messages == 0


def test_clean_demo_is_byte_identical_and_second_pass_is_noop(tmp_path: Path):
    packet_data = _packet_data([(207, b"no legacy message"), (76, b"next")])
    source_bytes = _demo(_packet_proto(packet_data), compressed=True)
    source = _write(tmp_path / "source.dem", source_bytes)
    first = tmp_path / "first.dem"
    second = tmp_path / "second.dem"

    first_report = compat.prepare_cs2_playback_demo(source, first)
    second_report = compat.prepare_cs2_playback_demo(first, second)

    assert first_report.outcome == "clean"
    assert second_report.outcome == "clean"
    assert first.read_bytes() == source_bytes
    assert second.read_bytes() == source_bytes


def test_chroma_playback_clears_only_skybox_spawn_group_manifests(tmp_path: Path):
    world_name = b"maps/prefabs/de_ancient/de_ancient_skybox"
    world_group_name = b"skyboxWorldGroup0"
    spawn_group_load = (
        b"\x0a" + compat._encode_varint(len(world_name)) + world_name
        + b"\x42\x06retail"
        + b"\xa2\x01" + compat._encode_varint(len(world_group_name)) + world_group_name
    )
    spawn_group_packet = _packet_data([(8, spawn_group_load)])
    recovery_payload = (
        b"\x12"
        + compat._encode_varint(len(spawn_group_packet))
        + spawn_group_packet
    )
    terminal_payload = (
        b"\x1a"
        + compat._encode_varint(len(spawn_group_packet))
        + spawn_group_packet
    )
    frames = [
        _frame(7, 42, _packet_proto(_packet_data([(76, b"kept-packet")]))),
        _frame(18, compat._U32_MAX, recovery_payload),
        _frame(0, 43, b"stop"),
        _frame(2, 44, b"file-info"),
        _frame(15, 45, terminal_payload, compressed=True),
    ]
    positions: list[int] = []
    position = 16
    for frame in frames:
        positions.append(position)
        position += len(frame)
    source_bytes = (
        b"PBDEMS2\x00"
        + positions[3].to_bytes(4, "little")
        + positions[4].to_bytes(4, "little")
        + b"".join(frames)
    )
    source = _write(tmp_path / "source.dem", source_bytes)
    destination = tmp_path / "playback.dem"

    report = compat.prepare_cs2_playback_demo(
        source,
        destination,
        drop_legacy_type138=False,
        clear_chroma_skybox_spawn_group_manifest=True,
    )

    assert source.read_bytes() == source_bytes
    assert report.outcome == "repaired"
    assert report.rewritten_chroma_sky_references == 2
    assert report.remaining_chroma_sky_references == 0
    assert compat._count_terminal_chroma_spawn_group_manifests(destination) == (0, 2)
    assert _first_packet_message_types(destination.read_bytes()) == [76]


def test_chroma_spawn_group_manifest_clear_is_opt_in(tmp_path: Path):
    world_name = b"maps/prefabs/de_ancient/de_ancient_skybox"
    world_group_name = b"skyboxWorldGroup0"
    spawn_group_load = (
        b"\x0a" + compat._encode_varint(len(world_name)) + world_name
        + b"\x42\x06retail"
        + b"\xa2\x01" + compat._encode_varint(len(world_group_name)) + world_group_name
    )
    spawn_group_packet = _packet_data([(8, spawn_group_load)])
    source_bytes = _demo(
        _packet_proto(_packet_data([(76, b"kept")])),
        zero_offsets=True,
    ) + _frame(
        18,
        compat._U32_MAX,
        b"\x12" + compat._encode_varint(len(spawn_group_packet)) + spawn_group_packet,
    )
    source = _write(tmp_path / "source.dem", source_bytes)
    destination = tmp_path / "playback.dem"

    report = compat.prepare_cs2_playback_demo(
        source,
        destination,
        drop_legacy_type138=False,
    )

    assert report.outcome == "clean"
    assert destination.read_bytes() == source_bytes


def test_chroma_spawn_group_manifest_profile_replaces_both_terminal_forms(
    tmp_path: Path,
):
    world_name = b"maps/prefabs/de_ancient/de_ancient_skybox"
    world_group_name = b"skyboxWorldGroup0"
    spawn_group_load = (
        b"\x0a" + compat._encode_varint(len(world_name)) + world_name
        + b"\x42\x06retail"
        + b"\xa2\x01" + compat._encode_varint(len(world_group_name)) + world_group_name
    )
    spawn_group_packet = _packet_data([(8, spawn_group_load)])
    recovery_payload = (
        b"\x12"
        + compat._encode_varint(len(spawn_group_packet))
        + spawn_group_packet
    )
    terminal_payload = (
        b"\x1a"
        + compat._encode_varint(len(spawn_group_packet))
        + spawn_group_packet
    )
    source_bytes = b"PBDEMS2\x00" + b"\x00" * 8 + b"".join(
        [
            _frame(18, compat._U32_MAX, recovery_payload),
            _frame(15, 0, terminal_payload, compressed=True),
        ]
    )
    source = _write(tmp_path / "source.dem", source_bytes)
    destination = tmp_path / "playback.dem"
    manifests = {18: b"captured-recovery", 15: b"captured-terminal"}

    report = compat.prepare_cs2_playback_demo(
        source,
        destination,
        drop_legacy_type138=False,
        chroma_skybox_spawn_group_manifests=manifests,
        chroma_skybox_spawn_group_world_name=world_name.decode(),
    )

    assert report.rewritten_chroma_sky_references == 2
    assert report.remaining_chroma_sky_references == 0
    assert compat._count_terminal_chroma_spawn_group_manifest_matches(
        destination,
        expected_world_name=world_name,
        manifests_by_command=manifests,
    ) == (2, 0)


def test_chroma_manifest_profile_accepts_cache_sky_world_name(tmp_path: Path):
    world_name = b"maps/prefabs/de_cache/de_cache_sky"
    world_group_name = b"skyboxWorldGroup0"
    spawn_group_load = (
        b"\x0a" + compat._encode_varint(len(world_name)) + world_name
        + b"\x42\x06retail"
        + b"\xa2\x01" + compat._encode_varint(len(world_group_name)) + world_group_name
    )
    spawn_group_packet = _packet_data([(8, spawn_group_load)])
    terminal_payload = (
        b"\x1a"
        + compat._encode_varint(len(spawn_group_packet))
        + spawn_group_packet
    )
    source = _write(
        tmp_path / "source.dem",
        b"PBDEMS2\x00" + b"\x00" * 8 + _frame(15, 0, terminal_payload),
    )

    report = compat.prepare_cs2_playback_demo(
        source,
        tmp_path / "playback.dem",
        drop_legacy_type138=False,
        chroma_skybox_spawn_group_manifests={15: b"reference", 18: b"reference"},
        chroma_skybox_spawn_group_world_name=world_name.decode(),
    )

    assert report.rewritten_chroma_sky_references == 1


def test_detects_map_from_terminal_spawn_groups_without_header_metadata(
    tmp_path: Path,
):
    world_name = b"de_dust2"
    world_group_name = b"default"
    spawn_group_load = (
        b"\x0a" + compat._encode_varint(len(world_name)) + world_name
        + b"\xa2\x01" + compat._encode_varint(len(world_group_name)) + world_group_name
    )
    packet = _packet_data([(8, spawn_group_load)])
    terminal_payload = b"\x1a" + compat._encode_varint(len(packet)) + packet
    source = _write(
        tmp_path / "source.dem",
        b"PBDEMS2\x00" + b"\x00" * 8 + _frame(15, 0, terminal_payload),
    )

    assert compat.detect_demo_map_name_from_spawn_groups(source) == "de_dust2"


def test_chroma_spawn_group_manifest_redirect_is_bit_accurate(tmp_path: Path):
    world_name = b"maps/prefabs/de_ancient/de_ancient_skybox"
    world_group_name = b"skyboxWorldGroup0"
    retail = b"/sky_hr_aztec_02_v1"
    redirect = b"/cs2i_chroma_sky_v1"
    start_bit = 2
    manifest = bytearray((start_bit + len(retail) * 8 + 7) // 8 + 2)
    for index in range(len(retail) * 8):
        if (retail[index // 8] >> (index & 7)) & 1:
            destination_bit = start_bit + index
            manifest[destination_bit // 8] |= 1 << (destination_bit & 7)
    spawn_group_load = (
        b"\x0a" + compat._encode_varint(len(world_name)) + world_name
        + b"\x42" + compat._encode_varint(len(manifest)) + bytes(manifest)
        + b"\xa2\x01" + compat._encode_varint(len(world_group_name)) + world_group_name
    )
    spawn_group_packet = _packet_data([(8, spawn_group_load)])
    source = _write(
        tmp_path / "source.dem",
        b"PBDEMS2\x00"
        + b"\x00" * 8
        + _frame(
            18,
            compat._U32_MAX,
            b"\x12"
            + compat._encode_varint(len(spawn_group_packet))
            + spawn_group_packet,
        )
        + _frame(
            15,
            0,
            b"\x1a"
            + compat._encode_varint(len(spawn_group_packet))
            + spawn_group_packet,
            compressed=True,
        ),
    )
    destination = tmp_path / "playback.dem"

    report = compat.prepare_cs2_playback_demo(
        source,
        destination,
        drop_legacy_type138=False,
        chroma_skybox_spawn_group_world_name=world_name.decode(),
        chroma_skybox_spawn_group_reference_redirect=(retail, redirect),
    )

    assert report.rewritten_chroma_sky_references == 2
    assert report.remaining_chroma_sky_references == 0
    assert compat._count_terminal_chroma_spawn_group_reference_redirects(
        destination,
        expected_world_name=world_name,
        retail_reference=retail,
        redirect_reference=redirect,
    ) == (2, 0)


def test_repaired_demo_second_pass_is_clean_and_byte_identical(tmp_path: Path):
    packet_data = _packet_data([(138, _remove_decals_payload(300_000)), (76, b"next")])
    source = _write(tmp_path / "source.dem", _demo(_packet_proto(packet_data), compressed=True))
    repaired = tmp_path / "repaired.dem"
    second = tmp_path / "second.dem"

    assert compat.prepare_cs2_playback_demo(source, repaired).outcome == "repaired"
    assert compat.prepare_cs2_playback_demo(repaired, second).outcome == "clean"
    assert second.read_bytes() == repaired.read_bytes()


def test_zero_header_offsets_are_preserved(tmp_path: Path):
    packet_data = _packet_data([(138, _remove_decals_payload(300_000)), (76, b"next")])
    source = _write(
        tmp_path / "source.dem",
        _demo(_packet_proto(packet_data), compressed=True, zero_offsets=True),
    )
    destination = tmp_path / "playback.dem"

    compat.prepare_cs2_playback_demo(source, destination)

    assert destination.read_bytes()[8:16] == b"\x00" * 8


@pytest.mark.parametrize(
    "bad_payload",
    [
        b"\x08\x00\x12\x02\x08\x01",  # remove_decals is false
        b"\x08\x01\x12\x02\x08\x01\x18\x01",  # trailing unknown field
        b"\x12\x02\x08\x01\x08\x01",  # reordered fields
    ],
)
def test_unexpected_type138_payload_fails_closed_and_leaves_no_output(
    tmp_path: Path, bad_payload: bytes
):
    packet_data = _packet_data([(138, bad_payload), (76, b"next")])
    source = _write(tmp_path / "source.dem", _demo(_packet_proto(packet_data)))
    destination = tmp_path / "playback.dem"

    with pytest.raises(compat.DemoPlaybackCompatibilityError):
        compat.prepare_cs2_playback_demo(source, destination)

    assert not destination.exists()
    assert not list(tmp_path.glob(".playback.dem.*.tmp"))


def test_duplicate_packet_data_field_fails_closed(tmp_path: Path):
    packet_data = _packet_data([(76, b"clean")])
    field = b"\x1a" + compat._encode_varint(len(packet_data)) + packet_data
    source = _write(tmp_path / "source.dem", _demo(field + field))

    with pytest.raises(compat.DemoPlaybackCompatibilityError, match="repeated"):
        compat.prepare_cs2_playback_demo(source, tmp_path / "playback.dem")


def test_truncated_outer_frame_fails_closed(tmp_path: Path):
    source = _write(
        tmp_path / "source.dem",
        b"PBDEMS2\x00" + b"\x00" * 8 + compat._encode_varint(7) + b"\x01\x10abc",
    )
    destination = tmp_path / "playback.dem"

    with pytest.raises(compat.DemoPlaybackCompatibilityError, match="truncated"):
        compat.prepare_cs2_playback_demo(source, destination)
    assert not destination.exists()


def test_snappy_declared_size_limit_is_checked_before_decompression(tmp_path: Path):
    bomb = compat._encode_varint(compat._MAX_SNAPPY_DECOMPRESSED_SIZE + 1)
    frame = (
        compat._encode_varint(7 | 64)
        + compat._encode_varint(1)
        + compat._encode_varint(len(bomb))
        + bomb
    )
    source = _write(tmp_path / "source.dem", b"PBDEMS2\x00" + b"\x00" * 8 + frame)

    with pytest.raises(compat.DemoPlaybackCompatibilityError, match="size limit"):
        compat.prepare_cs2_playback_demo(source, tmp_path / "playback.dem")


def test_existing_destination_is_never_overwritten(tmp_path: Path):
    packet_data = _packet_data([(76, b"clean")])
    source = _write(tmp_path / "source.dem", _demo(_packet_proto(packet_data)))
    destination = _write(tmp_path / "playback.dem", b"keep-me")

    with pytest.raises(compat.DemoPlaybackCompatibilityError, match="already exists"):
        compat.prepare_cs2_playback_demo(source, destination)

    assert destination.read_bytes() == b"keep-me"


def test_header_offset_must_point_to_expected_command(tmp_path: Path):
    packet_data = _packet_data([(76, b"clean")])
    data = bytearray(_demo(_packet_proto(packet_data)))
    data[8:12] = (16).to_bytes(4, "little")  # command 7, not FileInfo command 2
    source = _write(tmp_path / "source.dem", bytes(data))

    with pytest.raises(compat.DemoPlaybackCompatibilityError, match="expected 2"):
        compat.prepare_cs2_playback_demo(source, tmp_path / "playback.dem")


def test_in_place_repair_atomically_replaces_affected_source(tmp_path: Path):
    packet_data = _packet_data(
        [
            (207, b"before"),
            (138, _remove_decals_payload(300_000)),
            (207, _win_panel_event_payload(196_078)),
            (76, b"after"),
        ]
    )
    source = _write(
        tmp_path / "source.dem",
        _demo(_packet_proto(packet_data), compressed=True),
    )
    original = source.read_bytes()
    original_mtime_ns = source.stat().st_mtime_ns

    report = compat.repair_demo_in_place(source)

    assert report.outcome == "repaired"
    assert report.removed_messages == 1
    assert report.removed_win_panel_events == 1
    assert report.remaining_win_panel_events == 0
    assert source.read_bytes() != original
    assert _first_packet_message_types(source.read_bytes()) == [207, 76]
    assert source.stat().st_mtime_ns >= original_mtime_ns + 1_000_000_000
    assert compat.scan_demo_legacy_type138(source).selected_messages == 0
    assert not list(tmp_path.glob(".source.dem.compat-*.tmp"))


def test_in_place_clean_demo_is_not_replaced(tmp_path: Path, monkeypatch):
    packet_data = _packet_data([(207, b"already-clean"), (76, b"next")])
    source = _write(
        tmp_path / "source.dem",
        _demo(_packet_proto(packet_data), compressed=True),
    )
    original = source.read_bytes()
    original_stat = compat._stat_fingerprint(source.stat())
    original_scan = compat._scan_stream
    scan_calls = 0

    def counted_scan(*args, **kwargs):
        nonlocal scan_calls
        scan_calls += 1
        return original_scan(*args, **kwargs)

    def unexpected_rewrite(*_args, **_kwargs):
        raise AssertionError("clean demo should not create a rewritten candidate")

    monkeypatch.setattr(compat, "_scan_stream", counted_scan)
    monkeypatch.setattr(compat, "_rewrite_stream", unexpected_rewrite)

    report = compat.repair_demo_in_place(
        source,
        allow_truncated_packet_tail=True,
    )

    assert report.outcome == "clean"
    assert scan_calls == 1
    assert source.read_bytes() == original
    assert compat._stat_fingerprint(source.stat()) == original_stat
    assert not list(tmp_path.glob(".source.dem.compat-*.tmp"))


def test_in_place_invalid_payload_keeps_original_and_removes_candidate(tmp_path: Path):
    packet_data = _packet_data([(138, b"\x08\x00\x12\x02\x08\x01")])
    source = _write(tmp_path / "source.dem", _demo(_packet_proto(packet_data)))
    original = source.read_bytes()

    with pytest.raises(compat.DemoPlaybackCompatibilityError):
        compat.repair_demo_in_place(source)

    assert source.read_bytes() == original
    assert not list(tmp_path.glob(".source.dem.compat-*.tmp"))


def test_in_place_replace_failure_keeps_original_and_removes_candidate(
    tmp_path: Path, monkeypatch
):
    packet_data = _packet_data([(138, _remove_decals_payload(300_000)), (76, b"next")])
    source = _write(
        tmp_path / "source.dem",
        _demo(_packet_proto(packet_data), compressed=True),
    )
    original = source.read_bytes()

    def fail_replace(_source, _destination):
        raise PermissionError("locked")

    monkeypatch.setattr(compat.os, "replace", fail_replace)
    with pytest.raises(compat.DemoPlaybackCompatibilityError, match="atomically replace"):
        compat.repair_demo_in_place(source)

    assert source.read_bytes() == original
    assert not list(tmp_path.glob(".source.dem.compat-*.tmp"))


def test_sparse_repair_audits_both_streams_and_copies_unchanged_ranges(tmp_path, monkeypatch):
    changed = _packet_proto(_packet_data([(138, _remove_decals_payload(300)), (76, b"keep")]))
    unchanged = _packet_proto(_packet_data([(8, b"not selected"), (300, b"untouched")]))
    # A non-minimal outer tick encoding must survive both copies and rewrites.
    prefix = _frame(7, 1, unchanged).replace(b"\x07\x01", b"\x07\x81\x00", 1)
    edit = _frame(7, 2, changed, compressed=True)
    middle = _frame(7, 3, unchanged)
    panel = _frame(8, 4, _packet_proto(_packet_data([(207, _win_panel_event_payload(4))])))
    suffix = _frame(0, 5, b"stop")
    info = _frame(2, 6, b"info")
    groups = _frame(15, 7, b"groups")
    packets = prefix + edit + middle + panel + suffix
    offset = 16 + len(packets)
    data = (b"PBDEMS2\x00" + offset.to_bytes(4, "little") + (offset + len(info)).to_bytes(4, "little")
            + packets + info + groups)
    source = _write(tmp_path / "source.dem", data)
    expected = tmp_path / "expected.dem"
    with source.open("rb") as reader, expected.open("w+b") as writer:
        compat._rewrite_stream(reader, writer, drop_win_panel_match=True)

    scans = []
    audit = compat._patch_outer_payload

    def count(command, payload, tick, *args, **kwargs):
        scans.append(tick)
        return audit(command, payload, tick, *args, **kwargs)

    monkeypatch.setattr(compat, "_patch_outer_payload", count)
    report = compat.repair_demo_in_place(source, allow_truncated_packet_tail=True)
    assert scans == [1, 2, 3, 4] * 2  # one source audit, one independent candidate audit
    assert report.changed_frames == 2
    assert (report.first_tick, report.last_tick) == (2, 4)
    assert source.read_bytes() == expected.read_bytes()


def test_dense_repair_streams_after_patch_budget_is_exhausted(tmp_path, monkeypatch):
    packet = _packet_proto(_packet_data([(138, _remove_decals_payload(81)), (76, b"x" * 200)]))
    data = _demo(packet, compressed=True)
    sparse = _write(tmp_path / "sparse.dem", data)
    dense = _write(tmp_path / "dense.dem", data)
    expected = compat.repair_demo_in_place(sparse)
    monkeypatch.setattr(compat, "_MAX_PATCH_BYTES", 1)
    assert compat.repair_demo_in_place(dense) == expected
    assert dense.read_bytes() == sparse.read_bytes()


def test_invalid_later_packet_discards_collected_patches(tmp_path):
    packet = _packet_proto(_packet_data([(138, _remove_decals_payload(81))]))
    # A non-target message must still be fully checked, even after an edit.
    truncated = _packet_data([(76, b"abcdefgh" * 10)])[:-1]
    data = _demo(packet) + _frame(7, 46, _packet_proto(truncated))
    source = _write(tmp_path / "invalid.dem", data)
    with pytest.raises(compat.DemoPlaybackCompatibilityError, match="extends past packet"):
        compat.repair_demo_in_place(source)
    assert source.read_bytes() == data
    assert not list(tmp_path.glob(".invalid.dem.compat-*.tmp"))


def test_packet_word_reader_preserves_all_widths_and_unaligned_larger_payloads():
    messages = [
        (15, b"a"), (16, b"b" * 127), (256, b"c" * 128), (4096, b"d" * 16383),
        (2**32 - 1, b"e" * 16384), (138, _remove_decals_payload(5)), (76, b"f" * 7),
    ]
    data = _packet_data(messages)
    rewritten, count = compat._strip_legacy_type138(data)
    assert count == 1
    assert rewritten == _packet_data([item for item in messages if item[0] != 138])


def test_oversized_game_event_ignored_but_longest_canonical_panel_removed():
    name = b"cs_win_panel_match"
    largest = b"\x0a" + bytes([len(name)]) + name + _win_panel_event_payload(2**64 - 1, event_id=2**64 - 1)
    other = largest + b"\x1a\x00"
    data = _packet_data([(207, other), (207, largest), (90, b"padding")])
    result = compat._strip_playback_messages(data, drop_legacy_type138=False, drop_win_panel_match=True)
    assert result == (_packet_data([(207, other), (90, b"padding")]), 0, 1)
