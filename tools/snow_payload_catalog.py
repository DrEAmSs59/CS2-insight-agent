"""Pack, verify, or extract the editable per-map snow archives.

Examples:
  python tools/snow_payload_catalog.py compact --csgo-dir <retail-csgo> --output-dir artifacts/snow-compact
  python tools/snow_payload_catalog.py verify
  python tools/snow_payload_catalog.py extract --output-dir artifacts/snow-edit
  python tools/snow_payload_catalog.py pack --root artifacts/snow-edit --output-dir artifacts/snow-packed

Outputs must be new directories. Review updated manifests and archives before
copying them back to pov/weather_effects/snow. Game files are never accessed.
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
from pathlib import Path
import shutil
import sys
import tarfile
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
from app.snow_assets import declared_payloads, payload_group, snow_payload_root


def pack(source: Path, destination: Path) -> dict:
    destination.mkdir(parents=True, exist_ok=False)
    main = json.loads((source / "manifest.json").read_bytes())
    visual_bytes = (source / "visuals.json").read_bytes()
    declared = declared_payloads(main, json.loads(visual_bytes))
    storage = {"format": "tar.xz", "groups": {}}
    (destination / "archives").mkdir()
    for group in sorted({payload_group(path) for path in declared}):
        # Demo playback can read the small contact mesh without scanning large models.
        mesh = f"{group}/demo_footsteps.gz"
        members = sorted((path for path in declared if payload_group(path) == group),
                         key=lambda path: (path != mesh, path))
        relative = f"archives/{group}.tar.xz"
        output = destination / relative
        with tarfile.open(output, "w:xz", preset=6, format=tarfile.USTAR_FORMAT) as archive:
            for path in members:
                source_file = source / path
                if source_file.is_symlink() or not source_file.resolve().is_relative_to(source.resolve()):
                    raise ValueError(f"Unsafe snow input: {path}")
                data = source_file.read_bytes()
                size, digest = declared[path]
                if len(data) != size or hashlib.sha256(data).hexdigest() != digest:
                    raise ValueError(f"Snow payload integrity mismatch: {path}")
                info = tarfile.TarInfo(path)
                info.size = len(data)
                info.mode = 0o644
                archive.addfile(info, io.BytesIO(data))
        storage["groups"][group] = dict(relative_path=relative, size=output.stat().st_size,
            sha256=hashlib.sha256(output.read_bytes()).hexdigest(), entry_count=len(members))
    main["payload_archives"] = storage
    (destination / "manifest.json").write_text(json.dumps(main, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (destination / "visuals.json").write_bytes(visual_bytes)
    with snow_payload_root(destination) as unpacked:
        for path, (size, digest) in declared.items():
            data = (unpacked / path).read_bytes()
            assert len(data) == size and hashlib.sha256(data).hexdigest() == digest, path
    return {"verified_payloads": len(declared), "archive_bytes": sum(r["size"] for r in storage["groups"].values())}


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=["pack", "verify", "extract", "compact"])
    parser.add_argument("--root", type=Path, default=ROOT / "pov/weather_effects/snow")
    parser.add_argument("--output-dir", type=Path)
    parser.add_argument("--csgo-dir", type=Path, help="Retail csgo directory for creating physics deltas")
    args = parser.parse_args()
    if args.command == "compact" and not args.csgo_dir:
        parser.error("compact requires --csgo-dir")
    if args.command != "verify" and args.output_dir is None:
        parser.error("--output-dir is required for pack/extract")
    with snow_payload_root(args.root) as source:
        if args.command == "compact":
            from snow_physics_delta import compact_physics
            with tempfile.TemporaryDirectory(prefix="insight-snow-edit-") as tmp:
                edit_root = Path(tmp) / "editable"
                shutil.copytree(source, edit_root)
                compact_physics(edit_root, args.csgo_dir)
                result = pack(edit_root, args.output_dir)
        elif args.command == "pack":
            result = pack(source, args.output_dir)
        else:
            manifest = json.loads((source / "manifest.json").read_bytes())
            visuals = json.loads((source / "visuals.json").read_bytes())
            declared = declared_payloads(manifest, visuals)
            for path, (size, digest) in declared.items():
                data = (source / path).read_bytes()
                if len(data) != size or hashlib.sha256(data).hexdigest() != digest:
                    raise ValueError(f"Snow payload integrity mismatch: {path}")
            if args.command == "extract":
                args.output_dir.mkdir(parents=True, exist_ok=False)
                for path in declared:
                    target = args.output_dir / path
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(source / path, target)
                manifest.pop("payload_archives", None)
                (args.output_dir / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
                shutil.copy2(source / "visuals.json", args.output_dir / "visuals.json")
            result = {"verified_payloads": len(declared), "command": args.command}
    print(json.dumps(result))


if __name__ == "__main__":
    main()
