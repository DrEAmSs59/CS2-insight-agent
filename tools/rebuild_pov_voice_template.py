"""Build the three redistributable Insight-only recipes without a CS2 install."""
from __future__ import annotations

import argparse
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.demo_voice_hud import VOICE_DATA_BEGIN, VOICE_DATA_END, VOICE_SCRIPT_PATH, write_inline_vpk
from app.pov_local import PROFILE, PROFILES, SCRIPT, STYLE, script_envelope, validate_recipe

INJECTION = ROOT / "pov/voice_hud_injection.js"


def replace_data_block(resource: bytes, script: bytes) -> bytes:
    """Used by the standalone development labs."""
    from app.panorama_resource import rewrite_panorama_data
    return rewrite_panorama_data(resource, lambda _: script)


def injection_source():
    # Keep the compiled Panorama DATA source deterministic on Windows even when
    # the working tree uses CRLF or a patch leaves mixed line endings.
    injection = INJECTION.read_bytes().replace(b"\r\n", b"\n")
    from app.pov_kill_awards import award_module
    injection = injection.replace(b"/*__CS2_INSIGHT_KILL_AWARDS_MODULE__*/", award_module(ROOT / "pov"))
    begin = injection.find(VOICE_DATA_BEGIN)
    end = injection.find(VOICE_DATA_END, begin + len(VOICE_DATA_BEGIN))
    if begin < 0 or end < 0:
        raise RuntimeError("human-readable injection contains no payload markers")
    payload_start = begin + len(VOICE_DATA_BEGIN)
    empty_payload = b"[[], [], [], []]"
    injection = b"".join(
        (
            injection[:payload_start],
            empty_payload,
            injection[end:],
        )
    )
    return injection


def recipes():
    pov = ROOT / "pov"
    audio = pov / "audio_compiled"
    common = {file.relative_to(audio).as_posix(): file.read_bytes()
              for file in sorted(audio.rglob("*")) if file.is_file()}
    common.update({key: (pov / Path(key).name).read_bytes() for key in (STYLE, SCRIPT)})
    script = script_envelope(injection_source())
    for filename, profile in PROFILES.items():
        entries = {**common, PROFILE: profile}
        if profile != b"static":
            entries[VOICE_SCRIPT_PATH] = script
        raw = write_inline_vpk(entries)
        validate_recipe(raw, profile)
        yield filename, raw


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", type=Path, help="Check exact staged recipes without writing")
    args = parser.parse_args()
    if args.check:
        for path in args.check.rglob("*"):
            if path.is_file() and (path.name.lower().startswith("gameinfo.gi.")
                    or path.name.lower() in {"hudalerts.xml", "hudalerts.vxml_c"}
                    or (path.suffix.lower() == ".vpk" and path not in [args.check / n for n in PROFILES])):
                raise ValueError(f"Unexpected bundled POV resource {path}")
    for name, raw in recipes():
        if args.check:
            if (args.check / name).read_bytes() != raw:
                raise ValueError(f"Stale or unsafe POV recipe {name}")
        else:
            (ROOT / "pov" / name).write_bytes(raw)
        print(name, len(raw))


if __name__ == "__main__":
    main()
