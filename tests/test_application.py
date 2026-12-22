import unittest

from application import ApplicationError, GameApplication
from core_engine import Phase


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


if __name__ == "__main__":
    unittest.main()
