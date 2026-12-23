from __future__ import annotations

import random
import uuid
from typing import Optional

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from engine import Game, local_speech, new_game

app = FastAPI(title="暮色酒馆 API", version="1.0.0")
app.mount("/static", StaticFiles(directory="static"), name="static")
GAMES: dict[str, Game] = {}


@app.get("/")
async def home():
    return FileResponse("static/index.html")


@app.get("/healthz")
async def health():
    return {"status": "ok", "service": "dusk-tavern", "version": "1.0.0"}


class StartRequest(BaseModel):
    name: str = Field(default="旅人", max_length=16)


class ActionRequest(BaseModel):
    seat: int = 7
    target: Optional[int] = None
    text: Optional[str] = None
    antidote: bool = False
    poison_target: Optional[int] = None


def get_game(game_id: str) -> Game:
    game = GAMES.get(game_id)
    if game is None:
        raise HTTPException(404, "游戏不存在，可能服务已重启，请重新开始。")
    return game


def valid_living_target(game: Game, target: int, *, exclude: set[int] | None = None) -> None:
    try:
        player = game.player(target)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    if not player.alive or target == 7 or (exclude and target in exclude):
        raise HTTPException(400, "目标无效，请选择其他在场玩家。")


def finish_night(game: Game, human_target: int | None, antidote: bool, poison_target: int | None) -> None:
    wolves = [p for p in game.alive() if p.role == "狼人"]
    good = [p for p in game.alive() if p.role != "狼人"]
    victim = None
    if wolves:
        if any(p.is_human for p in wolves):
            victim = human_target
        else:
            victim = random.choice(good).seat if good else None

    game.night_victim = victim
    witch = next((p for p in game.alive() if p.role == "女巫"), None)
    if witch and not witch.is_human and victim is not None and game.witch_antidote and random.random() < 0.35:
        game.witch_antidote = False
        victim = None
        game.record("夜色中似乎有人使用了药剂。")
    elif witch and witch.is_human and antidote and victim is not None and game.witch_antidote:
        game.witch_antidote = False
        victim = None

    if witch and not witch.is_human and game.witch_poison and random.random() < 0.12:
        candidates = [p for p in game.alive() if p.role == "狼人"]
        if candidates:
            candidates[0].alive = False
            game.witch_poison = False
            game.record("夜色中传来一声闷响。")
    elif witch and witch.is_human and poison_target is not None and game.witch_poison:
        valid_living_target(game, poison_target)
        game.player(poison_target).alive = False
        game.witch_poison = False

    seer = next((p for p in game.alive() if p.role == "预言家"), None)
    if seer and seer.is_human:
        # The result is private and only returned to the human seat.
        pass
    elif seer:
        candidates = [p for p in game.alive() if p.role != "预言家"]
        if candidates:
            chosen = random.choice(candidates)
            game.seer_results[seer.seat] = "狼人" if chosen.role == "狼人" else "好人"

    if victim is not None:
        game.player(victim).alive = False
        game.record(f"昨夜，{game.player(victim).name} 离开了酒馆。")
    else:
        game.record("昨夜平安无事。")
    game.check_winner()
    if not game.winner:
        game.phase = "day"


@app.post("/api/games")
async def start_game(req: StartRequest):
    game_id = str(uuid.uuid4())[:8]
    game = new_game(game_id, req.name.strip() or "旅人")
    GAMES[game_id] = game
    game.record("暮色降临，八位旅人围坐篝火。你的身份已分配。")
    return game.public_state(7)


@app.get("/api/games/{game_id}")
async def state(game_id: str):
    return get_game(game_id).public_state(7)


@app.post("/api/games/{game_id}/night")
async def night(game_id: str, req: ActionRequest):
    game = get_game(game_id)
    if game.phase != "night":
        raise HTTPException(400, "当前不是夜晚。")
    human = game.player(7)
    if not human.alive:
        raise HTTPException(400, "你已出局，无法行动。")

    target = None
    if human.role == "狼人":
        if req.target is None:
            raise HTTPException(400, "请选择今晚的目标。")
        valid_living_target(game, req.target, exclude={p.seat for p in game.players if p.role == "狼人"})
        target = req.target
    elif human.role == "预言家":
        if req.target is None:
            raise HTTPException(400, "请选择一名玩家查验。")
        valid_living_target(game, req.target)
        checked = game.player(req.target)
        game.seer_results[7] = "狼人" if checked.role == "狼人" else "好人"
        game.record("你完成了今晚的查验。")
    elif human.role == "女巫":
        if req.antidote and not game.witch_antidote:
            raise HTTPException(400, "解药已经用过。")
        if req.poison_target is not None and not game.witch_poison:
            raise HTTPException(400, "毒药已经用过。")
    finish_night(game, target, req.antidote, req.poison_target)
    return game.public_state(7)


@app.post("/api/games/{game_id}/speak")
async def speak(game_id: str, req: ActionRequest):
    game = get_game(game_id)
    if game.phase != "day":
        raise HTTPException(400, "当前不是白天讨论阶段。")
    human = game.player(7)
    if not human.alive:
        raise HTTPException(400, "你已出局，无法发言。")
    speech = (req.text or "").strip()
    if not speech:
        raise HTTPException(400, "发言内容不能为空。")
    if len(speech) > 60:
        raise HTTPException(400, "发言最多60个字符。")
    game.record(f"{human.name}：{speech}")
    order = [p for p in game.alive() if not p.is_human]
    random.shuffle(order)
    for player in order:
        line = local_speech(game, player)
        game.record(f"{player.name}：{line}")
        player.memory.append({"day": game.day, "speech": line})
    game.phase = "vote"
    game.record("讨论结束，请所有在场玩家投票。")
    return game.public_state(7)


@app.post("/api/games/{game_id}/vote")
async def vote(game_id: str, req: ActionRequest):
    game = get_game(game_id)
    if game.phase != "vote":
        raise HTTPException(400, "当前不是投票阶段。")
    if not game.player(7).alive:
        raise HTTPException(400, "你已出局，无法投票。")

    candidates = [p.seat for p in game.alive() if p.seat != 7]
    if game.vote_round > 0:
        candidates = [s for s in candidates if s in game.pk_seats]
    if req.target is not None and req.target not in candidates:
        raise HTTPException(400, "请选择有效的放逐对象，或选择弃票。")

    votes: dict[int, int | None] = {7: req.target}
    for voter in game.alive():
        if voter.seat == 7:
            continue
        options = [s for s in candidates if s != voter.seat]
        votes[voter.seat] = random.choice(options) if options and random.random() > 0.12 else None
    game.last_votes = votes
    tally: dict[int, int] = {}
    for target in votes.values():
        if target is not None:
            tally[target] = tally.get(target, 0) + 1
    game.record("投票明细：" + "、".join(f"{game.player(s).name}→{game.player(t).name if t is not None else '弃票'}" for s, t in votes.items()))
    if not tally:
        game.record("本轮无人获得选票，暂不放逐。")
        game.vote_round = 0
        game.day += 1
        game.phase = "night"
        return game.public_state(7)

    high = max(tally.values())
    tied = sorted(s for s, count in tally.items() if count == high)
    if len(tied) > 1:
        if game.vote_round < 2:
            game.vote_round += 1
            game.pk_seats = tied
            game.record("出现平票，进入PK发言与重新投票。")
            return game.public_state(7)
        game.record("两轮PK后仍然平票，本轮无人出局。")
        game.vote_round = 0
        game.pk_seats = []
        game.day += 1
        game.phase = "night"
        return game.public_state(7)

    eliminated = game.player(tied[0])
    eliminated.alive = False
    game.record(f"投票结果：{eliminated.name} 被放逐。")
    if eliminated.role == "猎人":
        if eliminated.seat == 7:
            game.pending_hunter = 7
            game.phase = "hunter"
            return game.public_state(7)
        targets = [p for p in game.alive() if p.seat != eliminated.seat]
        if targets:
            shot = random.choice(targets)
            shot.alive = False
            game.record(f"猎人发动技能，{shot.name} 离开了酒馆。")
    game.check_winner()
    if not game.winner:
        game.vote_round = 0
        game.pk_seats = []
        game.day += 1
        game.phase = "night"
    return game.public_state(7)


@app.post("/api/games/{game_id}/hunter")
async def hunter(game_id: str, req: ActionRequest):
    game = get_game(game_id)
    if game.phase != "hunter" or game.pending_hunter != 7:
        raise HTTPException(400, "当前没有你的猎人技能待处理。")
    if req.target is not None:
        valid_living_target(game, req.target)
        game.player(req.target).alive = False
        game.record(f"猎人发动技能，{game.player(req.target).name} 离开了酒馆。")
    else:
        game.record("猎人选择不发动技能。")
    game.pending_hunter = None
    game.check_winner()
    if not game.winner:
        game.vote_round = 0
        game.pk_seats = []
        game.day += 1
        game.phase = "night"
    return game.public_state(7)
