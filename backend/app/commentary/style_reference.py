"""解说风格参考：从 YouTube 链接拉取字幕，或由用户直接粘贴一段解说文本。

只做「正常浏览器打开观看页」这一种抓取方式：观看页里带有 captionTracks（含自动字幕），
再去取对应的 timedtext。YouTube 并不保证这条路总是通的（没有字幕、地区限制、风控时
会返回空内容），拿不到就明确报错，让用户改为粘贴文本。
"""
from __future__ import annotations

import json
import re
from typing import Any, Optional
from urllib.parse import parse_qs, urlparse

import httpx

MAX_REFERENCE_CHARS = 12000   # 保存到配置里的上限
PROMPT_EXCERPT_CHARS = 2600   # 塞进提示词的摘录长度

_BROWSER_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36",
    "Accept-Language": "en-US,en;q=0.9,zh-CN;q=0.8",
    # 没有这个 Accept，YouTube 会把观看页 301 到首页
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
}


class StyleReferenceError(Exception):
    def __init__(self, code: str, detail: str = ""):
        super().__init__(f"{code}: {detail}" if detail else code)
        self.code = code
        self.detail = detail


def extract_video_id(url: str) -> Optional[str]:
    raw = (url or "").strip()
    if not raw:
        return None
    if re.fullmatch(r"[A-Za-z0-9_-]{11}", raw):
        return raw
    if "://" not in raw:
        raw = "https://" + raw
    try:
        parsed = urlparse(raw)
    except ValueError:
        return None
    host = (parsed.hostname or "").lower()
    path = parsed.path or ""
    vid: Optional[str] = None
    if host in ("youtu.be", "www.youtu.be"):
        vid = path.strip("/").split("/")[0]
    elif host.endswith("youtube.com") or host.endswith("youtube-nocookie.com"):
        if path == "/watch":
            vid = (parse_qs(parsed.query).get("v") or [""])[0]
        else:
            m = re.match(r"^/(?:shorts|embed|live|v)/([A-Za-z0-9_-]{11})", path)
            if m:
                vid = m.group(1)
    if vid and re.fullmatch(r"[A-Za-z0-9_-]{11}", vid):
        return vid
    return None


def parse_caption_tracks(html: str) -> list[dict[str, Any]]:
    """从观看页 HTML 里取 captionTracks；取不到返回空列表。"""
    m = re.search(r'"captionTracks":(\[.*?\])\s*,\s*"', html or "", re.S)
    if not m:
        return []
    try:
        tracks = json.loads(m.group(1))
    except json.JSONDecodeError:
        return []
    out: list[dict[str, Any]] = []
    for t in tracks if isinstance(tracks, list) else []:
        if not isinstance(t, dict) or not t.get("baseUrl"):
            continue
        out.append({
            "base_url": str(t["baseUrl"]),
            "lang": str(t.get("languageCode") or ""),
            "auto": str(t.get("kind") or "") == "asr",
            "name": str((t.get("name") or {}).get("simpleText") or ""),
        })
    return out


def pick_track(tracks: list[dict[str, Any]], language: str) -> Optional[dict[str, Any]]:
    """优先：目标语言的人工字幕 > 目标语言自动字幕 > 任意人工字幕 > 任意字幕。"""
    if not tracks:
        return None
    want = "zh" if (language or "").lower().startswith("zh") else "en" if language else ""

    def score(t: dict[str, Any]) -> tuple[int, int]:
        lang_ok = 1 if want and t["lang"].lower().startswith(want) else 0
        return (lang_ok, 0 if t["auto"] else 1)

    return max(tracks, key=score)


def json3_to_text(payload: Any) -> str:
    """timedtext json3 → 纯文本；按事件分段，去掉换行和多余空白。"""
    if isinstance(payload, (str, bytes)):
        try:
            payload = json.loads(payload)
        except (json.JSONDecodeError, UnicodeDecodeError):
            return ""
    events = payload.get("events") if isinstance(payload, dict) else None
    pieces: list[str] = []
    for ev in events or []:
        segs = ev.get("segs") if isinstance(ev, dict) else None
        if not segs:
            continue
        text = "".join(str(s.get("utf8") or "") for s in segs if isinstance(s, dict))
        text = re.sub(r"\s+", " ", text).strip()
        if text:
            pieces.append(text)
    return "\n".join(pieces)


def clean_reference_text(text: str, limit: int = MAX_REFERENCE_CHARS) -> str:
    t = (text or "").replace("\r", "")
    t = re.sub(r"\[(?:music|applause|laughter|音乐|掌声|笑声)\]", " ", t, flags=re.I)
    t = re.sub(r"[ \t]+", " ", t)
    t = re.sub(r"[ \t]*\n[ \t\n]*", "\n", t).strip()
    return t[:limit]


_EXCITE = re.compile(r"[!！]|\b(ace|kill|clutch|wow|oh my|unbelievable|insane|no way)\b|杀|天哪|不可思议|漂亮|离谱", re.I)


def _split_units(text: str) -> list[str]:
    """按行 / 句切成小段（字幕文本通常一行一句或没有标点）。"""
    units: list[str] = []
    for raw_line in (text or "").splitlines():
        line = raw_line.strip()
        if not line:
            continue
        # 太长的一行再按句末标点切一刀
        pieces = re.split(r"(?<=[。！？!?.])\s+", line) if len(line) > 240 else [line]
        units.extend(pc.strip() for pc in pieces if pc.strip())
    return units


def reference_excerpt(text: str, limit: int = PROMPT_EXCERPT_CHARS, keywords: Optional[list[str]] = None) -> str:
    """从整段字幕里挑一截塞进提示词。

    给了 ``keywords``（残局 / eco / 赛点 / AWP……）就做情境检索：按滑动窗口统计关键词命中，
    挑最相关的几段拼起来；没给就退回老办法——挑感叹 / 关键词密度最高的一截。"""
    t = (text or "").strip()
    if len(t) <= limit:
        return t
    kws = [k.strip().lower() for k in (keywords or []) if k and k.strip()]
    if kws:
        units = _split_units(t)
        if len(units) >= 4:
            # 窗口：连续 3 个小段；分数 = 关键词命中（去重）×3 + 感叹词密度
            win = 3
            scored: list[tuple[float, int]] = []
            for i in range(0, len(units) - win + 1):
                chunk = " ".join(units[i:i + win])
                low = chunk.lower()
                hits = sum(1 for k in set(kws) if k in low)
                score = hits * 3.0 + min(3, len(_EXCITE.findall(chunk))) * 0.5
                if score > 0:
                    scored.append((score, i))
            scored.sort(key=lambda x: (-x[0], x[1]))
            picked: list[int] = []
            for _, i in scored:
                if any(abs(i - j) < win for j in picked):
                    continue
                picked.append(i)
                if len(picked) >= 4:
                    break
            if picked:
                out: list[str] = []
                total = 0
                for i in sorted(picked):
                    chunk = " ".join(units[i:i + win]).strip()
                    if total + len(chunk) > limit and out:
                        break
                    out.append(chunk[:limit])
                    total += len(chunk)
                if out:
                    return "\n…\n".join(out).strip()
    step = max(200, limit // 4)
    best_start, best_score = 0, -1
    for start in range(0, len(t) - limit + 1, step):
        chunk = t[start:start + limit]
        score = len(_EXCITE.findall(chunk))
        if score > best_score:
            best_start, best_score = start, score
    chunk = t[best_start:best_start + limit]
    # 两头裁到词/句边界
    head = re.search(r"[\s。！？!?.]", chunk[:120])
    if head and best_start > 0:
        chunk = chunk[head.end():]
    tail = max(chunk.rfind(ch) for ch in "。！？!?.\n")
    if tail > limit // 2:
        chunk = chunk[: tail + 1]
    return chunk.strip()


async def fetch_youtube_transcript(
    url: str,
    language: str = "",
    *,
    client: Optional[httpx.AsyncClient] = None,
    timeout: float = 25.0,
) -> dict[str, Any]:
    """返回 {"text", "lang", "auto", "video_id"}；失败抛 StyleReferenceError。"""
    vid = extract_video_id(url)
    if not vid:
        raise StyleReferenceError("INVALID_URL", "不是可识别的 YouTube 链接")
    own = client is None
    if own:
        from ..tls import public_ssl_context

        client = httpx.AsyncClient(verify=public_ssl_context(), timeout=timeout, headers=_BROWSER_HEADERS, follow_redirects=True)
    assert client is not None
    try:
        try:
            # 不要用 params=：httpx 会用它替换掉整个查询串，v= 就丢了
            page = await client.get(f"https://www.youtube.com/watch?v={vid}&hl=en")
        except httpx.HTTPError as exc:
            raise StyleReferenceError("FETCH_FAILED", str(exc)[:200]) from exc
        if page.status_code != 200:
            raise StyleReferenceError("FETCH_FAILED", f"watch page HTTP {page.status_code}")
        tracks = parse_caption_tracks(page.text)
        track = pick_track(tracks, language)
        if not track:
            raise StyleReferenceError("NO_CAPTIONS", "这条视频没有字幕（含自动字幕）")
        sep = "&" if "?" in track["base_url"] else "?"
        try:
            tt = await client.get(track["base_url"] + sep + "fmt=json3")
        except httpx.HTTPError as exc:
            raise StyleReferenceError("FETCH_FAILED", str(exc)[:200]) from exc
        text = clean_reference_text(json3_to_text(tt.text)) if tt.status_code == 200 else ""
        if not text:
            raise StyleReferenceError("EMPTY_TRANSCRIPT", "YouTube 没有返回字幕内容（它对非登录的请求经常返回空）。请在视频页点「…更多 → 显示文字稿」，全选复制后粘贴到下方文本框")
        return {"text": text, "lang": track["lang"], "auto": track["auto"], "video_id": vid}
    finally:
        if own:
            await client.aclose()
