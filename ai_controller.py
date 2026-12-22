from __future__ import annotations

import json
import os
from typing import Any

try:
    from openai import AsyncOpenAI
except ImportError:
    AsyncOpenAI = None


class AIDecisionError(Exception):
    pass


class AIController:
    """AI adapter that receives only a seat-scoped observation and legal actions."""

    def __init__(self) -> None:
        self.model = os.getenv("OPENAI_MODEL", "gpt-4.1-mini")
        self.client = (AsyncOpenAI(api_key=os.getenv("OPENAI_API_KEY"), timeout=10.0, max_retries=0)
                       if AsyncOpenAI is not None and os.getenv("OPENAI_API_KEY") else None)

    @staticmethod
    def fallback_action(view: dict[str, Any]) -> dict[str, Any]:
        actions = view.get("legal_actions", [])
        if not actions:
            raise AIDecisionError("No legal action available")
        preferred = ["witch_skip", "guard_skip", "hunter_skip", "abstain"]
        for kind in preferred:
            for action in actions:
                if action.get("type") == kind:
                    return {"action_type": kind, "target_seat": None}
        action = actions[0]
        targets = action.get("target_options", [])
        return {"action_type": action["type"], "target_seat": targets[0] if targets else None}

    async def choose_action(self, view: dict[str, Any]) -> dict[str, Any]:
        fallback = self.fallback_action(view)
        if self.client is None:
            return fallback
        actions = view.get("legal_actions", [])
        prompt_view = dict(view)
        prompt_view["events"] = list(view.get("events", []))[-30:]
        prompt = {"seat_view": prompt_view, "legal_actions": actions}
        try:
            response = await self.client.chat.completions.create(
                model=self.model,
                response_format={"type": "json_object"},
                messages=[
                    {"role": "system", "content": "你是正在进行真实对局的狼人杀玩家。先识别自己的身份、存活状态、当前阶段、队友信息和公开事件，再作出符合身份目标的策略决策：狼人应与队友协同并避免暴露；预言家结合已有查验和发言选择有信息价值的目标；女巫权衡救人与用毒；猎人只在有合理目标时开枪；好人依据公开证据推理。绝不使用视图之外的隐藏信息。只能从legal_actions中选择一个type和合法target_seat。只输出JSON：{\"action_type\":\"...\",\"target_seat\":null或整数}。"},
                    {"role": "user", "content": json.dumps(prompt, ensure_ascii=False)},
                ],
                temperature=0.4,
            )
            data = json.loads(response.choices[0].message.content or "{}")
            kind = data.get("action_type")
            target = data.get("target_seat")
            match = next((item for item in actions if item.get("type") == kind), None)
            if match is None:
                return fallback
            if "target_options" in match and target not in match["target_options"]:
                return fallback
            if "target_options" not in match and target is not None:
                return fallback
            return {"action_type": kind, "target_seat": target}
        except Exception:
            return fallback

    async def generate_speech(self, view: dict[str, Any]) -> str:
        if self.client is None:
            role = view.get("you", {}).get("role", "旅人")
            return "我会结合目前公开的信息继续观察，暂时不急于下结论。" if role != "狼人" else "我建议先梳理昨夜结果和每个人的发言，再决定投票方向。"
        try:
            response = await self.client.chat.completions.create(
                model=self.model,
                messages=[
                    {"role": "system", "content": "你是狼人杀游戏中的一名玩家。狼人应隐藏队友身份并自然融入讨论；好人应围绕公开证据推理；预言家可以使用自己已获得的查验结果。只能使用提供的席位视图和公开发言，不得声称知道视图之外的隐藏身份。用自然中文简短发言，约40至100字。"},
                    {"role": "user", "content": json.dumps({**view, "events": list(view.get("events", []))[-30:]}, ensure_ascii=False)},
                ],
                temperature=0.7,
            )
            return (response.choices[0].message.content or "我暂时没有更多补充。").strip()[:400]
        except Exception:
            return "我会结合目前公开的信息继续观察，暂时不急于下结论。"
