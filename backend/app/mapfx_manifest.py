"""Check the fixed CS2 Workshop item against the manifest issued to Steam or SteamCMD."""
from __future__ import annotations

import hashlib
import re
import struct
from pathlib import Path

ITEM_ID = "3856473030"


class IncompleteWorkshop(ValueError):
    """Files are missing or not yet at the sizes declared by Steam."""


def _varint(data: bytes, pos: int) -> tuple[int, int]:
    value = 0
    for shift in range(0, 70, 7):
        if pos == len(data):
            break
        byte = data[pos]
        pos += 1
        value |= (byte & 127) << shift
        if byte < 128:
            return value, pos
    raise ValueError("Invalid Steam manifest integer")


def _fields(data: bytes):
    """Read only Valve's unencrypted protobuf file mappings and metadata."""
    pos = 0
    while pos < len(data):
        tag, pos = _varint(data, pos)
        wire = tag & 7
        if wire == 0:
            value, pos = _varint(data, pos)
        else:
            if wire == 2:
                size, pos = _varint(data, pos)
            elif wire in (1, 5):
                size = 8 if wire == 1 else 4
            else:
                raise ValueError("Unexpected Steam manifest field")
            if pos + size > len(data):
                raise ValueError("Truncated Steam manifest field")
            value = data[pos:pos + size]
            pos += size
        yield tag >> 3, value


def _section(data: bytes, pos: int, magic: int) -> tuple[bytes, int]:
    if len(data) < pos + 8:
        raise ValueError("Missing Steam manifest section")
    kind, size = struct.unpack_from("<II", data, pos)
    end = pos + 8 + size
    if kind != magic or end > len(data):
        raise ValueError("Unexpected Steam manifest section")
    return data[pos + 8:end], end


def _file_list(data: bytes, version: str):
    payload, end = _section(data, 0, 0x71F617D0)
    metadata, _ = _section(data, end, 0x1F4812BE)
    meta = dict(_fields(metadata))
    if meta.get(1) != 730 or str(meta.get(2)) != version or meta.get(4):
        raise ValueError("Wrong Workshop depot or version")
    files = {}
    for field, body in _fields(payload):
        if field != 1 or not isinstance(body, bytes):
            raise ValueError("Invalid file mapping")
        row = dict(_fields(body))
        if not isinstance(row.get(1), bytes):
            raise ValueError("Invalid manifest filename")
        name = row[1].decode("ascii")
        if (name in files or not re.fullmatch(rf"(?:{ITEM_ID}_(?:dir|\d{{3}})\.vpk|publish_data\.txt)", name)
                or not isinstance(row[2], int) or not isinstance(row[5], bytes) or len(row[5]) != 20):
            raise ValueError("Unexpected Workshop file")
        files[name] = (row[2], row[5])
    if f"{ITEM_ID}_dir.vpk" not in files or sum(size for size, _ in files.values()) != meta.get(5):
        raise ValueError("Incomplete Workshop manifest")
    return files


def _installed_version(acf: str) -> str:
    # The desktop library can contain many items. A matching WorkshopItemDetails
    # (the latest known version) does not prove that version was installed.
    section = re.search(r'"WorkshopItemsInstalled"\s*\{', acf)
    if section:
        row = re.compile(r'\s*"(\d+)"\s*\{([^{}]*)\}')
        item = row.match(acf, section.end())
        while item:
            if item[1] == ITEM_ID:
                version = re.search(r'"manifest"\s*"([1-9]\d{0,19})"', item[2])
                if version:
                    return version[1]
                break
            item = row.match(acf, item.end())
    raise ValueError("Steam did not install this Workshop item")


def installed_manifest(client: Path, steam_root: Path | None) -> tuple[str, Path]:
    workshop = client / "steamapps/workshop"
    acf = workshop / "appworkshop_730.acf"
    if acf.stat().st_size > 8 * 1024**2:
        raise ValueError("Oversized Workshop library index")
    version = _installed_version(acf.read_text(encoding="utf-8"))
    relative = Path("depotcache") / f"730_{version}.manifest"
    manifest = (steam_root or client) / relative
    if steam_root and not manifest.is_file():
        manifest = client / relative
    if manifest.stat().st_size > 8 * 1024**2:
        raise ValueError("Oversized Steam manifest")
    return version, manifest


def verify_download(client: Path, expected: str | None, progress, *, steam_root: Path | None = None) -> tuple[Path, str]:
    version, manifest = installed_manifest(client, steam_root)
    if expected and expected != version:
        raise ValueError("Steam did not install the requested version")
    files = _file_list(manifest.read_bytes(), version)
    workshop = client / "steamapps/workshop"
    folder = workshop / "content/730" / ITEM_ID
    present = {p.name for p in folder.iterdir()}
    if present < files.keys():
        raise IncompleteWorkshop("Missing Workshop file")
    if present != files.keys():
        raise ValueError("Unexpected Workshop contents")
    total = sum(size for size, _ in files.values())
    if not total or total > 2 * 1024**3:
        raise ValueError("Invalid Workshop download size")
    for name, (size, _) in files.items():
        path = folder / name
        if not path.is_file() or path.is_symlink() or path.stat().st_size != size:
            raise IncompleteWorkshop("Incomplete Workshop file")
    done = 0
    for name, (_, expected_hash) in files.items():
        path = folder / name
        digest = hashlib.sha1()
        with path.open("rb") as stream:
            while chunk := stream.read(1024**2):
                digest.update(chunk)
                done += len(chunk)
                progress("verifying", int(100 * done / max(1, total)))
        if digest.digest() != expected_hash:
            raise ValueError("Workshop file checksum mismatch")
    return folder / f"{ITEM_ID}_dir.vpk", version
