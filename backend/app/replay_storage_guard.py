"""Coordinate in-process replay readers, parser subprocesses and storage maintenance."""
from contextlib import contextmanager
from threading import RLock
from fastapi import HTTPException, Request

_lock = RLock()
_readers = 0
_mutating = False


@contextmanager
def replay_access():
    global _readers
    with _lock:
        if _mutating:
            raise HTTPException(409, "回放缓存正在迁移或清理，请稍后重试")
        _readers += 1
    try:
        yield
    finally:
        with _lock:
            _readers -= 1


@contextmanager
def replay_maintenance():
    global _mutating
    with _lock:
        if _mutating or _readers:
            raise HTTPException(409, "回放正在读取或解析，请停止预览并稍后重试")
        _mutating = True
    try:
        yield
    finally:
        with _lock:
            _mutating = False


async def replay_request(request: Request):
    if "/storage" in request.url.path or request.url.path.startswith("/api/demo/replay/cache"):
        yield
    else:
        with replay_access():
            yield
