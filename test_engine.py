import unittest
import random

from engine import ROLE_COUNTS, Game, Player, new_game, validate_board

class GameEngineTests(unittest.TestCase):
    def test_new_game_has_exact_roles_and_human_at_last_seat(self):
        game=new_game("test","旅人",random.Random(4))
        self.assertEqual(len(game.players),8)
        self.assertEqual(game.players[7].name,"旅人")
        self.assertTrue(game.players[7].is_human)
        self.assertEqual({r:sum(p.role==r for p in game.players) for r in ROLE_COUNTS},ROLE_COUNTS)

    def test_public_projection_does_not_leak_other_roles(self):
        game=new_game("test",rng=random.Random(8))
        state=game.public_state(7)
        self.assertEqual(state["you"]["role"],game.players[7].role)
        for seat in state["players"]:
            self.assertNotIn("role",seat); self.assertNotIn("team",seat)
        if game.players[7].role=="狼人": self.assertIn("wolf_teammates",state)
        else: self.assertNotIn("wolf_teammates",state)

    def test_roles_revealed_only_after_game_finished(self):
        game=new_game("test",rng=random.Random(2))
        self.assertNotIn("reveal",game.public_state())
        for p in game.players:
            if p.role=="狼人":p.alive=False
        game.check_winner()
        self.assertEqual(game.phase,"finished")
        self.assertEqual(len(game.public_state()["reveal"]),8)

    def test_winner_conditions(self):
        players=[Player(i,str(i),i==7,"狼人" if i<2 else "平民") for i in range(8)]
        game=Game("test",players)
        self.assertIsNone(game.check_winner())
        players[0].alive=False; players[1].alive=False
        self.assertEqual(game.check_winner(),"好人阵营")

    def test_player_rejects_invalid_seat(self):
        game=new_game("test",rng=random.Random(1))
        with self.assertRaises(ValueError):game.player(8)

    def test_custom_board_is_data_driven_and_human_stays_last_seat(self):
        board={"id":"test_9","name":"九人测试","seats":9,"roles":{"狼人":2,"预言家":1,"女巫":1,"猎人":1,"平民":4}}
        game=new_game("custom","旅人",random.Random(10),board)
        self.assertEqual(len(game.players),9)
        self.assertEqual(game.players[-1].name,"旅人")
        self.assertTrue(game.players[-1].is_human)
        self.assertEqual(sum(p.role=="狼人" for p in game.players),2)

    def test_invalid_board_rejected(self):
        with self.assertRaises(ValueError):
            validate_board({"seats":8,"roles":{"狼人":2,"平民":2}})

if __name__=="__main__":unittest.main()
