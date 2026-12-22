# Twilight Tavern V1.0 — Core Engine Audit & Architecture Plan

Date: 2026-12-22
Status: Audit baseline; no production code changed.

## 1. Repositories reviewed

### Reference implementation
- Repository: https://github.com/keeker765/ai_wolf
- Files reviewed: README.md, main.py, config.py, requirements.txt, logic/gamemanager.py, logic/game_utils.py, logic/player.py, logic/model_config.py, static/index.html.
- Declared stack: FastAPI, WebSocket, DashScope/Qwen-compatible integration, Python, HTML/CSS/JS.
- Existing roles: Wolf, Villager, Seer, Guard.
- Existing useful concepts: GameManager, Player objects, per-player memory, role-filtered information, AI speech/vote/action prompts, Seer result memory, Guard last-protected tracking, game logs, phase loop.

### Current Twilight Tavern implementation
- Repository: https://github.com/sakanahout/ai_wolf
- Production branch baseline: main at eed99ce37077ff3ec0fea1e8efa3d051b8e0f0de.
- Files reviewed: app.py, engine.py, requirements.txt, render.yaml, static/index.html.
- Declared stack: FastAPI, in-memory Game registry, OpenAI async client, single-page HTML/CSS/JS.
- Existing board: 8 seats, 1 human at seat 0 and 7 AI seats.
- Existing role counts: 2 Wolves, 1 Seer, 1 Witch, 1 Hunter, 3 Villagers.

## 2. Audit findings

### Reference project — reusable ideas, not production-ready to copy
1. GameManager centralizes round progression and phase work; this is a useful starting concept.
2. Player encapsulates role, alive state, Seer checks, Guard history, model identity, and reasoning memory.
3. Role-aware prompt construction and per-player filtered history are useful concepts.
4. Night/day logs provide a foundation for replay and debugging.
5. The project is a six-player prototype with only Wolf, Villager, Seer, and Guard. It does not implement Witch or Hunter.
6. The API in main.py returns role fields for all players in create/get game responses; this is an information leak if exposed to ordinary clients.
7. Some phase and vote handling has edge cases (including truthiness checks that mishandle seat 0); it must be rewritten and tested, not copied.
8. The reference project uses a single global in-memory game dictionary and has no durable multi-instance game store.

### Current implementation — prototype limitations
1. engine.py only defines role counts, Player/Game dataclasses, public_state, a simple winner check, and random role assignment.
2. app.py resolves the entire night in one request. For a non-Wolf human, the submitted target is ignored; AI Wolves choose a victim and the victim is marked dead immediately.
3. Witch antidote/poison flags exist in the dataclass but are not used by the night resolver.
4. Seer results are declared but no Seer action endpoint or resolution exists.
5. Hunter has no death-triggered skill resolution.
6. There is no structured phase/action state machine, action queue, action validation by role, or resolution pipeline.
7. AI day speeches are generated in a batch after the human submits speech; there is no seat-by-seat turn controller.
8. AI votes select the first eligible seat, not a reasoning-based target.
9. AI memory stores only its own previous speech; it does not maintain a properly separated public observation history and private role knowledge.
10. The frontend shows the player's role in the top status bar but has no explicit role-reveal interaction. It renders a generic night target selector for every role.
11. The game state is stored only in process memory; a service restart loses games. There is no durable event log or replay endpoint.
12. The current implementation must not be deployed as a complete rules engine.

## 3. Product target

V1.0:
- 8 seats: 1 human + 7 AI.
- Default role deck: 2 Wolves, 1 Seer, 1 Witch, 1 Hunter, 3 Villagers.
- All counts, seat count, role abilities, phase order, and win conditions must be driven by a board/rules configuration. Do not hard-code eight seats or role quantities in engine logic.
- Future board presets must support 9, 12, and custom seat/role configurations without rewriting the engine.
- AI identities/providers are presentation metadata; the game engine must not depend on a specific model vendor.
- Existing Render service and current UI remain untouched until a tested replacement is ready.

## 4. Target architecture

### A. Domain layer — pure game rules
- Game, Player, RoleDefinition, BoardConfig, RulesConfig.
- Phase state machine and legal transition table.
- Action types: wolf_vote, seer_check, witch_save, witch_poison, hunter_shot, speech, vote, abstain, tie_revote, moderator/timeout actions.
- Action validation: alive status, role capability, phase, target eligibility, once-per-game resources, per-round restrictions.
- Resolution pipeline: collect actions -> validate -> resolve priority/interactions -> apply deaths/protections -> trigger death abilities -> check victory -> advance phase.
- No network calls or LLM calls inside the domain layer.

### B. Application/orchestration layer
- GameService coordinates commands and queries.
- TurnScheduler controls AI and human turns in deterministic order.
- AI decision calls happen outside domain rule functions; returned decisions are validated by the domain layer.
- Command idempotency prevents duplicate clicks/retries from applying an action twice.
- Event log is the source for replay and diagnostics.

### C. AI player layer
- Each AI seat has a stable provider/model identity and independent agent state.
- Separate public memory, private role knowledge, team knowledge, and ability results.
- AI receives only information that its seat is allowed to know.
- AI returns structured decisions (schema-validated JSON), with bounded retries and a safe fallback policy.
- AI speech, night action, and vote decisions are separate task types.
- Wolf-team coordination is visible only to living Wolves.
- Never send hidden roles, hidden actions, or moderator-only state to non-authorized agents.

### D. API / transport layer
- FastAPI REST commands and queries; WebSocket for state/event updates.
- Viewer-specific state projection: public state, human-private state, wolf-team-private state, moderator/debug state.
- No endpoint returns the full internal Game object to a normal player.
- Server-side authorization binds a client session to a seat; do not trust a client-supplied seat number alone.
- Structured event records include event id, game id, round, phase, actor, event type, public payload, and private payload visibility.

### E. Presentation layer
- Keep the existing Twilight Tavern visual identity and assets.
- UI is driven by server state and legal-action descriptors; do not infer role abilities from frontend-only conditionals.
- Role reveal is an explicit, clear first-entry interaction.
- Action area changes by phase and role: only legal controls are shown.
- Player seats, speaking order, timer, logs, vote feedback, night-action feedback, death state, and game result are separate components.
- Desktop and mobile use separate layouts over the same state/API model.

## 5. Proposed phase model

Lobby -> Role Reveal -> Night:
1. Wolf discussion / wolf target selection
2. Seer check
3. Witch decision (view victim; antidote and/or poison according to RulesConfig)
4. Resolve night actions
5. Hunter death-trigger resolution if applicable
6. Victory check

Day:
1. Morning announcement / deaths
2. Ordered speeches (human and AI)
3. Voting
4. Tie handling / revote according to RulesConfig
5. Exile resolution
6. Hunter death-trigger resolution if applicable
7. Victory check
8. Next night or Finished

The state machine must allow configurable role actions and skip actions for roles not present or players who are dead. Phase progression must never depend on a browser button alone.

## 6. Rule decisions that must be explicit in RulesConfig

Before implementation, define and test:
- Whether the Witch may save herself.
- Whether the Witch may use antidote and poison on the same night.
- Whether a Witch can use each potion once per game.
- Whether the Hunter may shoot when killed by poison, and whether other death causes trigger the skill.
- Whether the Hunter may abstain from shooting.
- Whether tie votes trigger a revote, no exile, or another configured rule.
- Whether Wolves win by parity or by a specific elimination condition.
- Whether Seer reports exact role or faction alignment.
- Whether the first night has special restrictions.
- Whether dead players can speak, observe, or use any post-death ability.

Do not silently assume these variants. Implement the rule profile as configuration and expose the selected profile in the room setup.

## 7. Security and correctness invariants

1. A player can read their own role and only explicitly authorized team/ability information.
2. Public player objects never contain hidden role values.
3. Dead players cannot perform ordinary actions.
4. Each required action can be submitted at most once per phase unless the rules explicitly permit revision.
5. Targets must exist, be alive, and satisfy role-specific constraints.
6. All action results are resolved on the server.
7. Every phase transition is legal and recorded.
8. Game end is checked after every death-resolution batch, including night deaths, poison, hunter shot, and exile.
9. A failed AI call cannot stall the game indefinitely; timeout/fallback behavior is explicit and logged.
10. Seat 0 is a valid seat and must never be lost through truthiness checks.
11. Replays and logs must redact private information according to viewer permissions.
12. Random role assignment and tie-breaking must be reproducible in test mode via an injected seed.

## 8. Implementation sequence and acceptance gates

### Gate 1 — Architecture and rule profile
- Agree on domain objects, phase model, role ability definitions, and rule variants.
- Deliver architecture diagram and API contract.

### Gate 2 — Deterministic rules engine
- No LLM required.
- Unit tests cover role distribution, legal actions, all role abilities, protection/kill interactions, vote/tie outcomes, death triggers, and win conditions.
- Simulated games complete without illegal phase transitions.

### Gate 3 — Human API and state projection
- Identity reveal, role-specific controls, private/public views, event log, replay.
- Security tests prove hidden roles cannot be read from public endpoints.

### Gate 4 — AI agents
- Seven independent agents, role-aware memory, legal structured actions, seat-ordered speech and reasoning votes.
- AI failure and timeout tests.

### Gate 5 — UI integration
- Connect existing PC/mobile UI to legal-action descriptors and server events.
- Visual and interaction acceptance.

### Gate 6 — Staging deployment
- Deploy only to a separate staging service or branch-connected preview.
- Keep Render production service on the current main branch until full acceptance.
- Promote after end-to-end test games pass.

## 9. Immediate next engineering task

Implement Gate 1 artifacts on the non-production branch:
- docs/CORE_ENGINE_AUDIT.md (this document)
- docs/GAME_STATE_MACHINE.md
- docs/API_CONTRACT.md

No production source files are modified by this audit commit.
