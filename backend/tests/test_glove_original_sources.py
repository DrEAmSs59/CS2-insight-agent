import asyncio
from copy import deepcopy
from pathlib import Path

from app.api import cosmetics_skin
from app.cosmetics_glove_sources import canonical_glove_batch
from test_cosmetics_skin_api import api_env, STEAM_ID


SOURCE = {"type":"glove", "item_id":54353673408, "def_index":5034, "paint_index":10068,
          "paint_seed":162,"paint_wear":0.308407,"observed_teams":["ct","t"],
          "owner_steamid64":STEAM_ID,"ownership_evidence":"demo_skin_table"}


def _glove(identity, definition, paint, team):
    return {"type":"glove","item_id":str(identity),"def_index":definition,"paint_index":paint,
            "paint_seed":0,"paint_wear":0.07,"observed_teams":[team],"name_en":"Applied glove"}


def test_reanalysis_alias_ids_save_reload_and_replay_from_owned_original(api_env,monkeypatch):
    inventory=[_glove(14204656308197212219,5031,1399,"ct"),_glove(14204656304548975581,5030,10073,"t"),
               {**SOURCE,"observed_teams":[]}]
    def save_inventory(rows):
        asyncio.run(api_env["db"].save_result(str(api_env["original"]),{"analysis_workspace":{"cosmetics":{"players":{STEAM_ID:rows}}}}))
    save_inventory(inventory)
    monkeypatch.setattr(cosmetics_skin,"read_original_glove_inventory",lambda path:{STEAM_ID:[SOURCE]})
    calls=[]
    def rewrite(**kwargs):
        calls.append(deepcopy(kwargs))
        Path(kwargs["output_dem"]).write_bytes(b"REWRITTEN")
        return {"ok":True,"player_loadout_applied":True,"succeeded":[
            {"item_id64":row["item_id64"],"definition_index":row["definition_index"],"team":row.get("team")}
            for row in kwargs["items"]],"failed":[]}
    monkeypatch.setattr(cosmetics_skin,"run_rewrite_owned_batch",rewrite)
    route=f'/api/demos/{api_env["demo_id"]}/cosmetics/custom-plan'
    replacements={"ct:id:14204656308197212219":_glove(0,5030,10073,"ct"),
                  "t:id:14204656304548975581":_glove(0,5031,1399,"t")}
    response=api_env["client"].post(route,json={"steamid":STEAM_ID,"replacements":replacements,
        "originals":{key:{**SOURCE,"item_id":"999999","def_index":5034} for key in replacements}})
    assert response.status_code==200,response.text
    assert response.json()["ok"] and len(response.json()["succeeded"])==2
    assert [(row["item_id64"],row["definition_index"],row["team"]) for row in calls[-1]["items"]]==[
        ("54353673408",5034,"CT"),("54353673408",5034,"T")]
    plan=response.json()["plan"]
    assert [row["slot_key"] for row in plan["items"]]==list(replacements)
    assert all(row["original"]["item_id"]==54353673408 for row in plan["items"])
    # Further analysis changes the alias IDs again and the original has no observed side in the cache.
    save_inventory([_glove(14204656300000000001,5030,10073,"ct"),_glove(14204656300000000002,5031,1399,"t")])
    response=api_env["client"].post(route,json={"steamid":STEAM_ID,"player_loadout":{"music_kit_ct":4,"music_kit_t":5}})
    assert response.status_code==200,response.text
    assert response.json()["ok"] and len(response.json()["plan"]["items"])==2
    assert all(row["item_id64"]=="54353673408" for row in calls[-1]["items"])
    assert api_env["original"].read_bytes()==b"ORIGINAL-DEMO"


def test_canonicalization_does_not_mutate_inputs_or_guess_ambiguous_originals():
    import pytest
    from app.cosmetics_skin_plan import CosmeticsSkinPlanError
    batch=[{"item_id64":"14204656308197212219","definition_index":5031,"team":"CT"}]
    plan={"items":[{"slot_key":"ct:id:14204656308197212219","original":_glove(14204656308197212219,5034,10068,"ct")} ]}
    before=deepcopy((batch,plan))
    canonical_glove_batch(batch,plan,[SOURCE])
    assert (batch,plan)==before
    with pytest.raises(CosmeticsSkinPlanError,match="ambiguous"):
        canonical_glove_batch(batch,plan,[SOURCE,{**SOURCE,"item_id":1234}])


def test_reload_split_glove_aliases_edit_and_restore_unknown_source(api_env, monkeypatch):
    source = {**SOURCE, "catalog_exact": False, "finish_known": False, "catalog_id": 0, "paint_index": 99999}
    monkeypatch.setattr(cosmetics_skin, "read_original_glove_inventory", lambda path: {STEAM_ID: [source]})
    calls = []

    def rewrite(*, input_dem, output_dem, items, **kwargs):
        assert Path(input_dem).read_bytes() == b"ORIGINAL-DEMO"
        calls.append(items)
        Path(output_dem).write_bytes(b"GLOVE-CACHE")
        return {"ok": True, "succeeded": items, "failed": []}

    def analyze(rows):
        asyncio.run(api_env["db"].save_result(str(api_env["original"]), {
            "analysis_workspace": {"cosmetics": {"players": {STEAM_ID: rows}}},
        }))

    monkeypatch.setattr(cosmetics_skin, "run_rewrite_owned_batch", rewrite)
    url = f"/api/demos/{api_env['demo_id']}/cosmetics/custom-plan"

    def save(edits):
        response = api_env["client"].post(url, json={"steamid": STEAM_ID, "replacements": edits})
        assert response.status_code == 200, response.text
        return api_env["client"].get(url, params={"steamid": STEAM_ID}).json()["plan"]["items"]

    analyze([source])
    ct, t = (f"{side}:id:{source['item_id']}" for side in ("ct", "t"))
    applied = {ct: _glove(0, 5031, 1399, "ct"), t: _glove(0, 5030, 10073, "t")}
    assert len(save(applied)) == 2
    alias_ct, alias_t = "14204656308197212219", "14204656304548975581"
    analyze([{**applied[ct], "item_id": alias_ct}, {**applied[t], "item_id": alias_t}])
    # The current visible edit wins over the stale old key, in either order.
    changed = _glove(0, 5030, 10038, "ct")
    saved = save({f"ct:id:{alias_ct}": changed, **applied, f"t:id:{alias_t}": applied[t]})
    assert [row["slot_key"] for row in saved] == [ct, t]
    assert [(row["team"], row["paint_kit"]) for row in calls[-1]] == [("CT", 10038), ("T", 10073)]
    assert all(row["item_id64"] == str(source["item_id"]) and row["definition_index"] == 5034 for row in calls[-1])

    # No reanalysis after the second edit. The CT alias now has a stale
    # paint, so the exact original Pawn source must establish the binding.
    saved = save({ct: saved[0]["original"], t: applied[t]})
    assert [row["slot_key"] for row in saved] == [t]
    assert [row["team"] for row in calls[-1]] == ["T"]
    assert save({t: saved[0]["original"]}) == []
    assert api_env["cached"].read_bytes() == api_env["original"].read_bytes() == b"ORIGINAL-DEMO"
    assert len(calls) == 3


def test_glove_rebind_requires_a_unique_same_side_saved_match():
    import pytest
    from app.cosmetics_skin_plan import build_batch_and_plan, CosmeticsSkinPlanError

    key = f"ct:id:{SOURCE['item_id']}"
    applied = _glove(0, 5031, 1399, "ct")
    _, plan = build_batch_and_plan(STEAM_ID, [SOURCE], {key: applied})
    alias = {**applied, "item_id": 777}
    for rows, trusted in [
        ([alias], None),
        ([{**alias, "observed_teams": ["t"]}], plan),
        ([alias, {**alias, "item_id": 778}], plan),
        ([{**alias, "paint_seed": 123}], plan),
    ]:
        with pytest.raises(CosmeticsSkinPlanError, match="slot not found"):
            build_batch_and_plan(STEAM_ID, rows, {key: applied}, originals={key: SOURCE}, trusted_plan=trusted)


def test_stale_glove_alias_requires_exact_unambiguous_original_pawn_evidence():
    import pytest
    from app.cosmetics_skin_plan import build_batch_and_plan, CosmeticsSkinPlanError

    key = f"ct:id:{SOURCE['item_id']}"
    edits = {key: _glove(0, 5031, 1399, "ct")}
    _, saved = build_batch_and_plan(STEAM_ID, [SOURCE], edits)
    stale = [_glove(100, 5030, 10073, "ct")]
    for sources, trusted in [
        ([SOURCE], None),
        ([SOURCE, SOURCE], saved),
        ([{**SOURCE, "item_id": 111}], saved),
        ([{**SOURCE, "def_index": 5030}], saved),
        ([{**SOURCE, "observed_teams": ["t"]}], saved),
    ]:
        with pytest.raises(CosmeticsSkinPlanError, match="slot not found"):
            build_batch_and_plan(STEAM_ID, stale, edits, originals={key: SOURCE},
                                 trusted_plan=trusted, source_gloves=sources)


def test_glove_alias_same_model_edit_still_targets_new_model_on_original():
    alias = _glove(55, 5030, 10073, "ct")
    batch = [{"item_id64": "55", "definition_index": 5030, "team": "CT", "paint_kit": 10038}]
    plan = {"items": [{"slot_key": "ct:id:55", "original": alias}]}
    resolved, _ = canonical_glove_batch(batch, plan, [SOURCE])
    assert resolved[0]["definition_index"] == 5034
    assert resolved[0]["replacement_definition_index"] == 5030
