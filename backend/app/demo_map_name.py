def _map_basename(raw: object) -> str:
    name = str(raw or "").strip().lower().replace("\\", "/").rsplit("/", 1)[-1]
    if name.endswith((".bsp", ".vpk")):
        name = name[:-4]
    return "" if name == "unknown" else name


def normalize_demo_map_name(raw: object) -> str:
    """Sky and replay selectors also accept short defusal-map labels."""
    name = _map_basename(raw)
    return f"de_{name}" if name and not name.startswith(("de_", "cs_", "ar_")) else name
