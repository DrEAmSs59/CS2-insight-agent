"""「先生成解说」预览接口：产出可审改的解说词，并把改过的词带回导出。"""
import asyncio

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api import montage as montage_api
from app.commentary.pipeline import CommentaryOptions
from app.env_utils import AppConfig, TTSConfig


def _row(cid: int, **over) -> dict:
    base = {
        "id": cid, "output_path": f"D:/clips/{cid}.mp4", "duration_sec": 6.6, "category": "highlight",
        "player_name": "DJHB", "weapon_used": "awp", "kill_count": 2, "round": 19, "map_name": "de_anubis",
        "kill_markers": [{"video_sec": 2.0}, {"video_sec": 5.5}],
    }
    base.update(over)
    return base


class _FakeDB:
    def __init__(self, rows: dict[int, dict]):
        self.rows = rows

    async def get_recorded_clips_by_ids(self, ids):
        return {int(i): self.rows[int(i)] for i in ids if int(i) in self.rows}


@pytest.fixture
def client(monkeypatch):
    cfg = AppConfig()
    cfg.locale = "zh"
    cfg.tts = TTSConfig(base_url="http://127.0.0.1:9/v1", model="m")
    monkeypatch.setattr(montage_api, "load_config", lambda: cfg)
    monkeypatch.setattr(montage_api, "montage_db", _FakeDB({5: _row(5), 1: _row(1, duration_sec=3.1, kill_count=1, round=5, kill_markers=[{"video_sec": 2.0}])}))
    app = FastAPI()
    app.include_router(montage_api.router)
    with TestClient(app) as c:
        yield c


def test_preview_returns_editable_lines_per_clip(client):
    res = client.post("/api/montage/commentary/preview", json={
        "recorded_clip_ids": [5, 1, 404],
        "commentary": {"enabled": True, "language": "en", "style": "hype"},
    })
    assert res.status_code == 200, res.text
    data = res.json()
    assert data["language"] == "en"
    assert data["llm_active"] is False
    assert data["tts_configured"] is True
    clips = {c["clip_id"]: c for c in data["clips"]}
    assert clips[404]["missing"] is True
    first = clips[5]
    assert first["round"] == 19 and first["player"] == "DJHB" and first["source"] == "template"
    kinds = [l["kind"] for l in first["lines"]]
    assert kinds[0] == "open" and kinds[-1] == "payoff"
    assert first["tail_sec"] >= 0 and first["situation"] is False
    assert "DJHB" in first["lines"][0]["text"]
    assert "Two for DJHB" in first["lines"][-1]["text"]
    assert first["tail_sec"] > 0  # 6.6s 的片段，收口靠定格尾巴
    for line in first["lines"]:
        assert line["max_chars"] >= len(line["text"])
        assert line["at_sec"] >= 0 and line["window_sec"] > 0
    # 3.1s 单杀片段：至少有一句
    assert clips[1]["lines"]


def test_preview_keeps_user_edits_unless_regenerate(client):
    edited = {"5": ["Round nineteen, DJHB with the big green!", ""]}
    res = client.post("/api/montage/commentary/preview", json={
        "recorded_clip_ids": [5],
        "commentary": {"enabled": True, "language": "en", "lines": edited},
    })
    clip = res.json()["clips"][0]
    assert clip["source"] == "manual"
    assert [l["text"] for l in clip["lines"]] == ["Round nineteen, DJHB with the big green!"]

    res = client.post("/api/montage/commentary/preview", json={
        "recorded_clip_ids": [5],
        "commentary": {"enabled": True, "language": "en", "lines": edited},
        "regenerate": True,
    })
    clip = res.json()["clips"][0]
    assert clip["source"] == "template"
    assert len(clip["lines"]) == 3


def test_preview_audio_requires_tts(monkeypatch):
    cfg = AppConfig()
    monkeypatch.setattr(montage_api, "load_config", lambda: cfg)
    app = FastAPI()
    app.include_router(montage_api.router)
    with TestClient(app) as c:
        res = c.post("/api/montage/commentary/preview-audio", json={"text": "Hello", "language": "en"})
    assert res.status_code == 400
    assert res.json()["detail"]["code"] == "MONTAGE_COMMENTARY_TTS_NOT_CONFIGURED"


def test_options_round_trip_lines():
    opts = CommentaryOptions.from_mapping({"enabled": True, "lines": {"5": ["a", "b"], "x": ["c"], "6": "nope"}})
    assert opts.lines == {5: ["a", "b"]}
    assert opts.to_mapping()["lines"] == {"5": ["a", "b"]}
