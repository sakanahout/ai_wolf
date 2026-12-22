import asyncio
import unittest
import uuid

import app as web_app
from fastapi.testclient import TestClient
from core_engine import Phase, Role
from ai_controller import AIController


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



    def test_orchestrator_handles_each_human_role_without_rule_bypass(self):
        original_client = web_app.ai.client
        web_app.ai.client = None
        try:
            for index, role in enumerate([Role.WOLF, Role.SEER, Role.WITCH, Role.HUNTER, Role.VILLAGER]):
                game_id = "role-flow-" + str(index) + "-" + uuid.uuid4().hex[:6]
                names = ["玩家"] + [f"AI-{i}" for i in range(1, 8)]
                created = web_app.games.create(game_id, names, seed=100 + index)
                game = web_app.games.games[game_id]
                old_role = game.player(0).role
                other = next((p for p in game.players if p.seat != 0 and p.role == role), game.player(1))
                other.role = old_role
                game.player(0).role = role
                web_app.games.engine.begin_night(game)
                asyncio.run(web_app.advance_ai(game_id))
                self.assertIsNotNone(game.phase)
                web_app.games.games.pop(game_id, None)
                for token, identity in list(web_app.games.sessions.items()):
                    if identity[0] == game_id:
                        web_app.games.sessions.pop(token, None)
        finally:
            web_app.ai.client = original_client


    def test_full_game_can_reach_winner_through_application_commands(self):
        game_id = "full-flow-" + uuid.uuid4().hex[:8]
        names = ["玩家"] + [f"AI-{i}" for i in range(1, 8)]
        created = web_app.games.create(game_id, names, seed=41)
        game = web_app.games.games[game_id]
        web_app.games.engine.begin_night(game)
        original_client = web_app.ai.client
        web_app.ai.client = None
        try:
            for _ in range(80):
                asyncio.run(web_app.advance_ai(game_id))
                if game.winner is not None:
                    break
                if game.phase.value == "day_speech" and game.speech_order[game.speech_cursor] == 0:
                    web_app.games.submit_speech(game_id, created["player_session"], "我根据公开信息作出判断。")
                    continue
                view = web_app.games.viewer_state(game_id, created["player_session"])
                if view["legal_actions"]:
                    decision = AIController.fallback_action(view)
                    web_app.games.submit_action(
                        game_id, created["player_session"], decision["action_type"],
                        decision.get("target_seat"), "full-flow-" + str(_)
                    )
            self.assertIsNotNone(game.winner)
        finally:
            web_app.ai.client = original_client
            web_app.games.games.pop(game_id, None)
            for token, identity in list(web_app.games.sessions.items()):
                if identity[0] == game_id:
                    web_app.games.sessions.pop(token, None)


    def test_http_game_creation_and_session_scoped_state(self):
        client = TestClient(web_app.app)
        created = client.post("/api/games", json={"name": "验收玩家"})
        self.assertEqual(created.status_code, 200)
        payload = created.json()
        self.assertIn("player_session", payload)
        self.assertEqual(len(payload["players"]), 8)
        state = client.get(
            "/api/games/" + payload["game_id"],
            headers={"X-Player-Session": payload["player_session"]},
        )
        self.assertEqual(state.status_code, 200)
        for player in state.json()["players"]:
            if player["alive"] and not player["is_you"]:
                self.assertIsNone(player["role"])
        denied = client.get("/api/games/" + payload["game_id"])
        self.assertEqual(denied.status_code, 400)
        game = web_app.games.games[payload["game_id"]]
        for player in game.players:
            player.alive = True
        game.winner = None
        game.phase = Phase.MORNING
        web_app.games.engine.begin_day_speech(game)
        game.speech_order = [0]
        game.speech_cursor = 0
        spoken = client.post(
            "/api/games/" + payload["game_id"] + "/speak",
            json={"content": "我根据公开信息作出判断。"},
            headers={"X-Player-Session": payload["player_session"]},
        )
        self.assertEqual(spoken.status_code, 200, spoken.text)
        self.assertEqual(spoken.json()["phase"], "day_vote")

if __name__ == "__main__":
    unittest.main()
