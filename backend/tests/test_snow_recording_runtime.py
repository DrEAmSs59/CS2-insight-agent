"""Exercise the real snow compose/build/install/restore flow in a temporary game."""
import hashlib
import json
from pathlib import Path
import zlib

import pytest

from app.demo_voice_hud import read_inline_vpk
from app.map_postprocess_vpk import MAP_ENVIRONMENT_POSTPROCESS_PATHS
from app.pov_hud_manager import PovHudError
from app.snow_vpk import SNOW_MAPS
from tools.snow_payload_catalog import pack
from test_chroma_main_map import _make_inline_vpk, _reference_patch_inline_vpk
from test_pov_chroma_runtime import _manager_fixture

def digest(data):return hashlib.sha256(data).hexdigest()

def add_map(pov_dir,csgo,name):
    root=pov_dir/'weather_effects/snow';root.mkdir(parents=True,exist_ok=True)
    entity=f'maps/{name}/entities/default_ents.vents_c'
    source=_make_inline_vpk({entity:(b'',b'original-entities'),f'maps/{name}/original.nav':(b'',b'original-nav')})
    game_map=csgo/'maps'/f'{name}.vpk';game_map.parent.mkdir(exist_ok=True);game_map.write_bytes(source)
    payload=b'winter-entities-with-snow-hosts-and-exposure'
    rel=f'{name}/default_ents.vents_c';(root/name).mkdir();(root/rel).write_bytes(payload)
    expected=_reference_patch_inline_vpk(game_map,{entity:payload})
    row=dict(kind='main_entity_lump',status='validated',source_package_relative_path=f'maps/{name}.vpk',
        source_package_size=len(source),source_package_sha256=digest(source),entry_path=entity,
        original_size=len(b'original-entities'),original_sha256=digest(b'original-entities'),
        original_crc32=f'{zlib.crc32(b"original-entities"):08x}',payload_relative_path=rel,
        payload_size=len(payload),payload_sha256=digest(payload),payload_crc32=f'{zlib.crc32(payload):08x}')
    path=root/'manifest.json';manifest=json.loads(path.read_text()) if path.exists() else {'schema_version':2,'maps':{}}
    manifest['maps'][name]=dict(status='validated',main_source=dict(source_package_relative_path=f'maps/{name}.vpk',
        source_package_size=len(source),source_package_sha256=digest(source),output_logical_path=f'maps/{name}.vpk',
        expected_output_size=len(expected),expected_output_sha256=digest(expected),expected_output_entry_count=2),
        loose_outer_replacements=[row],snow_ground={'patch_count':1})
    path.write_text(json.dumps(manifest))
    path=root/'visuals.json';visuals=json.loads(path.read_text()) if path.exists() else {'schema_version':1,'maps':{}}
    rows=[]
    for filename,target,data in [('flake.vpcf_c','particles/rain_fx/rain_single_128.vpcf_c',b'snowflakes'),
                                  ('winter.vpost_c',MAP_ENVIRONMENT_POSTPROCESS_PATHS[name],b'fixed-winter-grade')]:
        rel=f'{name}/{filename}';(root/rel).write_bytes(data)
        rows.append(dict(target=target,payload=rel,size=len(data),sha256=digest(data)))
    visuals['maps'][name]=rows;path.write_text(json.dumps(visuals))
    return game_map,source,expected

@pytest.mark.parametrize('name',sorted(SNOW_MAPS))
@pytest.mark.parametrize('compressed',[False,True],ids=['loose','compressed'])
def test_seven_map_snow_runtime_installs_exact_assets_and_restores(monkeypatch,tmp_path,name,compressed):
    manager,pov_dir,csgo,gameinfo=_manager_fixture(monkeypatch,tmp_path)
    game_map,original,expected=add_map(pov_dir,csgo,name);original_gi=gameinfo.read_bytes()
    if compressed:
        packed=tmp_path/'packed-snow'
        pack(pov_dir/'weather_effects/snow',packed)
        monkeypatch.setattr(manager,'get_weather_effect_assets_dir',lambda _:packed)
    manager.install(map_name=name,weather_effect_id='snow')
    assert game_map.read_bytes()==expected
    outer=read_inline_vpk((csgo/'pov.vpk').read_bytes())
    assert outer=={'particles/rain_fx/rain_single_128.vpcf_c':b'snowflakes',MAP_ENVIRONMENT_POSTPROCESS_PATHS[name]:b'fixed-winter-grade'}
    manifest=manager._read_manifest()
    assert manifest['weather_effect_id']=='snow'
    assert manifest['weather_main_map']['official_visual_resources_only'] is False
    assert manager.restore()['verified']
    assert game_map.read_bytes()==original and gameinfo.read_bytes()==original_gi
    assert not (csgo/'pov.vpk').exists() and not manager.status()['needs_restore']

def test_switching_snow_maps_restores_the_previous_map(monkeypatch,tmp_path):
    manager,pov_dir,csgo,_=_manager_fixture(monkeypatch,tmp_path)
    first,original_first,_=add_map(pov_dir,csgo,'de_mirage')
    second,original_second,expected_second=add_map(pov_dir,csgo,'de_dust2')
    manager.install(map_name='de_mirage',weather_effect_id='snow')
    manager.install(map_name='de_dust2',weather_effect_id='snow')
    assert first.read_bytes()==original_first and second.read_bytes()==expected_second
    assert manager.restore()['verified'] and second.read_bytes()==original_second

def test_corrupt_snow_grade_fails_before_installing(monkeypatch,tmp_path):
    manager,pov_dir,csgo,gameinfo=_manager_fixture(monkeypatch,tmp_path)
    game_map,original,_=add_map(pov_dir,csgo,'de_mirage');original_gi=gameinfo.read_bytes()
    (pov_dir/'weather_effects/snow/de_mirage/winter.vpost_c').write_bytes(b'bad')
    with pytest.raises(PovHudError,match='integrity'):
        manager.install(map_name='de_mirage',weather_effect_id='snow')
    assert game_map.read_bytes()==original and gameinfo.read_bytes()==original_gi
    assert not manager.status()['needs_restore']


def test_corrupt_snow_archive_fails_before_installing(monkeypatch,tmp_path):
    manager,pov_dir,csgo,gameinfo=_manager_fixture(monkeypatch,tmp_path)
    game_map,original,_=add_map(pov_dir,csgo,'de_cache');original_gi=gameinfo.read_bytes()
    packed=tmp_path/'packed-snow'
    pack(pov_dir/'weather_effects/snow',packed)
    (packed/'archives/de_cache.tar.xz').write_bytes(b'corrupt')
    monkeypatch.setattr(manager,'get_weather_effect_assets_dir',lambda _:packed)
    with pytest.raises(PovHudError,match='integrity'):
        manager.install(map_name='de_cache',weather_effect_id='snow')
    assert game_map.read_bytes()==original and gameinfo.read_bytes()==original_gi
    assert not manager.status()['needs_restore']
