import unittest
from fastapi.testclient import TestClient
from app import app, GAMES
from engine import Game, Player

class ApiFlowTests(unittest.TestCase):
    def setUp(self):
        self.client=TestClient(app)
        GAMES.clear()

    def make_game(self, roles, phase="night"):
        players=[Player(i,f"Seat-{i+1}",i==7,roles[i]) for i in range(8)]
        game=Game("api-test",players,phase=phase)
        GAMES[game.game_id]=game
        return game

    def test_start_endpoint_hides_other_roles(self):
        response=self.client.post("/api/games",json={"name":"Test"})
        self.assertEqual(response.status_code,200)
        data=response.json()
        self.assertEqual(len(data["players"]),8)
        self.assertIn(data["you"]["role"],{"狼人","预言家","女巫","猎人","平民"})
        self.assertTrue(all("role" not in p and "team" not in p for p in data["players"]))

    def test_witch_gets_attack_preview_and_antidote_resolves(self):
        game=self.make_game(["狼人","狼人","预言家","猎人","平民","平民","平民","女巫"])
        state=self.client.get("/api/games/api-test").json()
        self.assertIsNotNone(state["night_victim"])
        victim=state["night_victim"]
        response=self.client.post("/api/games/api-test/night",json={"antidote":True})
        self.assertEqual(response.status_code,200)
        self.assertTrue(game.witch_antidote is False)
        self.assertTrue(game.player(victim).alive)
        self.assertEqual(game.phase,"dawn")

    def test_dawn_hides_roles_until_reveal_then_exposes_recap(self):
        game=self.make_game(["狼人","狼人","预言家","女巫","猎人","平民","平民","平民"])
        response=self.client.post("/api/games/api-test/night",json={"target":5})
        self.assertEqual(response.status_code,200)
        dawn=response.json()
        self.assertEqual(dawn["phase"],"dawn")
        self.assertNotIn("reveal",dawn)
        self.assertTrue(all("role" not in p for p in dawn["players"]))
        reveal=self.client.post("/api/games/api-test/reveal")
        self.assertEqual(reveal.status_code,200)
        data=reveal.json()
        self.assertEqual(data["phase"],"finished")
        self.assertEqual(len(data["reveal"]),8)
        self.assertIn("nights",data["recap"])
    def test_custom_board_is_rejected_in_first_milestone(self):
        board={"id":"test9","name":"九人测试","seats":9,"roles":{"狼人":2,"预言家":1,"女巫":1,"猎人":1,"平民":4}}
        response=self.client.post("/api/games",json={"name":"Test","board":board})
        self.assertEqual(response.status_code,400)

    def test_eliminated_human_can_advance_ai_game(self):
        game=self.make_game(["狼人","狼人","预言家","女巫","猎人","平民","平民","平民"],phase="day")
        game.players[7].alive=False
        response=self.client.post("/api/games/api-test/advance")
        self.assertEqual(response.status_code,200)
        self.assertEqual(game.phase,"vote")

    def test_pk_speech_moves_to_revote(self):
        game=self.make_game(["狼人","狼人","预言家","女巫","猎人","平民","平民","平民"],phase="pk_speech")
        game.pk_seats=[0,5]
        response=self.client.post("/api/games/api-test/pk-speak",json={"skip":True})
        self.assertEqual(response.status_code,200)
        self.assertEqual(game.phase,"vote")

if __name__=="__main__": unittest.main()
