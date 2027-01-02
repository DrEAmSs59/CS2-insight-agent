"""Wet Demo cues keep the recorded timing, emitter and original dry sample."""
import hashlib
import json
import os
from pathlib import Path

import pytest

from app import snow_demo_footsteps as steps
from test_demo_playback_compat import _demo, _full_packet_proto, _packet_data, _packet_proto
from test_snow_demo_footsteps import sound


GROUND = steps.SnowGround(steps.TRIANGLE.pack(-20, -20, 0, 30, -20, 5, -20, 30, 0))
CONTACT = (-10, -10, 1)


def demo(messages, command=7, compressed=False):
    packet = _packet_proto(_packet_data(messages))
    return _demo(_full_packet_proto(packet) if command == 13 else packet,
                 command=command, compressed=compressed)


@pytest.mark.parametrize("command", [7, 8, 13])
@pytest.mark.parametrize("compressed", [False, True])
def test_dust2_only_rewrites_steps_on_wet_floor(tmp_path, command, compressed):
    dry = ["T_Concrete", "CT_Sand", "CT_Tile", "T_Gravel"]
    wet = ["T_WetConcrete", "CT_Wet_Sand", "CT_WetTile", "T_WetMud"]
    untouched = [
        (1, b"other message"),
        (208, sound("T_Concrete.StepLeft", (-10, -10, 17))),  # other floor
        (208, sound("T_Sand.StepLeft", (24, 24, 1))),  # dry part of same cell
        (208, sound("CT_Tile.StepLeft", CONTACT, truncate=True)),
        (208, sound("T_Gravel.StepLeft", (float("nan"), 0, 0))),
        (208, sound("T_Concrete.StepLeft", CONTACT)[:7]),  # no position
        (208, sound("T_Concrete.StepLeft", CONTACT) * 2),  # ambiguous sound
        (208, sound("Land_Sand.StepLeft", CONTACT)),
        (208, sound("T_Water.StepLeft", CONTACT)),
        (208, sound("CT_WetMud.StepLeft", CONTACT)),
        (208, sound("T_Ladder.StepLeft", CONTACT)),
        (208, sound("T_Dirt.StepLeft", CONTACT)),
        (208, sound("Weapon_AK47.Single", CONTACT)),
    ]

    def render(cues):
        return demo([(208, sound(cue + ".StepLeft", CONTACT)) for cue in cues] + untouched,
                    command, compressed)

    path = tmp_path / "copy.dem"
    path.write_bytes(render(dry))
    assert steps.apply_wet_demo_footsteps(path, "de_dust2", GROUND) == 4
    assert path.read_bytes() == render(wet)
    before = steps.wire._stat_fingerprint(path.stat())
    assert steps.apply_wet_demo_footsteps(path, "de_dust2", GROUND) == 0
    assert steps.wire._stat_fingerprint(path.stat()) == before
    assert list(tmp_path.iterdir()) == [path]


@pytest.mark.parametrize("name,dry,unsupported", [
    ("de_ancient", "Mud", "Sand"),
    ("de_anubis", "Sand", "Gravel"),
    ("de_cache", "MetalBarrel", "WoodBox"),
    ("de_inferno", "WoodBox", "Dirt"),
    ("de_mirage", "Tile", "Grass"),
    ("de_nuke", "Gravel", "Tile"),
])
def test_private_aliases_are_team_and_map_specific(tmp_path, name, dry, unsupported):
    def render(prefix):
        materials = [f"T_{prefix}{dry}", f"CT_{prefix}{dry}", f"T_{unsupported}", f"Land_{dry}",
                     f"T_MFXWet_{dry}", "CT_WetConcrete", "T_Water"]
        return demo([(208, sound(m + ".StepLeft", CONTACT)) for m in materials])

    path = tmp_path / "copy.dem"
    path.write_bytes(render(""))
    assert steps.apply_wet_demo_footsteps(path, "de_unknown", GROUND) == 0
    assert steps.apply_wet_demo_footsteps(path, name, GROUND) == 2
    assert path.read_bytes() == render("MFXWet_")


def test_wet_copy_changed_during_rewrite_is_not_replaced(tmp_path, monkeypatch):
    path = tmp_path / "copy.dem"
    path.write_bytes(demo([(208, sound("CT_Sand.StepLeft", CONTACT))]))
    monkeypatch.setattr(steps.os, "fsync", lambda _: path.write_bytes(b"newer contents"))
    with pytest.raises(ValueError, match="Demo"):
        steps.apply_wet_demo_footsteps(path, "de_dust2", GROUND)
    assert path.read_bytes() == b"newer contents"
    assert list(tmp_path.iterdir()) == [path]


def test_cue_allowlists_match_pinned_workshop_sound_events():
    from app.mapfx_soaked import _blob
    from app.mapfx_wet_steps import _RECIPES
    from app.sound_resource_kv3 import read_resource

    root = os.getenv("MAPFX_SOAKED")
    if not root:
        pytest.skip("Set MAPFX_SOAKED to an extracted MapFX pack")
    folder = Path(root) / "weather_effects/scene_v2/wet_steps"
    if not folder.exists():
        pytest.skip("This pack predates wet footsteps")
    assert steps.WET_CUES.keys() == _RECIPES.keys()
    for name, digest in _RECIPES.items():
        raw = (folder / (name + ".json")).read_bytes()
        assert hashlib.sha256(raw).hexdigest() == digest
        audio = json.loads(raw)["audio"]
        events = read_resource(_blob(folder, audio["soundevents/game_sounds_footsteps.vsndevts_c"]))
        splash = "WetTile.Splash" if name == "de_dust2" else "MFXWet.Splash"
        expected = {}
        for wet, event in events.items():
            if not wet.startswith(("CT_", "T_")) or event.get("soundevent_01") != splash:
                continue
            team, material = wet.removesuffix(".StepLeft").split("_", 1)
            if name == "de_dust2":
                original = {"WetMud": "Gravel", "WetConcrete": "Concrete",
                            "WetTile": "Tile", "Wet_Sand": "Sand"}[material]
            else:
                assert material.startswith("MFXWet_")
                original = material.removeprefix("MFXWet_")
            dry = f"{team}_{original}.StepLeft"
            assert event["enable_child_events"] and event["set_child_position"]
            assert event["vsnd_files_track_01"] == events[dry]["vsnd_files_track_01"]
            expected[steps._sound_hash(dry)] = steps._sound_hash(wet)
        assert steps.WET_CUES[name] == expected


@pytest.mark.parametrize("value", ["default", "fx2.day.dry.000", "fx2.sand.dry.000", "fx2.snow.snow.010"])
def test_no_wet_patch_for_other_surfaces(value, tmp_path):
    from app.mapfx_wet_steps import wet_demo_patch
    assert wet_demo_patch(value, "", tmp_path / "not-read.dem") is None


@pytest.mark.parametrize("effect", ["fx2.day.soaked.000", "fx2.rain.wet.100", "fx2.night_storm.wet.201.dyn"])
def test_obs_prepares_contacts_before_mount_and_only_updates_copy(effect, tmp_path, monkeypatch):
    from app import mapfx_assets, wet_demo_ground, obs_director
    from app.mapfx_wet_steps import wet_demo_patch

    source, dest = tmp_path / "original.dem", tmp_path / "playback.dem"
    original = demo([(208, sound("CT_Concrete.StepLeft", CONTACT))])
    source.write_bytes(original)
    root = tmp_path / "installed"
    cs2 = tmp_path / "game/bin/win64/cs2.exe"
    monkeypatch.setattr(mapfx_assets, "resource_root", lambda path: root)
    monkeypatch.setattr(obs_director, "repair_recording_baseline", lambda copy: None)
    calls = []
    def load(folder, scene, name, csgo):
        calls.append((folder, scene.ground, name, csgo))
        return GROUND
    monkeypatch.setattr(wet_demo_ground, "load_wet_ground", load)
    patch = wet_demo_patch(effect, str(cs2), source, "de_dust2")
    assert calls == [(root / "weather_effects", effect.split(".")[2], "de_dust2", tmp_path / "game/csgo")]
    assert patch is not None
    obs_director._prepare_recording_playback_demo_copy(source, dest, wet_steps=patch)
    assert source.read_bytes() == original
    assert dest.read_bytes() == demo([(208, sound("CT_WetConcrete.StepLeft", CONTACT))])
    assert len(calls) == 1


def test_obs_wet_failure_removes_only_disposable_demo(monkeypatch, tmp_path):
    from app import obs_director
    source, dest = tmp_path / "original.dem", tmp_path / "playback.dem"
    source.write_bytes(b"untouched")
    monkeypatch.setattr(obs_director, "repair_recording_baseline", lambda copy: None)
    def fail(copy):
        assert copy == dest
        raise ValueError("invalid contact")
    with pytest.raises(ValueError, match="invalid contact"):
        obs_director._prepare_recording_playback_demo_copy(source, dest, wet_steps=fail)
    assert not dest.exists() and source.read_bytes() == b"untouched"
