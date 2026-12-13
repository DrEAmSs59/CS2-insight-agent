"""Text sort keys for the library's Chinese filename and map ordering."""

import sys

if sys.platform == "win32":
    import ctypes

    # Windows NLS provides Chinese pinyin keys without changing the process locale.
    _sort_key_flag = 0x00000400  # LCMAP_SORTKEY
    _map_string = ctypes.WinDLL("kernel32", use_last_error=True).LCMapStringEx
    _map_string.argtypes = (
        ctypes.c_wchar_p, ctypes.c_uint32, ctypes.c_wchar_p, ctypes.c_int,
        ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_ssize_t,
    )
    _map_string.restype = ctypes.c_int

    def library_text_sort_key(value: str | None) -> bytes:
        if not value:
            return b""
        length = _map_string("zh-CN", _sort_key_flag, value, -1, None, 0, None, None, 0)
        if not length:
            raise ctypes.WinError(ctypes.get_last_error())
        key = ctypes.create_string_buffer(length)
        if not _map_string("zh-CN", _sort_key_flag, value, -1, key, length, None, None, 0):
            raise ctypes.WinError(ctypes.get_last_error())
        return key.raw

else:
    def library_text_sort_key(value: str | None) -> bytes:
        return (value or "").casefold().encode("utf-8")
