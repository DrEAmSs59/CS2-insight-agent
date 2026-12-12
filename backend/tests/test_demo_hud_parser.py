from app.demo_hud_parser import SharedDemoParser


def test_shared_parser_reuses_identical_events_without_cross_consumer_mutation():
    class Parser:
        calls = 0
        def parse_event(self, name, **options):
            self.calls += 1
            return {"tick": [100], "name": [name]}
    parser = Parser()
    shared = SharedDemoParser("unused", parser)
    first = shared.parse_event("round_end")
    first["tick"].append(200)
    assert shared.parse_event("round_end")["tick"] == [100]
    shared.parse_event("round_start")
    shared.parse_event("round_end", player=["team_num"])
    assert parser.calls == 3
    assert shared.stats["parse_event"]["cache_hits"] == 1


def test_hud_parser_batches_only_matching_projections_and_keeps_tracks_isolated():
    calls = []

    class Parser:
        def parse_events(self, names, **options):
            calls.append((names, options))
            return [("player_death", {"tick": [12], "fields": list(options.get("player", []))})]

        def parse_event(self, name, **options):
            assert name == "player_blind" and options == {"other": ["blind_duration"]}
            return {"tick": [13]}

    shared = SharedDemoParser("unused", Parser())
    first = shared.parse_event("player_death")
    first["tick"].append(22)
    assert shared.parse_event("round_start") == []
    assert shared.parse_event("player_death") == {"tick": [12], "fields": []}
    assert shared.parse_event("player_death", player=["team_num"])["fields"] == ["team_num"]
    assert shared.parse_event("chat_message", player=["team_num"]) == []
    assert shared.parse_event("player_blind", other=["blind_duration"]) == {"tick": [13]}
    assert len(calls) == 2
    assert "round_start" in calls[0][0] and "round_start" not in calls[1][0]


def test_unsupported_event_batch_still_uses_individual_events():
    class Parser:
        batches = 0

        def parse_events(self, names, **options):
            self.batches += 1
            raise ValueError("unknown projected column")

        def parse_event(self, name, **options):
            return {"name": [name]}

    parser = Parser()
    shared = SharedDemoParser("unused", parser)
    assert shared.parse_event("player_death", player=["team_num"]) == {"name": ["player_death"]}
    assert shared.parse_event("player_hurt", player=["team_num"]) == {"name": ["player_hurt"]}
    assert parser.batches == 1
