from __future__ import annotations

import random
from dataclasses import dataclass, field
from typing import Any

ROLE_COUNTS = {"狼人": 2, "预言家": 1, "女巫": 1, "猎人": 1, "平民": 3}
ROLE_TEAM = {"狼人": "狼人阵营", "预言家": "好人阵营", "女巫": "好人阵营", "猎人": "好人阵营", "平民": "好人阵营"}


@dataclass
class Player:
    seat: int
    name: str
    is_human: bool
    role: str
    alive: bool = True
    memory: list[dict[str, Any]] = field(default_factory=list)
    voted: bool = False


@dataclass
class Game:
    game_id: str
    players: list[Player]
    phase: str = "night"
    day: int = 1
    log: list[str] = field(default_factory=list)
    witch_antidote: bool = True
    witch_poison: bool = True
    seer_results: dict[int, str] = field(default_factory=dict)
    winner: str | None = None
    night_victim: int | None = None
    pending_hunter: int | None = None
    vote_round: int = 0
    pk_seats: list[int] = field(default_factory=list)
    last_votes: dict[int, int | None] = field(default_factory=dict)

    def alive(self) -> list[Player]:
        return [p for p in self.players if p.alive]

    def player(self, seat: int) -> Player:
        if not isinstance(seat, int) or seat < 0 or seat >= len(self.players):
            raise ValueError("无效座位")
        return self.players[seat]

    def record(self, message: str) -> None:
        self.log.append(message)
        self.log = self.log[-200:]

    def check_winner(self) -> str | None:
        wolves = sum(p.alive and p.role == "狼人" for p in self.players)
        good = sum(p.alive and p.role != "狼人" for p in self.players)
        if wolves == 0:
            self.winner = "好人阵营"
        elif wolves >= good:
            self.winner = "狼人阵营"
        if self.winner:
            self.phase = "finished"
            self.record(f"游戏结束，{self.winner}获胜。")
        return self.winner

    def public_state(self, viewer_seat: int = 7) -> dict[str, Any]:
        viewer = self.player(viewer_seat)
        # Public seat projection deliberately excludes every other player's role/team.
        seats = [{
            "seat": p.seat, "name": p.name, "alive": p.alive,
            "is_you": p.seat == viewer_seat,
            "statusLabel": "你" if p.seat == viewer_seat else ("在场" if p.alive else "已出局"),
        } for p in self.players]
        result: dict[str, Any] = {
            "game_id": self.game_id, "phase": self.phase, "day": self.day,
            "you": {"seat": viewer.seat, "name": viewer.name, "role": viewer.role, "alive": viewer.alive},
            "players": seats, "log": self.log[-40:], "winner": self.winner,
            "alive_count": len(self.alive()), "vote_round": self.vote_round,
            "can_use_antidote": self.witch_antidote if viewer.role == "女巫" else False,
            "can_use_poison": self.witch_poison if viewer.role == "女巫" else False,
            "seer_results": self.seer_results.get(viewer_seat),
        }
        if viewer.role == "狼人" and viewer.alive:
            result["wolf_teammates"] = [
                {"seat": p.seat, "name": p.name} for p in self.players
                if p.role == "狼人" and p.seat != viewer_seat and p.alive
            ]
        if self.phase == "finished":
            result["reveal"] = [
                {"seat": p.seat, "name": p.name, "role": p.role, "team": ROLE_TEAM[p.role]}
                for p in self.players
            ]
        if self.phase == "night" and viewer.alive and viewer.role == "女巫":
            result["night_victim"] = self.night_victim
        return result


def new_game(game_id: str, human_name: str = "玩家", rng: random.Random | None = None) -> Game:
    rng = rng or random.Random()
    roles = [role for role, count in ROLE_COUNTS.items() for _ in range(count)]
    rng.shuffle(roles)
    players = [
        Player(i, (human_name or "玩家") if i == 7 else f"AI-{i + 1}", i == 7, roles[i])
        for i in range(8)
    ]
    return Game(game_id=game_id, players=players)


def local_speech(game: Game, player: Player) -> str:
    if player.role == "预言家" and player.seat in game.seer_results:
        return f"我昨夜查验了一名玩家，结果显示其为{game.seer_results[player.seat]}。"
    if player.role == "猎人":
        return "我会重点关注发言前后是否一致。"
    if player.role == "狼人":
        return random.choice(["我倾向先听完信息，再判断谁的发言有矛盾。", "目前线索有限，我暂时没有明确怀疑对象。"])
    return random.choice([
        "我目前没有足够信息，先听听其他人的分析。",
        "希望大家给出具体理由，不要只凭感觉投票。",
        "我会记录每个人的观点，再判断其中是否有明显矛盾。",
    ])
