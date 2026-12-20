"""Use the shipped profiles. Keywords in scenery are not actor identities or power levels."""

from backend import world_manager as storage
from backend.routes.character import _infer_initial_player_state, _infer_origin_type
from backend.services.game_rules import ENEMY_INTENT_ARCHETYPES, _build_enemy_intent
from backend.services.npc_identity_service import npc_registry
from backend.services.world_economy_service import ORIGIN_PRESETS
from tests.integration.traveller import TravellerAPICase


class RoleIdentityTests(TravellerAPICase):
    def test_named_people_keep_their_own_opening_regardless_of_wind_magic_or_flying(self):
        records, ids, *_ = npc_registry()
        for actor, expected in {
            "博丽灵梦": "boundary_seal", "雾雨魔理沙": "star_barrage_rush",
            "十六夜咲夜": "time_stop_blitz", "琪露诺": "ice_mirror",
            "东风谷早苗": "wind_miracle_vortex", "射命丸文": "wind_miracle_vortex",
            "魂魄妖梦": "phantom_blade_flash", "帕秋莉": "five_element_cycle",
        }.items():
            with self.subTest(actor=actor):
                possibilities = {
                    _build_enemy_intent(actor, 1, "灵光微闪", seed, records[ids[actor]])["id"]
                    for seed in range(32)
                }
                self.assertEqual(possibilities, {expected})
        allowed = {entry["id"] for entry in ENEMY_INTENT_ARCHETYPES}
        for seed in range(12):
            plain = _build_enemy_intent("旅人", 1, "风", seed, {
                "profile": {"ability": "在空中飞行", "identity": "喜欢月色和星光的文学爱好者"}})
            self.assertIn(plain["id"], allowed)

    def test_no_godlike_battle_experience_from_ordinary_scenery(self):
        base = _infer_initial_player_state({})
        for text in ["在博丽神社醒来", "精神很好", "性格很坚强", "拎着小神龛在神社前排队"]:
            with self.subTest(text=text):
                self.assertEqual(_infer_initial_player_state({"background": text}), base)
        self.assertEqual(_infer_initial_player_state({"identity": "掌管山泉的神明"})["弹幕熟练度"], 55)
        self.assertEqual(_infer_initial_player_state({"identity": "最强的大妖怪"})["灵力"], 85)
        self.assertEqual(_infer_origin_type({"identity": "外界迷途者", "background": "在博丽神社醒来"}), "outsider")
        self.assertEqual(_infer_origin_type({"identity": "月兔", "background": "住在永远亭"}), "moon")

    def test_every_opening_uses_its_own_site_and_preset(self):
        expected = {
            "outsider_shrine": "outsider", "village_scholar": "resident", "forest_magician": "resident",
            "moriya_acolyte": "resident", "tainted_hanyou": "anomaly",
            "onmyoji_traveler": "resident", "moon_fugitive": "moon",
        }
        self.assertEqual(set(expected), {p["id"] for p in ORIGIN_PRESETS})
        opening = set()
        for preset in ORIGIN_PRESETS:
            key = preset["id"]
            with self.subTest(key=key):
                response = self.client.post("/api/ghost/create_character", headers=self.headers, json={
                    "profile": dict(preset["profile_defaults"], name="初笔", origin_preset=key, age=25)})
                self.assertEqual(response.status_code, 200)
                hero = storage.load_character(response.json()["character_id"])
                location = preset["starting_location"]
                self.assertEqual(hero["profile"]["origin_type"], expected[key])
                self.assertEqual(hero["status"]["current_scene"], location)
                prose = hero["conversation_history"][0]["content"]
                opening.add(prose.split("。")[0])
                self.assertIn("第一章《结界裂隙异变》", prose)
                self.assertIn(location, prose.split("。")[0])
                self.assertIn("初笔", prose)
                if location != "博丽神社":
                    self.assertNotIn("清晨的博丽神社", prose)
                if key == "outsider_shrine":
                    self.assertEqual(hero["player_state"]["弹幕熟练度"], 10)
        self.assertEqual(len(opening), len(expected))
