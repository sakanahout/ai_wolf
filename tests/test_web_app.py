import asyncio
import unittest
import uuid

import app as web_app


class WebAppTests(unittest.TestCase):
    def test_app_exposes_health_and_game_routes(self):
        paths = {route.path for route in web_app.app.routes}
        self.assertIn("/healthz", paths)
        self.assertIn("/api/games", paths)
        self.assertIn("/api/games/{game_id}/actions", paths)
        self.assertIn("/api/games/{game_id}/speak", paths)

    def test_ai_orchestrator_advances_only_until_human_turn(self):
        game_id = "integration-" + uuid.uuid4().hex[:8]
        names = ["玩家"] + [f"AI-{i}" for i in range(1, 8)]
        created = web_app.games.create(game_id, names, seed=29)
        web_app.games.engine.begin_night(web_app.games.games[game_id])
        original_client = web_app.ai.client
        web_app.ai.client = None
        try:
            asyncio.run(web_app.advance_ai(game_id))
            game = web_app.games.games[game_id]
            self.assertIsNotNone(game.phase)
            self.assertLess(game.round_number, 20)
        finally:
            web_app.ai.client = original_client
            web_app.games.games.pop(game_id, None)
            for token, identity in list(web_app.games.sessions.items()):
                if identity[0] == game_id:
                    web_app.games.sessions.pop(token, None)


if __name__ == "__main__":
    unittest.main()
