"""Read-only MapFX detection in the Steam library of the configured CS2 executable."""

from __future__ import annotations

import hashlib
from functools import lru_cache
from pathlib import Path

from . import chroma_skybox_child as vpk

ITEM_ID = "3856473030"
PACK_ENTRY = "materials/map_visual_effects.vpk"
# Identity of the inner pack, independent of how Steam splits the outer VPK.
PACK_BYTES = 287_171_795
PACK_SHA256 = "5f1a93b60a4a1a024b8a08bf7ce8adc9cb3468209262beac08ebc028d4bf7aee"


def _workshop_folder(cs2_path: str) -> Path | None:
    exe = Path(cs2_path.strip().strip('"'))
    # Keep the configured library path even if the game folder is a junction.
    if not exe.is_absolute() or not exe.is_file():
        return None
    parts = [part.casefold() for part in exe.parts[-7:]]
    if parts[:2] != ["steamapps", "common"] or parts[3:] != ["game", "bin", "win64", "cs2.exe"]:
        return None
    return exe.parents[5] / "workshop" / "content" / "730" / ITEM_ID


def _identity(path: Path) -> tuple[int, int, int, int]:
    stat = path.stat()
    return stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns


@lru_cache(maxsize=4)
def _pack_digest(
    path: Path, identity: tuple[int, int, int, int], offset: int, length: int, preload: bytes
) -> str:
    """Cache only completed reads, never the status of a directory or a partial download."""
    digest = hashlib.sha256(preload)
    with path.open("rb") as stream:
        stream.seek(offset)
        while length:
            block = stream.read(min(length, 1024 * 1024))
            if not block:
                raise EOFError
            digest.update(block)
            length -= len(block)
    if _identity(path) != identity:
        raise EOFError
    return digest.hexdigest()


def mapfx_status(cs2_path: str) -> str:
    """Reports local file state only. No Steam login, subscription or game launch."""
    try:
        folder = _workshop_folder(cs2_path)
        if folder is None:
            return "invalid_path"
        index = folder / f"{ITEM_ID}_dir.vpk"
        if not index.exists():
            return "incomplete" if folder.is_dir() else "missing"

        before = _identity(index)
        # Bound index parsing, not the data section of a single-file package.
        if before[1] > 4 * 1024 * 1024:
            with index.open("rb") as stream:
                if vpk._read_header(stream, file_size=before[1]).tree_size > 4 * 1024 * 1024:
                    return "unrecognized"
        header, _, entries = vpk._open_package(index)
        entry = entries.get(PACK_ENTRY)
        if entry is None or entry.preload_size + entry.length != PACK_BYTES:
            return "unrecognized"
        if entry.archive_index == vpk._INLINE_ARCHIVE_INDEX:
            volume = index
            offset = header.data_start + entry.offset
        else:
            volume = folder / f"{ITEM_ID}_{entry.archive_index:03d}.vpk"
            offset = entry.offset
        identity = _identity(volume)
        if offset + entry.length > identity[1]:
            return "incomplete"
        digest = _pack_digest(volume, identity, offset, entry.length, entry.preload)
        if _identity(index) != before:
            return "incomplete"
        return "ready" if digest == PACK_SHA256 else "unrecognized"
    except (FileNotFoundError, EOFError, vpk.ChromaSkyboxChildError):
        return "incomplete"
    except OSError:
        return "error"
