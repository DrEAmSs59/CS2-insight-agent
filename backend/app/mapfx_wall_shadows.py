"""Optional night fixture projections and synchronized lights, after surface selection."""
from copy import deepcopy
from hashlib import sha256
import json
import zlib

from .mapfx_soaked import _blob


_RECIPE = "e886814542b3b7095f9791f6a9fcddef937ebaf50ffb7d6c0bc5aaf55c4aaaf7"
_ENTITY = "maps/de_dust2/entities/default_ents.vents_c"
_NODE = "maps/de_dust2/worldnodes/n0.vwnod_c"
_FOLDER = "scene_v2/dynamic/walls"
_CACHE_FOLDER = "scene_v2/dynamic/cache_flicker"
_CACHE_RECIPE = "182e0e73bde70b4046cc709b05bdf7f9148c15fd4c5ad436f1def32acdb477c2"


def add_fixture_shadows(root, scene, name, payloads, manifest):
    if name not in ("de_dust2", "de_cache") or scene.light != "night_storm" or not scene.dynamic_shadows:
        return manifest
    cache = name == "de_cache"
    layer, recipe = (_CACHE_FOLDER, _CACHE_RECIPE) if cache else (_FOLDER, _RECIPE)
    folder = root / layer
    if not folder.exists() and not folder.is_symlink():
        return manifest  # Keep older packs working without this optional layer.
    file = folder / (name + ".json")
    if (folder.is_symlink() or not folder.resolve().is_relative_to(root.resolve())
            or not file.is_file() or file.is_symlink()):
        raise ValueError("Incomplete MapFX wall shadow resources")
    raw = file.read_bytes()
    if sha256(raw).hexdigest() != recipe:
        raise ValueError("Changed MapFX wall shadow recipe")
    book = json.loads(raw)
    result = deepcopy(manifest)
    profile = result["maps"][name]
    source = profile["main_source"]
    output = book["outputs"].get(source["expected_output_sha256"])
    if (book["schema"] != 1 or book["name"] != name or source["source_package_sha256"] != book["source"]
            or not output or set(output) != {"expected_output_size", "expected_output_sha256"}):
        raise ValueError("Mismatched MapFX wall shadow base")
    rows = profile["loose_outer_replacements"]
    targets = {row["entry_path"]: row for row in rows}
    entity = "maps/de_cache/entities/default_ents.vents_c" if cache else _ENTITY
    if (len(targets) != len(rows) or entity not in targets
            or (not cache and (_NODE in targets) != (scene.ground != "dry"))):
        raise ValueError("Unexpected MapFX fixture layout")
    # Cache only changes existing entity connections. Dust II also needs
    # caster geometry and the dry profile has no WorldNode override yet.
    changes = [(entity, "main_entity_lump", book["entities"])]
    if not cache and scene.ground == "dry":
        original = book["original_node"]
        row = dict(entry_path=_NODE, kind="main_worldnode_scene_filter",
                   payload_sha256=original["original_sha256"], **original,
                   **{k: source[k] for k in ("source_package_relative_path", "source_package_size",
                                             "source_package_sha256")})
        rows.append(row)
        targets[_NODE] = row
    if not cache:
        changes.append((_NODE, "main_worldnode_scene_filter", book["nodes"]))
    for key, kind, bindings in changes:
        row = targets[key]
        stamp = bindings.get(row["payload_sha256"])
        if not stamp or row["kind"] != kind:
            raise ValueError("Mismatched MapFX fixture payload")
        data = _blob(folder, stamp)
        rel = f"{layer}/{stamp}.bin"
        if payloads != root:
            # Soaked and snow already use private per-session staging.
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
