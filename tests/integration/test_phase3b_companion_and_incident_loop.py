"""Integration tests for Phase 3B: Companion API, Travel quote/execution parity,
Waymarks companion/incident reactivity, and offline-to-incident clue bridge.
"""

from __future__ import annotations

import uuid

from backend import world_manager as storage
from tests.integration.traveller import TravellerAPICase


def _grant_bond(save, npc_name: str, *, score: float, stage: str, tier: int, archetype: str):
    save.setdefault("relationships", {})[npc_name] = stage
    save.setdefault("relationship_progress", {})[npc_name] = {
        "score": score,
        "stage": stage,
        "attitude": stage,
    }
    save.setdefault("relationship_dimensions", {})[npc_name] = {
        "npc_name": npc_name,
        "familiarity": score,
        "trust": 12.0,
        "closeness": 12.0,
        "romantic_interest": 80.0 if archetype == "romance" else 10.0,
        "mood": 10.0,
        "shared_events": 6,
        "status": "beloved" if tier == 3 else "best_friend",
        "bond_archetype": archetype,
        "bond_tier": tier,
    }


def _active_rift(*, threat: float = 55.0, escalation: int = 1):
    return {
        "id": "touhou_rift",
        "title": "结界裂隙异变",
        "status": "active",
        "threat_progress": threat,
        "escalation_level": escalation,
        "escalation_beat_fired": escalation >= 2,
        "investigation_progress": 25.0,
        "related_locations": ["博丽神社", "人间之里", "魔法之森"],
        "discovered_clues": [],
    }


class Phase3BCompanionAndIncidentLoopTests(TravellerAPICase):
    def setUp(self):
        super().setUp()
        save = storage.load_character(self.cid)
        save["status"]["current_scene"] = "博丽神社"
        save["time"].update(current_day=2, current_hour=10.0, chapter_time_remaining=60)
        save["gm_mode"] = False
        save["player_state"]["疲劳"] = 18.0
        save["player_state"]["异变污染"] = 4.0
        save["player_state"]["结界共鸣"] = 40.0
        save["incident_state"] = _active_rift(threat=55.0, escalation=1)
        _grant_bond(save, "博丽灵梦", score=98.0, stage="挚爱", tier=3, archetype="romance")
        _grant_bond(save, "雾雨魔理沙", score=90.0, stage="挚友", tier=2, archetype="friendship")
        storage.save_character(self.cid, save)

    def _get_atlas(self):
        resp = self.client.get(
            "/api/ghost/locations/atlas",
            params={"character_id": self.cid},
            headers=self.headers,
        )
        self.assertEqual(resp.status_code, 200, resp.text)
        page = resp.json()
        return page, {loc["name"]: loc for loc in page["locations"]}

    def _scene_npcs(self, scene: str):
        resp = self.client.get(
            f"/api/ghost/npcs/by_scene/{scene}",
            params={"character_id": self.cid},
            headers=self.headers,
        )
        self.assertEqual(resp.status_code, 200, resp.text)
        return resp.json()["npcs"]

    def test_companion_api_validation_optimistic_lock_idempotency_and_travel_loop(self):
        # 1. Strict schema rejects unknown extra fields (422)
        bad = self.client.post(
            "/api/ghost/companion",
            headers=self.headers,
            json={
                "character_id": self.cid,
                "action": "invite",
                "npc_name": "博丽灵梦",
                "unexpected_extra": True,
            },
        )
        self.assertEqual(bad.status_code, 422)

        # 2. Scene NPC list advertises eligibility for present 博丽灵梦
        shrine_npcs = self._scene_npcs("博丽神社")
        reimu = next((n for n in shrine_npcs if n["name"] == "博丽灵梦"), None)
        self.assertIsNotNone(reimu)
        self.assertTrue(reimu["can_companion"])
        self.assertEqual(reimu["companion_multiplier"], 2)
        self.assertFalse(reimu["is_active_companion"])

        # 3. Stale optimistic lock returns 409
        atlas, _ = self._get_atlas()
        stale = self.client.post(
            "/api/ghost/companion",
            headers=self.headers,
            json={
                "character_id": self.cid,
                "action": "invite",
                "npc_name": "博丽灵梦",
                "operation_id": uuid.uuid4().hex,
                "plan": {"revision": atlas["revision"] + 99, "epoch": atlas["epoch"]},
            },
        )
        self.assertEqual(stale.status_code, 409)

        # 4. Invite 博丽灵梦 with idempotency replay
        op_id = uuid.uuid4().hex
        payload = {
            "character_id": self.cid,
            "action": "invite",
            "npc_name": "博丽灵梦",
            "operation_id": op_id,
            "plan": {"revision": atlas["revision"], "epoch": atlas["epoch"]},
        }
        inv1 = self.client.post("/api/ghost/companion", headers=self.headers, json=payload)
        self.assertEqual(inv1.status_code, 200, inv1.text)
        body1 = inv1.json()
        self.assertEqual(body1["active_companion"]["npc_name"], "博丽灵梦")
        self.assertEqual(body1["active_companion"]["multiplier"], 2)
        # Top-level state_revision must equal committed character state_revision (N + 1)
        self.assertEqual(body1["state_revision"], atlas["revision"] + 1)
        self.assertEqual(body1["state_revision"], body1["character"]["state_revision"])

        # Replaying same operation_id returns identical post-commit revision without double-incrementing
        inv2 = self.client.post("/api/ghost/companion", headers=self.headers, json=payload)
        self.assertEqual(inv2.status_code, 200, inv2.text)
        body2 = inv2.json()
        self.assertEqual(body2["state_revision"], body1["state_revision"])
        self.assertEqual(body2["state_revision"], body2["character"]["state_revision"])

        # Chaining a subsequent optimistic-locked command directly from top-level state_revision succeeds (no 409)
        dis_chain = self.client.post(
            "/api/ghost/companion",
            headers=self.headers,
            json={
                "character_id": self.cid,
                "action": "dismiss",
                "operation_id": uuid.uuid4().hex,
                "plan": {"revision": body1["state_revision"], "epoch": atlas["epoch"]},
            },
        )
        self.assertEqual(dis_chain.status_code, 200, dis_chain.text)
        dis_body = dis_chain.json()
        self.assertIsNone(dis_body["active_companion"])
        self.assertEqual(dis_body["state_revision"], body1["state_revision"] + 1)
        self.assertEqual(dis_body["state_revision"], dis_body["character"]["state_revision"])

        # Re-invite using the chained post-commit state_revision for the travel loop below
        re_inv = self.client.post(
            "/api/ghost/companion",
            headers=self.headers,
            json={
                "character_id": self.cid,
                "action": "invite",
                "npc_name": "博丽灵梦",
                "operation_id": uuid.uuid4().hex,
                "plan": {"revision": dis_body["state_revision"], "epoch": atlas["epoch"]},
            },
        )
        self.assertEqual(re_inv.status_code, 200, re_inv.text)
        self.assertEqual(re_inv.json()["state_revision"], dis_body["state_revision"] + 1)

        # 5. Travel Atlas quote reflects companion protection & incident hazard, matches execution 100%
        atlas2, sites = self._get_atlas()
        self.assertEqual(atlas2["companion"]["npc_name"], "博丽灵梦")
        forest_quote = sites["魔法之森"]
        self.assertEqual(forest_quote["companion"]["npc_name"], "博丽灵梦")
        self.assertEqual(forest_quote["incident_hazard"]["severity"], "elevated")
        self.assertEqual(forest_quote["pollution"], 0.0)  # buffered by 挚爱 companion

        tr = self.client.post(
            "/api/ghost/travel",
            headers=self.headers,
            json={
                "character_id": self.cid,
                "target_scene": "魔法之森",
                "retreat_duel": False,
                "operation_id": uuid.uuid4().hex,
                "plan": {"revision": atlas2["revision"], "epoch": atlas2["epoch"]},
            },
        )
        self.assertEqual(tr.status_code, 200, tr.text)
        tr_body = tr.json()
        self.assertEqual(tr_body["travel"]["fatigue_delta"], forest_quote["fatigue"])
        self.assertEqual(tr_body["travel"]["pollution_delta"], forest_quote["pollution"])

        # 6. Destination scene NPC list still includes 博丽灵梦 as active companion
        forest_npcs = self._scene_npcs("魔法之森")
        reimu_at_forest = next((n for n in forest_npcs if n["name"] == "博丽灵梦"), None)
        self.assertIsNotNone(reimu_at_forest)
        self.assertTrue(reimu_at_forest["is_active_companion"])

        # 7. Return to 博丽神社 triggers exclusive 挚爱 home arrival echo
        atlas3, _ = self._get_atlas()
        ret = self.client.post(
            "/api/ghost/travel",
            headers=self.headers,
            json={
                "character_id": self.cid,
                "target_scene": "博丽神社",
                "retreat_duel": False,
                "operation_id": uuid.uuid4().hex,
                "plan": {"revision": atlas3["revision"], "epoch": atlas3["epoch"]},
            },
        )
        self.assertEqual(ret.status_code, 200, ret.text)
        self.assertIn("博丽灵梦", ret.json()["travel"].get("beloved_echo", ""))
        self.assertIn("挚爱回响", ret.json()["travel"].get("travel_note", ""))

        # 8. Dismiss companion clears state cleanly
        dis = self.client.post(
            "/api/ghost/companion",
            headers=self.headers,
            json={
                "character_id": self.cid,
                "action": "dismiss",
                "operation_id": uuid.uuid4().hex,
            },
        )
        self.assertEqual(dis.status_code, 200, dis.text)
        self.assertIsNone(dis.json()["active_companion"])

    def test_waymarks_atmosphere_and_organic_incident_clue_bridge_idempotency(self):
        # Travel to 魔法之森 so the forest waymark (moss.0) is naturally discovered
        atlas, _ = self._get_atlas()
        tr = self.client.post(
            "/api/ghost/travel",
            headers=self.headers,
            json={
                "character_id": self.cid,
                "target_scene": "魔法之森",
                "retreat_duel": False,
                "operation_id": uuid.uuid4().hex,
                "plan": {"revision": atlas["revision"], "epoch": atlas["epoch"]},
            },
        )
        self.assertEqual(tr.status_code, 200, tr.text)

        # GET /api/ghost/waymarks shows active incident atmosphere and moss.0 tea cup
        view = self.client.get(
            "/api/ghost/waymarks",
            params={"character_id": self.cid},
            headers=self.headers,
        )
        self.assertEqual(view.status_code, 200, view.text)
        page = view.json()
        self.assertEqual(page["incident_atmosphere"]["status"], "active")
        self.assertIn("结界裂隙异变", page["incident_atmosphere"]["note"])
        cup_id = page["tea"]["cups"][0]["id"]

        # POST tea at discovered waymark in 魔法之森 -> organically unlocks regional incident clue
        op_id = uuid.uuid4().hex
        tea_req = {
            "character_id": self.cid,
            "revision": page["revision"],
            "epoch": page["epoch"],
            "command": "tea",
            "key": cup_id,
            "operation_id": op_id,
        }
        res1 = self.client.post("/api/ghost/waymarks", headers=self.headers, json=tea_req)
        self.assertEqual(res1.status_code, 200, res1.text)
        receipt1 = res1.json()["receipt"]
        self.assertIsNotNone(receipt1.get("incident_lead"))
        self.assertEqual(receipt1["incident_lead"]["clue_id"], "touhou_rift_clue_1")

        updated = storage.load_character(self.cid)
        self.assertIn("touhou_rift_clue_1", updated["incident_state"]["discovered_clues"])
        progress_after = updated["incident_state"]["investigation_progress"]

        # Exact operation_id replay is idempotent (no duplicate clue or double progress)
        res2 = self.client.post("/api/ghost/waymarks", headers=self.headers, json=tea_req)
        self.assertEqual(res2.status_code, 200, res2.text)
        reloaded = storage.load_character(self.cid)
        self.assertEqual(reloaded["incident_state"]["investigation_progress"], progress_after)
        self.assertEqual(len(reloaded["incident_state"].get("waymark_leads", [])), 1)

    def test_deleting_custom_npc_invalidates_active_companion_via_api(self):
        # Create a save-scoped custom NPC at 博丽神社 and grant 挚爱 bond
        add_resp = self.client.post(
            "/api/ghost/custom_npcs",
            headers=self.headers,
            json={
                "character_id": self.cid,
                "action": "upsert",
                "operation_id": uuid.uuid4().hex,
                "npc": {
                    "id": "npc_custom_audit_ghost",
                    "name": "临时幽灵",
                    "location_id": "loc_hakurei",
                    "identity": "林间游魂",
                    "personality": "安静温和",
                },
            },
        )
        self.assertEqual(add_resp.status_code, 200, add_resp.text)

        save = storage.load_character(self.cid)
        _grant_bond(save, "临时幽灵", score=98.0, stage="挚爱", tier=3, archetype="romance")
        storage.save_character(self.cid, save)

        inv = self.client.post(
            "/api/ghost/companion",
            headers=self.headers,
            json={
                "character_id": self.cid,
                "action": "invite",
                "npc_name": "临时幽灵",
                "operation_id": uuid.uuid4().hex,
            },
        )
        self.assertEqual(inv.status_code, 200, inv.text)
        self.assertEqual(inv.json()["active_companion"]["npc_name"], "临时幽灵")

        # Delete custom NPC via API -> active_companion immediately cleared
        del_resp = self.client.post(
            "/api/ghost/custom_npcs",
            headers=self.headers,
            json={
                "character_id": self.cid,
                "action": "delete",
                "npc_id": "npc_custom_audit_ghost",
                "operation_id": uuid.uuid4().hex,
            },
        )
        self.assertEqual(del_resp.status_code, 200, del_resp.text)

        status = self.client.get(
            "/api/ghost/companion",
            params={"character_id": self.cid},
            headers=self.headers,
        )
        self.assertEqual(status.status_code, 200, status.text)
        self.assertIsNone(status.json()["active_companion"])
        self.assertIsNone(storage.load_character(self.cid).get("travel_companion"))


if __name__ == "__main__":
    import unittest

    unittest.main()
