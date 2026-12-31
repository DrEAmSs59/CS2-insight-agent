import asyncio
import json

import httpx
import pytest

from app.commentary import style_reference as sr
from app.commentary.script import select_system_prompt


def test_extract_video_id_variants():
    assert sr.extract_video_id("https://www.youtube.com/watch?v=dQw4w9WgXcQ&t=10s") == "dQw4w9WgXcQ"
    assert sr.extract_video_id("https://youtu.be/dQw4w9WgXcQ") == "dQw4w9WgXcQ"
    assert sr.extract_video_id("youtube.com/shorts/dQw4w9WgXcQ") == "dQw4w9WgXcQ"
    assert sr.extract_video_id("dQw4w9WgXcQ") == "dQw4w9WgXcQ"
    assert sr.extract_video_id("https://example.com/watch?v=dQw4w9WgXcQ") is None
    assert sr.extract_video_id("") is None


def _html(tracks):
    return '<script>var x = {"captions":{"playerCaptionsTracklistRenderer":{"captionTracks":' + json.dumps(tracks) + ',"audioTracks":[]}}};</script>'


def test_parse_and_pick_tracks_prefers_manual_in_target_language():
    tracks = [
        {"baseUrl": "https://yt/tt?v=1&lang=en&kind=asr", "languageCode": "en", "kind": "asr", "name": {"simpleText": "English (auto)"}},
        {"baseUrl": "https://yt/tt?v=1&lang=zh", "languageCode": "zh-Hans", "name": {"simpleText": "Chinese"}},
        {"baseUrl": "https://yt/tt?v=1&lang=en", "languageCode": "en", "name": {"simpleText": "English"}},
    ]
    parsed = sr.parse_caption_tracks(_html(tracks))
    assert [t["lang"] for t in parsed] == ["en", "zh-Hans", "en"]
    assert sr.pick_track(parsed, "en")["base_url"].endswith("lang=en")
    assert sr.pick_track(parsed, "zh")["lang"] == "zh-Hans"
    assert sr.parse_caption_tracks("<html>nothing</html>") == []


def test_json3_to_text_and_cleanup():
    payload = {"events": [
        {"segs": [{"utf8": "Round 19, "}, {"utf8": "here we go!\n"}]},
        {"segs": [{"utf8": "[Music]"}]},
        {"segs": [{"utf8": "  ACE!  "}]},
    ]}
    text = sr.clean_reference_text(sr.json3_to_text(payload))
    assert text == "Round 19, here we go!\nACE!"


def test_reference_excerpt_picks_the_loud_part():
    calm = "the teams are setting up for the round. " * 120
    loud = "ONE! TWO! TRIPLE KILL! he is on fire! what a clutch! " * 30
    text = calm + loud + calm
    ex = sr.reference_excerpt(text, limit=800)
    assert len(ex) <= 800
    assert "TRIPLE KILL" in ex
    assert sr.reference_excerpt("short", limit=800) == "short"


def test_fetch_transcript_with_mocked_http():
    tracks = [{"baseUrl": "https://www.youtube.com/api/timedtext?v=abcdefghijk&lang=en", "languageCode": "en", "kind": "asr"}]
    tt = {"events": [{"segs": [{"utf8": "what a play by DJHB!"}]}]}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/watch":
            assert request.url.params.get("v") == "abcdefghijk"  # params= 曾把 v 覆盖掉
            return httpx.Response(200, text=_html(tracks))
        if request.url.path == "/api/timedtext":
            assert request.url.params.get("fmt") == "json3"
            return httpx.Response(200, json=tt)
        return httpx.Response(404)

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await sr.fetch_youtube_transcript("https://youtu.be/abcdefghijk", "en", client=client)

    got = asyncio.run(run())
    assert got == {"text": "what a play by DJHB!", "lang": "en", "auto": True, "video_id": "abcdefghijk"}


def test_fetch_transcript_errors_are_typed():
    def no_captions(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text="<html>no captions here</html>")

    def empty_tt(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/watch":
            return httpx.Response(200, text=_html([{"baseUrl": "https://www.youtube.com/api/timedtext?v=abcdefghijk", "languageCode": "en"}]))
        return httpx.Response(200, text="")

    async def run(handler, url="https://youtu.be/abcdefghijk"):
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await sr.fetch_youtube_transcript(url, "en", client=client)

    with pytest.raises(sr.StyleReferenceError) as e1:
        asyncio.run(run(no_captions))
    assert e1.value.code == "NO_CAPTIONS"
    with pytest.raises(sr.StyleReferenceError) as e2:
        asyncio.run(run(empty_tt))
    assert e2.value.code == "EMPTY_TRANSCRIPT"
    with pytest.raises(sr.StyleReferenceError) as e3:
        asyncio.run(run(no_captions, url="https://example.com/x"))
    assert e3.value.code == "INVALID_URL"


def test_prompt_embeds_reference_excerpt():
    p = select_system_prompt("en", "hype", "DJHB with the AWP! ONE! TWO! he is unstoppable!")
    assert "REFERENCE CAST" in p and "unstoppable" in p
    assert "REFERENCE CAST" not in select_system_prompt("en", "hype", "")
    assert "参考解说" in select_system_prompt("zh", "analyst", "三杀！太离谱了！")
