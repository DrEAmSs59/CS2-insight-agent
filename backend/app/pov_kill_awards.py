"""Mount current CS2 weapon awards in the session HUD, including verified older templates."""
import json
from pathlib import Path

from .panorama_resource import bind_shared_hud_script

BEGIN = b"/*__CS2_INSIGHT_KILL_AWARDS_BEGIN__*/"
END = b"/*__CS2_INSIGHT_KILL_AWARDS_END__*/"
EMPTY_RULES = b'/*__CS2_INSIGHT_WEAPON_RULES__*/{"defaultAward":null,"weapons":{}}'


def weapon_awards(data):
    def award(name):
        visited = set()
        while name in data and name not in visited:
            visited.add(name)
            row = data[name]
            if "m_nKillAward" in row:
                amount = row["m_nKillAward"]
                if type(amount) is int and amount >= 0:
                    return amount
                break
            name = row.get("_base")
        raise ValueError(f"Invalid CS2 weapon kill award for {name}")

    weapons = {name.removeprefix("weapon_"): award(name) for name in data
               if name.startswith("weapon_") and name != "weapon_base"}
    return {"defaultAward": award("weapon_base"), "weapons": weapons}


def read_weapon_awards(directory, header, entries):
    from .chroma_skybox_child import read_installed_entry
    from .sound_resource_kv3 import read_resource
    return weapon_awards(read_resource(read_installed_entry(directory, header, entries["scripts/weapons.vdata_c"])))


def award_script(assets_dir, rules=None):
    script = (Path(assets_dir) / "kill_awards.js").read_bytes().replace(b"\r\n", b"\n")
    if script.count(EMPTY_RULES) != 1:
        raise ValueError("Invalid shared kill award resource slot")
    if rules is not None:
        script = script.replace(EMPTY_RULES, json.dumps(rules, separators=(",", ":")).encode("ascii"))
    return script


def award_module(assets_dir):
    return BEGIN + b"\n" + award_script(assets_dir) + b"\n" + END


def bind_pov_presentation(data, assets, rules):
    data = bind_shared_hud_script(data, BEGIN, END, award_script(assets, rules))
    if b"/* INSIGHT_RADAR_CARRIER_HEADING_V2 */" not in data:
        carrier = (assets / "radar_carrier.js").read_bytes().replace(b"\r\n", b"\n")
        data = bind_shared_hud_script(data, b"/*__CS2_INSIGHT_RADAR_CARRIER_BEGIN__*/",
                                     b"/*__CS2_INSIGHT_RADAR_CARRIER_END__*/", carrier)
    return data
