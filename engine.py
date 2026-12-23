from __future__ import annotations

import random
from dataclasses import dataclass, field
from typing import Any

DEFAULT_BOARD = {
    "id": "classic_8",
    "name": "经典八人局",
    "seats": 8,
    "roles": {"狼人": 2, "预言家": 1, "女巫": 1, "猎人": 1, "平民": 3},
    "night_order": ["狼人", "预言家", "女巫"],
}
ROLE_COUNTS = DEFAULT_BOARD["roles"]
ROLE_TEAM = {"狼人": "狼人阵营", "预言家": "好人阵营", "女巫": "好人阵营", "猎人": "好人阵营", "平民": "好人阵营"}

@dataclass
class Player:
    seat: int
    name: str
    is_human: bool
    role: str
    alive: bool = True
    memory: list[dict[str, Any]] = field(default_factory=list)
    suspicion: dict[int, float] = field(default_factory=dict)

@dataclass
class Game:
    game_id: str
    players: list[Player]
    board: dict[str, Any] = field(default_factory=lambda: DEFAULT_BOARD.copy())
    phase: str = "night"
    night_step: str = "wolves"
    day: int = 1
    log: list[str] = field(default_factory=list)
    witch_antidote: bool = True
    witch_poison: bool = True
    seer_results: dict[int, dict[int, str]] = field(default_factory=dict)
    winner: str | None = None
    night_victim: int | None = None
    wolf_target: int | None = None
    poison_target: int | None = None
    pending_hunter: int | None = None
    vote_round: int = 0
    pk_seats: list[int] = field(default_factory=list)
    speeches: list[dict[str, Any]] = field(default_factory=list)
    votes: dict[int, int | None] = field(default_factory=dict)
    voted: list[int] = field(default_factory=list)
    night_actions: dict[str, Any] = field(default_factory=dict)
    human_seat: int = 7
    night_history: list[dict[str, Any]] = field(default_factory=list)
    vote_history: list[dict[str, Any]] = field(default_factory=list)
    recap: dict[str, Any] = field(default_factory=dict)
    judge_line: str = ""

    def alive(self): return [p for p in self.players if p.alive]
    def player(self, seat: int) -> Player:
        if not isinstance(seat, int) or seat < 0 or seat >= len(self.players): raise ValueError("无效座位")
        return self.players[seat]
    def record(self, message: str):
        self.log.append(message); self.log = self.log[-250:]
    def team_counts(self):
        return (sum(p.alive and p.role == "狼人" for p in self.players),
                sum(p.alive and p.role != "狼人" for p in self.players))
    def check_winner(self):
        wolves, good = self.team_counts()
        if wolves == 0: self.winner = "好人阵营"
        elif wolves >= good: self.winner = "狼人阵营"
        if self.winner:
            self.phase = "finished"; self.record(f"游戏结束，{self.winner}获胜。")
        return self.winner
    def public_state(self, viewer_seat: int = 7):
        viewer = self.player(viewer_seat)
        seats = [{"seat":p.seat,"name":p.name,"alive":p.alive,"is_you":p.seat==viewer_seat,
                  "statusLabel":"你" if p.seat==viewer_seat else ("在场" if p.alive else "已出局")}
                 for p in self.players]
        state = {"game_id":self.game_id,"phase":self.phase,"night_step":self.night_step,
                 "day":self.day,"you":{"seat":viewer.seat,"name":"玩家","role":viewer.role,"alive":viewer.alive},
                 "players":seats,"log":self.log[-70:],"winner":self.winner,
                 "alive_count":len(self.alive()),"vote_round":self.vote_round,\n                 "dawn_deaths":getattr(self,"dawn_deaths",[]),
                 "speeches":self.speeches[-20:],"board":{"id":self.board["id"],"name":self.board["name"]},
                 "can_use_antidote":viewer.role=="女巫" and self.witch_antidote,
                 "can_use_poison":viewer.role=="女巫" and self.witch_poison,
                 "seer_results":[{"seat":s,"result":v} for s,v in self.seer_results.get(viewer_seat,{}).items()]}
        if viewer.role=="狼人" and viewer.alive:
            state["wolf_teammates"]=[{"seat":p.seat,"name":p.name} for p in self.players if p.role=="狼人" and p.seat!=viewer_seat and p.alive]
            state["wolf_advice"]=self.night_actions.get("wolf_advice")
            state["wolf_discussion"]=self.night_actions.get("wolf_discussion")
        if viewer.role=="女巫" and viewer.alive:
            state["night_victim"]=self.night_victim
        if self.phase in ("vote","pk_speech") and self.vote_round>0: state["pk_players"]=self.pk_seats
        if self.phase=="hunter" and self.pending_hunter==viewer_seat: state["hunter_pending"]=True
        state["judge_line"]=self.judge_line
        state["remaining_players"]=[p.name for p in self.alive()]
        if self.phase=="finished":
            state["reveal"]=[{"seat":p.seat,"name":p.name,"role":p.role,"team":ROLE_TEAM[p.role]} for p in self.players]
            state["recap"]={"nights":self.night_history,"votes":self.vote_history}
        return state

def validate_board(board: dict[str, Any]):
    roles=board.get("roles",{})
    if sum(roles.values()) != board.get("seats") or board["seats"] < 5:
        raise ValueError("板子人数与角色数量不一致")
    if any(not isinstance(n,int) or n<0 for n in roles.values()): raise ValueError("角色数量必须为非负整数")
    if roles.get("狼人",0)<1: raise ValueError("至少需要一名狼人")
    if any(r not in ROLE_TEAM for r,n in roles.items() if n): raise ValueError("存在未定义角色")
    return board

def new_game(game_id: str, human_name: str="玩家", rng: random.Random|None=None, board: dict[str,Any]|None=None):
    # V1.0 first milestone: fixed 8-player offline board; the human seat is randomized.
    rng=rng or random.Random()
    cfg={**DEFAULT_BOARD,"roles":dict(DEFAULT_BOARD["roles"]),"seats":8}
    roles=[r for r,n in cfg["roles"].items() for _ in range(n)]
    rng.shuffle(roles)
    seats=list(range(8)); rng.shuffle(seats)
    human_seat=seats[0]
    ai_names=iter([f"A{i}" for i in range(1,8)])
    players=[]
    for seat in range(8):
        is_human=seat==human_seat
        players.append(Player(seat,"玩家" if is_human else next(ai_names),is_human,roles[seat]))
    return Game(game_id,players,cfg,human_seat=human_seat)


def local_speech(game: Game, player: Player):
    alive=game.alive()
    if player.role=="预言家":
        results=game.seer_results.get(player.seat,{})
        if results:
            seat,result=next(iter(results.items()))
            return f"我昨晚查验了{game.player(seat).name}，结果是{result}。"
    if player.role=="狼人":
        return random.choice(["我建议先梳理发言中的矛盾，不要急着定票。","目前信息有限，我想听听有身份的玩家怎么说。","我暂时没有明确结论，但会关注跟风投票。"])
    if player.role=="女巫": return "昨夜信息我会谨慎判断，暂时不急着暴露细节。"
    if player.role=="猎人": return "我会重点关注每个人的逻辑是否前后一致。"
    return random.choice(["我目前信息有限，先听完大家的发言再判断。","希望大家给出具体依据，不要只凭感觉投票。","我会记录发言中的矛盾，稍后再形成判断。"])

