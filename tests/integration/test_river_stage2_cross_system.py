"""Stage 2 cross-system integration tests: bonds x waymarks, 40h wait x incident countdown,
custom NPC live roster, replay snapshot cache, and ledger clock vs corruption diagnostics."""

from copy import deepcopy
from unittest.mock import patch

from backend import world_manager as storage
from backend.services.relationship_service import (
    apply_relationship_delta,
    is_beloved_locked,
    resolve_bond_bonuses,
)
from backend.services.turn_service import absolute_hour
from backend.services.waymarks import ledger, lodging, replay, tea, waiting
from tests.integration.test_waymark_market import FairCase, SECOND
from tests.integration.test_waymark_tea import TeaCase
from tests.integration.test_waymark_visits import FOREST, KEY


def _set_bond_tier(character, npc_name, tier):
    """Configure a deterministic non-bonded, 挚友 (1x), or 挚爱 (2x) bond state."""
    rel = character.setdefault("relationship_progress", {})
    dims = character.setdefault("relationship_dimensions", {})
    if tier == "none":
        rel[npc_name] = {"score": 40, "stage": "相熟"}
        dims[npc_name] = {"status": "unconfirmed", "familiarity": 40, "trust": 40, "affection": 40}
        return
    if tier == "best_friend":
        rel[npc_name] = {"score": 90, "stage": "挚友"}
        dims[npc_name] = {"status": "unconfirmed", "familiarity": 90, "trust": 90, "affection": 90}
        return
    if tier == "beloved":
        rel[npc_name] = {"score": 98, "stage": "挚爱"}
        dims[npc_name] = {"status": "beloved", "familiarity": 98, "trust": 98, "affection": 98}
        return
    raise ValueError(f"Unknown tier: {tier}")


class Stage2WaitIncidentCrossSystemTests(FairCase):
    """Cross-system (a): 40-hour wait crossing an incident countdown reaching zero."""

    def test_forty_hour_wait_crossing_incident_countdown_zero_escalates_and_stops_safely(self):
        self.trip(FOREST)
        # Start at Day 1 16:00; shift opens Day 3 08:00 -> exact 40-hour (2400 min) wait.
        self.clock(1, 16)
        c = self.load()
        c["time"]["anomaly_state"] = "active"
        c["time"]["chapter_time_remaining"] = 12.0
        c.setdefault("incident_state", {}).update(
            status="active",
            base_hours=72.0,
            threat_progress=83.3,
            escalation_level=1,
            escalation_beat_fired=True,
        )
        tasks = storage.load_tasks(self.cid)
        shift = {"scene": FOREST, "active": False, "day": 3, "start": 8}

        preview = waiting.preview(c, shift)
        self.assertIsNotNone(preview)
        self.assertEqual(preview["minutes"], 2400)
        self.assertEqual(preview["remaining"], 12.0)

        start_abs = absolute_hour(c)
        note = waiting.wait(c, tasks, shift, preview["until"])
        elapsed = round(absolute_hour(c) - start_abs, 4)

        # Crosses the 12h countdown to exactly zero, triggers level-2 escalation, and stops before 40h.
        self.assertEqual(elapsed, 12.0)
        self.assertEqual(c["incident_state"]["escalation_level"], 2)
        self.assertEqual(c["time"]["chapter_time_remaining"], 0.0)
        self.assertIn("临界点", note)
        self.assertIn("行程暂歇", note)

    def test_full_forty_hour_wait_completes_cleanly_when_no_incident_interrupts(self):
        self.trip(FOREST)
        self.clock(1, 16)
        c = self.load()
        c["time"]["anomaly_state"] = "waiting"
        c["time"]["chapter_time_remaining"] = 0.0
        c.setdefault("incident_state", {}).update(status="resolved", escalation_level=0)
        tasks = storage.load_tasks(self.cid)
        shift = {"scene": FOREST, "active": False, "day": 3, "start": 8}

        preview = waiting.preview(c, shift)
        self.assertIsNotNone(preview)
        self.assertEqual(preview["minutes"], 2400)
        self.assertIsNone(preview["remaining"])

        start_abs = absolute_hour(c)
        waiting.wait(c, tasks, shift, preview["until"])
        self.assertEqual(round(absolute_hour(c) - start_abs, 4), 40.0)


class Stage2BondWaymarksAndMarketTests(TeaCase):
    """[P1-1] & Cross-system (b): tea & lodging 1x/2x bond bonuses + market.stamp +1 both hosts."""

    def _prepare_opened_friend_table(self):
        self.prepare("wind")
        self.cross(KEY, FOREST)
        self.wait_for(KEY)
        row = self.act(KEY, "visit")
        guest = row["route"]["guest"]
        dest = row["route"]["destination"]
        # Pick side=1 (净露凉茶: base fatigue 12, pollution 3) and deliver across the road to open it.
        self.act(KEY, "share", pick=1)
        self.cross(KEY, dest)
        return guest, dest

    def test_shared_tea_invite_scales_1x_best_friend_and_2x_beloved_matching_preview(self):
        self.prepare("wind")
        self.cross(KEY, FOREST)
        self.wait_for(KEY)
        row = self.act(KEY, "visit")
        guest = row["route"]["guest"]

        for tier, expected_mult, expected_cap in (
            ("none", 0, 6),
            ("best_friend", 1, 9),
            ("beloved", 2, 12),
        ):
            c = deepcopy(self.load())
            c["player_state"].update(疲劳=80, 异变污染=10)
            _set_bond_tier(c, guest, tier)
            book = ledger.read(c)
            friends = list(tea._friends(c, book, FOREST))
            self.assertEqual(len(friends), 1)
            self.assertEqual(friends[0]["guest"], guest)
            self.assertEqual(friends[0]["together"], expected_cap)
            if expected_mult == 0:
                self.assertNotIn("bond_multiplier", friends[0])
            else:
                self.assertEqual(friends[0]["bond_multiplier"], expected_mult)
                self.assertTrue(friends[0]["bond_note"])

            _, detail, cup = tea.invite(c, book, FOREST, KEY, 1)
            self.assertEqual(cup["fatigue"], expected_cap)
            if expected_mult > 0:
                self.assertIn(friends[0]["bond_note"], detail)

    def test_seated_tea_cup_scales_1x_best_friend_and_2x_beloved_matching_preview_and_mutation(self):
        guest, dest = self._prepare_opened_friend_table()

        expected = {
            "none": {"mult": 0, "fatigue": 12, "pollution": 3},
            "best_friend": {"mult": 1, "fatigue": 16, "pollution": 4},
            "beloved": {"mult": 2, "fatigue": 20, "pollution": 5},
        }

        for idx, (tier, cfg) in enumerate(expected.items()):
            self.clock(5 + idx * 2, 9)
            self.fatigue(80, pollution=15)
            c = self.load()
            _set_bond_tier(c, guest, tier)
            bonus = resolve_bond_bonuses(c, guest)
            self.assertEqual(bonus["multiplier"], cfg["mult"])
            storage.save_character(self.cid, c)

            page = self.read()
            menu = page["tea"]
            cup = next(item for item in menu["cups"] if item["id"] == KEY)
            self.assertEqual(cup["guest"], guest)
            self.assertEqual(cup["fatigue"], cfg["fatigue"])
            self.assertEqual(cup["pollution"], cfg["pollution"])
            if cfg["mult"] == 0:
                self.assertNotIn("bond_multiplier", cup)
                self.assertNotIn("bond_note", cup)
            else:
                self.assertEqual(cup["bond_multiplier"], cfg["mult"])
                self.assertTrue(cup["bond_note"])
                if tier == "beloved":
                    self.assertIn("挚爱", cup["bond_note"])
                else:
                    self.assertIn("挚友", cup["bond_note"])

            # Drink and verify server mutation matches preview 100%.
            before = self.load()
            out = self.send(self.command(KEY, "tea"))
            after = self.load()
            self.assertEqual(before["player_state"]["疲劳"] - after["player_state"]["疲劳"], cup["fatigue"])
            self.assertEqual(
                before["player_state"]["异变污染"] - after["player_state"]["异变污染"],
                cup["pollution"],
            )
            if cfg["mult"] > 0:
                self.assertIn(cup["bond_note"], out["receipt"]["entry"]["content"])

    def test_lodging_scales_rate_by_1x_and_2x_and_matches_preview_for_full_and_interrupted_stays(self):
        guest, dest = self._prepare_opened_friend_table()

        for tier, expected_mult, expected_rate in (
            ("none", 0, 3),
            ("best_friend", 1, 4),
            ("beloved", 2, 5),
        ):
            c = self.load()
            c["inventory_state"]["currency"] = 20
            c["player_state"]["疲劳"] = 90
            _set_bond_tier(c, guest, tier)

            bed = lodging.preview(c, dest, 22.0, 30.0)
            self.assertIsNotNone(bed)
            self.assertEqual(bed["guest"], guest)
            self.assertEqual(bed["fee"], 0)
            self.assertEqual(bed["rate"], expected_rate)
            self.assertEqual(bed["fatigue"], 8 * expected_rate)
            if expected_mult == 0:
                self.assertNotIn("bond_multiplier", bed)
            else:
                self.assertEqual(bed["bond_multiplier"], expected_mult)
                self.assertTrue(bed["bond_note"])

            # Full 8-hour stay matches preview exactly.
            full_char = deepcopy(c)
            note = lodging.checkout(full_char, bed, 30.0)
            self.assertEqual(full_char["player_state"]["疲劳"], 90 - bed["fatigue"])
            self.assertIn(f"疲劳 -{bed['fatigue']}", note)
            if expected_mult > 0:
                self.assertIn(f"{bed['bond_stage']}羁绊 {expected_mult}x 加成", note)

            # Interrupted stay (>= 4h, e.g. 5h) uses exact same rate = 3 + mult.
            part_char = deepcopy(c)
            part_note = lodging.checkout(part_char, bed, 27.0)
            self.assertEqual(part_char["player_state"]["疲劳"], 90 - 5 * expected_rate)
            self.assertIn(f"疲劳 -{5 * expected_rate}", part_note)
            if expected_mult > 0:
                self.assertIn(f"{bed['bond_stage']}羁绊 {expected_mult}x 加成", part_note)

    def test_market_stamp_awards_plus_one_to_both_stallholders_idempotently_and_keeps_beloved_lock(self):
        host_a, host_b = self.arrange()
        c = self.load()
        c.setdefault("relationship_progress", {})[host_a] = {
            "score": 60,
            "stage": "熟识",
            "dimensions": {"status": "unconfirmed", "trust": 60, "affection": 60},
        }
        _set_bond_tier(c, host_b, "beloved")
        c["relationship_progress"][host_b]["score"] = 96
        c["relationship_dimensions"][host_b].update(familiarity=96, trust=96, affection=96)
        self.assertTrue(is_beloved_locked(c, host_b))
        storage.save_character(self.cid, c)

        self.act(SECOND, "pair", partner=KEY)
        self.wait_for(SECOND, market=True)

        before_stamp = self.load()
        score_a_before = before_stamp["relationship_progress"][host_a]["score"]
        score_b_before = before_stamp["relationship_progress"][host_b]["score"]

        req = self.command(SECOND, "stamp")
        first_resp = self.send(req)
        after_first = self.load()

        entry_a = after_first["relationship_progress"][host_a]
        entry_b = after_first["relationship_progress"][host_b]
        self.assertEqual(entry_a["score"], score_a_before + 1)
        self.assertEqual(entry_b["score"], score_b_before + 1)
        self.assertIn("风物志 · 两地小集", str(entry_a))
        self.assertIn("风物志 · 两地小集", str(entry_b))

        # Idempotent retry with the exact same operation_id must NOT double-increment either stallholder.
        replay_resp = self.send(req)
        self.assertEqual(replay_resp["receipt"], first_resp["receipt"])
        after_replay = self.load()
        self.assertEqual(after_replay["relationship_progress"][host_a]["score"], score_a_before + 1)
        self.assertEqual(after_replay["relationship_progress"][host_b]["score"], score_b_before + 1)

        # Verify 挚爱 no-decay lock remains enforced on host_b even if a negative delta is attempted.
        apply_relationship_delta(after_replay, host_b, -10, "测试衰减保护")
        self.assertGreaterEqual(after_replay["relationship_progress"][host_b]["score"], score_b_before + 1)
        self.assertTrue(is_beloved_locked(after_replay, host_b))


class Stage2CustomNpcRosterTests(FairCase):
    """Cross-system (c): Custom NPC live scene roster stays visible while canonical NPCs do not ghost."""

    def test_custom_npc_visible_in_live_scene_roster_while_scheduled_canonical_npc_does_not_ghost(self):
        res = self.client.post(
            "/api/ghost/custom_npcs",
            json={
                "character_id": self.cid,
                "action": "upsert",
                "npc": {
                    "id": "custom_lantern_maker",
                    "name": "提灯匠阿明",
                    "location_id": "博丽神社",
                    "profile": {
                        "identity": "手艺人",
                        "personality": "温厚",
                        "appearance_weight": 90,
                    },
                },
            },
            headers=self.headers,
        )
        self.assertEqual(res.status_code, 200, res.text)

        # Evening (19:00): canonical 博丽灵梦 is scheduled at 人间之里, NOT 博丽神社.
        self.clock(1, 19)
        shrine_names = {npc["name"] for npc in self.people("博丽神社")}
        self.assertIn("提灯匠阿明", shrine_names)
        self.assertNotIn("博丽灵梦", shrine_names)

        # At 人间之里, 博丽灵梦 IS present via her evening schedule and the custom NPC does NOT leak.
        village_names = {npc["name"] for npc in self.people("人间之里")}
        self.assertIn("博丽灵梦", village_names)
        self.assertNotIn("提灯匠阿明", village_names)


class Stage2ReplayCacheAndLedgerDiagnosticTests(FairCase):
    """[P1-4]: Bounded replay snapshot summary cache & ledger clock-behind vs corruption diagnostics."""

    def test_replay_snapshot_cache_hits_avoids_mutation_leaks_and_refreshes_on_edit_or_delete(self):
        from tests.integration.test_choice_points import ChoicePointTests

        replay.clear_snapshot_cache()
        saves = ChoicePointTests()
        saves.client, saves.headers, saves.cid = self.client, self.headers, self.cid
        snap_id = saves.post("create", saves.point("缓存基准"))["snapshot"]["snapshot_id"]
        self.trip("魔法之森")
        self.act("moss.0", "choose", pick=0)

        character = self.load()
        orig_load = replay.load_snapshot
        orig_sig = replay.snapshot_signature
        counts = {"load": 0, "sig": 0}

        def counting_load(*args, **kwargs):
            counts["load"] += 1
            return orig_load(*args, **kwargs)

        def counting_sig(*args, **kwargs):
            counts["sig"] += 1
            return orig_sig(*args, **kwargs)

        with patch.object(replay, "load_snapshot", side_effect=counting_load), patch.object(
            replay, "snapshot_signature", side_effect=counting_sig
        ):
            first = replay.view(character)
            self.assertEqual(counts, {"load": 1, "sig": 1})
            self.assertEqual(len(first["points"]), 1)

            # Mutating returned payload must NOT corrupt cached entries.
            first["points"][0]["label"] = "被外部篡改"
            first["points"][0]["changes"].append({"fake": True})

            second = replay.view(character)
            self.assertEqual(counts, {"load": 1, "sig": 1})
            self.assertEqual(second["points"][0]["label"], "缓存基准")
            self.assertFalse(any(item.get("fake") for item in second["points"][0]["changes"]))

            # Edit snapshot file -> stat changes -> cache misses and reparses cleanly.
            snap_file = storage.get_character_snapshots_dir(self.cid, create=False) / f"{snap_id}.json"
            raw = snap_file.read_text(encoding="utf-8")
            snap_file.write_text(raw + "   ", encoding="utf-8")
            third = replay.view(character)
            self.assertEqual(counts, {"load": 2, "sig": 2})
            self.assertEqual(third["points"][0]["id"], snap_id)

            # Delete snapshot file -> cache evicts deleted path cleanly.
            snap_file.unlink()
            fourth = replay.view(character)
            self.assertEqual(fourth["points"], [])
            self.assertEqual(len(replay._SNAPSHOT_CACHE), 0)

    def test_ledger_distinguishes_clock_behind_from_field_corruption_with_actionable_diagnostics(self):
        # 1. Structurally valid record whose table.at timestamp is later than character clock -> CLOCK_BEHIND.
        clock_behind_char = {
            "time": {"current_day": 2, "current_hour": 8.0},
            "world_state": {
                "waybook": {
                    "moss.0": {
                        "pick": 0,
                        "at": 10.0,
                        "met": {"at": 11.0, "scene": "魔法之森"},
                        "link": {"mode": "wind", "at": 11.5},
                        "first": {"at": 12.0, "scene": "魔法之森"},
                        "visit": 33.0,
                        "table": {"at": 34.0, "side": 0, "scene": "魔法之森"},
                    }
                }
            },
        }
        with self.assertRaises(ValueError) as ctx_clock:
            ledger.read(clock_behind_char)
        msg_clock = str(ctx_clock.exception)
        self.assertTrue(msg_clock.startswith(ledger.DAMAGED))
        self.assertIn(ledger.CLOCK_BEHIND, msg_clock)
        self.assertIn("moss.0", msg_clock)
        self.assertIn("table.at", msg_clock)

        # 2. Corrupted record field -> field-corruption diagnostic naming ref & field, NOT CLOCK_BEHIND.
        corrupt_char = {
            "time": {"current_day": 3, "current_hour": 12.0},
            "world_state": {
                "waybook": {
                    "moss.0": {
                        "pick": 0,
                        "at": 10.0,
                        "met": {"at": 11.0, "scene": "魔法之森"},
                        "link": {"mode": "wind", "at": 11.5},
                        "first": {"at": 12.0, "scene": "魔法之森"},
                        "visit": 33.0,
                        "table": {"at": 34.0, "side": 0, "scene": "魔法之森", "opened": 32.0},
                    }
                }
            },
        }
        with self.assertRaises(ValueError) as ctx_corrupt:
            ledger.read(corrupt_char)
        msg_corrupt = str(ctx_corrupt.exception)
        self.assertTrue(msg_corrupt.startswith(ledger.DAMAGED))
        self.assertNotIn(ledger.CLOCK_BEHIND, msg_corrupt)
        self.assertIn("moss.0", msg_corrupt)
        self.assertIn("table.opened", msg_corrupt)
        self.assertFalse(ledger.valid_record("moss.0", {"pick": 99, "at": 10.0}))
        self.assertTrue(ledger.valid_record("moss.0", {"pick": 0, "at": 10.0}))
