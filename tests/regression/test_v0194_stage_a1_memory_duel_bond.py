"""Unmocked regression tests for v0.19.4 Stage A1.

Covers:
1. All 5 offline subsystems (press, lantern, soundwalk, outings, kites)
   writing deterministic source_event_id npc_memories, awarding idempotent
   named keepsakes into inventory_state, natural recall via memory_retrieval,
   and untouched static KV cache prefix sections.
2. eligible_ally duel HUD/action contract and stale-ally/used-assist syncing
   in game_rules.py plus frontend .th-duel-hud markup/styles.
3. Duplicate >=88 relationship tier fix ("亲密" for 70-87, "挚友" for >=88),
   high-bond prompt framing + badge/note payoff, consent boundary safety, and
   legacy V8-V14 save backward compatibility.
"""

import copy
import json
from pathlib import Path
import unittest

from backend.services.character_view_service import character_state
from backend.services.context_budget_service import STATIC_PREFIX_SECTIONS, budget_context_sections
from backend.services.game_rules import preview_turn_ruling
from backend.services.turn_resolution_service import apply_turn_resolution
from backend.services.incident_service import ensure_incident_state, sync_incident_from_tasks
from backend.services.inventory_rules import has_free_slot, is_keepsake_item, used_slots
from backend.services.kites import meeting as kites_meeting
from backend.services.kites.stories import INVITES as KITE_INVITES
from backend.services.lantern import journey as lantern_journey
from backend.services.lantern import tale as lantern_tale
from backend.services.life_simulation_service import ensure_life_state
from backend.services.npc_memory_service import (
    archive_memories,
    get_npc_memory_text,
    record_npc_memories,
)
from backend.services.offline_memory_keepsakes import award_offline_keepsake, record_offline_memory
from backend.services.outings import journey as outings_journey
from backend.services.outings.stories import COMPANIONS as OUTING_COMPANIONS, WALKS as OUTING_WALKS
from backend.services.press import journey as press_journey
from backend.services.press.editions import ISSUES as PRESS_ISSUES
from backend.services.progression_service import ensure_inventory_state
from backend.services.relationship_dynamics_service import (
    get_bond_summary,
    relationship_context,
    relationship_dimensions,
    set_bond_archetype,
)
from backend.services.relationship_service import (
    TOP_BOND_STAGE,
    TOP_BOND_THRESHOLD,
    _stage_for_score,
    apply_relationship_delta,
    ensure_relationship_progress,
    high_bond_payoff,
    update_relationships,
)
from backend.services.save_migrations import LATEST_SAVE_VERSION, migrate_save_schema
from backend.services.soundwalk import game as soundwalk_game
from backend.services.soundwalk import journey as soundwalk_journey
from backend.services.soundwalk.score import FIELDS as SOUNDWALK_FIELDS, RULES as SOUNDWALK_RULES, VOICES as SOUNDWALK_VOICES


PROJECT_ROOT = Path(__file__).resolve().parents[2]


def _make_character(scene: str = "博丽神社", day: int = 1, hour: int = 10) -> dict:
    character = {
        "character_id": "stage_a1_test",
        "save_version": LATEST_SAVE_VERSION,
        "content_schema_version": 8,
        "state_revision": 0,
        "timeline_epoch": "epoch-a1",
        "profile": {
            "name": "旅人",
            "identity": "外来访客",
            "age": 20,
            "gender": "女",
            "appearance": "素净旅装",
            "background": "初访幻想乡",
        },
        "status": {"current_scene": scene, "is_dead": False},
        "time": {"current_day": day, "current_hour": hour, "total_hours": hour},
        "player_state": {
            "灵力": 80,
            "疲劳": 10,
            "受伤": 0,
            "结界共鸣": 45,
            "异变污染": 5,
            "弹幕熟练度": 35,
            "调查熟练度": 25,
            "交涉熟练度": 20,
        },
        "inventory_state": {"items": [], "capacity": 30, "currency": 120, "equipped": []},
        "spellcard_loadout": ["梦符「二重结界」", "恋符「极限火花」"],
        "spellcard_mastery": {},
        "relationships_map": {},
        "relationship_progress": {},
        "relationship_dimensions": {},
        "relationship_boundaries": {},
        "npc_memories": {},
        "npc_memory_archive": {},
        "conversation_history": [],
        "unlocked_locations": {
            loc: {"unlocked": True}
            for loc in (
                "博丽神社", "魔法之森", "人间之里", "雾之湖", "红魔馆",
                "红魔馆大图书馆", "白玉楼", "迷途竹林", "永远亭", "妖怪之山",
                "守矢神社", "命莲寺", "太阳花田", "地灵殿", "香霖堂", "旧地狱街道",
            )
        },
    }
    ensure_life_state(character)
    ensure_inventory_state(character)
    ensure_incident_state(character)
    return character


def _bfs_lantern_path(board: dict, want_letter: bool = False) -> list:
    """Find a valid simple orthogonal path (flat cell indices) on a lantern crossing board."""
    from backend.services.lantern.crossing import trace_crossing

    rows = board["rows"]
    height, width = len(rows), len(rows[0])
    grid = "".join(rows)
    start = grid.index("S")
    goal = grid.index("G")

    found = None

    def dfs(pos: int, path: list, visited: set):
        nonlocal found
        if found is not None:
            return
        if pos == goal:
            try:
                res = trace_crossing(board, path)
            except ValueError:
                return
            if res.finished and (not want_letter or res.letter):
                found = list(path)
            return
        r, c = divmod(pos, width)
        for dr, dc in ((-1, 0), (1, 0), (0, -1), (0, 1)):
            nr, nc = r + dr, c + dc
            if 0 <= nr < height and 0 <= nc < width:
                nxt = nr * width + nc
                if nxt in visited or grid[nxt] == "#":
                    continue
                path.append(nxt)
                try:
                    trace_crossing(board, path)
                except ValueError:
                    path.pop()
                    continue
                visited.add(nxt)
                dfs(nxt, path, visited)
                visited.remove(nxt)
                path.pop()
                if found is not None:
                    return

    dfs(start, [start], {start})
    if found is None:
        raise AssertionError("No valid lantern crossing path found")
    return found


class StageA1OfflineMemoryAndKeepsakesTests(unittest.TestCase):
    def test_source_event_id_dedup_across_hot_bucket_and_archive(self):
        character = _make_character()
        first = record_offline_memory(
            character,
            npc_name="博丽灵梦",
            source_event_id="offline:test:unique:1",
            summary="在博丽神社檐下共饮清茶，约定下次再叙旧。",
            subsystem="outings",
            tags=["同游手帖", "茶话"],
            importance=8,
        )
        second = record_offline_memory(
            character,
            npc_name="博丽灵梦",
            source_event_id="offline:test:unique:1",
            summary="在博丽神社檐下共饮清茶，约定下次再叙旧。",
            subsystem="outings",
            tags=["同游手帖", "茶话"],
            importance=8,
        )
        self.assertTrue(first)
        self.assertFalse(second)
        self.assertEqual(len(character["npc_memories"]["博丽灵梦"]), 1)

        # Move hot memory into archive and confirm source_event_id still deduplicates
        archived_items = list(character["npc_memories"]["博丽灵梦"])
        archive_memories(character, "博丽灵梦", archived_items)
        character["npc_memories"]["博丽灵梦"] = []
        third = record_npc_memories(
            character,
            [{
                "npc_name": "博丽灵梦",
                "summary": "在博丽神社檐下共饮清茶，约定下次再叙旧。",
                "source_event_id": "offline:test:unique:1",
                "source": "system_offline:outings",
            }],
            source="system_offline:outings",
        )
        self.assertFalse(third)
        self.assertEqual(len(character["npc_memories"]["博丽灵梦"]), 0)

    def test_press_interview_and_issue_persist_memory_and_keepsake_idempotently(self):
        character = _make_character(scene="博丽神社", day=1, hour=10)
        tasks = {"active_tasks": [], "completed_tasks": [], "removed_tasks": []}
        incident = sync_incident_from_tasks(character, tasks)
        tasks["active_tasks"].append({
            "id": incident["completion_task_id"],
            "name": incident["title"],
            "priority": 1,
        })
        key = incident["id"]
        issue = PRESS_ISSUES[key]
        lead = issue.leads[0]

        # Follow lead 0
        press_journey.settle(
            character, tasks=tasks, revision=0, epoch="epoch-a1", key=key, command="follow", pick=0,
        )
        character["state_revision"] += 1

        # Move to clue place and inspect
        character["status"]["current_scene"] = lead.place
        press_journey.settle(
            character, tasks=tasks, revision=character["state_revision"], epoch="epoch-a1", key=key, command="inspect",
        )
        character["state_revision"] += 1

        # Place witness at a scene where they are present
        from backend.services.world_economy_service import _scene_present_npc_names

        witness = lead.witness
        witness_scene = None
        for hour in range(24):
            character["time"]["current_hour"] = hour
            for candidate_scene in character["unlocked_locations"]:
                if witness in _scene_present_npc_names(character, candidate_scene):
                    witness_scene = candidate_scene
                    break
            if witness_scene:
                break
        self.assertIsNotNone(witness_scene, f"Expected scheduled scene for press witness {witness}")
        character["status"]["current_scene"] = witness_scene

        press_journey.settle(
            character, tasks=tasks, revision=character["state_revision"], epoch="epoch-a1", key=key, command="interview",
        )
        character["state_revision"] += 1

        # Check witness interview memory recorded
        witness_mems = character["npc_memories"].get(witness, [])
        self.assertTrue(
            any(m.get("source_event_id") == f"offline:press:interview:1:{key}:0" for m in witness_mems),
            f"Missing press interview memory for {witness}: {witness_mems}",
        )

        # Prove + Issue (publish edition)
        press_journey.settle(
            character, tasks=tasks, revision=character["state_revision"], epoch="epoch-a1",
            key=key, command="prove", order=list(lead.answer),
        )
        character["state_revision"] += 1
        press_journey.settle(
            character, tasks=tasks, revision=character["state_revision"], epoch="epoch-a1",
            key=key, command="issue", pick=0,
        )

        witness_mems = character["npc_memories"].get(witness, [])
        self.assertTrue(
            any(m.get("source_event_id") == f"offline:press:issue:1:{key}:0:0" for m in witness_mems),
            f"Missing press issue memory for {witness}: {witness_mems}",
        )
        keepsakes = [i for i in character["inventory_state"]["items"] if i.get("keepsake_id") == "keepsake:press:edition"]
        self.assertEqual(len(keepsakes), 1)
        self.assertEqual(keepsakes[0]["name"], "《明日勘误》铅字特刊")

        # Idempotent re-award must NOT duplicate
        self.assertFalse(award_offline_keepsake(
            character,
            keepsake_id="keepsake:press:edition",
            name="《明日勘误》铅字特刊",
            description="重复测试",
            subsystem="press",
        ))
        self.assertEqual(
            sum(1 for i in character["inventory_state"]["items"] if i.get("name") == "《明日勘误》铅字特刊"),
            1,
        )

    def test_lantern_crossing_ending_letter_and_keepsake_idempotency(self):
        character = _make_character(scene="博丽神社", day=1, hour=10)
        tasks = {"active_tasks": [], "completed_tasks": [], "removed_tasks": []}

        def step(choice, path=None):
            from backend.services.lantern import presentation as lantern_pres

            view = lantern_pres.view(character)
            res = lantern_journey.settle(
                character, tasks,
                revision=view["revision"],
                save_revision=view["save_revision"],
                current=view["current"],
                epoch=view["epoch"],
                choice=choice,
                path=path,
            )
            character["state_revision"] = res["save_revision"]
            return res

        # 1. Pick guide paper (博丽灵梦) -> search 2 clues -> witness -> vow -> crossing -> ending -> visit keepsake -> letter reply
        step("paper")
        traces = list(lantern_tale.TRACES["paper"].keys())
        step(traces[0])
        step(traces[1])
        step(traces[0])  # witness lead
        step("lamp")     # promise vow

        from backend.services.lantern import story as lantern_story

        board = lantern_story.chart(ensure_life_state(character)["lantern_trail"])
        crossing_path = _bfs_lantern_path(board, want_letter=True)
        step("cross", path=crossing_path)

        # Crossing memory recorded for guide
        reimu_mems = character["npc_memories"].get("博丽灵梦", [])
        self.assertTrue(any(str(m.get("source_event_id") or "").startswith("offline:lantern:crossing:paper:") for m in reimu_mems))

        # Ending choice + visit keepsake
        ending_key = "relay"
        step(ending_key)
        step("visit")

        expected_keepsake = lantern_tale.ENDINGS[ending_key].keepsake
        inv_items = character["inventory_state"]["items"]
        matched_keepsakes = [i for i in inv_items if i.get("name") == expected_keepsake]
        self.assertEqual(len(matched_keepsakes), 1)
        self.assertEqual(matched_keepsakes[0]["category"], "纪念信物")

        # Open a delivered letter and reply
        post_keys = list(ensure_life_state(character)["lantern_trail"]["post"].keys())
        self.assertTrue(post_keys)
        letter_key = post_keys[0]
        step(f"letter.{letter_key}")
        step("left")

        letter_reply_event = f"offline:lantern:return:{letter_key}:left"
        all_lantern_ids = {
            m.get("source_event_id")
            for bucket in character["npc_memories"].values()
            for m in bucket
            if isinstance(m, dict)
        }
        self.assertIn(letter_reply_event, all_lantern_ids)

        # Replay lantern trail with same guide & crossing: zero duplicate rows!
        count_before = sum(len(v) for v in character["npc_memories"].values())
        step("fold")
        step("again")
        step("paper")
        step(traces[0])
        step(traces[1])
        step(traces[0])
        step("lamp")
        board_replay = lantern_story.chart(ensure_life_state(character)["lantern_trail"])
        crossing_path_replay = _bfs_lantern_path(board_replay, want_letter=True)
        step("cross", path=crossing_path_replay)
        step(ending_key)
        step("visit")
        count_after = sum(len(v) for v in character["npc_memories"].values())
        self.assertEqual(count_before, count_after)
        self.assertEqual(sum(1 for i in character["inventory_state"]["items"] if i.get("name") == expected_keepsake), 1)

    def test_soundwalk_recording_meet_and_ensemble_memories_and_keepsakes(self):
        character = _make_character(scene="博丽神社", day=1, hour=10)
        from backend.services.world_economy_service import _scene_present_npc_names

        # Collect one voice per district (all 5 districts)
        selected_voices = [rule.voices[0] for rule in SOUNDWALK_RULES.values()]
        origin_scene = None
        for v_key in selected_voices:
            district = soundwalk_game.DISTRICT[v_key]
            source_scene = next(sc for sc, fld in SOUNDWALK_FIELDS.items() if fld.district == district)
            if origin_scene is None:
                origin_scene = source_scene
            character["status"]["current_scene"] = source_scene
            soundwalk_journey.settle(
                character,
                revision=character["state_revision"],
                epoch="epoch-a1",
                command="listen",
                voice=v_key,
                notes=soundwalk_game.answer(source_scene),
            )
            character["state_revision"] += 1

            dest_scene = SOUNDWALK_VOICES[v_key].destination
            character["status"]["current_scene"] = dest_scene
            soundwalk_journey.settle(
                character,
                revision=character["state_revision"],
                epoch="epoch-a1",
                command="collect",
                voice="",
                notes="",
            )
            character["state_revision"] += 1

        # Meet one voice's NPC at their scheduled scene
        meet_voice = selected_voices[0]
        meet_npc = SOUNDWALK_VOICES[meet_voice].name
        meet_scene = None
        for hour in range(24):
            character["time"]["current_hour"] = hour
            for sc in character["unlocked_locations"]:
                if meet_npc in _scene_present_npc_names(character, sc):
                    meet_scene = sc
                    break
            if meet_scene:
                break
        self.assertIsNotNone(meet_scene)
        character["status"]["current_scene"] = meet_scene
        soundwalk_journey.settle(
            character,
            revision=character["state_revision"],
            epoch="epoch-a1",
            command="meet",
            voice=meet_voice,
            notes="",
        )
        character["state_revision"] += 1
        rec_keepsakes = [i for i in character["inventory_state"]["items"] if i.get("keepsake_id") == "keepsake:soundwalk:recording"]
        self.assertEqual(len(rec_keepsakes), 1)
        self.assertTrue(any(
            m.get("source_event_id") == f"offline:soundwalk:meet:{meet_voice}"
            for m in character["npc_memories"].get(meet_npc, [])
        ))

        # Return to origin_scene and perform the 5-district ensemble
        character["status"]["current_scene"] = origin_scene
        soundwalk_journey.settle(
            character,
            revision=character["state_revision"],
            epoch="epoch-a1",
            command="perform",
            voice="",
            notes="",
        )
        ens_keepsakes = [i for i in character["inventory_state"]["items"] if i.get("keepsake_id") == "keepsake:soundwalk:ensemble"]
        self.assertEqual(len(ens_keepsakes), 1)
        for v_key in selected_voices:
            npc = SOUNDWALK_VOICES[v_key].name
            self.assertTrue(
                any(str(m.get("source_event_id") or "").startswith("offline:soundwalk:perform:") for m in character["npc_memories"].get(npc, [])),
                f"Expected ensemble memory for {npc}",
            )

    def test_outings_walk_and_afterword_memories_and_keepsakes(self):
        character = _make_character(scene="博丽神社", day=1, hour=10)
        from backend.services.world_economy_service import _scene_present_npc_names

        walk_key = next(iter(OUTING_WALKS.keys()))
        walk = OUTING_WALKS[walk_key]
        companion = OUTING_COMPANIONS[walk.person].name

        # Find companion's scene where scene != walk.scene so direct answer is valid
        start_scene = None
        for hour in range(24):
            character["time"]["current_hour"] = hour
            for sc in character["unlocked_locations"]:
                if sc != walk.scene and companion in _scene_present_npc_names(character, sc):
                    start_scene = sc
                    break
            if start_scene:
                break
        self.assertIsNotNone(start_scene)
        character["status"]["current_scene"] = start_scene

        outings_journey.settle(
            character,
            revision=character["state_revision"],
            epoch="epoch-a1",
            command="invite",
            key=walk_key,
            answer=None,
            ink="",
        )
        character["state_revision"] += 1

        # Arrive at destination (companion follows!) and answer
        character["status"]["current_scene"] = walk.scene
        outings_journey.settle(
            character,
            revision=character["state_revision"],
            epoch="epoch-a1",
            command="answer",
            key=walk_key,
            answer=0,
            ink="",
        )
        character["state_revision"] += 1
        self.assertTrue(any(
            m.get("source_event_id") == f"offline:outings:answer:{walk_key}"
            for m in character["npc_memories"].get(companion, [])
        ))
        self.assertEqual(
            sum(1 for i in character["inventory_state"]["items"] if i.get("keepsake_id") == "keepsake:outings:walk"),
            1,
        )

        # Meet the afterword guest
        guest_name = walk.options[0].guest
        guest_scene = None
        for hour in range(24):
            character["time"]["current_hour"] = hour
            for sc in character["unlocked_locations"]:
                if guest_name in _scene_present_npc_names(character, sc):
                    guest_scene = sc
                    break
            if guest_scene:
                break
        self.assertIsNotNone(guest_scene)
        character["status"]["current_scene"] = guest_scene
        outings_journey.settle(
            character,
            revision=character["state_revision"],
            epoch="epoch-a1",
            command="meet",
            key=walk_key,
            answer=None,
            ink="",
        )
        self.assertTrue(any(
            m.get("source_event_id") == f"offline:outings:meet:{walk_key}"
            for m in character["npc_memories"].get(guest_name, [])
        ))
        self.assertEqual(
            sum(1 for i in character["inventory_state"]["items"] if i.get("keepsake_id") == "keepsake:outings:afterword"),
            1,
        )

    def test_kites_duel_truce_and_deliver_memories_and_keepsakes_idempotent(self):
        character = _make_character(scene="博丽神社", day=1, hour=10)
        tasks = {"active_tasks": [], "completed_tasks": [], "removed_tasks": []}
        from backend.services.world_economy_service import _scene_present_npc_names

        actor = "博丽灵梦"
        self.assertIn(actor, KITE_INVITES)
        self.assertIn(actor, _scene_present_npc_names(character, "博丽神社"))

        def play_three_phase(ending_move: str):
            for move in ("read_pattern", "graze", ending_move):
                kites_meeting.settle(
                    character,
                    tasks=tasks,
                    revision=character["state_revision"],
                    epoch="epoch-a1",
                    actor=actor,
                    move=move,
                )
                character["state_revision"] += 1
                # Keep player healthy/rested for consecutive bouts
                character["player_state"]["受伤"] = 0
                character["player_state"]["疲劳"] = 5
                character["player_state"]["灵力"] = 80

        # 1. Duel finish
        play_three_phase("final")
        duel_mems = [
            m for m in character["npc_memories"].get(actor, [])
            if m.get("source_event_id") == f"offline:kites:finish:{actor}:duel"
        ]
        self.assertEqual(len(duel_mems), 1)
        self.assertEqual(
            sum(1 for i in character["inventory_state"]["items"] if i.get("keepsake_id") == "keepsake:kites:duel"),
            1,
        )

        # Replay another duel finish with the same actor -> still exactly 1 source_event_id memory & 1 keepsake!
        play_three_phase("final")
        duel_mems_after = [
            m for m in character["npc_memories"].get(actor, [])
            if m.get("source_event_id") == f"offline:kites:finish:{actor}:duel"
        ]
        self.assertEqual(len(duel_mems_after), 1)
        self.assertEqual(
            sum(1 for i in character["inventory_state"]["items"] if i.get("keepsake_id") == "keepsake:kites:duel"),
            1,
        )

        # 2. Truce finish
        play_three_phase("peace")
        peace_mems = [
            m for m in character["npc_memories"].get(actor, [])
            if m.get("source_event_id") == f"offline:kites:finish:{actor}:peace"
        ]
        self.assertEqual(len(peace_mems), 1)
        self.assertEqual(
            sum(1 for i in character["inventory_state"]["items"] if i.get("keepsake_id") == "keepsake:kites:peace"),
            1,
        )

        # 3. Deliver spool to guest
        duel_guest = KITE_INVITES[actor].duel.guest
        guest_scene = None
        for hour in range(24):
            character["time"]["current_hour"] = hour
            for sc in character["unlocked_locations"]:
                if duel_guest in _scene_present_npc_names(character, sc):
                    guest_scene = sc
                    break
            if guest_scene:
                break
        self.assertIsNotNone(guest_scene)
        character["status"]["current_scene"] = guest_scene
        thread_key = f"{actor}:duel"
        kites_meeting.settle(
            character,
            tasks=tasks,
            revision=character["state_revision"],
            epoch="epoch-a1",
            actor=duel_guest,
            move="deliver",
            thread=thread_key,
        )
        self.assertTrue(any(
            m.get("source_event_id") == f"offline:kites:deliver:{thread_key}"
            for m in character["npc_memories"].get(duel_guest, [])
        ))
        self.assertEqual(
            sum(1 for i in character["inventory_state"]["items"] if i.get("keepsake_id") == "keepsake:kites:deliver"),
            1,
        )

    def test_memory_retrieval_recalls_offline_memories_and_keeps_static_prefix_untouched(self):
        character = _make_character()
        baseline_sections = {
            "world_setting": "幻想乡固定世界观前缀，永不随离线记忆改动。",
            "npc_memories": "",
            "offline_context": "",
        }
        before_alloc, before_diag = budget_context_sections(baseline_sections, total_chars=4000)

        samples = [
            ("博丽灵梦", "press", "offline:press:issue:1:red_mist:0:0", "《明日勘误》正式刊印「红雾异变」：与博丽灵梦核实线索。", ["明日勘误", "特刊"]),
            ("博丽灵梦", "lantern", "offline:lantern:crossing:reimu:letter", "《借一盏明天》雾湖渡口：与博丽灵梦提纸灯渡过雾湖捞起旧约。", ["借一盏明天", "渡口"]),
            ("博丽灵梦", "soundwalk", "offline:soundwalk:meet:petal", "《窗外有多远》采音回声：向博丽灵梦放出录下的回声并聊起乐句。", ["窗外有多远", "采音"]),
            ("博丽灵梦", "outings", "offline:outings:answer:coin", "《同游手帖》：与博丽灵梦完成散步并夹入手绘明信片。", ["同游手帖", "同游"]),
            ("博丽灵梦", "kites", "offline:kites:finish:博丽灵梦:peace", "《纸鸢会》：与博丽灵梦在半空停云谈和并互换纸鸢线轴。", ["纸鸢会", "谈和"]),
        ]
        for npc, sub, eid, summary, tags in samples:
            self.assertTrue(record_offline_memory(
                character, npc_name=npc, source_event_id=eid, summary=summary, subsystem=sub, tags=tags, importance=8,
            ))

        recalled_text = get_npc_memory_text(
            character,
            npc_name="博丽灵梦",
            query="聊聊明日勘误、雾湖渡口的纸灯、采音回声、同游手帖和纸鸢会谈和",
            limit=6,
        )
        self.assertIn("明日勘误", recalled_text)
        self.assertIn("纸鸢会", recalled_text)
        self.assertGreaterEqual(len(character.get("_last_memory_retrieval") or []), 3)

        # Static KV prefix must remain byte-identical even after offline memories grow
        self.assertIn("world_setting", STATIC_PREFIX_SECTIONS)
        after_alloc, after_diag = budget_context_sections(
            {
                "world_setting": baseline_sections["world_setting"],
                "npc_memories": recalled_text,
                "offline_context": "明日勘误：已刊印1期；纸鸢会：已传1线",
            },
            total_chars=4000,
        )
        self.assertTrue(before_diag["static_prefix_pinned"])
        self.assertTrue(after_diag["static_prefix_pinned"])
        self.assertEqual(before_alloc["world_setting"], after_alloc["world_setting"])

    def test_commemorative_keepsakes_exempt_from_30_slot_capacity(self):
        character = _make_character()
        items = character["inventory_state"]["items"]
        for idx in range(29):
            items.append({"name": f"常规道具{idx}", "quantity": 1, "category": "道具"})

        keepsake_specs = [
            ("keepsake:press:edition", "《明日勘误》铅字特刊", "press"),
            ("keepsake:lantern:relay", "接力纸灯", "lantern"),
            ("keepsake:lantern:bell", "雾湖小铃", "lantern"),
            ("keepsake:lantern:ink", "渡口墨笺", "lantern"),
            ("keepsake:soundwalk:recording", "采音留声片", "soundwalk"),
            ("keepsake:soundwalk:ensemble", "五区合奏谱", "soundwalk"),
            ("keepsake:outings:walk", "同游明信片", "outings"),
            ("keepsake:outings:afterword", "后记书签", "outings"),
            ("keepsake:kites:duel", "纸鸢胜绩线轴", "kites"),
            ("keepsake:kites:peace", "停云谈和线轴", "kites"),
            ("keepsake:kites:deliver", "传线回执风筝", "kites"),
        ]
        for kid, name, sub in keepsake_specs:
            self.assertTrue(award_offline_keepsake(
                character, keepsake_id=kid, name=name, description="纪念信物", subsystem=sub,
            ))

        self.assertEqual(len(items), 40)
        self.assertTrue(is_keepsake_item({"category": "纪念信物", "name": "旧信物"}))
        self.assertTrue(is_keepsake_item({"keepsake_id": "keepsake:test", "name": "新信物"}))
        self.assertFalse(is_keepsake_item({"category": "道具", "name": "常规道具0"}))
        self.assertEqual(used_slots(character["inventory_state"]), 29)
        self.assertTrue(has_free_slot(character))

        # Adding a 30th regular item fills regular capacity; keepsakes still don't overflow it
        items.append({"name": "常规道具29", "quantity": 1, "category": "道具"})
        self.assertEqual(used_slots(character["inventory_state"]), 30)
        self.assertFalse(has_free_slot(character))
        self.assertTrue(has_free_slot(character, released=1))


class StageA1DuelAllyHudTests(unittest.TestCase):
    def test_eligible_ally_serialization_stale_clearing_and_assist_resolution(self):
        character = _make_character(scene="博丽神社", day=1, hour=10)
        tasks = {"active_tasks": [], "completed_tasks": [], "removed_tasks": []}
        # Make Marisa a faction_ally (bond_tier >= 1) so she is eligible for ally_assist
        character["relationship_progress"]["雾雨魔理沙"] = {"score": 65, "stage": "信赖"}
        set_bond_archetype(character, "雾雨魔理沙", "faction_ally")
        scene_npcs = [{"name": "博丽灵梦"}, {"name": "雾雨魔理沙"}]

        # Phase 1: declare/read_pattern against Reimu while Marisa is present -> eligible_ally == Marisa
        ruling_p1 = preview_turn_ruling(character, "识破弹道，观察博丽灵梦弹幕间隙", scene_npcs, "博丽灵梦")
        self.assertTrue(ruling_p1["is_battle"])
        self.assertEqual(ruling_p1["eligible_ally"], "雾雨魔理沙")
        res_p1 = {"time_cost": 0.25, "description": "识破弹道", "spellcard_result": {}}
        apply_turn_resolution(character, res_p1, "识破弹道", "博丽神社", tasks, scene_npcs, "博丽灵梦", rule_preview=ruling_p1)
        self.assertEqual(character["active_duel"]["eligible_ally"], "雾雨魔理沙")
        self.assertFalse(character["active_duel"]["ally_assist_used"])
        self.assertEqual(res_p1["spellcard_result"]["eligible_ally"], "雾雨魔理沙")

        # Verify stale ally clears if Marisa leaves scene before assist is used
        char_leave = copy.deepcopy(character)
        ruling_leave = preview_turn_ruling(char_leave, "擦弹逼近博丽灵梦", [{"name": "博丽灵梦"}], "博丽灵梦")
        self.assertIsNone(ruling_leave["eligible_ally"])
        res_leave = {"time_cost": 0.25, "description": "擦弹", "spellcard_result": {}}
        apply_turn_resolution(char_leave, res_leave, "擦弹逼近", "博丽神社", tasks, [{"name": "博丽灵梦"}], "博丽灵梦", rule_preview=ruling_leave)
        self.assertIsNone(char_leave["active_duel"]["eligible_ally"])

        # Phase 2: invoke ally_assist while Marisa is present -> ally_assist_used True, eligible_ally None, adaptation_reset True
        ruling_p2 = preview_turn_ruling(
            character,
            "呼唤在场的雾雨魔理沙施展盟友援护，协同打乱博丽灵梦的适应节奏",
            scene_npcs,
            "博丽灵梦",
        )
        self.assertEqual(ruling_p2["tactic"], "ally_assist")
        self.assertEqual(ruling_p2["assist_ally"], "雾雨魔理沙")
        self.assertIsNone(ruling_p2["eligible_ally"])
        res_p2 = {"time_cost": 0.25, "description": "盟友援护", "spellcard_result": {}}
        apply_turn_resolution(character, res_p2, "请求盟友援护", "博丽神社", tasks, scene_npcs, "博丽灵梦", rule_preview=ruling_p2)
        self.assertTrue(character["active_duel"]["ally_assist_used"])
        self.assertEqual(character["active_duel"]["assist_ally"], "雾雨魔理沙")
        self.assertIsNone(character["active_duel"]["eligible_ally"])
        self.assertTrue(character["active_duel"]["adaptation_reset"])

    def test_duel_hud_frontend_contract(self):
        game_screen = (PROJECT_ROOT / "js" / "vue" / "game-screen.js").read_text(encoding="utf-8")
        css_text = (PROJECT_ROOT / "css" / "vue-game.css").read_text(encoding="utf-8")
        self.assertIn("th-duel-ally-badge", game_screen)
        self.assertIn("th-duel-assist", game_screen)
        self.assertIn("triggerAllyAssist", game_screen)
        self.assertIn(":disabled=\"duelAssistBusy || gameUi.inputDisabled\"", game_screen)
        self.assertIn(".th-duel-assist", css_text)
        self.assertIn(".th-duel-ally-badge", css_text)


class StageA1TopRelationshipStageTests(unittest.TestCase):
    def test_stage_thresholds_distinct_at_70_87_and_88_plus(self):
        self.assertEqual(_stage_for_score(69), "信赖")
        self.assertEqual(_stage_for_score(70), "亲密")
        self.assertEqual(_stage_for_score(87), "亲密")
        self.assertEqual(_stage_for_score(87.9), "亲密")
        self.assertEqual(_stage_for_score(TOP_BOND_THRESHOLD), TOP_BOND_STAGE)
        self.assertEqual(_stage_for_score(100), TOP_BOND_STAGE)
        self.assertNotEqual(_stage_for_score(87), _stage_for_score(88))

    def test_high_bond_payoff_and_prompt_framing_respects_romance_boundary(self):
        character = _make_character()
        # 70-87: 亲密, no top-tier payoff
        character["relationship_progress"]["十六夜咲夜"] = {"score": 80, "stage": "亲密"}
        apply_relationship_delta(character, "十六夜咲夜", 5, "共同品茶")
        self.assertEqual(character["relationship_progress"]["十六夜咲夜"]["stage"], "亲密")
        self.assertFalse(high_bond_payoff("亲密", 85)["unlocked"])

        # Crossing >= 88: 挚友 + high-bond payoff, still unconfirmed romance!
        apply_relationship_delta(character, "十六夜咲夜", 6, "危急协战")
        prog = character["relationship_progress"]["十六夜咲夜"]
        self.assertEqual(prog["stage"], "挚友")
        self.assertTrue(prog["high_bond_unlocked"])
        self.assertEqual(prog["high_bond_badge"], "莫逆之交")
        self.assertEqual(relationship_dimensions(character, "十六夜咲夜")["status"], "unconfirmed")

        # Prompt framing differentiates >=88 vs <88
        character["relationship_progress"]["帕秋莉"] = {"score": 78, "stage": "亲密"}
        ctx = relationship_context(character, ["十六夜咲夜", "帕秋莉"])
        self.assertIn("【最高羁绊·挚友（莫逆之交）】十六夜咲夜", ctx)
        self.assertNotIn("【最高羁绊·亲密】帕秋莉", ctx)
        self.assertNotIn("【最高羁绊·挚友（莫逆之交）】帕秋莉", ctx)

        # Confirmed lover/partner remains preserved
        character["relationship_dimensions"]["博丽灵梦"] = {"status": "lover", "familiarity": 95}
        character["relationship_progress"]["博丽灵梦"] = {"score": 95, "stage": "恋人"}
        update_relationships(character, "博丽灵梦:热恋(共赏晚霞)", 18, interaction_text="我也喜欢你")
        self.assertEqual(character["relationship_progress"]["博丽灵梦"]["stage"], "恋人")

    def test_legacy_v8_to_v14_saves_seamlessly_resolve_top_tier_and_keep_schema_versions(self):
        version_data = json.loads((PROJECT_ROOT / "version.json").read_text(encoding="utf-8"))
        self.assertEqual(version_data["version"], "0.19.3")
        self.assertEqual(version_data["save_schema"], 14)
        self.assertEqual(version_data["content_schema"], 8)
        self.assertEqual(LATEST_SAVE_VERSION, 14)

        for legacy_ver in (8, 9, 10, 11, 12, 13, 14):
            save = {
                "character_id": f"legacy_v{legacy_ver}",
                "save_version": legacy_ver,
                "profile": {"name": "旧旅人", "identity": "外来访客"},
                "status": {"current_scene": "博丽神社", "is_dead": False},
                "time": {"current_day": 3, "current_hour": 14},
                "relationships_map": {"博丽灵梦": "亲密(共同退治异变)", "雾雨魔理沙": "亲密(借阅魔导书)"},
                "relationship_progress": {
                    "博丽灵梦": {"score": 92, "stage": "亲密", "attitude": "亲密(共同退治异变)"},
                    "雾雨魔理沙": {"score": 78, "stage": "亲密", "attitude": "亲密(借阅魔导书)"},
                },
            }
            migrate_save_schema(save)
            migrated = save
            self.assertEqual(migrated["save_version"], 14)

            # Read-only character_state on un-normalized save also upgrades both maps consistently
            readonly_view = character_state(copy.deepcopy(migrated))
            self.assertEqual(readonly_view["relationship_progress"]["博丽灵梦"]["stage"], "挚友")
            self.assertEqual(readonly_view["relationship_progress"]["博丽灵梦"]["attitude"], "挚友(共同退治异变)")
            self.assertEqual(readonly_view["relationships_map"]["博丽灵梦"], "挚友(共同退治异变)")
            self.assertEqual(readonly_view["relationships_map"]["雾雨魔理沙"], "亲密(借阅魔导书)")

            ensure_relationship_progress(migrated)
            self.assertEqual(migrated["relationship_progress"]["博丽灵梦"]["stage"], "挚友")
            self.assertEqual(migrated["relationship_progress"]["博丽灵梦"]["attitude"], "挚友(共同退治异变)")
            self.assertEqual(migrated["relationships_map"]["博丽灵梦"], "挚友(共同退治异变)")
            self.assertTrue(migrated["relationship_progress"]["博丽灵梦"]["high_bond_unlocked"])
            self.assertEqual(migrated["relationship_progress"]["雾雨魔理沙"]["stage"], "亲密")
            self.assertEqual(migrated["relationship_progress"]["雾雨魔理沙"]["attitude"], "亲密(借阅魔导书)")
            self.assertEqual(migrated["relationships_map"]["雾雨魔理沙"], "亲密(借阅魔导书)")

            # Read-only character_state & bond summary also resolve seamlessly
            view = character_state(migrated)
            self.assertEqual(view["relationship_progress"]["博丽灵梦"]["stage"], "挚友")
            bond = get_bond_summary(migrated, "博丽灵梦")
            self.assertEqual(bond["stage"], "挚友")
            self.assertTrue(bond["high_bond_unlocked"])
            self.assertEqual(bond["high_bond_badge"], "莫逆之交")

    def test_legacy_upgrade_preserves_confirmed_romance_and_parenthetical_reasons(self):
        character = _make_character()
        character["relationships_map"] = {
            "博丽灵梦": "亲密（月夜檐下并肩）",
            "雾雨魔理沙": "亲密",
            "十六夜咲夜": "恋人(从挚友告白确认)",
            "帕秋莉": "伴侣(图书馆相伴)",
            "魂魄妖梦": "道侣(同修剑意)",
            "蕾米莉亚": "亲密(红魔馆夜宴)",
        }
        character["relationship_progress"] = {
            "博丽灵梦": {"score": 90, "stage": "亲密", "attitude": "亲密（月夜檐下并肩）"},
            "雾雨魔理沙": {"score": 88, "stage": "", "attitude": "亲密"},
            "十六夜咲夜": {"score": 94, "stage": "恋人", "attitude": "恋人(从挚友告白确认)"},
            "帕秋莉": {"score": 96, "stage": "伴侣", "attitude": "伴侣(图书馆相伴)"},
            "魂魄妖梦": {"score": 93, "stage": "道侣", "attitude": "道侣(同修剑意)"},
            "蕾米莉亚": {"score": 87, "stage": "亲密", "attitude": "亲密(红魔馆夜宴)"},
        }
        character["relationship_dimensions"] = {
            "十六夜咲夜": {"status": "lover", "familiarity": 94},
            "帕秋莉": {"status": "partner", "familiarity": 96},
        }
        ensure_relationship_progress(character)

        self.assertEqual(character["relationship_progress"]["博丽灵梦"]["stage"], "挚友")
        self.assertEqual(character["relationship_progress"]["博丽灵梦"]["attitude"], "挚友（月夜檐下并肩）")
        self.assertEqual(character["relationships_map"]["博丽灵梦"], "挚友（月夜檐下并肩）")

        self.assertEqual(character["relationship_progress"]["雾雨魔理沙"]["stage"], "挚友")
        self.assertEqual(character["relationship_progress"]["雾雨魔理沙"]["attitude"], "挚友")
        self.assertEqual(character["relationships_map"]["雾雨魔理沙"], "挚友")

        # Confirmed romance and 70-87 remain untouched
        self.assertEqual(character["relationship_progress"]["十六夜咲夜"]["stage"], "恋人")
        self.assertEqual(character["relationships_map"]["十六夜咲夜"], "恋人(从挚友告白确认)")
        self.assertEqual(character["relationship_progress"]["帕秋莉"]["stage"], "伴侣")
        self.assertEqual(character["relationships_map"]["帕秋莉"], "伴侣(图书馆相伴)")
        self.assertEqual(character["relationship_progress"]["魂魄妖梦"]["stage"], "道侣")
        self.assertEqual(character["relationships_map"]["魂魄妖梦"], "道侣(同修剑意)")
        self.assertEqual(character["relationship_progress"]["蕾米莉亚"]["stage"], "亲密")
        self.assertEqual(character["relationships_map"]["蕾米莉亚"], "亲密(红魔馆夜宴)")

    def test_audit_fixes_frontend_sync_ring_tone_keepsake_ui_and_dark_contrast(self):
        # Defect #1: live relationshipProgress passed at chat, dialogue, dialog-actions, and records.py
        chat_js = (PROJECT_ROOT / "js" / "ghost" / "modules" / "chat.js").read_text(encoding="utf-8")
        dialogue_js = (PROJECT_ROOT / "js" / "ghost" / "modules" / "dialogue.js").read_text(encoding="utf-8")
        dialog_actions_js = (PROJECT_ROOT / "js" / "vue" / "dialog-actions.js").read_text(encoding="utf-8")
        records_py = (PROJECT_ROOT / "backend" / "routes" / "records.py").read_text(encoding="utf-8")
        self.assertIn("state.updateRelationships(relationshipData.relationships || {}, relationshipData.progress || null)", chat_js)
        self.assertIn("state.updateRelationships(relationshipData.relationships || {}, relationshipData.progress || null)", dialogue_js)
        self.assertIn("state.updateRelationships(relationships, result.progress || null)", dialog_actions_js)
        self.assertIn('"relationship_progress": ensure_relationship_progress(character)', records_py)

        # Defect #2: confirmed romance stages checked BEFORE free-text 挚友/莫逆 in relationshipRingTone
        game_screen_js = (PROJECT_ROOT / "js" / "vue" / "game-screen.js").read_text(encoding="utf-8")
        ring_start = game_screen_js.index("function relationshipRingTone")
        ring_end = game_screen_js.index("function resolveSpeakerAvatar", ring_start)
        ring_fn = game_screen_js[ring_start:ring_end]
        romance_idx = ring_fn.index("stage === '恋人' || stage === '伴侣' || stage === '道侣'")
        apex_idx = ring_fn.index("return 'is-bond-apex'")
        self.assertLess(romance_idx, apex_idx)

        # Defect #3: UI inventory counter excludes commemorative keepsakes
        game_dialogs_js = (PROJECT_ROOT / "js" / "vue" / "game-dialogs.js").read_text(encoding="utf-8")
        self.assertIn("regularInventoryUsed", game_dialogs_js)
        self.assertIn("keepsakeCount", game_dialogs_js)
        self.assertIn("不占格", game_dialogs_js)

        # Defect #5: night-mode WCAG AA contrast overrides for both badges
        css_text = (PROJECT_ROOT / "css" / "vue-game.css").read_text(encoding="utf-8")
        self.assertIn('[data-theme="dark"] .th-duel-tags .th-duel-ally-badge.is-ally', css_text)
        self.assertIn('[data-theme="dark"] .th-high-bond-badge', css_text)
        self.assertIn("body:not(.light-theme) .th-duel-tags .th-duel-ally-badge.is-ally", css_text)
        self.assertIn("body:not(.light-theme) .th-high-bond-badge", css_text)


if __name__ == "__main__":
    unittest.main()
