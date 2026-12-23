from __future__ import annotations
import json
import os
from openai import AsyncOpenAI

MODEL=os.getenv("OPENAI_MODEL","gpt-4o-mini")
_client=None

def provider_status():
    return {"mode":"openai" if os.getenv("OPENAI_API_KEY") else "local","model":MODEL if os.getenv("OPENAI_API_KEY") else "本地模板AI"}

async def generate_speech(game, player, fallback):
    key=os.getenv("OPENAI_API_KEY")
    if not key: return fallback
    try:
        client=AsyncOpenAI(api_key=key,timeout=8.0,max_retries=0)
        alive=[{"seat":p.seat,"name":p.name,"alive":p.alive} for p in game.players]
        private={"role":player.role}
        if player.role=="狼人":
            private["teammates"]=[p.seat for p in game.players if p.role=="狼人" and p.seat!=player.seat]
        if player.role=="预言家":
            private["checks"]=game.seer_results.get(player.seat,{})
        prompt={"day":game.day,"alive_players":alive,"private_role_info":private,
                "recent_public_speeches":game.speeches[-12:],"instruction":"请以狼人杀玩家身份进行中文发言，40至60字以内。不要泄露AI身份，不要声称知道未获得的信息。"}
        result=await client.chat.completions.create(model=MODEL,temperature=0.75,
            messages=[{"role":"system","content":"你是暮色酒馆狼人杀中的一名真实参赛角色。遵守身份信息边界，只能使用你拥有的信息。"},{"role":"user","content":json.dumps(prompt,ensure_ascii=False)}])
        text=(result.choices[0].message.content or "").strip()
        return text[:60] if text else fallback
    except Exception:
        return fallback

async def choose_vote(game, player, candidates, fallback):
    key=os.getenv("OPENAI_API_KEY")
    if not key:return fallback
    try:
        client=AsyncOpenAI(api_key=key,timeout=8.0,max_retries=0)
        prompt={"your_seat":player.seat,"your_role":player.role,
                "candidate_seats":candidates,"alive":[p.seat for p in game.alive()],
                "speeches":game.speeches[-16:],"instruction":"只返回JSON：{\"target\":候选座位整数或null}。不得投自己或候选列表之外。"}
        result=await client.chat.completions.create(model=MODEL,temperature=0.35,
            response_format={"type":"json_object"},
            messages=[{"role":"system","content":"你是狼人杀AI玩家，根据自己角色和公开信息进行策略投票。不要透露隐藏身份。"},{"role":"user","content":json.dumps(prompt,ensure_ascii=False)}])
        data=json.loads(result.choices[0].message.content or "{}")
        target=data.get("target")
        return target if target is None or target in candidates and target!=player.seat else fallback
    except Exception:
        return fallback
