# KumbhRaksha — Hackathon Submission and Implementation Brief

**Prepared:** 27 October 2026  
**Use:** Source of truth for the entry form, a seven-slide presentation, demo preparation, and AI-assisted implementation planning.  
**Evidence boundary:** This brief describes the repository as inspected. The system currently demonstrates simulated telemetry; it is not a live crowd-monitoring or emergency-dispatch service.

## 1. Entry-form answers

### Short descriptive title (under 100 characters)

**KumbhRaksha: Simulated Crowd Safety and Emergency Support**

### Theme

**Disaster Mitigation, Kumbh mela & Health Service Delivery**

### Theme alignment and UN SDGs (under 500 characters)

KumbhRaksha demonstrates zone-level crowd-risk monitoring, short-horizon warnings, safer-zone suggestions and emergency-facility lookup for Kumbh Mela. Multilingual chat and text-only lost-and-found aim to improve access. It aligns with SDG 3 (Good Health and Well-being), including essential health services, and SDG 11 (Sustainable Cities and Communities), including disaster resilience and safer public spaces. Crowd and facility data are simulated; impact needs field validation.

### Problem statement (under 500 characters)

At a large pilgrimage, crowd conditions can change quickly, while visitors and responders may lack a shared view of zone risk, nearby help and safer alternatives. Language, connectivity and digital-literacy barriers limit access; separated-person reports are hard to compare. KumbhRaksha prototypes one information workflow. It does not ingest live crowd sensors or replace official instructions.

### Approach, stack, features, outcomes and impact (under 500 characters)

FastAPI, async SQLite/SQLAlchemy, React/TypeScript, Leaflet and SSE power a six-zone simulation. Deterministic logic calculates density bands, a 30-minute threshold estimate and a non-red adjacent-zone suggestion. Multilingual template chat, optional Gemini intent classification with keyword fallback, Telegram long polling, SOS facility lookup and text-only lost-and-found complete the prototype. Impact hypothesis: faster awareness, to measure in a pilot. Data are simulated/demo.

### Repository URL field

**Add the public GitHub/GitLab URL here after confirming it is accessible and contains the final README, architecture, sample data, tests and license.** No repository URL was supplied in this task, so none is invented.

## 2. Project summary

KumbhRaksha is a prototype crowd-safety information system for a Kumbh Mela context. It brings a zone map, changing simulated crowd counts, transparent risk thresholds, a short-horizon estimate, diversion suggestions and pilgrim-facing support into one web and Telegram-oriented workflow. Its purpose is to help a visitor or event operator see a coherent demo of how crowd-safety information might be shared. The system is decision support: official control rooms and emergency services remain authoritative.

The prototype is deliberately demo-first. The repository has six zone features in `data/zones.geojson` and eight facility records in `data/facilities.json`; facility entries are marked `demo: true`. Simulator counts are generated locally, rather than measured from cameras, mobile devices or venue sensors. The visible **SIMULATED DATA** badge is therefore a central safety feature, not a claim of live coverage.

### Intended users and stakeholders

- Pilgrims and families seeking crowd status, directions to a demo facility, or help reporting a separated person.
- Event control-room staff who need a map, a changing risk view, and a place to review incident markers in a future validated deployment.
- Medical, police, lost-and-found and facility teams that would supply verified facility information and act on incidents.
- Event organizers, local authorities and accessibility/community partners who validate operating procedures, translations and thresholds.
- Developers and researchers evaluating a low-cost, open-source crowd-safety workflow with simulated inputs.

## 3. Problem, proposed solution and novelty

### Problem in context

Large, dense pilgrimage settings create a coordination problem: conditions may change by location and time, while information is spread across maps, help desks, responders and visitors. A visitor may not know which zone is safer or where a service is located. An operator may not have a concise, shared picture of changing conditions. Language and connectivity constraints can make digital services less usable. Lost-person reports add an urgent information-matching task.

The current project does not claim to measure real crowd density, detect a stampede, dispatch responders or provide verified routing. It tests the information flow and interfaces using labelled simulated inputs.

### Proposed solution

The backend seeds configured zones and demo facilities, starts an asynchronous scenario simulator, and recalculates density, risk level, forecast and adjacent-zone recommendations on each tick. It publishes snapshots over SSE. A React/Leaflet dashboard renders the polygons, state, alerts and incident markers. REST endpoints support chat, SOS, reports, matching and simulator control. A Telegram adapter uses long polling when a bot token is configured. Responses are template-based, with optional intent classification assistance.

### What is distinctive in this prototype

- One workflow connects zone-level crowd status, a visible risk map, a forecast estimate, an adjacent-zone recommendation, SOS facility lookup and text-based lost-and-found.
- Explanations can be grounded in explicit density bands and score components instead of an opaque free-form answer.
- The pilgrim interface is designed for multiple Indian languages and a short, plain-text `/lite` mode.
- SOS and lost-and-found are designed to avoid external LLM use; no face recognition, photo matching or biometric processing is used.
- The live-looking experience remains clearly labelled simulated, enabling a safe demo before operational data and approvals exist.

## 4. Current implementation: what exists and its limits

| Area | Present in the repository | Current boundary / follow-up |
|---|---|---|
| Backend lifecycle | FastAPI app, async lifespan, SQLAlchemy tables, zone/facility seeding, simulator startup, `/health` | Missing geographic files currently log a warning and permit empty data; the contribution rules require explicit failure for required missing data. Reconcile behavior. |
| Zone data | Six GeoJSON zone polygons with area, assumed capacity and adjacency; `/zones` and `/zones/{id}` expose metadata plus in-memory telemetry | Validate geometry, adjacency references, coordinate range and data provenance at load time. Areas/capacities need local-authority validation before real use. |
| Simulator | Async tick loop; `calm`, `peak_snan_morning`, `evening_aarti`, and `stampede_risk` scenarios; set/reset endpoints | Counts are synthetic. The initial count is derived from 10% of area, not from `capacity_assumed`; scenario deltas are illustrative, not calibrated. |
| Risk logic | Density = count / area; green <1, yellow 1–<2.5, orange 2.5–<4, red ≥4 people/m²; positive-rate estimate to red if under 30 minutes; least-dense adjacent non-red zone | This is a simple extrapolation of the last tick, not a validated crowd-flow or stampede prediction. `count_prev`, tick duration and boundaries require defensive validation. |
| Live updates | `/events` SSE sends initial state, ticks, reset and incident data; dashboard reconnects after connection errors | Add explicit heartbeat, event IDs/replay policy, stale-state indicator, bounded client memory and load behavior for many viewers. |
| Dashboard | React/TypeScript page; Leaflet polygons and status colors; selected-zone details, alert feed, scenario control, SIMULATED DATA badge; map component supports facility and incident markers | Do not present demo counts, locations or recommendations as operational. Verify which facility layers are populated in the current dashboard wiring. |
| Chat | `/chat`, keyword rules, language selection, templates, crowd/divert/menu handling, `/lite` truncation to 200 characters | Telegram and web chat have separate handler paths. Keep their behavior aligned. Lite mode must remove buttons/media and satisfy the character limit on every return path. |
| Language | Chat UI and templates include English, Hindi, Bengali, Marathi, Gujarati, Telugu and Tamil paths | Validate translation quality with native speakers. Do not infer a user's language from ambiguous words or silently change a critical instruction. |
| Optional LLM | Gemini may be used for intent classification; keyword rules and menu/template fallback exist | Optional API, timeout, response-schema validation and digit removal must be verified against current implementation. Never use it for SOS or lost-and-found, and never emit free-form model text to users. |
| Ticket and facility chat intents | Ticket intent creates a random demo pass code and picks the least-dense current zone; facility intent returns a template | This is not a reservation, capacity-controlled pass, verified facility status or nearest-facility search. Label outputs as demo-only or remove them until the real workflow is defined. |
| Telegram | Optional `python-telegram-bot` long polling starts with the backend when configured; location-request UI and multilingual keyboards are present | Long polling is the required mode. The blueprint still contains stale webhook/ngrok instructions; update it. A tokenless local demo must still work. |
| SOS | Pure-Python keyword check, coordinate/location handling paths, Haversine nearest-facility lookup, incident row, SSE broadcast and template reply | Facility and coordinate data are demo inputs. A distance estimate is not a dispatched unit or road route. Validate coordinates and handle no facilities, partial coordinates and false-positive keywords. |
| Lost-and-found | Lost/found report API, text descriptors, weighted score, top-three candidate response, match confirmation endpoint, dashboard form | Current matching returns top candidates but does not enforce the documented 0.6 threshold. Consent, access control, report ownership, duplicate/invalid reports and retention need implementation/verification. Never add photos or biometrics. |
| Subscriptions | Subscription ORM model and consent/confirmation text; Telegram stores a pending zone in process memory | A “yes” currently confirms in the handler but does not insert a durable Subscription row or send level-change alerts. `/chat` subscription/unsubscribe replies are also template responses. Do not claim proactive alerts are complete. |
| Privacy | `purge_after_mela.py` deletes lost reports, incidents and subscriptions; privacy and terms pages exist | Purge is a manual script, not a scheduled/verified lifecycle. Chat IDs, location coordinates and report descriptors are persisted. Define access, retention dates, operator workflow, deletion verification and backup cleanup before real data. |
| Tests | Pytest files cover risk, matching, chat keywords, simulator and SOS utility functions | Existing tests do not demonstrate full API, browser, Telegram, privacy, load or live deployment validation. Run the required suite and add integration/edge-case coverage before a milestone is called complete. |
| Submission packaging | Root README, technical design, sample-data/test index and MIT license are now present, alongside the Blueprint and checked-in data/tests | Publish a public repository URL; verify the license holder line with the team; confirm geography provenance/attribution; run tests/build from a clean checkout. Frontend dependencies use version ranges with a lockfile. |

## 5. End-to-end product workflow

### A. Startup and map initialization

1. FastAPI creates the configured SQLite tables.
2. It validates and imports `zones.geojson` and `facilities.json` into the database.
3. The simulator creates in-memory state for loaded zones and starts the configured scenario loop.
4. The optional Telegram polling task starts only when credentials are configured; the web app remains usable without them.
5. The browser requests `/zones`, opens `/events`, and renders its SIMULATED DATA badge. A reconnecting client receives a new initial snapshot.

### B. Simulator and risk update

For each tick, the active scenario updates each zone count, then the risk engine calculates:

```text
density = count / area_m2
green   < 1.0 people/m²
yellow  >= 1.0 and < 2.5
orange  >= 2.5 and < 4.0
red     >= 4.0

rate_people_per_second = (count_now - count_prev) / tick_seconds
minutes_to_red = (4.0 * area_m2 - count_now) / (rate_people_per_second * 60)
```

The estimate is omitted if the rate is zero/negative, the zone is already red, or the estimated time is 30 minutes or more. For diversion, choose the adjacent state with the lowest density whose level is not red; return no suggestion if none qualifies. The dashboard can show a color-coded polygon and a forecast/divert message. This is a deterministic demo heuristic.

### C. Pilgrim information and language

The chat classifies a message by keyword rules first, then returns a known template populated with current zone state. Optional Gemini is only an intent-classification aid and must never become the source of a safety fact. If it is absent, times out or returns invalid data, use keyword/menu fallback. `/lite` is a one-way session setting in the current design: keep each response at or below 200 characters, plain text, without buttons or media.

### D. SOS incident

1. Recognize SOS terms before any optional LLM path.
2. Obtain a location pin or parse a supported coordinate pair.
3. Validate latitude/longitude ranges and locate the nearest configured facility by Haversine distance.
4. Save an incident, publish an SSE incident event, and return a concise fixed reply and map link.
5. If location or facility data is unavailable, ask for the missing location or display a safe fallback contact route; never claim responders were dispatched unless an integrated dispatch system confirms it.

### E. Lost-and-found

Collect only text descriptors needed for matching: lost/found type, age if known, clothing color, garment, zone and report time. Calculate a weighted score, return at most three likely open candidates and allow an operator/user confirmation flow. The current 0.6 threshold is a specification and must be enforced by code before the UI says “no matches above threshold.” The feature is a candidate aid, not identity verification.

## 6. Architecture and implementation map

```mermaid
flowchart LR
  P[Pilgrim: web chat / Telegram] -->|REST or Telegram long polling| API[FastAPI]
  O[Operator: React dashboard] -->|REST| API
  O <-->|SSE: init, tick, incident| API
  API --> DB[(SQLite: zones, facilities, reports, incidents, subscriptions)]
  API --> SIM[Async simulator]
  SIM --> RISK[Density, level, forecast, divert]
  RISK --> API
  API --> CHAT[Keyword intent + templates; optional Gemini intent only]
  API --> SOS[SOS: validate location, nearest demo facility, incident]
  API --> LF[Text-only report matching]
  DATA[data/zones.geojson + facilities.json] --> API
```

### Main code map

| Responsibility | Repository paths |
|---|---|
| App lifecycle, config, database and ORM | `backend/app/main.py`, `config.py`, `database.py`, `models.py` |
| Validation and response shapes | `backend/app/schemas.py` |
| Zone, chat, SOS, incidents, report/match and SSE endpoints | `backend/app/routers/` |
| Risk, simulator and scenarios | `backend/app/risk.py`, `backend/app/sim/` |
| Intent and response templates | `backend/app/chat/` |
| Distance and text matching | `backend/app/sos.py`, `backend/app/matching.py` |
| Telegram long polling | `backend/app/adapters/telegram.py` |
| Dashboard, map, lost-and-found, chat and SSE client | `frontend/src/pages/`, `components/`, `hooks/`, `api/client.ts` |
| Sample/demo geography and facilities | `data/zones.geojson`, `data/facilities.json`, `data/README.md` |
| Seed/reset and post-event deletion | `scripts/reset_seed.py`, `scripts/purge_after_mela.py` |
| Existing focused test modules | `backend/tests/test_*.py` |

### API inventory in the current code

| Method and path | Intended purpose |
|---|---|
| `GET /health` | Process health response |
| `GET /zones`, `GET /zones/{zone_id}` | Zone metadata and current in-memory state |
| `GET /events` | SSE initial state and updates |
| `POST /sim/scenario`, `POST /sim/reset` | Demo scenario selection and reset |
| `POST /chat` | Template-backed chat intent handling |
| `POST /sos`, `GET /incidents`, `PATCH /incidents/{id}` | Incident creation/list/status update |
| `POST /report`, `GET /matches/{report_id}`, `POST /matches/{found_report_id}/confirm` | Report creation, candidate match retrieval and resolution |

There is no current `GET /facilities` endpoint or complete subscription management API in the route inventory. Add these only if they fit the agreed product scope and validate data from the supplied files.

## 7. Data, privacy and operational constraints

- **Source of truth for locations:** coordinates and polygons must come from reviewed project data. Never invent, extrapolate or silently substitute coordinates. Missing required data should fail with a clear validation error.
- **Simulated state:** scenario counts, rates, risk levels and forecasts must be visibly identified as simulated. Capacity values and density cutoffs are assumptions until approved and validated by local crowd-safety experts.
- **Minimal report data:** lost-and-found uses text only. Avoid collecting names unless necessary; age and clothing fields can still be personal data, especially for children. Use limited staff access and an event-window retention schedule.
- **SOS privacy:** precise coordinates and chat IDs are sensitive. Persist only what is required to respond, restrict operator access, protect logs/backups, and purge according to an approved retention plan.
- **Consent:** store a subscription only after explicit, affirmative consent. “No,” timeout, unrelated text, or an ambiguous answer must not subscribe. Unsubscribe must remove all matching active subscriptions and confirm the result.
- **Purging:** the existing script is manual. Production operations need a named owner, event-end date, dry-run/report, verified deletion of database rows and backups, and a repeat-safe process.
- **Map attribution:** the map currently includes OpenStreetMap attribution. Keep required attribution visible in the web map and in exported map images/slides where applicable.
- **Authority boundary:** the software should relay verified information and escalation contacts; it must not claim to dispatch police/medical teams or override control-room directions.

## 8. Edge cases and expected behavior

| Situation | Required behavior / test expectation |
|---|---|
| Missing or malformed GeoJSON/facility file | Fail clearly when required; validate schema, geometry type/rings, positive areas/capacity, coordinate bounds, unique IDs and valid adjacency/facility zone references. Never fabricate replacement coordinates. |
| Empty zones or facilities | Start only in an explicit degraded/demo state; show “data unavailable.” SOS must state there is no facility data and show verified fallback contacts, not crash or claim dispatch. |
| Zero/negative area, negative count or non-finite values | Reject invalid state; density calculation must not divide by zero or return NaN/Infinity. Clamp only where documented and log invalid scenario output. |
| Exact threshold boundaries | Test 0.999…/1.0, 2.499…/2.5 and 3.999…/4.0. Boundary level must be deterministic and match the configured values. |
| Forecast edge | Zero/negative rate, already-red zone, exactly 30 minutes, very small positive time, invalid tick interval and a scenario that jumps past red. Do not show a misleading forecast for an already-red zone. |
| Missing, unknown or asymmetric adjacency | Ignore unknown zone IDs only with a visible validation report; verify both directed adjacency and real walkability before using this as a route. Return “no safe suggestion” if every valid neighbor is red. |
| Stale/failed SSE connection | Show disconnected/stale state, reconnect with bounded backoff, fetch a fresh snapshot, avoid duplicate alerts, and limit retained browser events. |
| Duplicate scenario/reset request | Make transitions deterministic; reset counts, previous counts, forecast and divert state; emit reset state and avoid stale forecast after reset. |
| Unknown scenario name | Return a validated client error with available scenario names, not an unhandled server error. |
| SOS keyword appears inside ordinary text | Use token/boundary-aware detection and an explicit multilingual keyword list to reduce accidental SOS activation; still prioritize genuine SOS. |
| SOS with no pin, only one coordinate, malformed text, out-of-range values or no facilities | Ask for a supported pin/pair; validate `-90..90` latitude and `-180..180` longitude; never save invalid coordinates; return clear fallback if facilities are unavailable. |
| SOS repeated rapidly or DB/SSE failure | Acknowledge safely, prevent accidental duplicate incidents where policy allows, log failures without leaking coordinates, and do not claim successful incident creation if persistence failed. Keep SOS free of LLM/network dependencies. |
| Lost report with missing descriptors or unsupported zone | Validate required minimum fields and ranges; allow “unknown” explicitly; reject invalid zone IDs; disclose that low-information reports may produce weak/no match. |
| Match at exactly 0.6, ties, missing time, timezone mismatch, resolved report or self-match | Apply documented threshold inclusively, use deterministic tie ordering, normalize timestamps, consider only eligible open opposite-type reports, avoid matching a report to itself, and check match ownership before confirming. |
| Cross-site report exposure | Authenticate/authorize list and confirmation access before real data; do not make names/chat IDs globally searchable; rate-limit and audit sensitive actions. |
| Consent pending then “no,” timeout, `/stop`, another command, process restart or duplicate “yes” | Persist pending state safely or expire it; require exact affirmative consent; cancel on no/timeout/unsubscribe; make insert idempotent; never treat an unrelated message as consent. |
| Lite mode output | Check every route/template and exception path for <=200 characters, plain text only, no buttons, keyboard or media; support explicit exit if intended. |
| Gemini unavailable, slow, malformed or prompt injection | 3-second bound, one attempt only, strict allow-listed intent schema, strip digits before external call, discard free-form text, fall back immediately to a local menu/template; never use for SOS/lost-found. |
| Unsupported language, mixed script or translation ambiguity | Fall back to a clear supported-language menu, preserve user choice, and have humans validate safety terminology. Critical instructions should not depend on an unreviewed translation. |
| Concurrent Telegram polling / multiple backend workers | Ensure only one poller per bot token; use shared durable session/consent state if scaling workers; protect simulator state from concurrent mutation. |
| Public demo deployment / database reset | Protect scenario and incident APIs, configure CORS narrowly, do not expose admin-only operations unintentionally, back up only under retention policy, and reset only demo data. |

## 9. Feasibility, impact and risk analysis

### Feasibility

The present stack is suitable for a single-host prototype: Python async services and SQLite keep setup light; FastAPI exposes REST/SSE; React and Leaflet avoid a paid map SDK; deterministic templates and simulation allow a no-key demo. The repository already contains core UI pages, sample geography, facilities, focused unit tests and lifecycle scripts.

Moving from demo to operations requires a separate validation and integration phase: approved zone geometry and capacity assumptions, a trustworthy source of current counts, road/path network and closures, facility availability and ownership, secure operator access, incident procedures, high-availability service, and privacy/retention review. No performance or safety outcome should be claimed until a controlled pilot measures it.

### Expected impact (hypotheses to measure)

- Shorter time for a visitor or operator to identify a high-risk demo zone and a candidate alternative.
- More consistent access to instructions across supported languages and low-bandwidth text.
- Faster, structured handoff of an SOS location to a human responder workflow.
- Less manual scanning of open lost-and-found reports through explainable candidate ranking.
- Better planning discussions through repeatable scenario runs and a shared map.

Suggested pilot measures: time-to-understand a zone state, task completion for locating a facility, SOS form completion/error rate, comprehension by language, stale-data duration, match review precision at human confirmation, and time to purge records. Establish baseline, participant consent and success targets with event authorities before collecting results.

### Risk register

| Risk | Why it matters | Mitigation before operational use |
|---|---|---|
| Synthetic counts mistaken for live data | Could create false confidence in safety | Permanent badge, timestamps/source labels, demo banner in exports, no live claim until integrated and monitored |
| Incorrect thresholds or area assumptions | Incorrect risk bands and capacity interpretation | Expert review, calibration study, versioned configuration, conservative fallback and human authority |
| Adjacent-zone recommendation is not a safe route | Adjacency is not a walkable network; routes may be blocked | Integrate verified paths, closures, accessibility and operator approval; show no route if unknown |
| Demo facility is unavailable or coordinates are inaccurate | A person could be directed to the wrong location | Verify facility owner, hours, service status and geodata; expose last-verified time; maintain official helplines |
| Personal data persists or is exposed | Child/separated-person details and precise locations are sensitive | Minimize fields, access controls, encryption/log hygiene, explicit retention owner and verified purge |
| False or missed SOS | Emergency trust and response may be affected | Boundary-aware multilingual trigger, visible manual SOS control, exact location validation and failure-safe messaging |
| LLM error or unsupported language | Incorrect intent or unsafe phrasing | Keep it optional and intent-only; allowlist intent; template output; fallback on timeout/invalid result; human translation QA |
| Connectivity/service interruption | Visitors may be unable to retrieve latest data | Clear offline/stale state, cached verified static contacts, redundant authorized channels, tested recovery |
| Abuse, spam or unauthorized reports | Operator overload and privacy exposure | Rate limits, verification/authorization, moderation queue, audit trail and retention controls |
| Unclear team/authority accountability | Alerts may be unowned or ignored | Document duty roles, escalation SLA, incident status transitions and control-room approval |

## 10. Full implementation plan for the next AI/development cycle

Treat each phase as a separately reviewable milestone. Start by inspecting repository status and local instructions; preserve existing user changes. Do not claim completion until acceptance criteria are met. This plan is not evidence that unfinished features are already implemented.

### Phase 0 — Submission and source-of-truth cleanup

1. Keep `AGENTS.md`, `docs/BLUEPRINT.md`, `.env.example` and runtime aligned: long polling only, no webhook/ngrok steps, and accurate thresholds/status.
2. Review the new root README's setup commands from a clean checkout; confirm environment variable names and database working-directory behavior.
3. MIT license is now present; confirm the copyright-holder label with the team and keep third-party data/dependency terms distinct. Frontend dependencies have a lockfile but use version ranges.
4. Record provenance and license for each geographic source; verify OpenStreetMap attribution/data obligations and include citations in slides.
5. Current architecture, API inventory, data model, diagram, sample data and test index are documented; publish a working public repository URL.

**Acceptance:** a clean checkout can be set up from README; config names match code; no stale webhook steps remain; simulated assumptions and data sources are identified; repository license holder and external data terms are clear.

### Phase 1 — Data validation and deterministic core

1. Make required missing data a clear startup/health failure instead of silently initializing empty geography.
2. Strengthen Pydantic schemas: strict external payloads, coordinate bounds, nonempty identifiers, positive capacity/area, supported enums, geometry validation, cross-reference checks and safe error responses.
3. Make scenario updates/reset atomic; validate unknown scenario requests as client errors; define whether counts can exceed assumed capacity and how reset seeds are computed.
4. Add structured risk outputs with documented threshold config, previous/current samples, stale timestamp and explicit “forecast is heuristic” metadata.
5. Validate neighbor relationships and, before describing diversion as routing, replace adjacency-only logic with a verified graph including closures and accessibility constraints.

**Acceptance:** boundary/error tests cover malformed geography, invalid zones, all threshold boundaries, forecast discontinuities, unknown scenarios, reset consistency and no-safe-neighbor behavior.

### Phase 2 — Real-time dashboard and service reliability

1. Publish typed initial/tick/reset/incident SSE events with event IDs, timestamps and heartbeats.
2. Add client stale/connected indicators, snapshot recovery, bounded event history, duplicate suppression and map-safe loading/error/empty states.
3. Ensure incident markers and selected-zone state recover after reconnect; fetch a fresh snapshot after network interruption.
4. Restrict CORS by deployment environment, protect operator-only scenario/incident actions, and add request logging without coordinates/PII.

**Acceptance:** browser can disconnect/reconnect and recover without duplicated/missing state; an operator can tell fresh data from stale data; no user-facing screen implies live status during simulator mode.

### Phase 3 — Chat, language and lite-mode contract

1. Share one intent/response pipeline or a clearly tested adapter contract across web and Telegram.
2. Keep keyword rules as deterministic fallback; whitelist allowed intent values; bound Gemini to one request within 3 seconds; remove digits from request text if external call is used; discard all model prose and render only templates.
3. Ensure SOS branch occurs before LLM; exclude lost/found flow from LLM; test prompt-injection, malformed output, timeout and missing-key scenarios.
4. Make `/lite` durable for session and test every response path for 200-character maximum, plain text, no buttons/media; define a way to exit lite mode.
5. Review each supported translation with fluent speakers; label unreviewed languages as experimental.

**Acceptance:** all intents work without Gemini; no LLM call on SOS or lost/found; invalid/slow Gemini immediately falls back; multilingual and lite behavior is consistent across adapters.

### Phase 4 — SOS and verified facility workflow

1. Validate and version facility records from approved source data; provide facility status, hours, type, last verified time and a human owner.
2. Normalize coordinate pin and text input paths; reject partial/out-of-range coordinates; define location consent and retention.
3. Save incident with an idempotency key or duplicate handling; return the nearest verified facility and accurate distance; never say a team was dispatched without dispatch-system acknowledgement.
4. Add operator authentication, safe incident status transitions, audit events and a controlled dashboard incident workflow.
5. Test no facilities, nearest-tie, poles/dateline math, repeated SOS, database error and SSE outage.

**Acceptance:** the user receives a truthful safe reply within the stated latency target; operator state is auditable; distance and facility are verified; no external LLM is in the path.

### Phase 5 — Lost-and-found, consent and lifecycle privacy

1. Define minimal required fields, optional unknown values, age and time validation, zone validation and clear user consent notice.
2. Enforce lost-vs-found opposite-type matching, open status, self-match exclusion, normalized timestamps, deterministic ties, `score >= 0.6`, top-three cap and score explanations.
3. Authorize report creation, retrieval and confirmation; prevent arbitrary ID resolution; add rate limits, moderation and sensitive-field masking.
4. Implement actual subscription persistence after explicit affirmative consent; persist zone/language and last-alert time; make confirmation idempotent; implement unsubscribe and one alert per eligible level change/cooldown.
5. Make purge repeat-safe and observable; purge LostReport, Incident, Subscription, sessions, logs, exports and backups per the approved event window; retain only deletion audit counts without personal data.

**Acceptance:** consent denial/timeout never creates a subscription; only explicit yes creates one; unsubscribe stops future alerts; cutoff/tie/invalid report cases are covered; purge can be verified and repeated safely.

### Phase 6 — Operational validation and release

1. Secure deployment, secrets, database migrations/backups, access controls, rate limiting, CORS, health/readiness, monitoring and rollback.
2. Load-test simulator/SSE and run security/privacy review on report and incident access.
3. Test with venue authorities, responders, translators and pilgrims using approved simulated exercises first; calibrate real data only with written approval and a source owner.
4. Prepare a human incident playbook, fallback channels, map/data update process, on-call owner and training.
5. Measure pilot metrics; publish limitations and results with clear consent and no unsupported safety claims.

**Acceptance:** signed data ownership, verified facilities, controlled pilot approval, reproducible deployment, observed recovery, privacy/retention sign-off and measured usability outcomes.

### AI-ready implementation prompt

> Work on the KumbhRaksha repository. First read `AGENTS.md` and `docs/BLUEPRINT.md`, inspect `git status`, and preserve all existing uncommitted user changes. Use `docs/HACKATHON_SUBMISSION_REPORT.md` as the intended product and implementation map. Implement only the milestone explicitly requested. Do not invent coordinates, zones, facility facts, team details, partner approvals, performance results or live operational capabilities. Keep all demo telemetry visibly labelled SIMULATED DATA. All external input must be validated; required geography must fail clearly if missing. SOS keywords/location handling must run before any LLM; SOS and lost-and-found must never call an external LLM. Gemini is optional, intent-only, one bounded attempt, allowlisted/validated, digit-stripped, with immediate local fallback and template-only user replies. Keep `/lite` responses <=200 characters with no buttons or media. Use Telegram long polling only. Do not add face recognition, photos or biometrics. Enforce explicit consent before persisting subscriptions, implement level-change/cooldown semantics, and honor event-window data deletion. For report matching enforce the documented threshold and top-three behavior. Add/adjust tests for changed behavior and update docs/config examples alongside code. Before declaring a milestone complete, report changed files, edge cases addressed, tests run and known limitations; never claim a test, integration, dispatch or production capability that was not actually verified.

## 11. Seven-slide presentation plan

Keep the final deck to **seven slides total** and use the official template without changing its required pointers. Replace bracketed placeholders with verified team registration details. Use diagrams, short labels and visuals rather than paragraphs. Remove the template's instruction slide before export.

### Slide 1 — Cover

- **Concept:** KumbhRaksha: Simulated Crowd Safety and Emergency Support
- **Theme:** Disaster Mitigation, Kumbh mela & Health Service Delivery
- Team name: `[registered team name]`
- Team ID: `[portal team ID]`
- State/UT: `[verified State/UT]`
- Add an unobstructed **SIMULATED DATA** badge.

### Slide 2 — Problem / proposed solution

- **Problem:** fast-changing crowd conditions; fragmented zone, help and incident information; language and connectivity barriers.
- **Users:** pilgrims/families, control-room operators, medical/police/facility teams.
- **Solution diagram:** zones → simulated density/risk → map/forecast/divert → chat/SOS/lost-and-found.
- **Innovation:** one interpretable, multilingual workflow; explainable thresholds and text matching; simulation-first validation.
- **Limit:** no live sensors or real dispatch in the prototype.

### Slide 3 — Technical approach

- **Stack:** Python, FastAPI, SQLite/SQLAlchemy, Pydantic, asyncio; React 19/TypeScript, Vite, Leaflet; SSE; Telegram long polling; optional Gemini intent classification.
- **Flow:** GeoJSON/demo facility data → simulator → risk engine → REST/SSE → dashboard and chat.
- Include a small architecture flow and repo URL: `[public URL]`.
- Demo video: `[link or uploaded filename]`.
- **AI use:** core risk and matching logic are deterministic; optional Gemini only assists intent classification; keyword/templates are fallback; no LLM for SOS/lost-and-found. Add team’s actual AI-development-tool disclosure if required.

### Slide 4 — Impact potential

- **Potential benefits:** quicker shared situational awareness; easier access to safety information; structured SOS context; faster human review of possible lost-and-found matches.
- **Stakeholders:** pilgrims/families, event control room, medical/police responders, facility operators, local authorities.
- **SDGs:** 3 Good Health and Well-being; 11 Sustainable Cities and Communities.
- **Measures:** time to interpret risk, facility-finding task success, language comprehension, SOS completion, human-confirmed match quality.
- Identify outcomes as hypotheses until piloted.

### Slide 5 — Feasibility and risk analysis

- **Feasible today:** free/open-source local demo stack, six sample zones, eight demo facilities, simulator, web UI, tests.
- **Key risks:** simulated values mistaken as live; unverified thresholds/geography; adjacency mistaken for route; sensitive report/location retention; failed connectivity/false SOS.
- **Controls:** persistent simulation label, validated source data, human authority, verified network/facilities, consent/access controls, purge/recovery plan.
- State what must happen before real-world use: source validation, security/privacy review and supervised pilot.

### Slide 6 — Team and journey

- Team name and composition: `[use portal registration]`.
- Roles: `[name] — backend/simulation`; `[name] — frontend/GIS`; `[name] — research/UX/testing`; `[name] — presentation/operations` (assign only to actual teammates).
- Challenges: representing rapidly changing conditions; balancing usefulness with uncertainty; keeping multilingual help concise; protecting sensitive reports.
- Journey: map and sample data → risk/SSE demo → pilgrim chat/SOS/lost-and-found → validation roadmap.
- Do not invent names, enrollment evidence or accomplishments.

### Slide 7 — References

- United Nations, SDG 3: [sdgs.un.org/goals/goal3](https://sdgs.un.org/goals/goal3).
- United Nations, SDG 11: [sdgs.un.org/goals/goal11](https://sdgs.un.org/goals/goal11).
- OpenStreetMap copyright and attribution: [openstreetmap.org/copyright](https://www.openstreetmap.org/copyright). Confirm the source actually used for each project geometry and retain required attribution.
- Project implementation and demo data: `[public repository URL]`, `docs/BLUEPRINT.md`, `data/README.md`.
- Cite any additional map, crowd-safety, health or event facts used in the deck; do not add uncited statistics.

## 12. Demo video narration (target: about 3 minutes 40 seconds)

The script below is about 447 spoken words. At a clear pace of roughly 120–125 words per minute, with short pauses for clicks and screen changes, it runs about 3:35–3:45. Keep the SIMULATED DATA badge visible in every dashboard shot. The cues describe the intended recording sequence; rehearse the exact screens once before recording.

### 0:00–0:22 — Opening

**On screen:** Open the dashboard, show the map and persistent SIMULATED DATA badge.

> At a large pilgrimage, crowd conditions can change quickly. Families may need to know which area is busy, where help is located, and what information to share. Event teams need a common picture too. KumbhRaksha brings these needs into one safety-information prototype.

### 0:22–0:44 — Context and data boundary

**On screen:** Show the six sample Haridwar zones and badge.

> This demo covers six sample zones in Haridwar. Counts come from a local simulator, and facility records are demonstration data. There is no connection to live cameras, phones, official sensors, or emergency dispatch. The SIMULATED DATA badge stays visible so the limits are clear.

### 0:44–1:13 — Scenario and density map

**On screen:** Select `peak_snan_morning`; show a tick and zone colors/legend.

> I’ll select peak snan morning. Every five seconds, the simulator changes the counts and updates the dashboard. Zone colors use density bands: green below one person per square metre; yellow from one to below two point five; orange from two point five to below four; and red at four or more. These are transparent prototype assumptions, not approved safety limits.

### 1:13–1:48 — Zone detail, forecast, and divert

**On screen:** Select a zone; point to count, density, level, estimate, and suggested adjacent zone.

> I’ll open a zone detail. It shows simulated count, estimated density, risk level, and a short-term time-to-red estimate. The estimate extends the latest count change and appears only below thirty minutes. It is not a stampede prediction. The panel may also suggest the least-dense adjacent zone that is not red. This checks adjacency only; it cannot verify a walkable, open, accessible route or spare capacity. Treat it as information to assess, not directions.

### 1:48–2:15 — Chat

**On screen:** Ask the chat about Har Ki Pauri; show the reply and language control.

> Next, I’ll ask the chat about Har Ki Pauri. It answers from current simulated state using fixed templates. Keyword rules work without an AI key. Optional Gemini assists intent classification; it does not write the safety response. The interface offers several Indian languages and a short text mode. Native speakers should review translations before public use.

### 2:15–2:46 — SOS information handoff

**On screen:** In local FastAPI `/docs`, submit a sample location from the configured demo facility data. Return to the dashboard and show the incident marker.

> For SOS, I’ll submit a sample location in the local API documentation, using data from the demo facility file. The system finds the nearest configured facility, records an incident, and the dashboard displays its marker. This is a local information handoff: it does not contact responders, confirm a facility is open, or dispatch emergency services. Real use needs verified facilities and an authorized response process.

### 2:46–3:07 — Lost and found

**On screen:** Submit a sample text report and show ranked candidates and score details.

> Lost and found accepts text such as approximate age, clothing, zone, and report time. It ranks possible open reports and shows score details for human review. A result is only a lead to verify. There are no photos, face recognition, or biometric data.

### 3:07–3:40 — Impact and close

**On screen:** Return to the dashboard, then end on the KumbhRaksha title and simulation badge.

> Our intended benefit is quicker shared awareness and easier access to help across languages. Before field use, we need approved zone maps, calibrated inputs, verified routes and facilities, secure access, consent and retention controls, and supervised exercises with event authorities. We should measure usability and task completion before claiming impact. KumbhRaksha is a transparent simulation today and a starting point for validating this workflow.

## 13. Submission readiness checklist

- [ ] Public GitHub/GitLab URL works without team-only access.
- [x] Root README documents setup, environment variables, commands, demo, tests and limitations; validate from a clean checkout.
- [x] Technical design document and architecture diagram document long polling, APIs and implementation status.
- [x] Sample data and test-case index are included; verify source provenance and attribution before publishing.
- [x] MIT license file is present; confirm that “KumbhRaksha contributors” is the preferred copyright-holder label.
- [ ] Backend tests and frontend production build are run and results recorded before submission.
- [ ] Official seven-slide template is used; instruction slide deleted; deck exported as PDF under the size limit.
- [ ] 3–5 minute 720p+ MP4/MOV video is recorded under the size limit.
- [ ] Team name, ID, state, actual role assignments, enrollment proof and declaration are provided by the team.
- [ ] No unsupported claims of live data, official integration, actual dispatch, measured impact or real-time coverage appear in portal text, deck or video.

