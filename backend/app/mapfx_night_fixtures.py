"""Restore visible authored lamp faces independently of dynamic shadow casting."""
from copy import deepcopy
from hashlib import sha256
import json
import zlib

from .mapfx_soaked import _blob


_FOLDER = "scene_v2/night_fixtures"
_RECIPES = {
    "de_nuke": "aeef39127b1b3b25761945a41adfc7be9b788897d9d727210e69c9467758f746",
    "de_dust2": "34f0ac93cc13a7efcd231b7f61e0e27842f728acaf623eb489faff6e48a05361",
    "de_inferno": "3b4850439aaa9d8039bb9fb8b41929437e20ddb238198be754820bea3184a98e",
    "de_mirage": "11dc35fcfc0c16d618fedf56a8ef2b57b6049006fc6c062f29389492ab8887a7",
}


def add_night_fixtures(root, scene, name, payloads, manifest):
    if scene.light != "night_storm" or name not in _RECIPES:
        return manifest
    if scene.ground != "dry" and not (name == "de_nuke" and scene.ground in ("wet", "soaked")):
        return manifest
    folder = root / _FOLDER
    if not folder.exists() and not folder.is_symlink():
        return manifest  # Older packs carry the wet night placements only.
    recipe = folder / (name + ".json")
    if (folder.is_symlink() or not folder.resolve().is_relative_to(root.resolve())
            or not recipe.is_file() or recipe.is_symlink()):
        raise ValueError("Incomplete MapFX night fixture layer")
    raw = recipe.read_bytes()
    if sha256(raw).hexdigest() != _RECIPES[name]:
        raise ValueError("Changed MapFX night fixture recipe")
    book = json.loads(raw)
    result = deepcopy(manifest)
    profile = result["maps"][name]
    source = profile["main_source"]
    output = book["outputs"].get(source["expected_output_sha256"])
    if (book["schema"] != 1 or book["name"] != name or book["source"] != source["source_package_sha256"]
            or not output or set(output) != {"expected_output_size", "expected_output_sha256"}):
        raise ValueError("Mismatched MapFX night fixture base")
    key = f"maps/{name}/worldnodes/n0.vwnod_c"
    rows = profile["loose_outer_replacements"]
    nodes = [r for r in rows if r["entry_path"] == key]
    # Dynamic Dust II already has a node with its three caster edits. Preserve
    # those, and Nuke's wet or soaked geometry, via separate pinned outputs.
    existing = scene.ground != "dry" or (name == "de_dust2" and scene.dynamic_shadows)
    if len(nodes) != int(existing):
        raise ValueError("Unexpected night fixture layout")
    if existing:
        row = nodes[0]
    else:
        row = dict(entry_path=key, kind="main_worldnode_scene_filter", **book["original"],
                   payload_sha256=book["original"]["original_sha256"],
                   **{k: source[k] for k in ("source_package_relative_path", "source_package_size",
                                             "source_package_sha256")})
        rows.append(row)
    stamp = book["nodes"].get(row["payload_sha256"])
    if not stamp or row["kind"] != "main_worldnode_scene_filter":
        raise ValueError("Unknown night fixture node")
    data = _blob(folder, stamp)
    rel = f"{_FOLDER}/{stamp}.bin"
    if payloads != root:
        target = payloads / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("xb") as stream:
            stream.write(data)
    row.update(status=book["status"], payload_relative_path=rel, payload_sha256=stamp,
               payload_size=len(data), payload_crc32=f"{zlib.crc32(data):08x}")
    source.update(output)
    if profile["status"] == "validated":
        profile["status"] = book["status"]
    return result
