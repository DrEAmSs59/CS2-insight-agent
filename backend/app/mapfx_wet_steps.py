"""Optional wet contact sounds. The outer layer and the map must use one matching catalog."""
from __future__ import annotations

from collections.abc import Callable
from copy import deepcopy
from functools import partial
from hashlib import sha256
import json
from pathlib import Path

from .demo_voice_hud import read_inline_vpk, write_inline_vpk
from .mapfx_soaked import _blob
from .snow_assets import safe_path

# This pack can add a native surface-to-event script. Pin complete map recipes
# so an unrelated pack cannot place scripts or remap arbitrary sound events.
_RECIPES = {
    "de_ancient": "63015f929366338832ac75fa7ab659b8eed5c646d07a80a27bb1a4d224cc9fb3",
    "de_anubis": "f7fe6d433aed4fe28974b066d3240fef78ebedfd9af2b5f97de55484296adf90",
    "de_cache": "98b68aa369ec47572f84d05a1ada71918c92897e70846b423667656fbd680e9b",
    "de_dust2": "f292a099d2cb68b0f30a5c0734627d0a605b1519cae10f140d82fa915d10a54f",
    "de_inferno": "a4468fc9fbfafa8a613997052883d906297b5bb5d7ccd14e898ce0f7abbb2fe0",
    "de_mirage": "c2f33d671ab2920af40dec3fefb22823311dc20c8774e100d51c4e0539546baf",
    "de_nuke": "53f4f445bbfd8993ca614506b3e8cdfb9bb023f7b192e861b6b0c1b18cc0d3de",
}
_AUDIO = {"soundevents/game_sounds_footsteps.vsndevts_c", "surfaceproperties/surfaceproperties.vsurf_c"}
_ROUTE = "scripts/surfaceproperties_footsteps.txt"


def _book(root, scene, name):
    # Contact sounds follow the selected surface, even after the rain stops.
    if scene.ground not in ("wet", "soaked"):
        return None
    base = root / "scene_v2"
    folder = base / "wet_steps"
    if not folder.exists() and not folder.is_symlink():
        return None  # Existing packs have no optional contact layer.
    if name not in _RECIPES or folder.is_symlink() or folder.resolve().parent != base.resolve():
        raise ValueError("Unexpected MapFX wet footsteps folder")
    file = folder / (name + ".json")
    if not file.is_file() or file.is_symlink():
        raise ValueError("Incomplete MapFX wet footsteps")
    raw = file.read_bytes()
    if sha256(raw).hexdigest() != _RECIPES[name]:
        raise ValueError("MapFX wet footsteps recipe changed")
    book = json.loads(raw)
    mode = "wet" if name == "de_ancient" else scene.ground
    if (book["schema"] != 1 or book["name"] != name
            or book["parent"] != sha256((base / file.name).read_bytes()).hexdigest()
            or (mode == "soaked" and book["soaked"] != sha256((base / "soaked" / file.name).read_bytes()).hexdigest())):
        raise ValueError("Mismatched MapFX wet footsteps base")
    return folder, book, book["profiles"][mode]


def add_audio(root, scene, name, package):
    selected = _book(root, scene, name)
    if selected is None:
        return package
    folder, book, _ = selected
    entries = read_inline_vpk(package)
    expected = _AUDIO if name == "de_dust2" else _AUDIO | {_ROUTE}
    if set(book["audio"]) != expected or expected.intersection(k.casefold() for k in entries):
        raise ValueError("Conflicting MapFX footstep assets")
    for key, stamp in book["audio"].items():
        entries[key] = _blob(folder, stamp)
    return write_inline_vpk(entries)


def add_contacts(root, scene, name, payloads, manifest):
    selected = _book(root, scene, name)
    if selected is None:
        return manifest
    folder, book, profile = selected
    result = deepcopy(manifest)
    item = result["maps"][name]
    src = item["main_source"]
    output = profile["outputs"].get(src["expected_output_sha256"])
    rows = item["loose_outer_replacements"]
    row = profile["physics"]
    if (not output or src["source_package_sha256"] != book["source"]
            or row["entry_path"] != f"maps/{name}/world_physics.vmdl_c"
            or any(r["entry_path"] == row["entry_path"] for r in rows)):
        raise ValueError("Mismatched MapFX wet collision surfaces")
    relative = safe_path(row["payload_relative_path"] + ".delta")
    source = root / relative
    if source.is_symlink() or source.resolve().parent != folder.resolve():
        raise ValueError("Invalid wet contact path")
    patch = source.read_bytes()
    if (len(patch) != row["physics_delta"]["size"]
            or sha256(patch).hexdigest() != row["physics_delta"]["sha256"]):
        raise ValueError("Changed wet surface patch")
    if payloads != root:
        # The soaked parent has already staged a private temporary copy.
        target = payloads / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("xb") as f:
            f.write(patch)
    rows.append(row)
    src.update(output)
    if item["status"] == "validated":
        item["status"] = book["status"]
    return result


def wet_demo_patch(
    effect: object, cs2_path: str, demo: Path, map_name: str | None = None,
) -> Callable[[Path], int] | None:
    """Resolve official contacts before the session mounts the replacement map.

    A Demo already contains the original sound events. Return a patch for the
    session-owned playback copy only, with no open Workshop or game files.
    """
    from .mapfx_scene import parse_scene

    scene = parse_scene(effect)
    if scene is None or scene.ground not in ("wet", "soaked"):
        return None

    from .mapfx_assets import resource_root, resource_session
    from .pov_hud_manager import _detect_chroma_demo_map_name
    from .snow_demo_footsteps import apply_wet_demo_footsteps
    from .wet_demo_ground import load_wet_ground

    name = map_name or _detect_chroma_demo_map_name(demo)
    with resource_session():
        root = resource_root(cs2_path) / "weather_effects"
        csgo = Path(cs2_path).resolve().parents[2] / "csgo"
        ground = load_wet_ground(root, scene, name, csgo)
    if ground is None:
        return None
    return partial(apply_wet_demo_footsteps, map_name=name, ground=ground)
