# ---------------------------------------------------------------------------------------------
# Copyright (c) unicbm. All rights reserved.
# Licensed under the PolyForm Noncommercial License 1.0.0. See LICENSE in the project root for license information.
# ---------------------------------------------------------------------------------------------

"""HTTP API for cosmetics custom-plan (mocked skin-core)."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from app.api import cosmetics_skin
from app.demo_db import DemoDB
from app.skin_core_client import SkinCoreError


STEAM_ID = "76561198000000001"


def test_same_demo_rewrite_claim_rejects_overlap_and_releases_afterwards():
    async def scenario():
        demo_id = 987654321
        first = cosmetics_skin._claim_demo_rewrite(demo_id)
        assert await anext(first) is None
        try:
            second = cosmetics_skin._claim_demo_rewrite(demo_id)
            with pytest.raises(HTTPException) as exc_info:
                await anext(second)
            assert exc_info.value.status_code == 409
            assert "COSMETICS_SKIN_REWRITE_IN_PROGRESS" in str(exc_info.value.detail)
        finally:
            await first.aclose()

        third = cosmetics_skin._claim_demo_rewrite(demo_id)
        assert await anext(third) is None
        await third.aclose()

    asyncio.run(scenario())


def _inventory_row(**overrides):
    row = {
        "catalog_id": 3001,
        "def_index": 7,
        "paint_index": 0,
        "paint_seed": 1,
        "paint_wear": 0.1,
        "item_id": 10,
        "type": "weapon",
        "model": "ak47",
        "name_en": "AK-47",
        "name_zh": "AK原皮",
        "image_url": "https://cdn.example/ak.webp",
    }
    row.update(overrides)
    return row


def _replacement(**overrides):
    row = {
        "catalog_id": 4797,
        "def_index": 7,
        "paint_index": 340,
        "paint_wear": 0.01,
        "paint_seed": 12,
        "type": "weapon",
        "model": "ak47",
        "name_en": "AK-47 | Redline",
        "name_zh": "AK-47 | 红线",
        "image_url": "https://cdn.example/redline.webp",
    }
    row.update(overrides)
    return row


@pytest.fixture
def api_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db = DemoDB(tmp_path / "skin_api.sqlite3")
    asyncio.run(db.init_db())

    original = tmp_path / "library" / "match.dem"
    original.parent.mkdir(parents=True)
    original.write_bytes(b"ORIGINAL-DEMO")
    cache_root = tmp_path / "cache"
    cache_root.mkdir()
    cached = cache_root / "match-cached.dem"
    cached.write_bytes(b"CACHED-DEMO")

    demo_id = asyncio.run(
        db.add_demo(
            str(original),
            status="done",
            content_md5="aabbccddeeff0011",
        )
    )[0]
    asyncio.run(db.update_cached_path(str(original), str(cached)))
    asyncio.run(
        db.save_result(
            str(original),
            {
                "analysis_workspace": {
                    "cosmetics": {
                        "players": {
                            STEAM_ID: [_inventory_row()],
                        }
                    }
                }
            },
        )
    )

    monkeypatch.setattr(cosmetics_skin, "demo_db", db)
    monkeypatch.setattr(
        cosmetics_skin,
        "ensure_compatible_baseline",
        lambda source, _cache_dir: Path(source).resolve(),
    )

    app = FastAPI()
    app.include_router(cosmetics_skin.router)
    client = TestClient(app)
    return {
        "client": client,
        "db": db,
        "demo_id": demo_id,
        "original": original,
        "cached": cached,
    }


def test_get_custom_plan_returns_null_when_missing(api_env):
    client = api_env["client"]
    demo_id = api_env["demo_id"]

    response = client.get(
        f"/api/demos/{demo_id}/cosmetics/custom-plan",
        params={"steamid": STEAM_ID},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["ok"] is True
    assert body["plan"] is None


def test_post_custom_plan_rewrites_cache_only_and_persists_plan(api_env, monkeypatch):
    client = api_env["client"]
    demo_id = api_env["demo_id"]
    cached: Path = api_env["cached"]
    original: Path = api_env["original"]
    original_bytes = original.read_bytes()
    cached_before = cached.read_bytes()

    def fake_rewrite(*, input_dem, output_dem, steam_id64, items, demoparser2_python, timeout=600.0):
        input_path = Path(input_dem).resolve()
        assert input_path != cached.resolve()
        assert input_path.parent == cached.parent
        assert input_path.read_bytes() == original_bytes
        assert Path(output_dem).resolve() != cached.resolve()
        assert Path(output_dem).parent == cached.parent
        assert not Path(output_dem).exists()
        assert steam_id64 == STEAM_ID
        assert items[0]["item_id64"] == "10"
        assert items[0]["paint_kit"] == 340
        Path(output_dem).write_bytes(b"REWRITTEN-DEMO")
        return {"ok": True, "sha256": "deadbeef", "items_rewritten": 1}

    monkeypatch.setattr(cosmetics_skin, "run_rewrite_owned_batch", fake_rewrite)

    response = client.post(
        f"/api/demos/{demo_id}/cosmetics/custom-plan",
        json={
            "steamid": STEAM_ID,
            "replacements": {"id:10": _replacement()},
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert body["ok"] is True
    assert body["demo_id"] == demo_id
    assert Path(body["cached_path"]).resolve() == cached.resolve()
    assert body["output_sha256"] == "deadbeef"
    assert body["plan"]["steamid"] == STEAM_ID
    assert body["plan"]["items"][0]["slot_key"] == "id:10"
    assert body["plan"]["items"][0]["replacement"]["paint_index"] == 340

    assert cached.read_bytes() == b"REWRITTEN-DEMO"
    assert original.read_bytes() == original_bytes
    assert cached_before != cached.read_bytes()

    stored = asyncio.run(
        api_env["db"].get_custom_skin_plan(str(original), STEAM_ID)
    )
    assert stored is not None
    assert stored["plan_json"]["items"][0]["slot_key"] == "id:10"
    assert stored["output_sha256"] == "deadbeef"

    import hashlib

    expected_md5 = hashlib.md5(b"REWRITTEN-DEMO").hexdigest()
    row = asyncio.run(api_env["db"].get_demo_by_id(demo_id))
    assert row["content_md5"] == expected_md5


def test_post_keeps_distinct_t_ct_rules_for_zero_id_deagle(api_env, monkeypatch):
    """Regression: CT Hypnotic must not replace the T-side Blaze rule."""
    client = api_env["client"]
    demo_id = api_env["demo_id"]
    db = api_env["db"]
    original: Path = api_env["original"]
    asyncio.run(
        db.save_result(
            str(original),
            {
                "analysis_workspace": {
                    "cosmetics": {
                        "players": {
                            STEAM_ID: [
                                _inventory_row(
                                    catalog_id=0,
                                    item_id=None,
                                    def_index=1,
                                    paint_index=0,
                                    paint_seed=0,
                                    paint_wear=0,
                                    model="deagle",
                                    name_en="Desert Eagle",
                                    name_zh="沙漠之鹰",
                                    observed_teams=["ct", "t"],
                                )
                            ]
                        }
                    }
                }
            },
        )
    )

    def fake_rewrite(
        *, input_dem, output_dem, steam_id64, items, demoparser2_python, timeout=600.0
    ):
        assert steam_id64 == STEAM_ID
        assert [
            (
                row.get("item_id64"),
                row.get("definition_index"),
                row.get("team"),
                row.get("paint_kit"),
            )
            for row in items
        ] == [
            ("0", 1, "CT", 61),
            ("0", 1, "T", 37),
        ]
        Path(output_dem).write_bytes(b"SIDE-SCOPED-DEAGLE")
        return {
            "ok": True,
            "sha256": "side-scoped",
            "items_rewritten": 2,
            "succeeded": [
                {"item_id64": "0", "definition_index": 1, "team": "CT"},
                {"item_id64": "0", "definition_index": 1, "team": "T"},
            ],
            "failed": [],
        }

    monkeypatch.setattr(cosmetics_skin, "run_rewrite_owned_batch", fake_rewrite)
    response = client.post(
        f"/api/demos/{demo_id}/cosmetics/custom-plan",
        json={
            "steamid": STEAM_ID,
            "replacements": {
                "ct:def:1:0:0:0": _replacement(
                    catalog_id=69,
                    def_index=1,
                    paint_index=61,
                    paint_seed=0,
                    paint_wear=0,
                    model="deagle",
                    name_en="Desert Eagle | Hypnotic",
                    name_zh="沙漠之鹰 | 蛊惑之色",
                ),
                "t:def:1:0:0:0": _replacement(
                    catalog_id=67,
                    def_index=1,
                    paint_index=37,
                    paint_seed=0,
                    paint_wear=0,
                    model="deagle",
                    name_en="Desert Eagle | Blaze",
                    name_zh="沙漠之鹰 | 炽烈之炎",
                ),
            },
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert body["ok"] is True
    assert [row["slot_key"] for row in body["succeeded"]] == [
        "ct:def:1:0:0:0",
        "t:def:1:0:0:0",
    ]
    assert [entry["slot_key"] for entry in body["plan"]["items"]] == [
        "ct:def:1:0:0:0",
        "t:def:1:0:0:0",
    ]


def test_post_custom_plan_restores_cache_from_original_before_rewrite(api_env, monkeypatch):
    client = api_env["client"]
    demo_id = api_env["demo_id"]
    cached: Path = api_env["cached"]
    original: Path = api_env["original"]
    # Pollute cache so a naive reuse would feed rewritten bytes.
    cached.write_bytes(b"ALREADY-REWRITTEN-CACHE")
    seen = {}

    def capture_rewrite(*, input_dem, output_dem, steam_id64, items, demoparser2_python, timeout=600.0):
        input_path = Path(input_dem).resolve()
        seen["input_bytes"] = input_path.read_bytes()
        seen["input_path"] = input_path
        Path(output_dem).write_bytes(b"FRESH-REWRITE")
        return {
            "ok": True,
            "sha256": "abc",
            "items_rewritten": 1,
            "succeeded": [{"item_id64": "10", "definition_index": 7}],
            "failed": [],
        }

    monkeypatch.setattr(cosmetics_skin, "run_rewrite_owned_batch", capture_rewrite)
    response = client.post(
        f"/api/demos/{demo_id}/cosmetics/custom-plan",
        json={"steamid": STEAM_ID, "replacements": {"id:10": _replacement()}},
    )
    assert response.status_code == 200
    assert seen["input_bytes"] == original.read_bytes()
    assert seen["input_bytes"] != b"ALREADY-REWRITTEN-CACHE"
    assert seen["input_path"] != cached.resolve()
    assert cached.read_bytes() == b"FRESH-REWRITE"
    # Temp input must not linger after success.
    assert not seen["input_path"].exists()


def test_post_logs_skin_core_failure_without_exposing_native_details(api_env, monkeypatch, caplog):
    client = api_env["client"]
    demo_id = api_env["demo_id"]
    cached: Path = api_env["cached"]
    prior = b"PREVIOUSLY-REWRITTEN"
    cached.write_bytes(prior)

    internal = (
        "did not resolve any original entity handle for "
        "player/account/class/item/source definition/team"
    )

    def boom(*, input_dem, output_dem, steam_id64, items, demoparser2_python, timeout=600.0):
        raise SkinCoreError(internal)

    monkeypatch.setattr(cosmetics_skin, "run_rewrite_owned_batch", boom)

    response = client.post(
        f"/api/demos/{demo_id}/cosmetics/custom-plan",
        json={"steamid": STEAM_ID, "replacements": {"id:10": _replacement()}},
    )

    assert response.status_code == 502
    assert response.json()["detail"] == {"code": "COSMETICS_SKIN_REWRITE_FAILED"}
    assert "entity handle" not in response.text
    assert internal in caplog.text
    # Prior rewritten cache must survive skin-core failure (no pre-rewrite overwrite).
    assert cached.read_bytes() == prior
    assert asyncio.run(api_env["db"].get_custom_skin_plan(str(api_env["original"]), STEAM_ID)) is None


def test_post_missing_ok_does_not_replace_cache(api_env, monkeypatch):
    """Fail-closed: response without explicit ok:true must not os.replace the cache."""
    client = api_env["client"]
    demo_id = api_env["demo_id"]
    cached: Path = api_env["cached"]
    prior = b"PREVIOUSLY-REWRITTEN"
    cached.write_bytes(prior)

    def missing_ok(*, input_dem, output_dem, steam_id64, items, demoparser2_python, timeout=600.0):
        Path(output_dem).write_bytes(b"SHOULD-NOT-REPLACE")
        return {"sha256": "nope", "items_rewritten": 1}

    monkeypatch.setattr(cosmetics_skin, "run_rewrite_owned_batch", missing_ok)

    response = client.post(
        f"/api/demos/{demo_id}/cosmetics/custom-plan",
        json={"steamid": STEAM_ID, "replacements": {"id:10": _replacement()}},
    )

    assert response.status_code == 502
    assert cached.read_bytes() == prior
    assert cached.read_bytes() != b"SHOULD-NOT-REPLACE"
    assert asyncio.run(api_env["db"].get_custom_skin_plan(str(api_env["original"]), STEAM_ID)) is None


def test_post_ok_false_logs_error_without_exposing_response_details(api_env, monkeypatch, caplog):
    client = api_env["client"]
    demo_id = api_env["demo_id"]
    cached: Path = api_env["cached"]
    prior = b"PREVIOUSLY-REWRITTEN"
    cached.write_bytes(prior)

    def ok_false(*, input_dem, output_dem, steam_id64, items, demoparser2_python, timeout=600.0):
        Path(output_dem).write_bytes(b"PARTIAL-OUTPUT")
        return {
            "ok": False,
            "error_code": "OWNERSHIP_MISMATCH",
            "error_message": "item not owned by steamid",
        }

    monkeypatch.setattr(cosmetics_skin, "run_rewrite_owned_batch", ok_false)

    response = client.post(
        f"/api/demos/{demo_id}/cosmetics/custom-plan",
        json={"steamid": STEAM_ID, "replacements": {"id:10": _replacement()}},
    )

    assert response.status_code == 502
    assert response.json()["detail"] == {"code": "COSMETICS_SKIN_REWRITE_FAILED"}
    assert "item not owned by steamid" not in response.text
    assert "OWNERSHIP_MISMATCH" not in response.text
    assert "item not owned by steamid" in caplog.text
    assert "OWNERSHIP_MISMATCH" in caplog.text
    assert cached.read_bytes() == prior
    assert cached.read_bytes() != b"PARTIAL-OUTPUT"
    assert asyncio.run(api_env["db"].get_custom_skin_plan(str(api_env["original"]), STEAM_ID)) is None


@pytest.mark.parametrize(
    "native_message",
    [
        "DEM_FileInfo header offset 0 is outside the demo",
        "DEM_SpawnGroups frame was not found",
    ],
)
def test_post_missing_demo_rewrite_metadata_returns_specific_public_code(
    api_env,
    monkeypatch,
    caplog,
    native_message,
):
    client = api_env["client"]
    demo_id = api_env["demo_id"]
    cached: Path = api_env["cached"]
    prior = b"PREVIOUSLY-REWRITTEN"
    cached.write_bytes(prior)

    def incomplete_demo(
        *, input_dem, output_dem, steam_id64, items, demoparser2_python, timeout=600.0
    ):
        return {
            "schema_version": 1,
            "ok": False,
            "error_code": "io",
            "error_message": native_message,
        }

    monkeypatch.setattr(cosmetics_skin, "run_rewrite_owned_batch", incomplete_demo)

    response = client.post(
        f"/api/demos/{demo_id}/cosmetics/custom-plan",
        json={"steamid": STEAM_ID, "replacements": {"id:10": _replacement()}},
    )

    assert response.status_code == 502
    assert response.json()["detail"] == {
        "code": "COSMETICS_DEMO_INCOMPLETE_FOR_SKIN_REWRITE"
    }
    assert native_message not in response.text
    assert native_message in caplog.text
    assert cached.read_bytes() == prior
    assert asyncio.run(
        api_env["db"].get_custom_skin_plan(str(api_env["original"]), STEAM_ID)
    ) is None


def test_get_custom_plan_returns_persisted_plan(api_env, monkeypatch):
    client = api_env["client"]
    demo_id = api_env["demo_id"]

    def fake_rewrite(*, input_dem, output_dem, steam_id64, items, demoparser2_python, timeout=600.0):
        Path(output_dem).write_bytes(b"REWRITTEN-DEMO")
        return {"ok": True, "sha256": "abc123", "items_rewritten": 1}

    monkeypatch.setattr(cosmetics_skin, "run_rewrite_owned_batch", fake_rewrite)
    client.post(
        f"/api/demos/{demo_id}/cosmetics/custom-plan",
        json={"steamid": STEAM_ID, "replacements": {"id:10": _replacement()}},
    )

    response = client.get(
        f"/api/demos/{demo_id}/cosmetics/custom-plan",
        params={"steamid": STEAM_ID},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["ok"] is True
    assert body["plan"]["items"][0]["replacement"]["name_zh"] == "AK-47 | 红线"
    assert body["output_sha256"] == "abc123"


def test_post_partial_success_sanitizes_item_failures(api_env, monkeypatch, caplog):
    client = api_env["client"]
    demo_id = api_env["demo_id"]
    cached: Path = api_env["cached"]
    db = api_env["db"]
    original = api_env["original"]

    asyncio.run(
        db.save_result(
            str(original),
            {
                "analysis_workspace": {
                    "cosmetics": {
                        "players": {
                            STEAM_ID: [
                                _inventory_row(item_id=10),
                                _inventory_row(
                                    item_id=11,
                                    type="melee",
                                    def_index=507,
                                    model="knife_karambit",
                                    name_zh="爪子刀",
                                    name_en="Karambit",
                                ),
                            ]
                        }
                    }
                }
            },
        )
    )

    def partial_rewrite(*, input_dem, output_dem, steam_id64, items, demoparser2_python, timeout=600.0):
        Path(output_dem).write_bytes(b"PARTIAL-OK")
        return {
            "ok": True,
            "sha256": "partialsha",
            "items_rewritten": 1,
            "succeeded": [{"item_id64": "10", "definition_index": 7}],
            "failed": [
                {
                    "item_id64": "11",
                    "definition_index": 507,
                    "error": "need a donor knife",
                }
            ],
        }

    monkeypatch.setattr(cosmetics_skin, "run_rewrite_owned_batch", partial_rewrite)

    response = client.post(
        f"/api/demos/{demo_id}/cosmetics/custom-plan",
        json={
            "steamid": STEAM_ID,
            "replacements": {
                "id:10": _replacement(),
                "id:11": _replacement(
                    type="melee",
                    def_index=500,
                    paint_index=415,
                    model="bayonet",
                    name_zh="刺刀 | 多普勒",
                    name_en="Bayonet | Doppler",
                ),
            },
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert body["ok"] is True
    assert body["partial"] is True
    assert cached.read_bytes() == b"PARTIAL-OK"
    assert len(body["plan"]["items"]) == 1
    assert body["plan"]["items"][0]["slot_key"] == "id:10"
    assert body["succeeded"][0]["slot_key"] == "id:10"
    assert body["succeeded"][0]["original_name_zh"] == "AK原皮"
    assert body["succeeded"][0]["replacement_name_zh"] == "AK-47 | 红线"
    assert body["failed"][0]["slot_key"] == "id:11"
    assert body["failed"][0]["error_code"] == "COSMETICS_SKIN_ITEM_FAILED"
    assert "error" not in body["failed"][0]
    assert "donor" not in response.text
    assert "donor" in caplog.text

    stored = asyncio.run(db.get_custom_skin_plan(str(original), STEAM_ID))
    assert stored is not None
    assert len(stored["plan_json"]["items"]) == 1


def test_post_all_items_soft_failed_logs_and_returns_only_public_codes(api_env, monkeypatch, caplog):
    client = api_env["client"]
    demo_id = api_env["demo_id"]
    cached: Path = api_env["cached"]
    prior = b"PREVIOUSLY-REWRITTEN"
    cached.write_bytes(prior)

    def all_failed(*, input_dem, output_dem, steam_id64, items, demoparser2_python, timeout=600.0):
        return {
            "ok": False,
            "items_rewritten": 0,
            "succeeded": [],
            "failed": [
                {
                    "item_id64": "10",
                    "definition_index": 7,
                    "error": "the requested Econ item is not owned",
                }
            ],
            "error_code": "validate",
            "error_message": "all 1 items failed validation/ownership",
        }

    monkeypatch.setattr(cosmetics_skin, "run_rewrite_owned_batch", all_failed)

    response = client.post(
        f"/api/demos/{demo_id}/cosmetics/custom-plan",
        json={"steamid": STEAM_ID, "replacements": {"id:10": _replacement()}},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["ok"] is False
    assert body["plan"] is None
    assert body["failed"][0]["slot_key"] == "id:10"
    assert body["failed"][0]["error_code"] == "COSMETICS_SKIN_ITEM_FAILED"
    assert "error" not in body["failed"][0]
    assert body["error_code"] == "COSMETICS_SKIN_REWRITE_FAILED"
    assert "requested Econ item" not in response.text
    assert "requested Econ item" in caplog.text
    # Soft-fail must leave prior rewritten cache untouched.
    assert cached.read_bytes() == prior
    assert asyncio.run(api_env["db"].get_custom_skin_plan(str(api_env["original"]), STEAM_ID)) is None


def test_post_rejects_invalid_slot_without_calling_skin_core(api_env, monkeypatch):
    client = api_env["client"]
    demo_id = api_env["demo_id"]
    cached: Path = api_env["cached"]
    prior = b"PREVIOUSLY-REWRITTEN"
    cached.write_bytes(prior)
    called = {"n": 0}

    def should_not_run(**_kwargs):
        called["n"] += 1
        raise AssertionError("skin-core must not run on mapping failure")

    monkeypatch.setattr(cosmetics_skin, "run_rewrite_owned_batch", should_not_run)

    response = client.post(
        f"/api/demos/{demo_id}/cosmetics/custom-plan",
        json={"steamid": STEAM_ID, "replacements": {"id:999": _replacement()}},
    )

    assert response.status_code == 400
    assert "slot" in str(response.json()["detail"]).lower()
    assert called["n"] == 0
    # Mapping runs before temp input; prior cache must stay unchanged.
    assert cached.read_bytes() == prior


def test_post_reuses_persisted_team_provenance_after_reanalysis_drift(api_env, monkeypatch):
    client = api_env["client"]
    demo_id = api_env["demo_id"]
    db = api_env["db"]
    original: Path = api_env["original"]

    drifted_inventory = _inventory_row(item_id=10, observed_teams=[])
    persisted_plan = {
        "steamid": STEAM_ID,
        "items": [
            {
                "slot_key": "ct:id:10",
                "original": _inventory_row(item_id=10, observed_teams=["ct"]),
                "replacement": _replacement(),
            }
        ],
    }
    asyncio.run(
        db.save_result(
            str(original),
            {
                "analysis_workspace": {
                    "cosmetics": {"players": {STEAM_ID: [drifted_inventory]}}
                }
            },
        )
    )
    asyncio.run(
        db.upsert_custom_skin_plan(
            str(original), STEAM_ID, persisted_plan, output_sha256="old"
        )
    )

    def fake_rewrite(*, input_dem, output_dem, steam_id64, items, demoparser2_python, timeout=600.0):
        assert steam_id64 == STEAM_ID
        assert items[0]["item_id64"] == "10"
        assert items[0]["team"] == "CT"
        Path(output_dem).write_bytes(b"REWRITTEN-AFTER-DRIFT")
        return {
            "ok": True,
            "sha256": "new",
            "items_rewritten": 1,
            "succeeded": [
                {"item_id64": "10", "definition_index": 7, "team": "CT"}
            ],
            "failed": [],
        }

    monkeypatch.setattr(cosmetics_skin, "run_rewrite_owned_batch", fake_rewrite)

    response = client.post(
        f"/api/demos/{demo_id}/cosmetics/custom-plan",
        json={
            "steamid": STEAM_ID,
            "replacements": {"ct:id:10": _replacement()},
            "originals": {
                "ct:id:10": _inventory_row(item_id=10, observed_teams=["ct"])
            },
        },
    )

    assert response.status_code == 200
    assert response.json()["ok"] is True


@pytest.mark.parametrize("paint, known", [(1478, True), (99999, False)])
def test_restore_demo_only_knife_after_reload_skips_unwritable_finish(api_env, monkeypatch, paint, known):
    client, db, original = api_env["client"], api_env["db"], api_env["original"]
    url = f"/api/demos/{api_env['demo_id']}/cosmetics/custom-plan"
    m9 = _inventory_row(type="melee", def_index=508, paint_index=paint, observed_teams=["ct", "t"],
                        catalog_exact=False, catalog_id=0, finish_known=known)
    butterfly = _replacement(type="melee", def_index=515, paint_index=568, catalog_id=None)

    def analyze(rows):
        asyncio.run(db.save_result(str(original), {
            "analysis_workspace": {"cosmetics": {"players": {STEAM_ID: rows}}},
        }))

    def rewrite(*, input_dem, output_dem, items, **kwargs):
        assert Path(input_dem).read_bytes() == b"ORIGINAL-DEMO"
        assert len(items) == 1 and items[0]["team"] == "CT"
        assert items[0]["definition_index"] == 508 and items[0]["replacement_definition_index"] == 515
        Path(output_dem).write_bytes(b"REWRITTEN")
        return {"ok": True, "succeeded": items, "failed": []}

    monkeypatch.setattr(cosmetics_skin, "run_rewrite_owned_batch", rewrite)
    analyze([m9])
    response = client.post(url, json={"steamid": STEAM_ID, "replacements": {"ct:id:10": butterfly}})
    assert response.status_code == 200, response.text
    assert api_env["cached"].read_bytes() == b"REWRITTEN"
    analyze([{**butterfly, "item_id": 10, "observed_teams": ["ct"]}, {**m9, "observed_teams": ["t"]}])
    restored = client.get(url, params={"steamid": STEAM_ID}).json()["plan"]["items"][0]["original"]
    assert restored["finish_known"] is known and restored["catalog_exact"] is False
    assert restored["catalog_id"] == 0 and restored["paint_index"] == paint
    invalid = {**restored, "paint_index": 99998}
    assert client.post(url, json={"steamid": STEAM_ID, "replacements": {"ct:id:10": invalid}}).status_code == 400
    response = client.post(url, json={"steamid": STEAM_ID, "replacements": {"ct:id:10": restored}})
    assert response.status_code == 200, response.text
    assert response.json()["plan"]["items"] == []
    assert api_env["cached"].read_bytes() == original.read_bytes() == b"ORIGINAL-DEMO"


def test_post_rejects_catalog_invalid_wear_without_calling_skin_core(api_env, monkeypatch):
    client = api_env["client"]
    demo_id = api_env["demo_id"]
    cached: Path = api_env["cached"]
    prior = b"PREVIOUSLY-REWRITTEN"
    cached.write_bytes(prior)
    called = {"n": 0}

    def should_not_run(**_kwargs):
        called["n"] += 1
        raise AssertionError("skin-core must not run on catalog validation failure")

    monkeypatch.setattr(cosmetics_skin, "run_rewrite_owned_batch", should_not_run)

    response = client.post(
        f"/api/demos/{demo_id}/cosmetics/custom-plan",
        json={
            "steamid": STEAM_ID,
            "replacements": {
                "id:10": _replacement(paint_index=282, paint_wear=0.05),
            },
        },
    )

    assert response.status_code == 400
    assert "0.100000..0.700000" in str(response.json()["detail"])
    assert called["n"] == 0
    assert cached.read_bytes() == prior


def test_post_second_player_reapplies_first_player_plan(api_env, monkeypatch):
    """Saving player B must chain-rewrite from original through player A's plan."""
    client = api_env["client"]
    demo_id = api_env["demo_id"]
    cached: Path = api_env["cached"]
    original: Path = api_env["original"]
    db = api_env["db"]
    steam_a = STEAM_ID
    steam_b = "76561198000000002"
    original_bytes = original.read_bytes()

    asyncio.run(
        db.save_result(
            str(original),
            {
                "analysis_workspace": {
                    "cosmetics": {
                        "players": {
                            steam_a: [_inventory_row(item_id=10)],
                            steam_b: [_inventory_row(item_id=20, catalog_id=3002)],
                        }
                    }
                }
            },
        )
    )
    asyncio.run(
        db.upsert_custom_skin_plan(
            str(original),
            steam_a,
            {
                "steamid": steam_a,
                "items": [
                    {
                        "slot_key": "id:10",
                        "original": _inventory_row(item_id=10),
                        "replacement": _replacement(paint_index=340),
                    }
                ],
            },
            output_sha256="aaa",
        )
    )

    calls: list[dict] = []

    def fake_rewrite(*, input_dem, output_dem, steam_id64, items, demoparser2_python, timeout=600.0):
        payload = Path(input_dem).read_bytes()
        calls.append(
            {
                "steam_id64": steam_id64,
                "input_bytes": payload,
                "item_id64": items[0]["item_id64"],
                "paint_kit": items[0]["paint_kit"],
            }
        )
        if steam_id64 == steam_a:
            assert payload == original_bytes
            Path(output_dem).write_bytes(b"AFTER-A")
        else:
            assert payload == b"AFTER-A"
            Path(output_dem).write_bytes(b"AFTER-A-THEN-B")
        return {"ok": True, "sha256": f"sha-{steam_id64[-1]}", "items_rewritten": 1}

    monkeypatch.setattr(cosmetics_skin, "run_rewrite_owned_batch", fake_rewrite)

    response = client.post(
        f"/api/demos/{demo_id}/cosmetics/custom-plan",
        json={
            "steamid": steam_b,
            "replacements": {"id:20": _replacement(paint_index=455)},
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert body["ok"] is True
    assert body["plan"]["steamid"] == steam_b
    assert len(calls) == 2
    assert calls[0]["steam_id64"] == steam_a
    assert calls[0]["item_id64"] == "10"
    assert calls[0]["paint_kit"] == 340
    assert calls[1]["steam_id64"] == steam_b
    assert calls[1]["item_id64"] == "20"
    assert calls[1]["paint_kit"] == 455
    assert cached.read_bytes() == b"AFTER-A-THEN-B"
    assert original.read_bytes() == original_bytes
    # Player A's plan must remain stored.
    stored_a = asyncio.run(db.get_custom_skin_plan(str(original), steam_a))
    assert stored_a is not None
    assert stored_a["plan_json"]["items"][0]["slot_key"] == "id:10"
    stored_b = asyncio.run(db.get_custom_skin_plan(str(original), steam_b))
    assert stored_b is not None
    assert stored_b["plan_json"]["items"][0]["slot_key"] == "id:20"


def test_post_unknown_demo_returns_404(api_env):
    response = api_env["client"].post(
        "/api/demos/999999/cosmetics/custom-plan",
        json={"steamid": STEAM_ID, "replacements": {"id:10": _replacement()}},
    )
    assert response.status_code == 404


def test_get_unknown_demo_returns_404(api_env):
    response = api_env["client"].get(
        "/api/demos/999999/cosmetics/custom-plan",
        params={"steamid": STEAM_ID},
    )
    assert response.status_code == 404


def test_post_calls_ensure_demo_compatible_before_rewrite(api_env, monkeypatch):
    order: list[str] = []

    def fake_compat(source, _cache_dir):
        order.append("compat")
        return Path(source).resolve()

    def fake_rewrite(*, input_dem, output_dem, steam_id64, items, demoparser2_python, timeout=600.0):
        order.append("rewrite")
        Path(output_dem).write_bytes(b"OUT")
        return {"ok": True, "sha256": "x", "items_rewritten": 1}

    monkeypatch.setattr(cosmetics_skin, "ensure_compatible_baseline", fake_compat)
    monkeypatch.setattr(cosmetics_skin, "run_rewrite_owned_batch", fake_rewrite)

    response = api_env["client"].post(
        f"/api/demos/{api_env['demo_id']}/cosmetics/custom-plan",
        json={"steamid": STEAM_ID, "replacements": {"id:10": _replacement()}},
    )
    assert response.status_code == 200
    assert order == ["compat", "rewrite"]


def test_post_falls_back_to_one_shot_compat_when_baseline_cache_fails(
    api_env,
    monkeypatch,
):
    order: list[str] = []
    original: Path = api_env["original"]
    seen_input: Path | None = None

    def broken_baseline(_source, _cache_dir):
        order.append("baseline-failed")
        raise OSError("cache unavailable")

    def fake_compat(path):
        order.append("fallback-compat")
        candidate = Path(path)
        assert candidate.read_bytes() == original.read_bytes()
        candidate.write_bytes(candidate.read_bytes() + b"-COMPAT")
        return type("R", (), {"cached": False, "path": path})()

    def fake_rewrite(*, input_dem, output_dem, **_kwargs):
        nonlocal seen_input
        order.append("rewrite")
        seen_input = Path(input_dem)
        assert seen_input.read_bytes() == original.read_bytes() + b"-COMPAT"
        Path(output_dem).write_bytes(b"OUT")
        return {"ok": True, "sha256": "x", "items_rewritten": 1}

    monkeypatch.setattr(cosmetics_skin, "ensure_compatible_baseline", broken_baseline)
    monkeypatch.setattr(cosmetics_skin, "ensure_demo_compatible", fake_compat)
    monkeypatch.setattr(cosmetics_skin, "run_rewrite_owned_batch", fake_rewrite)

    response = api_env["client"].post(
        f"/api/demos/{api_env['demo_id']}/cosmetics/custom-plan",
        json={"steamid": STEAM_ID, "replacements": {"id:10": _replacement()}},
    )

    assert response.status_code == 200
    assert order == ["baseline-failed", "fallback-compat", "rewrite"]
    assert seen_input is not None and not seen_input.exists()


@pytest.mark.parametrize("loadout", [{"agent_t": 4619}, {"agent_ct": 5105}, {"agent_t": True}, {"music_kit": 999999}, {"model": "invisible"}])
def test_invalid_player_loadout_preserves_demo(api_env, monkeypatch, loadout):
    monkeypatch.setattr(cosmetics_skin, "run_rewrite_owned_batch", lambda **kw: pytest.fail("invalid loadout reached sidecar"))
    before = api_env["cached"].read_bytes()
    response = api_env["client"].post(f"/api/demos/{api_env['demo_id']}/cosmetics/custom-plan",
        json={"steamid": STEAM_ID, "player_loadout": loadout})
    assert response.status_code == 400
    assert api_env["cached"].read_bytes() == before


def test_loadout_only_save_reload_other_player_and_restore(api_env, monkeypatch):
    calls = []
    def rewrite(**kw):
        calls.append(kw)
        Path(kw["output_dem"]).write_bytes(Path(kw["input_dem"]).read_bytes() + kw["steam_id64"].encode())
        return {"ok": True, "player_loadout_applied": True, "succeeded": [], "failed": []}
    monkeypatch.setattr(cosmetics_skin, "run_rewrite_owned_batch", rewrite)
    client = api_env["client"]
    route = f"/api/demos/{api_env['demo_id']}/cosmetics/custom-plan"
    original = api_env["original"].read_bytes()
    loadout = {"agent_t": 5105, "agent_ct": 4619, "music_kit": 3}
    first = client.post(route, json={"steamid": STEAM_ID, "player_loadout": loadout})
    assert first.status_code == 200 and first.json()["ok"]
    assert calls[-1]["items"] == [] and calls[-1]["player_loadout"] == loadout
    assert client.get(route, params={"steamid": STEAM_ID}).json()["plan"]["player_loadout"] == loadout
    second_id = "76561198000000002"
    assert client.post(route, json={"steamid": second_id, "player_loadout": {"music_kit": 3}}).json()["ok"]
    assert [r["steam_id64"] for r in calls[-2:]] == [STEAM_ID, second_id]
    assert api_env["cached"].read_bytes() == original + STEAM_ID.encode() + second_id.encode()
    assert client.post(route, json={"steamid": STEAM_ID, "player_loadout": {}}).json()["ok"]
    assert api_env["cached"].read_bytes() == original + second_id.encode()
    assert "player_loadout" not in client.get(route, params={"steamid": STEAM_ID}).json()["plan"]
    assert api_env["original"].read_bytes() == original


def test_loadout_requires_explicit_sidecar_confirmation(api_env, monkeypatch):
    def old_core(**kw):
        Path(kw["output_dem"]).write_bytes(b"not verified")
        return {"ok": True, "items_rewritten": 0}
    monkeypatch.setattr(cosmetics_skin, "run_rewrite_owned_batch", old_core)
    before = api_env["cached"].read_bytes()
    response = api_env["client"].post(f"/api/demos/{api_env['demo_id']}/cosmetics/custom-plan",
        json={"steamid": STEAM_ID, "player_loadout": {"music_kit": 3}})
    assert response.status_code == 502
    assert api_env["cached"].read_bytes() == before


def test_weapon_and_loadout_saves_preserve_each_other(api_env, monkeypatch):
    calls = []
    def rewrite(**kw):
        calls.append(kw)
        Path(kw["output_dem"]).write_bytes(b"BOTH")
        return {"ok": True, "player_loadout_applied": True, "items_rewritten": len(kw["items"])}
    monkeypatch.setattr(cosmetics_skin, "run_rewrite_owned_batch", rewrite)
    client = api_env["client"]
    route = f"/api/demos/{api_env['demo_id']}/cosmetics/custom-plan"
    assert client.post(route, json={"steamid": STEAM_ID, "replacements": {"id:10": _replacement()}}).json()["ok"]
    assert client.post(route, json={"steamid": STEAM_ID, "player_loadout": {"music_kit": 3}}).json()["ok"]
    assert len(calls[-1]["items"]) == 1
    assert calls[-1]["player_loadout"] == {"music_kit": 3}
    assert client.post(route, json={"steamid": STEAM_ID, "replacements": {"id:10": _replacement()}}).json()["ok"]
    assert calls[-1]["player_loadout"] == {"music_kit": 3}
    assert client.post(route, json={"steamid": STEAM_ID, "player_loadout": {}}).json()["ok"]
    assert len(calls[-1]["items"]) == 1 and not calls[-1].get("player_loadout")
    plan = client.get(route, params={"steamid": STEAM_ID}).json()["plan"]
    assert len(plan["items"]) == 1 and "player_loadout" not in plan


def test_free_name_is_host_policy_for_new_and_replayed_plans(api_env, monkeypatch):
    calls = []
    def rewrite(**kw):
        calls.append(kw)
        Path(kw["output_dem"]).write_bytes(b"REWRITTEN")
        return {"ok": True, "player_loadout_applied": True, "items_rewritten": len(kw["items"])}
    monkeypatch.setattr(cosmetics_skin, "run_rewrite_owned_batch", rewrite)
    route = f"/api/demos/{api_env['demo_id']}/cosmetics/custom-plan"
    malicious = _replacement(custom_name="Override", attachments={"custom_name": ""})
    response = api_env["client"].post(route, json={"steamid": STEAM_ID, "replacements": {"id:10": malicious}})
    assert response.json()["ok"]
    assert calls[-1]["items"][0]["attachments"] == {"custom_name": "CS2 INSIGHT AGENT"}
    response = api_env["client"].post(route, json={"steamid": "76561198000000002", "player_loadout": {"music_kit": 3}})
    assert response.json()["ok"]
    assert calls[-2]["steam_id64"] == STEAM_ID
    assert calls[-2]["items"][0]["attachments"] == {"custom_name": "CS2 INSIGHT AGENT"}


def test_loadout_requires_explicit_sidecar_confirmation(api_env, monkeypatch):
    def old_core(**kw):
        Path(kw["output_dem"]).write_bytes(b"unverified")
        return {"ok": True, "items_rewritten": 0}
    monkeypatch.setattr(cosmetics_skin, "run_rewrite_owned_batch", old_core)
    before = api_env["cached"].read_bytes()
    response = api_env["client"].post(f"/api/demos/{api_env['demo_id']}/cosmetics/custom-plan",
        json={"steamid": STEAM_ID, "player_loadout": {"music_kit": 3}})
    assert response.status_code == 502
    assert api_env["cached"].read_bytes() == before


def test_single_awp_edit_preserves_materialized_usp_plan_after_reload(api_env, monkeypatch):
    client, db = api_env["client"], api_env["db"]
    original, cached = api_env["original"], api_env["cached"]
    url = f"/api/demos/{api_env['demo_id']}/cosmetics/custom-plan"
    usp = _inventory_row(def_index=61, model="usp_silencer", item_id=None,
                         paint_index=0, paint_seed=0, paint_wear=0, observed_teams=["ct"])
    awp = _inventory_row(def_index=9, model="awp", observed_teams=["ct"])
    usp_replacement = _replacement(def_index=61, model="usp_silencer", paint_index=504, paint_wear=0.1)
    awp_replacement = _replacement(def_index=9, model="awp", paint_index=344, paint_wear=0.1)
    usp_key, awp_key = "ct:def:61:0:0:0", "ct:id:10"

    def analyze(inventory):
        asyncio.run(db.save_result(str(original), {
            "analysis_workspace": {"cosmetics": {"players": {STEAM_ID: inventory}}},
        }))

    batches = []

    def fake_rewrite(*, input_dem, output_dem, steam_id64, items, **kwargs):
        assert Path(input_dem).read_bytes() == b"ORIGINAL-DEMO"
        assert steam_id64 == STEAM_ID
        batches.append(items)
        Path(output_dem).write_bytes(f"REWRITTEN-{len(batches)}".encode())
        return {"ok": True, "sha256": f"sha-{len(batches)}", "items_rewritten": len(items),
                "succeeded": [{key: item[key] for key in ("item_id64", "definition_index", "team")}
                              for item in items], "failed": []}

    monkeypatch.setattr(cosmetics_skin, "run_rewrite_owned_batch", fake_rewrite)
    analyze([usp, awp])
    first = client.post(url, json={"steamid": STEAM_ID,
        "replacements": {usp_key: usp_replacement, awp_key: awp_replacement}})
    assert first.status_code == 200
    assert first.json()["ok"] is True
    saved_usp = next(entry for entry in first.json()["plan"]["items"] if entry["slot_key"] == usp_key)

    # The new analysis has the synthetic USP entity; the old def slot is gone.
    synthetic_id = "14204636884736196609"
    analyze([{**usp_replacement, "item_id": synthetic_id, "observed_teams": ["ct"]}, awp])
    for seed in (99, 100):
        loaded = client.get(url, params={"steamid": STEAM_ID}).json()["plan"]
        replacements = {entry["slot_key"]: entry["replacement"] for entry in loaded["items"]}
        originals = {entry["slot_key"]: entry["original"] for entry in loaded["items"]}
        replacements[awp_key] = {**awp_replacement, "paint_seed": seed}
        # The UI also aliases the saved USP overlay onto the analyzed entity.
        replacements[f"ct:id:{synthetic_id}"] = usp_replacement
        response = client.post(url, json={"steamid": STEAM_ID,
            "replacements": replacements, "originals": originals})
        assert response.status_code == 200, response.text
        assert response.json()["ok"] is True
        batch = batches[-1]
        assert len(batch) == 2
        assert next(item for item in batch if item["definition_index"] == 61) == batches[0][0]
        assert next(item for item in batch if item["definition_index"] == 9)["pattern_seed"] == seed
        reloaded = client.get(url, params={"steamid": STEAM_ID}).json()["plan"]
        assert next(entry for entry in reloaded["items"] if entry["slot_key"] == usp_key) == saved_usp
        assert next(entry for entry in reloaded["items"] if entry["slot_key"] == awp_key)["replacement"]["paint_seed"] == seed
        assert cached.read_bytes() == f"REWRITTEN-{len(batches)}".encode()
        assert original.read_bytes() == b"ORIGINAL-DEMO"
