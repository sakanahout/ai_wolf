import unittest

from ai_controller import AIController


class AIControllerTests(unittest.TestCase):
    def test_fallback_selects_only_an_authorized_action(self):
        view = {"legal_actions": [{"type": "wolf_vote", "target_options": [2, 4]}]}
        decision = AIController.fallback_action(view)
        self.assertEqual(decision, {"action_type": "wolf_vote", "target_seat": 2})

    def test_fallback_prefers_safe_skip_when_available(self):
        view = {"legal_actions": [
            {"type": "witch_poison", "target_options": [1, 2]},
            {"type": "witch_skip"},
        ]}
        self.assertEqual(AIController.fallback_action(view),
                         {"action_type": "witch_skip", "target_seat": None})

    def test_fallback_rejects_empty_action_list(self):
        with self.assertRaises(Exception):
            AIController.fallback_action({"legal_actions": []})


if __name__ == "__main__":
    unittest.main()
