# Twilight Tavern V1.0 — Game State Machine

Status: Design baseline on refactor/core-engine-architecture. No production source changed.

## 1. Design rules

- The server owns the authoritative state machine.
- The browser may display only actions returned as legal for the current viewer.
- Every command is validated against the current phase, actor, role, alive status, target, and rules configuration.
- Domain transitions are deterministic for a given state, accepted action set, rules profile, and random seed.
- AI calls are orchestration work; an LLM never directly mutates game state.
- Seat numbers are identifiers, not truthy/falsy values. Seat 0 is valid.

## 2. State shape

A Game contains:
- identity: game_id, board_config_id, rules_config_id, status
- seats: configured player records with seat_id, display identity, controller type, role, alive/dead status
- progression: round_number, phase, phase_instance_id, active_speaker, action_deadline
- resources: role ability charges and restrictions
- accepted_actions: server-validated actions scoped to a phase instance
- events: append-only event sequence
- winner/result: unresolved until victory check

Private data is stored separately from public projections:
- role assignment
- wolf team membership
- Seer results
- Witch victim/action choices
- private agent memory and reasoning
- moderator diagnostics

## 3. High-level phases

LOBBY
  -> ROLE_REVEAL
  -> NIGHT_WOLF
  -> NIGHT_SEER (skip if no living Seer)
  -> NIGHT_WITCH (skip if no living Witch)
  -> NIGHT_RESOLUTION
  -> HUNTER_RESOLUTION (only when a triggering death occurs and Hunter is eligible)
  -> VICTORY_CHECK
  -> MORNING_ANNOUNCEMENT
  -> DAY_SPEECH
  -> DAY_VOTE
  -> TIE_RESOLUTION (only when the configured tie policy requires it)
  -> EXILE_RESOLUTION
  -> HUNTER_RESOLUTION (if triggered)
  -> VICTORY_CHECK
  -> NIGHT_WOLF (next round) or FINISHED

The exact role-action sequence is selected by RulesConfig. Roles not present and dead role-holders are skipped.

## 4. Phase behavior

### LOBBY
- Collect human display name and board/rules selection.
- Validate seat count and role deck count.
- Create the configured player seats.
- Start only when the role deck exactly matches configured seat count.

### ROLE_REVEAL
- Assign roles on the server using an injected random source.
- Send each player a private role-reveal payload.
- Send public seat data with roles redacted.
- Reveal wolf teammates only to living Wolves when configured.
- Require acknowledgement or a short configured reveal interval before the first night.

### NIGHT_WOLF
- Living Wolves receive authorized teammate information and the shared wolf discussion channel.
- Each living Wolf submits a target preference; the engine validates that the target is alive and not on the wolf team.
- A configured wolf decision policy resolves preferences into one pack target.
- Human Wolf uses the same action contract as AI Wolves.
- If no living Wolves remain, skip this phase.

### NIGHT_SEER
- Living Seer selects one eligible target.
- Engine records the result privately and returns the configured result type (role or faction).
- Other seats never receive this result.
- If no living Seer remains, skip.

### NIGHT_WITCH
- If a living Witch exists, show the resolved wolf victim to the Witch only.
- Antidote and poison are separate action choices governed by RulesConfig and remaining charges.
- Validate self-save, simultaneous potion use, target eligibility, and once-per-game restrictions.
- If no living Witch remains, skip.

### NIGHT_RESOLUTION
- Resolve the accepted wolf target, guard/protection effects if the selected board includes a Guard, Witch save, and poison.
- Apply all deaths as one resolution batch with a documented priority order.
- Record public morning outcomes and private causes separately.
- Do not expose the wolf target or Witch action to unauthorized viewers.

### HUNTER_RESOLUTION
- Trigger only if a Hunter death cause satisfies the configured trigger policy.
- Hunter may select a legal target or abstain if permitted.
- Apply the shot and enqueue any further eligible death-trigger actions.
- Re-check victory after the complete trigger chain.

### MORNING_ANNOUNCEMENT
- Publish only information permitted by the rules profile: no-death or public death announcement.
- Reveal role on death only if the configured rules say so.
- Transition to ordered day speeches.

### DAY_SPEECH
- Scheduler orders living seats according to the selected speaking-order policy.
- Each living seat gets one turn, with configured duration/timeout.
- Human turn is an interactive text/voice-capable input; AI turns are generated independently.
- AI agents receive public history plus their own authorized private memory only.
- Dead players do not receive normal speech turns unless a future rules extension permits it.

### DAY_VOTE
- Every living player votes once or abstains if allowed.
- Votes remain hidden until the reveal point selected by RulesConfig.
- Reject duplicate submissions and invalid/dead targets.
- AI votes are reasoned decisions, then validated by the engine.

### TIE_RESOLUTION
- Apply configured policy: immediate no-exile, runoff among tied candidates, or another explicit profile.
- Never choose a tied candidate randomly unless the selected rules profile explicitly defines random tie-breaking.

### EXILE_RESOLUTION
- Apply the valid vote outcome.
- Mark the exiled player dead and record cause privately.
- Trigger Hunter resolution if eligible.
- Check victory after all death triggers.

### VICTORY_CHECK
- Evaluate the configured faction win condition after every completed death batch.
- If a winner exists, move to FINISHED; otherwise continue.
- Default V1.0 profile should use wolf parity (wolves >= non-wolves) unless product owner selects a different standard.

### FINISHED
- Freeze ordinary actions.
- Publish final result and, according to end-game reveal policy, disclose all roles and full replay.
- Preserve audit log for replay.

## 5. Action command lifecycle

1. Client requests current viewer state and legal_actions.
2. Client submits an action with phase_instance_id and idempotency_key.
3. API authenticates the seat/session.
4. Application layer checks idempotency and forwards a typed command.
5. Domain layer validates and accepts/rejects the action.
6. Accepted action emits an event; no direct client state mutation.
7. Scheduler checks whether the phase is complete.
8. Resolution runs once, records outcome, and advances phase.
9. Server publishes viewer-specific projections.

## 6. Timeout and disconnect behavior

- Each phase/turn has a RulesConfig timeout.
- Timeout behavior is explicit per action type: auto-abstain, safe AI fallback, or configured default.
- A human disconnect does not transfer the seat or reveal private information.
- Reconnection restores the same seat projection and outstanding legal actions.
- Timeout/fallback events are logged and visible in replay according to privacy rules.

## 7. Required invariants

- A phase cannot advance until required actions are submitted or timed out.
- A player cannot submit an action outside their current legal_actions.
- Dead players cannot perform normal actions.
- Each role resource is consumed at most once according to configuration.
- Every death records a cause privately and a public announcement separately.
- Every phase transition emits a durable event.
- Victory is checked after night kills, poison, Hunter shots, and exile.
- No hidden information appears in public event payloads.
