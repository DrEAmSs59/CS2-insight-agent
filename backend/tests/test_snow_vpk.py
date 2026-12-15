import hashlib
import json
from pathlib import Path

import pytest

from app.demo_voice_hud import read_inline_vpk, write_inline_vpk
from app.snow_vpk import SnowVpkError, compose_snow_vpk
from app.map_postprocess_vpk import MAP_ENVIRONMENT_POSTPROCESS_PATHS


def assets(root: Path):
    (root / "flake.vpcf_c").write_bytes(b"snow")
    entry={"target":"particles/rain_fx/rain_single_128.vpcf_c","payload":"flake.vpcf_c","size":4,"sha256":hashlib.sha256(b"snow").hexdigest()}
    (root / "winter.vpost_c").write_bytes(b"winter-grade")
    environment={"target":MAP_ENVIRONMENT_POSTPROCESS_PATHS['de_mirage'],"payload":"winter.vpost_c",
                 "size":12,"sha256":hashlib.sha256(b"winter-grade").hexdigest()}
    manifest={"schema_version":1,"maps":{"de_mirage":[entry,environment]}}
    (root / "visuals.json").write_text(json.dumps(manifest))
    return manifest


def test_snow_composes_with_hud_without_mutating_base(tmp_path):
    assets(tmp_path)
    base=write_inline_vpk({"panorama/hud.txt":b"hud"})
    result=compose_snow_vpk(assets_dir=tmp_path,map_name="de_mirage",base_vpk_bytes=base)
    assert read_inline_vpk(result)=={"panorama/hud.txt":b"hud","particles/rain_fx/rain_single_128.vpcf_c":b"snow",
                                    MAP_ENVIRONMENT_POSTPROCESS_PATHS['de_mirage']:b"winter-grade"}
    assert read_inline_vpk(base)=={"panorama/hud.txt":b"hud"}


def test_snow_rejects_corrupt_payload_and_conflicting_override(tmp_path):
    assets(tmp_path)
    base=write_inline_vpk({"particles/rain_fx/rain_single_128.vpcf_c":b"rain"})
    with pytest.raises(SnowVpkError,match="conflicts"):
        compose_snow_vpk(assets_dir=tmp_path,map_name="de_mirage",base_vpk_bytes=base)
    (tmp_path/"flake.vpcf_c").write_bytes(b"oops")
    with pytest.raises(SnowVpkError,match="integrity"):
        compose_snow_vpk(assets_dir=tmp_path,map_name="de_mirage")


@pytest.mark.parametrize("path",["../flake.vpcf_c","C:/flake.vpcf_c","/flake.vpcf_c","a/../flake.vpcf_c","a\\flake.vpcf_c"])
def test_snow_rejects_escape_paths(tmp_path,path):
    manifest=assets(tmp_path)
    manifest["maps"]["de_mirage"][0]["payload"]=path
    (tmp_path/"visuals.json").write_text(json.dumps(manifest))
    with pytest.raises(SnowVpkError,match="unsafe"):
        compose_snow_vpk(assets_dir=tmp_path,map_name="de_mirage")


def test_snow_rejects_unbuilt_or_unsupported_map(tmp_path):
    assets(tmp_path)
    with pytest.raises(SnowVpkError,match="missing"):
        compose_snow_vpk(assets_dir=tmp_path,map_name="de_anubis")
    with pytest.raises(SnowVpkError,match="not supported"):
        compose_snow_vpk(assets_dir=tmp_path,map_name="de_train")


def test_snow_requires_the_matching_map_winter_grade(tmp_path):
    manifest=assets(tmp_path)
    manifest['maps']['de_mirage'].pop()
    (tmp_path/'visuals.json').write_text(json.dumps(manifest))
    with pytest.raises(SnowVpkError,match='missing snow environment'):
        compose_snow_vpk(assets_dir=tmp_path,map_name='de_mirage')
    manifest=assets(tmp_path)
    manifest['maps']['de_mirage'][-1]['target']=MAP_ENVIRONMENT_POSTPROCESS_PATHS['de_anubis']
    (tmp_path/'visuals.json').write_text(json.dumps(manifest))
    with pytest.raises(SnowVpkError,match='unsupported snow resource target'):
        compose_snow_vpk(assets_dir=tmp_path,map_name='de_mirage')
