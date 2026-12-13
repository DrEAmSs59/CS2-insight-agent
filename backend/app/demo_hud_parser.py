"""Single-build parser for the shared Panorama tracks."""

from __future__ import annotations

import copy
import json
import logging
import time

logger = logging.getLogger(__name__)

# parse_events scans the demo once for all names with the same projection.
# Requesting extra player fields for unrelated events changes their schemas.
_HUD_EVENTS = {
    (): (
        "round_start", "round_freeze_end", "round_end", "round_officially_ended",
        "bomb_planted", "bomb_defused", "bomb_exploded", "bomb_dropped", "bomb_pickup",
        "item_pickup", "player_sound", "weapon_fire", "weapon_reload", "player_jump",
        "player_footstep", "server_cvar", "player_death", "flashbang_detonate",
        "server_message", "player_hurt", "round_prestart", "round_announce_match_start",
        "begin_new_match",
    ),
    ("team_num",): ("player_death", "chat_message", "player_hurt"),
    ("last_place_name", "team_num"): (
        "grenade_thrown", "weapon_fire", "bomb_beginplant", "bomb_begindefuse",
    ),
}


def _key(name, args, kwargs):
    return json.dumps([name, args, kwargs], sort_keys=True, default=str)


class SharedDemoParser:
    """One build owns one parser and reuses identical metadata/event requests.

    Copies keep callers from mutating another consumer's event table. Large,
    distinct parse_ticks requests are deliberately not retained in this cache.
    """

    def __init__(self, path: str, parser=None):
        if parser is None:
            from demoparser2 import DemoParser
            parser = DemoParser(path)
        self.parser = parser
        self.cache = {}
        self.stats = {}
        self._attempted_groups = set()

    def _load_events(self, event, options):
        if options and (options.keys() != {"player"} or not options["player"]):
            return
        projection = tuple(options.get("player", ()))
        names = _HUD_EVENTS.get(projection, ())
        if event not in names or projection in self._attempted_groups:
            return
        self._attempted_groups.add(projection)
        batch = getattr(self.parser, "parse_events", None)
        if batch is None:
            return
        try:
            tables = dict(batch(list(names), **options))
        except Exception:
            # A producer may lack a projected column on one event. Let each
            # consumer apply its own existing error handling to scalar reads.
            logger.debug("HUD event batch unavailable for %s", projection, exc_info=True)
            return
        for name in names:
            # demoparser2 omits absent names in a batch and returns [] singly.
            self.cache[_key("parse_event", (name,), options)] = tables.get(name, [])

    def __getattr__(self, name):
        method = getattr(self.parser, name)
        if not callable(method):
            return method

        def call(*args, **kwargs):
            cached = name in {"parse_header", "parse_player_info", "parse_event", "list_game_events"}
            stat = self.stats.setdefault(name, dict(calls=0, cache_hits=0, seconds=0.0))
            stat["calls"] += 1
            started = time.perf_counter()
            try:
                if not cached:
                    return method(*args, **kwargs)
                key = _key(name, args, kwargs)
                if key in self.cache:
                    stat["cache_hits"] += 1
                    return copy.deepcopy(self.cache[key])
                if name == "parse_event" and len(args) == 1:
                    self._load_events(args[0], kwargs)
                    if key in self.cache:
                        return copy.deepcopy(self.cache[key])
                result = method(*args, **kwargs)
                self.cache[key] = copy.deepcopy(result)
                return result
            finally:
                stat["seconds"] += time.perf_counter() - started

        return call
