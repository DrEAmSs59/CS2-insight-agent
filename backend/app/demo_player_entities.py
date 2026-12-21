"""Read-only Demo controller/Pawn relationships, independent of capture backend."""


def network_entity_index(handle) -> int | None:
    # Demo network handles have 14 entry bits; live native handles have 15.
    if handle is None or int(handle) in (-1, 0xFFFFFF, 0xFFFFFFFF):
        return None
    return int(handle) & 0x3FFF


def live_player_entities(row) -> tuple[int, int] | None:
    if not row or not row.get("is_alive"):
        return None
    slot = network_entity_index(row.get("CCSPlayerPawn.m_hController"))
    pawn = row.get("entity_id")
    if (slot is None or not 1 <= slot <= 64 or pawn is None or not 0 < int(pawn) < 0x4000
            or network_entity_index(row.get("CCSPlayerController.m_hPlayerPawn")) != int(pawn)):
        return None
    return slot, int(pawn)


def renamed_player_accounts(parser, names):
    """Recover only unambiguous Steam accounts for old name-only requests."""
    wanted = {name.strip().casefold() for name in names if name and name.strip()}
    if not wanted or not hasattr(parser, "parse_event"):
        return {}
    events = parser.parse_event("player_changename")
    if hasattr(events, "to_dict"):
        events = events.to_dict(orient="list")
    if not events:
        return {}
    identities = {}
    for i, raw_id in enumerate(events.get("user_steamid", [])):
        steamid = str(raw_id or "")
        for field in ("oldname", "newname"):
            values = events.get(field, [])
            name = str(values[i] or "").strip().casefold() if i < len(values) else ""
            if name in wanted:
                identities.setdefault(name, set()).add(steamid)
    result = {}
    for name, ids in identities.items():
        if len(ids) != 1:
            raise ValueError(f"玩家 {name} 的改名记录涉及多个账号，请重新解析 Demo 并按 SteamID 选择")
        steamid = next(iter(ids))
        if steamid.isdigit() and steamid.startswith("7656") and len(steamid) == 17:
            result[name] = steamid
    return result


def check_renamed_player(rows, name, steamid):
    """Refuse a name-only lookup when another player now uses that alias."""
    key = name.strip().casefold()
    if any(str(row.get("name") or "").strip().casefold() == key
           and str(row.get("steamid") or "") != steamid for row in rows):
        raise ValueError(f"玩家 {name} 的昵称与改名记录存在冲突，请重新解析 Demo 并按 SteamID 选择")
