import unittest

from application import ApplicationError, GameApplication
from core_engine import Phase, Role


class GameApplicationTests(unittest.TestCase):
    def setUp(self):
        self.app = GameApplication()
        self.created = self.app.create(
            "app-test", [f"Seat-{i}" for i in range(8)], seed=13
        )
        self.session = self.created["player_session"]
        self.game = self.app.games["app-test"]

    def test_viewer_projection_redacts_other_living_roles(self):
        state = self.app.viewer_state("app-test", self.session)
        self.assertIsNotNone(state["you"]["role"])
        for player in state["players"]:
            if not player["is_you"] and player["alive"]:
                self.assertIsNone(player["role"])

    def test_session_cannot_access_another_game(self):
        with self.assertRaises(ApplicationError) as ctx:
            self.app.viewer_state("different-game", self.session)
        self.assertEqual(ctx.exception.code, "SESSION_INVALID")

    def test_action_uses_authenticated_seat_and_idempotency(self):
        self.game.phase = Phase.DAY_VOTE
        result = self.app.submit_action(
            "app-test", self.session, "abstain", None, "vote-once"
        )
        replay = self.app.submit_action(
            "app-test", self.session, "abstain", None, "vote-once"
        )
        self.assertEqual(result, replay)
        self.assertIn(0, self.game.votes)
        with self.assertRaises(ApplicationError):
            self.app.submit_action(
                "app-test", self.session, "abstain", None, "vote-twice"
            )

    def test_illegal_action_is_rejected_before_engine_mutation(self):
        self.game.phase = Phase.MORNING
        before = list(self.game.events)
        with self.assertRaises(ApplicationError) as ctx:
            self.app.submit_action(
                "app-test", self.session, "wolf_vote", 1, "bad-action"
            )
        self.assertEqual(ctx.exception.code, "ACTION_NOT_ALLOWED")
        self.assertEqual(before, self.game.events)

    def test_idempotency_key_cannot_be_reused_for_different_action(self):
        self.game.phase = Phase.DAY_VOTE
        self.app.submit_action(
            "app-test", self.session, "abstain", None, "same-key"
        )
        with self.assertRaises(ApplicationError) as ctx:
            self.app.submit_action(
                "app-test", self.session, "vote", 1, "same-key"
            )
        self.assertEqual(ctx.exception.code, "IDEMPOTENCY_KEY_REUSED")

    def test_private_events_are_not_in_viewer_public_event_stream(self):
        self.game.private_events.append({
            "type": "seer_result", "viewer": 3, "target": 5,
            "result": "狼人阵营",
        })
        state = self.app.viewer_state("app-test", self.session)
        self.assertNotIn("private_events", state)
        self.assertNotIn("seer_result", str(state["events"]))

    def test_ai_view_only_exposes_its_own_role_and_authorized_information(self):
        seat = next(p.seat for p in self.game.players if p.role.value == "预言家")
        view = self.app.ai_view("app-test", seat)
        self.assertEqual(view["you"]["role"], "预言家")
        for player in view["players"]:
            if player["seat"] != seat and player["alive"]:
                self.assertIsNone(player["role"])
        self.assertEqual(view["wolf_teammates"], [])



    def test_ai_action_interface_rejects_human_seat(self):
        with self.assertRaises(ApplicationError) as ctx:
            self.app.submit_ai_action("app-test", 0, "abstain")
        self.assertEqual(ctx.exception.code, "AI_SEAT_REQUIRED")

    def test_ai_action_must_be_in_authorized_legal_action_projection(self):
        wolf = next(p for p in self.game.players if p.role.value == "狼人")
        target = next(p for p in self.game.players if p.alive and p.role.value != "狼人")
        self.game.phase = Phase.NIGHT_WOLF
        result = self.app.submit_ai_action("app-test", wolf.seat, "wolf_vote", target.seat)
        self.assertTrue(result["accepted"])
        with self.assertRaises(ApplicationError) as ctx:
            self.app.submit_ai_action("app-test", wolf.seat, "seer_check", target.seat)
        self.assertEqual(ctx.exception.code, "ACTION_NOT_ALLOWED")

    def test_authenticated_speech_submission_uses_session_seat(self):
        self.game.phase = Phase.MORNING
        self.app.start_day_speech("app-test")
        self.game.speech_order = [0]
        self.game.speech_cursor = 0
        result = self.app.submit_speech("app-test", self.session, "我先陈述观察。")
        self.assertTrue(result["accepted"])
        self.assertEqual(self.game.speeches[0]["seat"], 0)


    def test_dead_human_hunter_receives_only_pending_hunter_actions(self):
        hunter = self.game.player(0)
        hunter.role = Role.HUNTER
        hunter.alive = False
        self.game.phase = Phase.HUNTER_RESOLUTION
        self.game.pending_hunter = 0
        state = self.app.viewer_state("app-test", self.session)
        self.assertEqual({a["type"] for a in state["legal_actions"]},
                         {"hunter_shot", "hunter_skip"})
        target = next(p.seat for p in self.game.living())
        result = self.app.submit_action(
            "app-test", self.session, "hunter_shot", target, "hunter-action"
        )
        self.assertTrue(result["accepted"])


    def test_wolf_victim_is_visible_only_to_witch_during_witch_phase(self):
        self.game.player(0).role = Role.WITCH
        self.game.phase = Phase.NIGHT_WITCH
        self.game.wolf_target = 3
        witch_view = self.app.viewer_state("app-test", self.session)
        self.assertEqual(witch_view["witch_victim"], 3)
        villager = next(p for p in self.game.players if p.role == Role.VILLAGER)
        villager_view = self.app.ai_view("app-test", villager.seat)
        self.assertIsNone(villager_view["witch_victim"])

if __name__ == "__main__":
    unittest.main()
