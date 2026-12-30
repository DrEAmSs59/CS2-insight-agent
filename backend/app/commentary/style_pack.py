"""风格包目录：用户自己维护的解说资产仓库（如私有 GitHub 仓库 cs-caster-model 的本地克隆）。

目录约定（缺哪个就用内置的那份）：
    lessons/caster-lesson.<zh|en>.md   解说课：节奏规律与范例，附在系统提示后（取 ``` 围栏内的内容）
    prompts/system.<zh|en>.md          系统提示（取 ``` 围栏内的内容，须保留 {style} 占位）
    references/**/*.txt                真实解说文字稿，写词时取最「燃」的一截作为参考
    samples/approved_lines.jsonl       导出时追加：用户审过的词 + 片段事实（训练集）
"""
from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

logger = logging.getLogger(__name__)

MAX_REFERENCE_TOTAL_CHARS = 60000   # 语料合并后的上限（提示词里只会取一截摘录）
MAX_REFERENCE_FILES = 50
SAMPLES_FILE = Path("samples") / "approved_lines.jsonl"


@dataclass
class StylePack:
    root: Path
    lessons: dict[str, str] = field(default_factory=dict)        # lang -> text
    system_prompts: dict[str, str] = field(default_factory=dict)  # lang -> template with {style}
    reference_text: str = ""
    reference_files: list[str] = field(default_factory=list)

    @property
    def active(self) -> bool:
        return bool(self.lessons or self.system_prompts or self.reference_text)


def _fenced_or_whole(text: str) -> str:
    """markdown 里取第一个 ``` 围栏的内容；没有围栏就整篇去掉标题行。"""
    m = re.search(r"```[a-zA-Z]*\r?\n(.*?)\r?\n```", text, re.S)
    if m:
        return m.group(1).strip()
    lines = [ln for ln in text.splitlines() if not ln.lstrip().startswith("#")]
    return "\n".join(lines).strip()


def resolve_pack_dir(raw: Optional[str]) -> Optional[Path]:
    p = Path(str(raw or "").strip()).expanduser()
    if not str(p) or str(p) == ".":
        return None
    return p if p.is_dir() else None


def load_style_pack(raw_dir: Optional[str]) -> Optional[StylePack]:
    root = resolve_pack_dir(raw_dir)
    if root is None:
        return None
    pack = StylePack(root=root)
    for lang in ("zh", "en"):
        for sub, store in (("lessons/caster-lesson", pack.lessons), ("prompts/system", pack.system_prompts)):
            p = root / f"{sub}.{lang}.md"
            if p.is_file():
                try:
                    body = _fenced_or_whole(p.read_text(encoding="utf-8"))
                except OSError as exc:
                    logger.warning("style pack: cannot read %s: %s", p, exc)
                    continue
                if sub.startswith("prompts") and "{style}" not in body:
                    logger.warning("style pack: %s lacks {style} placeholder, ignored", p)
                    continue
                if body:
                    store[lang] = body
    refs_dir = root / "references"
    if refs_dir.is_dir():
        chunks: list[str] = []
        total = 0
        for p in sorted(refs_dir.rglob("*.txt"))[:MAX_REFERENCE_FILES]:
            try:
                t = p.read_text(encoding="utf-8", errors="replace").strip()
            except OSError as exc:
                logger.warning("style pack: cannot read %s: %s", p, exc)
                continue
            if not t:
                continue
            take = t[: max(0, MAX_REFERENCE_TOTAL_CHARS - total)]
            if not take:
                break
            chunks.append(take)
            total += len(take)
            pack.reference_files.append(str(p.relative_to(root)).replace("\\", "/"))
        pack.reference_text = "\n\n".join(chunks)
    return pack


def pack_status(raw_dir: Optional[str]) -> dict[str, Any]:
    """设置页用：目录是否存在、各类资产数量。"""
    raw = str(raw_dir or "").strip()
    root = resolve_pack_dir(raw)
    if root is None:
        return {"configured": bool(raw), "exists": False, "dir": raw}
    pack = load_style_pack(raw) or StylePack(root=root)
    samples = 0
    sp = root / SAMPLES_FILE
    if sp.is_file():
        try:
            samples = sum(1 for ln in sp.read_text(encoding="utf-8", errors="replace").splitlines() if ln.strip())
        except OSError:
            samples = 0
    return {
        "configured": True,
        "exists": True,
        "dir": str(root),
        "lessons": sorted(pack.lessons),
        "system_prompts": sorted(pack.system_prompts),
        "reference_files": len(pack.reference_files),
        "reference_chars": len(pack.reference_text),
        "samples": samples,
    }


def append_approved_sample(raw_dir: Optional[str], sample: dict[str, Any]) -> Optional[Path]:
    """把一条审过的解说词追加到 samples/approved_lines.jsonl；目录无效则静默跳过。"""
    root = resolve_pack_dir(raw_dir)
    if root is None:
        return None
    path = root / SAMPLES_FILE
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8", newline="\n") as fh:
            fh.write(json.dumps(sample, ensure_ascii=False) + "\n")
    except OSError as exc:
        logger.warning("style pack: cannot append sample to %s: %s", path, exc)
        return None
    return path


def build_sample(*, facts: Any, lines: list[Any], language: str, style: str, source: str) -> dict[str, Any]:
    """按 samples/SCHEMA.md 的格式组一条样本。"""
    markers: list[float] = []
    for m in getattr(facts, "kill_markers", None) or []:
        try:
            markers.append(round(float(m.get("video_sec")), 3))
        except (TypeError, ValueError, AttributeError):
            continue
    return {
        "id": f"{datetime.now(timezone.utc).astimezone().isoformat(timespec='seconds')}/{getattr(facts, 'clip_id', 0)}",
        "language": language,
        "style": style,
        "facts": {
            "map": getattr(facts, "map_name", ""),
            "round": getattr(facts, "round", None),
            "player": getattr(facts, "player", ""),
            "weapon": getattr(facts, "weapon", ""),
            "kill_count": getattr(facts, "kill_count", 0),
            "victims": list(getattr(facts, "victims", None) or []),
            "tags": list(getattr(facts, "tags", None) or []),
            "category": getattr(facts, "category", ""),
            "duration_sec": round(float(getattr(facts, "duration_sec", 0.0) or 0.0), 3),
            "kill_markers": markers,
        },
        "slots": [{"kind": ln.kind, "at_sec": ln.at_sec, "window_sec": ln.window_sec} for ln in lines],
        "lines": [ln.text for ln in lines],
        "source": source,
        "rating": None,
    }
