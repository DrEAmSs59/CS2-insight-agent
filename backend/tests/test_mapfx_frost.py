"""Player frost follows snow cover or snowfall unless rain is enabled."""
import itertools
import json

import pytest

from app.mapfx_scene import Scene, scene_profile


def _catalog():
    def layer(label):
        return {
            "entities": {
                f"{light}-{mask}": {"payload_relative_path": f"scene_v2/{label}-{light}-{mask}.vents_c"}
                for light, mask in itertools.product(("day", "rain", "night_storm", "snow"), (6, 7, 14, 15))
            },
            "outputs": {
                f"{light}-{ground}-{flag}": {"label": f"{label}-{light}-{ground}-{flag}", "status": "validated"}
                for light, ground, flag in itertools.product(("day", "rain", "night_storm", "snow"),
                                                              ("dry", "wet", "snow"), (6, 7))
            },
        }

    return {
        "source": {},
        "ground": {f"{light}-{ground}": [] for light, ground in itertools.product(
            ("day", "rain", "night_storm", "snow"), ("dry", "wet", "snow"))},
        **layer("base"),
        "frost_variants": dict(schema_version=1, **layer("frost")),
    }


@pytest.mark.parametrize("new_pack", [False, True])
def test_frost_matrix_and_legacy_pack(tmp_path, new_pack):
    assets = tmp_path / "scene_v2"
    assets.mkdir()
    catalog = _catalog()
    if not new_pack:
        del catalog["frost_variants"]
    (assets / "de_dust2.json").write_text(json.dumps(catalog))
    for source in [catalog, catalog.get("frost_variants", {})]:
        for entity in source.get("entities", {}).values():
            (tmp_path / entity["payload_relative_path"]).touch()
    for light, ground, rain, snow, bolt in itertools.product(
        ("day", "rain", "night_storm", "snow"), ("dry", "wet", "snow"), range(3), range(3), range(3)
    ):
        scene = Scene(light, ground, rain, snow, bolt)
        override = (rain > 0) if light == "snow" else (not rain and (snow > 0 or ground == "snow"))
        active = new_pack and override
        label = "frost" if active else "base"
        host = 7 if rain else 6
        mask = host + (8 if ground == "snow" else 0)
        with scene_profile(tmp_path, scene, "de_dust2", winter_root=tmp_path) as (_, manifest):
            profile = manifest["maps"]["de_dust2"]
            assert profile["main_source"]["label"] == f"{label}-{light}-{ground}-{host}"
            entity, = profile["loose_outer_replacements"]
            assert entity["payload_relative_path"] == f"scene_v2/{label}-{light}-{mask}.vents_c"


def test_frost_candidate_status_and_broken_catalog(tmp_path):
    assets = tmp_path / "scene_v2"
    assets.mkdir()
    file = assets / "de_dust2.json"
    catalog = _catalog()
    scene = Scene("day", "dry", 0, 1, 0)
    variants = catalog["frost_variants"]
    variants["outputs"]["day-dry-6"]["status"] = "candidate_requires_in_game_gate"
    file.write_text(json.dumps(catalog))
    with scene_profile(tmp_path, scene, "de_dust2") as (_, manifest):
        assert manifest["maps"]["de_dust2"]["status"] == "candidate_requires_in_game_gate"
    del variants["entities"]["day-6"]
    file.write_text(json.dumps(catalog))
    with pytest.raises((KeyError, ValueError)):
        with scene_profile(tmp_path, scene, "de_dust2"):
            pytest.fail("Never combine a frost identity with the old entity")
    variants["schema_version"] = 99
    file.write_text(json.dumps(catalog))
    with pytest.raises(ValueError):
        with scene_profile(tmp_path, scene, "de_dust2"):
            pytest.fail("Unsupported frost schema")
