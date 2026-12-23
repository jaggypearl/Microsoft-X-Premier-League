# AGENTS.md — Inside the Game

> **Status:** Project guidance and target architecture, not a claim that features are implemented.
> **Audience:** AI coding agents (Claude Code, OpenAI Codex, GitHub Copilot) and human contributors.
> **Priority:** Read this file before planning, editing, running, or refactoring code.

## 1. Mission and context

**Inside the Game** is a Microsoft × Premier League hackathon project: an interactive football-match experience that turns a continuously updating event feed into reliable match state, useful analytics, and AI-assisted explanations tailored to different audiences.

The experience should eventually support:

- A simulated live Premier League-style match and, if feasible and permitted later, a real data source behind the same adapter/interface.
- Live match presentation: scoreboard, timeline, meaningful match events, player/team statistics, and eventually a 2D pitch view.
- Contextual analytics: match momentum, relevant trends, player contributions, and carefully qualified estimated win probabilities where supportable.
- AI-generated insights for **casual fans**, **analysts**, and **broadcast-style commentary**.
- Trustworthiness: explanations grounded in validated events and computed match state, rather than invented football facts.
- Structured, reusable output that could eventually power broadcast-style overlays.
- A credible, demo-ready experience that highlights thoughtful Microsoft technology usage when cloud integration is introduced.

**Development philosophy:** a narrow, demonstrable vertical slice first; expand only after tests and data contracts are stable. The human project owner is a computer-science student actively learning the architecture and prefers small, understandable steps. Favor clarity, maintainability, and explainability over clever abstractions.

## 2. Non-negotiable working rules

1. **Inspect before editing.** Read this file, the README, relevant `docs/` files, source files, tests, and dependency manifests. Do not assume a proposed layout already exists.
2. **Respect the requested step.** Implement only the currently requested milestone. Do not silently build future pipeline stages, integrate paid services, or add speculative features.
3. **Docs before or alongside code.** Define or update contracts, responsibilities, and decisions as changes are made. Documentation must reflect what actually exists.
4. **Keep boundaries explicit.** Simulator, validation, match state, analytics, importance detection, AI insights, verification, personalization, API, and UI must remain logically separable.
5. **Prefer deterministic code for objective facts.** Scores, timings, counts, statistics, and basic rules come from validated events and pure computations, not an LLM.
6. **No fabricated certainty.** Never call randomly generated data “real match data.” Distinguish observed facts, simulator state, derived metrics, modeled estimates, and AI interpretations.
7. **Explain edits and tests.** At task completion, report changed files, usage commands, tests run/results, open issues, and the recommended *next* step without executing it.
8. **Preserve work.** No destructive commands, broad rewrites, surprise dependency upgrades, commits, pushes, deployments, or spending money unless requested/authorized.
9. **Security by default.** Never commit keys, secrets, tokens, `.env`, or personal credentials. Use environment variables and a safe `.env.example` where appropriate.
10. **User understands the system.** Prefer readable beginner-friendly Python, short functions, descriptive names, type hints, and comments explaining non-obvious reasoning. Avoid unnecessary design patterns or agent-framework complexity.

## 3. Intended system architecture

This is a **target design**, not a demand to implement all pieces immediately.

```text
Synthetic Match Simulator             Future: Authorized Real Event Source
             |                                      |
             +------------------+-------------------+
                                v
                  Event Contract + Validation
                                |
                                v
                    Match State Engine
                /                       \
               v                         v
      Fast State / UI Path        Analytics / Derived Metrics
      (score, clock, timeline)    (trends, momentum, estimates)
                \                       /
                 +----------+----------+
                            v
                Significance / Trigger Detection
                            |
                            v
                AI Insight Generation Layer
          (MVP: one grounded insight generator;
       later: coordinator + specialist analysts if justified)
                            |
                            v
                  Claim / Fact Verification
                            |
                            v
                  Audience Personalization
               /             |             \
            Casual         Analyst       Broadcast
               \             |             /
                +------------+------------+
                             v
                   API + Realtime Delivery
                             |
                             v
                Interactive Web / Overlay UI
```

Important architectural clarifications:

- **Simulator is a data producer**, not the authoritative source of all downstream analytics. It emits events following a documented contract.
- **Event contract and validation** define which events are acceptable. Invalid events should be rejected with actionable errors, not silently reinterpreted.
- **Match state engine** deterministically consumes validated events and updates match state; later this becomes the canonical scoreboard/statistics source.
- **Fast path** can publish state updates without waiting for an LLM. **Analysis path** computes richer metrics, potentially asynchronously.
- **Significance detection** should decide when meaningful changes merit new analysis; we should not request an LLM completion for every ordinary pass.
- **AI-generated prose** must receive bounded, structured, factual context. Model output is not authoritative match state.
- **Verification** must check numeric and factual claims against known state before display. On failure, revise, omit, or fall back to deterministic copy.
- **Personalization** changes style and depth, not the underlying facts.
- **Delivery** may eventually use FastAPI HTTP endpoints and a suitable push/stream approach. No need to choose WebSockets, Azure messaging, or a frontend framework before required.

## 4. Planned components and responsibilities

### 4.1 Synthetic match simulator (first build milestone)
Generate a **fictional but coherent** football match with seeded randomness. It should support an initial XI, substitutes, time-ordered events, possession and player participation constraints, goal/score consistency, and repeatability. Early implementation can be simplified and should openly state what is unrealistic.

A **90-minute simulated match** should also be replayable as a stream of individual JSON events; do not require downstream systems to wait for the completed match. Store full-match output separately for inspection and testing.

### 4.2 Data contracts / validation
Use stable machine-readable JSON envelopes with explicit event types, identifiers, match clock, team/player references, optional pitch coordinates, and event-specific details. Pydantic is a reasonable choice when the Python implementation begins. Be mindful of JSON serialization rules, optionality, versioning, and event schema evolution.

### 4.3 Match state engine
Consumes only valid events and owns cumulative authoritative score, clock/period, active players, substitutions, cards, basic possession-related state, counts and timeline. Idempotency and deterministic replay should become design considerations as we introduce streaming.

### 4.4 Analytics and models
Compute team/player metrics from state and event histories, with formulas and limitations documented. Momentum and win probability are **derived/model-based estimates**; label them accurately, make them explainable, and do not imply calibration or real-world accuracy without evidence.

### 4.5 Importance detection
Generate a prioritized insight request only for important actions or state changes (goals, high-impact chances, tactical swings, significant substitutions, etc.). Use transparent rules initially; sophistication only if justified.

### 4.6 AI insight agents
Start with a **single well-constrained generation component**, possibly using an Azure-hosted model as integration needs emerge. The longer-term plan may use Microsoft Agent Framework / Azure AI Foundry capabilities and specialist roles such as coordinator, tactics analyst, player analyst, and narrative analyst. **Do not create a multi-agent system just because it sounds impressive.** Validate product need, SDK maturity, cost, and hackathon requirements first.

### 4.7 Fact checking and audience-specific rendering
Check claims against the structured match snapshot. Produce three audience modes:

- **Casual:** short, clear, accessible explanations, little jargon.
- **Analyst:** evidence-based reasoning, statistics, comparisons, and qualified uncertainty.
- **Broadcast:** concise, energetic, spoken/overlay-friendly copy without sensationalizing unsupported facts.

Modes must not contradict one another or the match state.

### 4.8 API, live delivery and frontend
A future API can expose events, state, analytics, and verified insights. UI can display match timeline, scoreboard, metrics, pitch positions, and insight cards; add broadcast-compatible structured overlays only after core delivery works.

### 4.9 Azure/Microsoft infrastructure
Azure is an eventual **deployment and integration layer**, not a reason to block initial local development. Possible services (subject to verification and available account permissions/budget) include Azure hosting, Azure AI Foundry/models, storage, monitoring, and identity as appropriate. Choose the minimum justified services; avoid creating cloud resources without explicit approval.

## 5. Development roadmap and scope gates

Milestones are ordered roughly by dependency, but small demonstration slices can be used. Update `docs/BUILD_PLAN.md` with actual status.

| Phase | Deliverable | Exit criterion |
|---|---|---|
| 0 | Repo setup and project documentation | Agent instructions, architecture, decisions, build plan, contracts drafted |
| 1 | **Synthetic Match Simulator V1** | Reproducible valid JSON event sequences, full-match file, optional JSONL replay, tests |
| 2 | Event ingestion + validation + state engine | Deterministic replay yields consistent scoreboard, active players, timeline |
| 3 | Basic analytics + meaningful-event triggers | Verified derived stats and explainable trigger rules |
| 4 | Local end-to-end slice | Simulated event → state/analytics → a grounded insight → viewable output |
| 5 | LLM-backed insight generation + verification, in casual/analyst/broadcast modes | Structured facts in, validated output, reliable fallback; three treatments of the same verified facts |
| 6 | Interactive 2D match visualization (website) | Demonstrable match view with synchronised commentary, from a pre-generated recording |
| 7 | Live delivery | The match view updates from a running match instead of a recording |
| 8 | Azure/Microsoft integrations | Deployed, secured, cost-aware demo with documented configuration |
| 9 | Polish and hackathon demo | Stable walkthrough, tests, docs, rehearsed failure fallback |

**Status (2026-12-22):** Phases 0–6 are implemented, including the three audience modes and the website. Later phases are planned, not automatically authorized. `docs/BUILD_PLAN.md` holds the details.

## 6. Event data design principles

The exact schema should be authored in `docs/DATA_CONTRACTS.md` and validated in code; this section sets stable principles.

### Event envelope (illustrative only)

```json
{
  "schema_version": "1.0",
  "event_id": "match_001_event_0042",
  "match_id": "match_001",
  "sequence": 42,
  "period": 2,
  "minute": 67,
  "second": 12,
  "event_type": "goal",
  "team_id": "ARS",
  "player_id": "ARS_07",
  "coordinates": { "x": 88.0, "y": 48.0 },
  "details": { "scoring_team_id": "ARS" }
}
```

This is an **example, not an approved final contract**. Carefully decide and document:

- Distinction between **clock** (`minute`, `second`, stoppage time, period) and **ordering** (`sequence`); event timestamps may overlap, but ordering must be unambiguous.
- Whether coordinates exist and whether they are standardized to 0–100, meters, or another pitch system; direction of attack should be documented.
- Event-specific mandatory/optional fields; avoid placing essential facts in an undocumented blob.
- Consistent ID references for teams, players, matches; include match metadata, lineup, roster, and seed separately.
- Whether a score is included in events or derived by the future state engine. **If redundant scores are present, test consistency.**
- Events occurring at kickoff/halftime/full-time and transitions between periods.
- Format distinction between a complete match JSON document and one-event-per-line JSONL stream.
- Schema versioning, forward-compatibility, and where validation errors are reported.
- How to represent unknown/unavailable data (`null` versus absent fields), not fabricated values.

**Avoid contract drift:** never introduce ad hoc field names in one layer without reflecting them in validation, tests, and `docs/DATA_CONTRACTS.md`.

## 7. Simulator V1 acceptance criteria

Keep it self-contained and local. The first simulator task should ordinarily provide:

1. Configurable home/away teams, with simple starting XIs and substitute benches.
2. A seed parameter to generate reproducible output.
3. Time-ordered 90-minute match progression, with period boundaries.
4. Event types such as kickoff, pass, possession change, tackle, foul, shot, goal, card, substitution, halftime, second-half kickoff, and full-time; event list can grow later.
5. Event selection conditioned on plausible game state; no impossible player participation or inconsistent score changes.
6. Schema-validated event JSON, stored as an inspectable full-match artifact.
7. Optional **stdout JSONL** live-event replay with configurable pacing, including immediate playback. Keep machine-readable stdout clean; route logs to stderr.
8. Tests: schema validity, ordered events, deterministic seeds, goals vs final score, substitution participation, period markers, and basic invariants.
9. A short README runbook with setup, example commands, outputs, and V1 realism limitations.

**Do not include in Phase 1:** external league APIs, live real-world feeds, external databases, frontend, advanced physics simulation, machine-learning predictions, AI APIs, agent orchestration, cloud deployment, WebSockets, auth, or unrelated features.

**Realism guidance:** “random” must mean **controlled/probabilistic and state-consistent**, not uniform independent event selection. It is acceptable for V1 to use simple probabilities, as long as they are documented as illustrative and not empirically calibrated.

## 8. Project documentation: sources of truth

The following files are the desired repository documentation system. Create only when useful to the requested milestone and keep aligned:

- `AGENTS.md` (this file): durable cross-session agent behavior and product guardrails.
- `README.md`: current setup, commands, quick-start, and demonstrated functionality.
- `docs/ARCHITECTURE.md`: components, dataflow, integration boundaries, what is planned versus implemented.
- `docs/DECISIONS.md`: append-only-ish decision log: date, decision, context, alternatives, rationale, tradeoffs, reconsideration triggers.
- `docs/DATA_CONTRACTS.md`: JSON schemas/field definitions, examples, invariants, null semantics, compatibility policy.
- `docs/BUILD_PLAN.md`: milestone checklist, status, dependencies, acceptance checks, next task.

If these docs disagree: **code/tests describe current behavior; approved contracts describe intended interfaces; ask the human before changing a consequential contract.** Record resolution rather than hiding the inconsistency.

## 9. Recommended implementation conventions

These are defaults, not rigid constraints if the existing repo already follows a sound alternative.

- **Python** for simulator, event validation, state, analytics, and initial APIs.
- **Pydantic** for data models/validation; **pytest** for tests.
- Use `random.Random(seed)` or an equivalent local RNG, not uncontrolled module-global randomness.
- Separate event generation, domain rules, serialization, CLI, and tests where doing so improves clarity; avoid a single giant script.
- Use small, focused functions and light domain models. Type-hint interfaces. Keep imports explicit.
- Favor standard-library tools unless a dependency has a clear purpose.
- Keep output deterministic under a fixed seed and unchanged config; document any caveats.
- Handle failures explicitly; do not silently ignore validation errors.
- No hidden network calls, remote telemetry, paid API consumption, or external side effects.
- Record dependency installation commands and environment assumptions; support Windows development in VS Code.
- Include `.gitignore` for virtual environments, caches, `.env`, and large generated artifacts as appropriate. Only commit representative synthetic fixtures if useful.

A possible layout, **not a mandate**:

```text
inside-the-game/
├── AGENTS.md
├── README.md
├── docs/
│   ├── ARCHITECTURE.md
│   ├── DECISIONS.md
│   ├── DATA_CONTRACTS.md
│   └── BUILD_PLAN.md
├── backend/
│   ├── app/
│   │   ├── models/
│   │   ├── simulator/
│   │   ├── state/             # future
│   │   ├── analytics/         # future
│   │   └── insights/          # future
│   └── tests/
├── frontend/                   # future
└── data/
    └── generated/              # local synthetic outputs
```

Adapt to the actual repository before creating directories.

## 10. Testing and validation discipline

For every change, write/run relevant tests and report actual results. Useful categories:

- **Contract tests:** required fields, value bounds, allowed event types, serialization/deserialization.
- **Simulation invariants:** chronology, event IDs/sequence uniqueness, score-goal agreement, valid team/player references, lineup/substitution integrity.
- **Reproducibility:** same seed + config yields the same semantic match output.
- **Edge cases:** zero-goal match, multiple goals, late substitutions, periods/transitions, no substitution, rare events.
- **Integration tests later:** event stream → validator → state → analytics → verified insight.
- **LLM evaluation later:** factual faithfulness, mode consistency, fallback behavior, latency and cost.

Tests should not accidentally depend on current wall-clock time, network availability, paid APIs, or unstable randomness.

Never report a test as passing unless it actually ran and passed. If unable to run, explain why and provide the command.

## 11. Agent work protocol

For every coding request:

**Before changes**
1. Read `AGENTS.md` and the relevant docs/source.
2. Summarize the narrow objective and identify files expected to change.
3. Flag ambiguous, irreversible, costly, or major architectural choices. Prefer a safe existing convention for small ambiguity.
4. For a new public event/schema interface, make contract decisions explicit before implementation.

**During changes**
5. Deliver the smallest coherent increment; do not drift into adjacent phases.
6. Maintain readable code and tests; update docs when contracts or design change.
7. Follow the user's requested pacing: one manageable component at a time.
8. Prefer local, mocked or synthetic development over premature Azure integration.

**After changes**
9. Run targeted tests and sample commands when possible.
10. Describe files changed, architecture/logic, commands, output examples, tests and limitations.
11. Mark the milestone accurately in `docs/BUILD_PLAN.md`.
12. Stop. Recommend the next step, but **do not implement it** without another instruction.

### Change-control rules

Ask before any of the following if the request did not explicitly authorize them:

- Changing an approved event contract in a breaking way.
- Replacing the programming language/framework or adding a major dependency.
- Introducing a database, distributed queue, multi-agent architecture, cloud resource, deployment, or a paid service.
- Running destructive cleanup, rewriting Git history, force pushing, changing remote Git settings, or deleting user content.
- Expanding the requested feature significantly, even when expansion seems helpful.

## 12. Azure, cost, credentials, and hackathon constraints

- The user expects to use a **school Azure account**. Do not assume subscription quotas, credit eligibility, permission scopes, service availability, or billing authorization.
- Verify current Microsoft APIs, SDK names, permissions, geographic regions, and hackathon-specific rules **when implementing integrations**, rather than treating examples in this file as confirmed current requirements.
- Do not provision resources, deploy, or incur costs without explicit approval.
- Model/service credentials belong in environment variables or appropriately managed secrets, not source control.
- Any eventual live football feed must have valid access and licensing. A synthetic demo must be clearly identified as synthetic.
- Keep offline/local demo fallbacks wherever practical, especially for presentation reliability.

## 13. Product quality bar

We are building something demonstrable, not a collection of disconnected buzzwords. Prioritize:

1. **Correctness:** plausible event ordering, consistent game state, valid contracts.
2. **Credibility:** no hallucinated scores, metrics, player actions, or unsupported causal claims.
3. **Demo reliability:** repeatable scenarios and local fallbacks.
4. **Clear user experience:** insights worth reading, distinct audiences, readable visual hierarchy.
5. **Maintainability:** documented interfaces and bounded responsibilities.
6. **Microsoft integration with purpose:** use Microsoft technology where it materially improves the actual system, not simply to maximize service count.

## 14. How to interpret this document

- This is a **living instruction document** for future coding sessions.
- It describes the **planned end state** and the agreed approach; most components may not exist yet.
- The most recent explicit human instruction sets the immediate work scope, provided it does not contradict important safety/quality guards.
- Keep this file stable. Update it only when enduring project assumptions or agent behavior change; put implementation-specific detail in `docs/`.
- When the project owner's current request is small, do not dump a giant redesign. Execute that small step well.

**Commentary rules (Phase 5):** build prompts only from a `FactSheet`, never from match metadata (it holds the final score); never put several passages in one request (it leaks later events); bump `PROMPT_VERSION` when prompt wording changes; show model text only after `Verifier`. Live Azure calls cost money and share a small per-minute quota, so tests must stay offline.

**Current next action:** see "Recommended next task" in `docs/BUILD_PLAN.md`. Start it only when explicitly requested.
