from __future__ import annotations
import random
from dataclasses import dataclass, field
from typing import Optional

ROLE_COUNTS = {"狼人": 2, "预言家": 1, "女巫": 1, "猎人": 1, "平民": 3}

@dataclass
class Player:
    seat: int
    name: str
    is_human: bool
    role: str
    alive: bool = True
    memory: list = field(default_factory=list)

@dataclass
class Game:
    game_id: str
    players: list[Player]
    phase: str = "night"
    day: int = 1
    log: list = field(default_factory=list)
    witch_antidote: bool = True
    witch_poison: bool = True
    seer_results: dict = field(default_factory=dict)
    winner: Optional[str] = None

    def public_state(self, viewer_seat: int = 0):
        viewer = self.players[viewer_seat]
        return {
            "game_id": self.game_id, "phase": self.phase, "day": self.day,
            "you": {"seat": viewer.seat, "name": viewer.name, "role": viewer.role, "alive": viewer.alive},
            "players": [{"seat": p.seat, "name": p.name, "alive": p.alive,
                         "is_you": p.seat == viewer_seat,
                         "role": p.role if p.seat == viewer_seat else None} for p in self.players],
            "log": self.log[-40:], "winner": self.winner
        }

    def alive(self):
        return [p for p in self.players if p.alive]

    def check_winner(self):
        wolves = sum(p.alive and p.role == "狼人" for p in self.players)
        others = sum(p.alive and p.role != "狼人" for p in self.players)
        if wolves == 0: self.winner = "好人阵营"
        elif wolves >= others: self.winner = "狼人阵营"
        if self.winner: self.phase = "finished"
        return self.winner

    def player(self, seat):
        if seat < 0 or seat >= len(self.players): raise ValueError("无效座位")
        return self.players[seat]

    def record(self, text):
        self.log.append(text)

def new_game(game_id: str, human_name: str = "玩家") -> Game:
    roles = [r for r, n in ROLE_COUNTS.items() for _ in range(n)]
    random.shuffle(roles)
    players = [Player(i, human_name if i == 0 else f"AI-{i}", i == 0, roles[i]) for i in range(8)]
    return Game(game_id=game_id, players=players)
