from __future__ import annotations

"""Application boundary for Twilight Tavern.

This layer authenticates a seat session, exposes viewer-scoped state, and
routes every accepted command through RuleEngine. Persistence and transport
(FastAPI/WebSocket) are intentionally separate adapters.
"""
from secrets import token_urlsafe
from hashlib import sha256
import json
from typing import Any

from core_engine import (
    Action, BoardConfig, CLASSIC_8, GameState, Phase, Role, RuleEngine,
    RulesConfig, create_game,
)


class ApplicationError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


class GameApplication:
    def __init__(self) -> None:
        self.engine = RuleEngine()
        self.games: dict[str, GameState] = {}
        self.sessions: dict[str, tuple[str, int]] = {}
        self.idempotency: dict[tuple[str, str], tuple[str, dict[str, Any]]] = {}

    def create(self, game_id: str, names: list[str], human_seat: int = 0,
               board: BoardConfig | None = None,
               rules: RulesConfig | None = None, seed: int | None = None) -> dict[str, Any]:
        if game_id in self.games:
            raise ApplicationError("GAME_EXISTS", "游戏编号已存在")
        try:
            game = create_game(game_id, names, human_seat,
                               board=board or CLASSIC_8,
                               rules=rules or RulesConfig(), seed=seed)
        except ValueError as exc:
            raise ApplicationError("INVALID_GAME_CONFIG", str(exc)) from exc
        session = token_urlsafe(32)
        self.games[game_id] = game
        self.sessions[session] = (game_id, human_seat)
        return {
            "game_id": game_id,
            "player_session": session,
            "status": game.phase.value,
            "board": {"board_id": game.board.board_id,
                      "seat_count": game.board.seat_count,
                      "role_counts": {role.value: count
                                      for role, count in game.board.role_counts.items()}},
        }

    def _authenticate(self, game_id: str, session: str) -> tuple[GameState, int]:
        identity = self.sessions.get(session)
        if identity is None or identity[0] != game_id:
            raise ApplicationError("SESSION_INVALID", "玩家会话无效")
        game = self.games.get(game_id)
        if game is None:
            raise ApplicationError("GAME_NOT_FOUND", "游戏不存在")
        return game, identity[1]

    def viewer_state(self, game_id: str, session: str) -> dict[str, Any]:
        game, viewer_seat = self._authenticate(game_id, session)
        viewer = game.player(viewer_seat)
        wolves = ([p.seat for p in game.living() if p.role == Role.WOLF]
                  if viewer.alive and viewer.role == Role.WOLF else [])
        return {
            "game_id": game.game_id,
            "phase": game.phase.value,
            "round": game.round_number,
            "winner": game.winner,
            "speech_order": list(game.speech_order),
            "current_speaker": (game.speech_order[game.speech_cursor] if game.phase == Phase.DAY_SPEECH and game.speech_cursor < len(game.speech_order) else None),
            "speeches": list(game.speeches),
            "you": {"seat": viewer.seat, "display_seat": 7 if viewer.is_human else (8 if viewer.seat == 7 else viewer.seat), "name": viewer.name,
                    "role": viewer.role.value, "alive": viewer.alive},
            "players": [{"seat": p.seat, "name": p.name, "alive": p.alive,
                         "is_you": p.seat == viewer_seat,
                         "display_seat": 7 if p.is_human else (8 if p.seat == 7 else p.seat),
                         "role": p.role.value if p.seat == viewer_seat else None}
                        for p in game.players],
            "wolf_teammates": wolves,
            "private_results": list(viewer.seer_results.items()),
            "witch_victim": (game.wolf_target if viewer.alive and viewer.role == Role.WITCH and game.phase == Phase.NIGHT_WITCH else None),
            "abilities": {"antidote": viewer.antidote_available,
                          "poison": viewer.poison_available,
                          "hunter_shot": viewer.hunter_shot_available},
            "legal_actions": self.legal_actions(game, viewer_seat),
            "events": list(game.events),
        }

    def ai_view(self, game_id: str, seat: int) -> dict[str, Any]:
        """Return the same least-privilege projection for a server-controlled AI seat."""
        game = self.games.get(game_id)
        if game is None:
            raise ApplicationError("GAME_NOT_FOUND", "游戏不存在")
        viewer = game.player(seat)
        wolves = ([p.seat for p in game.living() if p.role == Role.WOLF]
                  if viewer.alive and viewer.role == Role.WOLF else [])
        private_results = (list(viewer.seer_results.items())
                           if viewer.role == Role.SEER else [])
        return {
            "game_id": game.game_id,
            "phase": game.phase.value,
            "round": game.round_number,
            "speech_order": list(game.speech_order),
            "current_speaker": (game.speech_order[game.speech_cursor] if game.phase == Phase.DAY_SPEECH and game.speech_cursor < len(game.speech_order) else None),
            "speeches": list(game.speeches),
            "you": {"seat": viewer.seat, "display_seat": 7 if viewer.is_human else (8 if viewer.seat == 7 else viewer.seat), "name": viewer.name,
                    "role": viewer.role.value, "alive": viewer.alive},
            "players": [{"seat": p.seat, "name": p.name, "alive": p.alive,
                         "display_seat": 7 if p.is_human else (8 if p.seat == 7 else p.seat),
                         "role": p.role.value if p.seat == seat else None}
                        for p in game.players],
            "wolf_teammates": wolves,
            "private_results": private_results,
            "witch_victim": (game.wolf_target if viewer.alive and viewer.role == Role.WITCH and game.phase == Phase.NIGHT_WITCH else None),
            "abilities": {"antidote": viewer.antidote_available,
                          "poison": viewer.poison_available,
                          "hunter_shot": viewer.hunter_shot_available},
            "legal_actions": self.legal_actions(game, seat),
            "events": list(game.events),
        }

    def legal_actions(self, game: GameState, seat: int) -> list[dict[str, Any]]:
        actor = game.player(seat)
        if game.winner is not None:
            return []
        if game.phase == Phase.HUNTER_RESOLUTION and game.pending_hunter == seat:
            if actor.role == Role.HUNTER and not actor.alive and actor.hunter_shot_available:
                actions = [{"type": "hunter_shot", "target_options": [p.seat for p in game.living() if p.seat != seat]}]
                if game.rules.hunter_may_abstain:
                    actions.append({"type": "hunter_skip"})
                return actions
        if not actor.alive:
            return []
        living = [p.seat for p in game.living()]
        other_living = [s for s in living if s != seat]
        phase = game.phase
        if phase == Phase.NIGHT_GUARD and actor.role == Role.GUARD:
            targets = [s for s in living if s != actor.last_guard_target]
            return [{"type": "guard_protect", "target_options": targets},
                    {"type": "guard_skip"}]
        if phase == Phase.NIGHT_WOLF and actor.role == Role.WOLF and not actor.wolf_votes:
            targets = [p.seat for p in game.living() if p.role != Role.WOLF]
            return [{"type": "wolf_vote", "target_options": targets}]
        if phase == Phase.NIGHT_SEER and actor.role == Role.SEER:
            targets = [s for s in other_living if s not in actor.seer_results]
            if actor.seer_last_check_round == game.round_number:
                return []
            return [{"type": "seer_check", "target_options": targets}]
        if phase == Phase.NIGHT_WITCH and actor.role == Role.WITCH:
            actions = [{"type": "witch_skip"}]
            used = {e.get("type") for e in game.private_events
                    if e.get("viewer") == seat and e.get("round") == game.round_number}
            if actor.antidote_available and game.wolf_target is not None:
                if game.rules.witch_self_save or game.wolf_target != seat:
                    actions.append({"type": "witch_save"})
            if actor.poison_available:
                actions.append({"type": "witch_poison", "target_options": other_living})
            potion_used = bool(used & {"witch_save", "witch_poison"})
            if not game.rules.witch_can_use_both_potions_same_night and potion_used:
                actions = [a for a in actions if a["type"] == "witch_skip"]
            elif game.rules.witch_can_use_both_potions_same_night:
                actions = [a for a in actions if a["type"] == "witch_skip"
                           or a["type"] not in used]
            return actions
        if phase in {Phase.DAY_VOTE, Phase.TIE_RESOLUTION} and seat not in game.votes:
            targets = [s for s in other_living
                       if phase != Phase.TIE_RESOLUTION or s in game.tied_candidates]
            return [{"type": "vote", "target_options": targets},
                    {"type": "abstain"}]
        return []

    def submit_action(self, game_id: str, session: str, action_type: str,
                      target_seat: int | None, idempotency_key: str) -> dict[str, Any]:
        if not idempotency_key:
            raise ApplicationError("IDEMPOTENCY_KEY_REQUIRED", "缺少幂等键")
        game, actor_seat = self._authenticate(game_id, session)
        cache_key = (session, idempotency_key)
        fingerprint = sha256(json.dumps(
            {"game_id": game_id, "action_type": action_type,
             "target_seat": target_seat}, sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")).hexdigest()
        if cache_key in self.idempotency:
            previous_fingerprint, previous_result = self.idempotency[cache_key]
            if previous_fingerprint != fingerprint:
                raise ApplicationError(
                    "IDEMPOTENCY_KEY_REUSED",
                    "同一个幂等键不能用于不同操作",
                )
            return dict(previous_result)
        allowed = self.legal_actions(game, actor_seat)
        descriptor = next((a for a in allowed if a["type"] == action_type), None)
        if descriptor is None:
            raise ApplicationError("ACTION_NOT_ALLOWED", "当前玩家不能执行此操作")
        if "target_options" in descriptor and target_seat not in descriptor["target_options"]:
            raise ApplicationError("INVALID_TARGET", "目标不合法")
        if "target_options" not in descriptor and target_seat is not None:
            raise ApplicationError("INVALID_TARGET", "此操作不应包含目标")
        command = Action(actor_seat, action_type, target_seat)
        try:
            if action_type.startswith("guard_"):
                self.engine.guard_action(game, command)
            elif action_type == "wolf_vote":
                self.engine.wolf_vote(game, command)
            elif action_type == "seer_check":
                self.engine.seer_check(game, command)
            elif action_type.startswith("witch_"):
                self.engine.witch_action(game, command)
            elif action_type.startswith("hunter_"):
                self.engine.hunter_shoot(game, command)
            elif action_type in {"vote", "abstain"}:
                self.engine.cast_vote(game, command)
            else:
                raise ApplicationError("ACTION_NOT_ALLOWED", "未知操作")
        except ValueError as exc:
            raise ApplicationError("ACTION_REJECTED", str(exc)) from exc
        result = {"accepted": True, "phase": game.phase.value,
                  "round": game.round_number}
        self.idempotency[cache_key] = (fingerprint, dict(result))
        return result


    def start_day_speech(self, game_id: str) -> dict[str, Any]:
        game = self.games.get(game_id)
        if game is None:
            raise ApplicationError("GAME_NOT_FOUND", "游戏不存在")
        try:
            self.engine.begin_day_speech(game)
        except ValueError as exc:
            raise ApplicationError("WRONG_PHASE", str(exc)) from exc
        return {"phase": game.phase.value, "current_speaker": (
            game.speech_order[0] if game.phase == Phase.DAY_SPEECH else None)}

    def submit_speech(self, game_id: str, session: str, content: str) -> dict[str, Any]:
        game, seat = self._authenticate(game_id, session)
        try:
            self.engine.submit_speech(game, seat, content)
        except ValueError as exc:
            raise ApplicationError("SPEECH_REJECTED", str(exc)) from exc
        return {"accepted": True, "phase": game.phase.value,
                "current_speaker": (game.speech_order[game.speech_cursor]
                                    if game.phase == Phase.DAY_SPEECH
                                    and game.speech_cursor < len(game.speech_order)
                                    else None)}


    def submit_ai_action(self, game_id: str, seat: int,
                         action_type: str, target_seat: int | None = None) -> dict[str, Any]:
        game = self.games.get(game_id)
        if game is None:
            raise ApplicationError("GAME_NOT_FOUND", "游戏不存在")
        actor = game.player(seat)
        if actor.is_human:
            raise ApplicationError("AI_SEAT_REQUIRED", "真人席位不能使用AI内部接口")
        allowed = self.legal_actions(game, seat)
        descriptor = next((a for a in allowed if a["type"] == action_type), None)
        if descriptor is None:
            raise ApplicationError("ACTION_NOT_ALLOWED", "AI操作不在允许列表中")
        if "target_options" in descriptor and target_seat not in descriptor["target_options"]:
            raise ApplicationError("INVALID_TARGET", "AI目标不合法")
        if "target_options" not in descriptor and target_seat is not None:
            raise ApplicationError("INVALID_TARGET", "该AI操作不应包含目标")
        command = Action(seat, action_type, target_seat)
        try:
            if action_type.startswith("guard_"):
                self.engine.guard_action(game, command)
            elif action_type == "wolf_vote":
                self.engine.wolf_vote(game, command)
            elif action_type == "seer_check":
                self.engine.seer_check(game, command)
            elif action_type.startswith("witch_"):
                self.engine.witch_action(game, command)
            elif action_type.startswith("hunter_"):
                self.engine.hunter_shoot(game, command)
            elif action_type in {"vote", "abstain"}:
                self.engine.cast_vote(game, command)
            else:
                raise ApplicationError("ACTION_NOT_ALLOWED", "未知AI操作")
        except ValueError as exc:
            raise ApplicationError("ACTION_REJECTED", str(exc)) from exc
        return {"accepted": True, "phase": game.phase.value, "round": game.round_number}

    def submit_ai_speech(self, game_id: str, seat: int, content: str) -> dict[str, Any]:
        game = self.games.get(game_id)
        if game is None:
            raise ApplicationError("GAME_NOT_FOUND", "游戏不存在")
        if game.player(seat).is_human:
            raise ApplicationError("AI_SEAT_REQUIRED", "真人席位不能使用AI发言接口")
        try:
            self.engine.submit_speech(game, seat, content)
        except ValueError as exc:
            raise ApplicationError("SPEECH_REJECTED", str(exc)) from exc
        return {"accepted": True, "phase": game.phase.value}
