from __future__ import annotations

"""Deterministic, provider-independent rules core for Twilight Tavern V1.

This module deliberately has no FastAPI, database, browser, or LLM dependency.
All rule variations belong in BoardConfig / RulesConfig.
"""
from dataclasses import dataclass, field
from enum import Enum
from typing import Optional, Sequence
import random


class Role(str, Enum):
    WOLF = "狼人"
    SEER = "预言家"
    WITCH = "女巫"
    HUNTER = "猎人"
    VILLAGER = "平民"
    GUARD = "守卫"


class Phase(str, Enum):
    LOBBY = "lobby"
    ROLE_REVEAL = "role_reveal"
    NIGHT_GUARD = "night_guard"
    NIGHT_WOLF = "night_wolf"
    NIGHT_SEER = "night_seer"
    NIGHT_WITCH = "night_witch"
    NIGHT_RESOLUTION = "night_resolution"
    HUNTER_RESOLUTION = "hunter_resolution"
    MORNING = "morning"
    DAY_SPEECH = "day_speech"
    DAY_VOTE = "day_vote"
    TIE_RESOLUTION = "tie_resolution"
    EXILE_RESOLUTION = "exile_resolution"
    FINISHED = "finished"


@dataclass(frozen=True)
class BoardConfig:
    board_id: str
    seat_count: int
    role_counts: dict[Role, int]

    def validate(self) -> None:
        if self.seat_count < 2:
            raise ValueError("座位数至少为2")
        if any(count < 0 for count in self.role_counts.values()):
            raise ValueError("角色数量不能为负数")
        if sum(self.role_counts.values()) != self.seat_count:
            raise ValueError("角色总数必须等于座位数")


@dataclass(frozen=True)
class RulesConfig:
    rules_id: str = "classic_werewolf_v1"
    witch_self_save: bool = False
    witch_can_use_both_potions_same_night: bool = False
    hunter_can_shoot_on_poison_death: bool = True
    hunter_can_shoot_on_exile: bool = True
    hunter_may_abstain: bool = True
    tie_policy: str = "no_exile"  # no_exile | revote
    seer_result_mode: str = "faction"  # faction | role
    wolf_win_condition: str = "parity"  # parity | all_special_eliminated
    reveal_role_on_death: bool = True
    night_phase_order: tuple[Phase, ...] = (
        Phase.NIGHT_GUARD, Phase.NIGHT_WOLF, Phase.NIGHT_SEER,
        Phase.NIGHT_WITCH, Phase.NIGHT_RESOLUTION,
    )

    def validate(self) -> None:
        if self.tie_policy not in {"no_exile", "revote"}:
            raise ValueError("不支持的平票规则")
        if self.seer_result_mode not in {"faction", "role"}:
            raise ValueError("不支持的预言家查验结果")
        if self.wolf_win_condition not in {"parity", "all_special_eliminated"}:
            raise ValueError("不支持的狼人胜利条件")
        actionable = {Phase.NIGHT_GUARD, Phase.NIGHT_WOLF,
                      Phase.NIGHT_SEER, Phase.NIGHT_WITCH}
        if (not self.night_phase_order
                or self.night_phase_order[-1] != Phase.NIGHT_RESOLUTION
                or self.night_phase_order.count(Phase.NIGHT_RESOLUTION) != 1
                or set(self.night_phase_order[:-1]) != actionable
                or len(self.night_phase_order) != len(actionable) + 1):
            raise ValueError("夜间行动顺序必须包含各行动阶段一次，并以结算阶段结束")


@dataclass
class PlayerState:
    seat: int
    name: str
    is_human: bool
    role: Role
    alive: bool = True
    wolf_votes: list[int] = field(default_factory=list)
    seer_results: dict[int, str] = field(default_factory=dict)
    antidote_available: bool = True
    poison_available: bool = True
    hunter_shot_available: bool = True
    last_guard_target: Optional[int] = None
    seer_last_check_round: Optional[int] = None


@dataclass(frozen=True)
class Action:
    actor_seat: int
    action_type: str
    target_seat: Optional[int] = None


@dataclass
class GameState:
    game_id: str
    board: BoardConfig
    rules: RulesConfig
    players: list[PlayerState]
    phase: Phase = Phase.ROLE_REVEAL
    round_number: int = 1
    winner: Optional[str] = None
    wolf_target: Optional[int] = None
    guard_target: Optional[int] = None
    night_deaths: list[int] = field(default_factory=list)
    pending_hunter: Optional[int] = None
    pending_hunters: list[int] = field(default_factory=list)
    hunter_return_phase: Phase = Phase.MORNING
    votes: dict[int, Optional[int]] = field(default_factory=dict)
    tied_candidates: list[int] = field(default_factory=list)
    speech_order: list[int] = field(default_factory=list)
    speech_cursor: int = 0
    speeches: list[dict] = field(default_factory=list)
    events: list[dict] = field(default_factory=list)
    private_events: list[dict] = field(default_factory=list)

    def player(self, seat: int) -> PlayerState:
        if not isinstance(seat, int) or seat < 0 or seat >= len(self.players):
            raise ValueError("无效座位")
        return self.players[seat]

    def living(self) -> list[PlayerState]:
        return [p for p in self.players if p.alive]

    def emit(self, event_type: str, **payload: object) -> None:
        self.events.append({"round": self.round_number, "phase": self.phase.value,
                            "type": event_type, **payload})


CLASSIC_8 = BoardConfig(
    board_id="classic_8",
    seat_count=8,
    role_counts={Role.WOLF: 2, Role.SEER: 1, Role.WITCH: 1,
                 Role.HUNTER: 1, Role.VILLAGER: 3},
)


def create_game(game_id: str, names: Sequence[str], human_seat: int = 0,
                board: BoardConfig = CLASSIC_8,
                rules: RulesConfig = RulesConfig(),
                seed: Optional[int] = None) -> GameState:
    board.validate()
    rules.validate()
    if len(names) != board.seat_count:
        raise ValueError("玩家名称数量必须与座位数一致")
    if human_seat < 0 or human_seat >= board.seat_count:
        raise ValueError("真人玩家座位无效")
    deck = [role for role, count in board.role_counts.items() for _ in range(count)]
    random.Random(seed).shuffle(deck)
    players = [PlayerState(i, names[i], i == human_seat, deck[i])
               for i in range(board.seat_count)]
    state = GameState(game_id, board, rules, players)
    state.emit("game_created", seat_count=board.seat_count, board_id=board.board_id)
    return state


class RuleEngine:
    """Pure rule operations. Orchestration and AI decisions live elsewhere."""

    @staticmethod
    def _require_phase(game: GameState, *phases: Phase) -> None:
        if game.phase not in phases:
            raise ValueError(f"当前阶段不允许此操作：{game.phase.value}")

    @staticmethod
    def _living_actor(game: GameState, seat: int, role: Optional[Role] = None) -> PlayerState:
        actor = game.player(seat)
        if not actor.alive:
            raise ValueError("已出局玩家不能执行此操作")
        if role is not None and actor.role != role:
            raise ValueError("当前身份无权执行此操作")
        return actor

    @staticmethod
    def _target(game: GameState, actor: PlayerState, target: Optional[int],
                allow_self: bool = False) -> PlayerState:
        if target is None:
            raise ValueError("必须选择目标")
        player = game.player(target)
        if not player.alive:
            raise ValueError("目标玩家已出局")
        if not allow_self and player.seat == actor.seat:
            raise ValueError("不能选择自己")
        return player

    def _set_night_phase(self, game: GameState, after_phase: Optional[Phase] = None) -> Phase:
        """Advance according to configured order, skipping eliminated roles."""
        order = list(game.rules.night_phase_order)
        index = 0 if after_phase is None else order.index(after_phase) + 1
        while index < len(order) - 1:
            candidate = order[index]
            role_by_phase = {
                Phase.NIGHT_GUARD: Role.GUARD,
                Phase.NIGHT_WOLF: Role.WOLF,
                Phase.NIGHT_SEER: Role.SEER,
                Phase.NIGHT_WITCH: Role.WITCH,
            }
            role = role_by_phase.get(candidate)
            if role is None or any(p.alive and p.role == role for p in game.players):
                game.phase = candidate
                game.emit("phase_changed", phase=game.phase.value)
                return game.phase
            game.emit("night_phase_skipped", skipped=candidate.value,
                      reason="no_living_actor")
            index += 1
        game.phase = Phase.NIGHT_RESOLUTION
        game.emit("phase_changed", phase=game.phase.value)
        return game.phase

    def begin_night(self, game: GameState) -> Phase:
        self._require_phase(game, Phase.ROLE_REVEAL, Phase.MORNING,
                            Phase.DAY_VOTE, Phase.EXILE_RESOLUTION,
                            Phase.HUNTER_RESOLUTION, Phase.TIE_RESOLUTION)
        if game.phase != Phase.ROLE_REVEAL:
            game.round_number += 1
        game.wolf_target = None
        game.guard_target = None
        game.night_deaths = []
        game.tied_candidates = []
        game.pending_hunter = None
        game.pending_hunters.clear()
        for player in game.players:
            player.wolf_votes.clear()
        game.votes.clear()
        return self._set_night_phase(game)

    def guard_action(self, game: GameState, action: Action) -> None:
        self._require_phase(game, Phase.NIGHT_GUARD)
        actor = self._living_actor(game, action.actor_seat, Role.GUARD)
        if action.action_type == "guard_skip":
            self._set_night_phase(game, Phase.NIGHT_GUARD)
            return
        if action.action_type != "guard_protect":
            raise ValueError("未知守卫操作")
        target = self._target(game, actor, action.target_seat, allow_self=True)
        if actor.last_guard_target == target.seat:
            raise ValueError("守卫不能连续两夜守护同一玩家")
        actor.last_guard_target = target.seat
        game.guard_target = target.seat
        game.private_events.append({"type": "guard_protect", "viewer": actor.seat,
                                    "target": target.seat, "round": game.round_number})
        self._set_night_phase(game, Phase.NIGHT_GUARD)

    def wolf_vote(self, game: GameState, action: Action) -> None:
        self._require_phase(game, Phase.NIGHT_WOLF)
        actor = self._living_actor(game, action.actor_seat, Role.WOLF)
        target = self._target(game, actor, action.target_seat)
        if target.role == Role.WOLF:
            raise ValueError("狼人不能袭击狼人队友")
        if actor.wolf_votes:
            raise ValueError("本轮已提交袭击意向")
        actor.wolf_votes.append(action.target_seat)
        game.private_events.append({"type": "wolf_vote", "actor": actor.seat,
                                    "target": target.seat})
        living_wolves = [p for p in game.living() if p.role == Role.WOLF]
        submitted = [p for p in living_wolves if p.wolf_votes]
        if len(submitted) == len(living_wolves):
            counts: dict[int, int] = {}
            for wolf in submitted:
                for seat in wolf.wolf_votes[-1:]:
                    counts[seat] = counts.get(seat, 0) + 1
            high = max(counts.values())
            winners = sorted(seat for seat, count in counts.items() if count == high)
            game.wolf_target = winners[0]
            self._set_night_phase(game, Phase.NIGHT_WOLF)

    def seer_check(self, game: GameState, action: Action) -> str:
        self._require_phase(game, Phase.NIGHT_SEER)
        actor = self._living_actor(game, action.actor_seat, Role.SEER)
        target = self._target(game, actor, action.target_seat)
        if actor.seer_last_check_round == game.round_number:
            raise ValueError("本轮已经完成查验")
        if target.seat in actor.seer_results:
            raise ValueError("本局已经查验过该玩家")
        actor.seer_last_check_round = game.round_number
        result = (target.role.value if game.rules.seer_result_mode == "role"
                  else ("狼人阵营" if target.role == Role.WOLF else "好人阵营"))
        actor.seer_results[target.seat] = result
        game.private_events.append({"type": "seer_result", "viewer": actor.seat,
                                    "target": target.seat, "result": result})
        self._set_night_phase(game, Phase.NIGHT_SEER)
        return result

    def witch_action(self, game: GameState, action: Action) -> None:
        self._require_phase(game, Phase.NIGHT_WITCH)
        actor = self._living_actor(game, action.actor_seat, Role.WITCH)
        kind = action.action_type
        if kind == "witch_skip":
            self._set_night_phase(game, Phase.NIGHT_WITCH)
            return
        if kind not in {"witch_save", "witch_poison"}:
            raise ValueError("未知女巫操作")

        # A potion can be used only once in the game. When the rules allow
        # both potions in one night, the witch remains in this phase after
        # the first potion so the second action can be submitted.
        current_round_actions = [
            e for e in game.private_events
            if e.get("viewer") == actor.seat
            and e.get("round") == game.round_number
            and e.get("type") in {"witch_save", "witch_poison"}
        ]
        other_type = "witch_poison" if kind == "witch_save" else "witch_save"
        if (not game.rules.witch_can_use_both_potions_same_night
                and any(e.get("type") == other_type for e in current_round_actions)):
            raise ValueError("当前规则不允许同夜使用两种药剂")

        if kind == "witch_save":
            if not actor.antidote_available:
                raise ValueError("解药已经使用")
            if game.wolf_target is None:
                raise ValueError("当前没有狼人袭击目标")
            if not game.rules.witch_self_save and game.wolf_target == actor.seat:
                raise ValueError("当前规则不允许女巫自救")
            actor.antidote_available = False
            game.private_events.append({"type": "witch_save", "viewer": actor.seat,
                                        "target": game.wolf_target, "round": game.round_number})
        else:
            if not actor.poison_available:
                raise ValueError("毒药已经使用")
            target = self._target(game, actor, action.target_seat)
            actor.poison_available = False
            game.private_events.append({"type": "witch_poison", "viewer": actor.seat,
                                        "target": target.seat, "round": game.round_number})

        if game.rules.witch_can_use_both_potions_same_night:
            both_used_this_night = (
                any(e.get("type") == "witch_save" for e in current_round_actions)
                or kind == "witch_save"
            ) and (
                any(e.get("type") == "witch_poison" for e in current_round_actions)
                or kind == "witch_poison"
            )
            if not both_used_this_night:
                return

        self._set_night_phase(game, Phase.NIGHT_WITCH)

    def resolve_night(self, game: GameState) -> list[int]:
        self._require_phase(game, Phase.NIGHT_RESOLUTION)
        saved_by_witch = any(e.get("type") == "witch_save" and e.get("round", game.round_number) == game.round_number
                              for e in game.private_events)
        saved_by_guard = game.guard_target == game.wolf_target and game.guard_target is not None
        saved = saved_by_witch or saved_by_guard
        poisoned = [e["target"] for e in game.private_events
                    if e.get("type") == "witch_poison" and e.get("round") == game.round_number]
        deaths: list[int] = []
        if game.wolf_target is not None and not saved:
            deaths.append(game.wolf_target)
        deaths.extend(poisoned)
        for seat in sorted(set(deaths)):
            game.player(seat).alive = False
        game.night_deaths = sorted(set(deaths))
        game.emit("night_resolved", deaths=list(game.night_deaths))
        eligible_hunters = [
            p.seat for p in game.players
            if p.role == Role.HUNTER and not p.alive and p.hunter_shot_available
            and p.seat in game.night_deaths
            and (p.seat not in poisoned or game.rules.hunter_can_shoot_on_poison_death)
        ]
        game.pending_hunters = sorted(eligible_hunters)
        game.hunter_return_phase = Phase.MORNING
        game.pending_hunter = game.pending_hunters.pop(0) if game.pending_hunters else None
        game.phase = (Phase.HUNTER_RESOLUTION if game.pending_hunter is not None
                      else Phase.MORNING)
        self.check_winner(game)
        return game.night_deaths


    def begin_day_speech(self, game: GameState) -> Phase:
        self._require_phase(game, Phase.MORNING)
        game.speech_order = [p.seat for p in game.living()]
        random.shuffle(game.speech_order)
        game.speech_cursor = 0
        game.speeches.clear()
        game.phase = Phase.DAY_SPEECH if game.speech_order else Phase.DAY_VOTE
        game.emit("day_speech_started", order=list(game.speech_order))
        game.emit("phase_changed", phase=game.phase.value)
        return game.phase

    def submit_speech(self, game: GameState, seat: int, content: str) -> None:
        self._require_phase(game, Phase.DAY_SPEECH)
        actor = self._living_actor(game, seat)
        if not isinstance(content, str) or not content.strip():
            raise ValueError("发言内容不能为空")
        if len(content) > 60:
            raise ValueError("发言不能超过60字")
        if game.speech_cursor >= len(game.speech_order):
            raise ValueError("发言环节已经结束")
        if actor.seat != game.speech_order[game.speech_cursor]:
            raise ValueError("尚未轮到该玩家发言")
        message = content.strip()
        game.speeches.append({"seat": seat, "content": message, "round": game.round_number})
        game.emit("player_spoke", seat=seat, content=message)
        game.speech_cursor += 1
        if game.speech_cursor >= len(game.speech_order):
            game.phase = Phase.DAY_VOTE
            game.votes.clear()
            game.emit("phase_changed", phase=game.phase.value)

    def cast_vote(self, game: GameState, action: Action) -> None:
        self._require_phase(game, Phase.DAY_VOTE, Phase.TIE_RESOLUTION)
        actor = self._living_actor(game, action.actor_seat)
        if actor.seat in game.votes:
            raise ValueError("已经投过票")
        if action.action_type == "abstain":
            target = None
        elif action.action_type == "vote":
            target_player = self._target(game, actor, action.target_seat)
            target = target_player.seat
            if game.phase == Phase.TIE_RESOLUTION and target not in game.tied_candidates:
                raise ValueError("复投只能选择上一轮平票玩家")
        else:
            raise ValueError("未知投票操作")
        game.votes[actor.seat] = target
        if len(game.votes) == len(game.living()):
            self.resolve_vote(game)

    def resolve_vote(self, game: GameState) -> Optional[int]:
        self._require_phase(game, Phase.DAY_VOTE, Phase.TIE_RESOLUTION)
        living_seats = {p.seat for p in game.living()}
        if set(game.votes) != living_seats:
            raise ValueError("所有存活玩家完成投票后才能结算")
        was_tie_revote = game.phase == Phase.TIE_RESOLUTION
        counts: dict[int, int] = {}
        for target in game.votes.values():
            if target is not None:
                counts[target] = counts.get(target, 0) + 1
        abstentions = sum(1 for target in game.votes.values() if target is None)
        game.emit("vote_resolved", counts={str(seat): count for seat, count in counts.items()}, abstentions=abstentions)
        game.votes.clear()
        if not counts:
            game.tied_candidates = []
            self.begin_night(game)
            return None
        high = max(counts.values())
        leaders = sorted(seat for seat, count in counts.items() if count == high)
        if len(leaders) > 1:
            if game.rules.tie_policy == "revote" and not was_tie_revote:
                game.tied_candidates = leaders
                game.phase = Phase.TIE_RESOLUTION
            else:
                game.tied_candidates = []
                self.begin_night(game)
            game.emit("vote_tie", tied=leaders, policy=game.rules.tie_policy,
                      revote=not was_tie_revote and game.rules.tie_policy == "revote")
            return None
        game.tied_candidates = []
        exiled = leaders[0]
        game.player(exiled).alive = False
        game.emit("player_exiled", seat=exiled,
                  role=game.player(exiled).role.value if game.rules.reveal_role_on_death else None)
        if game.player(exiled).role == Role.HUNTER and game.rules.hunter_can_shoot_on_exile:
            game.pending_hunter = exiled
            game.pending_hunters.clear()
            game.hunter_return_phase = Phase.EXILE_RESOLUTION
            game.phase = Phase.HUNTER_RESOLUTION
        else:
            game.phase = Phase.EXILE_RESOLUTION
            self.begin_night(game)
        self.check_winner(game)
        return exiled

    def hunter_shoot(self, game: GameState, action: Action) -> Optional[int]:
        self._require_phase(game, Phase.HUNTER_RESOLUTION)
        hunter = game.player(action.actor_seat)
        if (hunter.role != Role.HUNTER or hunter.alive
                or not hunter.hunter_shot_available
                or game.pending_hunter != hunter.seat):
            raise ValueError("当前猎人不能发动技能")
        if action.action_type == "hunter_skip" and game.rules.hunter_may_abstain:
            game.pending_hunter = (game.pending_hunters.pop(0)
                                    if game.pending_hunters else None)
            if game.pending_hunter is not None:
                game.phase = Phase.HUNTER_RESOLUTION
            else:
                self.check_winner(game)
                if game.winner is None:
                    self._finish_hunter_reactions(game)
            return None
        if action.action_type != "hunter_shot":
            raise ValueError("未知猎人操作")
        target = self._target(game, hunter, action.target_seat)
        hunter.hunter_shot_available = False
        target.alive = False
        game.emit("hunter_shot", hunter=hunter.seat, target=target.seat)
        game.pending_hunter = (game.pending_hunters.pop(0)
                                if game.pending_hunters else None)
        if game.pending_hunter is not None:
            game.phase = Phase.HUNTER_RESOLUTION
        else:
            self.check_winner(game)
            if game.winner is None:
                self._finish_hunter_reactions(game)
        return target.seat

    def _finish_hunter_reactions(self, game: GameState) -> None:
        """Resume the correct lifecycle after the entire Hunter reaction queue."""
        if game.hunter_return_phase == Phase.EXILE_RESOLUTION:
            game.phase = Phase.EXILE_RESOLUTION
            self.begin_night(game)
        else:
            game.phase = Phase.MORNING
            game.emit("phase_changed", phase=game.phase.value)

    def check_winner(self, game: GameState) -> Optional[str]:
        # Death-triggered abilities (notably the Hunter shot) resolve before victory.
        if game.pending_hunter is not None:
            return None
        wolves = sum(p.alive and p.role == Role.WOLF for p in game.players)
        good = sum(p.alive and p.role != Role.WOLF for p in game.players)
        if wolves == 0:
            game.winner = "好人阵营"
        elif game.rules.wolf_win_condition == "parity" and wolves >= good:
            game.winner = "狼人阵营"
        elif game.rules.wolf_win_condition == "all_special_eliminated":
            specials = {Role.SEER, Role.WITCH, Role.HUNTER, Role.GUARD}
            if not any(p.alive and p.role in specials for p in game.players):
                game.winner = "狼人阵营"
        if game.winner:
            game.phase = Phase.FINISHED
            game.emit("game_finished", winner=game.winner)
        return game.winner
