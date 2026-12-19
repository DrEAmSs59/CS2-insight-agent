import hashlib
import io
import json
from pathlib import Path
import tarfile

import pytest

from app.snow_assets import SnowAssetError, declared_payloads, snow_payload_root
from tools.snow_payload_catalog import pack


def fixture_archive(tmp_path):
    source = tmp_path / 'loose'
    source.mkdir()
    main = {'schema_version': 2, 'maps': {}}
    visual = {'schema_version': 1, 'maps': {}}
    for name in ['de_cache', 'de_mirage']:
        payload = f'{name}/host.vmdl_c'
        data = name.encode() * 100
        (source / name).mkdir()
        (source / payload).write_bytes(data)
        main['maps'][name] = {'loose_outer_replacements': [{
            'payload_relative_path': payload, 'payload_size': len(data),
            'payload_sha256': hashlib.sha256(data).hexdigest()}]}
        visual['maps'][name] = [{'payload': 'materials/snow.vmat_c', 'size': 4,
            'sha256': hashlib.sha256(b'snow').hexdigest()}]
    (source / 'materials').mkdir()
    (source / 'materials/snow.vmat_c').write_bytes(b'snow')
    (source / 'manifest.json').write_text(json.dumps(main))
    (source / 'visuals.json').write_text(json.dumps(visual))
    output = tmp_path / 'packed'
    pack(source, output)
    return source, output


def rewrite_archive(root, members):
    archive = root / 'archives/de_cache.tar.xz'
    with tarfile.open(archive, 'w:xz') as tar:
        for name, data, kind in members:
            info = tarfile.TarInfo(name)
            info.type = kind
            info.size = len(data)
            if kind == tarfile.SYMTYPE:
                info.linkname = '../../outside'
            tar.addfile(info, io.BytesIO(data))
    manifest = json.loads((root / 'manifest.json').read_bytes())
    spec = manifest['payload_archives']['groups']['de_cache']
    spec['size'] = archive.stat().st_size
    spec['sha256'] = hashlib.sha256(archive.read_bytes()).hexdigest()
    (root / 'manifest.json').write_text(json.dumps(manifest))


def test_map_selection_preserves_bytes_and_cleans_up_on_failure(tmp_path):
    source, packed = fixture_archive(tmp_path)
    with pytest.raises(RuntimeError, match='consumer failed'):
        with snow_payload_root(packed, 'de_cache') as unpacked:
            assert (unpacked / 'de_cache/host.vmdl_c').read_bytes() == (source / 'de_cache/host.vmdl_c').read_bytes()
            assert (unpacked / 'materials/snow.vmat_c').read_bytes() == b'snow'
            assert not (unpacked / 'de_mirage').exists()
            raise RuntimeError('consumer failed')
    assert not unpacked.exists()


def test_unselected_map_is_not_decoded_and_corruption_cannot_fall_back_to_loose(tmp_path):
    source, packed = fixture_archive(tmp_path)
    (packed / 'archives/de_mirage.tar.xz').write_bytes(b'corrupt')
    with snow_payload_root(packed, 'de_cache') as unpacked:
        assert (unpacked / 'de_cache/host.vmdl_c').is_file()
    (packed / 'de_mirage').mkdir()
    (packed / 'de_mirage/host.vmdl_c').write_bytes((source / 'de_mirage/host.vmdl_c').read_bytes())
    with pytest.raises(SnowAssetError, match='archive integrity'):
        with snow_payload_root(packed, 'de_mirage'):
            pytest.fail('Damaged compressed source must fail closed')


@pytest.mark.parametrize('members,match', [
    ([('../outside', b'x', tarfile.REGTYPE)], 'unsafe'),
    ([('de_cache/host.vmdl_c', b'', tarfile.SYMTYPE)], 'unexpected'),
    ([('de_cache/host.vmdl_c', b'de_cache'*100, tarfile.REGTYPE)]*2, 'unexpected'),
    ([], 'missing'),
    ([('de_cache/host.vmdl_c', b'bad', tarfile.REGTYPE)], 'size mismatch'),
    ([('de_cache/host.vmdl_c', b'x'*800, tarfile.REGTYPE)], 'payload integrity'),
])
def test_invalid_archive_members_fail_even_with_valid_archive_hash(tmp_path,members,match):
    _, packed = fixture_archive(tmp_path)
    rewrite_archive(packed, members)
    with pytest.raises(SnowAssetError, match=match):
        with snow_payload_root(packed, 'de_cache'):
            pytest.fail('Invalid archive accepted')
    assert not (tmp_path / 'outside').exists()


def test_catalog_pack_is_deterministic(tmp_path):
    source, first = fixture_archive(tmp_path)
    second = tmp_path / 'second'
    pack(source, second)
    assert {p.relative_to(first).as_posix(): p.read_bytes() for p in first.rglob('*') if p.is_file()} == {
        p.relative_to(second).as_posix(): p.read_bytes() for p in second.rglob('*') if p.is_file()}


def test_updating_one_map_keeps_other_archives_identical(tmp_path):
    source, first = fixture_archive(tmp_path)
    replacement = b'updated Cache resource'
    (source / 'de_cache/host.vmdl_c').write_bytes(replacement)
    main = json.loads((source / 'manifest.json').read_bytes())
    row = main['maps']['de_cache']['loose_outer_replacements'][0]
    row['payload_size'] = len(replacement)
    row['payload_sha256'] = hashlib.sha256(replacement).hexdigest()
    (source / 'manifest.json').write_text(json.dumps(main))
    second = tmp_path / 'updated'
    pack(source, second)
    assert (first / 'archives/de_cache.tar.xz').read_bytes() != (second / 'archives/de_cache.tar.xz').read_bytes()
    for group in ['de_mirage', 'shared']:
        path = f'archives/{group}.tar.xz'
        assert (first / path).read_bytes() == (second / path).read_bytes()


def test_source_variants_pack_and_extract_both_versions_without_duplicating_shared_payloads(tmp_path):
    source, _ = fixture_archive(tmp_path)
    main = json.loads((source / 'manifest.json').read_bytes())
    profile = main['maps']['de_cache']
    relative = 'de_cache/versions/new/entities.vents_c'
    data = b'new map weather entities'
    path = source / relative
    path.parent.mkdir(parents=True)
    path.write_bytes(data)
    profile['source_variants'] = [{'loose_outer_replacements': [
        *profile['loose_outer_replacements'],
        {'payload_relative_path': relative, 'payload_size': len(data),
         'payload_sha256': hashlib.sha256(data).hexdigest()},
    ]}]
    (source / 'manifest.json').write_text(json.dumps(main))
    packed = tmp_path / 'versioned'
    pack(source, packed)
    manifest = json.loads((packed / 'manifest.json').read_bytes())
    assert manifest['payload_archives']['groups']['de_cache']['entry_count'] == 2
    with snow_payload_root(packed, 'de_cache') as unpacked:
        assert (unpacked / relative).read_bytes() == data
        assert (unpacked / 'de_cache/host.vmdl_c').read_bytes() == b'de_cache' * 100
        assert not (unpacked / 'de_mirage').exists()
    rewrite_archive(packed, [('de_cache/host.vmdl_c', b'de_cache' * 100, tarfile.REGTYPE)])
    with pytest.raises(SnowAssetError, match='missing snow archive members'):
        with snow_payload_root(packed, 'de_cache'):
            pytest.fail('Variant payload must be present even when the legacy payload is valid')


@pytest.mark.parametrize('variants', [None, {}, [None], [{'source_variants': []}]])
def test_archive_catalog_rejects_malformed_source_variants(variants):
    main = {'schema_version': 2, 'maps': {'de_cache': {'source_variants': variants}}}
    with pytest.raises(SnowAssetError, match='invalid snow source variants'):
        declared_payloads(main, {'schema_version': 1, 'maps': {'de_cache': []}})
