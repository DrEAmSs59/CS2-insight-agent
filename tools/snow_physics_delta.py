"""Author dictionary-compressed snow physics patches against the exact retail map."""
from collections import Counter
import hashlib
import io
import json
from pathlib import Path

import zstandard as zstd

from app import chroma_skybox_child as vpk
from app.snow_assets import safe_path
from app.snow_physics_delta import CHUNK, MAGIC, RECORD, U32, WINDOW, physics_parts, restore_physics


def _window(source, anchors, chunk, start):
    # Vote on source alignment from small samples across the target chunk.
    # Vertices and hulls move between versions, but unchanged geometry stays aligned.
    votes = Counter()
    for block in range(0, len(chunk), 4096):
        for pos in range(block, min(block+256, len(chunk)-15), 4):
            hit = anchors.get(chunk[pos:pos+16])
            if hit is not None:
                votes[hit-pos] += 1
    match = votes.most_common(1)[0][0] if votes else start
    return max(0, min(match-CHUNK, len(source)-WINDOW))


def create_delta(original, accepted):
    output = io.BytesIO()
    output.write(MAGIC)
    for source, target in zip(physics_parts(original), physics_parts(accepted), strict=True):
        anchors = {source[i:i+16]: i for i in range(0, len(source)-15, 256)}
        output.write(U32.pack(len(target)))
        for start in range(0, len(target), CHUNK):
            chunk = target[start:start+CHUNK]
            off = _window(source, anchors, chunk, start)
            dictionary = zstd.ZstdCompressionDict(source[off:off+WINDOW], dict_type=zstd.DICT_TYPE_RAWCONTENT)
            frame = zstd.ZstdCompressor(level=7, dict_data=dictionary).compress(chunk)
            output.write(RECORD.pack(off, len(frame)))
            output.write(frame)
    patch = output.getvalue()
    if restore_physics(original, patch, len(accepted)) != accepted:
        raise ValueError("Physics delta failed byte-for-byte verification")
    return patch


def compact_physics(source: Path, csgo: Path):
    """Replace full physics members in a disposable loose catalog."""
    manifest = json.loads((source/"manifest.json").read_bytes())
    for name, profile in manifest["maps"].items():
        if not name.startswith("de_") or "/" in safe_path(name):
            raise ValueError(f"Invalid snow map name: {name}")
        for variant in (profile, *profile.get("source_variants", [])):
            for row in variant["loose_outer_replacements"]:
                if row["kind"] != "main_world_physics_surfaces" or "physics_delta" in row:
                    continue
                retail = csgo / "maps" / (name+".vpk")
                hdr, _, entries = vpk._open_package(retail)
                entry = entries[row["entry_path"]]
                if entry.archive_index != vpk._INLINE_ARCHIVE_INDEX or entry.preload_size:
                    raise ValueError(f"Non-inline retail physics: {name}")
                with retail.open("rb") as f:
                    if hashlib.file_digest(f, "sha256").hexdigest() != row["source_package_sha256"]:
                        raise ValueError(f"Retail map mismatch: {name}")
                    f.seek(hdr.data_start+entry.offset)
                    base = f.read(entry.length)
                member = source / safe_path(row["payload_relative_path"])
                if not member.resolve().is_relative_to(source.resolve()):
                    raise ValueError(f"Physics path escapes catalog: {name}")
                target = member.read_bytes()
                if (hashlib.sha256(base).hexdigest() != row["original_sha256"]
                        or hashlib.sha256(target).hexdigest() != row["payload_sha256"]):
                    raise ValueError(f"Physics resource mismatch: {name}")
                patch = create_delta(base, target)
                destination = Path(str(member) + ".delta")
                if destination.exists() and destination.read_bytes() != patch:
                    raise ValueError(f"Conflicting physics deltas for {destination}")
                destination.write_bytes(patch)
                row["physics_delta"] = {"format": "kv3-zstd-v1", "size": len(patch),
                                        "sha256": hashlib.sha256(patch).hexdigest()}
                print(f"{name}: {len(target):,} -> {len(patch):,} bytes", flush=True)
    (source/"manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2)+"\n", encoding="utf-8")
