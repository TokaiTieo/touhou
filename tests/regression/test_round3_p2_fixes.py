"""Regression tests for Round 3 P2 optimizations (E-P2-1..2, G-P2-1..2)."""

import json
import re
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

from fastapi.testclient import TestClient

from backend.api import app
from backend.services import codex_service
from backend.services.campaign_service import enter_peace_mode, finalize_incident_history
from backend.services.character_fields_service import ensure_character_fields
from backend.services.character_view_service import character_state
from backend.services.content_validation_service import (
    validate_editable_content,
    validate_world_content,
)
from backend.services.context_budget_service import budget_context_sections
from backend.services.history_context_service import (
    format_history_for_ai,
    select_recent_history,
)
from backend.services.incident_service import load_incident_definitions, sync_incident_from_tasks
from backend.services.memory_retrieval import rank_memories
from backend.services.narrative_evaluation_service import (
    run_multi_turn_evaluation,
    run_narrative_evaluation,
)
from backend.services.npc_agency_service import (
    format_npc_agency_context,
    record_player_interaction,
)
from backend.services.npc_memory_service import (
    build_auto_memory_updates,
    compress_npc_memory_bucket,
    get_npc_memory_text,
    record_npc_memories,
)
from backend.services.story_summary_service import (
    add_promise_entry,
    format_story_summary_for_ai,
    rebuild_story_summary,
)
from backend.utils.runtime_diagnostics import (
    get_diagnostics_snapshot,
    record_suppressed_error,
    reset_diagnostics,
)
from backend.world_manager import _load_characters_from_dir

REPO_ROOT = Path(__file__).resolve().parents[2]
WORLDS_DIR = REPO_ROOT / "worlds" / "world_touhou"


class TestRound3P2Engineering(unittest.TestCase):
    """Covers E-P2-1 (modal a11y, CSP, HelperDialog, audio, HUD sync, dead DOM) and E-P2-2 (eval, cross-table, diagnostics)."""

    def test_ep21_modal_a11y_wiring_and_csp_safety(self):
        a11y_src = (REPO_ROOT / "js" / "vue" / "modal-a11y.js").read_text(encoding="utf-8")
        self.assertIn("export function useModalA11y", a11y_src)
        self.assertIn("export function useConditionalModalA11y", a11y_src)
        self.assertIn("event.key === 'Escape'", a11y_src)
        self.assertIn("event.key !== 'Tab'", a11y_src)
        self.assertIn("removeEventListener('keydown'", a11y_src)

        modal_files = [
            "js/vue/settings-dialog.js",
            "js/vue/producer-console.js",
            "js/vue/character-dialogs.js",
            "js/vue/character-selection.js",
            "js/vue/game-dialogs.js",
            "js/vue/game-screen.js",
        ]
        for rel in modal_files:
            text = (REPO_ROOT / rel).read_text(encoding="utf-8")
            self.assertIn("modal-a11y.js", text, f"{rel} should import modal-a11y.js")
            # CSP safety: zero inline <script> or inline HTML on*= event attributes
            self.assertNotIn("<script", text.lower(), f"CSP violation <script> in {rel}")
            self.assertIsNone(
                re.search(r"\son(?:click|change|input|keydown|submit|load|error)\s*=", text),
                f"CSP violation inline on*= handler in {rel}",
            )

    def test_ep21_compact_helper_dialog_and_dead_dom_cleanup(self):
        dialogs_src = (REPO_ROOT / "js" / "vue" / "game-dialogs.js").read_text(encoding="utf-8")
        self.assertNotIn("getAllLocations", dialogs_src)
        self.assertNotIn("getAllNPCs", dialogs_src)

        chat_src = (REPO_ROOT / "js" / "ghost" / "modules" / "chat.js").read_text(encoding="utf-8")
        self.assertNotIn("relationshipsBtn", chat_src)
        self.assertIn("pulseRelationshipsUi", chat_src)

        dialogue_src = (REPO_ROOT / "js" / "ghost" / "modules" / "dialogue.js").read_text(encoding="utf-8")
        self.assertIn("npcId: state.currentDialogueNPC.id || null", dialogue_src)
        self.assertIn("savedMessage.npc_id || assistantMsg.npcId", dialogue_src)

    def test_ep21_audio_unmute_resume_and_all_20_locations_mapped(self):
        audio_src = (REPO_ROOT / "js" / "ghost" / "ui" / "audio.js").read_text(encoding="utf-8")
        self.assertIn("lastBgmScene", audio_src)
        self.assertIn("syncSceneBgm(lastBgmScene, lastBgmIsDuel)", audio_src)
        # All 20 canonical base locations must appear in SCENE_BGM_MAP
        base_loc = json.loads((WORLDS_DIR / "locations" / "location_base.json").read_text(encoding="utf-8-sig"))
        canonical_names = [
            loc["name"]
            for loc in base_loc.get("locations", [])
            if isinstance(loc, dict) and loc.get("name")
        ]
        self.assertEqual(len(canonical_names), 20)
        for name in canonical_names:
            self.assertIn(f"'{name}':", audio_src, f"Missing SCENE_BGM_MAP entry for {name}")
        for added in ("月之都", "地狱", "后户之国", "畜生界", "虹龙洞集市"):
            self.assertIn(added, canonical_names)

    def test_ep21_initial_hud_weather_and_festival_sync(self):
        char = ensure_character_fields({
            "character_id": "char_hud_sync",
            "profile": {"name": "灵旅", "age": 20, "identity": "外来者"},
            "status": {"current_scene": "博丽神社"},
            "time": {"current_day": 28, "current_hour": 20},
        })
        view = character_state(char)
        self.assertIn("season_weather", view)
        self.assertIn("season", view["season_weather"])
        self.assertIn("weather", view["season_weather"])
        self.assertIn("active_festival", view)
        self.assertIsNotNone(view["active_festival"])

        char_route_src = (REPO_ROOT / "backend" / "routes" / "character.py").read_text(encoding="utf-8")
        self.assertIn('"season_weather": get_season_and_weather(character)', char_route_src)
        self.assertIn('"active_festival": active_festival_for_day(current_day)', char_route_src)

    def test_ep22_runtime_diagnostics_counters_and_endpoint(self):
        reset_diagnostics()
        record_suppressed_error("test.component_a", ValueError("boom_1"), context="ctx1")
        record_suppressed_error("test.component_a", RuntimeError("boom_2"), context="ctx2")
        snap = get_diagnostics_snapshot()
        self.assertEqual(snap["total_suppressed"], 2)
        self.assertEqual(snap["counts"]["test.component_a:ValueError"], 1)
        self.assertEqual(snap["counts"]["test.component_a:RuntimeError"], 1)
        self.assertEqual(snap["recent"][-1]["error_type"], "RuntimeError")

        from backend.security import SESSION_TOKEN, TOKEN_HEADER

        client = TestClient(app)
        resp = client.get("/api/ghost/diagnostics", headers={TOKEN_HEADER: SESSION_TOKEN})
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertIn("suppressed_errors", body)
        self.assertGreaterEqual(body["suppressed_errors"]["total_suppressed"], 2)
        reset_diagnostics()

    def test_ep22_cross_table_validator_and_in_memory_preview(self):
        report = validate_world_content(WORLDS_DIR, check_code_tables=True)
        self.assertTrue(report["valid"], f"Unexpected content validation errors: {report['errors']}")
        self.assertEqual(report["counts"]["locations"], 20)
        self.assertEqual(report["counts"]["region_group_locations"], 20)
        self.assertEqual(report["counts"]["bgm_mapped_locations"], 20)

        # In-memory editable preview catches broken schedule references without copytree
        bad_schedules = {
            "schedules": {
                "博丽灵梦": {"morning": "根本不存在的虚空神社"}
            }
        }
        preview = validate_editable_content(WORLDS_DIR, "npc_schedules.json", bad_schedules)
        self.assertFalse(preview["valid"])
        self.assertTrue(any("根本不存在的虚空神社" in err for err in preview["errors"]))

    def test_ep22_multi_turn_eval_harness_offline_and_single_turn_intact(self):
        single = run_narrative_evaluation()
        self.assertEqual(single["total"], 5)
        self.assertEqual(single["passed"], 5)
        self.assertEqual(single["failed"], 0)

        multi = run_multi_turn_evaluation(turns=6)
        self.assertEqual(multi["mode"], "multi_turn")
        self.assertEqual(multi["total"], 6)
        self.assertEqual(multi["passed"], 6)
        self.assertEqual(multi["failed"], 0)
        self.assertEqual(multi["metrics"]["prefix_cache_hit_rate"], 1.0)
        self.assertTrue(multi["metrics"]["mode_parity_passed"])
        self.assertTrue(multi["metrics"]["state_consistency_passed"])


class TestRound3P2Gameplay(unittest.TestCase):
    """Covers G-P2-1 (S1 dedup & protected emotional/promise slots) and G-P2-2 (save cards, 4-tab archive, codex endings, quick palette)."""

    def test_gp21_s1_story_summary_dedup_and_backward_compat(self):
        old_user = {"message_id": "m_old_1", "turn_id": "t_old", "role": "user", "speaker": "玩家", "content": "二十轮前谈过的博丽神社茶约"}
        recent_user = {"message_id": "m_new_1", "turn_id": "t_new", "role": "user", "speaker": "玩家", "content": "刚才讨论了雾之湖结界波纹"}
        recent_reply = {"message_id": "m_new_2", "turn_id": "t_new", "role": "assistant", "speaker": "旁白", "content": "灵梦查看了湖面灵气波纹并收好御札"}
        character = {
            "conversation_history": [old_user, recent_user, recent_reply],
            "open_events": [{"title": "人里茶肆见闻", "description": "记录在长期经历中的事件"}],
        }
        rebuild_story_summary(character, force=True)
        self.assertIn("刚才讨论了雾之湖结界波纹", character["story_summary"]["recent_arc"])

        recent_window = select_recent_history([recent_user, recent_reply])
        rendered = format_story_summary_for_ai(character, exclude_history=recent_window)
        self.assertIn("人里茶肆见闻", rendered)
        self.assertIn("二十轮前谈过的博丽神社茶约", rendered)
        self.assertNotIn("刚才讨论了雾之湖结界波纹", rendered)
        self.assertNotIn("灵梦查看了湖面灵气波纹并收好御札", rendered)

        short_character = {"conversation_history": [recent_user, recent_reply]}
        rebuild_story_summary(short_character, force=True)
        self.assertEqual(
            format_story_summary_for_ai(short_character, exclude_history=recent_window),
            "暂无长期剧情摘要",
        )
        # Backward compatible when exclude_history is omitted
        self.assertIn("刚才讨论了雾之湖结界波纹", format_story_summary_for_ai(short_character))

    def test_gp21_s1_npc_agency_dedup_and_window_expiry(self):
        character = {}
        action = "和博丽灵梦约定借神社御札直接说一声就行"
        record_player_interaction(
            character,
            npc_name="博丽灵梦",
            scene="博丽神社",
            action_text=action,
            outcome="灵梦点头同意。",
            turn_id="turn_agree",
        )
        recent_window = select_recent_history([
            {"message_id": "m1", "turn_id": "turn_agree", "role": "user", "speaker": "玩家", "content": action}
        ])
        deduped = format_npc_agency_context(character, ["博丽灵梦"], "博丽神社", exclude_history=recent_window)
        self.assertIn("当前目标", deduped)
        self.assertNotIn("借神社御札直接说一声就行", deduped)

        other_window = select_recent_history([
            {"message_id": "m99", "turn_id": "turn_later", "role": "user", "speaker": "玩家", "content": "一起聊聊香霖堂古物"}
        ])
        older = format_npc_agency_context(character, ["博丽灵梦"], "博丽神社", exclude_history=other_window)
        self.assertIn("借神社御札直接说一声就行", older)

    def test_gp21_s1_memory_retrieval_min_relevance_and_no_used_count_echo(self):
        items = [
            {"id": "m_color", "summary": "屋顶选深蓝灰色、墙面用浅灰蓝不用纯白，留下屋檐刷痕", "importance": 8, "used_count": 10},
            {"id": "m_book", "summary": "城邦游记里描写了石桥与露天集市", "importance": 4, "used_count": 0},
        ]
        selected = rank_memories(items, "坐下聊聊城邦游记里的桥和集市", limit=8, min_relevance=0.08)
        self.assertEqual([item["id"] for item in selected], ["m_book"])
        self.assertEqual(rank_memories(items, "排练小提琴开场抢拍问题", limit=8, min_relevance=0.08), [])
        self.assertEqual(len(rank_memories(items, "排练小提琴开场抢拍问题", limit=8)), 2)

        tie_items = [
            {"id": "low_use", "summary": "共同修复博丽大结界", "importance": 6, "used_count": 0},
            {"id": "high_use", "summary": "共同修复博丽大结界", "importance": 6, "used_count": 10},
        ]
        ranked_tie = rank_memories(tie_items, "修复结界", limit=2)
        self.assertEqual(ranked_tie[0]["id"], "low_use")

    def test_gp21_s1_npc_memory_excludes_mirrors_and_short_line_safe(self):
        character = {}
        recent_action = "我们约定借香霖堂工具直接说一声就行"
        auto_updates = build_auto_memory_updates(
            character, {}, recent_action, "香霖堂", "auto_environment", npc_name="雾雨魔理沙"
        )
        record_npc_memories(character, auto_updates, source="auto_environment", turn_id="turn_tool")
        record_npc_memories(
            character,
            [
                {"npc_name": "雾雨魔理沙", "summary": "早年一起在旧书店买过城邦游记", "source": "producer_console"},
                {"npc_name": "雾雨魔理沙", "summary": "上次屋顶配色用了深蓝灰", "source": "producer_console"},
            ],
            source="producer_console",
        )
        recent_window = select_recent_history([
            {"message_id": "m1", "turn_id": "turn_tool", "role": "user", "speaker": "玩家", "content": recent_action}
        ])
        book_text = get_npc_memory_text(
            character, "雾雨魔理沙", query="聊聊这本城邦游记", exclude_history=recent_window, min_relevance=0.08
        )
        self.assertIn("旧书店买过城邦游记", book_text)
        self.assertNotIn("深蓝灰", book_text)
        self.assertNotIn("借香霖堂工具", book_text)

        # Short recent line must not suppress longer older memory
        char2 = {}
        record_npc_memories(
            char2,
            [{"npc_name": "博丽灵梦", "summary": "灵梦点了点头，没有说话。随后把神社备用钥匙交给了你。", "source": "producer_console"}],
            source="producer_console",
        )
        short_window = select_recent_history([
            {"message_id": "m2", "turn_id": "t2", "role": "assistant", "speaker": "旁白", "content": "灵梦点了点头，没有说话。"}
        ])
        text = get_npc_memory_text(
            char2, "博丽灵梦", query="神社备用钥匙", exclude_history=short_window, min_relevance=0.08
        )
        self.assertIn("备用钥匙", text)

        history = [{"message_id": f"m{i}", "role": "user", "speaker": "玩家", "content": f"内容{i}"} for i in range(25)]
        recent = select_recent_history(history, max_count=20)
        self.assertEqual(len(recent), 20)
        self.assertEqual(format_history_for_ai(history, max_count=20), format_history_for_ai(recent, max_count=20))

    def test_gp21_protected_emotional_pivot_and_active_promise_slots(self):
        now_iso = datetime.now().isoformat()
        items = [
            {"id": "m_pivot", "summary": "博丽灵梦向你敞开心扉表达真挚信任与托付", "emotion": "亲近", "importance": 8, "created_at": now_iso},
            {"id": "m_trivial", "summary": "今天雾之湖边飘着几朵白云", "emotion": "中性", "importance": 3, "created_at": now_iso},
        ]
        # Even on an unrelated query, protected_emotional_slots=1 keeps the recent emotional pivot
        kept = rank_memories(items, "查询红魔馆图书馆魔法阵材料价格", limit=2, min_relevance=0.08, protected_emotional_slots=1)
        self.assertEqual([item["id"] for item in kept], ["m_pivot"])

        # Active promise + emotional pivot in get_npc_memory_text survive tight context budgeting
        char = ensure_character_fields({
            "character_id": "char_slot_protect",
            "profile": {"name": "旅人", "age": 20, "identity": "外来者"},
            "status": {"current_scene": "博丽神社"},
        })
        record_npc_memories(
            char,
            [
                {"npc_name": "博丽灵梦", "summary": "灵梦在雨夜与你深谈并确立彼此信赖", "emotion": "亲近", "importance": 9, "source": "auto_relationship"},
                *[
                    {"npc_name": "博丽灵梦", "summary": f"普通日常观察记录编号{i}：庭院落叶随风飘散", "emotion": "中性", "importance": 4, "source": "producer_console"}
                    for i in range(32)
                ],
            ],
            source="producer_console",
        )
        # Bucket compression keeps emotional pivot hot
        compress_npc_memory_bucket(char, "博丽灵梦", keep_recent=24, force=True)
        hot_summaries = [item["summary"] for item in char["npc_memories"]["博丽灵梦"]]
        self.assertTrue(any("深谈并确立彼此信赖" in s for s in hot_summaries))

        add_promise_entry(char, "异变平息后带人里新茶回博丽神社共饮", npc="博丽灵梦", pinned=True)
        mem_text = get_npc_memory_text(
            char,
            "博丽灵梦",
            limit=4,
            query="询问地灵殿温泉温度",
            exclude_history=[{"message_id": "m_x", "turn_id": "t_x", "role": "user", "content": "询问地灵殿温泉温度"}],
            min_relevance=0.08,
            present_npcs=["博丽灵梦"],
        )
        self.assertIn("[保护槽位", mem_text)
        self.assertIn("带人里新茶回博丽神社共饮", mem_text)

        # Tight context budgeting preserves [保护槽位...] lines ahead of ordinary noise lines
        padded = "\n".join([f"- 普通记忆噪音条目第{i}条：一段很长的占位描述用于触发预算截断" for i in range(25)] + [mem_text])
        allocated, _diag = budget_context_sections({"npc_memories": padded}, total_chars=420, limits={"npc_memories": 420})
        self.assertIn("带人里新茶回博丽神社共饮", allocated["npc_memories"])

        # Verify ghost.py wires S1 dedup and no pink-elephant prompt rules were added
        ghost_src = (REPO_ROOT / "backend" / "routes" / "ghost.py").read_text(encoding="utf-8")
        self.assertIn("PROMPT_MEMORY_MIN_RELEVANCE = 0.08", ghost_src)
        self.assertIn("exclude_history=recent_history", ghost_src)
        for pfile in (REPO_ROOT / "prompts").glob("*.txt"):
            ptext = pfile.read_text(encoding="utf-8-sig")
            self.assertNotIn("不要重复前 3 轮", ptext)

    def test_gp22_save_cards_real_progress_and_legacy_v8_fallback(self):
        with tempfile.TemporaryDirectory() as tmp:
            chars_dir = Path(tmp)
            # Modern V14 save on Chapter 4
            (chars_dir / "char_modern.json").write_text(
                json.dumps({
                    "character_id": "char_modern",
                    "world_id": "world_touhou",
                    "profile": {"name": "博丽新星", "identity": "巫女见习"},
                    "status": {"current_scene": "白玉楼", "is_dead": False},
                    "time": {"current_day": 12, "current_hour": 14},
                    "incident_state": {"sequence_index": 3, "title": "反季樱花异变", "status": "active", "hard_mode": True},
                    "campaign_state": {"cycle": 2, "hard_mode": True, "peace_mode": False},
                    "inventory_state": {"currency": 1250, "items": []},
                }, ensure_ascii=False),
                encoding="utf-8",
            )
            # Minimal legacy V8 save missing incident_state/campaign_state/inventory_state
            (chars_dir / "char_legacy_v8.json").write_text(
                json.dumps({
                    "character_id": "char_legacy_v8",
                    "world_id": "world_touhou",
                    "profile": {"name": "旧日旅人", "identity": "外来者"},
                    "status": {"current_scene": "博丽神社", "is_dead": False},
                    "resources": {"currency": 320},
                }, ensure_ascii=False),
                encoding="utf-8",
            )
            loaded = {item["character_id"]: item for item in _load_characters_from_dir(chars_dir)}
            modern = loaded["char_modern"]
            self.assertEqual(modern["chapter_index"], 4)
            self.assertEqual(modern["incident_title"], "反季樱花异变")
            self.assertEqual(modern["current_day"], 12)
            self.assertEqual(modern["cycle"], 2)
            self.assertEqual(modern["currency"], 1250.0)
            self.assertTrue(modern["hard_mode"])

            legacy = loaded["char_legacy_v8"]
            self.assertEqual(legacy["chapter_index"], 1)
            self.assertEqual(legacy["incident_title"], "结界裂隙异变")
            self.assertEqual(legacy["current_day"], 1)
            self.assertEqual(legacy["cycle"], 1)
            self.assertEqual(legacy["currency"], 320.0)

        sel_src = (REPO_ROOT / "js" / "vue" / "character-selection.js").read_text(encoding="utf-8")
        self.assertNotIn('<span class="world-info-note">第一章：结界裂隙异变</span>', sel_src)
        self.assertIn("character.incident_title", sel_src)
        self.assertIn("character.chapter_index", sel_src)

    def test_gp22_codex_endings_and_custom_npc_isolation(self):
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = Path(tmp)
            definitions = load_incident_definitions()
            final_def = definitions[-1]
            char = ensure_character_fields({
                "character_id": "char_codex_endings",
                "profile": {"name": "终章旅人", "age": 21, "identity": "外来者"},
                "status": {"current_scene": "博丽神社"},
                "custom_npcs": [{"id": "npc_custom_secret", "name": "秘密原创人物"}],
                "relationships_map": {"博丽灵梦": "挚友", "秘密原创人物": "亲密"},
                "relationship_dimensions": {
                    "博丽灵梦": {"bond_archetype": "confidant"},
                    "秘密原创人物": {"bond_archetype": "romance"},
                },
                "incident_history": [
                    {"id": "inc_1", "title": "第一章", "path": "negotiation", "path_title": "调停"},
                    {"id": "inc_2", "title": "第二章", "path": "negotiation", "path_title": "调停"},
                ],
                "incident_state": {
                    "id": final_def["id"],
                    "title": final_def["title"],
                    "sequence_index": len(definitions) - 1,
                    "completion_task_id": final_def["completion_task_id"],
                    "status": "active",
                    "hard_mode": True,
                    "final_chapter": True,
                },
                "campaign_state": {"cycle": 2, "hard_mode": True},
            })
            tasks = {"active_tasks": [], "completed_tasks": [{"id": final_def["completion_task_id"]}]}
            sync_incident_from_tasks(char, tasks, result={})
            self.assertEqual(char["incident_state"].get("ending_id"), "ending_hard_cycle")
            self.assertIn("ending_hard_cycle", char.get("unlocked_endings", []))

            enter_peace_mode(char)
            self.assertIn("ending_peaceful_days", char.get("unlocked_endings", []))

            finalize_incident_history(char, result={})
            codex_service.sync_character_to_codex(char, data_dir=data_dir)
            summary = codex_service.codex_summary(data_dir=data_dir)
            self.assertIn("ending_hard_cycle", summary["endings"])
            self.assertIn("ending_peaceful_days", summary["endings"])
            self.assertEqual(summary["stats"]["endings_count"], 2)
            self.assertGreaterEqual(summary["stats"]["total_endings"], 6)
            self.assertIn("ending_true_harmony", summary["ending_catalog"])
            # Strict custom NPC isolation
            self.assertNotIn("秘密原创人物", summary["met_npcs"])
            self.assertNotIn("秘密原创人物", summary["bond_milestones"])
            self.assertIn("博丽灵梦", summary["met_npcs"])

    def test_gp22_four_tab_archive_and_quick_action_palette_wiring(self):
        actions_src = (REPO_ROOT / "js" / "vue" / "dialog-actions.js").read_text(encoding="utf-8")
        self.assertIn("tabbedJournal: true", actions_src)
        for tab in ("'overview'", "'spellcards'", "'bonds'"):
            self.assertIn(f"tab: {tab}", actions_src)

        dialogs_src = (REPO_ROOT / "js" / "vue" / "game-dialogs.js").read_text(encoding="utf-8")
        self.assertIn('role="tablist"', dialogs_src)
        self.assertIn('role="tab"', dialogs_src)
        self.assertIn("概览与状态", dialogs_src)
        self.assertIn("行囊与装备", dialogs_src)
        self.assertIn("符卡与工坊", dialogs_src)
        self.assertIn("羁绊、约定与纪要", dialogs_src)

        screen_src = (REPO_ROOT / "js" / "vue" / "game-screen.js").read_text(encoding="utf-8")
        self.assertIn("quickPaletteOpen", screen_src)
        self.assertIn("快捷行动面板", screen_src)
        self.assertIn("结局陈列柜", screen_src)
        self.assertIn("sugKeyMap", screen_src)
        self.assertIn("!isEditable", screen_src)

        settings_src = (REPO_ROOT / "js" / "vue" / "settings-dialog.js").read_text(encoding="utf-8")
        self.assertIn("键盘快捷键速查", settings_src)


class TestRound3P2AuditFixes(unittest.TestCase):
    """Targeted regression coverage for all 6 Stage 3 audit defects and 2 fixed advisories."""

    def test_audit_defect1_lifo_modal_stack_and_has_open_modal_guard(self):
        a11y_src = (REPO_ROOT / "js" / "vue" / "modal-a11y.js").read_text(encoding="utf-8")
        self.assertIn("const modalStack = []", a11y_src)
        self.assertIn("export function hasOpenModal", a11y_src)
        self.assertIn("modalStack[modalStack.length - 1]", a11y_src)
        self.assertIn("event.stopImmediatePropagation()", a11y_src)

        screen_src = (REPO_ROOT / "js" / "vue" / "game-screen.js").read_text(encoding="utf-8")
        self.assertIn("import { hasOpenModal, useConditionalModalA11y } from './modal-a11y.js'", screen_src)
        self.assertIn("if (!gameUi.quickPaletteOpen && (appUi.modal || hasOpenModal())) return;", screen_src)
        self.assertIn("if (gameUi.quickPaletteOpen || appUi.modal || hasOpenModal()) return;", screen_src)

    def test_audit_defect2_audio_unmute_routes_through_sync_scene_bgm(self):
        audio_src = (REPO_ROOT / "js" / "ghost" / "ui" / "audio.js").read_text(encoding="utf-8")
        # syncSceneBgm resumes paused matching track when unmuted
        self.assertIn("if (audioState.currentTrack === url && bgmAudio)", audio_src)
        self.assertIn("if (bgmAudio.paused)", audio_src)
        # toggleMute prefers syncSceneBgm(lastBgmScene, lastBgmIsDuel) over stale bgmAudio.play()
        toggle_section = audio_src[audio_src.index("export function toggleMute"):]
        sync_pos = toggle_section.index("syncSceneBgm(lastBgmScene, lastBgmIsDuel)")
        fallback_pos = toggle_section.index("else if (bgmAudio)")
        self.assertLess(sync_pos, fallback_pos)

    def test_audit_defect3_high_relevance_emotional_pivot_survives_tight_tail_budget(self):
        now_iso = datetime.now().isoformat()
        char = ensure_character_fields({
            "character_id": "char_audit_d3",
            "profile": {"name": "旅人", "age": 20, "identity": "外来者"},
            "status": {"current_scene": "博丽神社"},
        })
        record_npc_memories(
            char,
            [
                {
                    "id": "mem_top_pivot",
                    "npc_name": "博丽灵梦",
                    "summary": "灵梦在结界石阶下与你推心置腹并确立深厚信任与托付",
                    "emotion": "亲近",
                    "importance": 10,
                    "source": "auto_relationship",
                    "created_at": now_iso,
                },
                *[
                    {
                        "id": f"mem_patrol_{i}",
                        "npc_name": "博丽灵梦",
                        "summary": f"博丽神社日常巡逻结界石阶记录第{i}号：风平浪静毫无异状",
                        "emotion": "中性",
                        "importance": 3,
                        "source": "producer_console",
                        "created_at": now_iso,
                    }
                    for i in range(6)
                ],
            ],
            source="producer_console",
        )
        # Query directly matches BOTH the high-relevance emotional pivot (line 0) and ordinary patrol lines
        mem_text = get_npc_memory_text(
            char,
            "博丽灵梦",
            limit=7,
            query="结界石阶信任与巡逻",
            min_relevance=0.08,
            present_npcs=["博丽灵梦"],
        )
        self.assertIn("[保护槽位·情绪转折]", mem_text)
        # Under tight budget (350 chars) with TAIL_SECTIONS tail=True, line-0 pivot must NOT be evicted
        allocated, _diag = budget_context_sections(
            {"npc_memories": mem_text}, total_chars=350, limits={"npc_memories": 350}
        )
        self.assertIn("确立深厚信任与托付", allocated["npc_memories"])

    def test_audit_defect4_and_defect5_tab_roving_focus_and_palette_ime_guard(self):
        dialogs_src = (REPO_ROOT / "js" / "vue" / "game-dialogs.js").read_text(encoding="utf-8")
        self.assertIn("else if (event.key === 'Home') next = 0;", dialogs_src)
        self.assertIn("else if (event.key === 'End') next = journalTabs.length - 1;", dialogs_src)
        self.assertIn("tablist?.querySelectorAll?.('[role=\"tab\"]')?.[next]?.focus?.()", dialogs_src)

        screen_src = (REPO_ROOT / "js" / "vue" / "game-screen.js").read_text(encoding="utf-8")
        palette_idx = screen_src.index("function onPaletteKeydown(event)")
        palette_body = screen_src[palette_idx : palette_idx + 220]
        self.assertIn("if (event.isComposing || event.keyCode === 229) return;", palette_body)

    def test_audit_defect6_editable_content_normalizes_backslash_and_leading_slash(self):
        res_backslash = validate_editable_content(
            WORLDS_DIR, "locations\\location_base.json", {"broken": True}
        )
        self.assertFalse(res_backslash["valid"])
        self.assertEqual(res_backslash.get("mode"), "schema_and_references")

        res_leading = validate_editable_content(
            WORLDS_DIR, "/locations/location_base.json", {"broken": True}
        )
        self.assertFalse(res_leading["valid"])
        self.assertEqual(res_leading.get("mode"), "schema_and_references")

    def test_audit_advisories_oversized_protected_line_and_diagnostics_key_cap(self):
        # Adv-2: single oversized protected line is clipped to fit instead of dropped
        long_protected = "[保护槽位·置顶·有效约定] " + ("博丽神社茶约详情" * 40)
        allocated, _diag = budget_context_sections(
            {"npc_memories": long_protected}, total_chars=80, limits={"npc_memories": 80}
        )
        self.assertIn("[保护槽位·置顶·有效约定]", allocated["npc_memories"])
        self.assertLessEqual(len(allocated["npc_memories"]), 80)

        # Adv-3: runtime_diagnostics enforces bounded distinct-key ceiling with overflow bucket
        from backend.utils.runtime_diagnostics import MAX_DIAGNOSTIC_KEYS, OVERFLOW_KEY

        reset_diagnostics()
        for i in range(MAX_DIAGNOSTIC_KEYS + 15):
            record_suppressed_error(f"dyn.comp_{i}", ValueError("e"))
        snap = get_diagnostics_snapshot()
        self.assertEqual(snap["total_suppressed"], MAX_DIAGNOSTIC_KEYS + 15)
        self.assertLessEqual(len(snap["counts"]), MAX_DIAGNOSTIC_KEYS + 1)
        self.assertEqual(snap["counts"].get(OVERFLOW_KEY), 15)
        reset_diagnostics()


if __name__ == "__main__":
    unittest.main()
