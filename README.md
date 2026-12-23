# 暮色酒馆 · Twilight Tavern

暗黑奇幻风格的单人狼人杀网页游戏：1 名人类玩家与 7/8/11 名 AI 玩家同桌。

## 当前版本能力

- 8 人经典、9 人进阶、12 人标准板子。
- 人类玩家固定最后一个座位；身份每局随机。
- 狼人、预言家、女巫、猎人、平民角色流程。
- 女巫解药/毒药、预言家查验、猎人被投票放逐后开枪。
- 白天发言、投票、平票 PK 发言与重投。
- 玩家出局后可以旁观并推进 AI 对局。
- 本地 AI 默认可玩；设置 OpenAI API Key 后，AI 发言和投票尝试调用 OpenAI，失败自动回退本地策略。
- 公共座位信息不包含其他玩家身份；游戏结束才揭示全部身份。

## 本地运行

```bash
python -m venv .venv
source .venv/bin/activate  # Windows: .venv\\Scripts\\activate
pip install -r requirements.txt
uvicorn app:app --reload
```

浏览器打开 `http://127.0.0.1:8000`。

## 可选 OpenAI

设置环境变量后重启服务：

```bash
OPENAI_API_KEY=your_key
OPENAI_MODEL=gpt-4o-mini
```

不设置 Key 时使用本地 AI。真实 API 是否可用可通过 `/api/ai-status` 查看当前模式；请求失败时会自动 fallback。

## 测试

```bash
python -m unittest discover -v
python -m compileall -q app.py engine.py ai_provider.py
```

## API 概览

- `POST /api/games`：新建对局，可传入 board 配置。
- `GET /api/games/{id}`：获取当前玩家可见状态。
- `POST /api/games/{id}/night`：提交夜间技能。
- `POST /api/games/{id}/speak`：提交白天发言。
- `POST /api/games/{id}/pk-speak`：提交 PK 发言。
- `POST /api/games/{id}/vote`：投票或弃票。
- `POST /api/games/{id}/hunter`：发动或放弃猎人技能。
- `POST /api/games/{id}/advance`：玩家出局后推进旁观对局。
- `GET /healthz`：健康检查。

## 当前限制

- 对局状态目前保存在服务进程内存，服务重启会清空对局。
- 当前 AI 以本地策略和可选 LLM 为主，尚未达到高水平狼人杀推理代理。
- 现有界面已实现响应式基础布局；完整角色立绘、环境图、音效、TTS、逐字动画和最终美术验收仍需集成与测试。
- 自动化测试覆盖引擎和部分 API 流程；尚未完成真实浏览器端端到端整局回归。

本项目开发分支为 `rebuild/original-v1`。未经授权，不要部署或修改生产 `main`。
