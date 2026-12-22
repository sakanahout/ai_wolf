import unittest

from core_engine import (
    Action, BoardConfig, CLASSIC_8, Phase, Role, RuleEngine,
    RulesConfig, create_game,
)


class CoreEngineTests(unittest.TestCase):
    def setUp(self):
        self.engine = RuleEngine()
        self.names = [f"Seat-{i}" for i in range(8)]
        self.game = create_game("test", self.names, seed=7)

    def test_classic_board_has_eight_roles(self):
        CLASSIC_8.validate()
        self.assertEqual(sum(CLASSIC_8.role_counts.values()), 8)
        self.assertEqual(len(self.game.players), 8)

    def test_seat_zero_is_valid(self):
        self.assertEqual(self.game.player(0).seat, 0)

    def test_role_deck_matches_configuration(self):
        roles = [p.role for p in self.game.players]
        for role, count in CLASSIC_8.role_counts.items():
            self.assertEqual(roles.count(role), count)

    def test_board_rejects_mismatched_role_count(self):
        board = BoardConfig("bad", 8, {Role.WOLF: 2, Role.VILLAGER: 2})
        with self.assertRaises(ValueError):
            board.validate()

    def test_dead_player_cannot_vote(self):
        voter = self.game.players[0]
        voter.alive = False
        self.game.phase = Phase.DAY_VOTE
        with self.assertRaises(ValueError):
            self.engine.cast_vote(self.game, Action(0, "abstain"))

    def test_vote_rejects_self_target(self):
        self.game.phase = Phase.DAY_VOTE
        with self.assertRaises(ValueError):
            self.engine.cast_vote(self.game, Action(0, "vote", 0))

    def test_vote_rejects_duplicate_submission(self):
        self.game.phase = Phase.DAY_VOTE
        self.engine.cast_vote(self.game, Action(0, "abstain"))
        with self.assertRaises(ValueError):
            self.engine.cast_vote(self.game, Action(0, "abstain"))

    def test_seer_cannot_act_as_another_role(self):
        seer = next(p for p in self.game.players if p.role == Role.SEER)
        target = next(p for p in self.game.players if p.seat != seer.seat)
        self.game.phase = Phase.NIGHT_SEER
        result = self.engine.seer_check(self.game, Action(seer.seat, "seer_check", target.seat))
        self.assertIn(result, {"狼人阵营", "好人阵营"})

    def test_seer_result_is_not_written_to_public_events(self):
        seer = next(p for p in self.game.players if p.role == Role.SEER)
        target = next(p for p in self.game.players if p.seat != seer.seat)
        self.game.phase = Phase.NIGHT_SEER
        self.engine.seer_check(self.game, Action(seer.seat, "seer_check", target.seat))
        self.assertFalse(any(e["type"] == "seer_result" for e in self.game.events))
        self.assertTrue(any(e["type"] == "seer_result" for e in self.game.private_events))

    def test_wolf_cannot_attack_teammate(self):
        wolves = [p for p in self.game.players if p.role == Role.WOLF]
        self.game.phase = Phase.NIGHT_WOLF
        with self.assertRaises(ValueError):
            self.engine.wolf_vote(self.game, Action(wolves[0].seat, "wolf_vote", wolves[1].seat))

    def test_witch_potion_charges_are_one_use(self):
        witch = next(p for p in self.game.players if p.role == Role.WITCH)
        target = next(p for p in self.game.players if p.seat != witch.seat)
        self.game.phase = Phase.NIGHT_WITCH
        self.game.wolf_target = target.seat
        self.engine.witch_action(self.game, Action(witch.seat, "witch_poison", target.seat))
        with self.assertRaises(ValueError):
            self.engine.witch_action(self.game, Action(witch.seat, "witch_poison", target.seat))

    def test_wolves_win_at_parity(self):
        for p in self.game.players:
            p.alive = p.role == Role.WOLF or p.seat == next(
                x.seat for x in self.game.players if x.role != Role.WOLF
            )
        self.assertEqual(self.engine.check_winner(self.game), "狼人阵营")
        self.assertEqual(self.game.phase, Phase.FINISHED)

    def test_good_side_wins_when_last_wolf_dies(self):
        for p in self.game.players:
            if p.role == Role.WOLF:
                p.alive = False
        self.assertEqual(self.engine.check_winner(self.game), "好人阵营")


    def test_wolf_can_submit_only_one_attack_vote_per_round(self):
        wolves = [p for p in self.game.players if p.role == Role.WOLF]
        target = next(p for p in self.game.players if p.role != Role.WOLF)
        self.game.phase = Phase.NIGHT_WOLF
        self.engine.wolf_vote(self.game, Action(wolves[0].seat, "wolf_vote", target.seat))
        another_target = next(p for p in self.game.players
                              if p.role != Role.WOLF and p.seat != target.seat)
        with self.assertRaises(ValueError):
            self.engine.wolf_vote(self.game, Action(wolves[0].seat, "wolf_vote", another_target.seat))

    def test_seer_can_check_only_once_per_round(self):
        seer = next(p for p in self.game.players if p.role == Role.SEER)
        targets = [p for p in self.game.players if p.seat != seer.seat][:2]
        self.game.phase = Phase.NIGHT_SEER
        self.engine.seer_check(self.game, Action(seer.seat, "seer_check", targets[0].seat))
        self.game.phase = Phase.NIGHT_SEER
        with self.assertRaises(ValueError):
            self.engine.seer_check(self.game, Action(seer.seat, "seer_check", targets[1].seat))

    def test_begin_night_advances_round_after_first_round(self):
        self.game.phase = Phase.MORNING
        self.game.round_number = 1
        self.engine.begin_night(self.game)
        self.assertEqual(self.game.round_number, 2)

    def test_vote_resolution_requires_every_living_player(self):
        self.game.phase = Phase.DAY_VOTE
        self.game.votes[0] = None
        with self.assertRaises(ValueError):
            self.engine.resolve_vote(self.game)

    def test_tie_revote_is_restricted_to_tied_candidates_and_closes(self):
        self.game.rules = RulesConfig(tie_policy="revote")
        self.game.phase = Phase.DAY_VOTE
        first, second = 6, 7
        for seat in range(3):
            self.engine.cast_vote(self.game, Action(seat, "vote", first))
        for seat in range(3, 6):
            self.engine.cast_vote(self.game, Action(seat, "vote", second))
        self.engine.cast_vote(self.game, Action(6, "abstain"))
        self.engine.cast_vote(self.game, Action(7, "abstain"))
        self.assertEqual(self.game.phase, Phase.TIE_RESOLUTION)
        self.assertEqual(self.game.tied_candidates, [first, second])
        with self.assertRaises(ValueError):
            self.engine.cast_vote(self.game, Action(0, "vote", 1))
        for seat in range(3):
            self.engine.cast_vote(self.game, Action(seat, "vote", first))
        for seat in range(3, 6):
            self.engine.cast_vote(self.game, Action(seat, "vote", second))
        self.engine.cast_vote(self.game, Action(6, "abstain"))
        self.engine.cast_vote(self.game, Action(7, "abstain"))
        self.assertEqual(self.game.phase, Phase.TIE_RESOLUTION)
        for seat in range(3):
            self.engine.cast_vote(self.game, Action(seat, "vote", first))
        for seat in range(3, 6):
            self.engine.cast_vote(self.game, Action(seat, "vote", second))
        self.engine.cast_vote(self.game, Action(6, "abstain"))
        self.engine.cast_vote(self.game, Action(7, "abstain"))
        self.assertEqual(self.game.phase, Phase.NIGHT_WOLF)
        self.assertEqual(self.game.round_number, 2)
        self.assertEqual(self.game.tied_candidates, [])



    def test_begin_night_enters_guard_phase_when_guard_is_alive(self):
        guard = self.game.players[0]
        guard.role = Role.GUARD
        self.game.phase = Phase.MORNING
        self.engine.begin_night(self.game)
        self.assertEqual(self.game.phase, Phase.NIGHT_GUARD)

    def test_guard_can_protect_self_and_protection_blocks_wolf_death(self):
        guard = self.game.players[0]
        guard.role = Role.GUARD
        target = guard
        self.game.phase = Phase.NIGHT_GUARD
        self.engine.guard_action(
            self.game, Action(guard.seat, "guard_protect", target.seat)
        )
        self.assertEqual(self.game.phase, Phase.NIGHT_WOLF)
        self.game.wolf_target = target.seat
        self.game.phase = Phase.NIGHT_RESOLUTION
        deaths = self.engine.resolve_night(self.game)
        self.assertNotIn(target.seat, deaths)
        self.assertTrue(target.alive)

    def test_guard_cannot_protect_same_player_on_consecutive_nights(self):
        guard = self.game.players[0]
        guard.role = Role.GUARD
        target = self.game.players[1]
        guard.last_guard_target = target.seat
        self.game.phase = Phase.NIGHT_GUARD
        with self.assertRaises(ValueError):
            self.engine.guard_action(
                self.game, Action(guard.seat, "guard_protect", target.seat)
            )

    def test_non_guard_cannot_use_guard_skill(self):
        non_guard = next(p for p in self.game.players if p.role != Role.GUARD)
        self.game.phase = Phase.NIGHT_GUARD
        with self.assertRaises(ValueError):
            self.engine.guard_action(
                self.game, Action(non_guard.seat, "guard_protect", 0)
            )

    def test_guard_skip_advances_to_wolf_phase(self):
        guard = self.game.players[0]
        guard.role = Role.GUARD
        self.game.phase = Phase.NIGHT_GUARD
        self.engine.guard_action(self.game, Action(guard.seat, "guard_skip"))
        self.assertEqual(self.game.phase, Phase.NIGHT_WOLF)


    def test_witch_can_use_both_potions_in_one_night_when_enabled(self):
        self.game.rules = RulesConfig(witch_can_use_both_potions_same_night=True)
        witch = self.game.players[0]
        witch.role = Role.WITCH
        wolf_victim = self.game.players[1]
        poison_victim = self.game.players[2]
        self.game.wolf_target = wolf_victim.seat
        self.game.phase = Phase.NIGHT_WITCH

        self.engine.witch_action(
            self.game, Action(witch.seat, "witch_save")
        )
        self.assertEqual(self.game.phase, Phase.NIGHT_WITCH)
        self.assertFalse(witch.antidote_available)

        self.engine.witch_action(
            self.game, Action(witch.seat, "witch_poison", poison_victim.seat)
        )
        self.assertEqual(self.game.phase, Phase.NIGHT_RESOLUTION)
        self.assertFalse(witch.poison_available)
        deaths = self.engine.resolve_night(self.game)
        self.assertEqual(deaths, [poison_victim.seat])
        self.assertTrue(wolf_victim.alive)
        self.assertFalse(poison_victim.alive)

    def test_witch_can_use_poison_then_antidote_when_enabled(self):
        self.game.rules = RulesConfig(witch_can_use_both_potions_same_night=True)
        witch = self.game.players[0]
        witch.role = Role.WITCH
        wolf_victim = self.game.players[1]
        poison_victim = self.game.players[2]
        self.game.wolf_target = wolf_victim.seat
        self.game.phase = Phase.NIGHT_WITCH

        self.engine.witch_action(
            self.game, Action(witch.seat, "witch_poison", poison_victim.seat)
        )
        self.assertEqual(self.game.phase, Phase.NIGHT_WITCH)
        self.engine.witch_action(
            self.game, Action(witch.seat, "witch_save")
        )
        self.assertEqual(self.game.phase, Phase.NIGHT_RESOLUTION)
        deaths = self.engine.resolve_night(self.game)
        self.assertEqual(deaths, [poison_victim.seat])
        self.assertTrue(wolf_victim.alive)
        self.assertFalse(poison_victim.alive)

    def test_witch_cannot_use_both_potions_when_rule_disabled(self):
        self.game.rules = RulesConfig(witch_can_use_both_potions_same_night=False)
        witch = self.game.players[0]
        witch.role = Role.WITCH
        wolf_victim = self.game.players[1]
        poison_victim = self.game.players[2]
        self.game.wolf_target = wolf_victim.seat
        self.game.phase = Phase.NIGHT_WITCH
        self.engine.witch_action(
            self.game, Action(witch.seat, "witch_save")
        )
        self.assertEqual(self.game.phase, Phase.NIGHT_RESOLUTION)
        with self.assertRaises(ValueError):
            self.engine.witch_action(
                self.game, Action(witch.seat, "witch_poison", poison_victim.seat)
            )

    def test_night_resolution_applies_wolf_and_poison_deaths_together(self):
        witch = self.game.players[0]
        witch.role = Role.WITCH
        wolf_victim = self.game.players[1]
        poison_victim = self.game.players[2]
        self.game.wolf_target = wolf_victim.seat
        self.game.phase = Phase.NIGHT_WITCH
        self.engine.witch_action(
            self.game, Action(witch.seat, "witch_poison", poison_victim.seat)
        )
        deaths = self.engine.resolve_night(self.game)
        self.assertEqual(deaths, sorted([wolf_victim.seat, poison_victim.seat]))
        self.assertFalse(wolf_victim.alive)
        self.assertFalse(poison_victim.alive)

    def test_guard_and_witch_save_both_prevent_wolf_death(self):
        guard = self.game.players[0]
        guard.role = Role.GUARD
        witch = self.game.players[1]
        witch.role = Role.WITCH
        wolf_victim = self.game.players[2]
        self.game.guard_target = wolf_victim.seat
        self.game.wolf_target = wolf_victim.seat
        self.game.phase = Phase.NIGHT_WITCH
        self.engine.witch_action(
            self.game, Action(witch.seat, "witch_save")
        )
        deaths = self.engine.resolve_night(self.game)
        self.assertEqual(deaths, [])
        self.assertTrue(wolf_victim.alive)


    def test_rules_reject_invalid_night_phase_order(self):
        with self.assertRaises(ValueError):
            RulesConfig(night_phase_order=(
                Phase.NIGHT_WOLF, Phase.NIGHT_SEER,
                Phase.NIGHT_WITCH, Phase.NIGHT_RESOLUTION,
            )).validate()

    def test_custom_night_phase_order_is_respected(self):
        self.game.rules = RulesConfig(night_phase_order=(
            Phase.NIGHT_WOLF, Phase.NIGHT_GUARD, Phase.NIGHT_SEER,
            Phase.NIGHT_WITCH, Phase.NIGHT_RESOLUTION,
        ))
        self.game.phase = Phase.MORNING
        self.engine.begin_night(self.game)
        self.assertEqual(self.game.phase, Phase.NIGHT_WOLF)

    def test_multiple_dead_hunters_resolve_in_sequence(self):
        hunters = self.game.players[:2]
        for hunter in hunters:
            hunter.role = Role.HUNTER
        target = self.game.players[2]
        target.role = Role.VILLAGER
        self.game.night_deaths = [hunters[0].seat, hunters[1].seat]
        for hunter in hunters:
            hunter.alive = False
        self.game.phase = Phase.NIGHT_RESOLUTION
        # Directly exercise the reaction queue after simultaneous deaths.
        self.game.pending_hunters = [hunters[1].seat]
        self.game.pending_hunter = hunters[0].seat
        self.game.phase = Phase.HUNTER_RESOLUTION
        self.engine.hunter_shoot(
            self.game, Action(hunters[0].seat, "hunter_shot", target.seat)
        )
        self.assertEqual(self.game.pending_hunter, hunters[1].seat)
        self.assertEqual(self.game.phase, Phase.HUNTER_RESOLUTION)
        next_target = self.game.players[3]
        self.engine.hunter_shoot(
            self.game, Action(hunters[1].seat, "hunter_shot", next_target.seat)
        )
        self.assertIsNone(self.game.pending_hunter)
        self.assertEqual(self.game.phase, Phase.FINISHED)
        self.assertEqual(self.game.winner, "狼人阵营")

    def test_night_scheduler_skips_guard_when_none_alive(self):
        for p in self.game.players:
            if p.role == Role.GUARD:
                p.alive = False
        self.game.phase = Phase.MORNING
        self.engine.begin_night(self.game)
        self.assertEqual(self.game.phase, Phase.NIGHT_WOLF)
        self.assertTrue(any(e["type"] == "night_phase_skipped"
                            and e["skipped"] == Phase.NIGHT_GUARD.value
                            for e in self.game.events))

    def test_night_scheduler_skips_eliminated_seer_after_wolf_votes(self):
        seer = next(p for p in self.game.players if p.role == Role.SEER)
        seer.alive = False
        wolves = [p for p in self.game.players if p.role == Role.WOLF]
        target = next(p for p in self.game.players if p.alive and p.role != Role.WOLF)
        self.game.phase = Phase.NIGHT_WOLF
        for wolf in wolves:
            self.engine.wolf_vote(
                self.game, Action(wolf.seat, "wolf_vote", target.seat)
            )
        self.assertEqual(self.game.phase, Phase.NIGHT_WITCH)

    def test_night_scheduler_skips_eliminated_witch_to_resolution(self):
        witch = next(p for p in self.game.players if p.role == Role.WITCH)
        witch.alive = False
        self.game.phase = Phase.NIGHT_SEER
        seer = next(p for p in self.game.players if p.role == Role.SEER)
        target = next(p for p in self.game.players if p.alive and p.seat != seer.seat)
        self.engine.seer_check(
            self.game, Action(seer.seat, "seer_check", target.seat)
        )
        self.assertEqual(self.game.phase, Phase.NIGHT_RESOLUTION)



    def test_day_speech_follows_seat_order_and_transitions_to_vote(self):
        self.game.phase = Phase.MORNING
        self.engine.begin_day_speech(self.game)
        self.assertEqual(self.game.phase, Phase.DAY_SPEECH)
        first = self.game.speech_order[0]
        second = self.game.speech_order[1]
        with self.assertRaises(ValueError):
            self.engine.submit_speech(self.game, second, "还没轮到我")
        self.engine.submit_speech(self.game, first, "第一位发言")
        self.assertEqual(self.game.phase, Phase.DAY_SPEECH)
        for seat in self.game.speech_order[1:]:
            self.engine.submit_speech(self.game, seat, f"玩家{seat}发言")
        self.assertEqual(self.game.phase, Phase.DAY_VOTE)
        self.assertEqual(len(self.game.speeches), 8)

    def test_day_speech_rejects_empty_and_overlong_content(self):
        self.game.phase = Phase.MORNING
        self.engine.begin_day_speech(self.game)
        seat = self.game.speech_order[0]
        with self.assertRaises(ValueError):
            self.engine.submit_speech(self.game, seat, "   ")
        with self.assertRaises(ValueError):
            self.engine.submit_speech(self.game, seat, "x" * 1001)


    def test_all_abstentions_start_next_night(self):
        self.game.phase = Phase.DAY_VOTE
        for player in self.game.living():
            self.engine.cast_vote(self.game, Action(player.seat, "abstain"))
        self.assertEqual(self.game.round_number, 2)
        self.assertIn(self.game.phase, {Phase.NIGHT_GUARD, Phase.NIGHT_WOLF})
        summary = next(e for e in self.game.events if e["type"] == "vote_resolved")
        self.assertEqual(summary["abstentions"], 8)
        self.assertNotIn("votes", summary)


    def test_guard_target_is_not_emitted_to_public_events(self):
        guard = self.game.players[0]
        guard.role = Role.GUARD
        target = next(p for p in self.game.players if p.alive and p.seat != guard.seat)
        self.game.phase = Phase.NIGHT_GUARD
        self.engine.guard_action(self.game, Action(guard.seat, "guard_protect", target.seat))
        self.assertFalse(any(e["type"] == "guard_protection_selected" for e in self.game.events))
        self.assertTrue(any(e.get("type") == "guard_protect" for e in self.game.private_events))

    def test_witch_potion_action_is_not_emitted_to_public_events(self):
        witch = next(p for p in self.game.players if p.role == Role.WITCH)
        self.game.phase = Phase.NIGHT_WITCH
        self.game.wolf_target = next(p.seat for p in self.game.players if p.role != Role.WOLF)
        self.engine.witch_action(self.game, Action(witch.seat, "witch_save"))
        self.assertFalse(any(e["type"] == "witch_action_recorded" for e in self.game.events))
        self.assertTrue(any(e.get("type") == "witch_save" for e in self.game.private_events))


    def test_custom_nine_and_twelve_seat_boards_are_data_driven(self):
        role_counts_9 = {
            Role.WOLF: 3, Role.SEER: 1, Role.WITCH: 1,
            Role.HUNTER: 1, Role.VILLAGER: 3,
        }
        board9 = BoardConfig("custom_9", 9, role_counts_9)
        game9 = create_game("custom-9", [f"P{i}" for i in range(9)], board=board9, seed=9)
        self.assertEqual(len(game9.players), 9)
        role_counts_12 = {
            Role.WOLF: 3, Role.SEER: 1, Role.WITCH: 1,
            Role.HUNTER: 1, Role.GUARD: 1, Role.VILLAGER: 5,
        }
        board12 = BoardConfig("custom_12", 12, role_counts_12)
        game12 = create_game("custom-12", [f"P{i}" for i in range(12)], board=board12, seed=12)
        self.assertEqual(len(game12.players), 12)
        self.assertEqual(sum(board12.role_counts.values()), 12)


    def test_v1_allows_two_pk_rounds_then_no_exile(self):
        self.game.rules = RulesConfig(tie_policy="revote")
        self.game.phase = Phase.DAY_VOTE
        def submit_tie():
            for seat in range(3):
                self.engine.cast_vote(self.game, Action(seat, "vote", 6))
            for seat in range(3, 6):
                self.engine.cast_vote(self.game, Action(seat, "vote", 7))
            self.engine.cast_vote(self.game, Action(6, "abstain"))
            self.engine.cast_vote(self.game, Action(7, "abstain"))
        submit_tie()
        self.assertEqual(self.game.phase, Phase.TIE_RESOLUTION)
        self.assertEqual(self.game.tie_revote_count, 1)
        self.game.phase = Phase.TIE_RESOLUTION
        submit_tie()
        self.assertEqual(self.game.phase, Phase.TIE_RESOLUTION)
        self.assertEqual(self.game.tie_revote_count, 2)
        self.game.phase = Phase.TIE_RESOLUTION
        submit_tie()
        self.assertEqual(self.game.phase, Phase.NIGHT_WOLF)
        self.assertEqual(self.game.tie_revote_count, 0)
        self.assertEqual(sum(not p.alive for p in self.game.players), 0)

    def test_v1_night_death_does_not_trigger_hunter_shot(self):
        hunter = next(p for p in self.game.players if p.role == Role.HUNTER)
        self.game.phase = Phase.NIGHT_RESOLUTION
        self.game.wolf_target = hunter.seat
        self.engine.resolve_night(self.game)
        self.assertEqual(self.game.phase, Phase.MORNING)
        self.assertIsNone(self.game.pending_hunter)
        self.assertTrue(hunter.hunter_shot_available)

    def test_public_exile_event_never_contains_role(self):
        self.game.phase = Phase.DAY_VOTE
        for seat in range(7):
            self.engine.cast_vote(self.game, Action(seat, "vote", 7))
        self.engine.cast_vote(self.game, Action(7, "abstain"))
        exile_events = [e for e in self.game.events if e["type"] == "player_exiled"]
        self.assertTrue(exile_events)
        self.assertNotIn("role", exile_events[-1])

if __name__ == "__main__":
    unittest.main()
