from __future__ import annotations
import random, uuid
from typing import Optional
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from engine import Game, local_speech, new_game, ROLE_TEAM, DEFAULT_BOARD
from ai_provider import generate_speech, choose_vote, provider_status

app=FastAPI(title="暮色酒馆",version="1.0.0")
app.mount("/static",StaticFiles(directory="static"),name="static")
GAMES:dict[str,Game]={}

@app.get("/")
async def home(): return FileResponse("static/index.html")
@app.get("/healthz")
async def health(): return {"status":"ok","service":"twilight-tavern","version":"1.0.0"}

@app.get("/api/ai-status")
async def ai_status(): return provider_status()

class StartRequest(BaseModel):
    name:str=Field(default="旅人",max_length=16)
    board:Optional[dict]=None
class ActionRequest(BaseModel):
    seat:int=7
    target:Optional[int]=None
    text:Optional[str]=None
    antidote:bool=False
    poison_target:Optional[int]=None
    skip:bool=False

def game_or_404(gid):
    g=GAMES.get(gid)
    if not g: raise HTTPException(404,"对局不存在，请重新开始。")
    return g
def living_target(g,seat,exclude=()):
    if seat is None or seat<0 or seat>=len(g.players): raise HTTPException(400,"请选择有效座位。")
    p=g.player(seat)
    if not p.alive or seat in exclude: raise HTTPException(400,"该玩家不能作为目标。")
    return p
def human(g): return g.player(g.human_seat)
def private_ai_action(g,role):
    candidates=[p for p in g.alive() if p.role!=role]
    return random.choice(candidates).seat if candidates else None

def resolve_night(g,human_action):
    # Resolve all roles simultaneously; public announcements never disclose causes.
    wolves=[p for p in g.alive() if p.role=="狼人"]
    good=[p for p in g.alive() if p.role!="狼人"]
    target=None
    if wolves:
        if any(p.is_human for p in wolves): target=human_action.get("wolf_target")
        else: target=human_action.get("wolf_target", g.night_victim)
        if target is None and not any(p.is_human for p in wolves): target=random.choice(good).seat if good else None
    wolf_attack_target=target
    seer=next((p for p in g.alive() if p.role=="预言家"),None)
    if seer and not seer.is_human:
        pool=[p for p in g.alive() if p.seat!=seer.seat]
        if pool:
            chosen=random.choice(pool); g.seer_results.setdefault(seer.seat,{})[chosen.seat]="狼人" if chosen.role=="狼人" else "好人"
    witch=next((p for p in g.alive() if p.role=="女巫"),None)
    antidote=False; poison=None
    if witch and witch.is_human:
        antidote=bool(human_action.get("antidote"))
        poison=human_action.get("poison_target")
    elif witch:
        if target is not None and g.witch_antidote and random.random()<0.28: antidote=True
        if g.witch_poison and random.random()<0.10:
            wolves_alive=[p for p in g.alive() if p.role=="狼人"]
            if wolves_alive: poison=wolves_alive[0].seat
    if antidote and target is not None and g.witch_antidote:
        g.witch_antidote=False; target=None
    if poison is not None and g.witch_poison:
        living_target(g,poison)
        g.witch_poison=False; g.player(poison).alive=False
    if target is not None: g.player(target).alive=False
    g.night_victim=target
    seer_actions=[]
    for seer_seat, results in g.seer_results.items():
        if results:
            last_seat,last_result=list(results.items())[-1]
            seer_actions.append({"seer":g.player(seer_seat).name,"target":g.player(last_seat).name,"result":last_result})
    g.night_history.append({"day":g.day,"wolf_target":g.player(wolf_attack_target).name if wolf_attack_target is not None else None,
        "antidote":bool(antidote),"poison_target":g.player(poison).name if poison is not None else None,"seer":seer_actions})
    g.judge_line="天亮了。请睁眼。"
    g.record(g.judge_line)
    departed=[]
    if target is not None: departed.append(g.player(target).name)
    if poison is not None: departed.append(g.player(poison).name)
    if not departed: g.record("昨夜平安无事。")
    else:
        for name in dict.fromkeys(departed): g.record(f"昨夜，{name}离开了酒馆。")
    g.record("当前存活玩家："+ "、".join(p.name for p in g.alive()))
    g.night_actions={}
    g.check_winner()
    if not g.winner: g.phase="day"; g.night_step=""; g.speeches=[]

def ai_vote(g,voter,candidates):
    # Lightweight local agent: wolves avoid teammates; villagers use public speech and suspicion.
    valid=[s for s in candidates if s!=voter.seat and g.player(s).alive]
    if not valid:return None
    if voter.role=="狼人":
        valid=[s for s in valid if g.player(s).role!="狼人"] or valid
    scores=[]
    for seat in valid:
        p=g.player(seat)
        score=random.random()
        # Local agents use only public information, never hidden role assignments.
        if voter.suspicion.get(seat): score+=voter.suspicion[seat]
        recent=[x for x in g.speeches[-16:] if x.get("seat")==seat]
        if recent and any(word in recent[-1].get("text","") for word in ("带节奏","划水","不一致","怀疑")): score+=0.25
        scores.append((score,seat))
    return max(scores)[1] if random.random()>0.12 else None

def advance_after_exile(g,exiled):
    if exiled.role=="猎人" and exiled.seat==g.human_seat:
        g.pending_hunter=exiled.seat; g.phase="hunter"; return
    if exiled.role=="猎人" and exiled.alive is False:
        # AI hunter's shot is resolved only on voting exile.
        targets=[p for p in g.alive() if p.seat!=exiled.seat]
        if targets:
            shot=random.choice(targets); shot.alive=False; g.record(f"{shot.name}离开了酒馆。")
    g.check_winner()
    if not g.winner:
        g.day+=1; g.phase="night"; g.night_step="wolves"; g.vote_round=0; g.pk_seats=[]; g.votes={}; g.voted=[]

@app.post("/api/games")
async def start(req:StartRequest):
    if req.board is not None: raise HTTPException(400,"当前版本固定为标准8人局。")
    gid=str(uuid.uuid4())[:8]
    try:
        g=new_game(gid,"玩家")
    except (ValueError,KeyError,TypeError) as exc:
        raise HTTPException(400,str(exc))
    GAMES[gid]=g
    g.judge_line="欢迎各位玩家，游戏正式开始，天黑请闭眼。"
    g.record(g.judge_line)
    return g.public_state(g.human_seat)
@app.get("/api/games/{gid}")
async def state(gid):
    g=game_or_404(gid)
    me=human(g)
    if g.phase=="night" and me.role=="女巫" and g.night_victim is None:
        wolves=[p for p in g.alive() if p.role=="狼人"]
        good=[p for p in g.alive() if p.role!="狼人"]
        if wolves and not any(p.is_human for p in wolves) and good:
            g.night_victim=random.choice(good).seat
    if g.phase=="night" and me.role=="狼人" and me.alive:
        g.judge_line="狼人请睁眼，与狼队友商量并选择今晚的袭击目标。"
        candidates=[p for p in g.alive() if p.role!="狼人"]
        if candidates and "wolf_advice" not in g.night_actions:
            advised=random.choice(candidates)
            g.night_actions["wolf_advice"]={"target":advised.seat,"name":advised.name,"reason":"AI队友建议结合白天发言选择目标；你可以自行更改。"}
            g.night_actions["wolf_discussion"]=[{"name":p.name,"line":random.choice(["我倾向于优先处理逻辑最清晰、可能带领好人判断的人。","可以考虑昨晚信息较多的目标，减少好人阵营的线索。","我建议结合发言与投票倾向商量目标。"])} for p in g.alive() if p.role=="狼人" and not p.is_human]
    elif g.phase=="night" and me.role=="预言家" and me.alive:
        g.judge_line="预言家请睁眼，选择一名玩家查验。"
    elif g.phase=="night" and me.role=="女巫" and me.alive:
        g.judge_line="女巫请睁眼。昨夜离场的是："+(g.player(g.night_victim).name if g.night_victim is not None else "无人")+"。你可以选择是否使用解药或毒药。"
    return g.public_state(g.human_seat)

@app.post("/api/games/{gid}/night")
async def night(gid,req:ActionRequest):
    g=game_or_404(gid); me=human(g)
    if g.phase!="night": raise HTTPException(400,"当前不是夜晚。")
    if not me.alive: raise HTTPException(400,"你已出局，不能行动。")
    if me.role=="女巫" and g.night_victim is None:
        wolves=[p for p in g.alive() if p.role=="狼人"]
        good=[p for p in g.alive() if p.role!="狼人"]
        if wolves and not any(p.is_human for p in wolves) and good:
            g.night_victim=random.choice(good).seat
    action={}
    if me.role=="狼人":
        excluded={p.seat for p in g.players if p.role=="狼人"}
        living_target(g,req.target,excluded); action["wolf_target"]=req.target
        g.night_actions["wolf_discussion"]=[{"name":p.name,"line":random.choice(["我倾向于选择发言比较突出的目标。","建议优先考虑对好人阵营威胁较大的玩家。","我同意先结合场上信息再决定目标。"])} for p in g.alive() if p.role=="狼人" and not p.is_human]
    else:
        wolves=[p for p in g.alive() if p.role=="狼人"]
        good=[p for p in g.alive() if p.role!="狼人"]
        if wolves and not any(p.is_human for p in wolves):
            action["wolf_target"]=g.night_victim if g.night_victim is not None else (random.choice(good).seat if good else None)
    if me.role=="预言家":
        g.judge_line="预言家请睁眼，选择一名玩家查验。"
        p=living_target(g,req.target,{me.seat})
        g.seer_results.setdefault(me.seat,{})[p.seat]="狼人" if p.role=="狼人" else "好人"
        g.record("你完成了查验。")
    elif me.role=="女巫":
        g.judge_line="女巫请睁眼。昨夜离场的是："+(g.player(g.night_victim).name if g.night_victim is not None else "无人")+"。是否使用解药？是否使用毒药？"
        if req.antidote and (not g.witch_antidote or g.night_victim is None): raise HTTPException(400,"当前无法使用解药。")
        if req.poison_target is not None:
            if not g.witch_poison: raise HTTPException(400,"毒药已经用过。")
            living_target(g,req.poison_target,{me.seat})
        action.update({"antidote":req.antidote,"poison_target":req.poison_target})
    resolve_night(g,action)
    return g.public_state(me.seat)

@app.post("/api/games/{gid}/speak")
async def speak(gid,req:ActionRequest):
    g=game_or_404(gid); me=human(g)
    if g.phase!="day": raise HTTPException(400,"当前不是白天讨论阶段。")
    if not me.alive: raise HTTPException(400,"你已出局，不能发言。")
    line=(req.text or "").strip()
    if not req.skip and (not line or len(line)>60): raise HTTPException(400,"发言需为1至60个字符。")
    if not req.skip:
        g.speeches.append({"seat":me.seat,"name":me.name,"text":line,"is_human":True})
        g.record(f"{me.name}：{line}")
    for p in g.alive():
        if p.is_human: continue
        fallback=local_speech(g,p)
        speech=await generate_speech(g,p,fallback)
        g.speeches.append({"seat":p.seat,"name":p.name,"text":speech,"is_human":False})
        g.record(f"{p.name}：{speech}")
    g.phase="vote"; g.votes={}; g.voted=[]
    g.record("讨论结束，请投票。")
    return g.public_state(me.seat)

@app.post("/api/games/{gid}/pk-speak")
async def pk_speak(gid,req:ActionRequest):
    g=game_or_404(gid); me=human(g)
    if g.phase!="pk_speech": raise HTTPException(400,"当前不是PK发言阶段。")
    if not me.alive: raise HTTPException(400,"你已出局，不能发言。")
    if me.seat in g.pk_seats:
        line=(req.text or "").strip()
        if not req.skip and (not line or len(line)>60): raise HTTPException(400,"PK发言需为1至60个字符。")
        if not req.skip:
            g.speeches.append({"seat":me.seat,"name":me.name,"text":line,"is_human":True})
            g.record(f"{me.name}（PK）：{line}")
    for seat in g.pk_seats:
        p=g.player(seat)
        if p.is_human or not p.alive: continue
        fallback=local_speech(g,p)
        speech=await generate_speech(g,p,fallback)
        g.speeches.append({"seat":p.seat,"name":p.name,"text":speech,"is_human":False})
        g.record(f"{p.name}（PK）：{speech}")
    g.phase="vote"
    g.record("PK发言结束，开始重新投票。")
    return g.public_state(me.seat)

@app.post("/api/games/{gid}/vote")
async def vote(gid,req:ActionRequest):
    g=game_or_404(gid); me=human(g)
    if g.phase!="vote": raise HTTPException(400,"当前不是投票阶段。")
    if not me.alive: raise HTTPException(400,"你已出局，不能投票。")
    allowed=g.pk_seats if g.vote_round else [p.seat for p in g.alive()]
    if req.target is not None and (req.target not in allowed or req.target==me.seat or not g.player(req.target).alive):
        raise HTTPException(400,"投票目标无效。")
    votes={me.seat:req.target}
    for p in g.alive():
        if p.is_human: continue
        fallback=ai_vote(g,p,allowed)
        votes[p.seat]=await choose_vote(g,p,allowed,fallback)
    g.votes=votes
    detail="、".join(f"{g.player(s).name}→{g.player(t).name if t is not None else '弃票'}" for s,t in votes.items())
    g.record("投票明细："+detail)
    tally={}
    for t in votes.values():
        if t is not None:tally[t]=tally.get(t,0)+1
    g.vote_history.append({"day":g.day,"round":g.vote_round+1,"votes":{g.player(s).name:(g.player(t).name if t is not None else "弃票") for s,t in votes.items()},"tally":{g.player(s).name:n for s,n in tally.items()}})
    if not tally:
        g.record("全员弃票，本轮无人出局。"); g.day+=1; g.phase="night"; g.vote_round=0; g.pk_seats=[]
        return g.public_state(me.seat)
    high=max(tally.values()); tied=sorted(s for s,n in tally.items() if n==high)
    if len(tied)>1:
        if g.vote_round<2:
            g.vote_round+=1; g.pk_seats=tied; g.phase="pk_speech"
            g.record("出现平票，候选玩家进入PK发言。")
        else:
            g.record("PK后仍然平票，本轮无人出局。"); g.day+=1; g.phase="night"; g.vote_round=0; g.pk_seats=[]
        return g.public_state(me.seat)
    out=g.player(tied[0]); out.alive=False; g.record(f"投票结果：{out.name}被放逐。")
    g.record("当前存活玩家："+ "、".join(p.name for p in g.alive()))
    advance_after_exile(g,out)
    return g.public_state(me.seat)

@app.post("/api/games/{gid}/advance")
async def advance_spectator(gid):
    g=game_or_404(gid); me=human(g)
    if me.alive: raise HTTPException(400,"玩家仍在场，不能使用旁观推进。")
    if g.phase=="finished": return g.public_state(me.seat)
    if g.phase=="hunter" and g.pending_hunter==me.seat:
        raise HTTPException(400,"你是猎人，请先决定是否发动技能。")
    if g.phase=="night":
        resolve_night(g,{})
    elif g.phase=="day":
        for p in g.alive():
            if p.is_human: continue
            fallback=local_speech(g,p)
            speech=await generate_speech(g,p,fallback)
            g.speeches.append({"seat":p.seat,"name":p.name,"text":speech,"is_human":False})
            g.record(f"{p.name}：{speech}")
        g.phase="vote"; g.votes={}; g.voted=[]
        g.record("讨论结束，请投票。")
    elif g.phase=="pk_speech":
        for seat in g.pk_seats:
            p=g.player(seat)
            if not p.alive: continue
            fallback=local_speech(g,p)
            speech=await generate_speech(g,p,fallback)
            g.speeches.append({"seat":p.seat,"name":p.name,"text":speech,"is_human":False})
            g.record(f"{p.name}（PK）：{speech}")
        g.phase="vote"; g.record("PK发言结束，开始重新投票。")
    elif g.phase=="vote":
        allowed=g.pk_seats if g.vote_round else [p.seat for p in g.alive()]
        votes={p.seat:ai_vote(g,p,allowed) for p in g.alive() if not p.is_human}
        tally={}
        for target in votes.values():
            if target is not None:tally[target]=tally.get(target,0)+1
        g.votes=votes
        g.record("玩家已出局，AI继续完成本轮投票。")
        if not tally:
            g.record("全员弃票，本轮无人出局。")
            g.day+=1; g.phase="night"; g.night_step="wolves"; g.vote_round=0; g.pk_seats=[]
        else:
            high=max(tally.values()); tied=sorted(s for s,n in tally.items() if n==high)
            if len(tied)>1 and g.vote_round<2:
                g.vote_round+=1; g.pk_seats=tied; g.phase="pk_speech"
                g.record("出现平票，候选玩家进入PK发言。")
            elif len(tied)>1:
                g.record("PK后仍然平票，本轮无人出局。")
                g.day+=1; g.phase="night"; g.night_step="wolves"; g.vote_round=0; g.pk_seats=[]
            else:
                out=g.player(tied[0]); out.alive=False
                g.record(f"投票结果：{out.name}被放逐。")
                advance_after_exile(g,out)
    return g.public_state(me.seat)

@app.post("/api/games/{gid}/hunter")
async def hunter(gid,req:ActionRequest):
    g=game_or_404(gid); me=human(g)
    if g.phase!="hunter" or g.pending_hunter!=me.seat: raise HTTPException(400,"当前没有待处理的猎人技能。")
    if req.target is not None:
        p=living_target(g,req.target,{me.seat}); p.alive=False; g.record(f"{p.name}离开了酒馆。")
    else:g.record("你选择不发动技能。")
    g.pending_hunter=None; g.check_winner()
    if not g.winner: g.day+=1; g.phase="night"; g.night_step="wolves"; g.vote_round=0; g.pk_seats=[]
    return g.public_state(me.seat)
