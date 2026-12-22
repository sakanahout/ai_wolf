import asyncio
import unittest
import uuid
from unittest.mock import AsyncMock, patch

import app as web_app
from application import GameApplication
from core_engine import Phase, create_game


class V1SpecRegressionTests(unittest.TestCase):
    def test_public_projection_never_reveals_another_players_role_after_death(self):
        app = GameApplication()
        created = app.create("privacy-regression", [f"Seat-{i}" for i in range(8)], seed=17)
        game = app.games["privacy-regression"]
        other = game.player(1)
        other.alive = False
        state = app.viewer_state("privacy-regression", created["player_session"])
        self.assertIsNone(state["players"][1]["role"])
        ai_view = app.ai_view("privacy-regression", 2)
        self.assertIsNone(ai_view["players"][1]["role"])

    def test_human_speech_limit_is_60_characters(self):
        game = create_game("speech-limit", [f"Seat-{i}" for i in range(8)], seed=5)
        game.phase = Phase.DAY_SPEECH
        game.speech_order = [0]
        with self.assertRaisesRegex(ValueError, "60"):
            web_app.games.engine.submit_speech(game, 0, "甲" * 61)
        web_app.games.engine.submit_speech(game, 0, "甲" * 60)
        self.assertEqual(len(game.speeches[0]["content"]), 60)

    def test_speaking_order_contains_each_living_seat_once(self):
        game = create_game("speech-order", [f"Seat-{i}" for i in range(8)], seed=19)
        game.phase = Phase.MORNING
        web_app.games.engine.begin_day_speech(game)
        self.assertEqual(sorted(game.speech_order), sorted(p.seat for p in game.living()))
        self.assertEqual(len(game.speech_order), len(set(game.speech_order)))

    def test_ai_speaks_before_a_later_human_turn_then_pauses(self):
        game_id = "speech-scheduler-" + uuid.uuid4().hex[:8]
        names = ["Human"] + [f"AI-{i}" for i in range(1, 8)]
        created = web_app.games.create(game_id, names, seed=23)
        game = web_app.games.games[game_id]
        game.phase = Phase.DAY_SPEECH
        game.speech_order = [1, 0, 2]
        game.speech_cursor = 0
        with patch.object(web_app.ai, "generate_speech", new=AsyncMock(return_value="AI先发言。")):
            asyncio.run(web_app.advance_ai(game_id))
        self.assertEqual([item["seat"] for item in game.speeches], [1])
        self.assertEqual(game.speech_cursor, 1)
        self.assertEqual(game.speech_order[game.speech_cursor], 0)
        web_app.games.games.pop(game_id, None)
        for token, identity in list(web_app.games.sessions.items()):
            if identity[0] == game_id:
                web_app.games.sessions.pop(token, None)


    def test_human_is_displayed_as_seat_seven_and_ai_seats_are_shuffled_by_server(self):
        app = GameApplication()
        created = app.create("seat-seven-regression", [f"Seat-{i}" for i in range(8)], human_seat=0, seed=31)
        state = app.viewer_state("seat-seven-regression", created["player_session"])
        self.assertEqual(state["you"]["display_seat"], 7)
        self.assertEqual(next(p for p in state["players"] if p["is_you"])["display_seat"], 7)
        self.assertEqual(sorted(p["display_seat"] for p in state["players"]), list(range(1, 9)))


if __name__ == "__main__":
    unittest.main()
