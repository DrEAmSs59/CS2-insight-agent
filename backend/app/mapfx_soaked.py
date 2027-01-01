"""Optional soaked surfaces. Keep existing wet profiles and the source map immutable."""
from contextlib import contextmanager
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory
import zlib

from . import chroma_skybox_child as vpk
from .demo_voice_hud import read_inline_vpk, write_inline_vpk
from .snow_assets import safe_path


def _check(condition, message="Invalid MapFX wet scene resources"):
    if not condition:
        raise ValueError(message)


def _hash(data):
    return sha256(data).hexdigest()


# Only the surveyed decorative plaster/paint models may share the former ground slots.
# Pin both sides of every replacement, independently of the catalog and patch hashes.
_MIRAGE_FINISHES = "d8f175a6931f028ab4db82ee737150afb0590c8b12820475a3ad698a7153e2a3"


def check_wall_finishes(name, models):
    finishes = {key: [spec["source"], spec["result"]] for key, spec in models.items()
                if "mesh_overlay" in key.casefold()}
    if finishes:
        stamp = _hash(json.dumps(finishes, sort_keys=True, separators=(",", ":")).encode())
        _check(name == "de_mirage" and stamp == _MIRAGE_FINISHES, "Unexpected wall overlay edits")


def _catalog(root, name):
    _check(name in {"de_anubis", "de_cache", "de_dust2", "de_inferno", "de_mirage", "de_nuke"})
    path = root / "scene_v2" / "soaked" / (name + ".json")
    _check(path.is_file() and not path.is_symlink() and path.resolve().is_relative_to(root.resolve()),
           "请更新 MapFX 全景湿润资源 / Update the MapFX wet scene resources")
    data = json.loads(path.read_bytes())
    _check(data["schema"] == 1 and data["name"] == name
           and data["status"] in {"validated", "candidate_requires_in_game_gate"}
           and data["parent"] == _hash((root / "scene_v2" / path.name).read_bytes())
           and data["models"] and data["omit"] and data["outputs"])
    return path.parent, data


def _blob(folder, stamp):
    _check(isinstance(stamp, str) and re.fullmatch("[0-9a-f]{64}", stamp))
    path = folder / (stamp + ".bin")
    _check(not path.is_symlink() and path.resolve().parent == folder.resolve())
    value = path.read_bytes()
    _check(_hash(value) == stamp, "Wet resource checksum mismatch")
    return value


def apply_visuals(root, name, rain, wet):
    folder, data = _catalog(root, name)
    entries = read_inline_vpk(wet)
    level = data["visual"][str(rain)]
    drops = {"particles/rain_fx/rain_single_128.vpcf_c", "particles/insight_weather/splash.vpcf_c",
             "materials/insight_weather/rain.vtex_c"}
    _check(level and drops.intersection(level) == (drops if rain else set()))
    for key, (old, stamp) in level.items():
        safe_path(key)
        if key in entries:
            _check((key == "particles/rain_fx/rain_single_128.vpcf_c"
                    or (key.startswith("materials/rain_rework/") and "/ground_" in key
                        and key.endswith(".vmat_c"))) and _hash(entries[key]) == old,
                   "Wet scene base changed")
        else:
            private = "materials/insight_weather/"
            _check(old is None and (
                key in drops or
                (key.startswith((private+"regions/", private+"film/", private+"dustscene/"))
                 and key.endswith((".vmat_c", ".vtex_c"))) or
                (key.startswith(f"models/insight_weather/{name}/wet/") and key.endswith(".vmdl_c"))))
        entries[key] = _blob(folder, stamp)
    _check(len(entries) == len({k.casefold() for k in entries}))
    return write_inline_vpk(entries)


def restore_model(original, patch, record):
    """Bound both compressed input and output, then check both model identities."""
    size = record["size"]
    _check(type(size) is int and 0 < size <= 64 * 1024**2 and len(patch) <= 64 * 1024**2
           and _hash(original) == record["source"] and _hash(patch) == record["patch"])
    decoder = zlib.decompressobj()
    try:
        raw = decoder.decompress(patch, size+1)
    except zlib.error as exc:
        raise ValueError("Corrupt wet model delta") from exc
    _check(len(raw) == size and decoder.eof and not decoder.unused_data)
    out = (int.from_bytes(original[:size], "little") ^ int.from_bytes(raw, "little")).to_bytes(size, "little")
    _check(_hash(out) == record["result"], "Wet model identity mismatch")
    return out


@contextmanager
def surface_profile(root, name, light, base, retail, *, inspect_only=False):
    """Apply a surface delta to the exact matching wet/frost/shadow combination."""
    folder, data = _catalog(root, name)
    result = deepcopy(base)
    profile = result["maps"][name]
    source = profile["main_source"]
    expected = data["outputs"][source["expected_output_sha256"]]
    _check(source["source_package_sha256"] == data["source"])
    if not inspect_only:
        _check(retail and retail.name == name+".vpk" and retail.stat().st_size == source["source_package_size"])
    status = data["status"]
    if profile["status"] != "validated":
        status = profile["status"]
    prefix = f"maps/{name}/worldnodes/"
    node = prefix+"n0.vwnod_c"
    before, after = data["nodes"]["night" if light == "night_storm" else "day"]
    rows = {r["entry_path"]: r for r in profile["loose_outer_replacements"]}
    _check(node in rows and rows[node]["payload_sha256"] == before)
    check_wall_finishes(name, data["models"])
    for key in data["omit"]:
        _check(key.startswith(prefix) and "_mesh_overlay" in key and key.endswith(".vmdl_c")
               and rows[key]["kind"] == "main_worldnode_static_model")
        del rows[key]
    # An omitted slot loses its legacy road proxy first. Rebuild any approved
    # paint finish there from the original map, never from that proxy.
    _check(not rows.keys() & data["models"].keys())
    _check(set(expected) == {"expected_output_sha256", "expected_output_size"})
    source.update(expected)
    if inspect_only:
        # Later layers key off the output identity and the WorldNode payload.
        # All generated models inherit this same status. Never stage or build here.
        rows[node].update(status=status, payload_sha256=after)
        profile.update(status=status, loose_outer_replacements=list(rows.values()))
        yield root, result
        return
    with TemporaryDirectory(prefix="mapfx-surface-") as tmp:
        stage = Path(tmp)

        def write(row, value):
            rel = f"scene_v2/soaked/{name}/" + Path(row["entry_path"]).name
            dest = stage / rel
            dest.parent.mkdir(exist_ok=True, parents=True)
            with dest.open("xb") as f:
                f.write(value)
            row.update(status=status, payload_relative_path=rel, payload_size=len(value),
                       payload_sha256=_hash(value), payload_crc32=f"{zlib.crc32(value):08x}")

        for key, row in rows.items():
            rel = safe_path(row["payload_relative_path"])
            src = root / rel
            _check(not src.is_symlink() and src.resolve().is_relative_to(root.resolve()))
            value = src.read_bytes()
            _check(_hash(value) == row["payload_sha256"])
            if key == node:
                write(row, _blob(folder, after))
            else:
                dst = stage / rel
                dst.parent.mkdir(exist_ok=True, parents=True)
                with dst.open("xb") as f:
                    f.write(value)
        header, _, entries = vpk._open_package(retail)
        with retail.open("rb") as f:
            for key, spec in data["models"].items():
                _check(key.startswith(prefix+"n0_lr0_") and key.endswith(".vmdl_c"))
                original = vpk._read_inline_entry(f, header, entries[key])
                value = restore_model(original, _blob(folder, spec["patch"]), spec)
                row = dict(entry_path=key, kind="main_worldnode_static_model", original_size=len(original),
                           original_sha256=spec["source"], original_crc32=f"{zlib.crc32(original):08x}",
                           source_package_sha256=data["source"], source_package_relative_path=f"maps/{name}.vpk",
                           source_package_size=source["source_package_size"])
                write(row, value)
                rows[key] = row
        profile.update(status=status, loose_outer_replacements=list(rows.values()))
        yield stage, result
