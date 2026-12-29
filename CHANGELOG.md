# TouHou Changelog

## v0.20.0 (2026-12-28)

- **An atlas with a memory.** Start at the shrine and choose how to enter the forest. Four approaches, twelve newspaper decisions and four side stories shape twenty places. Collect 43 different woodcuts across journeys.
- **Roads and reunions.** Follow requests from 63 travellers, fold maps, open two-way roads and return when their keepers are on duty. Bring friends together at a rotating market, deliver a tea table, and choose where to spend the night.
- **The other sketch.** Meet the person whose original proposal you passed over. A one-way sign saves fifteen minutes on ordinary trips in the chosen direction and reveals a story on first arrival.
- **Replay.** Keep earlier roads across editions, revisit the same place under different circumstances, and branch from a manual point. Compare two local saves at shared milestones. A double landscape is a plain PNG souvenir. A character export contains private story data.
- **Travel and storage.** Show separate arrival forecasts for roads and shortcuts. Respect empty scenes when residents are elsewhere. Reduce repeated schedule and identity work on long saves. Handle brief Windows file locks and support the native Save As dialog. Save schema 14 and content schema 8 are unchanged.
- The new offline playtests in `scripts/playtest-waymarks.py` and `scripts/playtest-seasons.py` cover separate route conditions and a continuous two-volume journey respectively.
- **Stage 1 — Stabilization, Verification Gates & Reliability**:
  - Fix the 3 Ruff `B023` loop-variable binding defects in `tests/unit/test_desktop_instances.py` and expand `package.json` `check:ruff` to cover `backend`, `evaluate_narrative.py`, `tests`, `build_identity.py`, and `scripts` with 0 warnings.
  - Extend `js/vue/download-png.js` Blob URL revocation delay to `60000ms` with a `pagehide` unload cleanup listener so native Save-As dialogs never produce 0-byte exports, and read/restore `ALLOW_DOWNLOADS` defensively via `.get("ALLOW_DOWNLOADS", False)` in `backend/desktop_launcher.py`.
  - Fix `backend/services/npc_schedule_service.py` (`place_scheduled_npcs`) so live scenes suppress static resident fallback only for schedule-managed canonical NPCs (and actively relocated custom NPCs), preserving unscheduled custom NPCs bound to canonical IDs, parent region IDs, or custom sub-location IDs.
  - Harden Windows file-lock retries in `backend/world_manager.py` (`_finish_file_change`) with `(0.02, 0.05, 0.1, 0.2, 0.35)` backoff (`720ms` total) and `WinError 5` retry support for `os.unlink`, `Path.unlink`, and bound `journal.unlink` alongside `os.replace`.
  - Integrate full stdlib-only `waymarks` static cross-table validation (20 sites, 63 routes/destinations, 63 NPCs, `GOODS`, `SKETCHES`, `LETTERS`, `IMPRESSIONS`, `DUETS`, `BOOKS`, and AST-extracted `tea.KETTLES` / `lodging.NIGHTS`) into `backend/services/content_validation_service.py`.
- **Stage 2 — Cross-System Integration, Caching & Diagnostics, Offline Entry IA & E2E Sharding/Visual Baselines**:
  - Wire `resolve_bond_bonuses` into `backend/services/waymarks/tea.py` (seated tea & shared tea) and `backend/services/waymarks/lodging.py` (preview + full/interrupted stays) with exact `1x` (`"挚友"` / confirmed `>=88`) and `2x` (`"挚爱"` `>=96`) bonuses matching server-authoritative execution and surfaced with concise UI copy (`waymark-tea.js`, `waymark-inn.js`); award `+1` affinity (`"风物志 · 两地小集"`) to both stallholders in `backend/services/waymarks/market.py:stamp` while preserving idempotent `operation_id` replay safety and the `"挚爱"` no-decay lock.
  - Add a thread-safe bounded `(resolved_path, st_mtime_ns, st_size)` snapshot summary cache in `backend/services/waymarks/replay.py` returning deep-copied structures and cleanly refreshing/evicting on edits and deletions; enhance `backend/services/waymarks/ledger.py` to distinguish character-clock-behind-waybook (`CLOCK_BEHIND`) from field corruption with actionable record/field diagnostics while preserving API compatibility.
  - Optimize `js/vue/waymark-postcard.js` to fetch and parse `/static/ui/waymark-prints.svg` once across all `<defs>` blocks and serialize minimal standalone SVGs (`<defs>` + target `<g>`) preserving exact `1600x960` rendering and privacy stripping; update `js/vue/waymark-parallel.js` to use the active session `worldId` with `'world_touhou'` fallback.
  - Restructure offline entry IA (`feature_waymarks_drawer_rest`) to spotlight **「风物志」** on the title screen, in-game HUD, and field guide while folding remaining offline stories into a collapsed-by-default **「更多离线手记」** drawer with keyboard accessibility (`aria-expanded`, `aria-controls`, `Escape` focus restore) and WCAG AA contrast in light and dark themes.
  - Split `e2e/visual.spec.mjs` into `npm run test:e2e:visual` with Linux visual baselines (`*-linux.png`, leaving all `*-win32.png` snapshots untouched), add `test:e2e:core` and `test:e2e:waymarks` sharding scripts in `package.json`, and add comprehensive cross-system tests (`tests/integration/test_river_stage2_cross_system.py`, `e2e/stage2-river-integration.spec.mjs`) covering 40h wait crossing incident countdown zero, `waymarks` high-bond & market affinity, custom NPC live scene roster, and delayed PNG download / minimal postcard SVG rendering.
- **Phase 3A — Lightweight Architecture Stabilization (Composable Travel Modifier Pipeline & Zero-Dependency CSS Bundle)**:
  - Extract a typed, ordered `TravelModifierPipeline` (`quote` / `cost` / `arrive` contexts and composable registry) into `backend/services/travel_modifiers.py` and route `backend/services/world_economy_service.py` (`preview_travel`, `perform_travel`, `_apply_travel_cost`, `_travel_time`) through it with strict behavior, math, copy, and save-format parity, adding focused unit coverage in `tests/unit/test_travel_modifiers.py`.
  - Add zero-dependency deterministic CSS merger `scripts/build-css.mjs` (`npm run build:css` + `--check` integrated into `npm run check:css` and `npm run quality`) compiling `css/vue-game.css` and all 24 `css/components/*.css` `@import`s into `css/vue-game.bundle.css` with relative `url(...)` rewriting and circular-import detection, updating `index.html` to eliminate the 24-file `@import` waterfall with zero visual drift and adding `tests/unit/test_css_bundle.py` and `e2e/phase3a-css-bundle.spec.mjs`.
- **Phase 3B — Companion-in-Party Travel, Bidirectional Incident-Waymarks Causality & Relevance-Scored AI Dynamic Memory Recall**:
  - Add server-authoritative traveling companions (`backend/services/companion_service.py`, `backend/routes/companion.py`, `CompanionTravelModifier` in `backend/services/travel_modifiers.py`) allowing players to invite one present `"挚友"` (`1x`, `>=88`) or `"挚爱"` (`2x`, `>=96`) NPC to travel together, with strict `extra="forbid"` schemas, optimistic locking, idempotent `operation_id` replay, non-destructive V8–V14 compatibility (`save_schema: 14`), 100% quote/execution parity on fatigue/pollution reduction with non-negative floors, persistent destination roster presence, exclusive `"挚爱"` arrival echoes, shared tea/lodging 1x/2x parity, and zero fresh-game HUD pixel drift (`NpcPanel`, `AtlasDialog`).
  - Implement bidirectional Incident <-> Waymarks causality (`backend/services/incident_waymark_bridge.py`, `IncidentTravelModifier` in `backend/services/travel_modifiers.py`): active unresolved/escalated incidents apply deterministic route advisory/pollution pressure (`advisory` / `elevated` / `severe`) buffered by shaded shortcuts, market lifts, or active companions, and surface active atmosphere / resolved relief notes in Waymarks tea, lodging, and journal views; meaningful Waymarks milestones (`visit`, `stamp`, `share`, `join`, `tea`) organically and idempotently unlock regional main-incident clues with zero API key required.
  - Upgrade `backend/services/offline_context_bridge.py` with deterministic 4-tier relevance scoring (`score_offline_context_candidates`) prioritizing active companion -> present NPCs -> current scene incident/leads/waymarks -> recent milestones within a bounded character budget while keeping the static KV prefix 100% untouched (`prefix_cache_hit_rate: 1.0`), backed by new unit, integration, and live Chrome E2E tests (`test_phase3b_companion_and_incident.py`, `test_phase3b_companion_and_incident_loop.py`, `e2e/phase3b-companion-incident.spec.mjs`).

## v0.19.4 (2026-12-23)

- **Ultimate `"挚爱"` Bond Tier & Unified 1x (`"挚友"`) / 2x (`"挚爱"`) Gameplay Bonuses**:
  - Add an explicit ultimate vow step (`kind="vow"`, `"终极誓约"`) in `backend/services/relationship_dynamics_service.py`, `backend/services/life_simulation_service.py`, and `backend/routes/records.py` (`command="propose_vow"`) on top of confirmed `"伴侣"` / legacy `"道侣"` at `score >= 96`, preserving the strict non-auto-confirm romance boundary (`>=88` unconfirmed remains `"挚友"`) and promoting accepted vows to `status="beloved"`, `bond_archetype="romance"`, `bond_tier=3`, `stage="挚爱"`, and idempotent codex milestone `top_bond:挚爱` (`codex_service.py`).
  - Introduce a single source-of-truth bonus resolver (`bond_tier_multiplier()` / `resolve_bond_bonuses()`) in `backend/services/relationship_service.py` assigning `1x` to `"挚友"` and `>=88` confirmed romance (`"恋人"`/`"伴侣"`/`"道侣"`) and `2x` to `"挚爱"` (`>=96`), with no-decay affinity locking (`is_beloved_locked()` / `beloved_score_floor()` / `adjust_relationship_dimensions()` ensuring active `"挚爱"` scores never decrease across deltas, hostile/lower LLM attitude labels, refusal cooldowns, or dimension updates while positive increases ratchet up the floor and explicit `choice="friendship"` romance closure exits `"挚爱"` and restores normal decay), and full V8–V14 save compatibility (`save_migrations.py`, `character_view_service.py`).
  - Wire exact 1x / 2x gameplay buffs without double-stacking across all four hooks: duel ally assist (`backend/services/game_rules.py`, `backend/services/kites/{combat,meeting}.py`: mid-phase margin `10.0` vs `16.0`, finale bonus `+8.0` vs `+16.0`, fatigue cost `2` vs `1`, defeat injury `0`, and `1` vs `2` assists per duel while keeping `ally_assist_used` backward-compatible), rest fatigue recovery (`-25` vs `-32` over `-18` baseline), barrier resonance recovery (`+3` vs `+6` per turn), and incident investigation synergy (`backend/services/incident_service.py`, `turn_resolution_service.py`: `+4%` vs `+8%`).
  - Add dynamic-only `【究极羁绊·挚爱（此生挚爱·双倍羁绊·好感锁定不降）】` prompt framing (zero static KV prefix edits), `.is-bond-ultimate` portrait ring, `.th-high-bond-badge.is-ultimate` & `.th-bond-lock-pill` (`好感锁定不降`, WCAG AA light & dark), 1x/2x bonus summary, `"终极誓约"` proposal controls in Bonds & Life panels, and `2/2` `"挚爱"` duel assist HUD (`js/vue/game-screen.js`, `js/vue/game-dialogs.js`, `js/vue/life-panel.js`, `js/vue/dialog-actions.js`, `js/vue/kite-dialog.js`, `css/vue-game.css`), plus regression (`tests/regression/test_v0194_zhiai_ultimate_bond.py`) and live Playwright E2E coverage.
- **Stage A3 — Zero-Asset Procedural Scene/Weather Ambient Audio, Local BGM Manager & Release Metadata Sync**:
  - Build zero-copyright, zero-external-asset procedural Web Audio scene & weather ambient soundscapes in `js/ghost/ui/audio.js` covering all 20 canonical locations (shrine wind chimes, bamboo rustle, mansion hearth/clockwork, village murmur/distant bell, lake/forest breeze, sacred temple drone, subterranean rumble) with rain/snow/mist/night modifiers, strict autoplay gesture unlock, independent `localStorage` toggle/volume persistence, and leak-free node/timer teardown on scene change, mute, or session exit (`js/vue/game-screen.js`).
  - Upgrade Settings Tab 3 (`js/vue/settings-dialog.js`, `css/app.css`) with independent Ambient toggle/volume/profile indicator and a **Local BGM Manager** over `/api/bgm/manifest` featuring track discovery, preview/stop, local BGM upload/delete (`POST /api/bgm/upload`, `DELETE /api/bgm/{filename}` in `backend/routes/system.py` with strict `.mp3/.ogg/.wav/.flac/.m4a` allowlist, filename sanitization, path containment, 25 MB streaming cap, and atomic writes), and persistent per-scene / global BGM binding with automatic fallback to ambient.
  - Bump release metadata to `v0.19.4` across `version.json`, `package.json`, `package-lock.json`, `README.md`, `玩前必读.txt`, `CHANGELOG.md`, and `updatelog.md` while keeping `save_schema: 14` and `content_schema: 8` untouched.
- **Stage A2 — 100% Roster `npc_traits` & `sample_lines`, `personal_events` Expansion (49 NPCs) & 12-Incident Clue/Escalation Arcs**:
  - Expand `worlds/world_touhou/life_content.json` `npc_traits` from 44 to **94/94** canonical NPCs (100% roster coverage with valid styles and reachable item tags).
  - Add 3 concise canon-accurate Chinese voice-anchor `sample_lines` for all **94/94** NPCs in `worlds/world_touhou/npcs/npc_index.json` (plus `BUNDLED_NPC_BACKFILL_VERSION = 5` backfill in `backend/services/npc_content_service.py` and schema update in `content_schemas/npcs.schema.json`), and wire selective low-token dynamic injection (`<= 2` lines, `< 80` tokens per focus NPC, capped scene total) across `turn_context_service.py`, `routes/ghost.py`, `agent_scheduler.py`, and `agent_context_service.py` while keeping the static KV cache prefix byte-identical.
  - Expand `worlds/world_touhou/events.json` `personal_events` from 20 NPCs (40 events) to **49 NPCs (98 events)**, closing Tier-4 blank factions across 地狱, 魔法之森三妖精, 月兔, 依神姐妹, 三途河畔, 灵长园, 草根妖怪, 命莲寺, 神灵庙, 虹龙洞, and 刚欲同盟.
  - Populate all **12/12** incidents in `worlds/world_touhou/incidents.json` (and `content_schemas/incidents.schema.json`) with structured 3-clue investigation arcs (`clues`, synced cleanly with `press` milestones in `backend/services/press/journey.py` without duplicate state) and idempotent 80% countdown `escalation_beat` events (weather anomaly via `world_economy_service.py` + urgent NPC letter dispatch via `record_open_event()` + dynamic `story_director` framing in `incident_service.py` and `story_summary_service.py`) with full V8–V14 save backward compatibility (`save_schema: 14`, `content_schema: 8`).
  - Include `relationship_progress` in `POST /api/ghost/producer_console/set_relationship` (`backend/routes/producer.py`) so `producer-console.js` syncs live, extend stdlib-only `backend/services/content_validation_service.py` (`scripts/validate-content.py`) with full Stage A2 coverage gates, and add `tests/regression/test_v0194_stage_a2_content_incidents.py`.
- **Stage A1 — Offline-to-AI `npc_memories` & Keepsakes Loop, `.th-duel-hud` Ally Assist & Top Relationship Stage Fix**:
  - Add deterministic `source_event_id` deduplication (covering both hot buckets and `npc_memory_archive`) in `backend/services/npc_memory_service.py` and shared helper `backend/services/offline_memory_keepsakes.py`.
  - Wire all 5 offline subsystems (`press`, `lantern`, `soundwalk`, `outings`, `kites`) to persist structured long-term memories into `npc_memories` and award lightweight, idempotent named keepsakes into `inventory_state` on key milestones, naturally recalled by `memory_retrieval.py` in AI mode with static KV prefixes untouched.
  - Expose `eligible_ally` inside `.th-duel-hud` (`js/vue/game-screen.js`, `js/vue/kite-journal.js`, `css/vue-game.css`) with a clear ally status badge and accessible, double-click-safe one-click assist button wired into both AI and offline duel flows, and keep `active_duel.eligible_ally` strictly synced in `backend/services/game_rules.py`.
  - Fix the duplicate `"亲密"` stage at `>=88` in `backend/services/relationship_service.py` (`70–87` remains `"亲密"`, `>=88` resolves `"挚友"` without auto-creating unconfirmed romance), add high-bond prompt framing (`relationship_dynamics_service.py`), milestone badges/notes in UI (`game-dialogs.js`, `dialog-actions.js`, `game-screen.js`), and seamless V8–V14 save backward compatibility (`save_schema: 14`, `content_schema: 8`).

## v0.19.3

- **Stage 2 — Collaborative & Retrieval Full Streaming, Unified 4-Tab Settings Center & Adaptive `"幻想乡手账"` Navigation**:
  - Upgrade `collaborative` (multi-NPC concurrent decisions via `asyncio.as_completed` + incremental `agent_event` SSE delivery + host streaming narration) and `retrieval` (phase status events + token-by-token streaming narration) with automatic non-streaming capability fallback (`stream`) and clean abort/error rollback across backend (`ai_service.py`, `ai_provider_service.py`, `agent_scheduler.py`) and frontend (`agent-results.js`, `chat.js`, `dialogue.js`).
  - Redesign `SettingsDialog` (`js/vue/settings-dialog.js`) into an accessible 4-Tab Settings Center (`AI 模型与服务`, `叙事与体验`, `界面与无障碍`, `存档与诊断`) consuming `GET /api/ghost/provider/presets`, one-click BYOK & keyless local Ollama/LM Studio setup, live structured connection diagnostics, KV cache telemetry, theme & `"幻想乡手账"` density controls, quick PNG/JSON save export/import, and runtime/schema summary.
  - Introduce adaptive API-key navigation (`isHandbookNavFolded`): keep the 5 offline gameplay entries (`press`, `lantern`, `soundwalk`, `outings`, `kites`) flat when `!ai_ready`, and automatically fold them into a collapsible `"幻想乡手账"` toolbar menu/drawer when `ai_ready === true` (with real-time reactivity and optional `localStorage` override in Tab 3).
- **Stage 1 — AI KV Cache, BYOK + Local Models, Async Route Unblocking, 1v1 Pure-Action Input & Offline-to-AI Bridge**:
  - Pin `world_setting` as a static prefix section in `context_budget_service.py` and keep `gm_directive` inside dynamic JSON in `agent_scheduler.py` so static system prompts stay byte-identical across turns; normalize `cached_tokens` and `cache_hit_ratio` across OpenAI, DeepSeek, Anthropic, and Gemini in `ai_service.py` and `ai_diagnostics_service.py`.
  - Add 7 canonical BYOK provider presets (DeepSeek, OpenAI, OpenRouter, Google Gemini, SiliconFlow, Ollama local, LM Studio local) plus custom OpenAI-compatible support (`GET /api/ghost/provider/presets`, canonical `ai_ready` indicator), keyless local execution with clean `Authorization` header stripping, per-`(base_url, model)` 400/422 capability fallback caching, and structured secret-safe connection diagnostics.
  - Convert 60 blocking `async def` route handlers without `await` across `backend/routes/` (plus static asset handlers in `system.py`) to `def`, offload sync handlers behind `@serialize_character_access` and post-commit reads in `journal_actions.py` / `lantern.py` via `asyncio.to_thread`, and add an AST regression test guarding all route files.
  - Unblock pure-action inputs in 1v1 dialogue (`js/ghost/modules/chat.js`, `backend/routes/ghost.py`) and add a token-bounded, deterministic dynamic context bridge (`backend/services/offline_context_bridge.py`) summarizing active progress from all five offline subsystems (`press`, `lantern`, `soundwalk`, `outings`, `kites`) without touching the static KV prefix or legacy V8–V14 saves.
- **Stage 0 — Engineering Hygiene & Cross-Table Validation**:
  - Guard `outings` bookmark projection in `backend/world_manager.py` against malformed records and export `outings_router` and `soundwalk_router` in `backend/routes/__init__.py`.
  - Extend dependency-free `content_validation_service.py` (`scripts/validate-content.py`) with cross-table validation for all five offline subsystems (`press`, `lantern`, `soundwalk`, `outings`, `kites`).
  - Expand `tests/unit/test_api_contract.py` to resolve variable-bound and template-concatenated frontend endpoints (`kites`, `press/photo`, `list_characters`), resolve all Ruff warnings across `tests/` and `scripts/`, and add a curated `test:e2e:smoke` tier in `package.json` alongside the full `test:e2e` suite.

## v0.19.2

- Reopening an unchanged investigation no longer cancels a pending choice in another window. New characters start with their tasks synchronized, while old saves retain their one-time reward protection.
- Keep the text on Continue and Resume readable when the pointer rests on a save. Show keyboard focus on the title screen's creation, resume and continue buttons in light, dark and high contrast modes.

## v0.19.1

- Keep interrupted character and task saves together across repeated Windows file locks. Opening the character list previews a pending save without changing it. Resume the record to finish writing it, including when the first character file was interrupted.
- Exclude pending saves from NPC conversion targets. Writing a converted character to the global roster requires an explicit choice.
- Preserve Chinese reports on legacy Windows pipes. Exercise equivalent save paths and both KaiTi and SimSun snapshots on supported Windows installations.

## v0.19.0

- Play all twelve incidents offline as an editor. Choose a lead, travel, interview the witness, check a proof and decide whom to tell. Your decisions change the next invitation, the photo challenge and the campaign path.
- Explore the lantern story and night routes, collect melodies, invite six companions on outings, rebuild their postcards and carry the results of three-act spellcard duels to other characters.
- Use the travel atlas, schedule forecasts, itinerary and save bookmarks to pick up a story. Keep a manual marker before a choice and fork it without overwriting the original character.
- Separate the last 40 new manual markers from the automatic history. Retrying a lost character, fork or travel response no longer creates duplicate progress. Keep unsent drafts separate by character and timeline within the current tab.
- Fix item stacking, battle classification, NPC schedule lookups, Windows save and desktop reliability, and script encoding. Reduce repeated work in long saves and isolate browser tests from player data.
- Keep the save format at V14 and support the existing optional AI dialogue path.

## v0.18.0

- Merge duplicate Chimata and Hisami records through stable IDs and legacy aliases, preserving memories and existing relationships.
- Correct verified NPC species, abilities, affiliations, appearance and non-romantic personality details; retain custom body data and romance content.
- Upgrade known erroneous installed content with original-file backups, and reconcile diaries, appointments and correction records when loading or restoring saves.

- Add opt-in, identity-bound NPC decisions with zero to six participants per turn and a separate host narration.
- Introduce read-only permissioned evidence, structured proposals, candidate settlement and single final commit.
- Persist request reservations and subtask checkpoints; preserve unknown usage after cancellation and require manual retry.
- Add V14 additive migration with legacy mode as the default. Release verification and comparative evaluation are tracked in docs/project-governor.md.

## v0.17.0

- Add conservative action classification and deterministic daily activities with time, inventory and experience settlement.
- Advance NPC work by elapsed time and location, with material results and optional follow-up events.
- Separate affection from confirmed romance; personality-aware invitations and confessions require a player response.
- Add gift preferences, appointments, event lifecycles and participant-bound diaries in a Vue daily-life panel.
- Upgrade V1-V12 saves additively to V13, preserving legacy relationships, unknown fields and attribution corrections.

## v0.16.1

- Preserve historical scene, speaker, participant, visibility and NPC identities through prompt formatting and budgeting.
- Stop distributing private interactions to bystanders; quarantine unverified model memory proposals instead of promoting prose to facts.
- Bind profiles, current records and recalled memories to canonical NPC IDs; reject mismatched dialogue identities.
- Add additive V12 attribution metadata and correction records that survive archive compression and snapshot restore. Keep legacy originals and custom fields.

## v0.16.0

- Commit player actions, AI replies, state and turn receipts in one recoverable transaction; legacy clients can retain the existing append API.
- Preserve active coordinator stages during pruning and confirm cancellation before discarding pending turns.
- Verify every referenced history chunk and select only dependency-complete recovery snapshots.
- Recover pending turn IDs across reloads without automatically starting paid generation.
- Add rebuildable SQLite full-history search and bounded immutable memory-feature caching.
- Add scenario fact/isolation checks, response review, separate human scores and report export.
- Split high-frequency component styles and fix narrow/short viewport dialogs and long names.
- Add one-command local release orchestration and independent source/EXE/ZIP verification status. Save schema remains V11.

## v0.15.0

- Hardened save IDs and resolved storage paths; future save schemas cannot be downgraded. No import file-size limit was added.
- Expanded snapshot signatures and made imports/restores recoverable character/task transactions, with pre-restore backups and isolated workflow epochs.
- Added V11 immutable conversation archives, complete portable exports, full-history search, stable paging and independent branch edits.
- Ranked memory candidates globally across NPCs and unified canonical names, legacy IDs, portraits and evaluation personas through the NPC registry.
- Added bounded state responses, compact command receipts, paginated producer records and synthetic long-save benchmarks.
- Fixed mobile send-label clipping and added desktop/mobile, large-text and keyboard-height screenshot baselines.
- Added opt-in 24/60-turn production-pipeline evaluations with token/cost budgets and cancellation; automated tests use mock providers only.

## v0.14.1

- Restricted static routes to asset directories; cached asset URLs remain compatible without exposing the project root.
- Merged Patchouli's legacy identities across content and runtime services; V10 saves preserve original conflicting values, memories, and custom fields.
- Unified SVG, PNG, and multi-size Windows ICO assets with reproducible generation and integrity checks.
- Corrected release documentation, signing order, and extracted-ZIP verification; removed unused installer/log artifacts.
- Added static-access, identity-migration, branding, and documentation regression coverage.

## v0.14.0

- Preserved original memory archives and layered summaries with retrieval and restoration.
- Serialized character commands with persisted retry receipts and atomic state commits.
- Added continuous isolated production-turn evaluation, item effects, reputation outcomes, and NPC plans.
- Added incident variants, cycle-safe task identities, paginated virtual chat history, and stable message IDs.
- Added V9 save migration, embedded build fingerprints, verified-EXE packaging, and clean extracted-ZIP smoke tests.

## v0.13.0

- Added runtime service watchdogs, bounded AI concurrency, request timeouts, SSE heartbeats, and turn lock timeouts.
- Added opt-in live narrative evaluation with four fixed Touhou scenarios and privacy-safe reports.
- Added actionable inventory, equipment, gifts, reputation benefits, repeatable incident cycles, and persistent NPC agency.
- Expanded the producer console with structured content editing, validation, backups, restore, runtime timelines, memory maintenance, and diagnostic export.
- Added bounded memory deduplication and compression, optional onboarding, accessibility settings, IME-safe input, and configurable send keys.
- Added additive V8 save migration and repair while preserving unknown fields and existing private relationship content.

## v0.11.0

- Unified the playable frontend under Vue components and removed the legacy rendering chain.
- Split save records, producer tools, turn rules, consequences, NPC simulation, memory retrieval, and content validation into focused backend services.
- Added additive V1-V7 save repair, immutable migration backups, and migration reports.
- Added deterministic consequence propagation, offscreen NPC activity, optional local semantic memory, and deeper spellcard mastery.
- Added relationship pacing and boundary handling while preserving the existing private mature-content backend.
- Added AI retry, model fallback, prompt compression, developer-only runtime diagnostics, and state-safe prose rewrites.
- Added JSON Schema validation for locations, NPCs, schedules, events, incidents, and world information.
- Expanded automated Python, API, content, JavaScript, browser, and frozen-EXE verification.

The full dated Chinese log is maintained in `updatelog.md`.
