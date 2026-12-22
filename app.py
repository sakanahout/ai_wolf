from __future__ import annotations

import uuid
import random
import asyncio
from fastapi import FastAPI, HTTPException, Header
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from application import ApplicationError, GameApplication
from ai_controller import AIController
from core_engine import Phase

app = FastAPI(title="暮色酒馆 API", version="1.0.0")
app.mount("/static", StaticFiles(directory="static"), name="static")
games = GameApplication()
ai = AIController()


@app.get("/")
async def home():
    return FileResponse("static/index.html")


@app.get("/healthz")
async def health():
    return {"status": "ok", "service": "dusk-tavern", "engine": "core_engine"}


class StartRequest(BaseModel):
    name: str = Field(default="旅人", min_length=1, max_length=16)


class ActionRequest(BaseModel):
    action_type: str
    target_seat: int | None = None


class SpeechRequest(BaseModel):
    content: str = Field(min_length=1, max_length=60)


def fail(exc: ApplicationError):
    raise HTTPException(status_code=400, detail={"code": exc.code, "message": exc.message})


def state_for(game_id: str, session: str):
    return games.viewer_state(game_id, session)


async def advance_ai(game_id: str):
    game = games.games[game_id]
    safety = 0
    while safety < 100 and game.winner is None:
        safety += 1
        phase = game.phase
        if phase in {Phase.NIGHT_GUARD, Phase.NIGHT_WOLF, Phase.NIGHT_SEER,
                     Phase.NIGHT_WITCH, Phase.HUNTER_RESOLUTION,
                     Phase.DAY_VOTE, Phase.TIE_RESOLUTION}:
            acted = False
            if phase in {Phase.DAY_VOTE, Phase.TIE_RESOLUTION}:
                seats = [p.seat for p in game.living() if not p.is_human and p.seat not in game.votes]
            elif phase == Phase.HUNTER_RESOLUTION:
                if game.pending_hunter is not None and game.player(game.pending_hunter).is_human:
                    return
                seats = [game.pending_hunter] if game.pending_hunter is not None else []
            else:
                seats = [p.seat for p in game.living() if not p.is_human]
            for seat in seats:
                view = games.ai_view(game_id, seat)
                if not view["legal_actions"]:
                    continue
                decision = await ai.choose_action(view)
                try:
                    games.submit_ai_action(game_id, seat, decision["action_type"], decision.get("target_seat"))
                    acted = True
                except ApplicationError:
                    fallback = AIController.fallback_action(view)
                    games.submit_ai_action(game_id, seat, fallback["action_type"], fallback.get("target_seat"))
                    acted = True
                if game.phase != phase:
                    break
            if acted:
                continue
            if phase in {Phase.DAY_VOTE, Phase.TIE_RESOLUTION} and 0 in game.votes:
                return
            return
        if phase == Phase.NIGHT_RESOLUTION:
            games.engine.resolve_night(game)
            continue
        if phase == Phase.MORNING:
            games.start_day_speech(game_id)
            continue
        if phase == Phase.DAY_SPEECH:
            if game.speech_cursor >= len(game.speech_order):
                game.phase = Phase.DAY_VOTE
                continue
            # Process exactly the current speaker. A later human turn must not
            # block AI speakers scheduled before that human turn.
            seat = game.speech_order[game.speech_cursor]
            if game.player(seat).is_human:
                return
            view = games.ai_view(game_id, seat)
            speech = await ai.generate_speech(view)
            if (game.phase == Phase.DAY_SPEECH
                    and game.speech_cursor < len(game.speech_order)
                    and game.speech_order[game.speech_cursor] == seat):
                games.submit_ai_speech(game_id, seat, speech)
            continue
        return


@app.post("/api/games")
async def start_game(req: StartRequest):
    game_id = uuid.uuid4().hex[:10]
    ai_names = [f"{ai.model} · AI-{i}" for i in range(1, 8)]
    random.shuffle(ai_names)
    names = [req.name.strip() or "旅人"] + ai_names
    try:
        created = games.create(game_id, names, human_seat=0)
        games.engine.begin_night(games.games[game_id])
        await advance_ai(game_id)
        state = state_for(game_id, created["player_session"])
        state["player_session"] = created["player_session"]
        return state
    except ApplicationError as exc:
        fail(exc)


@app.get("/api/games/{game_id}")
async def get_state(game_id: str, x_player_session: str = Header(default="")):
    try:
        return state_for(game_id, x_player_session)
    except ApplicationError as exc:
        fail(exc)


@app.post("/api/games/{game_id}/actions")
async def submit_action(game_id: str, req: ActionRequest,
                        x_player_session: str = Header(default=""),
                        idempotency_key: str = Header(default="")):
    try:
        result = games.submit_action(game_id, x_player_session, req.action_type,
                                     req.target_seat, idempotency_key or uuid.uuid4().hex)
        await advance_ai(game_id)
        result["state"] = state_for(game_id, x_player_session)
        return result
    except ApplicationError as exc:
        fail(exc)


@app.post("/api/games/{game_id}/speak")
async def submit_speech(game_id: str, req: SpeechRequest,
                        x_player_session: str = Header(default="")):
    try:
        games.submit_speech(game_id, x_player_session, req.content)
        await advance_ai(game_id)
        return state_for(game_id, x_player_session)
    except ApplicationError as exc:
        fail(exc)


@app.post("/api/games/{game_id}/vote")
async def vote_compat(game_id: str, target: int | None = None,
                      x_player_session: str = Header(default="")):
    try:
        games.submit_action(game_id, x_player_session,
                            "abstain" if target is None else "vote",
                            target, uuid.uuid4().hex)
        await advance_ai(game_id)
        return state_for(game_id, x_player_session)
    except ApplicationError as exc:
        fail(exc)
