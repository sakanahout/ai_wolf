# Twilight Tavern V1.0 — API Contract

Status: Implemented baseline on refactor/core-engine-architecture. The FastAPI adapter currently exposes the compatible /api/games routes; the versioned /api/v1 transport and WebSocket stream remain future work.

## 1. Transport

- FastAPI REST for commands and queries.
- WebSocket for server-pushed phase, speech, timer, and event updates.
- HTTPS/WSS in deployed environments.
- All endpoints are versioned under /api/v1.
- The authenticated session determines the player's seat. A client-supplied seat_id is never sufficient authorization.

## 2. Core resources

### Create game
POST /api/v1/games

Request:
```json
{
  "display_name": "旅人",
  "board_config_id": "classic_8",
  "rules_config_id": "classic_werewolf_v1"
}
```

Response:
```json
{
  "game_id": "opaque-id",
  "player_session": "signed-session-token",
  "status": "lobby",
  "board": {"seat_count": 8, "role_counts": {"狼人": 2, "预言家": 1, "女巫": 1, "猎人": 1, "平民": 3}}
}
```

The response must not contain any player's role.

### Start game
POST /api/v1/games/{game_id}/start

Server validates configured role counts and seat allocation, shuffles roles, records the assignment privately, and starts ROLE_REVEAL.

### Get viewer state
GET /api/v1/games/{game_id}/state

Returns only the authenticated viewer's projection:
- public game status, phase, round, seat labels, alive/dead, public logs
- viewer's own role and private ability state
- wolf teammate list only for a living Wolf
- legal_actions for this viewer
- no other hidden role, private action, AI chain-of-thought, or moderator state

### Submit action
POST /api/v1/games/{game_id}/actions

Request:
```json
{
  "phase_instance_id": "opaque-phase-id",
  "idempotency_key": "client-generated-unique-key",
  "action_type": "seer_check",
  "target_seat": 4,
  "payload": {}
}
```

Response:
```json
{
  "accepted": true,
  "action_id": "opaque-action-id",
  "phase_status": "waiting_for_others"
}
```

The server derives actor seat from the authenticated session. It validates role, phase, alive status, target, resource availability, and duplicate submission.

### Get event history
GET /api/v1/games/{game_id}/events?after={event_id}

Returns the viewer-authorized event stream only. Private events are filtered server-side.

### Reconnect / WebSocket
WS /api/v1/games/{game_id}/stream

On connection, server sends a viewer-specific snapshot, then authorized events. Reconnect supports a last-seen event cursor.

## 3. Legal action descriptor

Example:
```json
{
  "phase": "night_witch",
  "phase_instance_id": "phase-opaque",
  "legal_actions": [
    {"type": "witch_save", "enabled": true, "target_options": [0, 2, 3]},
    {"type": "witch_poison", "enabled": true, "target_options": [1, 2, 4, 5, 6, 7]},
    {"type": "witch_skip", "enabled": true}
  ]
}
```

The UI renders only the actions supplied by the server. It does not infer a role's ability from client-side assumptions.

## 4. Public/private projection model

### Public
- game id (or public alias), board id, phase, round
- seat number, display name, alive/dead
- public speech, public vote results, public announcements
- active speaker and public timer
- game result when finished

### Player-private
- own role
- own legal actions and ability charges
- Seer results
- Witch's private victim notification and potion status
- own action acknowledgements

### Wolf-team-private
- living wolf teammate identities
- private wolf discussion and pack target preferences
- only available to living Wolves

### Moderator-only
- complete role assignment
- all private actions and causes of death
- AI request/validation diagnostics
- full event payloads

Never serialize moderator-only state into a normal response and attempt to hide it in the browser.

## 5. AI agent interface

Internal application interface (not exposed as a public player endpoint):
- observe(viewer_projection, agent_memory) -> observation
- decide(task_type, observation, allowed_actions, output_schema) -> structured decision
- validate(decision, allowed_actions) -> accepted decision or retry/fallback

AI output must be JSON/schema validated. The engine validates it again. AI reasoning traces are private diagnostics and are not shown to other players or included in public logs.

## 6. Error contract

Use stable machine-readable error codes:
- GAME_NOT_FOUND
- SESSION_INVALID
- PLAYER_DEAD
- WRONG_PHASE
- ACTION_NOT_ALLOWED
- INVALID_TARGET
- RESOURCE_EXHAUSTED
- DUPLICATE_ACTION
- PHASE_EXPIRED
- GAME_FINISHED
- AI_UNAVAILABLE (only for internal orchestration; safe fallback policy applies)

Return a concise localized user message separately from the error code.

## 7. Security acceptance tests

1. Seat A cannot query seat B's role endpoint or private state.
2. Public state contains no hidden role values.
3. Non-Wolves cannot read wolf teammate list or wolf chat.
4. Non-Seers cannot read Seer results.
5. Non-Witches cannot read Witch victim/action data.
6. AI agents receive only their authorized projection.
7. Replayed event history is filtered by viewer permissions.
8. Client cannot impersonate another seat by changing request JSON.
9. Duplicate or stale action requests do not apply twice.
10. Seat 0 is authorized and processed exactly like any other seat.


## 8. Current implementation notes

- `app.py` uses `GameApplication`; the legacy `engine.py` is no longer the active web-game rules path.
- The browser receives a per-player session token and sends it in `X-Player-Session`. The token is retained locally to support refresh/reconnect while the in-memory process remains alive.
- `AIController` receives only `ai_view` and its `legal_actions`; its output is checked again by `GameApplication.submit_ai_action` before reaching `RuleEngine`.
- Daytime speech uses an ordered seat list. Each speech is validated by the engine, appended to public events, and the last speech advances the game to voting.
- Current game/session storage is in memory. Restart recovery, durable event storage, WebSocket push, phase timers, and TTS are not yet implemented.
