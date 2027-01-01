"""One sand preset. Select the palette from the resolved map on each invocation."""
from hashlib import sha256
import json
import zlib

from .demo_voice_hud import read_inline_vpk, write_inline_vpk
from .map_postprocess_vpk import MAP_ENVIRONMENT_POSTPROCESS_PATHS
from .mapfx_scene import OFF_SHA256, LIGHTNING_PARTICLE, RAIN_PARTICLE
from .skybox_vpk import MAP_SKY_MATERIAL_PATHS

# Pin exact resource recipes. Scene confirmation is checked separately before mounting.
RECIPE = "bd6d4c606660bbd066f8c76704bf46db99b955028ef6755d32bc75a845919cb7"
FLOW_RECIPE = "821886957c744acf1195ba8b2f77881db067a318bfb4705528e90d9247727e91"
HAZE_RECIPE = "e299e45184c36a14089cab9732149dd22fcd9c128b88b1de19c1173ecd1463ea"
MAP_FOG_RECIPE = "7496f540f3e34582dc63b61cc1aa2f5a5dcef66cffa28097901bf2aad57e80a4"
AIR_RECIPE = "451d411e5453e9f08f289bdbc3e3b367d29c3075bc50d52433acc20e1cef0cf3"
SCATTER_RECIPE = "d4a1fe3daec42b8638d9eb47f6c3f287242b17a9f8b0ab440037e0a7c6f99c6c"
FINE_RECIPE = "e090040ac780c64949e9ef7792dcc5b177f29475fc6305f560167ce9be88f785"
THIN_RECIPE = "a1eb6747b335cf96a56c016a43629bf5e098fa32bbed328a50eb9f62de15e418"
WARMER_RECIPE = "6d40b39a66965e5d844e1f89b730e4d2fc474b4299b063010a0b5969cd47ae2e"
AMBER_RECIPE = "b8fd7f980b84f9aaaadb41deae643e001251695a15d162cdbc29daf463722729"
CLEAR_AMBER_RECIPE = "5a92428bae455690e9ae5ff9686d555d3378c694df05cc57af3dcf36f01a8069"
REGIONAL_RECIPE = "678adc1c53d2c7bdceb83b4b17843caf45e88d11d1f2223c91ef1e7b530b8eb9"
TERRACOTTA_RECIPE = "16125bc26bf4c2ac03fc097511bd50b111256776096a38221aef701c13551e9f"
CLOUD_RECIPE = "1de3fa348743de536b5b8a444c6e2a49591aaaa8fb76c80163edab271b22030e"
INFERNO_CLOUD_RECIPE = "7834289587c4835fa25c61bb2f41827d17570170895ede0fd34ebae15dee26d0"
HALF_CLOUD_RECIPE = "2eee941f3f09f2fd0bab7947fa0a133f394d84e68feeb0ed6b9803476b4c5e6a"
EXTENDED_CLOUD_RECIPE = "873d803acf74e4c0308cfb42ea942df97f170ab3c851d2cbfa6c6249457990e9"
MIST_RECIPE = "ef47dec99b0a99e816cd781ac19e8c371675fa41e8fe1b3055789396f8c74e58"
NUKE_FOG_RECIPE = "cb27769cae264563d97b8feb3a3db750bdded1c13c96deb26904224a64faacf1"
NUKE_GROUND_RECIPE = "3055558baa6e605ab4207a9acf3757741ff4c24d8e0b8c29f66a2eb41510c9e5"
CACHE_FOG_RECIPE = "80c9f192f3b0896183e88afd6b6466eb16ecf333093fdc4dc3fd0b5c28952ac3"
CACHE_TEAL_RECIPE = "829527937eab34bb074e86f3a635d364f0bc3405cdd726621584c534bb8d520b"
CACHE_SOFT_RECIPE = "1df6b35156fe2d81bcc2e722f205eb12cb5c2f7991fd2f1836bef8542c358e02"


def mist_recipes():
    return MIST_RECIPE, NUKE_FOG_RECIPE, NUKE_GROUND_RECIPE, CACHE_FOG_RECIPE, CACHE_TEAL_RECIPE, CACHE_SOFT_RECIPE


def cloud_recipes():
    return CLOUD_RECIPE, INFERNO_CLOUD_RECIPE, HALF_CLOUD_RECIPE, EXTENDED_CLOUD_RECIPE, *mist_recipes()


def fine_recipes():
    return (FINE_RECIPE, THIN_RECIPE, WARMER_RECIPE, AMBER_RECIPE, CLEAR_AMBER_RECIPE,
            REGIONAL_RECIPE, TERRACOTTA_RECIPE, *cloud_recipes())


def haze_recipes():
    return HAZE_RECIPE, MAP_FOG_RECIPE, AIR_RECIPE, SCATTER_RECIPE, *fine_recipes()


WARM = frozenset({"de_ancient", "de_anubis", "de_dust2", "de_inferno", "de_mirage"})
COOL = frozenset({"de_cache", "de_nuke"})
FOLDER = "scene_v2/sand"
FINE_POST = "dust2_fine.vpost_c"
DRIFT = "particles/insight_weather/sand_drift.vpcf_c"
GRAIN = "particles/insight_weather/sand_grain.vpcf_c"
TERRACOTTA_SKY = "inferno.vtex_c"
TERRACOTTA_POST = "inferno.vpost_c"
TERRACOTTA_FLOW = {DRIFT: "inferno_flow.vpcf_c", GRAIN: "inferno_grain.vpcf_c"}
TERRACOTTA_FILES = (TERRACOTTA_SKY, TERRACOTTA_POST, *TERRACOTTA_FLOW.values())
FLOW_LAYERS = {DRIFT: "dust2_flow.vpcf_c", GRAIN: "dust2_grain.vpcf_c"}
HAZE_TEXTURES = {
    "materials/insight_weather/sand/veil.vtex_c": "dust2_veil.vtex_c",
    "materials/insight_weather/sand/wisp.vtex_c": "dust2_wisp.vtex_c",
}
CLOUD_MAPS = frozenset({"de_dust2", "de_mirage", "de_inferno"})
CLOUD = "particles/insight_weather/sand_cloud.vpcf_c"
CLOUD_TEXTURE = "materials/insight_weather/sand/cloud.vtex_c"
NUKE_GROUND_TEXTURE = "nuke_ground.vtex_c"
CACHE_CLOUD = "cache_cloud.vpcf_c"
CACHE_RGB = (102, 178, 174)
CACHE_POST = "cache.vpost_c"
CACHE_FLOW = {DRIFT: "cache_flow.vpcf_c", GRAIN: "cache_grain.vpcf_c", CLOUD: CACHE_CLOUD}
CACHE_TEAL_FILES = (CACHE_POST, CACHE_FLOW[DRIFT], CACHE_FLOW[GRAIN])
CLOUD_FILES = ("cloud.vpcf_c", "inferno_cloud.vpcf_c", "cloud.vtex_c")
# Prior recipes use the base sky family even on maps without particles.
# Mist adds map-specific colors without changing the shared preset ID.
MIST_MAPS = {"de_ancient": "white", "de_nuke": "industrial", "de_cache": "industrial"}
MIST_RGB = {"white": (232, 236, 236), "industrial": (145, 167, 165)}
MIST_FLOW = {key: {DRIFT: f"{key}_flow.vpcf_c", GRAIN: f"{key}_grain.vpcf_c",
                   CLOUD: f"{key}_cloud.vpcf_c"} for key in MIST_RGB}
MIST_SKY = "ancient.vtex_c"
MIST_POST = "ancient.vpost_c"
MIST_FILES = (MIST_SKY, MIST_POST, *(k for flow in MIST_FLOW.values() for k in flow.values()))
SKY = "materials/skybox/sky_overcast_01_exr_da4019b1.vtex_c"
DISABLED = (LIGHTNING_PARTICLE, "particles/insight_weather/flakes_core.vpcf_c",
            "particles/insight_weather/flakes_edge.vpcf_c")


def cache_color(strength):
    """Scale the additional teal relative to the original industrial palette."""
    if strength not in (0., .75, 1.):
        raise ValueError("Unsupported Cache tint strength")
    return tuple(round(a + strength * (b - a)) for a, b in zip(MIST_RGB["industrial"], CACHE_RGB))


def members():
    yield "manifest.json"
    yield "sand_drift.vpcf_c"
    for style in ("sand", "industrial"):
        for ext in ("vmat_c", "vtex_c", "vpost_c"):
            yield f"{style}.{ext}"
    for name in sorted(WARM | COOL):
        yield f"{name}.vents_c"


def _read(root, key, stamp):
    file = root / key
    if (file.is_symlink() or not file.is_file() or file.stat().st_size > 10 * 1024**2
            or not file.resolve().is_relative_to(root.resolve())):
        raise ValueError("请更新 MapFX 扬沙资源 / Missing blowing sand resources")
    data = file.read_bytes()
    if sha256(data).hexdigest() not in (stamp if isinstance(stamp, tuple) else (stamp,)):
        raise ValueError("Mismatched MapFX sand layer")
    return data


def _recipe(root, name):
    if name not in WARM | COOL:
        raise ValueError(f"MapFX 扬沙不可用于此地图 / Blowing sand unavailable on {name}")
    recipes = (RECIPE, FLOW_RECIPE, *haze_recipes())
    recipe = _read(root, FOLDER + "/manifest.json", recipes)
    book = json.loads(recipe)
    record = book["maps"][name]
    mist = record.get("mist")
    if mist is not None:
        tint = MIST_RGB.get(mist, ())
        if name == "de_cache" and CACHE_POST in book["layers"]:
            tint = cache_color(.75 if sha256(recipe).hexdigest() == CACHE_SOFT_RECIPE else 1.)
        if (mist != MIST_MAPS.get(name) or record.get("amber") or record.get("terracotta")
                or not all(record.get(k) for k in ("regional", "ground_cloud", "dense_cloud", "flow",
                                                   "scatter", "fine", "haze", "distant", "airborne"))
                or record["fog"]["env_gradient_fog"]["fogcolor"] != list(tint)):
            raise ValueError("Mismatched MapFX mist profile")
    if (book["schema"] != 1 or book["base"] != "fx2.rain.dry.000"
            or record["style"] != ("industrial" if name in COOL else "sand")
            or bool(record["origins"]) != (name in WARM or mist is not None)):
        raise ValueError("Mismatched MapFX sand profile")
    return book, record


def compose_sand(root, name, base):
    book, record = _recipe(root, name)
    entries = read_inline_vpk(base) if base else {}
    style = record["style"]

    def layer(key):
        return _read(root, FOLDER + "/" + key, book["layers"][key])

    if RAIN_PARTICLE in entries or (FLOW_LAYERS.keys() | HAZE_TEXTURES.keys() | {CLOUD, CLOUD_TEXTURE}) & entries.keys():
        raise ValueError("Conflicting precipitation or duplicate sand layer")
    clay = record.get("terracotta", False)
    if clay and (name != "de_inferno" or not record.get("regional") or record.get("amber")):
        raise ValueError("Unexpected terracotta sand profile")
    mist = record.get("mist")
    active = name in WARM or mist is not None
    texture = TERRACOTTA_SKY if clay else MIST_SKY if mist == "white" else style + ".vtex_c"
    entries[SKY] = layer(texture)
    material = layer(style + ".vmat_c")
    for key in MAP_SKY_MATERIAL_PATHS[name]:
        entries[key] = material
    regional = record.get("regional", False)
    if regional and (name == "de_dust2" or bool(record.get("amber") or clay) != (name in WARM and not mist) or any(
            bool(record.get(k)) != active for k in ("flow", "haze", "scatter", "fine"))):
        raise ValueError("Invalid regional sand profile")
    wind_map = name == "de_dust2" or (regional and active)
    if record.get("fine") and (not wind_map or not record.get("scatter")):
        raise ValueError("Invalid fine sand map")
    post = TERRACOTTA_POST if clay else FINE_POST
    teal = name == "de_cache" and CACHE_POST in book["layers"]
    if teal:
        post = CACHE_POST
    elif mist:
        post = MIST_POST if mist == "white" else "industrial.vpost_c"
    entries[MAP_ENVIRONMENT_POSTPROCESS_PATHS[name]] = layer(post if record.get("fine") else style + ".vpost_c")
    if record.get("flow"):
        if not wind_map:
            raise ValueError("Unaudited MapFX sand lanes")
        flow = TERRACOTTA_FLOW if clay else FLOW_LAYERS
        if mist:
            flow = CACHE_FLOW if teal else MIST_FLOW[mist]
        entries.update((path, layer(flow[path])) for path in (DRIFT, GRAIN))
        if record.get("haze"):
            entries.update((path, layer(key)) for path, key in HAZE_TEXTURES.items())
    elif name in WARM:
        entries[DRIFT] = layer("sand_drift.vpcf_c")
    if record.get("ground_cloud"):
        if (name not in CLOUD_MAPS and name != "de_anubis" and not mist) or not (
                record.get("fine") and record.get("haze") and record.get("flow")):
            raise ValueError("Ground clouds require a surveyed map")
        cloud = "inferno_cloud.vpcf_c" if clay else "cloud.vpcf_c"
        if mist:
            cloud = MIST_FLOW[mist][CLOUD]
        if name == "de_cache" and CACHE_CLOUD in book["layers"]:
            cloud = CACHE_CLOUD
        yard = cloud == CACHE_CLOUD or (name == "de_nuke" and NUKE_GROUND_TEXTURE in book["layers"])
        entries[CLOUD] = layer(cloud)
        entries[CLOUD_TEXTURE] = layer(NUKE_GROUND_TEXTURE if yard else "cloud.vtex_c")
    # Existing dry overcast lump keeps the standard dormant weather hosts.
    off = _read(root, "scene_v2/off.vpcf_c", OFF_SHA256)
    entries.update(dict.fromkeys(DISABLED, off))
    return write_inline_vpk(entries)


def sand_profile(root, name):
    book, record = _recipe(root, name)
    parent = json.loads(_read(root, f"scene_v2/{name}.json", record["catalog"]))
    entity = parent["entities"]["rain-6"]
    if (parent["source"]["source_package_sha256"] != record["source"]
            or parent["ground"]["rain-dry"] or entity["kind"] != "main_entity_lump"
            or entity["entry_path"] != f"maps/{name}/entities/default_ents.vents_c"):
        raise ValueError("Incompatible sand parent")
    rel = f"{FOLDER}/{name}.vents_c"
    raw = _read(root, rel, record["entity"])
    status = book["status"]
    entity.update(status=status, payload_relative_path=rel, payload_sha256=record["entity"],
                  payload_size=len(raw), payload_crc32=f"{zlib.crc32(raw):08x}")
    main = dict(parent["source"], expected_output_sha256=record["main"], expected_output_size=record["size"])
    return {"schema_version": 2, "maps": {name: dict(status=status, main_source=main,
                                                      loose_outer_replacements=[entity])}}
